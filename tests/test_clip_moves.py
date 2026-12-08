"""Taking, handing, picking up and unloading clips (realistic ammunition,
Task 7; spec "The four moves", Peter's rulings 5-7).

Ammunition travels between men and the floor in a fight with clips issued:

* ``take_clips``: every clip a DEAD or KNOCKED_OUT man within reach carries
  goes to the taker (CALL, Peter-approved 2026-12-08: a Half Phase);
* ``hand_clip``: one carried clip to an ally (same side) within reach
  (CALL: a Half Phase for the giver);
* ``pick_up_clip``: a clip on the ground, within reach or a Half Move then
  reach, exactly as ``pick_up_weapon`` (6E2 p.60, a Half Phase);
* ``unload``: the load out of a gun in his hand, on the ground in reach, or
  in a downed man's hand or holster in reach (ruling 7; CALL: a Half Phase).

Each needs one free hand. Synthetic builders only (`tests.conftest_grips`);
the men are called by role.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from kirby_cost.builder import GearEconomy
from kirby_dice import FakeRoller, RandomRoller

import kirby_combat.loop  # noqa: F401  (registers the resolvers)
from kirby_combat.action_time import ActionTime, time_of
from kirby_combat.ammunition import (
    Calibre,
    Carried,
    Clip,
    ClipOnGround,
    ClipWrong,
    InGun,
    WeaponCalibre,
    carry_clips,
    clips,
    issue_clips,
    loaded_clip,
    place_clips,
    rounds_left,
    state_calibres,
)
from kirby_combat.ending import EndMode, FightTerms, StopKind, state_terms
from kirby_combat.grips import HOLSTERED, LEFT, RIGHT, Grip, state_grips
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.loop.run import _situation_for
from kirby_combat.reload import RELOAD
from kirby_combat.session.apply import apply_event
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.session.events import (
    ActionDeclared,
    ActionResolved,
    ChargeSpent,
    ClipsMoved,
    make_author_engine,
)
from kirby_combat.template import RAW_HEROIC
from kirby_world.scene import AmbientConditions, Position, Scene, SceneBounds
from tests.conftest_grips import OAF, gun, gunman

REAL = {"xmlid": "REALWEAPON", "option_id": "", "base_cost": -0.25}
SIX = {"xmlid": "CHARGES", "option_id": "SIX", "base_cost": -0.75}
ONE = {"xmlid": "CHARGES", "option_id": "ONE", "base_cost": -2.0}
COLT = Calibre(".45 Colt")
GAUGE = Calibre("12 gauge")
MOVES = ("take_clips", "hand_clip", "pick_up_clip", "unload")


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


# -- builders -----------------------------------------------------------------

def _real_gun(id_, name, charges=SIX):
    g = gun(id_, name)
    g["modifiers"] = [OAF, REAL, charges]
    return g


def _source(session, owner, name):
    from kirby_combat.weapons import real_attack_sources
    return next(x.source_id for x in
                real_attack_sources(session, session.combatants[owner])
                if x.name == name)


def _session(*men, positions=None):
    scene = None
    if positions is not None:
        scene = Scene(id="lot", name="Lot", bounds=SceneBounds(0, 0, 0, 60, 40, 10),
                      surfaces=[], walls=[], hazards=[], ambient=AmbientConditions(),
                      combatant_positions=dict(positions))
    s = CombatSession.create(id="s", combatants=list(men), scene=scene,
                             template=RAW_HEROIC, dice_roller=RandomRoller(seed=1)).start()
    return state_terms(s, FightTerms(stop=StopKind.LAST_SIDE_STANDING,
                                     end_mode=EndMode.AUTO_STOP,
                                     gear=GearEconomy.POINTS, real_objects=True))


def _fight(*, doc_guns=(("Colt", COLT),), cowboy_guns=(("Coach Gun", GAUGE),),
           ally=False, positions=None, grips=None, carried=None, placed=(),
           charges=SIX, rider=False, drifter=False):
    """doc (side a), with ``doc_guns``; a cowboy (side b) with
    ``cowboy_guns``; a deputy on doc's side when ``ally``; a second
    cowboy, the rider, when ``rider``; a third, the drifter, when
    ``drifter``. ``grips``:
    who -> {gun name: hands}; ``carried``: who -> clips; ``placed``:
    (clips, position) pairs lying on the ground."""
    doc = gunman("doc", *(_real_gun(f"d{i}", n, charges) for i, (n, _) in enumerate(doc_guns)))
    cowboy = gunman("cowboy", *(_real_gun(f"c{i}", n, charges)
                                for i, (n, _) in enumerate(cowboy_guns)), side="b")
    men = ([doc, cowboy] + ([gunman("deputy")] if ally else [])
           + ([gunman("rider", side="b")] if rider else [])
           + ([gunman("drifter", side="b")] if drifter else []))
    s = _session(*men, positions=positions)
    for who, stated in (grips or {}).items():
        s = state_grips(s, who, [Grip(_source(s, who, n), h) for n, h in stated.items()])
    for who, guns in (("doc", doc_guns), ("cowboy", cowboy_guns)):
        if guns:
            s = state_calibres(s, who, tuple(WeaponCalibre(_source(s, who, n), c)
                                             for n, c in guns))
    for who, held in (carried or {}).items():
        s = carry_clips(s, who, tuple(held))
    for held, where in placed:
        s = place_clips(s, tuple(held), where)
    return issue_clips(s)


def _base(session):
    return {"id": str(uuid.uuid4()), "session_id": session.id,
            "sequence": len(session.event_log) + 1,
            "timestamp": datetime.now(UTC), "author": make_author_engine()}


def _down(session, who, status="Dead"):
    """``who`` DEAD or KNOCKED_OUT, as a resolved attack's payload says
    (`statuses._is_dead`, `_is_knocked_out_from_payload`)."""
    d = ActionDeclared(**_base(session), combatant_id="doc", action_type="attack",
                       targets=[who])
    session = apply_event(session, d)
    return apply_event(session, ActionResolved(
        **_base(session), declaration_event_id=d.id,
        result_payload={"kind": "attack", "hit": True, "target_id": who,
                        "status_changes": [status]}))


def _fire(session, who, name):
    pid = str(next(p.id for p in session.combatants[who].hero.powers if p.name == name))
    return apply_event(session, ChargeSpent(**_base(session), combatant_id=who,
                                            power_source_id=pid))


def _menu(session, who="doc"):
    return _situation_for(session, who).menu


def _moves(session, who="doc"):
    return [a for a in _menu(session, who) if a.kind in MOVES]


def _offer(session, action_id, who="doc"):
    found = [a for a in _menu(session, who) if a.action_id == action_id]
    assert found, (action_id, [a.action_id for a in _moves(session, who)])
    return found[0]


def _resolve(session, offer, who="doc"):
    return resolve_chosen(session, session.combatants[who], offer,
                          template=RAW_HEROIC, roller=FakeRoller([]))


def _carried(session, who):
    return sorted(c.clip_id for c, p in clips(session).values() if p == Carried(who))


# -- take ----------------------------------------------------------------------

def test_take_clips_off_a_dead_man():
    s = _fight(carried={"cowboy": [Clip("buck", GAUGE, 2, 2), Clip("slug", GAUGE, 2, 2)]})
    s = _down(s, "cowboy")
    offer = _offer(s, "take_clips:cowboy")
    assert time_of(offer) is ActionTime.HALF
    after = _resolve(s, offer)
    assert _carried(after.session, "doc") == ["buck", "slug"]
    assert _carried(after.session, "cowboy") == []
    row, = [e for e in after.events if e.kind == "ClipsMoved"]
    assert (row.combatant_id, row.to, row.move) == ("doc", Carried("doc"), "take_clips")
    assert sorted(row.clip_ids) == ["buck", "slug"]
    assert not [a for a in _moves(after.session) if a.kind == "take_clips"]


def test_take_clips_off_an_unconscious_man():
    s = _fight(carried={"cowboy": [Clip("buck", GAUGE, 2, 2)]})
    s = _down(s, "cowboy", "Knocked Out")
    after = _resolve(s, _offer(s, "take_clips:cowboy")).session
    assert _carried(after, "doc") == ["buck"]


def test_not_off_a_standing_enemy():
    s = _fight(carried={"cowboy": [Clip("buck", GAUGE, 2, 2)]})
    assert not [a for a in _moves(s) if a.kind == "take_clips"]


def test_not_off_a_downed_man_out_of_reach():
    """Reach, no Half Move (spec table: "a man within reach")."""
    s = _fight(carried={"cowboy": [Clip("buck", GAUGE, 2, 2)]},
               positions={"doc": Position(10, 10, 0), "cowboy": Position(14, 10, 0)})
    s = _down(s, "cowboy")
    assert not [a for a in _moves(s) if a.kind == "take_clips"]


# -- hand ----------------------------------------------------------------------

def test_hand_a_clip_to_an_ally():
    s = _fight(ally=True, carried={"doc": [Clip("spare", COLT, 6, 6)]})
    offer = _offer(s, "hand_clip:spare:deputy")
    assert time_of(offer) is ActionTime.HALF
    after = _resolve(s, offer).session
    assert _carried(after, "deputy") == ["spare"]
    assert "spare" not in _carried(after, "doc")


def test_not_to_an_enemy():
    s = _fight(carried={"doc": [Clip("spare", COLT, 6, 6)]})
    assert not [a for a in _moves(s) if a.kind == "hand_clip"]


# -- pick up -------------------------------------------------------------------

def test_pick_up_a_placed_clip():
    s = _fight(placed=[([Clip("loose", COLT, 6, 6)], None)])
    offer = _offer(s, "pick_up_clip:loose")
    assert time_of(offer) is ActionTime.HALF
    assert "6E2 p.60" in offer.summary
    after = _resolve(s, offer).session
    assert clips(after)["loose"][1] == Carried("doc")
    assert not [a for a in _moves(after) if a.kind == "pick_up_clip"]


def test_pick_up_after_a_half_move():
    """As ``pick_up_weapon``: in reach, or a Half Move then reach; farther
    than that, not offered."""
    near, far = Position(14, 10, 0), Position(40, 10, 0)
    s = _fight(positions={"doc": Position(10, 10, 0), "cowboy": Position(10, 30, 0)},
               placed=[([Clip("near", COLT, 6, 6)], near),
                       ([Clip("far", COLT, 6, 6)], far)])
    picks = [a for a in _moves(s) if a.kind == "pick_up_clip"]
    assert [a.action_id for a in picks] == ["pick_up_clip:near"]
    offer, = picks
    assert offer.reposition_dest == (14.0, 10.0, 0.0)
    after = _resolve(s, offer).session
    assert clips(after)["near"][1] == Carried("doc")
    here = after.scene.combatant_positions["doc"]
    assert abs(here.x - 14.0) <= 1.0 + 1e-6


# -- unload --------------------------------------------------------------------

def test_unload_a_downed_mans_holstered_gun():
    """Review Focus 2: a downed man's gun in its holster, not his hand,
    can still be unloaded by a man in reach."""
    s = _fight(grips={"cowboy": {"Coach Gun": HOLSTERED}})
    gid = _source(s, "cowboy", "Coach Gun")
    load = loaded_clip(s, "cowboy", gid).clip_id
    assert f"unload:cowboy:{gid}" not in [a.action_id for a in _moves(s)], "he is up"
    s = _down(s, "cowboy")
    offer = _offer(s, f"unload:cowboy:{gid}")
    assert time_of(offer) is ActionTime.HALF
    after = _resolve(s, offer).session
    assert loaded_clip(after, "cowboy", gid) is None
    assert rounds_left(after, "cowboy", gid) == 0
    assert clips(after)[load][1] == Carried("doc")


def test_unload_a_gun_on_the_ground_with_no_map():
    """Review Focus 2: ``OnGround(None)`` in a fight with no map is in
    reach, exactly as ``pick_up_weapon`` treats it."""
    from kirby_combat.weapons import accessible_foci, move_weapon

    s = _fight()
    gid = _source(s, "cowboy", "Coach Gun")
    coach = next(w for w in accessible_foci(s.combatants["cowboy"]) if w.weapon_id == gid)
    s = move_weapon(s, coach, by_id="cowboy", cause="drop", holder_id=None, position=None)
    load = loaded_clip(s, "cowboy", gid).clip_id
    after = _resolve(s, _offer(s, f"unload:cowboy:{gid}")).session
    assert clips(after)[load][1] == Carried("doc")


def test_unload_his_own_gun():
    s = _fight()
    gid = _source(s, "doc", "Colt")
    load = loaded_clip(s, "doc", gid).clip_id
    after = _resolve(s, _offer(s, f"unload:doc:{gid}")).session
    assert loaded_clip(after, "doc", gid) is None
    assert clips(after)[load][1] == Carried("doc")
    assert not [a for a in _moves(after) if a.kind == "unload"]


# -- hands, wording, refusal ---------------------------------------------------

def test_no_free_hand_no_take():
    """A gun in each hand: nothing to take, hand, pick up or unload with."""
    s = _fight(doc_guns=(("Colt", COLT), ("Spare Colt", COLT)), ally=True,
               grips={"doc": {"Colt": RIGHT, "Spare Colt": LEFT}},
               carried={"cowboy": [Clip("buck", GAUGE, 2, 2)],
                        "doc": [Clip("spare", COLT, 6, 6)]},
               placed=[([Clip("loose", COLT, 6, 6)], None)])
    s = _down(s, "cowboy")
    assert _moves(s) == []


def test_summary_says_what_it_fits():
    s = _fight(placed=[([Clip("colt", COLT, 6, 6)], None),
                       ([Clip("buck", GAUGE, 2, 2)], None)])
    colt = _offer(s, "pick_up_clip:colt").summary
    buck = _offer(s, "pick_up_clip:buck").summary
    assert ".45 Colt" in colt and "6 rounds" in colt and "fits your Colt" in colt
    assert "12 gauge" in buck and "2 rounds" in buck and "fits none of your guns" in buck


def test_a_move_from_the_wrong_place_is_refused():
    """Validated as applied (`ammunition.check_clip_use`): the clip must
    exist and be where the move says it comes from."""
    s = _fight(carried={"cowboy": [Clip("buck", GAUGE, 2, 2)]},
               placed=[([Clip("loose", COLT, 6, 6)], None)])

    def move(clip_ids, to, kind):
        return apply_event(s, ClipsMoved(**_base(s), combatant_id="doc",
                                         clip_ids=tuple(clip_ids), to=to, move=kind))

    with pytest.raises(ClipWrong, match="no clip"):
        move(["nothing"], Carried("doc"), "pick_up_clip")
    with pytest.raises(ClipWrong, match="sequence"):
        move(["buck"], Carried("doc"), "pick_up_clip")      # carried, not on the ground
    with pytest.raises(ClipWrong, match="sequence"):
        move(["loose"], Carried("cowboy"), "pick_up_clip")  # into another man's hand
    with pytest.raises(ClipWrong, match="sequence"):
        move(["loose"], Carried("doc"), "teleport")
    assert clips(move(["loose"], Carried("doc"), "pick_up_clip"))["loose"][1] == Carried("doc")


def test_no_clip_moves_in_a_fight_without_clips():
    """Only in a fight with `ClipsIssued`."""
    a1 = gunman("doc", gun("g", "Pistol"))
    s = _session(a1, gunman("cowboy", side="b"))
    assert _moves(s) == []


# -- the corral case -----------------------------------------------------------

def test_the_corral_case():
    """Doc's one-shot shotgun is empty; a downed cowboy carries a 12-gauge
    load. Doc takes it, reloads, and the shotgun's attack is offered
    again --- every step through the loop's own offers and resolvers."""
    s = _fight(doc_guns=(("Shotgun", GAUGE),), cowboy_guns=(), charges=ONE,
               carried={"cowboy": [Clip("shell", GAUGE, 1, 1)]})
    s = _fight(doc_guns=(("Shotgun", GAUGE),), cowboy_guns=(), charges=ONE,
               rider=True, carried={"cowboy": [Clip("shell", GAUGE, 1, 1)]})
    gid = _source(s, "doc", "Shotgun")

    def attacks(session):
        return [a for a in _menu(session) if a.kind == "attack"
                and a.target_id == "rider" and a.power_name == "Shotgun"]

    assert attacks(s), "loaded: he can fire"
    s = _down(_fire(s, "doc", "Shotgun"), "cowboy")
    assert rounds_left(s, "doc", gid) == 0
    assert not attacks(s), "empty: no attack offered"
    take = _offer(s, "take_clips:cowboy")
    assert "fits your Shotgun" in take.summary
    s = _resolve(s, take).session
    assert _carried(s, "doc") == ["shell"]
    s = _resolve(s, _offer(s, f"{RELOAD}:{gid}:shell")).session
    assert loaded_clip(s, "doc", gid).clip_id == "shell"
    assert rounds_left(s, "doc", gid) == 1
    assert attacks(s), "reloaded: the attack is offered again"


@pytest.mark.parametrize("to", [Carried("doc"), InGun("doc", "d0"),
                                ClipOnGround(Position(3.0, 4.0, 0.0)), ClipOnGround(None)])
def test_a_clips_moved_row_round_trips(to):
    """``to`` is the place object, serialized like a Grip, never a dict."""
    from kirby_combat.serialization import from_dict, to_dict

    row = ClipsMoved(id="e", session_id="s", sequence=9, timestamp=datetime.now(UTC),
                     author=make_author_engine(), combatant_id="doc",
                     clip_ids=("a", "b"), to=to, move="take_clips")
    back = from_dict(to_dict(row))
    assert back == row and type(back.to) is type(to)
