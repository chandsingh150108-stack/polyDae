"""Engine semantics and boundary cases for R01-R09 (contract §3, §8)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain.models import DecisionOutcome, RuleEffect, Tri
from app.rules import decide, evaluate_rule, load_rule_envelopes
from app.rules.dsl import RuleStatus

P = Tri.PASS
F = Tri.FAIL
U = Tri.UNKNOWN


@pytest.fixture(scope="module")
def rules():
    return load_rule_envelopes()


def pmegp_facts(**overrides):
    facts = {
        "age": 30,
        "project_type": "new",
        "sector": "manufacturing",
        "project_cost_inr": 1_000_000,
        "education_level": "graduate",
        "family_availed_pmegp": False,
        "udyam_registered": True,
        "activity_on_negative_list": False,
        "pmegp_judgement_clear": True,
        "defaulted_to_bank": False,
        "applicant_category": "general",
    }
    facts.update(overrides)
    return facts


def sui_facts(**overrides):
    facts = {
        "age": 30,
        "first_time_venture": True,
        "entity_type": "individual",
        "applicant_category": "woman",
        "qualifying_promoter_control_pct": Decimal("51"),
        "defaulted_to_bank": False,
        "loan_amount_inr": 5_000_000,
        "own_contribution_pct": Decimal("15"),
    }
    facts.update(overrides)
    return facts


def pmegp_rules(rules):
    return [rules[f"R0{i}"] for i in range(1, 7)]


def sui_rules(rules):
    return [rules[f"R0{i}"] for i in range(7, 10)]


# --- R01 -------------------------------------------------------------------


@pytest.mark.parametrize(
    "facts,status,missing",
    [
        ({"age": 18}, F, []),
        ({"age": 19}, P, []),
        ({"age": 120}, P, []),
        ({}, U, ["age"]),
    ],
)
def test_r01_age_boundary(rules, facts, status, missing):
    result = evaluate_rule(rules["R01"], facts)
    assert result.status is status
    assert result.missing_paths == missing
    assert result.used_fields == ["age"]
    assert result.effect is RuleEffect.eligibility


# --- R02 -------------------------------------------------------------------


@pytest.mark.parametrize(
    "facts,status,missing",
    [
        ({"project_type": "new"}, P, []),
        ({"project_type": "expansion"}, F, []),
        ({"project_type": "upgrade"}, F, []),
        ({}, U, ["project_type"]),
        ({"project_type": "not-an-enum"}, U, ["project_type"]),
    ],
)
def test_r02_new_project_only(rules, facts, status, missing):
    result = evaluate_rule(rules["R02"], facts)
    assert result.status is status
    assert result.missing_paths == missing


# --- R03 -------------------------------------------------------------------


@pytest.mark.parametrize(
    "facts,status,missing",
    [
        # manufacturing threshold is strictly > 1,000,000
        ({"sector": "manufacturing", "project_cost_inr": 1_000_000}, P, []),
        ({"sector": "manufacturing", "project_cost_inr": 1_000_001}, U, ["education_level"]),
        (
            {"sector": "manufacturing", "project_cost_inr": 1_000_001, "education_level": "none"},
            F,
            [],
        ),
        (
            {"sector": "manufacturing", "project_cost_inr": 1_000_001, "education_level": "class_8"},
            P,
            [],
        ),
        (
            {"sector": "manufacturing", "project_cost_inr": 1_000_001, "education_level": "class_10"},
            P,
            [],
        ),
        # service threshold is strictly > 500,000
        ({"sector": "service", "project_cost_inr": 500_000}, P, []),
        ({"sector": "service", "project_cost_inr": 500_001}, U, ["education_level"]),
        (
            {"sector": "service", "project_cost_inr": 500_001, "education_level": "class_8"},
            P,
            [],
        ),
        (
            {"sector": "service", "project_cost_inr": 500_001, "education_level": "none"},
            F,
            [],
        ),
        # trading never triggers the condition -> PASS (not applicable)
        ({"sector": "trading", "project_cost_inr": 9_000_000}, P, []),
        # missing branches
        ({"project_cost_inr": 2_000_000}, U, ["sector"]),
        ({"sector": "manufacturing"}, U, ["project_cost_inr"]),
        (
            {"sector": "manufacturing", "project_cost_inr": 2_000_000},
            U,
            ["education_level"],
        ),
    ],
)
def test_r03_conditional_education(rules, facts, status, missing):
    result = evaluate_rule(rules["R03"], facts)
    assert result.status is status
    assert result.missing_paths == missing


def test_r03_condition_fail_does_not_consult_education(rules):
    result = evaluate_rule(
        rules["R03"], {"sector": "manufacturing", "project_cost_inr": 1_000_000}
    )
    assert result.status is P  # condition FAIL -> when passes (not applicable)
    assert result.used_fields == ["project_cost_inr", "sector"]
    assert result.missing_paths == []


def test_r03_missing_condition_error_does_not_consult_education(rules):
    result = evaluate_rule(rules["R03"], {"project_cost_inr": 2_000_000})
    assert result.status is U
    assert "education_level" not in result.used_fields
    assert result.missing_paths == ["sector"]


# --- R04 -------------------------------------------------------------------


@pytest.mark.parametrize(
    "facts,status,missing",
    [
        ({"sector": "manufacturing", "project_cost_inr": 5_000_000}, P, []),
        ({"sector": "manufacturing", "project_cost_inr": 5_000_001}, F, []),
        ({"sector": "service", "project_cost_inr": 2_000_000}, P, []),
        ({"sector": "service", "project_cost_inr": 2_000_001}, F, []),
        ({"sector": "trading", "project_cost_inr": 2_000_000}, P, []),
        ({"sector": "trading", "project_cost_inr": 2_000_001}, F, []),
        # manufacturing may exceed the service/trading cap
        ({"sector": "manufacturing", "project_cost_inr": 2_000_001}, P, []),
        ({"sector": "service", "project_cost_inr": 3_000_000}, F, []),
        ({"sector": "manufacturing"}, U, ["project_cost_inr"]),
        ({"project_cost_inr": 1_000_000}, U, ["sector"]),
    ],
)
def test_r04_project_cost_caps(rules, facts, status, missing):
    result = evaluate_rule(rules["R04"], facts)
    assert result.status is status
    assert result.missing_paths == missing
    assert result.used_fields == sorted(result.used_fields)


# --- R05 informational -----------------------------------------------------


@pytest.mark.parametrize(
    "category,display",
    [
        ("general", "15% urban / 25% rural"),
        ("woman", "25% urban / 35% rural"),
        ("sc_st", "25% urban / 35% rural"),
    ],
)
def test_r05_display_map(rules, category, display):
    result = evaluate_rule(rules["R05"], {"applicant_category": category})
    assert result.status is P
    assert result.informational == display
    assert result.effect is RuleEffect.informational
    assert result.missing_paths == []
    assert result.used_fields == ["applicant_category"]


def test_r05_missing_is_unknown_and_not_computable(rules):
    result = evaluate_rule(rules["R05"], {})
    assert result.status is U
    assert result.informational is None
    assert result.missing_paths == ["applicant_category"]
    assert result.used_fields == ["applicant_category"]


def test_r05_invalid_value_is_unknown_and_missing(rules):
    result = evaluate_rule(rules["R05"], {"applicant_category": "tourist"})
    assert result.status is U
    assert result.informational is None
    assert result.missing_paths == ["applicant_category"]


def test_r05_excluded_from_aggregation(rules):
    facts = pmegp_facts()
    del facts["applicant_category"]
    result = decide(pmegp_rules(rules), facts)
    # All eligibility rules pass; R05 UNKNOWN must not force needs_review.
    assert result.outcome is DecisionOutcome.eligible
    assert result.eligibility_missing_paths == []
    by_id = {r.rule_id: r for r in result.rule_results}
    assert by_id["R05"].effect is RuleEffect.informational
    assert by_id["R05"].status is U
    assert by_id["R05"].informational is None
    assert [r.rule_id for r in result.rule_results] == [
        "R01", "R02", "R03", "R04", "R05", "R06"
    ]


def test_r05_display_present_does_not_override_eligibility_fail(rules):
    facts = pmegp_facts(age=18)
    result = decide(pmegp_rules(rules), facts)
    assert result.outcome is DecisionOutcome.ineligible
    by_id = {r.rule_id: r for r in result.rule_results}
    assert by_id["R05"].status is P
    assert by_id["R05"].informational == "15% urban / 25% rural"


def test_decide_requires_at_least_one_eligibility_rule(rules):
    with pytest.raises(ValueError):
        decide([rules["R05"]], pmegp_facts())
    with pytest.raises(ValueError):
        decide([], pmegp_facts())


# --- R06 judgement-heavy coercion -----------------------------------------


def test_r06_all_clear_passes(rules):
    result = evaluate_rule(rules["R06"], pmegp_facts())
    assert result.status is P
    assert result.missing_paths == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("activity_on_negative_list", True),
        ("pmegp_judgement_clear", False),
        ("defaulted_to_bank", True),
    ],
)
def test_r06_judgement_heavy_fail_coerced_to_unknown(rules, field, value):
    result = evaluate_rule(rules["R06"], pmegp_facts(**{field: value}))
    assert result.status is U
    assert result.missing_paths == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("family_availed_pmegp", True),
        ("udyam_registered", False),
    ],
)
def test_r06_objective_fail_stays_fail(rules, field, value):
    result = evaluate_rule(rules["R06"], pmegp_facts(**{field: value}))
    assert result.status is F


def test_r06_objective_fail_with_judgement_fail_stays_fail(rules):
    result = evaluate_rule(
        rules["R06"],
        pmegp_facts(family_availed_pmegp=True, defaulted_to_bank=True),
    )
    assert result.status is F


@pytest.mark.parametrize(
    "field",
    [
        "family_availed_pmegp",
        "udyam_registered",
        "activity_on_negative_list",
        "pmegp_judgement_clear",
        "defaulted_to_bank",
    ],
)
def test_r06_missing_field_unknown(rules, field):
    facts = pmegp_facts()
    del facts[field]
    result = evaluate_rule(rules["R06"], facts)
    assert result.status is U
    assert result.missing_paths == [field]


# --- R07 -------------------------------------------------------------------


@pytest.mark.parametrize(
    "facts,status,missing",
    [
        ({"age": 19, "first_time_venture": True}, P, []),
        ({"age": 18, "first_time_venture": True}, F, []),
        ({"age": 19, "first_time_venture": False}, F, []),
        ({"age": 19}, U, ["first_time_venture"]),
        ({"first_time_venture": True}, U, ["age"]),
    ],
)
def test_r07_age_and_first_time(rules, facts, status, missing):
    result = evaluate_rule(rules["R07"], facts)
    assert result.status is status
    assert result.missing_paths == missing


# --- R08 -------------------------------------------------------------------


@pytest.mark.parametrize(
    "facts,status,missing",
    [
        ({"entity_type": "individual", "applicant_category": "woman"}, P, []),
        ({"entity_type": "individual", "applicant_category": "sc_st"}, P, []),
        ({"entity_type": "individual", "applicant_category": "general"}, F, []),
        (
            {"entity_type": "non_individual", "qualifying_promoter_control_pct": Decimal("51")},
            P,
            [],
        ),
        (
            {"entity_type": "non_individual", "qualifying_promoter_control_pct": Decimal("50.99")},
            F,
            [],
        ),
        (
            {"entity_type": "non_individual", "qualifying_promoter_control_pct": Decimal("100")},
            P,
            [],
        ),
        ({"entity_type": "non_individual"}, U, ["qualifying_promoter_control_pct"]),
        ({"entity_type": "individual"}, U, ["applicant_category"]),
        (
            {"applicant_category": "woman", "qualifying_promoter_control_pct": Decimal("51")},
            U,
            ["entity_type"],
        ),
    ],
)
def test_r08_applicant_branches(rules, facts, status, missing):
    result = evaluate_rule(rules["R08"], facts)
    assert result.status is status
    assert result.missing_paths == missing


# --- R09 -------------------------------------------------------------------


@pytest.mark.parametrize(
    "facts,status,missing",
    [
        (
            {"defaulted_to_bank": False, "loan_amount_inr": 1_000_000, "own_contribution_pct": Decimal("10")},
            P,
            [],
        ),
        (
            {"defaulted_to_bank": False, "loan_amount_inr": 10_000_000, "own_contribution_pct": Decimal("10")},
            P,
            [],
        ),
        (
            {"defaulted_to_bank": False, "loan_amount_inr": 999_999, "own_contribution_pct": Decimal("10")},
            F,
            [],
        ),
        (
            {"defaulted_to_bank": False, "loan_amount_inr": 10_000_001, "own_contribution_pct": Decimal("10")},
            F,
            [],
        ),
        (
            {"defaulted_to_bank": False, "loan_amount_inr": 5_000_000, "own_contribution_pct": Decimal("10")},
            P,
            [],
        ),
        (
            {"defaulted_to_bank": False, "loan_amount_inr": 5_000_000, "own_contribution_pct": Decimal("9.99")},
            F,
            [],
        ),
        (
            {"defaulted_to_bank": True, "loan_amount_inr": 5_000_000, "own_contribution_pct": Decimal("10")},
            F,
            [],
        ),
        (
            {"defaulted_to_bank": False, "own_contribution_pct": Decimal("10")},
            U,
            ["loan_amount_inr"],
        ),
        (
            {"defaulted_to_bank": False, "loan_amount_inr": 5_000_000},
            U,
            ["own_contribution_pct"],
        ),
    ],
)
def test_r09_default_loan_range_and_contribution(rules, facts, status, missing):
    result = evaluate_rule(rules["R09"], facts)
    assert result.status is status
    assert result.missing_paths == missing


# --- Top-level aggregation and ordering -----------------------------------


def test_decide_all_pass_eligible_and_ordered(rules):
    result = decide(pmegp_rules(rules), pmegp_facts())
    assert result.outcome is DecisionOutcome.eligible
    assert result.eligibility_missing_paths == []
    assert [r.rule_id for r in result.rule_results] == [
        "R01", "R02", "R03", "R04", "R05", "R06"
    ]
    assert all(r.status is P for r in result.rule_results)


def test_decide_any_fail_ineligible_even_with_unknown(rules):
    facts = pmegp_facts(age=18, sector="manufacturing")
    del facts["project_type"]  # R02 UNKNOWN
    result = decide(pmegp_rules(rules), facts)
    assert result.outcome is DecisionOutcome.ineligible
    statuses = {r.rule_id: r.status for r in result.rule_results}
    assert statuses["R01"] is F
    assert statuses["R02"] is U


def test_decide_unknown_without_fail_needs_review(rules):
    facts = pmegp_facts()
    del facts["project_type"]
    result = decide(pmegp_rules(rules), facts)
    assert result.outcome is DecisionOutcome.needs_review
    assert "project_type" in result.eligibility_missing_paths


def test_decide_zero_accepted_facts_needs_review_never_terminal(rules):
    for rule_list in (pmegp_rules(rules), sui_rules(rules)):
        result = decide(rule_list, {})
        assert result.outcome is DecisionOutcome.needs_review
        assert all(
            r.status is U for r in result.rule_results if r.effect is RuleEffect.eligibility
        )
        assert result.eligibility_missing_paths == sorted(
            result.eligibility_missing_paths
        )


def test_decide_sui_all_pass_and_ordering(rules):
    result = decide(sui_rules(rules), sui_facts())
    assert result.outcome is DecisionOutcome.eligible
    assert [r.rule_id for r in result.rule_results] == ["R07", "R08", "R09"]


def test_decide_ignores_informational_missing_paths_in_aggregate(rules):
    facts = pmegp_facts()
    del facts["applicant_category"]
    result = decide(pmegp_rules(rules), facts)
    assert "applicant_category" not in result.eligibility_missing_paths


def test_inactive_rule_does_not_evaluate(rules):
    inactive = rules["R01"].model_copy(update={"status": RuleStatus.inactive})
    with pytest.raises(ValueError):
        evaluate_rule(inactive, {"age": 30})
    # decide ignores inactive rules; with only an inactive eligibility rule it fails.
    with pytest.raises(ValueError):
        decide([inactive], {"age": 30})
    # Inactive informational rule is omitted from results.
    inactive_info = rules["R05"].model_copy(update={"status": RuleStatus.inactive})
    result = decide(pmegp_rules(rules) + [inactive_info], pmegp_facts())
    assert result.outcome is DecisionOutcome.eligible
    assert len(result.rule_results) == 6
