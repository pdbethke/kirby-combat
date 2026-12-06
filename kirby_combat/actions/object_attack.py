"""The Attack Roll at an object: a wall, a door, a crate (6E2 p.172).

6E2 p.172: how easy an object is to hit depends on its size. A human-sized
inanimate object typically has DCV 3; for a larger or smaller one the Target
Size modifiers (6E2 p.51) are applied to the attacker's OCV, which in effect
changes the object's DCV. The size is the object's own: kirby-world's
`Construct.target_size`, measured from its geometry by kirby-terrain
(`largest_extent_m`, `target_size_from_extent`; the scale is RULING F13's,
the one 6E2 p.189's Vehicle Size Table uses).

Until 0.45.0 both object doors (`loop/resolvers._resolve_attack_construct`
and `_multiple_attack_at_construct`) hit automatically. This is the roll
they now make, and the one place it is made; `object_sequence` is the
sequence both doors run (one attack, or a Multiple Attack at the object).

WHAT IS FOLDED, and from where:
* the attacker's own conditions, the SAME ones a shot at a man folds
  (`recording.attacker_deltas`: his CV modifiers, an Impaired arm, a Brace
  against the Range Modifier (6E2 p.62; ruling F1), STR Minimum, Weapon
  Familiarity, hands);
* 6E2 p.9: an attacker none of whose Targeting Senses reaches the object
  (Flashed in them, `sense_penalties._targeting_senses_blocked`) takes the
  unmitigated row, 1/2 OCV hand-to-hand and 0 OCV at Range, as he would at
  a man (review I3);
* a Grab he is in (Western Hero p.104): 1/2 OCV against anything but the
  man in the hold, as at the person door (review M3), applied to the OCV
  the rest left him (so Flashed and held is 0, not below it; review N5);
* the Range Modifier (6E2 p.40), measured to the object's nearest point;
* the object's size (6E2 p.51 via p.172), to the attacker's OCV;
* the cover something ELSE gives the object against this shooter (6E2
  p.45), as the Behind Cover OCV penalty.

RULINGS (2026-12-06, object-size task; recorded in the CHANGELOG):
* The size modifier goes on the attacker's OCV and the DCV stays 3, which
  is the book's own wording on p.172; p.51 lets a GM treat it as a DCV
  change instead, and the target number is the same either way.
* Range is to the object's NEAREST point (`aim_point`), not its middle, and
  the menu's reach gate measures the same point (review M4). Cost if wrong:
  a long object is a little easier to reach than measuring to its middle
  allows.
* Cover at an object is the Behind Cover OCV penalty (6E2 p.45) even in a
  Hit Location fight: the Hit Location form of p.45 works by rolling a
  location the cover hides, and an object has no Hit Locations.
* 6E2 p.9 at an object takes only the Flash half: a Darkness field on the
  ray to the object, or a wall hiding it whole, is not asked (the engine's
  Darkness test is between two combatants). Known limit. No Nontargeting
  PER Roll mitigates it (none is made at an object).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from kirby_terrain import TargetSize
    from kirby_world import Construct

    from kirby_combat.models import ToHitResult
    from kirby_combat.resolution.object_damage import ConstructDamageResult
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
    cannot_target: bool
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
            "cannot_target": self.cannot_target,
        }


@dataclass(frozen=True)
class ObjectShot:
    """ONE RESULT TYPE for a shot at an object, hit or miss (review M7):
    its Attack Roll, and what the hit did (`damage`, None on a miss). The
    single-attack door returns one; the Multiple Attack door a list, one per
    attack actually rolled."""

    roll: ObjectRoll
    damage: ConstructDamageResult | None

    @property
    def hit(self) -> bool:
        return self.roll.hit

    def record(self) -> dict:
        return {
            **self.roll.record(),
            "body_rolled": self.damage.body_rolled if self.damage else 0,
            "body_through": self.damage.body_through if self.damage else 0,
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
    height clamped to the heights it occupies. THE ONE answer to "where is
    the object from here": the roll's range and cover, and the menu's reach
    gate (`enumeration`), all read it."""
    from kirby_world.scene import Position

    x, y = _nearest_xy(construct, shooter.x, shooter.y)
    lo, hi = _band(construct)
    return Position(x, y, min(max(shooter.z, lo), hi))


