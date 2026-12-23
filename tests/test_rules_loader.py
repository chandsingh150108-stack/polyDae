"""Rule DSL validation, exact rule set, loaders, verification, import guard."""

from __future__ import annotations

import ast
import copy
import json
import sys
from pathlib import Path

import pytest

from app.domain.models import RuleEffect, SchemeId
from app.rules import (
    RuleEnvelope,
    RuleSchemaError,
    load_rule_envelopes,
    load_rules_for_scheme,
    load_schemes,
    validate_envelope,
    verify_rule_set,
)
from app.rules.dsl import Op, RuleStatus
from app.rules.loader import RULES_DIR, SCHEMES_DIR

REPO_ROOT = Path(__file__).resolve().parents[1]


def _raw(rule_id: str) -> dict:
    scheme_dir = "pmegp" if rule_id <= "R06" else "stand-up-india"
    path = REPO_ROOT / "rules" / scheme_dir / f"{rule_id}.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _raw_r01() -> dict:
    return _raw("R01")


def _raw_r05() -> dict:
    return _raw("R05")


def _expect_code(raw: dict, code: str) -> None:
    with pytest.raises(RuleSchemaError) as exc:
        validate_envelope(raw)
    assert exc.value.code == code
    assert isinstance(exc.value, ValueError)


# --- Envelope / node validation rejections --------------------------------


def test_valid_rules_parse_and_alias_when() -> None:
    envelopes = load_rule_envelopes()
    assert list(envelopes) == ["R01", "R02", "R03", "R04", "R05", "R06", "R07", "R08", "R09"]
    assert all(isinstance(env, RuleEnvelope) for env in envelopes.values())
    assert envelopes["R03"].version == "2026.12.1"
    assert envelopes["R03"].root.type == "when"
    assert envelopes["R03"].root.if_.type == "any"  # alias "if" accepted
    assert envelopes["R05"].display == {
        "general": "15% urban / 25% rural",
        "woman": "25% urban / 35% rural",
        "sc_st": "25% urban / 35% rural",
    }
    assert all(env.effective_from.isoformat() == "2026-12-23" for env in envelopes.values())
    assert all(env.valid_to is None for env in envelopes.values())
    assert all(env.status is RuleStatus.active for env in envelopes.values())


def test_unknown_envelope_key_rejected() -> None:
    raw = _raw_r01()
    raw["surprise"] = 1
    _expect_code(raw, "unknown_key")


def test_unknown_criterion_key_rejected() -> None:
    raw = _raw_r01()
    raw["root"]["surprise"] = 1
    _expect_code(raw, "unknown_key")


def test_unknown_op_rejected() -> None:
    raw = _raw_r01()
    raw["root"]["op"] = "between"
    _expect_code(raw, "unknown_op")


def test_unknown_node_type_rejected() -> None:
    raw = _raw_r01()
    raw["root"]["type"] = "xor"
    _expect_code(raw, "unknown_type")


def test_unknown_field_rejected() -> None:
    raw = _raw_r01()
    raw["root"]["field"] = "shoe_size"
    _expect_code(raw, "unknown_field")


@pytest.mark.parametrize("bad_id", ["R00", "R10", "R1", "X01", "R99"])
def test_bad_rule_id_rejected(bad_id: str) -> None:
    raw = _raw_r01()
    raw["id"] = bad_id
    _expect_code(raw, "invalid_id")


@pytest.mark.parametrize("bad_version", ["2026-12", "2026.12", "2026.12.1.2", "v1", "", "26.12.1"])
def test_bad_rule_version_rejected(bad_version: str) -> None:
    raw = _raw_r01()
    raw["version"] = bad_version
    _expect_code(raw, "invalid_version")


def test_unknown_effect_scheme_status_rejected() -> None:
    raw = _raw_r01()
    raw["effect"] = "advice"
    _expect_code(raw, "invalid_effect")
    raw = _raw_r01()
    raw["scheme"] = "CGTMSE"
    _expect_code(raw, "invalid_scheme")
    raw = _raw_r01()
    raw["status"] = "paused"
    _expect_code(raw, "invalid_status")


def test_wrong_value_type_rejected() -> None:
    raw = _raw_r01()
    raw["root"]["value_type"] = "decimal"
    _expect_code(raw, "value_type_mismatch")


def test_wrong_unit_rejected() -> None:
    raw = _raw_r01()
    raw["root"]["unit"] = "months"
    _expect_code(raw, "unit_mismatch")


def test_wrong_value_for_type_or_range_rejected() -> None:
    raw = _raw_r01()
    raw["root"]["value"] = "eighteen"
    _expect_code(raw, "invalid_type")
    raw = _raw_r01()
    raw["root"]["value"] = True  # bool is not an integer criterion value
    _expect_code(raw, "invalid_type")
    raw = _raw_r01()
    raw["root"]["value"] = 121  # out of age range
    _expect_code(raw, "out_of_range")
    raw = _raw_r01()
    raw["root"]["op"] = "in"
    raw["root"]["value"] = ["18"]
    _expect_code(raw, "invalid_op_for_field")


