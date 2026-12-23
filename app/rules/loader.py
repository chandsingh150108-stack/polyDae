"""Rule/scheme loaders, set verification, staleness checks (contract §3)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.domain.errors import StaleSource
from app.domain.models import RuleEffect, Scheme, SchemeId, SchemeStatus
from app.rules.dsl import RuleEnvelope, RuleSchemaError, RuleStatus, validate_envelope

_REPO_ROOT = Path(__file__).resolve().parents[2]
RULES_DIR = _REPO_ROOT / "rules"
SCHEMES_DIR = _REPO_ROOT / "schemes"

_EXPECTED_RULES: dict[str, tuple[SchemeId, RuleEffect]] = {
    "R01": (SchemeId.PMEGP, RuleEffect.eligibility),
    "R02": (SchemeId.PMEGP, RuleEffect.eligibility),
    "R03": (SchemeId.PMEGP, RuleEffect.eligibility),
    "R04": (SchemeId.PMEGP, RuleEffect.eligibility),
    "R05": (SchemeId.PMEGP, RuleEffect.informational),
    "R06": (SchemeId.PMEGP, RuleEffect.eligibility),
    "R07": (SchemeId.SUI, RuleEffect.eligibility),
    "R08": (SchemeId.SUI, RuleEffect.eligibility),
    "R09": (SchemeId.SUI, RuleEffect.eligibility),
}
_EXPECTED_SCHEMES = {SchemeId.PMEGP, SchemeId.SUI, SchemeId.SISFS}


def load_rule_envelopes(rules_dir: Path | str = RULES_DIR) -> dict[str, RuleEnvelope]:
    """Scan rules/*/*.json; validate and reject duplicate IDs or parse errors."""
    root = Path(rules_dir)
    if not root.is_dir():
        raise RuleSchemaError("missing_rules_dir", "$", "rules directory not found")
    envelopes: dict[str, RuleEnvelope] = {}
    for path in sorted(root.glob("*/*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuleSchemaError("invalid_json", str(path)) from exc
        if not isinstance(raw, Mapping):
            raise RuleSchemaError("invalid_envelope", str(path))
        try:
            envelope = validate_envelope(raw)
        except RuleSchemaError as exc:
            raise RuleSchemaError(exc.code, f"{path}:{exc.path}", exc.message) from exc
        if envelope.id in envelopes:
            raise RuleSchemaError("duplicate_rule_id", str(path))
        envelopes[envelope.id] = envelope
    if not envelopes:
        raise RuleSchemaError("empty_rule_set", "$")
    return dict(sorted(envelopes.items()))


def load_rules_for_scheme(
    scheme: SchemeId, rules_dir: Path | str = RULES_DIR
) -> list[RuleEnvelope]:
    """Active rules for a scheme sorted by ID; SISFS is archived (empty)."""
    sid = SchemeId(scheme)
    if sid is SchemeId.SISFS:
        return []
    envelopes = load_rule_envelopes(rules_dir)
    return [
        envelope
        for _, envelope in sorted(envelopes.items())
        if envelope.scheme is sid and envelope.status is RuleStatus.active
    ]


def _parse_scheme_raw(raw: Mapping[str, Any], path: Path) -> Scheme:
    if not isinstance(raw, Mapping):
        raise ValueError("invalid_scheme")
    data = dict(raw)
    if isinstance(data.get("scheme"), str):
        data["scheme"] = SchemeId(data["scheme"])
    if isinstance(data.get("status"), str):
        data["status"] = SchemeStatus(data["status"])
    for key in ("effective_from", "valid_to", "as_of"):
        if key not in data:
            continue
        value = data[key]
        if key == "valid_to" and value is None:
            continue
        if isinstance(value, str):
            try:
                data[key] = date.fromisoformat(value)
            except ValueError as exc:
                raise ValueError("invalid_scheme_date") from exc
    try:
        return Scheme.model_validate(data)
    except ValidationError as exc:
        raise ValueError(f"invalid_scheme:{path.name}") from exc