def _without(scene, construct: Construct):
    """The scene with this object taken out, so it is not its own cover: the
    construct itself, its faces (`part_of`) and its footprint."""
    obj = construct.obj_id
    walls = [w for w in scene.walls if w.id != obj and w.part_of != obj]
    furnishings = [f for f in scene.furnishings if f.id != obj]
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


def _shooter_position(session: CombatSession, attacker_id: str):
    """Where he stands. A shot at a thing in a place is made from somewhere
    in it; no scene, or no position for him, is refused by name rather than
    read as "no range, no cover" (review M5)."""
    scene = session.scene
    if scene is None:
        raise ValueError(
            f"{attacker_id} shot at an object in a fight with no scene: an "
            "object is a thing in a place")
    shooter = scene.combatant_positions.get(attacker_id)
    if shooter is None:
        raise ValueError(
            f"{attacker_id} has no position in scene {scene.id!r}, so the "
            "range and cover of his shot at an object cannot be measured")
    return shooter


def _sense_ocv_delta(session: CombatSession, attacker_id: str,
                     construct: Construct, combat_type: str,
                     grab_ocv_factor: float) -> tuple[int, bool]:
    """6E2 p.9 at an object (review I3): when none of his Targeting Senses
    reaches it, the unmitigated row's OCV factor (1/2 hand-to-hand, 0 at
    Range), applied as the person door applies it, last, to his modified
    OCV. `_targeting_senses_blocked` with an opponent that is no combatant
    asks his Flash alone."""
    from kirby_combat.cv_modifiers import apply_cv_factor, effective_ocv_for
    from kirby_combat.sense_penalties import (
        _SENSE_PENALTY_TABLE,
        _targeting_senses_blocked,
    )

    if not _targeting_senses_blocked(session, attacker_id, construct.obj_id):
        return 0, False
    factor = _SENSE_PENALTY_TABLE[(combat_type, False)]["ocv_factor"]
    from kirby_combat.actions.recording import halved_by_a_grab_delta

    ocv = effective_ocv_for(session, attacker_id, against=None,
                            combat_type=combat_type)
    # Measured after a Grab's 1/2, as `attacker_deltas` measures his own
    # (review N5): Flashed and held is 1/2 of 0, not 1/2 OCV minus OCV.
    return halved_by_a_grab_delta(apply_cv_factor(ocv, factor), ocv,
                                  grab_ocv_factor), True


