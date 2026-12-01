"""Armor carried as Equipment protects the man wearing it.

A character's carried gear lives in ``hero.equipment``. Attacks have walked
that list since 2026-09-07 (`HeroCombatant.attacks`), but the defence totals
walked ``hero.powers`` alone, so a bodysuit bought as Equipment gave its
wearer rPD 0 in a fight while his sheet showed it (found rebuilding The
Specialist with his gear as Equipment, 2026-12-01). Resistant Protection is
the same purchase wherever it is listed (6E1 p.300; 6E2 p.105: defenses bought
as Powers add to natural PD/ED), and HD records the PD/ED split on the
element itself (PDLEVELS/EDLEVELS).
"""
from __future__ import annotations

from kirby_combat.hero_view import HeroCombatant

from tests.corpus import require_authored_doc

_BODYSUIT = {
    "id": "990101", "xmlid": "FORCEFIELD", "levels": 14,
    "name": "Test Bodysuit", "alias": "Resistant Protection",
    "affects_primary": False, "affects_total": True,
    "pd_levels": 8, "ed_levels": 6,
    "modifiers": [{"xmlid": "FOCUS", "option_id": "OIF", "base_cost": -0.5}],
}


def _combatant(*, equipment: list) -> HeroCombatant:
    from kirby_cost.io.build_json import build_from_json

    doc = dict(require_authored_doc("Bokor"))
    doc["equipment"] = list(doc.get("equipment") or []) + equipment
    return HeroCombatant.from_build(build_from_json(doc))


def test_armor_worn_as_equipment_adds_its_resistant_defense():
    bare = _combatant(equipment=[]).combat_stats()
    worn = _combatant(equipment=[_BODYSUIT]).combat_stats()
    assert (worn.rpd - bare.rpd, worn.red - bare.red) == (8, 6)
    assert (worn.pd - bare.pd, worn.ed - bare.ed) == (8, 6)


def test_armor_inside_an_equipment_list_counts_too():
    """HD files carried gear in Lists; a purchase inside one is still worn."""
    gear_list = {"id": "990100", "xmlid": "LIST", "name": "Gear"}
    inside = dict(_BODYSUIT, parent="990100")
    bare = _combatant(equipment=[]).combat_stats()
    worn = _combatant(equipment=[gear_list, inside]).combat_stats()
    assert worn.rpd - bare.rpd == 8
