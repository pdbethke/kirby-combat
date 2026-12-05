"""The row says which damage dice counted (6E2 p.201; 6E1 p.185).

Found in the arsenal fight (2026-12-05): the Clubber's row listed 6 damage
dice (the bat's and his STR's) where 3 counted, because STR Minimum took
DCs off (6E2 p.201: -1 DC per 5 STR short, and a melee weapon adds only
the STR over the minimum). The book takes those DCs off the ATTACK, so the
trimmed attack is what is rolled; the engine draws the untrimmed pool (one
dice sequence per seed, as the location and STUN Multiplier dice are drawn
whether or not they count, tests/test_the_log_shows_the_dice.py) and the
trimmed attack rolls its leading dice (`damage_taken`), which are as random
as a fresh draw of that many. The row now names them: `damage_counted`.

The same door trims Damage Negation (6E1 p.185), a climb's -2 DCs (6E2
p.49) and Reduced By Range (6E1 p.390); this test uses a stated DC penalty.

Hand-built fighters (Peter's own kind of thing).
"""
from __future__ import annotations

from dataclasses import replace

from tests.actions.test_attack_recording import _attacker, _session, _target
from kirby_combat.actions.recording import resolve_attack_in_session
from kirby_combat.models import AttackInput, DiceValues
from kirby_combat.session.parity import divergence


def _row(session):
    return [e for e in session.event_log if e.kind == "ActionResolved"][-1].result_payload


def _attack(attacker, target, *, dc_modifier, to_hit=(3, 3, 3)):
    power = replace(attacker.attacks[0], no_knockback=True)
    return AttackInput(
        attacker=attacker, target=target, power=power, distance_m=0, aim=None,
        shots_fired=1, dc_modifier=dc_modifier,
        dice=DiceValues(to_hit=list(to_hit), damage=[1, 2, 3, 4, 5, 6, 1, 2, 3, 4]))


def test_two_dcs_off_a_10d6_count_its_first_eight_dice():
    attacker, target = _attacker(), _target()
    session = _session(attacker, target)
    session, result = resolve_attack_in_session(
        session, _attack(attacker, target, dc_modifier=-2), session.template, roller=session.dice_roller)
    row = _row(session)
    assert row["dice_rolled"]["damage"] == [1, 2, 3, 4, 5, 6, 1, 2, 3, 4]
    assert row["damage_counted"] == [1, 2, 3, 4, 5, 6, 1, 2]
    # What counted is what the damage is: 8d6 normal, STUN the sum.
    assert result.damage.stun == sum(row["damage_counted"])
    assert divergence(session) == []


def test_untrimmed_every_die_counts():
    attacker, target = _attacker(), _target()
    session = _session(attacker, target)
    session, _ = resolve_attack_in_session(
        session, _attack(attacker, target, dc_modifier=0), session.template, roller=session.dice_roller)
    row = _row(session)
    assert row["damage_counted"] == row["dice_rolled"]["damage"]


def test_a_miss_counts_none():
    attacker, target = _attacker(), _target()
    session = _session(attacker, target)
    session, _ = resolve_attack_in_session(
        session, _attack(attacker, target, dc_modifier=-2, to_hit=(6, 6, 6)),
        session.template, roller=session.dice_roller)
    assert _row(session)["damage_counted"] == []


def test_a_trim_that_leaves_a_half_die_says_so():
    """Review M6: 3d6 Killing less 1 DC is 2 1/2d6 (6E2 p.201; 6E2 p.99's
    DC steps): three dice drawn, the last read as a 1/2d6. The row names it,
    so a reader summing `damage_counted` halves that one."""
    attacker, target = _attacker(), _target()
    session = _session(attacker, target)
    power = replace(attacker.attacks[0], no_knockback=True, damage_type="killing",
                    damage_dice=3, half_die=False, plus_one=False)
    attack = AttackInput(
        attacker=attacker, target=target, power=power, distance_m=0, aim=None,
        shots_fired=1, dc_modifier=-1,
        dice=DiceValues(to_hit=[3, 3, 3], damage=[4, 5, 6], stun_multiplier=[3]))
    session, result = resolve_attack_in_session(session, attack, session.template, roller=session.dice_roller)
    row = _row(session)
    assert row["damage_counted"] == [4, 5, 6]
    assert row["damage_counted_half_dice"] == [2]
    assert result.damage.body == 4 + 5 + 3          # the 6 read as a 1/2d6
    assert divergence(session) == []


def test_no_half_die_names_none():
    attacker, target = _attacker(), _target()
    session = _session(attacker, target)
    session, _ = resolve_attack_in_session(
        session, _attack(attacker, target, dc_modifier=-2), session.template, roller=session.dice_roller)
    assert _row(session)["damage_counted_half_dice"] == []