def load_schemes(schemes_dir: Path | str = SCHEMES_DIR) -> dict[SchemeId, Scheme]:
    """Load schemes/*.json into typed Scheme models keyed by scheme id."""
    root = Path(schemes_dir)
    if not root.is_dir():
        raise ValueError("missing_schemes_dir")
    schemes: dict[SchemeId, Scheme] = {}
    for path in sorted(root.glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"invalid_scheme_json:{path.name}") from exc
        if not isinstance(raw, Mapping):
            raise ValueError(f"invalid_scheme:{path.name}")
        scheme = _parse_scheme_raw(raw, path)
        if scheme.scheme in schemes:
            raise ValueError("duplicate_scheme")
        schemes[scheme.scheme] = scheme
    if not schemes:
        raise ValueError("empty_scheme_set")
    return dict(sorted(schemes.items(), key=lambda item: item[0].value))


def verify_rule_set(
    envelopes: Mapping[str, RuleEnvelope], schemes: Mapping[SchemeId, Scheme]
) -> None:
    """Enforce exact R01-R09 set, mapping, shared version, status and displays."""
    if set(envelopes) != set(_EXPECTED_RULES):
        raise ValueError("rule_set_mismatch")
    versions = set()
    for rule_id, envelope in envelopes.items():
        if not envelope.policy_refs:
            raise ValueError("missing_policy_refs")
        expected_scheme, expected_effect = _EXPECTED_RULES[rule_id]
        if envelope.scheme is not expected_scheme:
            raise ValueError("rule_scheme_mismatch")
        if envelope.effect is not expected_effect:
            raise ValueError("rule_effect_mismatch")
        if envelope.status is not RuleStatus.active:
            raise ValueError("inactive_rule")
        if envelope.version.strip():
            versions.add(envelope.version)
        else:
            raise ValueError("empty_rule_version")
    if len(versions) != 1:
        raise ValueError("inconsistent_rule_versions")

    if set(schemes) != _EXPECTED_SCHEMES:
        raise ValueError("scheme_set_mismatch")
    pmegp = schemes[SchemeId.PMEGP]
    sui = schemes[SchemeId.SUI]
    sisfs = schemes[SchemeId.SISFS]
    if pmegp.status is not SchemeStatus.active or sui.status is not SchemeStatus.active:
        raise ValueError("scheme_status_mismatch")
    if sisfs.status is not SchemeStatus.closed:
        raise ValueError("scheme_status_mismatch")
    r05 = envelopes["R05"]
    if r05.effect is not RuleEffect.informational or not r05.display:
        raise ValueError("r05_display_missing")
    if any(env.scheme is SchemeId.SISFS for env in envelopes.values()):
        raise ValueError("sisfs_must_have_no_rules")
    for scheme_id in (SchemeId.PMEGP, SchemeId.SUI):
        if not any(env.scheme is scheme_id for env in envelopes.values()):
            raise ValueError("scheme_missing_rules")


def assert_not_stale(
    rule: RuleEnvelope,
    as_of: date,
    doc_verified_at: Mapping[tuple[str, str], date],
    ttl_days: int = 90,
) -> None:
    """Raise StaleSource when rule window or cited doc verification is stale."""
    if as_of < rule.effective_from or (
        rule.valid_to is not None and as_of > rule.valid_to
    ):
        raise StaleSource(f"rule={rule.id} reason=outside_validity_window")
    for ref in rule.policy_refs:
        key = (ref.doc_id, ref.doc_version)
        verified = doc_verified_at.get(key)
        if verified is None:
            raise StaleSource(f"rule={rule.id} reason=unverified_document")
        if verified > as_of:
            raise StaleSource(f"rule={rule.id} reason=verified_after_as_of")
        if (as_of - verified).days > ttl_days:
            raise StaleSource(f"rule={rule.id} reason=source_ttl_expired")


__all__ = [
    "RULES_DIR",
    "SCHEMES_DIR",
    "assert_not_stale",
    "load_rule_envelopes",
    "load_rules_for_scheme",
    "load_schemes",
    "verify_rule_set",
]
