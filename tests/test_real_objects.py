"""`FightTerms.real_objects` and the real-object predicate (realistic
ammunition, Task 1). A money weapon in a money fight, or a points power bought
Real Weapon (6E2 p.200), is a real object in a fight that asks for it."""
from __future__ import annotations

from dataclasses import replace

import pytest
from kirby_cost.builder import GearEconomy

from kirby_combat.ammunition import is_real_weapon, real_object
from kirby_combat.ending import (
    EndMode, FightTerms, FightTermsMissing, StopKind, real_objects_on,
    state_terms,
)
from kirby_combat.serialization.from_dict import from_dict
from kirby_combat.serialization.to_dict import to_dict
from kirby_combat.session.events import FightTermsStated
from kirby_combat.template import RAW_HEROIC
from kirby_combat.weapons import accessible_foci
from tests.conftest_grips import OAF, gun, gunman, session_of

REAL = {"xmlid": "REALWEAPON", "option_id": "", "base_cost": -0.25}


def _terms(gear=GearEconomy.POINTS, real=True):
    return FightTerms(stop=StopKind.LAST_SIDE_STANDING,
                      end_mode=EndMode.AUTO_STOP, gear=gear, real_objects=real)


def _fight(power, *, gear=GearEconomy.POINTS, real=True):
    from tests.corpus import require_template
    require_template()
    man = gunman("a1", power)
    session = state_terms(session_of(man, template=RAW_HEROIC),
                          _terms(gear, real))
    return session, accessible_foci(session.combatants["a1"])[0]


def test_terms_state_real_objects():
    from tests.corpus import require_template
    require_template()
    session = state_terms(session_of(gunman("a1", gun("g", "Colt")),
                                     template=RAW_HEROIC), _terms(real=True))
    assert real_objects_on(session) is True


def test_terms_without_real_objects_is_refused():
    with pytest.raises(TypeError):
        FightTerms(stop=StopKind.LAST_SIDE_STANDING,  # type: ignore[call-arg]
                   end_mode=EndMode.AUTO_STOP, gear=GearEconomy.POINTS)


def test_no_terms_raises():
    from tests.corpus import require_template
    require_template()
    session = session_of(gunman("a1", gun("g", "Colt")), template=RAW_HEROIC)
    with pytest.raises(FightTermsMissing):
        real_objects_on(session)


def test_old_terms_read_as_no_real_objects():
    session, _ = _fight(gun("g", "Colt"), real=True)
    event = next(e for e in session.event_log if e.kind == "FightTermsStated")
    row = to_dict(event)
    del row["real_objects"]
    row["__format__"] = 2
    old = from_dict(row)
    assert old.real_objects is None
    stored = replace(session, event_log=[
        old if e.kind == "FightTermsStated" else e for e in session.event_log])
    assert real_objects_on(stored) is False
    assert FightTermsStated.FORMAT == 3


def _real_gun():
    g = gun("g", "Colt")
    g["modifiers"] = [OAF, REAL]
    return g


def test_points_real_weapon_is_a_real_object():
    session, weapon = _fight(_real_gun(), real=True)
    assert real_object(session, weapon) is True
    session, weapon = _fight(_real_gun(), real=False)
    assert real_object(session, weapon) is False


def test_points_power_without_real_weapon_is_not():
    for real in (True, False):
        session, weapon = _fight(gun("g", "Colt"), real=real)
        assert real_object(session, weapon) is False
        assert is_real_weapon(
            session.combatants["a1"].hero.powers[0]) is False


def _replace_terms(session, real):
    fresh = replace(session, event_log=[
        e for e in session.event_log if e.kind != "FightTermsStated"])
    return state_terms(fresh, _terms(GearEconomy.MONEY, real))


def _replace_terms(session, real):
    fresh = replace(session, event_log=[
        e for e in session.event_log if e.kind != "FightTermsStated"])
    return state_terms(fresh, _terms(GearEconomy.MONEY, real))


def test_money_weapon_in_money_fight_is():
    from tests.corpus import require_template
    require_template()
    from kirby_cost.io.build_json import build_from_json
    from tests.conftest_grips import _CHARS
    from kirby_combat.hero_view import HeroCombatant
    g = gun("g", "Colt")
    hero = build_from_json({
        "name": "a1", "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0, "characteristics": _CHARS,
        "powers": [], "skills": [], "perks": [], "talents": [],
        "martial_arts": [], "disadvantages": [], "equipment": [g]})
    man = replace(HeroCombatant.from_build(hero, id="a1"),
                  side=gunman("a1", g).side)
    session = state_terms(session_of(man, template=RAW_HEROIC),
                          _terms(GearEconomy.MONEY, True))
    weapon = accessible_foci(session.combatants["a1"])[0]
    assert weapon.money is True
    assert real_object(session, weapon) is True
    assert real_object(_replace_terms(session, False), weapon) is False


def test_real_weapon_on_an_enclosing_purchase_counts():
    """Real Weapon on the Multipower reserve covers its slot (find_modifier
    walks up), so a slot that is the gun is a Real Weapon."""
    mp = {"id": "MP", "xmlid": "MULTIPOWER", "name": "Kit", "base_cost": 30.0,
          "modifiers": [OAF, REAL]}
    slot = {"id": "S1", "xmlid": "RKA", "name": "Pistol", "levels": 1,
            "parent": "MP"}
    from tests.corpus import require_template
    require_template()
    man = gunman("a1", mp, slot)
    session = state_terms(session_of(man, template=RAW_HEROIC), _terms(real=True))
    from kirby_combat.parts import parts_of
    (reserve,) = [p for p in session.combatants["a1"].hero.powers
                  if p.xmlid == "MULTIPOWER"]
    (slot_purchase,) = [p for p in parts_of(reserve) if p.xmlid == "RKA"]
    assert is_real_weapon(slot_purchase) is True
