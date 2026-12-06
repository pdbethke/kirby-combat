"""An Attack Roll at an object (6E2 p.172), with its size (6E2 p.51).

6E2 p.172: how easy an object is to hit depends on its size. A human-sized
inanimate object typically has DCV 3; a larger or smaller one applies the
Target Size modifiers (6E2 p.51: +2 to the attacker's OCV per doubling past
2m human size, -2 per halving below it) to the attacker's OCV. Until 0.45.0
both object doors hit automatically.

Brace (6E2 p.62): +2 OCV good only against the Range Modifier. RULING F1
(controller, 2026-12-05): Brace works when the shot is at an object too, and
is offered when an object is all he has to shoot.

Every test goes offered -> resolved -> folded -> replay parity, on scripted
dice that the row records. Hand-built blasts and walls; no book items.
"""
from __future__ import annotations

from conftest import fighter  # tests/loop/conftest.py
from fixtures.terms import terms_stated
from kirby_combat.scene.scene import Furnishing, Wall
from shaped import TEMPLATE, Dice, scene_with

import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
from kirby_combat.actions.brace import BRACE, Brace
from kirby_combat.constructs import constructs_in
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.loop.run import _situation_for
from kirby_combat.scene import Construct, Position
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side

VILLAINS, HEROES = Side.named("villains"), Side.named("heroes")
#: `fighter`'s OCV (tests/loop/conftest.py).
OCV = 9
HIT, MISS = [1, 1, 1], [6, 6, 6]


def _door(x: float = 10.0) -> Construct:
    """A door 1m wide and 2m high: human-sized (6E2 p.51), DCV 3."""
    return Construct(obj_id="door", kind="wall",
                     segment=(Position(x, -0.5, 0), Position(x, 0.5, 0)),
                     height_m=2.0, blocks_los=True, blocks_movement=True,
                     def_value=1, body=3)


def _fight(*, constructs=(), walls=(), furnishings=(), mark_at=(0.0, 30.0, 0.0)):
    scene = scene_with({"shooter": (0.0, 0.0, 0.0), "mark": mark_at},
                       constructs=list(constructs), walls=list(walls))
    if furnishings:
        from dataclasses import replace

        scene = replace(scene, furnishings=list(furnishings))
    return terms_stated(CombatSession.create(
        id="s", combatants=[fighter("shooter", side=VILLAINS, dex=30),
                            fighter("mark", side=HEROES)],
        scene=scene, template=TEMPLATE, dice_roller=Dice(face=3),
    ).start())


def _offer(session, kind: str, target: str, who: str = "shooter"):
    menu = _situation_for(session, who).menu
    return next(a for a in menu if a.kind == kind and a.target_id == target)


def _resolve(session, action, roller, who: str = "shooter"):
    resolved = resolve_chosen(session, session.combatants[who], action,
                              template=TEMPLATE, roller=roller)
    return resolved.session, resolved.session.event_log[-1].result_payload


def _body(session, obj_id):
    return next((c.body for c in constructs_in(session.scene, session=session)
                 if c.obj_id == obj_id), None)


# ---------------------------------------------------------------------------
# One shot
# ---------------------------------------------------------------------------

def test_a_shot_at_a_human_sized_door_rolls_against_dcv_3():
    """Offered -> resolved -> folded -> parity. At 10m the Range Modifier is
    -2 (6E2 p.40); a human-sized door adds nothing (6E2 p.51)."""
    session = _fight(constructs=[_door()])
    roller = Dice(face=6, queue=[HIT])
    after, row = _resolve(session, _offer(session, "attack_construct", "door"), roller)
    assert row["hit"] is True
    assert row["to_hit_dice"] == HIT                  # recorded on the row
    assert row["target_dcv"] == 3
    assert row["target_size"] == "Human-sized" and row["size_ocv"] == 0
    assert row["distance_m"] == 10.0 and row["range_penalty"] == -2
    assert row["effective_ocv"] == OCV - 2
    assert row["body_dealt"] > 0
    assert _body(after, "door") == 3 - row["body_dealt"] or row["destroyed"]
    assert roller.calls[0] == 3                       # to-hit dice first
    assert divergence(after) == []


def test_a_miss_leaves_the_object_whole():
    """A miss rolls no damage at all and the door keeps every BODY."""
    session = _fight(constructs=[_door()])
    roller = Dice(face=6, queue=[MISS])
    after, row = _resolve(session, _offer(session, "attack_construct", "door"), roller)
    assert row["hit"] is False
    assert row["body_dealt"] == 0 and row["destroyed"] is False
    assert roller.calls == [3]                        # no damage dice rolled
    assert _body(after, "door") == 3
    assert divergence(after) == []


def test_a_small_object_is_harder_to_hit():
    """A barrel 0.6m across and 1m high is Small (1/2 human size): -2 OCV
    (6E2 p.51). Shot from 4m, inside the 8m with no Range Modifier."""
    barrel = Furnishing(id="barrel", name="barrel",
                        polygon_xy=[(4, -0.3), (4.6, -0.3), (4.6, 0.3), (4, 0.3)],
                        height_m=1.0, pd=2, ed=2, body=4)
    session = _fight(furnishings=[barrel])
    after, row = _resolve(session, _offer(session, "attack_construct", "barrel"),
                          Dice(face=6, queue=[HIT]))
    assert row["target_size"] == "Small" and row["size_ocv"] == -2
    assert row["range_penalty"] == 0
    assert row["effective_ocv"] == OCV - 2
    assert divergence(after) == []


