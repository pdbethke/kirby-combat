"""An attack is rolled with the dice it has, and no more.

The attack doors used to floor every attack at one whole die. A 1/2d6
attack then drew a whole die AND its half die, and `compute_damage` read
them as 1 1/2d6; a 0d6+1 attack drew a whole die it does not have and did
1d6+1. Dice are written as whole dice, a half die and pips (6E2 p.97,
the Damage Class table; the half die, p.98); an attack of 1/2d6 rolls
one die and counts it as the half die, and an attack of +1 rolls nothing
and does its pip.
"""

from __future__ import annotations

from dataclasses import replace

from fixtures.synthetic_hero import synthetic_combatant

from kirby_combat.models import AttackPower, DiceValues
from kirby_combat.resolution.damage_taken import damage_taken
from kirby_combat.resolution.reduced_penetration import (
    dice_to_roll,
    whole_dice_rolled,
)
from tests.guards import OUT_OF_REACH
from tests.templates import PLAIN


def _bite(dice: int, *, half: bool = False, plus_one: bool = False,
          killing: bool = True) -> AttackPower:
    """A hand-built natural attack, Peter's own kind of thing, no book item."""
    return AttackPower(
        xmlid="RKA" if killing else "ENERGYBLAST", name="Nip",
        damage_dice=dice, half_die=half, plus_one=plus_one,
        damage_type="killing" if killing else "normal", defense_type="pd",
        range_m=30.0, uses_str=False, str_min=0, armor_piercing=0,
        penetrating=0, increased_stun_mult=0, source_id="nip",
        reduced_penetration=False, reduced_by_range=False,
        weapon_reach_m=0.0, is_ranged=True, line_of_sight=False,
    )


def _template():
    return replace(PLAIN, killing_stun_mult_base=1, killing_stun_mult_fixed=None)


def _bare():
    return synthetic_combatant(id="t", name="t", pd=0, rpd=0, ed=0,
                               max_stun=60, max_body=20)


def test_a_half_die_attack_rolls_one_die():
    nip = _bite(0, half=True)
    assert whole_dice_rolled(nip) == 0
    assert dice_to_roll(nip, whole_dice_rolled(nip)) == 1


def test_a_pip_only_attack_rolls_no_die():
    nip = _bite(0, plus_one=True)
    assert whole_dice_rolled(nip) == 0
    assert dice_to_roll(nip, whole_dice_rolled(nip)) == 0


def test_whole_dice_are_unchanged():
    assert whole_dice_rolled(_bite(2, plus_one=True)) == 2
    assert dice_to_roll(_bite(1, half=True), 1) == 2


def test_a_half_die_killing_attack_does_at_most_three_body():
    """1/2d6 Killing: a 6 on the one die is 3 BODY (6E2 p.98)."""
    taken = damage_taken(_bite(0, half=True), _bare(),
                         DiceValues(damage=[6], stun_multiplier=[1]),
                         _template(), distance_m=None)
    assert taken.body == 3


def test_a_pip_only_killing_attack_does_one_body():
    taken = damage_taken(_bite(0, plus_one=True), _bare(),
                         DiceValues(damage=[], stun_multiplier=[1]),
                         _template(), distance_m=None)
    assert taken.body == 1


def test_odds_price_a_pip_only_attack_as_the_door_does():
    """`odds` priced an unsplit 0d6+1 at nothing; the door does 1 BODY."""
    from kirby_combat.odds import average_through

    priced = average_through(_bite(0, plus_one=True), _bare(), _template(),
                             distance_m=None)
    assert abs(priced.body - 1.0) < 1e-9


def test_odds_price_a_half_die_attack_as_the_door_does():
    """1/2d6 Killing: faces 1-6 read 1,1,2,2,3,3 BODY, mean 2."""
    from kirby_combat.odds import average_through

    priced = average_through(_bite(0, half=True), _bare(), _template(),
                             distance_m=None)
    assert abs(priced.body - 2.0) < 1e-9


def _shoot(nip: AttackPower):
    """One Phase of Ravel shooting Bokor with ``nip``, at the first seed
    that hits; returns the ActionResolved row and the session."""
    from kirby_dice import RandomRoller

    import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
    from kirby_combat.loop import run_guarded_phase
    from kirby_combat.side import Side
    from kirby_combat.squads import KEEP_ORDERS
    from tests.loop.conftest import encounter_of, fighter

    shooter = synthetic_combatant(
        id="ravel", name="ravel", ocv=9, dcv=5, spd=4, dex=30,
        pd=4, ed=4, rpd=2, red=2, max_stun=40, max_body=12, max_end=40,
        side=Side.named("heroes"), attacks=[nip])
    victim = fighter("bokor", side=Side.named("villains"), dex=10, stun=60)

    class _Shoots:
        def give_orders(self, page):
            return KEEP_ORDERS

        def choose(self, situation):
            if getattr(situation, "out_of_turn", None) is not None:
                return situation.menu[0].action_id
            return next(a.action_id for a in situation.menu if a.kind == "attack")

    for seed in range(1, 40):
        step = run_guarded_phase(encounter_of(shooter, victim, seed=seed), _Shoots(),
                                 roller=RandomRoller(seed=seed), on_unresolvable="raise",
                                 guards=OUT_OF_REACH, campaign=None)
        (row,) = [e for e in step.events if e.kind == "ActionResolved"
                  and (e.result_payload or {}).get("target_id") == "bokor"]
        if row.result_payload["hit"]:
            return row, step.session
    raise AssertionError("no seed hit in 39 tries")


def test_a_half_die_shot_draws_one_die_in_a_fight():
    """Offered, resolved, folded, replayed: a 1/2d6 RKA draws one die."""
    from kirby_combat.session.parity import divergence

    row, session = _shoot(_bite(0, half=True))
    assert len(row.result_payload["dice_rolled"]["damage"]) == 1
    assert divergence(session) == []


def test_a_pip_only_shot_draws_no_die_in_a_fight():
    from kirby_combat.session.parity import divergence

    row, session = _shoot(_bite(0, plus_one=True))
    assert row.result_payload["dice_rolled"]["damage"] == []
    assert divergence(session) == []
