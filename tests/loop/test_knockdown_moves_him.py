"""Knockdown moves him (6E2 p.112; RULING F12, controller 2026-12-05).

6E2 p.112, paraphrased: an Impairing wound makes him give 2 m of ground and
then make a DEX Roll or fall; a Disabling wound knocks him down outright and
throws him back 1 m for each BODY rolled on the dice over his starting BODY.
The book's own example: a 3d6 killing blaster rolls 14 BODY against a man
with 10 BODY, who goes down 4 m back.

Built on the forced-movement door Knockback uses (`impact.knockdown_movement`,
straight away from the attacker): a wall stops him, an edge drops him.
RULING (fix round 1): the book gives Knockdown no impact damage, so a wall
that stops him does him no damage (6E2 p.116's impact is Knockback's).

Hand-built fighters (Peter's own kind of thing) on RAW_HEROIC.
"""
from __future__ import annotations

from dataclasses import replace

from kirby_dice import FakeRoller
from shaped import armed, scene_with, session_on  # tests/loop/shaped.py

from kirby_combat.actions.recording import resolve_attack_in_session
from kirby_combat.models import AttackInput, AttackPower, DiceValues
from kirby_combat.scene.scene import Position, Wall
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side
from kirby_combat.statuses import PRONE, statuses_for
from kirby_combat.template import RAW_HEROIC
from kirby_combat.wounds import KNOCKDOWN

RULES = replace(RAW_HEROIC, manage_endurance=False, manage_endurance_npc=False)

BLASTER = AttackPower(
    xmlid="RKA", name="Blaster", damage_dice=3, half_die=False, plus_one=False,
    damage_type="killing", defense_type="pd", range_m=100, uses_str=False,
    str_min=0, armor_piercing=0, penetrating=0, increased_stun_mult=0,
    source_id="a-rka", is_ranged=True, reduced_penetration=False,
    reduced_by_range=False, weapon_reach_m=0.0, line_of_sight=False)


def _fight(*, walls=()):
    scene = scene_with({"a": (0, 0, 0), "b": (10, 0, 0)}, walls=walls)
    a = armed("a", BLASTER, side=Side.named("v"), dex=30)
    # 10 BODY, as the book's man; rPD 2 against the killing blow.
    b = armed("b", None, side=Side.named("h"), dex=10, max_body=10, current_body=10)
    return session_on(scene, a, b, template=RULES)


def _shoot(session, body_dice, later):
    """To-hit 9; the BODY dice; Hit Location 11 (Chest, BODYx1); STUN x 1."""
    a, b = session.combatants["a"], session.combatants["b"]
    attack = AttackInput(attacker=a, target=b, power=a.attacks[0], distance_m=10,
                         aim=None, shots_fired=1,
                         dice=DiceValues(to_hit=[3, 3, 3], damage=list(body_dice),
                                         hit_location=[5, 3, 3], stun_multiplier=[1]))
    session, _ = resolve_attack_in_session(session, attack, RULES,
                                           roller=FakeRoller(later))
    return session, session.event_log[-1].result_payload if (
        session.event_log[-1].kind == "ActionResolved") else next(
        e.result_payload for e in reversed(session.event_log) if e.kind == "ActionResolved")


def _x(session):
    return round(session.scene.combatant_positions["b"].x, 6)


def test_the_books_example_14_body_against_10_throws_him_4_m():
    """14 BODY rolled; Chest, rPD 2: 12 taken, over his 10: Disabling. Down,
    and 14 - 10 = 4 m back."""
    s, row = _shoot(_fight(), [6, 6, 2], [])
    kd = row[KNOCKDOWN]
    assert kd["severity"] == "disabled" and kd["fell"] is True
    assert kd["moved"]["distance_m"] == 4.0
    assert _x(s) == 14.0
    assert PRONE in statuses_for(s, "b")
    assert divergence(s) == []


def test_an_impairing_hit_gives_2_m_and_he_keeps_his_feet():
    """8 BODY rolled, 6 taken, over half his 10: Impairing. He gives 2 m
    whatever the roll; DEX Roll 9 against 11- keeps him standing."""
    s, row = _shoot(_fight(), [3, 3, 2], [[3, 3, 3]])
    kd = row[KNOCKDOWN]
    assert kd["severity"] == "impaired" and kd["fell"] is False
    assert kd["moved"]["distance_m"] == 2.0
    assert _x(s) == 12.0
    assert PRONE not in statuses_for(s, "b")
    assert divergence(s) == []


def test_an_impairing_hit_he_fails_the_roll_against_puts_him_down_2_m_back():
    s, row = _shoot(_fight(), [3, 3, 2], [[6, 6, 5]])
    assert row[KNOCKDOWN]["fell"] is True
    assert _x(s) == 12.0
    assert PRONE in statuses_for(s, "b")
    assert divergence(s) == []


def test_a_wall_stops_him_and_does_him_no_damage():
    wall = Wall(id="w", name="brick", height_m=3.0, blocks_los=True,
                blocks_movement=True,
                segment=(Position(11.5, -5.0, 0.0), Position(11.5, 5.0, 0.0)),
                cover_level=4, body=10, def_value=6, climb_difficulty=0)
    before = _fight(walls=[wall])
    s, row = _shoot(before, [6, 6, 2], [])
    kd = row[KNOCKDOWN]
    assert kd["moved"]["wall_id"] == "w"
    assert 10.0 < _x(s) < 11.5
    # Only the blow's damage: 12 BODY taken (Chest x1, rPD 2), none from the wall.
    assert s.combatants["b"].state.current_body == 10 - 12
    assert divergence(s) == []
