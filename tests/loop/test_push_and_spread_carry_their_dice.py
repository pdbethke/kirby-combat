"""A Push and a Spread resolve the attack AS ROLLED, Damage Negation included.

RULING R13 (controller, 2026-12-03): the pushed or spread count rides on the
power (`damage_dice`), so Damage Negation (6E1 p.183: it reduces the attack
before the roll) trims the attack that is actually rolled. Before, a Push's
extra Damage Class (6E2 p.133) was the first die Negation threw away, and a
Spread's (6E2 p.50) trim was taken of the unspread count, so Negation
missed it entirely. POINTS behaviour change for those two maneuvers against
Damage Negation.
"""
from __future__ import annotations

from kirby_dice import RandomRoller

import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
from kirby_combat.loop import run_guarded_phase
from kirby_combat.models import DefenseItem
from kirby_combat.side import Side
from kirby_combat.squads import KEEP_ORDERS
from kirby_combat.synthetic import synthetic_combatant
from tests.guards import OUT_OF_REACH
from tests.loop.conftest import blast, encounter_of

_ED = 3


def _through(kept):
    """(STUN, BODY) the kept Normal dice put past ED (6E2 p.98, p.103)."""
    from kirby_combat.resolution.damage import _body_for_normal_die, stun_for_body_taken

    body = max(0, sum(_body_for_normal_die(v) for v in kept) - _ED)
    return stun_for_body_taken(max(0, sum(kept) - _ED), body), body


def _men():
    shooter = synthetic_combatant(
        id="a", name="a", ocv=12, dcv=5, spd=4, dex=30, pd=4, ed=4,
        max_stun=40, max_body=12, max_end=60, side=Side.named("x"),
        attacks=[blast("a-eb", 6)])
    negator = synthetic_combatant(
        id="b", name="b", ocv=3, dcv=1, spd=2, dex=5, pd=4, ed=_ED,
        max_stun=200, max_body=12, max_end=40, side=Side.named("y"),
        defenses=[DefenseItem(name="Negate Energy", damage_negation=2,
                              damage_class="energy", dr_resistant=True, on_sheet=False)])
    return shooter, negator


def _played(kind: str):
    class _Picks:
        def give_orders(self, page):
            return KEEP_ORDERS

        def choose(self, situation):
            if getattr(situation, "out_of_turn", None) is not None:
                return situation.menu[0].action_id
            return next(a.action_id for a in situation.menu if a.kind == kind)

    for seed in range(1, 60):
        step = run_guarded_phase(encounter_of(*_men(), seed=seed), _Picks(),
                                 roller=RandomRoller(seed=seed), on_unresolvable="raise",
                                 guards=OUT_OF_REACH, campaign=None)
        assert step.kind == kind
        (row,) = [e for e in step.events if e.kind == "ActionResolved"
                  and (e.result_payload or {}).get("target_id") == "b"]
        payload = row.result_payload
        if payload["hit"]:
            return payload
    raise AssertionError(f"no {kind} hit in 59 seeds")


def test_damage_negation_trims_a_push_as_rolled():
    """6d6 pushed is 7d6; Negation 2 leaves the first 5 dice, the pushed DC
    kept. (Before: trimmed from the sheet's 6, to 4 dice.)"""
    payload = _played("push")
    rolled = payload["dice_rolled"]["damage"]
    assert len(rolled) == 7
    assert (payload["stun_dealt"], payload["body_dealt"]) == _through(rolled[:5])
    assert _through(rolled[:5]) != _through(rolled[:4]), "the pin must bite"


def test_damage_negation_trims_a_spread_as_rolled():
    """6d6 spread by 2 is 4d6; Negation 2 leaves the first 2 dice. (Before:
    trimmed from the unspread 6 to 4, which kept every die rolled.)"""
    payload = _played("spread")
    rolled = payload["dice_rolled"]["damage"]
    assert len(rolled) == 4
    assert (payload["stun_dealt"], payload["body_dealt"]) == _through(rolled[:2])
    assert _through(rolled[:2]) != _through(rolled), "the pin must bite"