def test_in_requires_list_of_valid_enum_tokens() -> None:
    raw = _raw_r05()
    raw["root"]["value"] = "general"
    _expect_code(raw, "invalid_value")
    raw = _raw_r05()
    raw["root"]["value"] = ["general", "tourist"]
    _expect_code(raw, "invalid_value")
    raw = _raw_r05()
    raw["root"]["value"] = ["general", "general"]
    _expect_code(raw, "invalid_value")


def test_enum_mismatch_rejected() -> None:
    raw = _raw_r05()
    raw["root"]["enum"] = ["general", "woman"]
    _expect_code(raw, "enum_mismatch")


def test_wrong_rank_value_and_field_rejected() -> None:
    raw = _raw("R03")
    raw["root"]["then"]["value"] = "class_9"
    _expect_code(raw, "invalid_rank_value")
    raw = _raw("R03")
    raw["root"]["then"]["field"] = "sector"
    raw["root"]["then"]["value"] = "manufacturing"
    raw["root"]["then"]["enum"] = ["manufacturing", "service", "trading"]
    _expect_code(raw, "invalid_rank_field")


def test_bad_dates_and_validity_window_rejected() -> None:
    raw = _raw_r01()
    raw["effective_from"] = "23-12-2026"
    _expect_code(raw, "invalid_date")
    raw = _raw_r01()
    raw["valid_to"] = "2026-12-22"
    _expect_code(raw, "invalid_validity_window")


@pytest.mark.parametrize(
    "field,value",
    [
        ("doc_id", ""),
        ("doc_version", "sha256:abc"),
        ("page", 0),
        ("paragraph", ""),
        ("start_char", -1),
        ("end_char", 0),
        ("quote_hash", "md5:abcd"),
    ],
)
def test_bad_policy_ref_fields_rejected(field: str, value: object) -> None:
    raw = _raw_r01()
    raw["policy_refs"][0][field] = value
    _expect_code(raw, "invalid_policy_ref")


def test_policy_refs_must_be_nonempty() -> None:
    raw = _raw_r01()
    raw["policy_refs"] = []
    _expect_code(raw, "invalid_policy_refs")


def test_children_must_be_nonempty() -> None:
    raw = _raw("R04")
    raw["root"]["children"] = []
    _expect_code(raw, "invalid_children")


# --- Display rules ---------------------------------------------------------


def test_display_forbidden_on_eligibility() -> None:
    raw = _raw_r01()
    raw["display"] = {"x": "y"}
    _expect_code(raw, "display_not_allowed")


def test_display_required_on_informational() -> None:
    raw = _raw_r05()
    del raw["display"]
    _expect_code(raw, "display_required")


def test_display_must_cover_all_allowed_values() -> None:
    raw = _raw_r05()
    del raw["display"]["woman"]
    _expect_code(raw, "invalid_display")
    raw = _raw_r05()
    raw["display"]["tourist"] = "unknown"
    _expect_code(raw, "invalid_display")


def test_informational_requires_single_root_enum_criterion() -> None:
    raw = _raw_r05()
    raw["root"] = {"type": "not", "child": raw["root"]}
    _expect_code(raw, "invalid_informational_root")
    raw = _raw_r05()
    raw["root"]["op"] = "ne"
    raw["root"]["value"] = "general"
    _expect_code(raw, "invalid_informational_root")


# --- Loader / verify_rule_set ---------------------------------------------


def test_load_schemes_and_exact_rule_set_verify() -> None:
    envelopes = load_rule_envelopes()
    schemes = load_schemes()
    assert set(schemes) == {SchemeId.PMEGP, SchemeId.SUI, SchemeId.SISFS}
    assert schemes[SchemeId.PMEGP].status.value == "active"
    assert schemes[SchemeId.SUI].status.value == "active"
    assert schemes[SchemeId.SISFS].status.value == "closed"
    assert schemes[SchemeId.SISFS].valid_to.isoformat() == "2026-05-31"
    assert schemes[SchemeId.PMEGP].source_urls[0].startswith("https://pmegp.msme.gov.in/")
    assert len(schemes[SchemeId.SUI].source_urls) == 2
    verify_rule_set(envelopes, schemes)


def test_load_rules_for_scheme_sorted_and_sisfs_closed() -> None:
    assert [r.id for r in load_rules_for_scheme(SchemeId.PMEGP)] == [
        "R01", "R02", "R03", "R04", "R05", "R06"
    ]
    assert [r.id for r in load_rules_for_scheme(SchemeId.SUI)] == ["R07", "R08", "R09"]
    assert load_rules_for_scheme(SchemeId.SISFS) == []


