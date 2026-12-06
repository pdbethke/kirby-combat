"""RULING F14: a combat value is folded in the book's order.

6E2 p.36-37 (codex p.38-39), paraphrased: OCV is the base, plus Skill
Levels, weapon, maneuver, Combat Modifiers, the Range Modifier and any other
modifier; THEN any modifier that halves it, and it is halved only once
however many halving modifiers apply; the same for DCV. A cut to 0 is a
percentage reduction and comes last of all (codex p.39). OCV may be negative
before the halving, and halving a negative makes it worse.

So every additive modifier first, then at most one halving, then the cut to
0 -- at the person door and the object door alike. Each test is one of the
book's numbers, on OCV 9 / DCV 5 fighters (tests/loop/conftest.py).
The Grab's penalties are 6E2 p.66 (codex p.68): a man in a hold is at 1/2
OCV against anyone but the man holding him, and both are at 1/2 DCV.
"""
from __future__ import annotations

from conftest import blast, fighter  # tests/loop/conftest.py
from fixtures.terms import terms_stated
from kirby_combat.scene.scene import Wall
from shaped import TEMPLATE, Dice, scene_with

import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
from kirby_combat.actions.grab import Grab
from kirby_combat.actions.recording import _fold_session_cvs
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.loop.run import _situation_for
from kirby_combat.models import AttackInput, DiceValues
from kirby_combat.resolution.surprise import surprise_for
from kirby_combat.resolution.to_hit import resolve_to_hit
from kirby_combat.scene import Position
from kirby_combat.sense_penalties import HTH, RANGED
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side

VILLAINS, HEROES = Side.named("villains"), Side.named("heroes")
MISS = [6, 6, 6]


def _fight(mark_at: float, *, walls=()):
    """The shooter at the origin, a man ``mark_at`` metres off, and a third
    man beside the shooter who can take hold of him."""
    scene = scene_with({"shooter": (0.0, 0.0, 0.0), "mark": (mark_at, 0.0, 0.0),
                        "grabber": (0.0, -1.0, 0.0)}, walls=list(walls))
    return terms_stated(CombatSession.create(
        id="s", combatants=[fighter("shooter", side=VILLAINS, dex=30),
                            fighter("mark", side=HEROES),
                            fighter("grabber", side=HEROES)],
        scene=scene, template=TEMPLATE, dice_roller=Dice(face=3),
    ).start())


def _held(session):
    held, _ = Grab.declare_and_resolve(
        session, attacker_id="grabber", target_id="shooter", attacker_str=20,
        target_str=10, effective_ocv=8, effective_dcv=0, attack_roll=3, blocked=False)
    assert Grab.is_grabbed(held, "shooter")[1] == "grabber"
    return held


def _flashed(session, who="shooter"):
    import uuid
    from datetime import UTC, datetime

    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import FlashApplied, make_author_engine

    return apply_event(session, FlashApplied(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=datetime.now(UTC),
        author=make_author_engine(), target_id=who, sense_group="sight",
        segments=6))


def _stunned(session, who):
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import ActionResolved, make_author_engine

    return apply_event(session, ActionResolved(
        id="stun", session_id=session.id, sequence=len(session.event_log) + 1,
        timestamp=session.event_log[-1].timestamp, author=make_author_engine(),
        declaration_event_id="",
        result_payload={"kind": "attack", "target_id": who,
                        "status_changes": ["Stunned"]}))


def _at_a_man(session, *, distance_m, power, combat_type, surprise=False):
    """The person door's roll at ``mark``: the AttackInput the attack
    resolver builds (the Grab from `resolvers._grab_cv`), folded by
    `_fold_session_cvs`, rolled by `resolve_to_hit`."""
    from kirby_combat.loop.resolvers import _grab_cv

    shooter, mark = session.combatants["shooter"], session.combatants["mark"]
    grab = _grab_cv(session, shooter, mark)
    attack = AttackInput(
        attacker=shooter, target=mark, power=power, distance_m=distance_m,
        aim=None, dice=DiceValues(to_hit=MISS), shots_fired=1,
        ocv_modifier=grab.ocv_delta, grab_ocv_factor=grab.ocv_factor,
        grab_dcv_factor=grab.dcv_factor, surprise=surprise)
    return resolve_to_hit(_fold_session_cvs(session, attack, combat_type),
                          TEMPLATE)


