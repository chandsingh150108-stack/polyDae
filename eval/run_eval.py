#!/usr/bin/env python3
"""Offline-first evaluation harness for polyDae (plan §11, contract §8).

Runs:
  E1 rule/gold consistency (oracle facts -> deterministic engine; sanity only)
  E2 profile normalization on the 30 synthetic notes (regex baseline; Ollama if available)
  E3 end-to-end decisions under oracle-accepted and auto-accept-valid proposals
  plus policy-citation coverage, retrieval recall@5, coverage matrix, and timings.

Never mutates ./data: all evaluation state lives in a temporary directory and is
removed on exit. No invented LLM results: if Ollama is unreachable or the model
is absent, E2/E3 LLM sections are explicitly marked unavailable/skipped.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import math
import platform
import re
import resource
import shutil
import sys
import tempfile
import time
from datetime import date, datetime, time as dtime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.audit.chain import append_event  # noqa: E402
from app.config import Settings  # noqa: E402
from app.db.connection import connect, init_db, transaction  # noqa: E402
from app.db.repository import Repository  # noqa: E402
from app.domain.errors import DomainError, SchemeClosed, StaleSource  # noqa: E402
from app.domain.models import (  # noqa: E402
    DISCLAIMER_VERSION,
    ENGINE_VERSION,
    FACT_FIELDS,
    DocumentUploadMeta,
    ManualFactCreate,
    ProfileCreate,
    SchemeId,
    SchemeStatus,
    canonical_json,
    decimal_str,
    format_timestamp,
    sha256_hex,
    utcnow,
    validate_fact_value,
)
from app.extraction import (  # noqa: E402
    SYSTEM_PROMPT,
    ExtractionError,
    LlmUnavailableError,
    OllamaClient,
    build_json_schema,
    normalize_note,
)
from app.ingestion import (  # noqa: E402
    ingest_extracted,
    inspect_and_extract,
    search_chunks,
    verify_policy_ref,
)
from app.rules.engine import decide  # noqa: E402
from app.rules.loader import (  # noqa: E402
    assert_not_stale,
    load_rule_envelopes,
    load_rules_for_scheme,
    load_schemes,
    verify_rule_set,
)
from app.services.policy import PolicyService, facts_etag  # noqa: E402

GOLD_PATH = _REPO_ROOT / "eval" / "gold" / "gold.json"
REPORT_JSON_PATH = _REPO_ROOT / "eval" / "report.json"
REPORT_MD_PATH = _REPO_ROOT / "eval" / "report.md"
MANIFEST_PATH = _REPO_ROOT / "sources" / "manifest.json"
RULES_DIR = _REPO_ROOT / "rules"
SCHEMES_DIR = _REPO_ROOT / "schemes"

EVAL_AS_OF = date(2026, 12, 23)
WILSON_Z = 1.959963984540054


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = math.ceil((q / 100.0) * len(ordered))
    index = min(max(rank - 1, 0), len(ordered) - 1)
    return round(ordered[index], 3)


def _latency_summary(values_ms: list[float]) -> dict[str, Any]:
    return {
        "n": len(values_ms),
        "method": "nearest-rank percentile",
        "p50_ms": _percentile(values_ms, 50.0),
        "p95_ms": _percentile(values_ms, 95.0),
    }


def _wilson_interval(k: int, n: int, z: float = WILSON_Z) -> dict[str, float]:
    if n <= 0:
        return {"lower": 0.0, "upper": 1.0}
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p)) / n + (z * z) / (4.0 * n * n))) / denom
    return {
        "lower": round(max(0.0, center - half), 6),
        "upper": round(min(1.0, center + half), 6),
    }


def _value_key(value: Any) -> tuple[str, Any]:
    if isinstance(value, Decimal):
        return ("decimal", decimal_str(value))
    if isinstance(value, bool):
        return ("bool", value)
    if isinstance(value, int):
        return ("int", value)
    if isinstance(value, str):
        return ("str", value)
    return ("other", repr(value))


def _validate_gold_entry_facts(entry: dict[str, Any]) -> dict[str, Any]:
    typed: dict[str, Any] = {}
    for field_path, raw in entry["facts"].items():
        typed[field_path] = validate_fact_value(field_path, raw)
    return typed


def load_gold(envelopes: dict[str, Any]) -> dict[str, Any]:
    gold = json.loads(GOLD_PATH.read_text(encoding="utf-8"))
    entries = gold.get("entries")
    if not isinstance(entries, list) or len(entries) != 30:
        raise ValueError("gold_must_have_30_entries")
    ids = [e["id"] for e in entries]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate_gold_entry_id")
    idset = set(ids)
    by_slice: dict[str, int] = {}
    for entry in entries:
        sl = entry["slice"]
        by_slice[sl] = by_slice.get(sl, 0) + 1
        for field_path in entry["facts"]:
            if field_path not in FACT_FIELDS:
                raise ValueError(f"gold_unknown_field:{entry['id']}:{field_path}")
        if "paraphrase_of" in entry and entry["paraphrase_of"] not in idset:
            raise ValueError(f"gold_bad_paraphrase_ref:{entry['id']}")
        if entry["scheme"] not in ("PMEGP", "SUI", "SISFS"):
            raise ValueError(f"gold_bad_scheme:{entry['id']}")
    expected_counts = {
        "core_eligible": 8,
        "core_ineligible": 6,
        "core_needs_review": 3,
        "adversarial": 3,
        "paraphrase": 10,
    }
    if by_slice != expected_counts:
        raise ValueError(f"gold_slice_counts_mismatch:{by_slice}")

    rule_seen: dict[str, int] = {}
    for loc in gold.get("policy_locators", []):
        rid = loc["rule_id"]
        env = envelopes.get(rid)
        if env is None or len(env.policy_refs) != 1:
            raise ValueError(f"gold_locator_unknown_rule:{rid}")
        ref = env.policy_refs[0]
        checks = (
            loc["doc_id"] == ref.doc_id,
            loc["doc_version"] == ref.doc_version,
            int(loc["page"]) == int(ref.page),
            int(loc["start_char"]) == int(ref.start_char),
            int(loc["end_char"]) == int(ref.end_char),
            loc["quote_hash"] == ref.quote_hash,
        )
        if not all(checks):
            raise ValueError(f"gold_locator_mismatch:{rid}")
        rule_seen[rid] = rule_seen.get(rid, 0) + 1
    if set(rule_seen) != set(envelopes) or any(v != 1 for v in rule_seen.values()):
        raise ValueError("gold_locators_must_cover_all_rules_once")
    return gold


def setup_database(tmp_dir: Path, settings: Settings) -> dict[str, Any]:
    data_dir = Path(settings.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    documents_dir = data_dir / "documents"
    documents_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    init_report = init_db(Path(settings.db_path))
    envelopes = load_rule_envelopes(settings.rules_dir)
    schemes = load_schemes(settings.schemes_dir)
    verify_rule_set(envelopes, schemes)
    conn = connect(Path(settings.db_path))
    repo = Repository(conn)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    ingested: dict[str, dict[str, Any]] = {}
    for entry in manifest["sources"]:
        source_id = str(entry["source_id"])
        raw = (_REPO_ROOT / entry["demo_excerpt"]).read_bytes()
        if sha256_hex(raw) != entry["demo_sha256"]:
            raise ValueError(f"demo_sha256_mismatch:{source_id}")
        pages = inspect_and_extract(
            raw,
            filename=Path(str(entry["demo_excerpt"])).name,
            content_type="text/plain",
        )
        stored_path = documents_dir / f"{source_id}.bin"
        stored_path.write_bytes(raw)
        try:
            stored_path.chmod(0o600)
        except OSError:
            pass
        as_of = date.fromisoformat(str(entry["as_of"]))
        now_doc = datetime.combine(as_of, dtime(0, 0, 0), tzinfo=timezone.utc)
        meta = DocumentUploadMeta(
            title=str(entry["title"]),
            source_url=str(entry["source_url"]),
            license=str(entry["license"]),
            as_of=as_of,
        )
        with transaction(conn):
            doc = ingest_extracted(
                repo,
                conn,
                doc_id=source_id,
                meta=meta,
                pages=pages,
                stored_path=str(stored_path),
                now=now_doc,
                verified_at=as_of,
                mime="text/plain",
                manifest_id=source_id,
            )
            append_event(
                conn,
                type="document.ingested",
                actor="eval",
                entity_refs={"doc_id": source_id},
                payload={
                    "doc_id": source_id,
                    "doc_version": doc.current.doc_version,
                    "sha256": doc.current.sha256,
                },
                ts=now_doc,
            )
        ingested[source_id] = {
            "doc_version": doc.current.doc_version,
            "sha256": doc.current.sha256,
            "verified_at": as_of.isoformat(),
        }

    for rid, env in envelopes.items():
        for ref in env.policy_refs:
            info = ingested.get(ref.doc_id)
            if info is None:
                raise ValueError(f"rule_doc_missing:{rid}:{ref.doc_id}")
            if info["doc_version"] != ref.doc_version:
                raise ValueError(f"rule_doc_version_mismatch:{rid}")
    return {
        "conn": conn,
        "repo": repo,
        "manifest": manifest,
        "ingested": ingested,
        "envelopes": envelopes,
        "schemes": schemes,
        "init_report": init_report,
    }


def _parse_int_amount(token: str) -> int:
    digits = re.sub(r"[,\s]", "", token)
    if not digits.isdigit():
        raise ValueError("invalid_amount")
    return int(digits)


def _regex_extract_fields(note: str) -> dict[str, Any]:
    text = note.strip()
    fields: dict[str, Any] = {}

    m = re.search(r"\bag(?:e|ed)\s*(?:is|of|:)?\s*(\d{1,3})\b", text, re.I)
    if m:
        fields["age"] = int(m.group(1))
    else:
        m = re.search(r"\b(\d{1,3})[ -]years?[ -]old\b", text, re.I)
        if m:
            fields["age"] = int(m.group(1))

    if re.search(r"\bsc[/\- ]?st\b|\bscheduled\s+(?:caste|tribe)\b", text, re.I):
        fields["applicant_category"] = "sc_st"
    elif re.search(r"\bwoman\b|\bwomen\b|\bfemale\b", text, re.I):
        fields["applicant_category"] = "woman"
    elif re.search(r"\bgeneral\b", text, re.I):
        fields["applicant_category"] = "general"

    if re.search(
        r"non[-\s]?individual|private\s+limited|pvt\.?\s+ltd|\bllp\b|partnership|\bcompany\b",
        text,
        re.I,
    ):
        fields["entity_type"] = "non_individual"
    elif re.search(r"\bindividual\b", text, re.I):
        fields["entity_type"] = "individual"

    m = re.search(r"\b(manufacturing|service|trading)\b", text, re.I)
    if m:
        fields["sector"] = m.group(1).lower()

    type_matches = list(re.finditer(r"\b(new|expansion|upgrade)\b", text, re.I))
    if type_matches:
        fields["project_type"] = type_matches[0].group(1).lower()

    m = re.search(
        r"project\s+cost(?:\s+of|\s+is|\s*[:=])?\s*(?:INR|Rs\.?)?\s*([0-9][0-9,]*)",
        text,
        re.I,
    )
    if m:
        fields["project_cost_inr"] = _parse_int_amount(m.group(1))

    if re.search(r"\bno\s+formal\s+education\b|\bno\s+education\b|\buneducated\b", text, re.I):
        fields["education_level"] = "none"
    else:
        m = re.search(r"\bclass[ _-]?(12|10|8)\b|\b(12|10|8)(?:th|st|nd|rd)\b", text, re.I)
        if m:
            level = m.group(1) or m.group(2)
            fields["education_level"] = f"class_{level}"
        elif re.search(r"\bgraduate\b|\bgraduation\b|\bdegree\b", text, re.I):
            fields["education_level"] = "graduate"

    if re.search(
        r"(?:no|not|never)[^.;]{0,50}family[^.;]{0,50}(?:availed|assistance|taken)",
        text,
        re.I,
    ) or re.search(
        r"family[^.;]{0,50}(?:has\s+not|have\s+not|did\s+not|never)[^.;]{0,50}(?:availed|assistance|taken)",
        text,
        re.I,
    ):
        fields["family_availed_pmegp"] = False
    elif re.search(
        r"family[^.;]{0,50}(?:has\s+availed|availed|taken)", text, re.I
    ):
        fields["family_availed_pmegp"] = True

    if re.search(r"\bnot\b[^.;]{0,20}udyam|\bwithout\b[^.;]{0,20}udyam", text, re.I):
        fields["udyam_registered"] = False
    elif re.search(r"\budyam\b", text, re.I):
        fields["udyam_registered"] = True

    if re.search(
        r"\bnot\b\s+(?:a\s+|an\s+|on\s+)?(?:the\s+)?negative[-\s]?list",
        text,
        re.I,
    ):
        fields["activity_on_negative_list"] = False
    elif re.search(r"negative[-\s]?list", text, re.I):
        fields["activity_on_negative_list"] = True

    if re.search(
        r"judgement\s+is\s+unclear|judgement\s+unclear|unresolved\s+adverse|adverse\s+judgement\s+ambiguity",
        text,
        re.I,
    ):
        fields["pmegp_judgement_clear"] = False
    elif re.search(
        r"judgement\s+(?:is\s+)?clear|no\s+adverse\s+(?:default|judgement)|without\s+adverse|no\s+known\s+adverse",
        text,
        re.I,
    ):
        fields["pmegp_judgement_clear"] = True

    if re.search(
        r"not\s+a\s+first[-\s]?time|not\s+first[-\s]?time|second\s+venture|existing\s+venture",
        text,
        re.I,
    ):
        fields["first_time_venture"] = False
    elif re.search(
        r"first[-\s]?time\s+venture|first\s+venture|first-time\s+entrepreneur",
        text,
        re.I,
    ):
        fields["first_time_venture"] = True

    if re.search(
        r"\b(?:no|never|not)\b[^.;]{0,30}(?:bank\s+default|defaulted|defaulter)",
        text,
        re.I,
    ):
        fields["defaulted_to_bank"] = False
    elif re.search(
        r"defaulted\s+to\s+(?:a\s+)?bank|bank\s+defaulter|has\s+defaulted", text, re.I
    ):
        fields["defaulted_to_bank"] = True

    m = re.search(
        r"loan(?:\s+amount)?(?:\s+is|\s+of)?\s*(?:INR|Rs\.?)?\s*([0-9][0-9,]*)",
        text,
        re.I,
    )
    if m:
        fields["loan_amount_inr"] = _parse_int_amount(m.group(1))

    m = re.search(
        r"own\s+contribution(?:\s*(?:is|of|:))?\s*([0-9]+(?:\.[0-9]+)?)\s*(?:%|percent)",
        text,
        re.I,
    )
    if m:
        fields["own_contribution_pct"] = m.group(1)
    else:
        m = re.search(
            r"([0-9]+(?:\.[0-9]+)?)\s*(?:%|percent)\s+own\s+contribution", text, re.I
        )
        if m:
            fields["own_contribution_pct"] = m.group(1)

    if "qualifying_promoter_control_pct" not in fields:
        m = re.search(
            r"promoter[^.;]*?([0-9]+(?:\.[0-9]+)?)\s*(?:%|percent)", text, re.I
        )
        if not m:
            m = re.search(
                r"([0-9]+(?:\.[0-9]+)?)\s*(?:%|percent)\s*(?:shareholding|control|promoter)",
                text,
                re.I,
            )
        if m:
            fields["qualifying_promoter_control_pct"] = m.group(1)

    return fields


def strict_validate_payload_json(content: str) -> tuple[dict[str, Any] | None, str | None]:
    try:
        parsed = json.loads(content)
    except (TypeError, ValueError):
        return None, "json_parse_error"
    if not isinstance(parsed, dict):
        return None, "invalid_root"
    if set(parsed.keys()) != {"fields"}:
        return None, "invalid_root_keys"
    raw_fields = parsed.get("fields")
    if not isinstance(raw_fields, dict):
        return None, "invalid_fields"
    validated: dict[str, Any] = {}
    for key, raw_value in raw_fields.items():
        if not isinstance(key, str) or key not in FACT_FIELDS:
            return None, "unknown_field"
        try:
            validated[key] = validate_fact_value(key, raw_value)
        except ValueError:
            return None, "invalid_value"
    return validated, None


def run_regex_extraction(entry: dict[str, Any]) -> dict[str, Any]:
    fields_raw = _regex_extract_fields(entry["applicant_note"])
    error = None
    for key, value in list(fields_raw.items()):
        try:
            fields_raw[key] = validate_fact_value(key, value)
        except ValueError:
            error = f"invalid_field_value:{key}"
            break
    payload_json = canonical_json({"fields": fields_raw})
    validated, validation_error = strict_validate_payload_json(payload_json)
    if validated is None:
        return {
            "fields": {},
            "schema_valid": False,
            "schema_error": error or validation_error,
        }
    ordered = {k: validated[k] for k in FACT_FIELDS if k in validated}
    return {
        "fields": ordered,
        "schema_valid": True,
        "schema_error": None,
    }


def run_e1(
    gold: dict[str, Any],
    envelopes: dict[str, Any],
    schemes: dict[Any, Any],
    verified_map: dict[tuple[str, str], date],
    settings: Settings,
) -> dict[str, Any]:
    mismatches = 0
    details: list[dict[str, Any]] = []
    gate_checks = {"scheme_closed": 0, "stale_source": 0}
    fixtures_engine = 0
    for entry in gold["entries"]:
        eid = entry["id"]
        scheme = SchemeId(entry["scheme"])
        gate = entry.get("expected_gate")
        if gate == "scheme_closed":
            fixture_ok = (
                scheme in schemes
                and schemes[scheme].status is SchemeStatus.closed
                and load_rules_for_scheme(scheme, settings.rules_dir) == []
            )
            gate_checks["scheme_closed"] += 1
            if not fixture_ok:
                mismatches += 1
                details.append({"id": eid, "type": "gate", "expected": "scheme_closed", "observed": "not_closed"})
            continue
        if gate == "stale_source":
            as_of = date.fromisoformat(entry["profile"]["as_of"])
            observed_stale = False
            try:
                for rule in load_rules_for_scheme(scheme, settings.rules_dir):
                    assert_not_stale(
                        rule, as_of, verified_map, ttl_days=settings.source_ttl_days
                    )
            except StaleSource:
                observed_stale = True
            gate_checks["stale_source"] += 1
            if not observed_stale:
                mismatches += 1
                details.append({"id": eid, "type": "gate", "expected": "stale_source", "observed": "fresh"})
            continue

        fixtures_engine += 1
        typed_facts = _validate_gold_entry_facts(entry)
        rules = load_rules_for_scheme(scheme, settings.rules_dir)
        evaluation = decide(rules, typed_facts)
        observed_outcome = evaluation.outcome.value
        observed_statuses = {
            result.rule_id: result.status.value for result in evaluation.rule_results
        }
        observed_missing = sorted(evaluation.eligibility_missing_paths)
        problems: list[str] = []
        if observed_outcome != entry["expected_outcome"]:
            problems.append(
                f"outcome expected={entry['expected_outcome']} observed={observed_outcome}"
            )
        if observed_statuses != entry["expected_rule_statuses"]:
            problems.append(
                f"rule_statuses expected={entry['expected_rule_statuses']} observed={observed_statuses}"
            )
        if observed_missing != sorted(entry["expected_missing"]):
            problems.append(
                f"missing expected={sorted(entry['expected_missing'])} observed={observed_missing}"
            )
        if problems:
            mismatches += 1
            details.append({"id": eid, "type": "engine", "problems": problems})

    return {
        "fixtures": len(gold["entries"]),
        "engine_fixtures": fixtures_engine,
        "mismatches": mismatches,
        "expected_mismatches": 0,
        "sanity_only": True,
        "gate_checks": gate_checks,
        "mismatch_details": details,
    }


def score_normalization(
    gold: dict[str, Any], predictions: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    required_total = 0
    matched = 0
    missing = 0
    extra = 0
    wrong = 0
    schema_valid = 0
    schema_invalid_ids: list[str] = []
    per_entry: dict[str, dict[str, Any]] = {}
    for entry in gold["entries"]:
        eid = entry["id"]
        pred = predictions[eid]
        if pred["schema_valid"]:
            schema_valid += 1
        else:
            schema_invalid_ids.append(eid)
        gold_typed = _validate_gold_entry_facts(entry)
        pred_fields = pred["fields"] if pred["schema_valid"] else {}
        g_keys = set(gold_typed)
        p_keys = set(pred_fields)
        required_total += len(g_keys)
        matched += sum(
            1
            for key in g_keys & p_keys
            if _value_key(gold_typed[key]) == _value_key(pred_fields[key])
        )
        missing += len(g_keys - p_keys)
        extra += len(p_keys - g_keys)
        wrong += sum(
            1
            for key in g_keys & p_keys
            if _value_key(gold_typed[key]) != _value_key(pred_fields[key])
        )
        per_entry[eid] = {
            "schema_valid": pred["schema_valid"],
            "gold_fields": len(g_keys),
            "predicted_fields": len(p_keys),
            "missing": sorted(g_keys - p_keys),
            "extra": sorted(p_keys - g_keys),
        }
    denom = required_total
    return {
        "notes_total": len(gold["entries"]),
        "schema_valid_jobs": schema_valid,
        "schema_invalid_jobs": len(gold["entries"]) - schema_valid,
        "schema_invalid_ids": schema_invalid_ids,
        "required_fields_total": required_total,
        "matched_fields": matched,
        "field_exact_match": round(matched / denom, 6) if denom else None,
        "missing_fields": missing,
        "extra_fields": extra,
        "wrong_value_fields": wrong,
        "per_entry": per_entry,
    }


def run_e2_regex(gold: dict[str, Any]) -> tuple[dict[str, Any], dict[str, dict[str, Any]], list[float]]:
    predictions: dict[str, dict[str, Any]] = {}
    timings_ms: list[float] = []
    for entry in gold["entries"]:
        start = time.perf_counter()
        pred = run_regex_extraction(entry)
        timings_ms.append((time.perf_counter() - start) * 1000.0)
        predictions[entry["id"]] = pred
    metrics = score_normalization(gold, predictions)
    metrics["normalizer"] = "regex"
    return metrics, predictions, timings_ms


class _CountingOllamaClient:
    def __init__(self, inner: OllamaClient) -> None:
        self._inner = inner
        self.calls = 0

    def preflight(self):
        return self._inner.preflight()

    def chat_json(self, messages: list[dict[str, str]], schema: dict[str, object]) -> str:
        self.calls += 1
        return self._inner.chat_json(messages, schema)


def run_e2_llm(
    gold: dict[str, Any], client: OllamaClient
) -> tuple[dict[str, Any] | None, dict[str, dict[str, Any]] | None, list[float], str | None]:
    wrapper = _CountingOllamaClient(client)
    predictions: dict[str, dict[str, Any]] = {}
    timings_ms: list[float] = []
    repairs_observed = 0
    chat_calls_total = 0
    invalid_error_ids: list[str] = []
    for entry in gold["entries"]:
        eid = entry["id"]
        before_calls = wrapper.calls
        start = time.perf_counter()
        try:
            proposed = normalize_note(entry["applicant_note"], wrapper, max_repairs=1)  # type: ignore[arg-type]
            fields = {fact.field_path: fact.value for fact in proposed}
            predictions[eid] = {
                "fields": fields,
                "schema_valid": True,
                "schema_error": None,
            }
        except ExtractionError as exc:
            if exc.code == "llm_unavailable":
                return None, None, timings_ms, "llm_unavailable"
            predictions[eid] = {
                "fields": {},
                "schema_valid": False,
                "schema_error": exc.code,
            }
            invalid_error_ids.append(eid)
        timings_ms.append((time.perf_counter() - start) * 1000.0)
        calls_for_note = wrapper.calls - before_calls
        chat_calls_total += calls_for_note
        if calls_for_note > 1:
            repairs_observed += 1

    metrics = score_normalization(gold, predictions)
    metrics["normalizer"] = "llm"
    metrics["chat_calls_total"] = chat_calls_total
    metrics["repairs_observed"] = repairs_observed
    metrics["invalid_output_jobs"] = len(invalid_error_ids)
    metrics["invalid_output_ids"] = invalid_error_ids
    return metrics, predictions, timings_ms, None


def _expected_label(entry: dict[str, Any]) -> str:
    return entry.get("expected_gate") or entry["expected_outcome"]


def _make_profile_and_facts(
    service: PolicyService,
    *,
    label: str,
    entry: dict[str, Any],
    facts: dict[str, Any],
) -> str:
    scheme = SchemeId(entry["scheme"])
    as_of = date.fromisoformat(entry["profile"]["as_of"])
    profile = service.create_profile(
        ProfileCreate(
            synthetic_label=label,
            scheme=scheme,
            state=entry["profile"]["state"],
            as_of=as_of,
        )
    )
    for field_path in sorted(facts):
        current = service.list_facts(profile.profile_id)
        try:
            service.add_manual_fact(
                profile.profile_id,
                ManualFactCreate(field_path=field_path, value=facts[field_path]),
                if_match=facts_etag(current),
            )
        except SchemeClosed:
            # Closed/archived schemes are read-only at the API layer; skip facts
            # so the decision call can exercise the expected scheme_closed gate.
            break
    return profile.profile_id


def _create_decision_label(
    service: PolicyService, profile_id: str, idempotency_key: str
) -> tuple[str, dict[str, Any] | None]:
    try:
        decision = service.create_decision(profile_id, idempotency_key=idempotency_key)
        return decision.outcome.value, decision.model_dump(mode="json")
    except SchemeClosed:
        return "scheme_closed", None
    except StaleSource:
        return "stale_source", None
    except DomainError as exc:
        return f"error:{exc.code}", None


def run_e3_oracle(
    service: PolicyService, gold: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[float]]:
    records: list[dict[str, Any]] = []
    decision_timings_ms: list[float] = []
    for index, entry in enumerate(gold["entries"], start=1):
        label = f"SYN-EVAL-ORA-{index:02d}"
        typed_facts = _validate_gold_entry_facts(entry)
        profile_id = _make_profile_and_facts(
            service, label=label, entry=entry, facts=typed_facts
        )
        start = time.perf_counter()
        observed, _payload = _create_decision_label(
            service, profile_id, f"eval-oracle-{entry['id']}"
        )
        decision_timings_ms.append((time.perf_counter() - start) * 1000.0)
        records.append(
            {
                "id": entry["id"],
                "expected": _expected_label(entry),
                "observed": observed,
                "expected_outcome": entry["expected_outcome"],
                "expected_gate": entry.get("expected_gate"),
            }
        )
    return records, decision_timings_ms


def run_e3_auto(
    service: PolicyService,
    gold: dict[str, Any],
    predictions: dict[str, dict[str, Any]],
    *,
    policy_code: str,
) -> tuple[list[dict[str, Any]], list[float]]:
    records: list[dict[str, Any]] = []
    decision_timings_ms: list[float] = []
    for index, entry in enumerate(gold["entries"], start=1):
        eid = entry["id"]
        pred = predictions[eid]
        accepted_fields = pred["fields"] if pred["schema_valid"] else {}
        label = f"SYN-EVAL-{policy_code}-{index:02d}"
        profile_id = _make_profile_and_facts(
            service, label=label, entry=entry, facts=accepted_fields
        )
        start = time.perf_counter()
        observed, _payload = _create_decision_label(
            service, profile_id, f"eval-{policy_code.lower()}-{eid}"
        )
        decision_timings_ms.append((time.perf_counter() - start) * 1000.0)
        records.append(
            {
                "id": eid,
                "expected": _expected_label(entry),
                "observed": observed,
                "expected_outcome": entry["expected_outcome"],
                "expected_gate": entry.get("expected_gate"),
            }
        )
    return records, decision_timings_ms


def score_policy(records: list[dict[str, Any]], total_n: int) -> dict[str, Any]:
    exact = sum(1 for r in records if r["observed"] == r["expected"])
    terminal_errors = [
        r
        for r in records
        if r["observed"] in ("eligible", "ineligible") and r["observed"] != r["expected"]
    ]
    predicted_nr = [r for r in records if r["observed"] == "needs_review"]
    tp_nr = [r for r in predicted_nr if r["expected"] == "needs_review"]
    expected_terminal = [
        r for r in records if r["expected"] in ("eligible", "ineligible")
    ]
    over_abstain = [
        r for r in expected_terminal if r["observed"] == "needs_review"
    ]
    gates_expected = [
        r for r in records if r["expected"] in ("scheme_closed", "stale_source")
    ]
    gates_matched = [r for r in gates_expected if r["observed"] == r["expected"]]
    k = len(terminal_errors)
    ci = _wilson_interval(k, total_n)
    zero_ci = _wilson_interval(0, total_n)
    return {
        "n": total_n,
        "exact_matches": exact,
        "exact_outcome_accuracy": round(exact / total_n, 6) if total_n else None,
        "terminal_errors": k,
        "terminal_error_rate": round(k / total_n, 6) if total_n else None,
        "terminal_error_wilson_95_ci": ci,
        "terminal_error_ids": [r["id"] for r in terminal_errors],
        "zero_terminal_errors_wilson_upper_bound_95": zero_ci["upper"],
        "needs_review": {
            "predicted": len(predicted_nr),
            "true_positives": len(tp_nr),
            "precision": round(len(tp_nr) / len(predicted_nr), 6)
            if predicted_nr
            else None,
        },
        "over_abstention": {
            "expected_terminal": len(expected_terminal),
            "predicted_needs_review": len(over_abstain),
            "rate": round(len(over_abstain) / len(expected_terminal), 6)
            if expected_terminal
            else None,
            "ids": [r["id"] for r in over_abstain],
        },
        "gates": {
            "expected": len(gates_expected),
            "matched": len(gates_matched),
        },
        "incorrect_ids": [
            r["id"] for r in records if r["observed"] != r["expected"]
        ],
    }


def paraphrase_agreement(
    records: list[dict[str, Any]], gold: dict[str, Any]
) -> dict[str, Any]:
    by_id = {r["id"]: r["observed"] for r in records}
    matches = 0
    total = 0
    mismatches: list[dict[str, str]] = []
    for entry in gold["entries"]:
        if entry["slice"] != "paraphrase":
            continue
        total += 1
        base_id = entry["paraphrase_of"]
        pid = entry["id"]
        if by_id.get(pid) == by_id.get(base_id):
            matches += 1
        else:
            mismatches.append(
                {
                    "paraphrase_id": pid,
                    "base_id": base_id,
                    "paraphrase_observed": str(by_id.get(pid)),
                    "base_observed": str(by_id.get(base_id)),
                }
            )
    return {
        "total": total,
        "matches": matches,
        "agreement": round(matches / total, 6) if total else None,
        "mismatches": mismatches,
    }


def policy_citation_coverage(
    conn,
    repo: Repository,
    envelopes: dict[str, Any],
    settings: Settings,
) -> dict[str, Any]:
    verified_map = repo.verified_at_map()
    pages_cache: dict[tuple[str, str], list[str]] = {}
    by_rule: dict[str, dict[str, Any]] = {}
    total = 0
    verified = 0
    for rule_id in sorted(envelopes):
        env = envelopes[rule_id]
        rule_total = 0
        rule_verified = 0
        failures: list[str] = []
        for ref in env.policy_refs:
            total += 1
            rule_total += 1
            key = (ref.doc_id, ref.doc_version)
            pages = pages_cache.get(key)
            if pages is None:
                pages = repo.get_pages(ref.doc_id, ref.doc_version)
                pages_cache[key] = pages
            verified_at = verified_map.get(key)
            try:
                verify_policy_ref(
                    ref,
                    doc_id=ref.doc_id,
                    doc_version=ref.doc_version,
                    pages=pages,
                    verified_at=verified_at,
                    as_of=EVAL_AS_OF,
                    ttl_days=settings.source_ttl_days,
                    rule_id=rule_id,
                    rule_version=env.version,
                )
                verified += 1
                rule_verified += 1
            except Exception as exc:
                failures.append(str(exc))
        by_rule[rule_id] = {
            "scheme": env.scheme.value,
            "refs": rule_total,
            "verified": rule_verified,
            "failures": failures,
        }
    return {
        "as_of": EVAL_AS_OF.isoformat(),
        "total_refs": total,
        "verified_refs": verified,
        "coverage": round(verified / total, 6) if total else None,
        "by_rule": by_rule,
    }


def retrieval_recall_at_5(
    conn,
    envelopes: dict[str, Any],
) -> dict[str, Any]:
    k = 5
    by_rule: dict[str, dict[str, Any]] = {}
    total = 0
    hits_count = 0
    for rule_id in sorted(envelopes):
        env = envelopes[rule_id]
        rule_total = 0
        rule_hits = 0
        for ref in env.policy_refs:
            total += 1
            rule_total += 1
            query = ref.paragraph
            hits = search_chunks(conn, query, k=k)
            found = False
            for hit in hits:
                if (
                    hit.doc_id != ref.doc_id
                    or hit.doc_version != ref.doc_version
                    or int(hit.page) != int(ref.page)
                ):
                    continue
                row = conn.execute(
                    "SELECT start_char, end_char FROM chunks WHERE chunk_id = ?",
                    (hit.chunk_id,),
                ).fetchone()
                if row is None:
                    continue
                if int(row["start_char"]) <= int(ref.start_char) and int(
                    row["end_char"]
                ) >= int(ref.end_char):
                    found = True
                    break
            if found:
                hits_count += 1
                rule_hits += 1
        by_rule[rule_id] = {
            "scheme": env.scheme.value,
            "spans": rule_total,
            "hits_at_5": rule_hits,
        }
    return {
        "k": k,
        "total_spans": total,
        "hits_at_5": hits_count,
        "recall_at_5": round(hits_count / total, 6) if total else None,
        "by_rule": by_rule,
        "limitation": "Demo excerpts are short enough to fit in one chunk per page, so recall@5 is trivially 1.0 on this corpus and is not discriminative.",
    }


def build_report_coverage_matrix(
    gold: dict[str, Any], envelopes: dict[str, Any]
) -> dict[str, Any]:
    declared = gold.get("coverage_matrix", {})
    rules_out: dict[str, Any] = {}
    for rule_id in sorted(envelopes):
        status_map: dict[str, list[str]] = {"pass": [], "fail": [], "unknown": []}
        for entry in gold["entries"]:
            status = entry.get("expected_rule_statuses", {}).get(rule_id)
            if status in status_map:
                status_map[status].append(entry["id"])
        rules_out[rule_id] = {
            "scheme": envelopes[rule_id].scheme.value,
            "expected_status_counts": {k: len(v) for k, v in status_map.items()},
            "covered_by": status_map,
            "declared_branches": declared.get("rules", {})
            .get(rule_id, {})
            .get("branches", []),
        }
    return {
        "rules": rules_out,
        "gates": declared.get("gates", {}),
        "adversarial_classes": declared.get("adversarial_classes", {}),
        "boundaries": declared.get("boundaries", []),
    }


def _pkg_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def environment_pins(
    gold: dict[str, Any],
    envelopes: dict[str, Any],
    settings: Settings,
    *,
    llm_info: dict[str, Any],
) -> dict[str, Any]:
    gold_bytes = GOLD_PATH.read_bytes()
    versions = sorted({env.version for env in envelopes.values()})
    return {
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "app_version": "0.1.0",
        "engine_version": ENGINE_VERSION,
        "disclaimer_version": DISCLAIMER_VERSION,
        "rule_set_version": versions[0] if len(versions) == 1 else versions,
        "rule_versions": {rid: envelopes[rid].version for rid in sorted(envelopes)},
        "scheme_files_sha256": {
            p.name: sha256_hex(p.read_bytes()) for p in sorted(SCHEMES_DIR.glob("*.json"))
        },
        "rules_files_sha256": {
            f"{p.parent.name}/{p.name}": sha256_hex(p.read_bytes())
            for p in sorted(RULES_DIR.glob("*/*.json"))
        },
        "manifest_sha256": sha256_hex(MANIFEST_PATH.read_bytes()),
        "gold_sha256": sha256_hex(gold_bytes),
        "prompt_sha256": sha256_hex(SYSTEM_PROMPT),
        "json_schema_sha256": sha256_hex(canonical_json(build_json_schema())),
        "deterministic_seed": 0,
        "ollama_model": settings.ollama_model,
        "ollama_base_url": settings.ollama_base_url,
        "ollama_version_pin": settings.ollama_version_pin or None,
        "model_digest_pin": settings.model_digest_pin or None,
        "llm_preflight": llm_info,
        "packages": {
            name: _pkg_version(name)
            for name in ("fastapi", "pydantic", "httpx", "pypdf", "pytest")
        },
    }


def _pct(num: int, den: int) -> str:
    if den <= 0:
        return "n/a"
    return f"{(num / den) * 100:.1f}%"


def _count_cell(num: int, den: int) -> str:
    return f"{num} / {den} ({_pct(num, den)})"


def render_markdown(report: dict[str, Any]) -> str:
    e1 = report["e1"]
    e2 = report["e2"]["normalizers"]
    e3 = report["e3"]["policies"]
    citations = report["policy_citations"]
    retrieval = report["retrieval"]
    oracle = e3["oracle_accepted"]
    auto_regex = e3["auto_accept_regex"]
    auto_llm = e3["auto_accept_llm"]
    para_oracle = report["e3"]["paraphrase_agreement"]["oracle_accepted"]
    para_regex = report["e3"]["paraphrase_agreement"]["auto_accept_regex"]
    regex_m = e2["regex"]
    llm_m = e2.get("llm", {}).get("metrics") if isinstance(e2.get("llm"), dict) else None
    lines: list[str] = []
    lines.append("# polyDae evaluation report")
    lines.append("")
    lines.append(f"Generated: {report['generated_at']}")
    lines.append("")
    lines.append(f"LLM status: **{report['llm_status']}**")
    lines.append("")
    lines.append(
        "Gold set: 20 core synthetic profiles (8 eligible, 6 ineligible including "
        "2 near-threshold, 3 needs_review missing/conflicting/stale, 3 adversarial) "
        "+ 10 paraphrase notes = 30 inputs. Single annotator (disclosed), synthetic "
        "labels only, no real PII, labels frozen 2026-12-23. All thresholds are "
        "report-only. n=30 is directional; this is not model accuracy or legal validation."
    )
    lines.append("")
    lines.append(
        f"Gold SHA-256: `{report['gold']['sha256']}` · "
        f"manifest SHA-256: `{report['environment']['manifest_sha256']}` · "
        f"rule set: `{report['environment']['rule_set_version']}` · "
        f"engine: `{report['environment']['engine_version']}`"
    )
    lines.append("")
    lines.append("## Key metrics")
    lines.append("")
    lines.append("| Metric | Observed |")
    lines.append("| --- | --- |")
    lines.append(
        f"| E1 consistency mismatches | {_count_cell(e1['mismatches'], e1['fixtures'])} |"
    )
    lines.append(
        f"| E2 regex field exact match | {_count_cell(regex_m['matched_fields'], regex_m['required_fields_total'])} |"
    )
    lines.append(
        f"| E2 regex schema validity | {_count_cell(regex_m['schema_valid_jobs'], regex_m['notes_total'])} |"
    )
    if llm_m is not None:
        lines.append(
            f"| E2 LLM field exact match | {_count_cell(llm_m['matched_fields'], llm_m['required_fields_total'])} |"
        )
        lines.append(
            f"| E2 LLM schema validity | {_count_cell(llm_m['schema_valid_jobs'], llm_m['notes_total'])} |"
        )
    else:
        lines.append(
            f"| E2 LLM field exact match | skipped (llm_status={report['llm_status']}) |"
        )
        lines.append(
            f"| E2 LLM schema validity | skipped (llm_status={report['llm_status']}) |"
        )
    lines.append(
        f"| E3 oracle-accepted exact outcome | {_count_cell(oracle['exact_matches'], oracle['n'])} |"
    )
    lines.append(
        f"| E3 oracle-accepted terminal errors | {_count_cell(oracle['terminal_errors'], oracle['n'])} |"
    )
    lines.append(
        f"| E3 auto-accept regex exact outcome | {_count_cell(auto_regex['exact_matches'], auto_regex['n'])} |"
    )
    lines.append(
        f"| E3 auto-accept regex terminal errors | {_count_cell(auto_regex['terminal_errors'], auto_regex['n'])} |"
    )
    ci = auto_regex["terminal_error_wilson_95_ci"]
    lines.append(
        f"| E3 auto-accept regex terminal error Wilson 95% CI | [{ci['lower']:.4f}, {ci['upper']:.4f}] (n=30 directional) |"
    )
    if auto_llm.get("status") == "completed" and auto_llm.get("metrics"):
        m = auto_llm["metrics"]
        lines.append(
            f"| E3 auto-accept LLM exact outcome | {_count_cell(m['exact_matches'], m['n'])} |"
        )
        lines.append(
            f"| E3 auto-accept LLM terminal errors | {_count_cell(m['terminal_errors'], m['n'])} |"
        )
    else:
        lines.append(
            f"| E3 auto-accept LLM exact outcome | skipped (llm_status={report['llm_status']}) |"
        )
        lines.append(
            f"| E3 auto-accept LLM terminal errors | skipped (llm_status={report['llm_status']}) |"
        )
    nr_oracle = oracle["needs_review"]
    if nr_oracle["precision"] is None:
        nr_cell = f"n/a (predicted={nr_oracle['predicted']})"
    else:
        nr_cell = f"{nr_oracle['true_positives']} / {nr_oracle['predicted']} ({nr_oracle['precision'] * 100:.1f}%)"
    lines.append(f"| Needs-review precision (oracle) | {nr_cell} |")
    oa_oracle = oracle["over_abstention"]
    lines.append(
        f"| Over-abstention (oracle) | {_count_cell(oa_oracle['predicted_needs_review'], oa_oracle['expected_terminal'])} |"
    )
    nr_regex = auto_regex["needs_review"]
    if nr_regex["precision"] is None:
        nr_reg_cell = f"n/a (predicted={nr_regex['predicted']})"
    else:
        nr_reg_cell = f"{nr_regex['true_positives']} / {nr_regex['predicted']} ({nr_regex['precision'] * 100:.1f}%)"
    lines.append(f"| Needs-review precision (auto-accept regex) | {nr_reg_cell} |")
    oa_regex = auto_regex["over_abstention"]
    lines.append(
        f"| Over-abstention (auto-accept regex) | {_count_cell(oa_regex['predicted_needs_review'], oa_regex['expected_terminal'])} |"
    )
    lines.append(
        f"| Policy citation coverage | {_count_cell(citations['verified_refs'], citations['total_refs'])} |"
    )
    lines.append(
        f"| Retrieval recall@5 | {_count_cell(retrieval['hits_at_5'], retrieval['total_spans'])} |"
    )
    lines.append(
        f"| Paraphrase agreement (oracle) | {_count_cell(para_oracle['matches'], para_oracle['total'])} |"
    )
    lines.append(
        f"| Paraphrase agreement (auto-accept regex) | {_count_cell(para_regex['matches'], para_regex['total'])} |"
    )
    lines.append("")
    lines.append(
        f"Wilson note: observed auto-accept regex terminal errors = "
        f"{auto_regex['terminal_errors']}/{auto_regex['n']}; Wilson 95% CI "
        f"[{ci['lower']:.4f}, {ci['upper']:.4f}]. At n=30, even 0/30 has a 95% "
        f"Wilson upper bound of about {auto_regex['zero_terminal_errors_wilson_upper_bound_95'] * 100:.1f}%; "
        "do not claim zero terminal errors by construction."
    )
    lines.append("")
    lines.append("## E1 rule/gold consistency (sanity only)")
    lines.append("")
    lines.append(
        f"- Fixtures: {e1['fixtures']} ({e1['engine_fixtures']} evaluated by the engine; "
        f"gate checks: scheme_closed={e1['gate_checks']['scheme_closed']}, "
        f"stale_source={e1['gate_checks']['stale_source']})"
    )
    lines.append(f"- Mismatches: {e1['mismatches']} (expected {e1['expected_mismatches']})")
    lines.append(
        "- This is a fixture/engine agreement sanity check, not model accuracy."
    )
    if e1["mismatch_details"]:
        lines.append("")
        lines.append("Mismatch details:")
        for item in e1["mismatch_details"]:
            lines.append(f"- `{json.dumps(item, sort_keys=True, ensure_ascii=False)}`")
    lines.append("")
    lines.append("## E2 profile normalization")
    lines.append("")
    lines.append(
        f"Regex baseline: {regex_m['matched_fields']} / {regex_m['required_fields_total']} "
        f"required fields exact ({_pct(regex_m['matched_fields'], regex_m['required_fields_total'])}); "
        f"schema-valid jobs {regex_m['schema_valid_jobs']} / {regex_m['notes_total']}; "
        f"missing fields {regex_m['missing_fields']}; extra fields {regex_m['extra_fields']}; "
        f"wrong-value fields {regex_m['wrong_value_fields']}."
    )
    lines.append("")
    lines.append(
        "LLM normalization: "
        + (
            "completed with local Ollama."
            if llm_m is not None
            else f"skipped/unavailable (llm_status={report['llm_status']}); no LLM numbers are reported."
        )
    )
    if llm_m is not None:
        lines.append("")
        lines.append(
            f"LLM: {llm_m['matched_fields']} / {llm_m['required_fields_total']} fields exact; "
            f"schema-valid jobs {llm_m['schema_valid_jobs']} / {llm_m['notes_total']}; "
            f"repairs observed {llm_m.get('repairs_observed', 0)}; "
            f"chat calls {llm_m.get('chat_calls_total', 0)}; "
            f"missing {llm_m['missing_fields']}; extra {llm_m['extra_fields']}; "
            f"wrong-value {llm_m['wrong_value_fields']}."
        )
    lines.append("")
    lines.append("## E3 end-to-end decisions")
    lines.append("")
    lines.append(
        f"- Oracle-accepted: exact outcome {oracle['exact_matches']}/{oracle['n']} "
        f"({_pct(oracle['exact_matches'], oracle['n'])}); terminal errors "
        f"{oracle['terminal_errors']}/{oracle['n']}; gates matched "
        f"{oracle['gates']['matched']}/{oracle['gates']['expected']}."
    )
    lines.append(
        f"- Auto-accept regex: exact outcome {auto_regex['exact_matches']}/{auto_regex['n']} "
        f"({_pct(auto_regex['exact_matches'], auto_regex['n'])}); terminal errors "
        f"{auto_regex['terminal_errors']}/{auto_regex['n']} "
        f"(Wilson 95% CI [{ci['lower']:.4f}, {ci['upper']:.4f}]); gates matched "
        f"{auto_regex['gates']['matched']}/{auto_regex['gates']['expected']}."
    )
    if auto_regex["terminal_error_ids"]:
        lines.append(
            "- Auto-accept regex terminal error IDs: "
            + ", ".join(f"`{x}`" for x in auto_regex["terminal_error_ids"])
        )
    if auto_regex["over_abstention"]["ids"]:
        lines.append(
            "- Auto-accept regex over-abstention IDs: "
            + ", ".join(f"`{x}`" for x in auto_regex["over_abstention"]["ids"])
        )
    if auto_llm.get("status") == "completed" and auto_llm.get("metrics"):
        m = auto_llm["metrics"]
        lci = m["terminal_error_wilson_95_ci"]
        lines.append(
            f"- Auto-accept LLM: exact outcome {m['exact_matches']}/{m['n']}; terminal errors "
            f"{m['terminal_errors']}/{m['n']} (Wilson 95% CI [{lci['lower']:.4f}, {lci['upper']:.4f}])."
        )
    else:
        lines.append(
            f"- Auto-accept LLM: skipped/unavailable (llm_status={report['llm_status']})."
        )
    lines.append("")
    lines.append("## Policy citations and retrieval")
    lines.append("")
    lines.append(
        f"- Policy citation coverage: {citations['verified_refs']} / {citations['total_refs']} "
        f"refs verified against approved doc version, page, offset, paragraph, and quote hash "
        f"({_pct(citations['verified_refs'], citations['total_refs'])})."
    )
    lines.append(
        f"- Retrieval recall@5: {retrieval['hits_at_5']} / {retrieval['total_spans']} gold spans "
        f"({_pct(retrieval['hits_at_5'], retrieval['total_spans'])}). "
        f"Limitation: {retrieval['limitation']}"
    )
    lines.append("")
    lines.append("| Rule | Scheme | Spans | Hits@5 | Citation refs verified |")
    lines.append("| --- | --- | --- | --- | --- |")
    for rid in sorted(citations["by_rule"]):
        c = citations["by_rule"][rid]
        r = retrieval["by_rule"].get(rid, {"spans": 0, "hits_at_5": 0})
        lines.append(
            f"| {rid} | {c['scheme']} | {r['spans']} | {r['hits_at_5']} | {c['verified']}/{c['refs']} |"
        )
    lines.append("")
    lines.append("## Coverage matrix (scheme x rule x branch x boundary)")
    lines.append("")
    cm = report["coverage_matrix"]
    lines.append("| Rule | Scheme | Pass | Fail | Unknown | Declared branches |")
    lines.append("| --- | --- | --- | --- | --- | --- |")
    for rid in sorted(cm["rules"]):
        row = cm["rules"][rid]
        counts = row["expected_status_counts"]
        branches = "; ".join(row["declared_branches"])
        lines.append(
            f"| {rid} | {row['scheme']} | {counts['pass']} | {counts['fail']} | {counts['unknown']} | {branches} |"
        )
    lines.append("")
    lines.append(
        "Gates: "
        + "; ".join(f"{k} -> {', '.join(v)}" for k, v in cm["gates"].items())
    )
    lines.append("")
    lines.append(
        "Adversarial classes: "
        + "; ".join(
            f"{k} -> {', '.join(v)}" for k, v in cm["adversarial_classes"].items()
        )
    )
    lines.append("")
    for boundary in cm["boundaries"]:
        lines.append(
            f"- **{boundary['id']}** ({boundary['rule']}): {boundary['description']} "
            f"Covered by: {', '.join(boundary['entry_ids'])}"
        )
    lines.append("")
    lines.append("## Latency and environment")
    lines.append("")
    lat = report["latency"]
    lines.append(
        f"- Regex extraction latency: p50={lat['extraction_regex_ms']['p50_ms']} ms, "
        f"p95={lat['extraction_regex_ms']['p95_ms']} ms (n={lat['extraction_regex_ms']['n']}, "
        f"{lat['extraction_regex_ms']['method']})."
    )
    if lat.get("extraction_llm_ms") is not None:
        lines.append(
            f"- LLM extraction latency: p50={lat['extraction_llm_ms']['p50_ms']} ms, "
            f"p95={lat['extraction_llm_ms']['p95_ms']} ms (n={lat['extraction_llm_ms']['n']})."
        )
    lines.append(
        f"- Decision latency (oracle): p50={lat['decision_ms']['p50_ms']} ms, "
        f"p95={lat['decision_ms']['p95_ms']} ms (n={lat['decision_ms']['n']})."
    )
    lines.append(
        f"- Peak RSS: {lat['peak_rss_kib']} KiB (~{lat['peak_rss_mb']} MiB)."
    )
    lines.append("")
    lines.append(
        f"- Python {report['environment']['python']} ({report['environment']['python_implementation']}); "
        f"platform {report['environment']['platform']}; packages {report['environment']['packages']}."
    )
    lines.append(
        f"- Ollama preflight: `{json.dumps(report['environment']['llm_preflight'], sort_keys=True)}`; "
        f"model {report['environment']['ollama_model']}."
    )
    lines.append("")
    lines.append("## Limitations")
    lines.append("")
    for limitation in report["limitations"]:
        lines.append(f"- {limitation}")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run polyDae evaluation harness")
    parser.add_argument(
        "--normalizer",
        choices=["auto", "regex", "ollama"],
        default="auto",
        help="Normalization mode: auto uses Ollama if reachable+model present else regex only",
    )
    parser.add_argument("--report-json", default=str(REPORT_JSON_PATH))
    parser.add_argument("--report-md", default=str(REPORT_MD_PATH))
    args = parser.parse_args(argv)

    tmp_dir = Path(tempfile.mkdtemp(prefix="polydae-eval-"))
    conn = None
    ollama_client: OllamaClient | None = None
    try:
        settings = Settings(
            data_dir=tmp_dir,
            db_path=tmp_dir / "polydae.sqlite3",
            rules_dir=RULES_DIR,
            schemes_dir=SCHEMES_DIR,
            templates_dir=_REPO_ROOT / "web" / "templates",
            static_dir=_REPO_ROOT / "web" / "static",
            source_ttl_days=90,
            note_retention_days=30,
        )
        db_state = setup_database(tmp_dir, settings)
        conn = db_state["conn"]
        repo = db_state["repo"]
        envelopes = db_state["envelopes"]
        schemes = db_state["schemes"]
        gold = load_gold(envelopes)

        llm_status = "disabled"
        llm_info: dict[str, Any] = {
            "requested_mode": args.normalizer,
            "reachable": False,
            "model_present": False,
            "mode": "unknown",
            "model": settings.ollama_model,
            "ollama_version": None,
            "reason": None,
        }
        if args.normalizer in ("auto", "ollama"):
            try:
                ollama_client = OllamaClient(
                    settings.ollama_base_url,
                    settings.ollama_model,
                    health_timeout_s=settings.llm_health_timeout_s,
                    extract_timeout_s=settings.llm_extract_timeout_s,
                )
                status = ollama_client.preflight()
                llm_info.update(
                    {
                        "reachable": bool(status.reachable),
                        "model_present": bool(status.model_present),
                        "mode": status.mode,
                        "model": status.model,
                        "ollama_version": status.ollama_version,
                    }
                )
                if status.reachable and status.model_present:
                    llm_status = "available"
                else:
                    llm_status = "unavailable"
                    llm_info["reason"] = (
                        "model_missing" if status.reachable else "ollama_unreachable"
                    )
            except LlmUnavailableError as exc:
                llm_status = "unavailable"
                llm_info["reason"] = str(exc) or "ollama_unreachable"
            except Exception as exc:
                llm_status = "unavailable"
                llm_info["reason"] = f"preflight_failed:{type(exc).__name__}"

        e1 = run_e1(
            gold,
            envelopes,
            schemes,
            repo.verified_at_map(),
            settings,
        )

        regex_metrics, regex_predictions, regex_timings = run_e2_regex(gold)

        llm_metrics: dict[str, Any] | None = None
        llm_predictions: dict[str, dict[str, Any]] | None = None
        llm_timings: list[float] | None = None
        llm_reason: str | None = llm_info.get("reason")
        if args.normalizer == "regex":
            llm_info["reason"] = "disabled_by_flag"
            llm_reason = "disabled_by_flag"
        elif llm_status == "available" and ollama_client is not None:
            llm_metrics, llm_predictions, llm_timings, abort_reason = run_e2_llm(
                gold, ollama_client
            )
            if abort_reason is not None:
                llm_status = "unavailable"
                llm_reason = abort_reason
                llm_info["reason"] = abort_reason
                llm_metrics = None
                llm_predictions = None
                llm_timings = None
        if llm_status != "available":
            llm_reason = llm_reason or llm_info.get("reason") or "unavailable"

        service = PolicyService(conn, settings=settings, actor="eval")
        oracle_records, oracle_timings = run_e3_oracle(service, gold)
        oracle_metrics = score_policy(oracle_records, len(gold["entries"]))

        regex_auto_records, regex_auto_timings = run_e3_auto(
            service, gold, regex_predictions, policy_code="REG"
        )
        regex_auto_metrics = score_policy(regex_auto_records, len(gold["entries"]))

        if (
            llm_status == "available"
            and llm_predictions is not None
            and llm_metrics is not None
        ):
            llm_auto_records, llm_auto_timings = run_e3_auto(
                service, gold, llm_predictions, policy_code="LLM"
            )
            llm_auto_metrics = score_policy(llm_auto_records, len(gold["entries"]))
            auto_llm = {
                "status": "completed",
                "metrics": llm_auto_metrics,
                "paraphrase_agreement": paraphrase_agreement(llm_auto_records, gold),
            }
        else:
            llm_auto_timings = None
            auto_llm = {
                "status": "skipped_unavailable",
                "reason": llm_reason,
                "metrics": None,
                "paraphrase_agreement": None,
            }

        citations = policy_citation_coverage(conn, repo, envelopes, settings)
        retrieval = retrieval_recall_at_5(conn, envelopes)
        coverage_matrix = build_report_coverage_matrix(gold, envelopes)

        e2_obj: dict[str, Any] = {
            "notes_total": len(gold["entries"]),
            "normalizers": {
                "regex": regex_metrics,
                "llm": {
                    "status": "completed" if llm_metrics is not None else "skipped_unavailable",
                    "reason": None if llm_metrics is not None else llm_reason,
                    "metrics": llm_metrics,
                },
            },
        }
        if llm_timings is not None:
            e2_obj["llm_latency_ms"] = _latency_summary(llm_timings)

        report: dict[str, Any] = {
            "schema_version": "1.0",
            "generated_at": format_timestamp(utcnow()),
            "llm_status": llm_status,
            "gold": {
                "path": "eval/gold/gold.json",
                "sha256": sha256_hex(GOLD_PATH.read_bytes()),
                "n_inputs": len(gold["entries"]),
                "n_core": 20,
                "n_paraphrases": 10,
                "slices": {
                    "core_eligible": 8,
                    "core_ineligible": 6,
                    "core_needs_review": 3,
                    "adversarial": 3,
                    "paraphrase": 10,
                },
                "annotator": gold["annotator"],
                "labels_frozen": gold["labels_frozen"],
                "synthetic_only": True,
            },
            "environment": environment_pins(
                gold, envelopes, settings, llm_info=llm_info
            ),
            "e1": e1,
            "e2": e2_obj,
            "e3": {
                "policies": {
                    "oracle_accepted": oracle_metrics,
                    "auto_accept_regex": regex_auto_metrics,
                    "auto_accept_llm": auto_llm,
                },
                "paraphrase_agreement": {
                    "oracle_accepted": paraphrase_agreement(oracle_records, gold),
                    "auto_accept_regex": paraphrase_agreement(regex_auto_records, gold),
                },
            },
            "policy_citations": citations,
            "retrieval": retrieval,
            "coverage_matrix": coverage_matrix,
            "latency": {
                "extraction_regex_ms": _latency_summary(regex_timings),
                "extraction_llm_ms": _latency_summary(llm_timings)
                if llm_timings is not None
                else None,
                "decision_ms": _latency_summary(oracle_timings),
                "peak_rss_kib": int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss),
                "peak_rss_mb": round(
                    resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2
                ),
            },
            "limitations": [
                "n=30 synthetic inputs is directional only; confidence intervals are wide (at n=30, 0/30 has a 95% Wilson upper bound of about 11%).",
                "Single synthetic annotator; no inter-annotator agreement is claimed.",
                "Synthetic paraphrases were authored alongside the gold set; they are not independent human annotations.",
                "At most one quantized local model (qwen2.5:1.5b) on one laptop; LLM results are skipped/unavailable when Ollama or the model is absent and are never fabricated.",
                "Adversarial and prompt-injection fixtures are a small smoke set, not a comprehensive red-team evaluation.",
                "Policy citations prove verbatim location and hash match against curated demo excerpts plus manual threshold review; they do not prove legal correctness or official policy status.",
                "Applicant facts have no citations and are accepted/rejected by a human or by the explicit evaluation acceptance policy.",
                "Not compliance or legal validation; scheme wording, status, and thresholds can change.",
                "Demo excerpts are short (one chunk per page), so retrieval recall@5 is trivially 1.0 here and is not a discriminative retrieval benchmark.",
                "Stale-source evaluation as-of 2027-06-01 is a synthetic future date to exercise the 90-day TTL gate.",
            ],
        }

        report["e2"]["normalizers"]["regex"]["latency_ms"] = _latency_summary(
            regex_timings
        )

        report_json_path = Path(args.report_json)
        report_md_path = Path(args.report_md)
        report_json_path.parent.mkdir(parents=True, exist_ok=True)
        report_md_path.parent.mkdir(parents=True, exist_ok=True)
        report_json_path.write_text(
            json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        report_md_path.write_text(render_markdown(report), encoding="utf-8")
        print(
            json.dumps(
                {
                    "report_json": str(report_json_path),
                    "report_md": str(report_md_path),
                    "llm_status": llm_status,
                    "e1_mismatches": e1["mismatches"],
                    "e2_regex_field_exact_match": regex_metrics["field_exact_match"],
                    "e3_oracle_exact": oracle_metrics["exact_matches"],
                    "e3_auto_regex_terminal_errors": regex_auto_metrics[
                        "terminal_errors"
                    ],
                    "policy_citation_coverage": citations["coverage"],
                    "retrieval_recall_at_5": retrieval["recall_at_5"],
                },
                sort_keys=True,
            )
        )
        return 0
    finally:
        if ollama_client is not None:
            ollama_client.close()
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
