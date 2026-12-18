"""Calibre, stated per real-object weapon with Charges at fight start
(realistic ammunition, Task 3). Mirrors tests/test_real_weapon_in_another_hand.py."""
from __future__ import annotations

import pytest
from kirby_cost.builder import GearEconomy

from kirby_combat.ammunition import (
    Calibre, CalibreMissing, CalibreWrong, WeaponCalibre, calibre_of,
    check_calibres, fight_calibres, state_calibres,
)
from kirby_combat.ending import EndMode, FightTerms, StopKind, state_terms
from kirby_combat.serialization.from_dict import from_dict
from kirby_combat.serialization.to_dict import to_dict
from kirby_combat.template import RAW_HEROIC
from tests.conftest_grips import OAF, gun, gunman, session_of
from kirby_cost.engine.damage import Doubling

REAL = {"xmlid": "REALWEAPON", "option_id": "", "base_cost": -0.25}
SIX = {"xmlid": "CHARGES", "option_id": "SIX", "base_cost": -0.75}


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


def _sword():
    return {"id": "sw", "xmlid": "HKA", "name": "Sabre", "levels": 1,
            "modifiers": [OAF, REAL]}


def _fight(*powers, real=True):
    return state_terms(session_of(gunman("a1", *powers), template=RAW_HEROIC),
                       _terms(real))


COLT = Calibre(".45 ACP")


def _id(session, name):
    """The source id kirby-cost numbered for his weapon of this name."""
    from kirby_combat.weapons import real_attack_sources
    return next(x.source_id for x in
                real_attack_sources(session, session.combatants["a1"])
                if x.name == name)


def test_a_stated_calibre_reads_back():
    s = _fight(_pistol())
    g = _id(s, "Colt")
    s = state_calibres(s, "a1", (WeaponCalibre(g, COLT),))
    assert calibre_of(s, "a1", g) == COLT
    assert fight_calibres(s) == frozenset({COLT})
    check_calibres(s)


def test_a_missing_calibre_raises_naming_the_weapon():
    s = _fight(_pistol())
    with pytest.raises(CalibreMissing) as e:
        check_calibres(s)
    g = _id(s, "Colt")
    assert f"id {g}" in str(e.value) and "'Colt'" in str(e.value)
    assert "state_calibres" in str(e.value)
    with pytest.raises(CalibreMissing, match="state_calibres") as e2:
        calibre_of(s, "a1", g)
    assert g in str(e2.value)


def test_a_sword_needs_no_calibre():
    s = _fight(_sword())
    check_calibres(s)
    s = state_calibres(s, "a1", ())
    assert fight_calibres(s) == frozenset()


def test_buck_and_slug_are_two_calibres():
    assert Calibre("12 gauge 2-3/4 in 00 buck") != Calibre("12 gauge 2-3/4 in slug")


def test_a_statement_for_a_plain_power_is_refused():
    plain = gun("p", "Zapper")
    plain["modifiers"] = [OAF, SIX]       # Charges but no Real Weapon
    s = _fight(plain)
    with pytest.raises(CalibreWrong):
        state_calibres(s, "a1", (WeaponCalibre("p", COLT),))


def test_a_statement_for_a_sword_is_refused():
    s = _fight(_sword())
    with pytest.raises(CalibreWrong):
        state_calibres(s, "a1", (WeaponCalibre(_id(s, "Sabre"), COLT),))


def test_stated_twice_or_left_out_is_refused():
    s = _fight(_pistol())
    g = _id(s, "Colt")
    with pytest.raises(CalibreWrong, match="twice"):
        state_calibres(s, "a1", (WeaponCalibre(g, COLT), WeaponCalibre(g, COLT)))
    with pytest.raises(CalibreWrong, match="leaves out"):
        state_calibres(s, "a1", ())


def test_a_statement_in_a_fight_without_real_objects_is_refused():
    with pytest.raises(CalibreWrong, match="real objects"):
        state_calibres(_fight(_pistol(), real=False), "a1",
                       (WeaponCalibre("g", COLT),))


def test_empty_calibre_is_refused():
    for bad in ("", "   "):
        with pytest.raises(ValueError):
            Calibre(bad)
    assert Calibre("  9mm  ").name == "9mm"


def test_the_statement_round_trips_through_the_log():
    s = _fight(_pistol())
    s = state_calibres(s, "a1", (WeaponCalibre(_id(s, "Colt"), COLT),))
    ev = s.event_log[-1]
    assert ev.kind == "CalibresStated"
    assert from_dict(to_dict(ev)) == ev
