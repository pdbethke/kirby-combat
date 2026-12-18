"""Clips are things with a calibre and a place (realistic ammunition, Task 4;
6E1 p.369). Carried and placed clips are stated as the fight starts."""
from __future__ import annotations

import pytest
from kirby_cost.builder import GearEconomy

from kirby_combat.ammunition import (
    Calibre, CalibreWrong, Carried, Clip, ClipOnGround, ClipWrong, InGun,
    WeaponCalibre, carry_clips, clips, issue_clips, place_clips, state_calibres,
)
from kirby_world.scene import Position
from kirby_combat.ending import EndMode, FightTerms, StopKind, state_terms
from kirby_combat.serialization.from_dict import from_dict
from kirby_combat.serialization.to_dict import to_dict
from kirby_combat.template import RAW_HEROIC
from tests.conftest_grips import OAF, gun, gunman, session_of
from kirby_cost.engine.damage import Doubling

REAL = {"xmlid": "REALWEAPON", "option_id": "", "base_cost": -0.25}
SIX = {"xmlid": "CHARGES", "option_id": "SIX", "base_cost": -0.75}
SIX_IN_TWO_CLIPS = {**SIX, "adders": [{"xmlid": "CLIPS", "levels": 1, "base_cost": 0.0,
                                       "selected": True}]}
COLT = Calibre(".45 Colt")


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _pistol(id_="g", charges=SIX):
    g = gun(id_, "Colt")
    g["modifiers"] = [OAF, REAL, charges]
    return g


def _terms(real=True):
    return FightTerms(stop=StopKind.LAST_SIDE_STANDING, end_mode=EndMode.AUTO_STOP,
                      gear=GearEconomy.POINTS, real_objects=real, doubling=Doubling.STRENGTH)


def _gid(session, owner="a1"):
    from kirby_combat.weapons import real_attack_sources
    return next(x.source_id for x in
                real_attack_sources(session, session.combatants[owner])
                if x.name == "Colt")


def _stated(*men, real=True):
    """A fight of these men, every pistol stated as .45 Colt."""
    s = state_terms(session_of(*men, template=RAW_HEROIC), _terms(real))
    if real:
        for m in men:
            s = state_calibres(s, m.id, (WeaponCalibre(_gid(s, m.id), COLT),))
    return s


def test_a_one_clip_gun_issues_one_clip_in_the_gun():
    s = issue_clips(_stated(gunman("a1", _pistol())))
    (clip, place), = clips(s).values()
    assert place == InGun("a1", _gid(s))
    assert (clip.calibre, clip.rounds, clip.capacity) == (COLT, 6, 6)


def test_a_gun_with_clips_issues_spares_carried():
    s = issue_clips(_stated(gunman("a1", _pistol(charges=SIX_IN_TWO_CLIPS))))
    places = [p for _, p in clips(s).values()]
    assert sorted(type(p).__name__ for p in places) == ["Carried", "InGun"]
    assert Carried("a1") in places
    assert all(c.rounds == c.capacity == 6 for c, _ in clips(s).values())


def test_two_identical_pistols_get_distinct_clips():
    s = issue_clips(_stated(gunman("a1", _pistol()), gunman("b1", _pistol(), side="b")))
    assert len(clips(s)) == 2
    in_guns = {p.owner_id for _, p in clips(s).values() if isinstance(p, InGun)}
    assert in_guns == {"a1", "b1"}
    assert len({c.clip_id for c, _ in clips(s).values()}) == 2


def test_carried_ammo_is_stated():
    s = _stated(gunman("a1", _pistol()))
    mag = Clip("m1", COLT, 6, 6)
    s = carry_clips(s, "a1", (mag,))
    assert clips(s)["m1"] == (mag, Carried("a1"))


def test_placed_ammo_lies_where_placed():
    s = _stated(gunman("a1", _pistol()))
    mag = Clip("m1", COLT, 3, 6)
    s = place_clips(s, (mag,), Position(4.0, 5.0, 0.0))
    assert clips(s)["m1"] == (mag, ClipOnGround(Position(4.0, 5.0, 0.0)))


def test_a_placed_clip_of_an_unknown_calibre_is_refused():
    s = _stated(gunman("a1", _pistol()))
    with pytest.raises(CalibreWrong, match=r"\.45 Long Colt"):
        place_clips(s, (Clip("m1", Calibre(".45 Long Colt"), 6, 6),), None)
    with pytest.raises(CalibreWrong, match=r"\.45 Long Colt"):
        carry_clips(s, "a1", (Clip("m1", Calibre(".45 Long Colt"), 6, 6),))


def test_points_powers_issue_nothing():
    s = _stated(gunman("a1", _pistol()), real=False)
    n = len(s.event_log)
    s = issue_clips(s)
    assert len(s.event_log) == n and clips(s) == {}


def test_a_second_issue_is_refused():
    s = issue_clips(_stated(gunman("a1", _pistol())))
    with pytest.raises(ClipWrong):
        issue_clips(s)


def test_a_duplicate_clip_id_is_refused():
    s = issue_clips(_stated(gunman("a1", _pistol())))
    taken = next(iter(clips(s)))
    with pytest.raises(ClipWrong, match=taken):
        carry_clips(s, "a1", (Clip(taken, COLT, 6, 6),))


def test_a_clip_is_validated_at_construction():
    with pytest.raises(ClipWrong):
        Clip("m", COLT, 7, 6)
    with pytest.raises(ClipWrong):
        Clip("m", COLT, -1, 6)
    with pytest.raises(ClipWrong):
        Clip("m", COLT, 0, 0)


def test_clips_survive_a_round_trip():
    s = issue_clips(_stated(gunman("a1", _pistol())))
    s = place_clips(s, (Clip("m1", COLT, 2, 6),), Position(1.0, 2.0, 0.0))
    for e in s.event_log:
        assert from_dict(to_dict(e)) == e
    assert clips(from_dict(to_dict(s))) == clips(s)
