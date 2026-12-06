"""An Attack Roll at an object (6E2 p.172), with its size (6E2 p.51).

6E2 p.172: how easy an object is to hit depends on its size. A human-sized
inanimate object typically has DCV 3; a larger or smaller one applies the
Target Size modifiers (6E2 p.51: +2 to the attacker's OCV per doubling past
2m human size, -2 per halving below it) to the attacker's OCV, on the scale
6E2 p.189's Vehicle Size Table uses between the rows (RULING F13). Until
0.45.0 both object doors hit automatically.

Brace (6E2 p.62): +2 OCV good only against the Range Modifier. RULING F1
(controller, 2026-12-05): Brace works when the shot is at an object too, and
is offered when an object is all he has to shoot.

Every test goes offered -> resolved -> folded -> replay parity, on scripted
dice that the row records. Hand-built blasts and walls; no book items.
"""
from __future__ import annotations

from datetime import UTC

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
    # The door's BODY is what the row says is left (review M6: the old
    # `... or row["destroyed"]` passed whatever the BODY was).
    if row["destroyed"]:
        assert _body(after, "door") is None           # rubble, gone
    else:
        assert _body(after, "door") == 3 - row["body_dealt"]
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
    """A 10m wall face is as long as 6E2 p.189's school bus: +4 OCV. Its
    nearest point is 6m off, so no Range Modifier."""
    face = Wall(id="face", name="boarding house",
                segment=(Position(6, -5, 0), Position(6, 5, 0)),
                height_m=3.0, def_value=2, body=6)
    session = _fight(walls=[face])
    after, row = _resolve(session, _offer(session, "attack_construct", "face"),
                          Dice(face=6, queue=[[5, 5, 5]]))
    assert row["target_size"] == "Enormous" and row["size_ocv"] == 4
    assert row["distance_m"] == 6.0 and row["range_penalty"] == 0
    assert row["effective_ocv"] == OCV + 4
    # 15 on 3d6 hits only because the wall is big: 9+4+11-3 = 21.
    assert row["hit"] is True
    assert divergence(after) == []


