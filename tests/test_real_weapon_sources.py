"""`weapons.real_weapon_sources`: a combatant's Real Weapons and whether each
has Charges, read with no fight (realistic ammunition wiring, Task 1)."""
from __future__ import annotations

import pytest
from kirby_cost.builder import GearEconomy

from kirby_combat.ending import EndMode, FightTerms, StopKind, state_terms
from kirby_combat.template import RAW_HEROIC
from kirby_combat.weapons import real_attack_sources, real_weapon_sources
from tests.conftest_grips import OAF, gun, gunman, session_of
from kirby_cost.engine.damage import Doubling

REAL = {"xmlid": "REALWEAPON", "option_id": "", "base_cost": -0.25}
SIX = {"xmlid": "CHARGES", "option_id": "SIX", "base_cost": -0.75}


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _pistol():
    g = gun("g", "Colt")
    g["modifiers"] = [OAF, REAL, SIX]
    return g


def _sword():
    return {"id": "sw", "xmlid": "HKA", "name": "Sabre", "levels": 1,
            "modifiers": [OAF, REAL]}


def _fight(*powers):
    terms = FightTerms(stop=StopKind.LAST_SIDE_STANDING, end_mode=EndMode.AUTO_STOP,
                       gear=GearEconomy.POINTS, real_objects=True, doubling=Doubling.STRENGTH)
    return state_terms(session_of(gunman("a1", *powers), template=RAW_HEROIC), terms)


def test_a_real_gun_with_charges_is_charged():
    man = gunman("a1", _pistol())
    (one,) = real_weapon_sources(man)
    assert one.charged is True
    assert one.source.money is False
    assert one.source.name == "Colt"


def test_a_real_blade_has_no_charges():
    man = gunman("a1", _sword())
    (one,) = real_weapon_sources(man)
    assert one.charged is False
    assert one.source.name == "Sabre"


def test_a_slot_names_its_multipower():
    slot = {"id": "S", "xmlid": "RKA", "name": "Slug", "levels": 2, "input": "PD",
            "parent": "MP", "modifiers": [REAL]}
    mp = {"id": "MP", "xmlid": "MULTIPOWER", "name": "Rifle", "base_cost": 60.0,
          "modifiers": [SIX]}
    man = gunman("a1", mp, slot)
    (one,) = real_weapon_sources(man)
    frame = man.hero.powers[0]
    assert one.source.source_id == str(frame.id)
    assert one.source.name == "Rifle"
    assert one.charged is True


def test_needs_no_fight():
    man = gunman("a1", _pistol(), _sword())
    assert [x.source.name for x in real_weapon_sources(man)] == ["Colt", "Sabre"]


def test_real_attack_sources_agrees():
    s = _fight(_pistol(), _sword())
    man = s.combatants["a1"]
    assert [x.source for x in real_weapon_sources(man)] == [
        x for x in real_attack_sources(s, man) if not x.money]
    assert len(real_weapon_sources(man)) == 2
