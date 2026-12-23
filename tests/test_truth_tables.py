"""Strong-Kleene truth tables for all connectives (contract §3, §8; plan §7)."""

import pytest

from app.domain.models import Tri

P = Tri.PASS
F = Tri.FAIL
U = Tri.UNKNOWN

from app.rules.engine import tri_and, tri_not, tri_or, tri_when  # noqa: E402

VALUES = [P, F, U]

# Copied verbatim from plan §7:
# | A | B | A AND B | A OR B |
# | PASS | PASS | PASS | PASS |
# | PASS | FAIL | FAIL | PASS |
# | PASS | UNKNOWN | UNKNOWN | PASS |
# | FAIL | FAIL | FAIL | FAIL |
# | FAIL | UNKNOWN | FAIL | UNKNOWN |
# | UNKNOWN | UNKNOWN | UNKNOWN | UNKNOWN |
AND_TABLE = [
    (P, P, P),
    (P, F, F),
    (P, U, U),
    (F, F, F),
    (F, U, F),
    (U, U, U),
]


def _expected_and(a: Tri, b: Tri) -> Tri:
    if a is F or b is F:
        return F
    if a is U or b is U:
        return U
    return P


def _expected_or(a: Tri, b: Tri) -> Tri:
    if a is P or b is P:
        return P
    if a is U or b is U:
        return U
    return F


def _expected_when(cond: Tri, then: Tri) -> Tri:
    if cond is F:
        return P
    if cond is P:
        return then
    return U


@pytest.mark.parametrize("a", VALUES)
@pytest.mark.parametrize("b", VALUES)
def test_and_all_3x3_pairs(a: Tri, b: Tri) -> None:
    assert tri_and(a, b) is _expected_and(a, b)


@pytest.mark.parametrize("a", VALUES)
@pytest.mark.parametrize("b", VALUES)
def test_or_all_3x3_pairs(a: Tri, b: Tri) -> None:
    assert tri_or(a, b) is _expected_or(a, b)


@pytest.mark.parametrize("a,b,expected", AND_TABLE)
def test_and_table_literal(a: Tri, b: Tri, expected: Tri) -> None:
    assert tri_and(a, b) is expected
    # Commutativity for all pairs.
    assert tri_and(b, a) is expected


@pytest.mark.parametrize("a", VALUES)
def test_not_swaps_pass_fail_preserves_unknown(a: Tri) -> None:
    expected = {P: F, F: P, U: U}[a]
    assert tri_not(a) is expected


@pytest.mark.parametrize("cond", VALUES)
@pytest.mark.parametrize("then", VALUES)
def test_when_all_3x3_pairs(cond: Tri, then: Tri) -> None:
    assert tri_when(cond, then) is _expected_when(cond, then)


def test_and_or_identities() -> None:
    for v in VALUES:
        assert tri_and(v, P) is v
        assert tri_and(v, F) is F
        assert tri_or(v, P) is P
        assert tri_or(v, F) is v
        assert tri_not(tri_not(v)) is v
