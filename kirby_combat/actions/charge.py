"""A charge: the run-up of a Move By, a Move Through or an FMove maneuver.

THE ONE COPY of how a charge gets there and how fast he is going when it does.
The menu offers a charge, and quotes its dice, from the same `plan_charge` the
resolvers carry out.

It replaces three readings of RUNNING: the offer's gate, its quoted dice and
the resolvers' velocity. A man with 60m of Flight charged at his Running, and
every charge hit at his full rate however short the run-up.

THE RULES
* Any movement but Teleportation (6E2 p.70), so each of `CHARGE_MODES` he has
  is a charge of its own.
* 5m of velocity for each metre moved, up to his Combat Movement (6E2 p.25).
  6E1 p.156's example: 40m of Flight and a target 4m away is 20m of velocity.
* A dive adds what gravity gives him: 40m of Flight straight down is 80m of
  velocity (6E2 p.25).
* He must be able to move at least 2m (6E2 p.70): that is how much movement he
  has, not his run-up. From beside his target he charges, at next to nothing.

RULINGS, labelled
* The run-up is measured to where the target stands, as the book's example
  measures it, and not to the metre short of him where the mover is left.
* A charge is one straight line. A route over a wall turns, which Turn Mode
  (6E2 p.28) limits and the engine does not model yet, so it is no charge.
* Climbing shortens how far he gets, and the book gives no lower velocity for
  it, so none is taken off.
* Tunneling is not offered: the book's list of forbidden movements does not
  name it, but it has no path through a real wall here to charge along.
* With no map there is no run-up to measure: the charge is at his full rate.
* The target's own velocity (6E2 p.71) is not counted: the engine carries no
  velocity from one Phase to the next.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterable

if TYPE_CHECKING:
    from kirby_combat.models import MovementCapability

#: The movements a charge can be made by, in the order they are offered.
CHARGE_MODES = ("running", "flight", "swimming", "leaping")
#: 6E2 p.25.
VELOCITY_PER_METRE = 5.0
#: 6E2 p.70.
LEAST_MOVE_M = 2.0
#: Tolerance on "within reach" after a clamped move, in metres.
_REACH_EPS = 1e-6


class CannotCharge(ValueError):
    """The charge cannot be made or cannot end in contact; the message says why."""


@dataclass(frozen=True)
class Charge:
    """A charge that ends in contact. ``contact`` is the point he makes for,
    None when there is no map; ``metres_left`` is what a Move By has left to
    carry on with."""

    mode: str
    velocity_m: float
    contact: object | None
    metres_left: float


def _capacity(actor, movement: Iterable["MovementCapability"] | None, mode: str) -> float:
    """His Combat Movement by ``mode`` in ``movement``. A caller that states no
    movement gets the menu it always has: on foot (`enumerate_actions`)."""
    if movement is None:
        return float(actor.hero.characteristic_value("RUNNING") or 0) if mode == "running" else 0.0
    return max((float(c.combat_m) for c in movement if c.mode == mode), default=0.0)


def plan_charge(scene, actor, target_id: str, *, mode: str, combat_m: float,
                reach_m: float) -> Charge:
    """The charge ``actor`` makes at ``target_id`` by ``mode``, of which he has
    ``combat_m``, striking at ``reach_m``; raises `CannotCharge` when there is
    none."""
    from kirby_combat.reach import movement_reach
    from kirby_combat.actions.reach import within_reach
    from kirby_combat.loop.resolvers import _stop_at_reach
    from kirby_world.geometry import distance_3d

    if mode not in CHARGE_MODES:
        raise CannotCharge(f"nobody charges by {mode} (6E2 p.70)")
    if combat_m < LEAST_MOVE_M:
        raise CannotCharge(f"{combat_m:g}m of {mode} is under the 2m a charge needs (6E2 p.70)")
    positions = (getattr(scene, "combatant_positions", None) or {}) if scene is not None else {}
    here, there = positions.get(actor.id), positions.get(target_id)
    if here is None or there is None:
        return Charge(mode=mode, velocity_m=combat_m, contact=None, metres_left=0.0)
    run_up = distance_3d(here, there)
    contact = _stop_at_reach(here, there, reach_m)
    out = movement_reach(mode, here, contact, combat_m, scene, combatant_id=actor.id)
    # A map with no ground drawn reports a fall of no height, which is none.
    falls = out.fall is not None and out.fall.fall_distance_m > 0.0
    if not out.reachable or falls or not within_reach(
            distance_3d(out.landing, there), reach_m + _REACH_EPS).in_reach:
        raise CannotCharge("the charge cannot end in contact from here")
    if out.via:
        raise CannotCharge("there is no straight line to charge along")
    dive = max(0.0, distance_3d(here, out.landing) - out.metres_used)
    return Charge(
        mode=mode, contact=contact,
        velocity_m=min(VELOCITY_PER_METRE * run_up, combat_m) + dive,
        metres_left=max(0.0, combat_m - out.metres_used),
    )


def charges_at(scene, actor, target_id: str, *, movement, reach_m: float) -> list[Charge]:
    """Every charge he can make at ``target_id`` now, one per movement in
    ``movement`` (what the menu may offer: `enumerate_actions`' own list)."""
    out = []
    for mode in CHARGE_MODES:
        combat_m = _capacity(actor, movement, mode)
        if combat_m <= 0.0:
            continue
        try:
            out.append(plan_charge(scene, actor, target_id, mode=mode,
                                   combat_m=combat_m, reach_m=reach_m))
        except CannotCharge:
            continue
    return out


def carry_on(session, actor_id: str, charge: Charge, there, *, template, roller):
    """THE FOLLOW-THROUGH: on in the line of the charge with the metres left
    (6E2 p.70), after a Move By or a Move Through that missed."""
    import math

    from kirby_combat.actions.movement.knockback_movement import _beyond, _just_inside
    from kirby_combat.placement import move_toward
    from kirby_world.movement_legality import first_solid
    from kirby_world.occupancy import position_of
    from kirby_world.scene import Position

    if charge.contact is None or charge.metres_left <= 0.0:
        return session
    here = position_of(session.scene, actor_id)
    dx, dy = there.x - here.x, there.y - here.y
    level = math.hypot(dx, dy)
    if level == 0.0:
        return session      # straight up or down onto him: nowhere past him to go
    k = charge.metres_left / level
    end = Position(here.x + dx * k, here.y + dy * k, there.z)
    # RULING: he pulls up at the edge of the map and at whatever solid thing
    # is in his way; he may decelerate if he wishes (6E2 p.70), and a straight
    # line does not climb over a wall.
    if _beyond(session.scene.bounds, end):
        inside = _just_inside(session.scene.bounds, here, end)
        end = Position(inside.x, inside.y, end.z)
    if charge.mode == "flight":
        end = first_solid(here, end, session.scene) or end
    session, _ = move_toward(
        session, actor_id, end,
        mode=charge.mode, distance_m=charge.metres_left, template=template, roller=roller)
    return session
