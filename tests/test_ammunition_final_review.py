"""Realistic ammunition, final whole-branch review fixes (2026-12-08).

I1: a fight that tracks real objects refuses to step until clips are issued
    (`ammunition.ClipsNotIssued`), and until every real-object gun with Charges
    has a calibre (`ammunition.CalibreMissing`).
I2: a real-object weapon whose Charges are not one supply for the whole
    object (Charges on each Multipower slot, Charges on a List) is refused by
    name (`ammunition.ClipWrong`), never left to count the old way.
I3: a FORMAT-3 `FightTermsStated` without ``real_objects`` is refused; an
    upgraded FORMAT-2 row says False.
I4: a `ClipChanged` with no clip on a clip gun is refused.
M3: a clip id with ':' in it is refused (offers split action ids on ':').

Synthetic men only (`tests.conftest_grips`).
"""
from __future__ import annotations

from dataclasses import replace

import pytest
from kirby_cost.builder import GearEconomy

from kirby_combat.ammunition import (
    Calibre,
    CalibreMissing,
    Clip,
    ClipsNotIssued,
    ClipWrong,
    WeaponCalibre,
    check_calibres,
    issue_clips,
    state_calibres,
)
from kirby_combat.ending import (
    EndMode, FightTerms, StopKind, real_objects_on, state_terms,
)
from kirby_combat.loop.run import check_fight_ready
from kirby_combat.serialization.from_dict import from_dict
from kirby_combat.serialization.to_dict import to_dict
from kirby_combat.session.apply import apply_event
from kirby_combat.session.events import ClipChanged, FightTermsStated, make_author_engine
from kirby_combat.template import RAW_HEROIC
from tests.conftest_grips import OAF, gun, gunman, session_of
from kirby_cost.engine.damage import Doubling

REAL = {"xmlid": "REALWEAPON", "option_id": "", "base_cost": -0.25}
SIX = {"xmlid": "CHARGES", "option_id": "SIX", "base_cost": -0.75}
COLT = Calibre(".45 Colt")


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _terms(real=True):
    return FightTerms(stop=StopKind.LAST_SIDE_STANDING, end_mode=EndMode.AUTO_STOP,
                      gear=GearEconomy.POINTS, real_objects=real, doubling=Doubling.STRENGTH)


def _pistol():
    g = gun("g", "Colt")
    g["modifiers"] = [OAF, REAL, SIX]
    return g


def _source(session, owner="a1"):
    from kirby_combat.weapons import real_attack_sources
    return next(x.source_id for x in
                real_attack_sources(session, session.combatants[owner]))


def _fight(*powers, real=True):
    return state_terms(session_of(gunman("a1", *powers), gunman("b1", side="b"),
                                  template=RAW_HEROIC), _terms(real))


def _grouped(session):
    """Every real-object weapon given a Weapon Familiarity group, so
    `check_fight_ready` reaches the ammunition checks (6E2 p.198)."""
    from kirby_combat.weapon_groups import WeaponGroup, state_weapon_groups
    from kirby_combat.weapons import real_attack_sources

    for cid, man in session.combatants.items():
        sources = real_attack_sources(session, man)
        if sources:
            session = state_weapon_groups(session, cid, tuple(
                WeaponGroup(x.source_id, "HANDGUNS") for x in sources))
    return session


# -- I1 -----------------------------------------------------------------------

def test_a_real_gun_with_no_calibre_is_not_ready():
    s = _grouped(_fight(_pistol()))
    with pytest.raises(CalibreMissing, match="state_calibres"):
        check_fight_ready(s, template=RAW_HEROIC)


def test_a_real_gun_whose_clips_were_never_issued_is_not_ready():
    s = _grouped(_fight(_pistol()))
    s = state_calibres(s, "a1", (WeaponCalibre(_source(s), COLT),))
    with pytest.raises(ClipsNotIssued, match="issue_clips"):
        check_fight_ready(s, template=RAW_HEROIC)


def test_a_real_gun_with_clips_issued_is_ready():
    s = _grouped(_fight(_pistol()))
    s = issue_clips(state_calibres(s, "a1", (WeaponCalibre(_source(s), COLT),)))
    check_fight_ready(s, template=RAW_HEROIC)


def test_a_fight_without_real_objects_needs_no_clips():
    check_fight_ready(_fight(_pistol(), real=False), template=RAW_HEROIC)


def test_a_real_sword_needs_no_clips():
    sword = {"id": "SW", "xmlid": "HKA", "name": "Sword", "levels": 1,
             "input": "PD", "modifiers": [OAF, REAL]}
    check_fight_ready(_grouped(_fight(sword)), template=RAW_HEROIC)


