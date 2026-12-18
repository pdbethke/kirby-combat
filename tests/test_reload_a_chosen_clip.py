"""Reloading a real-object weapon with a chosen clip that fits (realistic
ammunition, Task 6; spec rulings 7 and 8).

6E1 p.369: changing clips takes a Full Phase; 6E1 p.76: a made Fast Draw roll
makes it a Half Phase. For a real-object weapon in a fight with clips issued,
the reload is one offer PER carried clip whose calibre fits the gun in his
hand (ruling 7: even a gun bought as one clip); loading puts in at most what
the gun holds and the rest stays a carried clip (ruling 8); the load taken
out keeps its rounds and stays with the man who reloaded (spec, CALL).

Every other power reloads exactly as before (`tests/test_holster_and_reload.py`).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from kirby_cost.builder import GearEconomy
from kirby_dice import FakeRoller

import kirby_combat.loop  # noqa: F401  (registers the resolvers)
from kirby_combat.action_time import ActionTime, time_of
from kirby_combat.ammunition import (
    Calibre,
    Carried,
    Clip,
    ClipWrong,
    InGun,
    WeaponCalibre,
    carry_clips,
    clips,
    issue_clips,
    loaded_clip,
    rounds_left,
    state_calibres,
)
from kirby_combat.charges import ammunition_of, charge_pool, spent_charges
from kirby_combat.ending import EndMode, FightTerms, StopKind, state_terms
from kirby_combat.grips import HOLSTERED, RIGHT, Grip, purchase_of, state_grips
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.reload import FAST_RELOAD, RELOAD, reload_offers
from kirby_combat.session.apply import apply_event
from kirby_combat.session.events import (
    ActionDeclared,
    ActionResolved,
    ChargeSpent,
    ClipChanged,
    make_author_engine,
)
from kirby_combat.template import RAW_HEROIC
from tests.conftest_grips import OAF, gun, gunman, session_of
from kirby_cost.engine.damage import Doubling

REAL = {"xmlid": "REALWEAPON", "option_id": "", "base_cost": -0.25}
SIX = {"xmlid": "CHARGES", "option_id": "SIX", "base_cost": -0.75}
SIX_IN_TWO_CLIPS = {**SIX, "adders": [{"xmlid": "CLIPS", "levels": 1, "base_cost": 0.0,
                                       "selected": True}]}
COLT = Calibre(".45 Colt")
WCF = Calibre(".44-40")
GAUGE = Calibre("12 gauge")


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


# -- builders -----------------------------------------------------------------

def _pistol(name="Colt", *, charges=SIX, real=True):
    g = gun(name.lower(), name)
    g["modifiers"] = [OAF] + ([REAL] if real else []) + [charges]
    return g


def _terms(real):
    return FightTerms(stop=StopKind.LAST_SIDE_STANDING, end_mode=EndMode.AUTO_STOP,
                      gear=GearEconomy.POINTS, real_objects=real, doubling=Doubling.STRENGTH)


def _source(session, name="Colt", owner="a1"):
    from kirby_combat.weapons import real_attack_sources
    return next(x.source_id for x in
                real_attack_sources(session, session.combatants[owner])
                if x.name == name)


def _pid(session, name="Colt", owner="a1"):
    return str(next(p.id for p in session.combatants[owner].hero.powers
                    if p.name == name))


def _fight(*, calibre=COLT, charges=SIX, carried=(), b1_guns=(), b1_calibre=None,
           grips=None):
    """a1 with his Colt (a real object of ``calibre``), carrying ``carried``;
    b1 across from him with ``b1_guns`` (stated ``b1_calibre``)."""
    a1 = gunman("a1", _pistol(charges=charges))
    b1 = gunman("b1", *b1_guns, side="b")
    s = state_terms(session_of(a1, b1, template=RAW_HEROIC), _terms(True))
    if grips is not None:
        s = state_grips(s, "a1", [Grip(_source(s), grips)])
    s = state_calibres(s, "a1", (WeaponCalibre(_source(s), calibre),))
    if b1_guns:
        sg = _source(s, b1_guns[0]["name"], "b1")
        s = state_calibres(s, "b1", (WeaponCalibre(sg, b1_calibre),))
    if carried:
        s = carry_clips(s, "a1", tuple(carried))
    return issue_clips(s)


def _base(session):
    return {"id": str(uuid.uuid4()), "session_id": session.id,
            "sequence": len(session.event_log) + 1,
            "timestamp": datetime.now(UTC), "author": make_author_engine()}


def _charge(session, times, who="a1", source=None):
    source = source or _pid(session)
    for _ in range(times):
        session = apply_event(session, ChargeSpent(
            **_base(session), combatant_id=who, power_source_id=source))
    return session


def _shot(session, *, shots, who="a1", source=None):
    source = source or _pid(session)
    d = ActionDeclared(**_base(session), combatant_id=who, action_type="attack",
                       targets=["b1"])
    session = apply_event(session, d)
    return apply_event(session, ActionResolved(
        **_base(session), declaration_event_id=d.id,
        result_payload={"kind": "attack", "hit": False, "power_source_id": source,
                        "shots_fired": shots}))


def _resolve(session, offer, who="a1", rolls=()):
    return resolve_chosen(session, session.combatants[who], offer,
                          template=RAW_HEROIC, roller=FakeRoller(list(rolls)))


def _carried(session, who="a1"):
    return {c.clip_id: c.rounds for c, p in clips(session).values() if p == Carried(who)}


# -- the reload of a real-object gun ------------------------------------------

def test_a_one_clip_gun_reloads_from_a_fitting_clip():
    """Ruling 7: bought as ONE clip, and still reloadable from a carried
    clip that fits. One offer per fitting clip; the Full Phase (6E1 p.369)."""
    s = _fight(carried=[Clip("spare", COLT, 6, 6)])
    gid = _source(s)
    s = _charge(s, 2)
    offers = reload_offers(s, s.combatants["a1"])
    assert [o.action_id for o in offers] == [f"{RELOAD}:{gid}:spare"]
    offer, = offers
    assert time_of(offer) is ActionTime.FULL
    assert ".45 Colt" in offer.summary and "6 rounds" in offer.summary
    after = _resolve(s, offer).session
    assert loaded_clip(after, "a1", gid).clip_id == "spare"
    assert rounds_left(after, "a1", gid) == 6
    assert spent_charges(after, "a1")[charge_pool(purchase_of(after.combatants["a1"], gid))[0]] == 0


def test_no_fitting_clip_no_reload():
    """He carries a 12 gauge clip (b1's shotgun takes it): it does not fit
    his Colt, so no reload, empty or not (ruling 4)."""
    shotgun = _pistol("Shotgun")
    s = _fight(carried=[Clip("buck", GAUGE, 6, 6)], b1_guns=(shotgun,),
               b1_calibre=GAUGE)
    s = _charge(s, 6)
    assert reload_offers(s, s.combatants["a1"]) == []


def test_no_clip_at_all_no_reload():
    s = _charge(_fight(), 6)
    assert reload_offers(s, s.combatants["a1"]) == []


def test_a_clip_with_no_more_than_is_in_the_gun_is_not_offered():
    """CALL: a load that would leave fewer rounds in the gun than now is no
    reload; an empty clip is never offered."""
    s = _fight(carried=[Clip("three", COLT, 3, 6), Clip("empty", COLT, 0, 6)])
    s = _charge(s, 2)                              # 4 in the gun
    assert reload_offers(s, s.combatants["a1"]) == []
    s = _charge(s, 2)                              # 2 in the gun
    assert [o.action_id.rsplit(":", 1)[1]
            for o in reload_offers(s, s.combatants["a1"])] == ["three"]


def test_a_big_clip_in_a_small_gun_leaves_the_rest_carried():
    """Review Focus 4 / ruling 8: a 15-round .44-40 clip into a 6-shot
    revolver puts 6 in the gun; the other 9 stay a carried clip, and the
    empty load taken out stays with him."""
    s = _fight(calibre=WCF, carried=[Clip("long", WCF, 15, 15)])
    gid = _source(s)
    issued = loaded_clip(s, "a1", gid).clip_id
    s = _charge(s, 6)
    offer, = reload_offers(s, s.combatants["a1"])
    assert "loads 6 of 15; 9 stay with you" in offer.summary
    after = _resolve(s, offer).session
    assert loaded_clip(after, "a1", gid).clip_id == "long"
    assert rounds_left(after, "a1", gid) == 6
    assert _carried(after) == {issued: 0, "long/rest": 9}
    rest = clips(after)["long/rest"][0]
    assert (rest.calibre, rest.capacity) == (WCF, 15)


def test_the_ejected_load_keeps_its_rounds():
    s = _fight(carried=[Clip("spare", COLT, 6, 6)])
    gid = _source(s)
    issued = loaded_clip(s, "a1", gid).clip_id
    s = _charge(s, 4)                              # 2 left in it
    offer, = reload_offers(s, s.combatants["a1"])
    after = _resolve(s, offer).session
    assert _carried(after) == {issued: 2}
    assert clips(after)[issued][1] == Carried("a1")
    # What he is told after: 6 in, and the old load is a spare that fits.
    ammo = ammunition_of(after, "a1", purchase_of(after.combatants["a1"], gid))
    assert (ammo.left, ammo.capacity, ammo.spare_clips) == (6, 6, 1)


def test_a_fast_draw_reload_is_a_half_phase_on_a_made_roll(monkeypatch):
    """6E1 p.76, unchanged for the clip path."""
    from kirby_combat import holster
    from kirby_combat.action_time import rolled_time

    monkeypatch.setattr(holster, "has_fast_draw", lambda actor: True)
    for roll, took in (([1, 1, 2], ActionTime.HALF), ([6, 6, 6], ActionTime.FULL)):
        s = _charge(_fight(carried=[Clip("spare", COLT, 6, 6)]), 1)
        a1 = s.combatants["a1"]
        monkeypatch.setattr(type(a1), "skill_roll_value",
                            lambda self, x: 12 if x == "FASTDRAW" else None, raising=False)
        offer, = reload_offers(s, a1)
        assert offer.kind == FAST_RELOAD and time_of(offer) is ActionTime.ROLLED
        resolved = _resolve(s, offer, rolls=[roll])
        assert rolled_time(resolved) is took
        assert rounds_left(resolved.session, "a1", _source(s)) == 6


def test_a_holstered_gun_is_not_reloaded():
    """The gun must be in his hand (spec, "The four moves")."""
    s = _charge(_fight(carried=[Clip("spare", COLT, 6, 6)], grips=RIGHT), 2)
    assert len(reload_offers(s, s.combatants["a1"])) == 1
    s = _fight(carried=[Clip("spare", COLT, 6, 6)], grips=HOLSTERED)
    assert reload_offers(s, s.combatants["a1"]) == []


def test_another_mans_gun_in_his_hand_reloads_from_his_own_clips():
    """b1 holds a1's Colt (Peter's ruling 2026-12-08): he loads it from a
    clip HE carries; the load taken out goes to him, the rounds go in a1's
    gun."""
    from kirby_combat.held_gear import held_id
    from kirby_combat.weapons import accessible_foci, move_weapon

    a1 = gunman("a1", _pistol())
    b1 = gunman("b1", side="b")
    s = state_terms(session_of(a1, b1, template=RAW_HEROIC), _terms(True))
    gid = _source(s)
    s = state_calibres(s, "a1", (WeaponCalibre(gid, COLT),))
    s = carry_clips(s, "b1", (Clip("b-spare", COLT, 6, 6),))
    s = issue_clips(s)
    issued, pid = loaded_clip(s, "a1", gid).clip_id, _pid(s)
    colt = next(w for w in accessible_foci(s.combatants["a1"]) if w.name == "Colt")
    s = move_weapon(s, colt, by_id="b1", cause="pick_up", holder_id="b1", position=None)
    s = _charge(s, 5, who="b1", source=held_id("a1", pid))
    assert reload_offers(s, s.combatants["a1"]) == [], "not in a1's hand"
    offer, = reload_offers(s, s.combatants["b1"])
    assert offer.action_id == f"{RELOAD}:{held_id('a1', gid)}:b-spare"
    after = _resolve(s, offer, who="b1").session
    assert clips(after)["b-spare"][1] == InGun("a1", gid)
    assert _carried(after, "b1") == {issued: 1}


# -- every other power reloads as before --------------------------------------

def test_a_points_power_reloads_as_before():
    """The same Colt bought in two clips, in a fight that tracks no real
    objects: today's offer, keyed by its pool, and the count restarts."""
    a1 = gunman("a1", _pistol(charges=SIX_IN_TWO_CLIPS))
    s = state_terms(session_of(a1, gunman("b1", side="b"), template=RAW_HEROIC),
                    _terms(False))
    pool = _pid(s)
    s = _charge(s, 3)
    offer, = reload_offers(s, s.combatants["a1"])
    assert offer.action_id == f"{RELOAD}:{pool}"
    after = _resolve(s, offer).session
    assert spent_charges(after, "a1")[pool] == 0
    assert clips(after) == {}


