"""The Attack Roll at an object: a wall, a door, a crate (6E2 p.172).

6E2 p.172: how easy an object is to hit depends on its size. A human-sized
inanimate object typically has DCV 3; for a larger or smaller one the Target
Size modifiers (6E2 p.51) are applied to the attacker's OCV, which in effect
changes the object's DCV. The size is the object's own: kirby-world's
`Construct.target_size`, derived from its geometry by kirby-terrain
(`target_size_from_extent`, the band of its largest dimension).

Until 0.45.0 both object doors (`loop/resolvers._resolve_attack_construct`
and `_rapid_fire_at_construct`) hit automatically, the divergence
`resolution/object_damage.py` documented. This is the roll they now make,
and the one place it is made.

WHAT IS FOLDED, and from where:
* the attacker's own conditions, the SAME ones a shot at a man folds
  (`recording.attacker_deltas`: his CV modifiers, an Impaired arm, a Brace
  against the Range Modifier (6E2 p.62; ruling F1), STR Minimum, Weapon
  Familiarity, hands);
* the Range Modifier (6E2 p.40), measured to the object's nearest point;
* the object's size (6E2 p.51 via p.172), to the attacker's OCV;
* the cover something ELSE gives the object against this shooter (6E2
  p.45), as the Behind Cover OCV penalty.

RULINGS (2026-12-06, object-size task; recorded in the CHANGELOG):
* The size modifier goes on the attacker's OCV and the DCV stays 3, which
  is the book's own wording on p.172; p.51 lets a GM treat it as a DCV
  change instead, and the target number is the same either way.
* Range is to the object's NEAREST point, not its middle: a man at one end
  of a thirty-metre wall shoots the end he stands at. Cost if wrong: a long
  object is a little easier to reach than measuring to its middle allows.
* Cover at an object is the Behind Cover OCV penalty (6E2 p.45) even in a
  Hit Location fight: the Hit Location form of p.45 works by rolling a
  location the cover hides, and an object has no Hit Locations.
* The per-opponent sense row (6E2 p.9) is not asked: the engine perceives
  combatants, not objects. A blind man shoots a wall at his sighted OCV.
  Known limit.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from kirby_terrain import TargetSize
    from kirby_world import Construct

    from kirby_combat.models import ToHitResult
    from kirby_combat.session.combat_session import CombatSession
    from kirby_combat.template import CombatTemplate

#: 6E2 p.172: a human-sized inanimate object typically has DCV 3.
OBJECT_DCV = 3


@dataclass(frozen=True)
class ObjectTarget:
    """What an object Attack Roll is made against: the object's DCV (6E2
    p.172). The stand-in `resolve_to_hit` reads, as `area_attack` reads a
    target point (6E2 p.42)."""

    id: str
    dcv: int


@dataclass(frozen=True)
class ObjectRoll:
    """One Attack Roll at an object, and what went into it. `record()` is
    the shape written on the row."""

    to_hit: ToHitResult
    size: TargetSize
    distance_m: float | None
    cover_level: int
    cover_ocv: int
    dice: list[int]

    @property
    def hit(self) -> bool:
        return self.to_hit.hit

    def record(self) -> dict:
        return {
            "hit": self.to_hit.hit,
            "to_hit_dice": list(self.dice),
            "effective_ocv": self.to_hit.effective_ocv,
            "target_dcv": self.to_hit.effective_dcv,
            "margin": self.to_hit.margin,
            "range_penalty": self.to_hit.range_penalty,
            "distance_m": self.distance_m,
            "target_size": self.size.name,
            "size_ocv": self.size.ocv_modifier,
            "cover_level": self.cover_level,
            "cover_ocv": self.cover_ocv,
        }


def _band(construct: Construct) -> tuple[float, float]:
    """The heights the object occupies: from its foot to its top."""
    lo, hi = construct.elevation_range_m
    if construct.segment is not None:
        a, b = construct.segment
        foot = min(a.z, b.z)
        return foot, max(foot + construct.height_m, hi)
    return lo, max(hi, lo + construct.height_m)


def _nearest_xy(construct: Construct, x: float, y: float) -> tuple[float, float]:
    from kirby_world.geometry import point_in_polygon_xy

    def on_segment(a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length_sq = dx * dx + dy * dy
        t = 0.0 if length_sq == 0 else max(
            0.0, min(1.0, ((x - a[0]) * dx + (y - a[1]) * dy) / length_sq))
        return a[0] + t * dx, a[1] + t * dy

    if construct.segment is not None:
        a, b = construct.segment
        return on_segment((a.x, a.y), (b.x, b.y))
    poly = construct.polygon_xy
    if not poly:
        raise ValueError(
            f"construct {construct.obj_id!r} has neither a segment nor a "
            "polygon: there is nothing to aim at")
    if point_in_polygon_xy((x, y), poly):
        return x, y
    n = len(poly)
    candidates = [on_segment(poly[i], poly[(i + 1) % n]) for i in range(n)]
    return min(candidates, key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)


def aim_point(construct: Construct, shooter) -> Any:
    """The object's point nearest the shooter (RULING above), at his own
    height clamped to the heights it occupies."""
    from kirby_world.scene import Position

    x, y = _nearest_xy(construct, shooter.x, shooter.y)
    lo, hi = _band(construct)
    return Position(x, y, min(max(shooter.z, lo), hi))


def _without(scene, construct: Construct):
    """The scene with this object taken out, so it is not its own cover: the
    construct itself, its faces (`part_of`) and its footprint."""
    obj = construct.obj_id
    walls = [w for w in scene.walls
             if w.id != obj and getattr(w, "part_of", None) != obj]
    furnishings = [f for f in (getattr(scene, "furnishings", None) or [])
                   if f.id != obj]
    return replace(scene, walls=walls, furnishings=furnishings)


def _cover(session: CombatSession, attacker_id: str, shooter, point,
           construct: Construct) -> tuple[int, int]:
    """Cover the object has from this shooter (6E2 p.45) and its OCV."""
    from kirby_world.cover import compute_cover_level

    from kirby_combat.actions.recording import cover_ocv_for_level
    from kirby_combat.bodies import with_bodies

    scene = with_bodies(session, excluding=(attacker_id,))
    level = compute_cover_level(
        shooter_pos=shooter, target_pos=point,
        target_is_prone_or_diving=False, scene=_without(scene, construct),
    )
    return level, cover_ocv_for_level(level)


def object_attack_roll(
    session: CombatSession, attacker_id: str, power, construct: Construct,
    template: CombatTemplate, *, to_hit_dice: list[int], ocv_modifier: int,
    shots_fired: int,
) -> ObjectRoll:
    """The Attack Roll at ``construct`` (6E2 p.172), on dice already rolled.

    ``ocv_modifier`` is the maneuver's own (a Rapid Fire shot's ladder
    step, 6E2 p.73), 0 for a single shot. ``to_hit_dice`` are three d6 the
    caller rolled on the fight's seeded roller and records.
    """
    from kirby_combat.actions.recording import attacker_deltas
    from kirby_combat.models import AttackInput, DiceValues
    from kirby_combat.resolution.to_hit import resolve_to_hit
    from kirby_combat.sense_penalties import HTH, RANGED

    attacker = session.combatants[attacker_id]
    size = construct.target_size
    positions = (getattr(session.scene, "combatant_positions", None) or {}
                 if session.scene is not None else {})
    shooter = positions.get(attacker_id)
    distance_m = None
    cover_level = cover_ocv = 0
    if shooter is not None:
        from kirby_world.geometry import distance_3d

        point = aim_point(construct, shooter)
        distance_m = distance_3d(shooter, point)
        cover_level, cover_ocv = _cover(session, attacker_id, shooter, point,
                                        construct)
    attack = AttackInput(
        attacker=attacker, target=ObjectTarget(id=construct.obj_id,
                                               dcv=OBJECT_DCV),
        power=power, distance_m=distance_m, aim=None,
        dice=DiceValues(to_hit=list(to_hit_dice)), shots_fired=shots_fired,
    )
    ocv_delta, _dc = attacker_deltas(
        session, attacker_id, attack, against=None,
        combat_type=RANGED if power.is_ranged else HTH)
    attack = replace(attack, ocv_modifier=(ocv_modifier + ocv_delta
                                           + size.ocv_modifier + cover_ocv))
    return ObjectRoll(
        to_hit=resolve_to_hit(attack, template), size=size,
        distance_m=distance_m, cover_level=cover_level, cover_ocv=cover_ocv,
        dice=list(to_hit_dice),
    )


__all__ = ["OBJECT_DCV", "ObjectRoll", "ObjectTarget", "aim_point",
           "object_attack_roll"]
