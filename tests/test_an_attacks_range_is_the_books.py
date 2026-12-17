"""An attack's maximum Range is the book's (6E1 p.129), read off kirby-cost.

6E1 p.129: Standard Range is 10m times the Character Points of the BASE
power (Adders and Advantages not counted): a Blast 8d6 (40 points) reaches
400m, and with Armor Piercing still 400m. `hero_view._build_attack_power`
set it to the Active Points in metres (a tenth of the book, and growing with
Advantages), falling back to ``levels`` and 0.0. It now reads kirby-cost's
`range_value` (HD's getRangeValue, oracle-validated). 6E1 p.344: a Line Of
Sight power has no Range in metres and no Range Modifier, and needs line of
sight (`AttackPower.line_of_sight`). No Range (6E1 p.129) and the
Hand-To-Hand kinds are 0.

Hand-built Blasts, no book items.
"""
from __future__ import annotations

import pytest

from tests.corpus import require_template

_CHARS = ("STR", "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED",
          "REC", "OCV", "DCV")


def _blast(*mods: str):
    from kirby_cost.io.build_json import build_from_json

    from kirby_combat.hero_view import HeroCombatant

    require_template()
    hero = build_from_json({
        "name": "t", "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0,
        "characteristics": [{"xmlid": x, "levels": 0} for x in _CHARS],
        "powers": [{"id": "991101", "xmlid": "ENERGYBLAST", "name": "Zap",
                    "levels": 8, "input": "ED",
                    "modifiers": [{"xmlid": m} for m in mods]}],
        "skills": [], "perks": [], "talents": [], "martial_arts": [],
        "disadvantages": [], "equipment": []})
    (attack,) = HeroCombatant.from_build(hero, id="t").attacks
    return attack


@pytest.mark.parametrize("mods,metres", [
    ((), 400.0),                       # 10m x 40 base points
    (("ARMORPIERCING",), 400.0),       # an Advantage adds no Range
    (("NORANGE",), 0.0),
])
def test_standard_range_is_ten_metres_a_base_point(mods, metres):
    a = _blast(*mods)
    assert a.range_m == metres
    assert a.is_ranged is (metres > 0)
    assert a.line_of_sight is False


def test_a_line_of_sight_blast_has_no_metres_and_no_range_modifier():
    a = _blast("LOS")
    assert a.line_of_sight is True
    assert a.is_ranged is True
    assert a.no_range_modifier is True
    assert a.range_m == 0.0


def _hka(*mods: str):
    from kirby_cost.io.build_json import build_from_json

    from kirby_combat.hero_view import HeroCombatant

    require_template()
    hero = build_from_json({
        "name": "t", "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0,
        "characteristics": [{"xmlid": x, "levels": 0} for x in _CHARS],
        "powers": [{"id": "991102", "xmlid": "HKA", "name": "Claws",
                    "levels": 2, "modifiers": [{"xmlid": m} for m in mods]}],
        "skills": [], "perks": [], "talents": [], "martial_arts": [],
        "disadvantages": [], "equipment": []})
    (attack,) = HeroCombatant.from_build(hero, id="t").attacks
    return attack


@pytest.mark.parametrize("mods,metres,ranged,los", [
    ((), 0.0, False, False),                  # plain HTH: no range
    (("RANGED",), 300.0, True, False),        # 10m x 30 base points
    (("RANGED", "LOS"), 0.0, True, True),
])
def test_a_hand_to_hand_kind_bought_ranged_reaches_as_bought(mods, metres, ranged, los):
    """RULING F7 (controller, 2026-12-05; 6E1 p.130, p.344): an HKA
    bought Ranged or Line Of Sight reaches as the Advantage says; only the
    plain one stays at 0m. kirby-cost's `range_value` knows which."""
    a = _hka(*mods)
    assert (a.range_m, a.is_ranged, a.line_of_sight) == (metres, ranged, los)


def test_a_fault_inside_range_value_is_not_called_a_missing_range():
    """Fix round 1, M6: an AttributeError raised INSIDE the cost engine's
    property propagates as itself; only an object with no range_value at
    all is `RangeNotStated`."""
    from kirby_combat.hero_view import RangeNotStated, _build_attack_power

    zap = _blast()
    power = type("Broken", (), {
        "range_value": property(lambda self: self.no_such_field),
        "xmlid": "ENERGYBLAST", "name": "Broken", "levels": 8,
        "level_value": 1.0, "assigned_modifiers": [], "assigned_adders": [],
        "sub_powers": [], "active_cost": 40,
        "_advantages_where": lambda self, own, inherited: 0.0})()
    with pytest.raises(AttributeError, match="no_such_field"):
        _build_attack_power(power, str_for_augmentation=0, hero=None)
    bare = type("Bare", (), {
        "xmlid": "ENERGYBLAST", "name": "Bare", "levels": 8,
        "level_value": 1.0, "assigned_modifiers": [], "assigned_adders": [],
        "sub_powers": [], "active_cost": 40,
        "_advantages_where": lambda self, own, inherited: 0.0})()
    with pytest.raises(RangeNotStated, match="Bare"):
        _build_attack_power(bare, str_for_augmentation=0, hero=None)
    assert zap.range_m == 400.0
