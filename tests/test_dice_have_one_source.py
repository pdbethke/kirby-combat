"""kirby-cost derives the dice; this package acts on them.

These are not tests of the arithmetic -- kirby-cost's own oracle suite does
that against Hero Designer. They are tests that this package does not have a
SECOND copy of the arithmetic.

It did. "5 STR to the die" existed three times across two repositories: in
kirby-cost's `Strength.damage_dice`, in `str_strike_view`, and in the STR
added to a weapon here (now kirby-cost's `add_strength`). They agreed, and nothing was keeping them that way. The
next person to touch one would not have known the others existed, and both
answers would have looked plausible.
"""
import pytest

from kirby_cost.engine.damage import strike_dice


@pytest.mark.parametrize("strength", range(0, 61))
def test_a_bare_strike_reports_the_engine_dice(strength):
    """The half-die is the part a re-derivation loses: STR 13 is 2 1/2d6,
    and `STR // 5` alone would say 2d6."""
    assert strike_dice(strength) == (strength // 5, (strength % 5) >= 3)


def test_the_half_die_is_actually_exercised():
    """Guards the guard. A range that never produced a half-die would make
    every assertion above pass for the wrong reason."""
    halves = [s for s in range(0, 61) if strike_dice(s)[1]]
    assert len(halves) == 24, f"expected 24 STR values to buy a half-die, got {len(halves)}"


def test_kirby_cost_is_a_hard_dependency():
    """It is imported at module scope above. If it were still optional this
    file would not collect -- which is the point: there is no configuration
    in which this package runs without the engine that owns its numbers."""
    import kirby_cost
    assert kirby_cost.__file__