BLAST = blast("shooter-eb", 8)
FIST = blast("shooter-fist", 4, range_m=0)


# -- OCV at a man ------------------------------------------------------------

def test_held_at_20m_is_half_of_ocv_less_range():
    """1/2 (9 - 4) = 3 (rounded his way, 6E1 p.14). It was 1: the range was
    added after the Grab's halving."""
    roll = _at_a_man(_held(_fight(20.0)), distance_m=20.0, power=BLAST,
                     combat_type=RANGED)
    assert roll.range_penalty == -4
    assert roll.effective_ocv == 3


def test_flashed_and_held_in_hth_is_halved_once():
    """Two halving sources (6E2 p.9's 1/2 OCV hand-to-hand; the Grab's 1/2
    against a third man): halved once, 9 -> 5. It was 3, halved twice."""
    roll = _at_a_man(_flashed(_held(_fight(1.0))), distance_m=1.0, power=FIST,
                     combat_type=HTH)
    assert roll.effective_ocv == 5


def test_flashed_at_range_past_8m_is_0_not_less():
    """6E2 p.9: 0 OCV at Range, a cut to 0 applied last of all (codex
    p.39), so the Range Modifier cannot take him below it. It was -4."""
    roll = _at_a_man(_flashed(_fight(20.0)), distance_m=20.0, power=BLAST,
                     combat_type=RANGED)
    assert roll.effective_ocv == 0


# -- DCV ---------------------------------------------------------------------

def test_stunned_and_surprised_is_half_dcv_not_a_quarter():
    """Stunned (1/2 DCV, 6E2 p.106) and Surprised (1/2 DCV, 6E2 p.52):
    halved once, 5 -> 3. It was 2, halved twice."""
    session = _stunned(_fight(4.0), "mark")
    roll = _at_a_man(session, distance_m=4.0, power=BLAST, combat_type=RANGED,
                     surprise=surprise_for(target=session.combatants["mark"],
                                           perceives_attacker=False,
                                           out_of_combat=False))
    assert roll.effective_dcv == 3


# -- the same order at the object door --------------------------------------

def _wall_at(x: float) -> Wall:
    """A door-sized face (2m tall, 1m wide): human-sized, no size modifier."""
    return Wall(id="door", name="door",
                segment=(Position(x, -0.5, 0), Position(x, 0.5, 0)),
                height_m=2.0, def_value=1, body=30)


def _shoot_the_door(session):
    action = next(a for a in _situation_for(session, "shooter").menu
                  if a.kind == "attack_construct" and a.target_id == "door")
    return action


def test_held_at_20m_at_an_object_is_half_of_ocv_less_range():
    session = _fight(40.0, walls=[_wall_at(20.0)])
    action = _shoot_the_door(session)
    resolved = resolve_chosen(_held(session), session.combatants["shooter"],
                              action, template=TEMPLATE,
                              roller=Dice(face=6, queue=[MISS]))
    row = resolved.session.event_log[-1].result_payload
    assert row["range_penalty"] == -4 and row["size_ocv"] == 0
    assert row["effective_ocv"] == 3
    assert divergence(resolved.session) == []


def test_flashed_at_range_past_8m_at_an_object_is_0():
    session = _fight(40.0, walls=[_wall_at(20.0)])
    action = _shoot_the_door(session)
    resolved = resolve_chosen(_flashed(session), session.combatants["shooter"],
                              action, template=TEMPLATE,
                              roller=Dice(face=6, queue=[MISS]))
    row = resolved.session.event_log[-1].result_payload
    assert row["cannot_target"] is True
    assert row["effective_ocv"] == 0
    assert divergence(resolved.session) == []


# -- the one fold ------------------------------------------------------------

def test_the_fold_is_additions_then_one_halving_then_the_cut():
    from kirby_combat.cv_modifiers import CombatValue, fold_cv

    assert fold_cv(9, cv=CombatValue.OCV, additions=[-4], factors=[0.5]) == 3
    assert fold_cv(9, cv=CombatValue.OCV, additions=[], factors=[0.5, 0.5]) == 5     # once
    assert fold_cv(9, cv=CombatValue.OCV, additions=[-4], factors=[0.5, 0.0]) == 0   # cut last
    assert fold_cv(2, cv=CombatValue.OCV, additions=[-6], factors=[0.5]) == -6       # -4 worse
    assert fold_cv(9, cv=CombatValue.OCV, additions=[2, -1], factors=[]) == 10
