"""A speedster runs at his Running TOTAL, powers included.

6E buys more Running as a Movement Power (6E1 p.277: the Running power adds
meters to the character's Running), and HD records whether a purchase counts
toward the characteristic's total (AFFECTS_PRIMARY / AFFECTS_TOTAL). The
stat block already reads that through the cost engine's activation wheel
(`characteristic_state`); movement read the bare characteristic instead, so
a speedster with +20m Running power moved at his 12m base (found building
The Specialist, 2026-11-30).

A purchase HD keeps out of the total is situational and stays out, as it
does for STR (`kirby_cost.model.activation._affects_the_characteristic`).
"""
from __future__ import annotations

from kirby_combat.hero_view import HeroCombatant

from tests.corpus import require_authored_doc


def _with_power(xmlid: str, levels: int, *, in_total: bool) -> tuple[float, float]:
    """(bare, with the power) combat meters for ``xmlid``'s mode."""
    from kirby_cost.io.build_json import build_from_json

    doc = require_authored_doc("Bokor")
    mode = xmlid.lower()
    bare = {m.mode: m.combat_m for m in
            HeroCombatant.from_build(build_from_json(doc)).movement_view()}[mode]
    doc = dict(doc)
    doc["powers"] = list(doc.get("powers") or []) + [{
        "id": "990001", "xmlid": xmlid, "levels": levels, "name": "Test Speed",
        "affects_primary": in_total, "affects_total": in_total,
    }]
    hero = HeroCombatant.from_build(build_from_json(doc))
    return bare, {m.mode: m.combat_m for m in hero.movement_view()}[mode]


def test_a_running_power_adds_its_meters():
    bare, fast = _with_power("RUNNING", 20, in_total=True)
    assert fast == bare + 20


def test_a_leaping_power_adds_its_meters():
    bare, far = _with_power("LEAPING", 10, in_total=True)
    assert far == bare + 10


def test_a_power_kept_out_of_the_total_stays_out():
    bare, same = _with_power("RUNNING", 20, in_total=False)
    assert same == bare