# -- I2 -----------------------------------------------------------------------

def _shotgun_with_charges_per_slot():
    mp = {"id": "MP", "xmlid": "MULTIPOWER", "name": "Shotgun", "base_cost": 30.0,
          "modifiers": [REAL, OAF]}
    buck = {"id": "S1", "xmlid": "RKA", "name": "Buck", "levels": 2, "input": "PD",
            "parent": "MP", "modifiers": [SIX]}
    slug = {"id": "S2", "xmlid": "RKA", "name": "Slug", "levels": 2, "input": "PD",
            "parent": "MP", "modifiers": [SIX]}
    return mp, buck, slug


def _guns_on_a_list_with_charges():
    lst = {"id": "L", "xmlid": "LIST", "name": "Pistols", "base_cost": 0.0,
           "modifiers": [REAL, OAF, SIX]}
    one = {"id": "P1", "xmlid": "RKA", "name": "Left", "levels": 1, "input": "PD",
           "parent": "L"}
    two = {"id": "P2", "xmlid": "RKA", "name": "Right", "levels": 1, "input": "PD",
           "parent": "L"}
    return lst, one, two


@pytest.mark.parametrize("build", [_shotgun_with_charges_per_slot,
                                   _guns_on_a_list_with_charges],
                         ids=["multipower-charges-per-slot", "list-with-charges"])
def test_a_real_weapon_whose_charges_are_not_one_supply_is_refused(build):
    s = _fight(*build())
    with pytest.raises(ClipWrong, match="one supply"):
        check_calibres(s)
    with pytest.raises(ClipWrong, match="one supply"):
        issue_clips(s)


def test_a_multipower_with_charges_on_the_reserve_is_one_gun():
    mp, buck, slug = _shotgun_with_charges_per_slot()
    mp = {**mp, "modifiers": [REAL, OAF, SIX]}
    buck = {**buck, "modifiers": []}
    slug = {**slug, "modifiers": []}
    s = _fight(mp, buck, slug)
    with pytest.raises(CalibreMissing):
        check_calibres(s)
    sid = _source(s)
    s = issue_clips(state_calibres(s, "a1", (WeaponCalibre(sid, COLT),)))
    from kirby_combat.ammunition import clip_guns
    assert clip_guns(s) == {("a1", sid): 6}


# -- I3 -----------------------------------------------------------------------

def _without_terms(session):
    return replace(session, event_log=[e for e in session.event_log
                                       if e.kind != "FightTermsStated"])


@pytest.mark.parametrize("bad", [None, "yes", 1, ""])
def test_real_objects_that_is_not_a_bool_is_refused(bad):
    session = _without_terms(_fight(_pistol()))
    event = FightTermsStated(
        id="t", session_id=session.id, sequence=len(session.event_log) + 1,
        timestamp=session.event_log[-1].timestamp, author=make_author_engine(),
        stop="last_side_standing", end_mode="auto_stop", gear="points",
        real_objects=bad)
    with pytest.raises(ValueError, match="real_objects"):
        apply_event(session, event)


def test_a_format_3_row_without_real_objects_is_refused():
    session = _fight(_pistol())
    event = next(e for e in session.event_log if e.kind == "FightTermsStated")
    row = to_dict(event)
    del row["real_objects"]
    stored = replace(session, event_log=[
        from_dict(row) if e.kind == "FightTermsStated" else e
        for e in session.event_log])
    with pytest.raises(ValueError, match="real_objects"):
        real_objects_on(stored)


def test_a_format_2_row_upgrades_to_false():
    session = _fight(_pistol())
    event = next(e for e in session.event_log if e.kind == "FightTermsStated")
    row = to_dict(event)
    del row["real_objects"]
    row["__format__"] = 2
    assert from_dict(row).real_objects is False


# -- I4 -----------------------------------------------------------------------

def test_a_reload_with_no_clip_on_a_clip_gun_is_refused():
    import uuid
    from datetime import UTC, datetime

    s = _fight(_pistol())
    sid = _source(s)
    s = issue_clips(state_calibres(s, "a1", (WeaponCalibre(sid, COLT),)))
    row = ClipChanged(id=str(uuid.uuid4()), session_id=s.id,
                      sequence=len(s.event_log) + 1, timestamp=datetime.now(UTC),
                      author=make_author_engine(), combatant_id="a1", pool_id=sid,
                      took="full", clip_id="")
    with pytest.raises(ClipWrong, match=f"sequence {row.sequence}"):
        apply_event(s, row)


# -- M3 -----------------------------------------------------------------------

def test_a_clip_id_with_a_colon_is_refused():
    with pytest.raises(ClipWrong, match="':'"):
        Clip("a:b", COLT, 6, 6)