def test_the_size_is_the_difference_between_a_hit_and_a_miss():
    """A 13 on the dice: a human-sized door 4m off needs 17 or less, so it
    would hit; a box 0.3m across (between 1/8 and 1/4 human size, -5 on
    the F13 scale) needs 12 or less (9 - 5 + 11 - 3), so it misses."""
    box = Furnishing(id="box", name="box",
                     polygon_xy=[(4, -0.15), (4.3, -0.15), (4.3, 0.15), (4, 0.15)],
                     height_m=0.25, pd=1, ed=1, body=2)
    session = _fight(furnishings=[box])
    after, row = _resolve(session, _offer(session, "attack_construct", "box"),
                          Dice(face=6, queue=[[4, 4, 5]]))
    assert row["target_size"] == "Diminutive" and row["size_ocv"] == -5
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
    own, not only through the Multiple Attack offer beside it on the menu."""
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
# A Multiple Attack at an object (offer kind `rapid_fire`; 6E2 p.75-76)
# ---------------------------------------------------------------------------

def _shed(body: int = 40, def_value: int = 0):
    return Wall(id="face", name="shed",
                segment=(Position(6, -1, 0), Position(6, 1, 0)),
                height_m=2.0, def_value=def_value, body=body)


def test_every_attack_takes_the_flat_penalty():
    """6E2 p.76: three attacks at one target are each at -4 (no 0/-2/-4
    ladder). Three hits, three rolls at the same OCV."""
    session = _fight(walls=[_shed()])
    roller = Dice(face=1, queue=[HIT, [1] * 8, HIT, [1] * 8, HIT, [1] * 8])
    after, row = _resolve(session, _offer(session, "rapid_fire", "face"), roller)
    assert row["shot_ocvs"] == [OCV - 4] * 3
    assert [s["effective_ocv"] for s in row["shots"]] == [OCV - 4] * 3
    assert row["hits"] == 3 and row["auto_missed"] == 0
    assert roller.calls == [3, 8, 3, 8, 3, 8]
    assert divergence(after) == []


def test_a_miss_makes_every_remaining_attack_miss():
    """6E2 p.75: once one attack misses, the rest automatically miss. The
    second roll misses, so the third is never rolled and draws no dice."""
    session = _fight(walls=[_shed()])
    roller = Dice(face=2, queue=[HIT, [6] * 8, MISS, HIT, [6] * 8])
    after, row = _resolve(session, _offer(session, "rapid_fire", "face"), roller)
    assert [s["hit"] for s in row["shots"]] == [True, False]
    assert row["shots_taken"] == 2 and row["auto_missed"] == 1
    assert row["hits"] == 1
    assert row["body_dealt"] == row["shots"][0]["body_through"]
    assert _body(after, "face") == 40 - row["body_dealt"]
    assert roller.calls == [3, 8, 3]
    assert divergence(after) == []


def test_the_sequence_stops_once_the_object_falls():
    """Review M8 (6E2 p.75: he may stop after any success): a 1-BODY crate
    falls to the first hit, and no more dice are drawn for it.
    DICE-ORDER CHANGE: 0.45.0's first cut drew all three shots' dice."""
    session = _fight(walls=[_shed(body=1)])
    roller = Dice(face=6, queue=[HIT, [6] * 8])
    after, row = _resolve(session, _offer(session, "rapid_fire", "face"), roller)
    assert row["destroyed"] is True
    assert row["shots_taken"] == 1 and row["not_taken"] == 2
    assert roller.calls[:2] == [3, 8]
    assert 3 not in roller.calls[2:]                 # no further to-hit roll
    assert _body(after, "face") is None
    assert divergence(after) == []


def test_a_multiple_attack_at_a_man_stops_at_a_miss_too():
    """The person door (6E2 p.75): three attacks at one man, each at -4,
    and a miss ends it."""
    class ToHit(Dice):
        """Three-dice rolls come from ``rolls`` in order; others are 2s.
        A shot at a man draws two: to-hit, then Hit Location
        (`resolvers._attack_dice`)."""

        def __init__(self, rolls):
            super().__init__(face=2)
            self.rolls = [list(r) for r in rolls]

        def roll_dice(self, count, sides):
            if count == 3 and self.rolls:
                self.calls.append(count)
                return self.rolls.pop(0)
            return super().roll_dice(count, sides)

    session = _fight(mark_at=(0.0, 6.0, 0.0))
    loc = [3, 3, 4]
    roller = ToHit([HIT, loc, MISS, loc, HIT, loc])
    after, row = _resolve(session, _offer(session, "rapid_fire", "mark"), roller)
    assert row["shot_ocvs"] == [OCV - 4] * 3
    assert row["shots_taken"] == 2
    assert row["hits"] == 1
    assert roller.rolls == [HIT, loc]             # the third was never rolled
    assert divergence(after) == []


# ---------------------------------------------------------------------------
# The rest of what a shot at a man folds (review I3, M3)
# ---------------------------------------------------------------------------

def _flashed(session, who: str):
    import uuid
    from datetime import datetime

    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import FlashApplied, make_author_engine

    return apply_event(session, FlashApplied(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1,
        timestamp=datetime.now(UTC), author=make_author_engine(),
        target_id=who, sense_group="sight", segments=6,
    ))


def test_a_flashed_man_shoots_a_wall_as_blind_as_he_shoots_a_man():
    """6E2 p.9: Flashed in Sight, none of his Targeting Senses reaches
    anything, and at Range his OCV goes to 0 -- at a man and at a wall."""
    from kirby_combat.cv_modifiers import effective_ocv_for
    from kirby_combat.sense_penalties import RANGED

    session = _flashed(_fight(constructs=[_door(x=4.0)]), "shooter")
    at_a_man = effective_ocv_for(session, "shooter", against="mark",
                                 combat_type=RANGED)
    assert at_a_man == 0
    after, row = _resolve(session, _offer(session, "attack_construct", "door"),
                          Dice(face=6, queue=[MISS]))
    assert row["cannot_target"] is True
    assert row["range_penalty"] == 0 and row["size_ocv"] == 0
    assert row["effective_ocv"] == at_a_man
    assert divergence(after) == []


def test_a_man_in_a_grab_is_half_ocv_at_an_object():
    """6E2 p.66 (codex p.68), as at the person door: a man in a hold is at 1/2
    OCV against anything but the man holding him; a door is never that man."""
    from kirby_combat.actions.grab import Grab

    session = _fight(constructs=[_door(x=4.0)], mark_at=(1.0, 0.0, 0.0))
    action = _offer(session, "attack_construct", "door")
    _, plain = _resolve(session, action, Dice(face=6, queue=[HIT]))
    held, _ = Grab.declare_and_resolve(
        session, attacker_id="mark", target_id="shooter", attacker_str=20,
        target_str=10, effective_ocv=8, effective_dcv=0, attack_roll=3, blocked=False)
    assert Grab.is_grabbed(held, "shooter")[0]
    after, row = _resolve(held, action, Dice(face=6, queue=[HIT]))
    assert plain["effective_ocv"] == OCV
    assert row["effective_ocv"] == 5             # 1/2 of 9, rounded as 6E2 p.39
    assert divergence(after) == []


# ---------------------------------------------------------------------------
# Offered means resolvable; old rows replay (review M2, missing tests)
# ---------------------------------------------------------------------------

def test_an_object_with_no_geometry_is_not_offered_and_is_refused():
    from dataclasses import replace

    import pytest

    from kirby_combat.loop.registry import UnresolvableAction

    ghost = Construct(obj_id="ghost", kind="wall", def_value=1, body=3)
    session = _fight(constructs=[_door(x=4.0), ghost])
    menu = _situation_for(session, "shooter").menu
    assert not [a for a in menu if a.target_id == "ghost"]
    forged = replace(_offer(session, "attack_construct", "door"),
                     target_id="ghost", action_id="attack:construct:ghost:x")
    with pytest.raises(UnresolvableAction):
        _resolve(session, forged, Dice(face=6, queue=[HIT]))


def test_a_0_44_row_without_a_roll_replays_unchanged():
    """A row written before 0.45.0 carries no `hit` or dice: it still folds
    to the same damage, and replay agrees with the state."""
    from kirby_combat.loop.resolvers import _record_outcome

    session = _fight(constructs=[_door(x=4.0)])
    action = _offer(session, "attack_construct", "door")
    after = _record_outcome(session, session.combatants["shooter"], action, {
        "kind": "attack_construct", "target_id": "door", "body_dealt": 2,
        "destroyed": False, "collapsed_onto": [],
    })
    assert _body(after, "door") == 1
    assert divergence(after) == []


def test_a_fist_reaches_the_end_of_a_wall_he_stands_at():
    """Review M4: the menu's reach and the roll measure the same point, the
    object's nearest. A man 1m from one end of a 10m wall can punch it,
    though its middle is over 5m away."""
    from conftest import blast

    from kirby_combat.synthetic import synthetic_combatant

    brawler = synthetic_combatant(
        id="shooter", name="shooter", ocv=9, dcv=5, omcv=5, dmcv=5, spd=4,
        dex=30, ego=15, str_=15, con=18, pre=15, rec=6, pd=4, ed=4, rpd=2,
        red=2, md=3, power_defense=0, flash_defense=0, max_stun=40,
        max_body=12, max_end=40, current_stun=40, current_body=12,
        current_end=40, side=VILLAINS, attacks=[blast("fist", 4, range_m=0)])
    wall = Wall(id="long", name="long wall",
                segment=(Position(1, 0, 0), Position(1, 10, 0)),
                height_m=2.0, def_value=1, body=5)
    scene = scene_with({"shooter": (0.0, 0.0, 0.0), "mark": (0.0, 30.0, 0.0)},
                       walls=[wall])
    session = terms_stated(CombatSession.create(
        id="s", combatants=[brawler, fighter("mark", side=HEROES)],
        scene=scene, template=TEMPLATE, dice_roller=Dice(face=3)).start())
    smash = _offer(session, "attack_construct", "long")
    after, row = _resolve(session, smash, Dice(face=6, queue=[HIT]))
    assert row["distance_m"] == 1.0
    assert divergence(after) == []


# ---------------------------------------------------------------------------
# Fix round 2 (size-rereview.md N3, N5)
# ---------------------------------------------------------------------------

def test_a_target_with_no_extent_never_reaches_the_menu():
    """N3: a destructible object with geometry but no extent has no size, so
    reading it in `enumerate_actions` took the whole menu down. kirby-world
    refuses it by name where it is built, so no scene can hold it."""
    import pytest

    with pytest.raises(ValueError, match="'speck'"):
        _fight(constructs=[Construct(
            obj_id="speck", kind="wall",
            segment=(Position(4, 0, 0), Position(4, 0, 0)), height_m=0.0,
            def_value=1, body=3)])




def _fight3(*, constructs=()):
    scene = scene_with({"shooter": (0.0, 0.0, 0.0), "mark": (0.0, 2.0, 0.0),
                        "grabber": (-1.0, 0.0, 0.0)}, constructs=list(constructs))
    return terms_stated(CombatSession.create(
        id="s", combatants=[fighter("shooter", side=VILLAINS, dex=30),
                            fighter("mark", side=HEROES),
                            fighter("grabber", side=HEROES)],
        scene=scene, template=TEMPLATE, dice_roller=Dice(face=3),
    ).start())


def test_flashed_and_held_is_ocv_0_at_an_object_not_minus_4():
    """N5, object door: 6E2 p.9 takes his OCV to 0 at Range, and the Grab's
    1/2 (6E2 p.66, codex p.68) halves that number: 0, not 1/2 of 9 less 9."""
    from kirby_combat.actions.grab import Grab

    session = _flashed(_fight3(constructs=[_door(x=4.0)]), "shooter")
    action = _offer(session, "attack_construct", "door")
    held, _ = Grab.declare_and_resolve(
        session, attacker_id="grabber", target_id="shooter", attacker_str=20,
        target_str=10, effective_ocv=8, effective_dcv=0, attack_roll=3, blocked=False)
    assert Grab.is_grabbed(held, "shooter")[1] == "grabber"
    after, row = _resolve(held, action, Dice(face=6, queue=[MISS]))
    assert row["range_penalty"] == 0 and row["size_ocv"] == 0
    assert row["effective_ocv"] == 0
    assert divergence(after) == []


def test_flashed_and_held_is_ocv_0_at_a_man_not_minus_4():
    """N5, person door: the same man shooting a man is at OCV 0 too."""
    from kirby_combat.actions.grab import Grab
    from kirby_combat.actions.recording import _fold_session_cvs
    from kirby_combat.models import AttackInput, DiceValues
    from kirby_combat.resolution.to_hit import resolve_to_hit
    from kirby_combat.sense_penalties import RANGED

    session = _flashed(_fight3(), "shooter")
    held, _ = Grab.declare_and_resolve(
        session, attacker_id="grabber", target_id="shooter", attacker_str=20,
        target_str=10, effective_ocv=8, effective_dcv=0, attack_roll=3, blocked=False)
    shooter = held.combatants["shooter"]
    attack = AttackInput(
        attacker=shooter, target=held.combatants["mark"],
        power=shooter.attacks[0], distance_m=2.0, aim=None,
        dice=DiceValues(to_hit=MISS), shots_fired=1, grab_ocv_factor=0.5,
        surprise=False)
    folded = _fold_session_cvs(held, attack, RANGED)
    assert resolve_to_hit(folded, TEMPLATE).effective_ocv == 0
