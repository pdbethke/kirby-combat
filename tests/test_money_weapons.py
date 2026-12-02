"""A weapon knows whether it is money gear.

RULING (money-gear spec, 2026-12-02): what a build lists under Equipment is
money gear, what it lists under Powers is points gear. `accessible_foci`
walks both, and each `Weapon` records which it came from.
"""
from __future__ import annotations

from kirby_combat.hero_view import HeroCombatant
from kirby_combat.weapons import accessible_foci, money_weapons

from tests.corpus import require_template

OAF = {"xmlid": "FOCUS", "option_id": "OAF", "base_cost": -1.0}
_CHARS = [{"xmlid": x, "levels": 0} for x in (
    "STR", "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED", "REC", "OCV", "DCV")]


def _arm(id_, xmlid, name):
    return {"id": id_, "xmlid": xmlid, "name": name, "levels": 2,
            "input": "PD", "modifiers": [OAF]}


def _man(*, powers, equipment):
    from kirby_cost.io.build_json import build_from_json

    require_template()
    return HeroCombatant.from_build(build_from_json({
        "name": "m", "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0, "characteristics": _CHARS,
        "powers": powers, "skills": [], "perks": [], "talents": [],
        "martial_arts": [], "disadvantages": [], "equipment": equipment,
    }), id="m")


def test_equipment_focus_is_money_and_powers_focus_is_not():
    man = _man(powers=[_arm("990201", "ENERGYBLAST", "Ray")],
               equipment=[_arm("990202", "RKA", "Pistol")])
    by_name = {w.name: w for w in accessible_foci(man)}
    assert by_name["Pistol"].money is True
    assert by_name["Ray"].money is False
    assert [w.name for w in money_weapons(man)] == ["Pistol"]


def test_man_with_only_points_gear_has_no_money_weapons():
    man = _man(powers=[_arm("990201", "ENERGYBLAST", "Ray")], equipment=[])
    assert money_weapons(man) == []


def test_money_is_stable_so_equal_weapons_compare_equal():
    man = _man(powers=[], equipment=[_arm("990202", "RKA", "Pistol")])
    assert accessible_foci(man) == accessible_foci(man)
