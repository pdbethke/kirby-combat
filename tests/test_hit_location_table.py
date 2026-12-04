"""The Hit Location Table, 3d6 roll to location (6E2 p.111).

Pinned whole, roll by roll, because a wrong band is invisible in play: the
table read 14 as Vitals and 15 as Thigh until 2026-12-04.
"""
from __future__ import annotations

from kirby_combat.tables import HIT_LOCATION_ROLL, HIT_LOCATIONS


def test_the_roll_table_is_the_books():
    """6E2 p.111: 3-5 Head, 6 Hands, 7-8 Arms, 9 Shoulders, 10-11 Chest,
    12 Stomach, 13 Vitals, 14 Thighs, 15-16 Legs, 17-18 Feet."""
    assert HIT_LOCATION_ROLL == {
        3: "Head", 4: "Head", 5: "Head",
        6: "Hand",
        7: "Arm", 8: "Arm",
        9: "Shoulder",
        10: "Chest", 11: "Chest",
        12: "Stomach",
        13: "Vitals",
        14: "Thigh",
        15: "Leg", 16: "Leg",
        17: "Foot", 18: "Foot",
    }


def test_every_rolled_location_has_its_multipliers():
    assert set(HIT_LOCATION_ROLL.values()) <= set(HIT_LOCATIONS)


def test_the_names_kirby_arsenal_covers_are_table_locations():
    """kirby-arsenal's armor states its coverage by these names (RULING,
    Peter, 2026-12-03); `armor_coverage` refuses a statement naming anything
    the table does not (6E2 p.111). Stated literally here so the contract is
    pinned on this side: kirby-arsenal's own check skips where kirby-combat
    is not installed, and kirby-combat does not import kirby-arsenal."""
    from kirby_combat.armor_coverage import LOCATIONS

    arsenal_coverage = ("Chest", "Stomach", "Vitals")
    assert set(arsenal_coverage) <= set(HIT_LOCATION_ROLL.values())
    assert set(arsenal_coverage) <= LOCATIONS
    assert sorted(r for r, n in HIT_LOCATION_ROLL.items()
                  if n in arsenal_coverage) == [10, 11, 12, 13]
