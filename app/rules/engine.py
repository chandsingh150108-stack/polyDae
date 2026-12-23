"""Pure deterministic strong-Kleene rule engine (contract §0, §3)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal

from app.domain.models import (
    DecisionOutcome,
    EDUCATION_RANK,
    EvaluationResult,
    FACT_FIELDS,
    FactFieldSpec,
    RuleEffect,
    RuleResult,
    Scalar,
    Tri,
    validate_fact_value,
)
from app.rules.dsl import (
    AllNode,
    AnyNode,
    Criterion,
    Node,
    NotNode,
    Op,
    RuleEnvelope,
    RuleStatus,
    WhenNode,
)


def tri_not(value: Tri) -> Tri:
    if value is Tri.PASS:
        return Tri.FAIL
    if value is Tri.FAIL:
        return Tri.PASS
    return Tri.UNKNOWN


def tri_and(left: Tri, right: Tri) -> Tri:
    if left is Tri.FAIL or right is Tri.FAIL:
        return Tri.FAIL
    if left is Tri.UNKNOWN or right is Tri.UNKNOWN:
        return Tri.UNKNOWN
    return Tri.PASS


def tri_or(left: Tri, right: Tri) -> Tri:
    if left is Tri.PASS or right is Tri.PASS:
        return Tri.PASS
    if left is Tri.UNKNOWN or right is Tri.UNKNOWN:
        return Tri.UNKNOWN
    return Tri.FAIL


def tri_when(condition: Tri, then: Tri) -> Tri:
    if condition is Tri.FAIL:
        return Tri.PASS
    if condition is Tri.PASS:
        return then
    return Tri.UNKNOWN


class _EvalContext:
    def __init__(self, facts: Mapping[str, Scalar]) -> None:
        self.facts = facts
        self.used_fields: set[str] = set()
        self.missing_paths: set[str] = set()


def _typed_fact_value(spec: FactFieldSpec, raw: object) -> Scalar:
    """Validate a present fact strictly against its field type/range."""
    vt = spec.value_type
    if vt == "boolean":
        if not isinstance(raw, bool):
            raise ValueError("invalid_type")
    elif vt == "integer":
        if isinstance(raw, bool) or not isinstance(raw, (int, Decimal)):
            raise ValueError("invalid_type")
        if isinstance(raw, Decimal) and (
            not raw.is_finite() or raw != raw.to_integral_value()
        ):
            raise ValueError("invalid_type")
    elif vt == "decimal":
        if isinstance(raw, bool) or not isinstance(raw, (int, Decimal)):
            raise ValueError("invalid_type")
    elif vt in ("enum", "date", "string"):
        if not isinstance(raw, str):
            raise ValueError("invalid_type")
    else:  # pragma: no cover - closed vocabulary
        raise ValueError("invalid_type")
    return validate_fact_value(spec.field_path, raw)


def _as_decimal(value: Scalar) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):  # pragma: no cover - validated upstream
        raise ValueError("invalid_type")
    if isinstance(value, int):
        return Decimal(value)
    raise ValueError("invalid_type")


def _eval_criterion(node: Criterion, ctx: _EvalContext) -> Tri:
    field = node.field
    ctx.used_fields.add(field)
    spec = FACT_FIELDS[field]
    if field not in ctx.facts:
        if node.required:
            ctx.missing_paths.add(field)
            return Tri.UNKNOWN
        return Tri.PASS
    try:
        value = _typed_fact_value(spec, ctx.facts[field])
    except ValueError:
        ctx.missing_paths.add(field)
        return Tri.UNKNOWN

    op = node.op
    result: bool
    if op is Op.eq:
        result = value == node.value
    elif op is Op.ne:
        result = value != node.value
    elif op is Op.gt:
        result = _as_decimal(value) > _as_decimal(node.value)  # type: ignore[arg-type]
    elif op is Op.gte:
        result = _as_decimal(value) >= _as_decimal(node.value)  # type: ignore[arg-type]
    elif op is Op.lt:
        result = _as_decimal(value) < _as_decimal(node.value)  # type: ignore[arg-type]
    elif op is Op.lte:
        result = _as_decimal(value) <= _as_decimal(node.value)  # type: ignore[arg-type]
    elif op is Op.in_:
        result = value in node.value  # type: ignore[operator]
    elif op is Op.not_in:
        result = value not in node.value  # type: ignore[operator]
    elif op is Op.gte_rank:
        result = EDUCATION_RANK[str(value)] >= EDUCATION_RANK[str(node.value)]
    elif op is Op.lte_rank:
        result = EDUCATION_RANK[str(value)] <= EDUCATION_RANK[str(node.value)]
    else:  # pragma: no cover - closed Op
        raise ValueError("unknown_op")

    tri = Tri.PASS if result else Tri.FAIL
    if tri is Tri.FAIL and node.judgement_heavy:
        return Tri.UNKNOWN
    return tri


def _eval_node(node: Node, ctx: _EvalContext) -> Tri:
    if isinstance(node, Criterion):
        return _eval_criterion(node, ctx)
    if isinstance(node, AllNode):
        result = Tri.PASS
        for child in node.children:
            result = tri_and(result, _eval_node(child, ctx))
            if result is Tri.FAIL:
                return Tri.FAIL
        return result
    if isinstance(node, AnyNode):
        result = Tri.FAIL
        for child in node.children:
            result = tri_or(result, _eval_node(child, ctx))
            if result is Tri.PASS:
                return Tri.PASS
        return result
    if isinstance(node, NotNode):
        return tri_not(_eval_node(node.child, ctx))
    if isinstance(node, WhenNode):
        condition = _eval_node(node.if_, ctx)
        if condition is Tri.FAIL:
            return Tri.PASS
        if condition is Tri.UNKNOWN:
            return Tri.UNKNOWN
        return _eval_node(node.then, ctx)
    raise ValueError("unknown_node")


def _eval_informational(rule: RuleEnvelope, ctx: _EvalContext) -> tuple[Tri, str | None]:
    root = rule.root
    if not isinstance(root, Criterion):  # pragma: no cover - envelope validation
        raise ValueError("invalid_informational_root")
    field = root.field
    ctx.used_fields.add(field)
    if field not in ctx.facts:
        ctx.missing_paths.add(field)
        return Tri.UNKNOWN, None
    spec = FACT_FIELDS[field]
    try:
        value = _typed_fact_value(spec, ctx.facts[field])
    except ValueError:
        ctx.missing_paths.add(field)
        return Tri.UNKNOWN, None
    display = rule.display or {}
    key = str(value)
    if key in display:
        return Tri.PASS, display[key]
    return Tri.FAIL, None


def evaluate_rule(rule: RuleEnvelope, facts: Mapping[str, Scalar]) -> RuleResult:
    """Evaluate one rule on accepted facts (typed scalars keyed by field_path)."""
    if rule.status is not RuleStatus.active:
        raise ValueError("inactive_rule")
    ctx = _EvalContext(facts)
    informational: str | None = None
    if rule.effect is RuleEffect.informational:
        status, informational = _eval_informational(rule, ctx)
    else:
        status = _eval_node(rule.root, ctx)
    return RuleResult(
        rule_id=rule.id,
        rule_version=rule.version,
        effect=rule.effect,
        status=status,
        used_fields=sorted(ctx.used_fields),
        missing_paths=sorted(ctx.missing_paths),
        informational=informational,
    )


def decide(rules: Sequence[RuleEnvelope], facts: Mapping[str, Scalar]) -> EvaluationResult:
    """Evaluate all active rules; informational rules never affect the outcome."""
    active = [rule for rule in rules if rule.status is RuleStatus.active]
    eligibility = [rule for rule in active if rule.effect is RuleEffect.eligibility]
    if not eligibility:
        raise ValueError("no_eligibility_rules")

    ordered = sorted(active, key=lambda rule: rule.id)
    rule_results = [evaluate_rule(rule, facts) for rule in ordered]
    elig_results = [
        result for result in rule_results if result.effect is RuleEffect.eligibility
    ]

    if any(result.status is Tri.FAIL for result in elig_results):
        outcome = DecisionOutcome.ineligible
    elif any(result.status is Tri.UNKNOWN for result in elig_results):
        outcome = DecisionOutcome.needs_review
    else:
        outcome = DecisionOutcome.eligible

    missing = sorted(
        {path for result in elig_results for path in result.missing_paths}
    )
    return EvaluationResult(
        outcome=outcome,
        rule_results=rule_results,
        eligibility_missing_paths=missing,
    )


__all__ = [
    "decide",
    "evaluate_rule",
    "tri_and",
    "tri_not",
    "tri_or",
    "tri_when",
]