def test_a_points_power_beside_a_real_one_reloads_as_before():
    """A Charged power WITHOUT Real Weapon, in a fight with clips issued:
    its own clips-bought reload, untouched by the clip path."""
    plain = {**gun("z", "Zapper"), "modifiers": [OAF, SIX_IN_TWO_CLIPS]}
    a1 = gunman("a1", _pistol(), plain)
    s = state_terms(session_of(a1, gunman("b1", side="b"), template=RAW_HEROIC),
                    _terms(True))
    s = issue_clips(state_calibres(s, "a1", (WeaponCalibre(_source(s), COLT),)))
    s = _charge(s, 2, source=_pid(s, "Zapper"))
    s = _charge(s, 2)
    offer, = reload_offers(s, s.combatants["a1"])
    assert offer.action_id == f"{RELOAD}:{_pid(s, 'Zapper')}"
    after = _resolve(s, offer).session
    assert spent_charges(after, "a1")[_pid(s, "Zapper")] == 0
    assert rounds_left(after, "a1", _source(s)) == 4


# -- refused at apply time -----------------------------------------------------

def test_a_shot_past_the_loaded_clip_is_refused_when_applied():
    """Task 5 review: an over-firing row is refused as it is applied, so a
    replay refuses it too, naming its sequence."""
    s = _charge(_fight(), 6)
    with pytest.raises(ClipWrong, match="sequence"):
        _charge(s, 1)


