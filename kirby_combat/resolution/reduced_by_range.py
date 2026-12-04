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


def range_is_known_for(power, distance_m: float | None) -> bool:
    """Whether ``power`` can be resolved at ``distance_m``: always for a
    power not bought with Reduced By Range; for one that is, only when the
    distance is known (6E1 p.390 thins it by the range, and there is no
    default range).

    THE ONE TEST, BOTH SIDES. `dc_loss_for` raises exactly when this is
    False, and `enumeration.enumerate_actions` withholds a Reduced By Range
    offer at a man whose distance the map cannot give on this same test, so
    nothing is offered that the resolution would refuse. Withholding (rather
    than refusing the fight) follows the engine's other rules that cannot be
    worked without the map: a Barrier, Darkness field or Image is offered
    only where the map has a place for it (`placing.has_a_place_near_an_enemy`),
    and a No Range Area only when the map puts the man inside it.
    """
    return not power.reduced_by_range or distance_m is not None


def dc_loss_for(power, distance_m: float | None) -> int:
    """The DCs ``power`` loses to range at ``distance_m``: 0 unless it was
    bought with Reduced By Range. No default distance: a Reduced By Range
    power with none raises, naming what to pass (`range_is_known_for`)."""
    if not range_is_known_for(power, distance_m):
        raise ValueError(
            f"{power.name!r} is Reduced By Range (6E1 p.390), which needs the "
            "distance from the shooter to the target: pass distance_m")
    if not power.reduced_by_range:
        return 0
    return reduced_by_range_dc_loss(distance_m)


class ReducedByRangeLingers(ValueError):
    """A Constant (6E1 p.129) or Damage Over Time (6E1 p.331) attack bought
    with Reduced By Range (6E1 p.390): not built. See
    `check_reduced_by_range`."""


def check_reduced_by_range(session) -> None:
    """Refuse, by name, a fight in which anyone carries a Reduced By Range
    attack that lingers (Constant, 6E1 p.129; Damage Over Time, 6E1 p.331).

    Its later doses (`lingering._dose`, a standing area's `dose`) come with
    no Attack Roll and no new range, so they have no distance to thin by
    (6E1 p.390) and would raise at the second dose, mid-fight. Which range
    a later dose thins by (the range at the landing, or the range now) is
    not settled; until it is, the fight is refused before it steps
    (`loop.run.check_fight_ready`), as a money rule it cannot read is. Any
    fight: Reduced By Range is the power's own construction.
    """
    from kirby_combat.lingering import mode_of

    for combatant in session.combatants.values():
        attacks = combatant.attacks
        attacks = attacks() if callable(attacks) else attacks
        for power in attacks or []:
            if getattr(power, "reduced_by_range", False) and mode_of(power) is not None:
                raise ReducedByRangeLingers(
                    f"{combatant.id!r}'s {power.name!r} "
                    f"({getattr(power, 'source_id', None)}) is "
                    f"{mode_of(power).value} and Reduced By Range "
                    "(6E1 p.390): its later doses have no range to thin by, "
                    "and that is not built. Remove one of the two from the "
                    "power before the fight.")