def test_a_large_object_is_easier_to_hit():
    """A 10m wall face is 5x human size, Huge: +6 OCV (6E2 p.51). Its nearest
    point is 6m off, so no Range Modifier."""
    face = Wall(id="face", name="boarding house",
                segment=(Position(6, -5, 0), Position(6, 5, 0)),
                height_m=3.0, def_value=2, body=6)
    session = _fight(walls=[face])
    after, row = _resolve(session, _offer(session, "attack_construct", "face"),
                          Dice(face=6, queue=[[5, 5, 5]]))
    assert row["target_size"] == "Huge" and row["size_ocv"] == 6
    assert row["distance_m"] == 6.0 and row["range_penalty"] == 0
    assert row["effective_ocv"] == OCV + 6
    # 15 on 3d6 hits only because the wall is big: 9+6+11-3 = 23.
    assert row["hit"] is True
    assert divergence(after) == []


def test_the_size_is_the_difference_between_a_hit_and_a_miss():
    """A 13 on the dice: a human-sized door 4m off needs 17 or less, so it
    would hit; a box 0.3m across (Tiny, 1/8 human size, -6) needs 11 or less
    (9 - 6 + 11 - 3), so it misses and stays whole."""
    box = Furnishing(id="box", name="box",
                     polygon_xy=[(4, -0.15), (4.3, -0.15), (4.3, 0.15), (4, 0.15)],
                     height_m=0.25, pd=1, ed=1, body=2)
    session = _fight(furnishings=[box])
    after, row = _resolve(session, _offer(session, "attack_construct", "box"),
                          Dice(face=6, queue=[[4, 4, 5]]))
    assert row["target_size"] == "Tiny" and row["size_ocv"] == -6
    assert row["hit"] is False and row["body_dealt"] == 0
    assert _body(after, "box") == 2
    assert divergence(after) == []


# ---------------------------------------------------------------------------
# Brace at an object (RULING F1)
# ---------------------------------------------------------------------------

def _walled_off():
    """The mark stands behind a solid building he cannot be seen through;
    the building's near face is all the shooter can shoot."""
    face = Wall(id="face", name="shed",
                segment=(Position(20, -6, 0), Position(20, 6, 0)),
                height_m=4.0, def_value=2, body=20)
    return _fight(walls=[face], mark_at=(30.0, 0.0, 0.0))


def test_brace_is_offered_when_an_object_is_all_he_can_shoot():
    session = _walled_off()
    menu = _situation_for(session, "shooter").menu
    assert not [a for a in menu if a.target_id == "mark"
                and a.kind in ("attack", "rapid_fire")]
    assert any(a.kind == "attack_construct" and a.target_id == "face" for a in menu)
    assert BRACE in {a.kind for a in menu}


def test_a_shot_at_an_object_is_a_shot_brace_steadies():
    """RULING F1: the single shot at an object raises a Brace offer on its
    own, not only through the Rapid Fire offer beside it on the menu."""
    from kirby_combat.actions.brace import brace_offers

    session = _walled_off()
    smash = _offer(session, "attack_construct", "face")
    offers = brace_offers(session, session.combatants["shooter"], [smash])
    assert [a.kind for a in offers] == [BRACE]


def test_brace_cancels_the_range_modifier_at_an_object():
    """At 20m the Range Modifier is -4 (6E2 p.40); braced it is -2 (6E2
    p.62's +2, good only against Range penalties)."""
    plain = _walled_off()
    _, row = _resolve(plain, _offer(plain, "attack_construct", "face"),
                      Dice(face=6, queue=[HIT]))
    assert row["range_penalty"] == -4

    braced_session = Brace.declare(_walled_off(), "shooter")[0]
    after, braced_row = _resolve(
        braced_session, _offer(braced_session, "attack_construct", "face"),
        Dice(face=6, queue=[HIT]))
    assert braced_row["effective_ocv"] == row["effective_ocv"] + 2
    assert divergence(after) == []


def test_brace_offsets_only_the_range_modifier():
    """Up close there is no Range penalty, so the Brace adds nothing."""
    session = Brace.declare(_fight(constructs=[_door(x=4.0)]), "shooter")[0]
    _, row = _resolve(session, _offer(session, "attack_construct", "door"),
                      Dice(face=6, queue=[HIT]))
    assert row["range_penalty"] == 0 and row["effective_ocv"] == OCV


# ---------------------------------------------------------------------------
# Rapid Fire at an object
# ---------------------------------------------------------------------------

def test_rapid_fire_rolls_each_shot_and_a_miss_does_no_damage():
    """Each shot rolls at its own step of the ladder (6E2 p.73) against the
    object's roll (6E2 p.172); the misses do nothing and roll no damage."""
    face = Wall(id="face", name="shed",
                segment=(Position(6, -1, 0), Position(6, 1, 0)),
                height_m=2.0, def_value=0, body=40)
    session = _fight(walls=[face])
    roller = Dice(face=2, queue=[HIT, [6] * 8, MISS, HIT])
    after, row = _resolve(session, _offer(session, "rapid_fire", "face"), roller)
    shots = row["shots"]
    assert [s["hit"] for s in shots] == [True, False, True]
    assert [s["to_hit_dice"] for s in shots] == [HIT, MISS, HIT]
    assert shots[1]["body_through"] == 0
    assert row["hits"] == 2
    assert [s["effective_ocv"] for s in shots] == [o for o in row["shot_ocvs"]]
    assert row["body_dealt"] == shots[0]["body_through"] + shots[2]["body_through"]
    assert _body(after, "face") == 40 - row["body_dealt"]
    # 3 to-hit dice, 8 damage dice, 3 to-hit dice (miss), 3, then 8.
    assert roller.calls == [3, 8, 3, 3, 8]
    assert divergence(after) == []
