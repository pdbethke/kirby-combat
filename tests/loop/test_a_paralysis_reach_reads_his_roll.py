"""The Mental Paralysis offer reads the perception roll he made (final
review M2).

`entangle_offers._in_reach` read the actor's perception of the held man
through the no-dice door (`concealment.perception_of` with `NoDice`), so
within 2 m of an Invisible man (a Fringe PER roll, 6E1 p.242) it said "does
not reach" even when the roll at the top of his Phase had found him, and the
offer to free him with a Mental Blast was never made. It now reads his own
`sight.Sight`, as the menu's gate does: the recorded roll decides, and no
roll is drawn.

Fixture: alice is Invisible, bob 1 m off. Which seeds find her is read off
the recorded roll, not assumed.
"""
from __future__ import annotations

from combat_fixtures import an_invisible_fighter_session
from kirby_dice import RandomRoller

from kirby_combat.entangle_offers import _in_reach
from kirby_combat.sight import Sight, roll_perception


def _after_his_roll(seed):
    s = roll_perception(an_invisible_fighter_session(True), "bob", RandomRoller(seed=seed))
    return s, s.combatants["bob"], s.combatants["alice"]


def test_the_paralysis_reach_agrees_with_his_recorded_roll():
    answers = set()
    for seed in range(1, 12):
        s, bob, alice = _after_his_roll(seed)
        found = Sight.for_session(s, "bob").of(bob, alice, s.scene).targetable_mental
        reach = _in_reach(s, bob, alice, None, 2.0, paralysis=True)
        assert reach == found, seed
        answers.add(reach)
    # Both answers occur, so the agreement is not vacuous.
    assert answers == {True, False}


def test_unrolled_he_does_not_reach_him():
    """No roll on the log: the contest nobody rolled is lost (`NotRolled`)."""
    s = an_invisible_fighter_session(True)
    assert not _in_reach(s, s.combatants["bob"], s.combatants["alice"], None, 2.0,
                         paralysis=True)
