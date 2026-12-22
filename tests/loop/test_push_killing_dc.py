"""A Push adds Damage Classes, and a Killing die is three of them.

A Push adds Active Points (6E2 p.133); a Damage Class is 5 Active Points,
one Normal die or a third of a Killing die (6E2 p.97). The engine's Push
added a whole die to the attack, which is one DC for Normal damage but
three for Killing: 1d6 Killing pushed for 5 END came out 2d6 (6 DC), not
1d6+1 (4 DC).
"""
from __future__ import annotations

from kirby_dice import RandomRoller

import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
from kirby_combat.loop import run_guarded_phase
from kirby_combat.models import AttackPower
from kirby_combat.resolution.damage_taken import pushed_power
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side
from kirby_combat.squads import KEEP_ORDERS
from kirby_combat.synthetic import synthetic_combatant
from tests.guards import OUT_OF_REACH
from tests.loop.conftest import blast, encounter_of


def _spines(dice: int, *, half: bool = False) -> AttackPower:
    """A hand-built ranged Killing attack, Peter's own kind of thing."""
    return AttackPower(
        xmlid="RKA", name="Spines", damage_dice=dice, half_die=half,
        plus_one=False, damage_type="killing", defense_type="pd",
        range_m=30.0, uses_str=False, str_min=0, armor_piercing=0,
        penetrating=0, increased_stun_mult=0, source_id="spines",
        reduced_penetration=False, reduced_by_range=False,
        weapon_reach_m=0.0, is_ranged=True, line_of_sight=False,
    )


def _dice(power):
    return (power.damage_dice, power.half_die, power.plus_one)


def test_a_pushed_killing_die_gains_a_pip():
    assert _dice(pushed_power(_spines(1), 1)) == (1, False, True)


def test_a_pushed_killing_pip_becomes_a_half_die():
    assert _dice(pushed_power(pushed_power(_spines(1), 1), 1)) == (1, True, False)


def test_a_pushed_killing_half_die_becomes_a_whole_die():
    assert _dice(pushed_power(_spines(1, half=True), 1)) == (2, False, False)


def test_a_pushed_normal_attack_gains_a_die():
    assert pushed_power(blast("eb", 6), 1).damage_dice == 7


def _pushed_hit(power: AttackPower, offered: list[str]):
    shooter = synthetic_combatant(
        id="a", name="a", ocv=12, dcv=5, spd=4, dex=30, pd=4, ed=4,
        max_stun=40, max_body=12, max_end=60, side=Side.named("x"),
        attacks=[power])
    target = synthetic_combatant(
        id="b", name="b", ocv=3, dcv=1, spd=2, dex=5, pd=0, ed=0,
        max_stun=200, max_body=40, max_end=40, side=Side.named("y"))

    class _Pushes:
        def give_orders(self, page):
            return KEEP_ORDERS

        def choose(self, situation):
            if getattr(situation, "out_of_turn", None) is not None:
                return situation.menu[0].action_id
            offer = next(a for a in situation.menu if a.kind == "push")
            offered.append(offer.summary)
            return offer.action_id

    for seed in range(1, 60):
        step = run_guarded_phase(encounter_of(shooter, target, seed=seed), _Pushes(),
                                 roller=RandomRoller(seed=seed), on_unresolvable="raise",
                                 guards=OUT_OF_REACH, campaign=None)
        assert step.kind == "push"
        (row,) = [e for e in step.events if e.kind == "ActionResolved"
                  and (e.result_payload or {}).get("target_id") == "b"]
        if row.result_payload["hit"]:
            return row.result_payload, step.session
    raise AssertionError("no push hit in 59 seeds")


def test_a_pushed_1d6_killing_attack_rolls_1d6_plus_1():
    """Offered, resolved, replayed: one die drawn, its BODY plus one."""
    payload, session = _pushed_hit(_spines(1), [])
    (die,) = payload["dice_rolled"]["damage"]
    assert payload["body_dealt"] == die + 1
    assert divergence(session) == []


def test_the_offer_states_the_dice_it_rolls():
    offered: list[str] = []
    _pushed_hit(_spines(1), offered)
    assert "(1d6+1K instead of 1d6K)" in offered[0]
