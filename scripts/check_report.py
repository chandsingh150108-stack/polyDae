#!/usr/bin/env python3
"""Validate eval/report.json against eval/report.schema.json and reconcile
numbers in eval/report.md (and README.md if present).

Stdlib-only: implements the small JSON Schema subset used by
eval/report.schema.json (type, const, enum, required, properties,
additionalProperties, items, min/max, allOf, anyOf, $ref). No new runtime deps.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Minimal JSON Schema validator (stdlib only)
# ---------------------------------------------------------------------------

def _resolve_ref(root: dict[str, Any], ref: str) -> Any:
    if not ref.startswith("#/"):
        raise ValueError(f"unsupported_ref:{ref}")
    node: Any = root
    for raw_part in ref[2:].split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            raise ValueError(f"unresolved_ref:{ref}")
        node = node[part]
    return node


def _type_matches(value: Any, type_name: str) -> bool:
    if type_name == "null":
        return value is None
    if type_name == "boolean":
        return isinstance(value, bool)
    if type_name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if type_name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if type_name == "string":
        return isinstance(value, str)
    if type_name == "array":
        return isinstance(value, list)
    if type_name == "object":
        return isinstance(value, dict)
    return False


def _validate(schema: Any, value: Any, path: str, root: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if schema is True or schema == {}:
        return errors
    if schema is False:
        return [f"{path}: schema is false"]
    if not isinstance(schema, dict):
        return [f"{path}: invalid schema node"]

    if "$ref" in schema:
        resolved = _resolve_ref(root, schema["$ref"])
        errors.extend(_validate(resolved, value, path, root))
        siblings = {k: v for k, v in schema.items() if k != "$ref"}
        if siblings:
            errors.extend(_validate(siblings, value, path, root))
        return errors

    if "allOf" in schema:
        for sub in schema["allOf"]:
            errors.extend(_validate(sub, value, path, root))
        rest = {k: v for k, v in schema.items() if k != "allOf"}
        if rest:
            errors.extend(_validate(rest, value, path, root))
        return errors

    if "anyOf" in schema:
        branch_errors: list[list[str]] = []
        ok = False
        for sub in schema["anyOf"]:
            sub_errors = _validate(sub, value, path, root)
            if not sub_errors:
                ok = True
                break
            branch_errors.append(sub_errors)
        if not ok:
            summary = "; ".join(e[0] if e else "invalid" for e in branch_errors)
            errors.append(f"{path}: does not match anyOf ({summary})")
            return errors
        rest = {k: v for k, v in schema.items() if k != "anyOf"}
        if rest:
            errors.extend(_validate(rest, value, path, root))
        return errors

    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: expected const {schema['const']!r}, got {value!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: expected one of {schema['enum']!r}, got {value!r}")

    if "type" in schema:
        allowed = schema["type"]
        names = allowed if isinstance(allowed, list) else [allowed]
        if not any(_type_matches(value, name) for name in names):
            errors.append(f"{path}: expected type {allowed!r}, got {type(value).__name__}")
            return errors

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: {value} < minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: {value} > maximum {schema['maximum']}")

    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path}: length {len(value)} < minLength {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path}: length {len(value)} > maxLength {schema['maxLength']}")

    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: {len(value)} items < minItems {schema['minItems']}")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: {len(value)} items > maxItems {schema['maxItems']}")
        if "items" in schema:
            for index, item in enumerate(value):
                errors.extend(_validate(schema["items"], item, f"{path}[{index}]", root))

    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}: missing required property {key!r}")
        props = schema.get("properties", {})
        for key, sub in props.items():
            if key in value:
                errors.extend(_validate(sub, value[key], f"{path}.{key}", root))
        if "additionalProperties" in schema:
            additional = schema["additionalProperties"]
            extra_keys = [k for k in value if k not in props]
            if additional is False:
                for key in extra_keys:
                    errors.append(f"{path}: unexpected property {key!r}")
            elif isinstance(additional, dict):
                for key in extra_keys:
                    errors.extend(
                        _validate(additional, value[key], f"{path}.{key}", root)
                    )
    return errors


# ---------------------------------------------------------------------------
# Metric reconciliation
# ---------------------------------------------------------------------------

def _metric_specs(report: dict[str, Any]) -> list[dict[str, Any]]:
    e1 = report["e1"]
    e2 = report["e2"]["normalizers"]
    regex_m = e2["regex"]
    llm_m = e2.get("llm", {}).get("metrics")
    oracle = report["e3"]["policies"]["oracle_accepted"]
    auto_regex = report["e3"]["policies"]["auto_accept_regex"]
    auto_llm_block = report["e3"]["policies"]["auto_accept_llm"]
    auto_llm = (
        auto_llm_block.get("metrics")
        if auto_llm_block.get("status") == "completed"
        else None
    )
    para = report["e3"]["paraphrase_agreement"]
    citations = report["policy_citations"]
    retrieval = report["retrieval"]

    specs: list[dict[str, Any]] = [
        {"label": "E1 consistency mismatches", "num": e1["mismatches"], "den": e1["fixtures"]},
        {
            "label": "E2 regex field exact match",
            "num": regex_m["matched_fields"],
            "den": regex_m["required_fields_total"],
        },
        {
            "label": "E2 regex schema validity",
            "num": regex_m["schema_valid_jobs"],
            "den": regex_m["notes_total"],
        },
    ]
    if llm_m is not None:
        specs.append(
            {
                "label": "E2 LLM field exact match",
                "num": llm_m["matched_fields"],
                "den": llm_m["required_fields_total"],
            }
        )
        specs.append(
            {
                "label": "E2 LLM schema validity",
                "num": llm_m["schema_valid_jobs"],
                "den": llm_m["notes_total"],
            }
        )
    else:
        specs.append({"label": "E2 LLM field exact match", "skipped": True})
        specs.append({"label": "E2 LLM schema validity", "skipped": True})

    specs.extend(
        [
            {
                "label": "E3 oracle-accepted exact outcome",
                "num": oracle["exact_matches"],
                "den": oracle["n"],
            },
            {
                "label": "E3 oracle-accepted terminal errors",
                "num": oracle["terminal_errors"],
                "den": oracle["n"],
            },
            {
                "label": "E3 auto-accept regex exact outcome",
                "num": auto_regex["exact_matches"],
                "den": auto_regex["n"],
            },
            {
                "label": "E3 auto-accept regex terminal errors",
                "num": auto_regex["terminal_errors"],
                "den": auto_regex["n"],
            },
        ]
    )
    if auto_llm is not None:
        specs.append(
            {
                "label": "E3 auto-accept LLM exact outcome",
                "num": auto_llm["exact_matches"],
                "den": auto_llm["n"],
            }
        )
        specs.append(
            {
                "label": "E3 auto-accept LLM terminal errors",
                "num": auto_llm["terminal_errors"],
                "den": auto_llm["n"],
            }
        )
    else:
        specs.append({"label": "E3 auto-accept LLM exact outcome", "skipped": True})
        specs.append({"label": "E3 auto-accept LLM terminal errors", "skipped": True})

    nr_oracle = oracle["needs_review"]
    if nr_oracle["precision"] is None:
        specs.append({"label": "Needs-review precision (oracle)", "na": True})
    else:
        specs.append(
            {
                "label": "Needs-review precision (oracle)",
                "num": nr_oracle["true_positives"],
                "den": nr_oracle["predicted"],
            }
        )
    oa_oracle = oracle["over_abstention"]
    specs.append(
        {
            "label": "Over-abstention (oracle)",
            "num": oa_oracle["predicted_needs_review"],
            "den": oa_oracle["expected_terminal"],
        }
    )
    nr_regex = auto_regex["needs_review"]
    if nr_regex["precision"] is None:
        specs.append({"label": "Needs-review precision (auto-accept regex)", "na": True})
    else:
        specs.append(
            {
                "label": "Needs-review precision (auto-accept regex)",
                "num": nr_regex["true_positives"],
                "den": nr_regex["predicted"],
            }
        )
    oa_regex = auto_regex["over_abstention"]
    specs.append(
        {
            "label": "Over-abstention (auto-accept regex)",
            "num": oa_regex["predicted_needs_review"],
            "den": oa_regex["expected_terminal"],
        }
    )
    specs.extend(
        [
            {
                "label": "Policy citation coverage",
                "num": citations["verified_refs"],
                "den": citations["total_refs"],
            },
            {
                "label": "Retrieval recall@5",
                "num": retrieval["hits_at_5"],
                "den": retrieval["total_spans"],
            },
            {
                "label": "Paraphrase agreement (oracle)",
                "num": para["oracle_accepted"]["matches"],
                "den": para["oracle_accepted"]["total"],
            },
            {
                "label": "Paraphrase agreement (auto-accept regex)",
                "num": para["auto_accept_regex"]["matches"],
                "den": para["auto_accept_regex"]["total"],
            },
        ]
    )
    return specs


def _extract_table_value(text: str, label: str) -> str | None:
    escaped = re.escape(label)
    pattern = re.compile(rf"^\|\s*{escaped}\s*\|\s*(.*?)\s*\|\s*$", re.M)
    match = pattern.search(text)
    if match is None:
        return None
    return match.group(1).strip()


def reconcile_markdown(
    report: dict[str, Any], text: str, source_name: str
) -> tuple[list[str], int]:
    errors: list[str] = []
    checked = 0
    for spec in _metric_specs(report):
        label = spec["label"]
        cell = _extract_table_value(text, label)
        if cell is None:
            errors.append(f"{source_name}: missing metric row {label!r}")
            continue
        checked += 1
        if spec.get("skipped"):
            if "skipped" not in cell:
                errors.append(
                    f"{source_name}: {label} should be marked skipped, got {cell!r}"
                )
            continue
        if spec.get("na"):
            if not cell.startswith("n/a"):
                errors.append(f"{source_name}: {label} should be n/a, got {cell!r}")
            continue
        match = re.search(r"(\d+)\s*/\s*(\d+)", cell)
        if match is None:
            errors.append(f"{source_name}: could not parse counts for {label}: {cell!r}")
            continue
        got_num, got_den = int(match.group(1)), int(match.group(2))
        want_num, want_den = int(spec["num"]), int(spec["den"])
        if (got_num, got_den) != (want_num, want_den):
            errors.append(
                f"{source_name}: {label} mismatch: markdown {got_num}/{got_den} vs report {want_num}/{want_den}"
            )
        pct_match = re.search(r"\((\d+(?:\.\d+)?)%\)", cell)
        if pct_match is not None and want_den > 0:
            want_pct = f"{(want_num / want_den) * 100:.1f}%"
            got_pct = f"{pct_match.group(1)}%"
            if got_pct != want_pct:
                errors.append(
                    f"{source_name}: {label} percentage mismatch: markdown {got_pct} vs report {want_pct}"
                )
    return errors, checked


def _check_llm_status(report: dict[str, Any], text: str, source_name: str) -> list[str]:
    errors: list[str] = []
    expected = f"LLM status: **{report['llm_status']}**"
    if expected not in text:
        errors.append(f"{source_name}: missing/mismatched LLM status line {expected!r}")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate polyDae eval report")
    parser.add_argument("--report", default=str(_REPO_ROOT / "eval" / "report.json"))
    parser.add_argument("--schema", default=str(_REPO_ROOT / "eval" / "report.schema.json"))
    parser.add_argument("--markdown", default=str(_REPO_ROOT / "eval" / "report.md"))
    parser.add_argument("--readme", default=str(_REPO_ROOT / "README.md"))
    parser.add_argument("--gold", default=str(_REPO_ROOT / "eval" / "gold" / "gold.json"))
    args = parser.parse_args(argv)

    report_path = Path(args.report)
    schema_path = Path(args.schema)
    md_path = Path(args.markdown)
    readme_path = Path(args.readme)
    gold_path = Path(args.gold)

    errors: list[str] = []
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"check_report: FAIL: cannot read report: {exc}", file=sys.stderr)
        return 1
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"check_report: FAIL: cannot read schema: {exc}", file=sys.stderr)
        return 1

    schema_errors = _validate(schema, report, "$", schema)
    if schema_errors:
        errors.extend(f"schema: {e}" for e in schema_errors)
        print(f"schema: FAIL ({len(schema_errors)} errors)")
        for err in schema_errors[:30]:
            print(f"  - {err}", file=sys.stderr)
    else:
        print("schema: OK")

    # Gold hash consistency (reproducibility).
    if gold_path.is_file():
        actual_sha = hashlib.sha256(gold_path.read_bytes()).hexdigest()
        if report.get("gold", {}).get("sha256") != actual_sha:
            errors.append(
                f"gold: report sha256 {report.get('gold', {}).get('sha256')} != file {actual_sha}"
            )
        else:
            print("gold sha256: OK")
    else:
        errors.append(f"gold: missing file {gold_path}")

    # report.md reconciliation.
    if md_path.is_file():
        md_text = md_path.read_text(encoding="utf-8")
        md_errors, md_checked = reconcile_markdown(report, md_text, "report.md")
        md_errors.extend(_check_llm_status(report, md_text, "report.md"))
        if md_errors:
            errors.extend(md_errors)
            print(f"report.md: FAIL ({len(md_errors)} issues)")
            for err in md_errors[:30]:
                print(f"  - {err}", file=sys.stderr)
        else:
            print(f"report.md: OK ({md_checked} metric rows reconciled)")
    else:
        errors.append(f"report.md: missing file {md_path}")

    # README.md optional reconciliation.
    if readme_path.is_file():
        readme_text = readme_path.read_text(encoding="utf-8")
        specs = _metric_specs(report)
        present = [
            spec for spec in specs if _extract_table_value(readme_text, spec["label"]) is not None
        ]
        if not present:
            print("README.md: present but no eval metric rows found (skipped)")
        else:
            # Reconcile only rows that actually exist in README.
            readme_errors: list[str] = []
            checked = 0
            for spec in present:
                cell = _extract_table_value(readme_text, spec["label"])
                assert cell is not None
                checked += 1
                if spec.get("skipped"):
                    if "skipped" not in cell:
                        readme_errors.append(
                            f"README.md: {spec['label']} should be skipped, got {cell!r}"
                        )
                    continue
                if spec.get("na"):
                    continue
                match = re.search(r"(\d+)\s*/\s*(\d+)", cell)
                if match is None:
                    readme_errors.append(
                        f"README.md: could not parse counts for {spec['label']}: {cell!r}"
                    )
                    continue
                if (int(match.group(1)), int(match.group(2))) != (
                    int(spec["num"]),
                    int(spec["den"]),
                ):
                    readme_errors.append(
                        f"README.md: {spec['label']} mismatch: README "
                        f"{match.group(1)}/{match.group(2)} vs report {spec['num']}/{spec['den']}"
                    )
            if readme_errors:
                errors.extend(readme_errors)
                print(f"README.md: FAIL ({len(readme_errors)} issues)")
                for err in readme_errors[:30]:
                    print(f"  - {err}", file=sys.stderr)
            else:
                print(f"README.md: OK ({checked} metric rows reconciled)")
    else:
        print(f"README.md: not present (skipped)")

    if errors:
        print(f"check_report: FAIL ({len(errors)} errors)", file=sys.stderr)
        return 1
    print("check_report: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