def object_attack_roll(
    session: CombatSession, attacker_id: str, power, construct: Construct,
    template: CombatTemplate, *, to_hit_dice: list[int], ocv_modifier: int,
    shots_fired: int,
) -> ObjectRoll:
    """The Attack Roll at ``construct`` (6E2 p.172), on dice already rolled.

    ``ocv_modifier`` is the maneuver's own (a Multiple Attack's flat
    penalty, 6E2 p.75), 0 for a single attack. ``to_hit_dice`` are three d6
    the caller rolled on the fight's seeded roller and records.
    """
    from kirby_world.geometry import distance_3d

    from kirby_combat.actions.recording import attacker_deltas
    from kirby_combat.grappling import grab_cv, session_holds
    from kirby_combat.models import AttackInput, DiceValues
    from kirby_combat.resolution.to_hit import resolve_to_hit
    from kirby_combat.sense_penalties import HTH, RANGED

    attacker = session.combatants[attacker_id]
    size = construct.target_size
    shooter = _shooter_position(session, attacker_id)
    point = aim_point(construct, shooter)
    distance_m = distance_3d(shooter, point)
    cover_level, cover_ocv = _cover(session, attacker_id, shooter, point,
                                    construct)
    combat_type = RANGED if power.is_ranged else HTH
    attack = AttackInput(
        attacker=attacker, target=ObjectTarget(id=construct.obj_id,
                                               dcv=OBJECT_DCV),
        power=power, distance_m=distance_m, aim=None,
        dice=DiceValues(to_hit=list(to_hit_dice)), shots_fired=shots_fired,
        # Western Hero p.104: a man in a hold is 1/2 OCV against anything
        # but the man in it; an object is never that man.
        grab_ocv_factor=grab_cv(session_holds(session), attacker=attacker_id,
                                target=construct.obj_id).ocv_factor,
    )
    ocv_delta, _dc = attacker_deltas(
        session, attacker_id, attack, against=None, combat_type=combat_type)
    sense_delta, cannot_target = _sense_ocv_delta(
        session, attacker_id, construct, combat_type, attack.grab_ocv_factor)
    attack = replace(attack, ocv_modifier=(ocv_modifier + ocv_delta + sense_delta
                                           + size.ocv_modifier + cover_ocv))
    return ObjectRoll(
        to_hit=resolve_to_hit(attack, template), size=size,
        distance_m=distance_m, cover_level=cover_level, cover_ocv=cover_ocv,
        cannot_target=cannot_target, dice=list(to_hit_dice),
    )


@dataclass(frozen=True)
class ObjectSequence:
    """What a sequence of attacks at one object did: each attack rolled,
    in order, and how many automatically missed or were never made."""

    shots: list[ObjectShot]
    #: 6E2 p.75: after a miss, every remaining attack automatically misses.
    auto_missed: int
    #: 6E2 p.75: he may stop after any successful attack; he does once the
    #: object has fallen, since there is nothing left to hit (review M8).
    not_taken: int

    @property
    def body_dealt(self) -> int:
        return sum(s.damage.body_through for s in self.shots if s.damage)

    @property
    def destroyed(self) -> bool:
        return any(s.damage is not None and s.damage.destroyed for s in self.shots)


def object_sequence(
    session: CombatSession, attacker_id: str, power, construct: Construct,
    template: CombatTemplate, *, roller, attacks: int, ocv_modifier: int,
    damage_dice,
) -> ObjectSequence:
    """``attacks`` attacks at one object, in order (6E2 p.75): one for a
    single attack, several for a Multiple Attack, each at the sequence's
    flat ``ocv_modifier``.

    THE DICE, IN ORDER: each attack draws its three to-hit dice, then, on a
    hit, its damage dice (``damage_dice()`` gives the roll), before the
    next attack draws anything. The sequence STOPS DRAWING at a miss (6E2
    p.75: the rest automatically miss) and once the object has fallen (6E2
    p.75: he may stop after any successful attack; review M8). No dice are
    drawn for an attack that is not rolled.
    """
    from kirby_combat.models import DiceValues
    from kirby_combat.resolution.object_damage import apply_attack_to_construct

    shots: list[ObjectShot] = []
    current = construct
    auto_missed = not_taken = 0
    for n in range(attacks):
        roll = object_attack_roll(
            session, attacker_id, power, current, template,
            to_hit_dice=roller.roll_dice(3, 6), ocv_modifier=ocv_modifier,
            shots_fired=1,
        )
        if not roll.hit:
            shots.append(ObjectShot(roll=roll, damage=None))
            auto_missed = attacks - n - 1
            break
        damage = apply_attack_to_construct(
            power, DiceValues(damage=damage_dice()), current, template)
        shots.append(ObjectShot(roll=roll, damage=damage))
        if damage.destroyed:
            not_taken = attacks - n - 1
            break
        current = replace(current, body=damage.body_after)
    return ObjectSequence(shots=shots, auto_missed=auto_missed,
                          not_taken=not_taken)


__all__ = ["OBJECT_DCV", "ObjectRoll", "ObjectSequence", "ObjectShot",
           "ObjectTarget", "aim_point", "object_attack_roll", "object_sequence"]