def test_verify_rule_set_rejects_missing_extra_and_mapping_errors() -> None:
    envelopes = load_rule_envelopes()
    schemes = load_schemes()

    missing = dict(envelopes)
    del missing["R09"]
    with pytest.raises(ValueError):
        verify_rule_set(missing, schemes)

    wrong_scheme = dict(envelopes)
    wrong_scheme["R01"] = envelopes["R01"].model_copy(update={"scheme": SchemeId.SUI})
    with pytest.raises(ValueError):
        verify_rule_set(wrong_scheme, schemes)

    wrong_effect = dict(envelopes)
    wrong_effect["R01"] = envelopes["R01"].model_copy(
        update={"effect": RuleEffect.informational}
    )
    with pytest.raises(ValueError):
        verify_rule_set(wrong_effect, schemes)

    versions = dict(envelopes)
    versions["R01"] = envelopes["R01"].model_copy(update={"version": "2026.12.2"})
    with pytest.raises(ValueError):
        verify_rule_set(versions, schemes)

    no_display = dict(envelopes)
    no_display["R05"] = envelopes["R05"].model_copy(update={"display": None})
    with pytest.raises(ValueError):
        verify_rule_set(no_display, schemes)

    inactive = dict(envelopes)
    inactive["R01"] = envelopes["R01"].model_copy(
        update={"status": RuleStatus.inactive}
    )
    with pytest.raises(ValueError):
        verify_rule_set(inactive, schemes)

    closed_schemes = dict(schemes)
    closed_schemes[SchemeId.PMEGP] = schemes[SchemeId.PMEGP].model_copy(
        update={"status": schemes[SchemeId.PMEGP].status.__class__("closed")}
    )
    with pytest.raises(ValueError):
        verify_rule_set(envelopes, closed_schemes)

    open_sisfs = dict(schemes)
    open_sisfs[SchemeId.SISFS] = schemes[SchemeId.SISFS].model_copy(
        update={"status": schemes[SchemeId.SISFS].status.__class__("active")}
    )
    with pytest.raises(ValueError):
        verify_rule_set(envelopes, open_sisfs)


def test_loader_rejects_duplicate_ids_and_bad_json(tmp_path: Path) -> None:
    first = tmp_path / "rules" / "a" / "R01.json"
    second = tmp_path / "rules" / "b" / "R01.json"
    first.parent.mkdir(parents=True)
    second.parent.mkdir(parents=True)
    first.write_text(json.dumps(_raw_r01()), encoding="utf-8")
    second.write_text(json.dumps(_raw_r01()), encoding="utf-8")
    with pytest.raises(RuleSchemaError) as exc:
        load_rule_envelopes(tmp_path / "rules")
    assert exc.value.code == "duplicate_rule_id"

    bad_dir = tmp_path / "badrules"
    (bad_dir / "x").mkdir(parents=True)
    (bad_dir / "x" / "R01.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(RuleSchemaError) as exc:
        load_rule_envelopes(bad_dir)
    assert exc.value.code == "invalid_json"


def test_loader_reports_file_and_path_for_invalid_rule(tmp_path: Path) -> None:
    bad = copy.deepcopy(_raw_r01())
    bad["root"]["field"] = "shoe_size"
    target = tmp_path / "rules" / "x" / "R01.json"
    target.parent.mkdir(parents=True)
    target.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(RuleSchemaError) as exc:
        load_rule_envelopes(tmp_path / "rules")
    assert exc.value.code == "unknown_field"
    assert str(target) in exc.value.path


def test_default_dirs_are_repo_dirs() -> None:
    assert RULES_DIR == REPO_ROOT / "rules"
    assert SCHEMES_DIR == REPO_ROOT / "schemes"


# --- AST import guard for app/rules ---------------------------------------


def test_rules_package_import_guard_ast() -> None:
    allowed_roots = set(sys.stdlib_module_names) | {"pydantic", "app"}
    forbidden = {
        "fastapi",
        "starlette",
        "sqlite3",
        "httpx",
        "requests",
        "urllib",
        "socket",
        "subprocess",
        "app.db",
        "app.audit",
        "app.ingestion",
        "app.extraction",
        "app.services",
        "app.api",
        "app.main",
        "app.config",
    }
    files = sorted((REPO_ROOT / "app" / "rules").glob("*.py"))
    assert files
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    continue
                if node.module:
                    modules = [node.module]
            for module in modules:
                root = module.split(".")[0]
                assert root in allowed_roots, f"{path.name} imports {module}"
                assert module not in forbidden, f"{path.name} imports forbidden {module}"
                assert not any(
                    module == f or module.startswith(f + ".") for f in forbidden
                ), f"{path.name} imports forbidden {module}"
                if root == "app":
                    assert module.startswith("app.domain") or module.startswith(
                        "app.rules"
                    ), f"{path.name} imports disallowed app module {module}"