def test_a_burst_past_the_loaded_clip_is_refused_when_applied():
    s = _charge(_fight(), 2)                         # 4 loaded
    with pytest.raises(ClipWrong, match="sequence"):
        _shot(s, shots=5)


def test_a_load_of_a_clip_he_does_not_carry_or_that_does_not_fit_is_refused():
    shotgun = _pistol("Shotgun")
    s = _fight(carried=[Clip("buck", GAUGE, 6, 6)], b1_guns=(shotgun,),
               b1_calibre=GAUGE)
    s = _charge(s, 1)

    def load(clip_id):
        return apply_event(s, ClipChanged(
            **_base(s), combatant_id="a1", pool_id=_pid(s), took="full",
            fast_draw_roll=0, needed=0, clip_id=clip_id))

    with pytest.raises(ClipWrong, match="calibre"):
        load("buck")
    with pytest.raises(ClipWrong, match="no clip"):
        load("nothing")
    shotgun_clip = loaded_clip(s, "b1", _source(s, "Shotgun", "b1")).clip_id
    with pytest.raises(ClipWrong, match="carry"):
        load(shotgun_clip)


# -- frameworks, and where the gun's object is ---------------------------------

def _kit(*, focus_on_slots=False):
    """A Multipower of guns bought Real Weapon with Charges on the
    framework. The Focus on the framework (one object) or on each slot."""
    reserve_mods = [REAL, SIX] + ([] if focus_on_slots else [OAF])
    slot_mods = [OAF] if focus_on_slots else []
    mp = {"id": "MP", "xmlid": "MULTIPOWER", "name": "Kit", "base_cost": 30.0,
          "modifiers": reserve_mods}
    pistol = {"id": "S1", "xmlid": "RKA", "name": "Pistol", "levels": 1,
              "input": "PD", "parent": "MP", "modifiers": slot_mods}
    carbine = {"id": "S2", "xmlid": "RKA", "name": "Carbine", "levels": 2,
               "input": "PD", "parent": "MP", "modifiers": slot_mods}
    a1 = gunman("a1", mp, pistol, carbine)
    s = state_terms(session_of(a1, gunman("b1", side="b"), template=RAW_HEROIC),
                    _terms(True))
    return s


