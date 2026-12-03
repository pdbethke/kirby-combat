"""Reduced By Range (-1/4): an attack that thins with distance (6E1 p.390).

6E1 p.390: the attack does its full damage out to 8m and then loses 2 DC
for every doubling of the distance past that (9-16m -2, 17-32m -4, 33-64m
-6, and so on by the same step). The DCs come off before the dice are
rolled, the way Damage Negation's do (6E1 p.185; `damage_taken`), and
before Reduced Penetration splits what is left (6E1 p.390), so the two
together are the book's shotgun.

The distance is the one from the SHOOTER to the man the attack is
resolved against. RULING (controller, 2026-12-03): for an Area's victims
that is each victim's own distance from the shooter, not from the area's
centre (the Explosion falloff is a separate rule, measured from the centre).
"""
from __future__ import annotations

import math

#: 6E1 p.390: full damage out to this many metres.
FULL_DAMAGE_M = 8.0
#: 6E1 p.390: the DCs lost per doubling of the distance beyond it.
DC_PER_DOUBLING = 2


def reduced_by_range_dc_loss(distance_m: float) -> int:
    """DCs a Reduced By Range attack loses at ``distance_m`` (6E1 p.390)."""
    if distance_m <= FULL_DAMAGE_M:
        return 0
    return DC_PER_DOUBLING * math.ceil(math.log2(distance_m / FULL_DAMAGE_M))


def dc_loss_for(power, distance_m: float | None) -> int:
    """The DCs ``power`` loses to range at ``distance_m``: 0 unless it was
    bought with Reduced By Range. No default distance: a Reduced By Range
    power with none raises, naming what to pass."""
    if not power.reduced_by_range:
        return 0
    if distance_m is None:
        raise ValueError(
            f"{power.name!r} is Reduced By Range (6E1 p.390), which needs the "
            "distance from the shooter to the target: pass distance_m")
    return reduced_by_range_dc_loss(distance_m)
