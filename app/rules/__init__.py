"""Rules DSL, engine, and loader exports (contract §3)."""

from app.rules.dsl import (
    AllNode,
    AnyNode,
    Criterion,
    Node,
    NotNode,
    Op,
    RuleEnvelope,
    RuleSchemaError,
    RuleStatus,
    WhenNode,
    validate_envelope,
)
from app.rules.engine import (
    decide,
    evaluate_rule,
    tri_and,
    tri_not,
    tri_or,
    tri_when,
)
from app.rules.loader import (
    RULES_DIR,
    SCHEMES_DIR,
    assert_not_stale,
    load_rule_envelopes,
    load_rules_for_scheme,
    load_schemes,
    verify_rule_set,
)

__all__ = [
    "AllNode",
    "AnyNode",
    "Criterion",
    "Node",
    "NotNode",
    "Op",
    "RULES_DIR",
    "RuleEnvelope",
    "RuleSchemaError",
    "RuleStatus",
    "SCHEMES_DIR",
    "WhenNode",
    "assert_not_stale",
    "decide",
    "evaluate_rule",
    "load_rule_envelopes",
    "load_rules_for_scheme",
    "load_schemes",
    "tri_and",
    "tri_not",
    "tri_or",
    "tri_when",
    "validate_envelope",
    "verify_rule_set",
]