def test_a_framework_gun_fires_and_reloads_from_the_frameworks_clip():
    """Task 5 review (2): Charges on the Multipower are one supply (6E1
    p.371): a slot's shot comes out of the framework's loaded clip, and a
    reload of the framework puts a fresh one in."""
    from kirby_combat.parts import parts_of
    from kirby_combat.weapons import accessible_foci

    s = _kit()
    kit = _source(s, "Kit")
    # The gun's object IS the source: its Focus is on the framework.
    assert [w.weapon_id for w in accessible_foci(s.combatants["a1"])] == [kit]
    s = state_calibres(s, "a1", (WeaponCalibre(kit, COLT),))
    s = carry_clips(s, "a1", (Clip("spare", COLT, 6, 6),))
    s = issue_clips(s)
    reserve = next(p for p in s.combatants["a1"].hero.powers if p.name == "Kit")
    slot = next(str(p.id) for p in parts_of(reserve) if p.name == "Carbine")
    s = _charge(s, 2, source=slot)
    assert rounds_left(s, "a1", kit) == 4
    offer, = reload_offers(s, s.combatants["a1"])
    assert offer.action_id == f"{RELOAD}:{kit}:spare"
    after = _resolve(s, offer).session
    assert rounds_left(after, "a1", kit) == 6
    assert spent_charges(after, "a1")[kit] == 0


def test_a_clip_gun_whose_focus_is_on_its_slots_is_refused():
    """Task 5 review (3): a clip goes in ONE object, and the holder of a
    clip gun is looked up by its source id (`weapons.locations`). A source
    whose Accessible Focus is on its slots is several objects sharing one
    clip: undecided, so issuing its clips is refused, naming it, rather
    than answered by a guess."""
    s = _kit(focus_on_slots=True)
    kit = _source(s, "Kit")
    s = state_calibres(s, "a1", (WeaponCalibre(kit, COLT),))
    with pytest.raises(ClipWrong, match="Kit"):
        issue_clips(s)


# -- the stored row ------------------------------------------------------------

def test_an_old_clip_changed_row_upgrades_to_no_clip():
    from kirby_combat.session.event_formats import upgrade

    row = {"kind": "ClipChanged", "combatant_id": "a1", "pool_id": "7",
           "took": "full", "fast_draw_roll": 0, "needed": 0}
    assert ClipChanged.FORMAT == 2
    assert upgrade("ClipChanged", row, ClipChanged.FORMAT)["clip_id"] == ""
