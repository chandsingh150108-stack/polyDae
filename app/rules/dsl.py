"""Rule DSL models and envelope validation (contract §0, §3)."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date
from enum import StrEnum
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.domain.models import (
    EDUCATION_RANK,
    FACT_FIELDS,
    PolicyRef,
    RuleEffect,
    Scalar,
    SchemeId,
    validate_fact_value,
)


class RuleStatus(StrEnum):
    active = "active"
    inactive = "inactive"


class Op(StrEnum):
    eq = "eq"
    ne = "ne"
    gt = "gt"
    gte = "gte"
    lt = "lt"
    lte = "lte"
    in_ = "in"
    not_in = "not_in"
    gte_rank = "gte_rank"
    lte_rank = "lte_rank"


NUMERIC_OPS = frozenset({Op.gt, Op.gte, Op.lt, Op.lte})
LIST_OPS = frozenset({Op.in_, Op.not_in})
RANK_OPS = frozenset({Op.gte_rank, Op.lte_rank})

_SHA256_REF_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_ID_RE = re.compile(r"^R0[1-9]$")
_VERSION_RE = re.compile(r"^[0-9]{4}\.[0-9]{2}\.[0-9]+$")
_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")

_NODE_TYPES = frozenset({"criterion", "all", "any", "not", "when"})
_ENVELOPE_KEYS = frozenset(
    {
        "id",
        "version",
        "scheme",
        "effect",
        "status",
        "effective_from",
        "valid_to",
        "policy_refs",
        "root",
        "display",
    }
)
_CRITERION_KEYS = frozenset(
    {
        "type",
        "field",
        "op",
        "value",
        "value_type",
        "unit",
        "enum",
        "required",
        "judgement_heavy",
        "effect",
    }
)
_REF_KEYS = frozenset(
    {
        "doc_id",
        "doc_version",
        "page",
        "paragraph",
        "start_char",
        "end_char",
        "quote_hash",
    }
)


class RuleSchemaError(ValueError):
    """Machine-readable rule schema validation failure."""

    def __init__(self, code: str, path: str = "$", message: str | None = None) -> None:
        self.code = code
        self.path = path
        self.message = message or code
        super().__init__(f"{code} at {path}")


def _fail(code: str, path: str, message: str | None = None) -> None:
    raise RuleSchemaError(code, path, message)


class Criterion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    type: Literal["criterion"] = "criterion"
    field: str
    op: Op
    value: Scalar | list[str]
    value_type: Literal["enum", "integer", "decimal", "boolean", "date", "string"]
    unit: str | None = None
    enum: list[str] | None = None
    required: bool = True
    judgement_heavy: bool = False
    effect: RuleEffect


class AllNode(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    type: Literal["all"] = "all"
    children: list["Node"] = Field(min_length=1)


class AnyNode(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    type: Literal["any"] = "any"
    children: list["Node"] = Field(min_length=1)


class NotNode(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    type: Literal["not"] = "not"
    child: "Node"


class WhenNode(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=True)

    type: Literal["when"] = "when"
    if_: "Node" = Field(alias="if")
    then: "Node"


Node = Annotated[
    Union[AllNode, AnyNode, NotNode, WhenNode, Criterion],
    Field(discriminator="type"),
]

AllNode.model_rebuild()
AnyNode.model_rebuild()
NotNode.model_rebuild()
WhenNode.model_rebuild()


class RuleEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(pattern=r"^R0[1-9]$")
    version: str = Field(pattern=r"^[0-9]{4}\.[0-9]{2}\.[0-9]+$")
    scheme: SchemeId
    effect: RuleEffect
    status: RuleStatus
    effective_from: date
    valid_to: date | None = None
    policy_refs: list[PolicyRef] = Field(min_length=1)
    root: Node
    display: dict[str, str] | None = None


def _check_mapping_keys(
    raw: Mapping[str, object], allowed: frozenset[str], path: str
) -> None:
    for key in raw:
        if not isinstance(key, str) or key not in allowed:
            _fail("unknown_key", f"{path}.{key}")


def _coerce_date(value: object, path: str) -> date:
    if isinstance(value, date) and not isinstance(value, bool):
        return value
    if not isinstance(value, str) or not _DATE_RE.match(value):
        _fail("invalid_date", path)
    try:
        return date.fromisoformat(value)
    except ValueError:
        _fail("invalid_date", path)
    raise AssertionError("unreachable")


def _validate_ref(raw: object, path: str) -> PolicyRef:
    if not isinstance(raw, Mapping):
        _fail("invalid_policy_ref", path)
    _check_mapping_keys(raw, _REF_KEYS, path)
    for key in _REF_KEYS:
        if key not in raw:
            _fail("missing_key", f"{path}.{key}")

    doc_id = raw["doc_id"]
    if not isinstance(doc_id, str) or not doc_id.strip():
        _fail("invalid_policy_ref", f"{path}.doc_id")

    doc_version = raw["doc_version"]
    if not isinstance(doc_version, str) or not _SHA256_REF_RE.match(doc_version):
        _fail("invalid_policy_ref", f"{path}.doc_version")

    page = raw["page"]
    if isinstance(page, bool) or not isinstance(page, int) or page < 1:
        _fail("invalid_policy_ref", f"{path}.page")

    paragraph = raw["paragraph"]
    if not isinstance(paragraph, str) or not paragraph.strip():
        _fail("invalid_policy_ref", f"{path}.paragraph")

    start_char = raw["start_char"]
    end_char = raw["end_char"]
    if isinstance(start_char, bool) or not isinstance(start_char, int):
        _fail("invalid_policy_ref", f"{path}.start_char")
    if isinstance(end_char, bool) or not isinstance(end_char, int):
        _fail("invalid_policy_ref", f"{path}.end_char")
    if start_char < 0 or end_char <= start_char:
        _fail("invalid_policy_ref", f"{path}.offset")

    quote_hash = raw["quote_hash"]
    if not isinstance(quote_hash, str) or not _SHA256_REF_RE.match(quote_hash):
        _fail("invalid_policy_ref", f"{path}.quote_hash")

    try:
        return PolicyRef(
            doc_id=doc_id,
            doc_version=doc_version,
            page=page,
            paragraph=paragraph,
            start_char=start_char,
            end_char=end_char,
            quote_hash=quote_hash,
        )
    except ValidationError:
        _fail("invalid_policy_ref", path)
    raise AssertionError("unreachable")


def _validate_criterion(
    raw: Mapping[str, object], path: str, envelope_effect: RuleEffect
) -> Criterion:
    _check_mapping_keys(raw, _CRITERION_KEYS, path)
    for key in ("type", "field", "op", "value", "value_type", "effect"):
        if key not in raw:
            _fail("missing_key", f"{path}.{key}")

    field = raw["field"]
    if not isinstance(field, str) or field not in FACT_FIELDS:
        _fail("unknown_field", f"{path}.field")
    spec = FACT_FIELDS[field]

    op_raw = raw["op"]
    if not isinstance(op_raw, str):
        _fail("unknown_op", f"{path}.op")
    try:
        op = Op(op_raw)
    except ValueError:
        _fail("unknown_op", f"{path}.op")

    value_type = raw["value_type"]
    if not isinstance(value_type, str):
        _fail("value_type_mismatch", f"{path}.value_type")
    if value_type != spec.value_type:
        _fail("value_type_mismatch", f"{path}.value_type")

    unit = raw.get("unit")
    if unit is not None:
        if not isinstance(unit, str) or unit != spec.unit:
            _fail("unit_mismatch", f"{path}.unit")

    enum_raw = raw.get("enum")
    enum_norm: list[str] | None = None
    if enum_raw is not None:
        if (
            not isinstance(enum_raw, (list, tuple))
            or spec.enum is None
            or any(not isinstance(x, str) for x in enum_raw)
            or len(enum_raw) != len(set(enum_raw))
            or set(enum_raw) != set(spec.enum)
        ):
            _fail("enum_mismatch", f"{path}.enum")
        enum_norm = list(spec.enum)

    required = raw.get("required", True)
    if not isinstance(required, bool):
        _fail("invalid_required", f"{path}.required")
    judgement_heavy = raw.get("judgement_heavy", False)
    if not isinstance(judgement_heavy, bool):
        _fail("invalid_judgement_heavy", f"{path}.judgement_heavy")

    effect_raw = raw["effect"]
    if not isinstance(effect_raw, str):
        _fail("invalid_effect", f"{path}.effect")
    try:
        effect = RuleEffect(effect_raw)
    except ValueError:
        _fail("invalid_effect", f"{path}.effect")
    if effect != envelope_effect:
        _fail("effect_mismatch", f"{path}.effect")

    value_raw = raw["value"]
    value_path = f"{path}.value"
    normalized: Scalar | list[str]

    if op in NUMERIC_OPS:
        if spec.value_type not in ("integer", "decimal"):
            _fail("invalid_op_for_field", f"{path}.op")
        if isinstance(value_raw, float):
            _fail("invalid_type", value_path)
        try:
            normalized = validate_fact_value(field, value_raw)
        except ValueError as exc:
            _fail(str(exc), value_path)
    elif op in (Op.eq, Op.ne):
        if isinstance(value_raw, float):
            _fail("invalid_type", value_path)
        try:
            normalized = validate_fact_value(field, value_raw)
        except ValueError as exc:
            _fail(str(exc), value_path)
    elif op in LIST_OPS:
        if spec.value_type != "enum" or spec.enum is None:
            _fail("invalid_op_for_field", f"{path}.op")
        if (
            not isinstance(value_raw, (list, tuple))
            or len(value_raw) == 0
            or any(not isinstance(x, str) for x in value_raw)
            or len(value_raw) != len(set(value_raw))
            or any(x not in spec.enum for x in value_raw)
        ):
            _fail("invalid_value", value_path)
        normalized = list(value_raw)
    elif op in RANK_OPS:
        if spec.value_type != "enum" or field != "education_level":
            _fail("invalid_rank_field", f"{path}.op")
        if not isinstance(value_raw, str) or value_raw not in EDUCATION_RANK:
            _fail("invalid_rank_value", value_path)
        normalized = value_raw
    else:  # pragma: no cover - Op is closed
        _fail("unknown_op", f"{path}.op")

    try:
        return Criterion(
            type="criterion",
            field=field,
            op=op,
            value=normalized,
            value_type=value_type,
            unit=unit,
            enum=enum_norm,
            required=required,
            judgement_heavy=judgement_heavy,
            effect=effect,
        )
    except ValidationError:
        _fail("invalid_criterion", path)
    raise AssertionError("unreachable")


def _validate_node(raw: object, path: str, envelope_effect: RuleEffect) -> Node:
    if not isinstance(raw, Mapping):
        _fail("invalid_node", path)
    node_type = raw.get("type")
    if not isinstance(node_type, str) or node_type not in _NODE_TYPES:
        _fail("unknown_type", f"{path}.type")

    if node_type == "criterion":
        return _validate_criterion(raw, path, envelope_effect)

    if node_type in ("all", "any"):
        _check_mapping_keys(raw, frozenset({"type", "children"}), path)
        if "children" not in raw:
            _fail("missing_key", f"{path}.children")
        children_raw = raw["children"]
        if not isinstance(children_raw, (list, tuple)) or len(children_raw) == 0:
            _fail("invalid_children", f"{path}.children")
        children = [
            _validate_node(child, f"{path}.children[{i}]", envelope_effect)
            for i, child in enumerate(children_raw)
        ]
        cls = AllNode if node_type == "all" else AnyNode
        return cls(type=node_type, children=children)  # type: ignore[arg-type]

    if node_type == "not":
        _check_mapping_keys(raw, frozenset({"type", "child"}), path)
        if "child" not in raw:
            _fail("missing_key", f"{path}.child")
        child = _validate_node(raw["child"], f"{path}.child", envelope_effect)
        return NotNode(type="not", child=child)

    # when
    _check_mapping_keys(raw, frozenset({"type", "if", "then"}), path)
    for key in ("if", "then"):
        if key not in raw:
            _fail("missing_key", f"{path}.{key}")
    if_node = _validate_node(raw["if"], f"{path}.if", envelope_effect)
    then_node = _validate_node(raw["then"], f"{path}.then", envelope_effect)
    return WhenNode(type="when", if_=if_node, then=then_node)


def validate_envelope(raw: Mapping[str, object]) -> RuleEnvelope:
    """Validate a raw rule envelope mapping and return a strict RuleEnvelope."""
    if not isinstance(raw, Mapping):
        _fail("invalid_envelope", "$")
    _check_mapping_keys(raw, _ENVELOPE_KEYS, "$")
    for key in ("id", "version", "scheme", "effect", "status", "effective_from", "policy_refs", "root"):
        if key not in raw:
            _fail("missing_key", f"$.{key}")

    rule_id = raw["id"]
    if not isinstance(rule_id, str) or not _ID_RE.match(rule_id):
        _fail("invalid_id", "$.id")

    version = raw["version"]
    if not isinstance(version, str) or not _VERSION_RE.match(version):
        _fail("invalid_version", "$.version")

    scheme_raw = raw["scheme"]
    if not isinstance(scheme_raw, str):
        _fail("invalid_scheme", "$.scheme")
    try:
        scheme = SchemeId(scheme_raw)
    except ValueError:
        _fail("invalid_scheme", "$.scheme")

    effect_raw = raw["effect"]
    if not isinstance(effect_raw, str):
        _fail("invalid_effect", "$.effect")
    try:
        effect = RuleEffect(effect_raw)
    except ValueError:
        _fail("invalid_effect", "$.effect")

    status_raw = raw["status"]
    if not isinstance(status_raw, str):
        _fail("invalid_status", "$.status")
    try:
        status = RuleStatus(status_raw)
    except ValueError:
        _fail("invalid_status", "$.status")

    effective_from = _coerce_date(raw["effective_from"], "$.effective_from")
    valid_to_raw = raw.get("valid_to")
    valid_to = None if valid_to_raw is None else _coerce_date(valid_to_raw, "$.valid_to")
    if valid_to is not None and valid_to < effective_from:
        _fail("invalid_validity_window", "$.valid_to")

    refs_raw = raw["policy_refs"]
    if not isinstance(refs_raw, (list, tuple)) or len(refs_raw) == 0:
        _fail("invalid_policy_refs", "$.policy_refs")
    refs = [
        _validate_ref(ref, f"$.policy_refs[{i}]") for i, ref in enumerate(refs_raw)
    ]

    root = _validate_node(raw["root"], "$.root", effect)

    display_raw = raw.get("display")
    display: dict[str, str] | None = None
    if effect == RuleEffect.eligibility:
        if display_raw is not None:
            _fail("display_not_allowed", "$.display")
    else:
        if not isinstance(display_raw, Mapping) or len(display_raw) == 0:
            _fail("display_required", "$.display")
        if not isinstance(root, Criterion):
            _fail("invalid_informational_root", "$.root")
        if root.op not in (Op.eq, Op.in_):
            _fail("invalid_informational_root", "$.root.op")
        spec = FACT_FIELDS[root.field]
        if spec.enum is None:
            _fail("invalid_informational_root", "$.root.field")
        display = {}
        for key, text in display_raw.items():
            if not isinstance(key, str) or not isinstance(text, str) or not text.strip():
                _fail("invalid_display", "$.display")
            display[key] = text
        if set(display) != set(spec.enum):
            _fail("invalid_display", "$.display")

    try:
        return RuleEnvelope(
            id=rule_id,
            version=version,
            scheme=scheme,
            effect=effect,
            status=status,
            effective_from=effective_from,
            valid_to=valid_to,
            policy_refs=refs,
            root=root,
            display=display,
        )
    except ValidationError:
        _fail("invalid_envelope", "$")
    raise AssertionError("unreachable")


__all__ = [
    "AllNode",
    "AnyNode",
    "Criterion",
    "Node",
    "NotNode",
    "Op",
    "RuleEnvelope",
    "RuleSchemaError",
    "RuleStatus",
    "WhenNode",
    "validate_envelope",
]
