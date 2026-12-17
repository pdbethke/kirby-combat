"""An Area Of Effect attack --- everyone in the area, from one Attack Roll.

6E1 p.319: an Area Of Effect power is aimed at a target point at the area's
center (DCV 3), with an Attack Roll taking every modifier that applies, the
Range Modifier included. And: an Area Of Effect power hits everyone in the
area, with damage rolled once and taken by each of them.

WHAT THE DELETED DRIVER DID, AND WHY THIS IS NOT A PORT OF IT. kirby-api's
`_resolve_multiple_attack(kind_label="attack_aoe")` hit EVERY LIVING ENEMY
in the fight, wherever they stood, with a separate Attack Roll each at a
cumulative -2 OCV (Multiple Attack's arithmetic), a separate damage roll
each, and none of its own side. Every one of those is the opposite of the
page: the area is a place, not a roster; one roll, not many; one damage
roll, not many; and the attacker's friends in it are hit too. What it got
right --- the template catching constructs, anchored on the hex of the man
the chooser named --- is kept.

THE ONE DOOR. This is reached from `recording.resolve_attack_in_session`,
the door every attack in the engine takes, so a move-and-strike, a Pushed
blast and a Haymaker with an Area power are area attacks too. Each victim's
damage goes back through that same door with the Attack Roll already made
(`AttackInput.fixed_to_hit`) and the use already paid for, so every victim
gets his own defenses, Hit Location, Stun and Knockback exactly as a man
shot on his own would.

RULINGS, labelled where they are made:
  * no map: the area holds the named target and nobody else, because
    nothing can be shown to stand beside him;
  * the miss direction (6E2 p.40's d6 diagram is a picture the text does
    not reproduce): 1 = long, past the target point, then 60 degrees
    clockwise per pip;
  * Selective hits the attacker's enemies --- "he can ignore 'friendlies'"
    --- and no constructs; Nonselective rolls against every character;
    neither attacks a construct. 6E1 p.324's further rolls are against each
    target's own DCV; an object has one since 0.45.0 (6E2 p.170,
    `actions/object_attack.object_attack_roll`), so this is now a choice not
    yet made rather than a missing rule (a known limit in the CHANGELOG).

THE PLAIN AREA'S CONSTRUCTS NEED NO ROLL OF THEIR OWN. 6E1 p.319: the one
Attack Roll is at the target point, and the power affects everyone in the
area; a wall or crate inside it takes the same damage roll
(`_damage_construct`). The object Attack Roll (6E2 p.170) is for a shot AT
an object, which this is not.
"""
from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Callable

from kirby_combat.power_modifiers import AreaShape, AreaSpec, AreaTargeting

if TYPE_CHECKING:
    from kirby_combat.models import AttackInput, AttackResult
    from kirby_combat.session.combat_session import CombatSession
    from kirby_combat.template import CombatTemplate


#: 6E2 p.40: a target point is DCV 3, or DCV 0 within 2m of the attacker.
TARGET_POINT_DCV = 3
ADJACENT_TARGET_POINT_DCV = 0
ADJACENT_M = 2.0
#: 6E2 p.40: a miss lands 2m off for each point it missed by, never more than half
#: the distance to the target point.
MISS_M_PER_POINT = 2.0
#: 6E1 p.320: "a 60 degree cone"; a Thin Cone a cone only 30 degrees wide.
CONE_HALF_ANGLE_RAD = math.radians(30)
THIN_CONE_HALF_ANGLE_RAD = math.radians(15)
#: 6E1 p.323: full effect at the target point and for 2m past it, then one Damage
#: Class less for each further 2m.
EXPLOSION_FULL_M = 2.0
EXPLOSION_STEP_M = 2.0


@dataclass(frozen=True)
class _TargetPoint:
    """The thing an Area's Attack Roll is made against: a point, DCV 3."""

    dcv: int
    id: str = "target-point"


@dataclass(frozen=True)
class AreaGeometry:
    """Where the area lies: its target point and the direction it opens."""

    point: tuple[float, float, float]
    #: Unit vector, attacker toward the target point, in xy. Cones and Lines
    #: open along it (6E1 p.320: a Cone with one corner on the attacker).
    axis: tuple[float, float]


def is_area_attack(power: Any) -> bool:
    return getattr(power, "area", None) is not None


def rolled_against_the_point(power: Any) -> bool:
    """An area rolled at its target point (DCV 3, 6E1 p.319), so his own DCV
    plays no part. Every shape but a Surface: a Surface laid on a man is
    rolled against his standard DCV (6E1 p.321, `standing_areas.
    resolve_surface_use`), so it is answered as a single-target attack."""
    return is_area_attack(power) and power.area.shape is not AreaShape.SURFACE


def _position(session, combatant_id):
    scene = getattr(session, "scene", None)
    if scene is None:
        return None
    return (getattr(scene, "combatant_positions", None) or {}).get(combatant_id)


def _xyz(p) -> tuple[float, float, float]:
    return (float(p.x), float(p.y), float(getattr(p, "z", 0.0) or 0.0))


def distance_between(session, a_id: str, b_id: str) -> float | None:
    """Metres between two combatants on the session's Scene, or None when
    either has no position there (an unknown distance stays unknown, never 0).
    The one reading of "how far is he from the shooter" that a per-target
    Range Modifier (6E1 p.324) and Reduced By Range (6E1 p.388) both use."""
    here, there = _position(session, a_id), _position(session, b_id)
    if here is None or there is None:
        return None
    return math.dist(_xyz(here), _xyz(there))


def _no_range(power) -> bool:
    return not power.is_ranged


def _axis(frm, to) -> tuple[float, float]:
    dx, dy = to[0] - frm[0], to[1] - frm[1]
    length = math.hypot(dx, dy)
    if length == 0.0:
        return (1.0, 0.0)
    return (dx / length, dy / length)


def _deviate(point, shooter, missed_by: int, roll: int):
    """6E2 p.40's miss: 2m per point missed, at most half the distance to the
    target, in a d6 direction (1 = long, then 60 degrees clockwise --- the
    RULING in the module docstring)."""
    full = math.dist(point[:2], shooter[:2])
    distance = min(MISS_M_PER_POINT * missed_by, full / 2.0)
    base = math.atan2(point[1] - shooter[1], point[0] - shooter[0])
    angle = base - math.radians(60) * (roll - 1)
    return (point[0] + distance * math.cos(angle),
            point[1] + distance * math.sin(angle), point[2]), distance


def _in_area(spec: AreaSpec, geo: AreaGeometry, here) -> tuple[bool, float]:
    """Whether a point is inside the area, and its distance from the target
    point (which an Explosion reads)."""
    px, py, pz = geo.point
    dist2d = math.hypot(here[0] - px, here[1] - py)
    if spec.shape is AreaShape.RADIUS:
        # 6E1 p.320: a Radius area is a sphere.
        d = math.dist(here, geo.point)
        return d <= spec.size_m, d
    along = (here[0] - px) * geo.axis[0] + (here[1] - py) * geo.axis[1]
    if spec.shape is AreaShape.CONE:
        if dist2d > spec.size_m or along < 0:
            return (dist2d == 0.0), dist2d
        if dist2d == 0.0:
            return True, 0.0
        half = THIN_CONE_HALF_ANGLE_RAD if spec.thin_cone else CONE_HALF_ANGLE_RAD
        return math.acos(max(-1.0, min(1.0, along / dist2d))) <= half, dist2d
    if spec.shape is AreaShape.LINE:
        across = abs(-(here[0] - px) * geo.axis[1] + (here[1] - py) * geo.axis[0])
        inside = (0.0 <= along <= spec.size_m and across <= spec.width_m / 2.0
                  and abs(here[2] - pz) <= spec.height_m)
        return inside, max(0.0, along)
    raise ValueError(f"area shape {spec.shape!r} is not resolvable; it should "
                     "not have been offered")


#: 6E1 p.323, Killing Attacks: one die off, largest first, for each 6m of
#: expansion: full dice inside 6m, one fewer over the next 6m, and so on.
KILLING_EXPLOSION_STEP_M = 6.0


def explosion_dice_lost(distance_m: float, *, killing: bool) -> int:
    """Dice an Explosion has lost this far from the target point.

    6E1 p.323: full effect at the target point and for 2m past it, then
    one DC "for every 2m". The book's own example: The blaster's 8d6, a man 5m
    from the target point takes the same roll with the two sixes taken off ---
    two dice at 5m.

    A Killing die is three Damage Classes, and the page gives the GM two
    methods for it: a die per 6m, or 2 points of damage per 2m. RULING,
    labelled: the first, because it is the same arithmetic as every other
    Explosion --- whole dice, largest first --- on a 6m step, and the second
    would reach into the BODY total after the dice are read. The page's
    own example, the wizard's, (4d6 RKA, 8m Radius) shows the GM ruling a third
    way for an area too small to diminish fully; this engine does not
    resize a step to the area bought.
    """
    full_m = KILLING_EXPLOSION_STEP_M if killing else EXPLOSION_FULL_M
    step_m = KILLING_EXPLOSION_STEP_M if killing else EXPLOSION_STEP_M
    if distance_m <= full_m:
        return 0
    return math.ceil(distance_m / step_m) - 1


def explosion_at(dice, power, spec, distance_m: float):
    """(dice, power) as an Explosion strikes a man that far from the target
    point: a Damage Class less for each 2m past the first (6E1 p.323), the
    largest dice going first. The Explosion itself is not counted in what a DC
    is worth (the page's own Blast loses a die for each); its other Advantages
    are (the page sends them to 6E2 p.97).

    The half die, when there is one, is the last value in ``dice.damage``
    (`resolution/damage.py`).
    """
    from kirby_combat.damage_classes import advantage_of, dice_of, moved_by

    killing = power.damage_type == "killing"
    worth = power.dc_advantage
    if worth is None:
        worth = advantage_of(power)
    elif worth:
        if spec.advantage is None:
            raise ValueError(f"{power.name!r}: its Area must state its own advantage "
                             "to be told from the attack's others (6E1 p.323)")
        worth -= spec.advantage
    if killing and not worth:
        lost = 3 * explosion_dice_lost(distance_m, killing=True)    # whole dice
    else:
        lost = explosion_dice_lost(distance_m, killing=False)
    if lost <= 0:
        return dice, power
    left = replace(moved_by(replace(power, dc_advantage=worth, dc_row=None), -lost),
                   dc_advantage=power.dc_advantage)
    was, now = dice_of(power), dice_of(left)
    whole, half = list(dice.damage[:was.full]), list(dice.damage[was.full:was.full + 1])
    if now.half and not was.half:       # the largest left is read as the half die
        kept = sorted(whole)[:now.full + 1]
    else:
        kept = sorted(whole)[:now.full] + (half if now.half else [])
    return replace(dice, damage=kept), left


def _victims(session, spec, geo, attacker_id, no_range, enemies) -> list[tuple[str, float]]:
    out: list[tuple[str, float]] = []
    for cid in session.combatants:
        here = _position(session, cid)
        if here is None:
            continue
        if cid == attacker_id:
            # 6E1 p.319: centred on himself, full effect, unless something like
            # Personal Immunity protects him; a No Range Cone or Line starts in
            # front of him yet the attack does him no damage (p.320).
            if spec.personal_immunity:
                continue
            if no_range and spec.shape is not AreaShape.RADIUS:
                continue
        inside, d = _in_area(spec, geo, _xyz(here))
        if inside:
            out.append((cid, d))
    if spec.targeting is AreaTargeting.SELECTIVE:
        out = [(c, d) for c, d in out if c in enemies]
    return out


def _constructs_hit(session, spec, geo) -> list[Any]:
    from kirby_combat.actions.area_of_effect import _construct_point
    from kirby_combat.constructs import constructs_in

    scene = getattr(session, "scene", None)
    if scene is None:
        return []
    hit = []
    for c in constructs_in(scene, session=session) or []:
        if not getattr(c, "destructible", False):
            continue
        pt = _construct_point(c)
        if pt is None:
            continue
        # A construct is placed in plan (a segment or a footprint), so it
        # is tested in plan, at the area's own height.
        inside, _ = _in_area(spec, geo, (pt[0], pt[1], geo.point[2]))
        if inside:
            hit.append(c)
    return hit


def _record(session, event):
    from kirby_combat.session.apply import apply_event

    return apply_event(session, event)


@dataclass(frozen=True)
class AreaUse:
    """One use of an Area: where it landed, whom it holds, the use's row.

    ``failed`` is the result of a power that did not go off (6E1 p.392):
    then nothing else is set and the use covers nobody.
    """

    session: Any
    failed: Any
    use: Any
    to_hit: Any
    geo: "AreaGeometry | None"
    victims: list
    constructs: list
    decl_id: str | None
    landed: bool
    combat_type: str | None


def _announced_spot(session, attacker_id: str, named_id: str):
    """Where the named man stood when the attack was announced.

    An area is aimed at a place, the spot where the defender stands
    (6E1 p.319), fixed when the attacker announces it. A man who Dives for
    Cover out of it (6E2 p.85) has moved by the time it goes off, and the
    area does not follow him: his dive's ``origin`` is the spot. Only a dive
    against this attacker in this Phase counts, so the search stops at the
    last Phase spent.
    """
    for evt in reversed(session.event_log):
        kind = getattr(evt, "kind", None)
        if kind == "PhaseSpent":
            break
        if (kind == "DivedForCover" and evt.combatant_id == named_id
                and evt.against_id == attacker_id and evt.success
                and evt.origin is not None):
            o = evt.origin
            return (float(o["x"]), float(o["y"]), float(o.get("z", 0.0)))
    here = _position(session, named_id)
    return _xyz(here) if here is not None else None


def _geometry(session, attacker_id: str, named_id: str, power) -> "AreaGeometry | None":
    """Where an area aimed at ``named_id`` lies, before it is rolled.

    WHERE THE AREA GOES. No Range: on the attacker (6E1 p.319-320).
    Otherwise on the named target's own spot --- the offer named a man,
    and Pellam's example targets the spot where the defender stands.
    None with no map.
    """
    shooter = _position(session, attacker_id)
    aimed = _announced_spot(session, attacker_id, named_id)
    if shooter is None or aimed is None:
        return None
    shooter_xyz = _xyz(shooter)
    point = shooter_xyz if _no_range(power) else aimed
    return AreaGeometry(point=point, axis=_axis(shooter_xyz, aimed))


@dataclass(frozen=True)
class AimedArea:
    """An area as aimed at declaration: its shape and where it lies. What a
    defender is asked about before anything is rolled (`loop.reactions`)."""

    spec: AreaSpec
    geo: AreaGeometry

    def holds(self, here) -> bool:
        return _in_area(self.spec, self.geo, here)[0]


def aimed_area(session, attacker_id: str, named_id: str | None, power) -> "AimedArea | None":
    """The area ``power`` would cover, aimed at ``named_id`` now, by the
    same geometry its use reads (`_aim`). None with no map, no named man, or
    a Surface, which covers a thing rather than a place (6E1 p.321)."""
    spec = getattr(power, "area", None)
    if not isinstance(spec, AreaSpec) or spec.shape is AreaShape.SURFACE or named_id is None:
        return None
    geo = _geometry(session, attacker_id, named_id, power)
    return AimedArea(spec=spec, geo=geo) if geo is not None else None


def who_is_in(session, spec: AreaSpec, geo: AreaGeometry, attacker_id: str,
              named_id: str, power) -> list[tuple[str, float]]:
    """Every man the area holds, with his distance from the target point:
    `_victims`, then Accurate's one man (6E1 p.320: aimed at one man only, automatically)."""
    from kirby_combat.roster import Roster

    attacker = session.combatants[attacker_id]
    enemies = {e.id for e in Roster(session).enemies_of(attacker)}
    victims = _victims(session, spec, geo, attacker_id, _no_range(power), enemies)
    if spec.targeting is AreaTargeting.ACCURATE:
        victims = [(c, d) for c, d in victims if c == named_id]
    return victims


@dataclass(frozen=True)
class _Aim:
    """Where an Area use goes and what its Attack Roll is made against."""

    shooter_xyz: Any
    geo: "AreaGeometry | None"
    roll_input: Any
    combat_type: str


def _aim(session, attack, combat_type) -> _Aim:
    """The target point and the roll against it, for `area_use` and for an
    Autofire burst that must know its margin before it lands
    (`area_attack_roll`)."""
    from kirby_combat.sense_penalties import HTH, RANGED

    attacker = session.combatants[attack.attacker.id]
    named = attack.target
    no_range = _no_range(attack.power)
    shooter = _position(session, attacker.id)
    geo = _geometry(session, attacker.id, named.id, attack.power)
    if geo is not None:
        shooter_xyz = _xyz(shooter)
        range_m = 0.0 if no_range else math.dist(shooter_xyz, geo.point)
    else:
        shooter_xyz = None
        range_m = None

    # THE ATTACK ROLL, against the point. 6E1 p.320: a No Range Area is
    # rolled "against DCV 0"; 6E2 p.40: a point within 2m is DCV 0.
    point_dcv = (ADJACENT_TARGET_POINT_DCV
                 if no_range or (range_m is not None and range_m <= ADJACENT_M)
                 else TARGET_POINT_DCV)
    combat_type = combat_type or (HTH if no_range else RANGED)
    roll_input = replace(
        attack, target=_TargetPoint(dcv=point_dcv),
        distance_m=range_m if not no_range else None,
        dcv_modifier=0, fixed_to_hit=None,
    )
    # HIS OWN HALF OF THE ROLL, by the one attacker fold the attack door and
    # the object door use (`recording.attacker_deltas`): his conditions
    # (6E2 p.7 against the man it is aimed at), an Impaired arm (6E2
    # p.111; this aim used to leave it out), Brace against this roll's
    # Range Modifier (6E2 p.60), STR Minimum, Weapon Familiarity, hands.
    # Unfolded, so `resolve_to_hit` halves once after the Range Modifier
    # (RULING F14).
    from kirby_combat.actions.recording import attacker_deltas

    mine = attacker_deltas(session, attacker.id, roll_input, against=named.id,
                           combat_type=combat_type)
    roll_input = replace(
        roll_input, ocv_modifier=attack.ocv_modifier + mine.ocv_delta,
        ocv_factors=(*attack.ocv_factors, *mine.ocv_factors))
    return _Aim(shooter_xyz=shooter_xyz, geo=geo, roll_input=roll_input,
                combat_type=combat_type)


def area_attack_roll(session, attack, template, *, combat_type=None):
    """The Attack Roll an Area use makes against its target point, made
    without making the use. An Autofire Area burst rolls once and lands as
    many times as the roll's margin allows (6E2 p.43)."""
    from kirby_combat.resolution.to_hit import resolve_to_hit

    return resolve_to_hit(_aim(session, attack, combat_type).roll_input, template)


def area_use(session, attack, template, *, roller, declaration_event_id,
             action_type, combat_type) -> AreaUse:
    """Make the use: the Activation Roll, the Attack Roll against the target
    point, the scatter, who and what is in it, the use's own row, its END
    and its Side Effects. What it does to each man in it is the caller's:
    damage at the attack door (`resolve_area_attack_in_session`), a Flash or
    an Entangle (`actions/area_effects.py`)."""
    from kirby_combat.actions.recording import (
        _activation_check, _record_failed_activation, _spend_attack_end,
        apply_side_effects,
    )
    from kirby_combat.endurance import end_cost
    from kirby_combat.resolution.to_hit import resolve_to_hit
    from kirby_combat.session.events import (
        ActionDeclared, ActionResolved, make_author_combatant,
    )

    spec: AreaSpec = attack.power.area
    attacker = session.combatants[attack.attacker.id]
    named = attack.target
    no_range = _no_range(attack.power)

    # AN AUTOFIRE BURST'S LANDING (6E2 p.43) arrives with the burst's one
    # Attack Roll already made, and its Activation Roll with it
    # (`actions/autofire_attack.py`): this use rolls neither.
    burst_roll = attack.fixed_to_hit
    # 6E1 p.392 first: a power that does not go off covers nobody.
    activated = None if burst_roll is not None else _activation_check(session, attack, roller)
    if activated is not None and not activated["activated"]:
        s, result = _record_failed_activation(
            session, attack, activated,
            declaration_event_id=declaration_event_id, action_type=action_type,
        )
        s = apply_side_effects(s, attack, template, roller=roller, failed=True)
        return AreaUse(session=s, failed=result, use=None, to_hit=None,
                       geo=None, victims=[], constructs=[], decl_id=None,
                       landed=False, combat_type=combat_type)

    aim = _aim(session, attack, combat_type)
    shooter_xyz, geo, combat_type = aim.shooter_xyz, aim.geo, aim.combat_type
    to_hit = (burst_roll if burst_roll is not None
              else resolve_to_hit(aim.roll_input, template))

    now = datetime.now(timezone.utc)
    s = session
    decl_id = declaration_event_id
    if decl_id is None:
        declared = ActionDeclared(
            id=str(uuid.uuid4()), session_id=s.id,
            sequence=len(s.event_log) + 1, timestamp=now,
            author=make_author_combatant(attacker.id),
            combatant_id=attacker.id, action_type=action_type,
            targets=[named.id],
            parameters={"power_xmlid": attack.power.xmlid, "area": True},
        )
        s = _record(s, declared)
        decl_id = declared.id

    deviated_m = 0.0
    if not to_hit.hit and geo is not None and not no_range:
        missed_by = abs(int(to_hit.margin))
        direction = int(sum(roller.roll_dice(1, 6)))
        moved, deviated_m = _deviate(geo.point, shooter_xyz, missed_by, direction)
        geo = AreaGeometry(point=moved, axis=geo.axis)

    # WHO IS IN IT. A No Range miss affects nobody (6E1 p.320: the attack affects nobody at all).
    landed = to_hit.hit or (not no_range and geo is not None)
    if not landed:
        victims: list[tuple[str, float]] = []
        constructs: list[Any] = []
    elif geo is None:
        victims = [(named.id, 0.0)]           # RULING: no map, no neighbours
        constructs = []
    else:
        victims = who_is_in(s, spec, geo, attacker.id, named.id, attack.power)
        constructs = ([] if spec.targeting in (AreaTargeting.SELECTIVE,
                                               AreaTargeting.NONSELECTIVE)
                      else _constructs_hit(s, spec, geo))

    # THE USE, ONCE: the row that carries the power's id (a Charge spent,
    # `charges.spent_charges`) and the END paid. The victims' rows carry
    # neither.
    use = ActionResolved(
        id=str(uuid.uuid4()), session_id=s.id,
        sequence=len(s.event_log) + 1, timestamp=now,
        author=make_author_combatant(attacker.id),
        declaration_event_id=decl_id,
        result_payload={
            "kind": action_type,
            "area_use": True,
            "area_shape": spec.shape.value,
            "area_size_m": spec.size_m,
            "area_targeting": spec.targeting.value,
            "hit": to_hit.hit,
            "target_id": named.id,
            "stun_dealt": 0, "body_dealt": 0, "status_changes": [],
            "power_xmlid": attack.power.xmlid,
            "power_source_id": getattr(attack.power, "source_id", None),
            "power_name": getattr(attack.power, "name", None),
            "effective_ocv": to_hit.effective_ocv,
            "target_dcv": to_hit.effective_dcv,
            "margin": to_hit.margin,
            # The roll itself, for a published log (test_the_log_shows_the_dice).
            "to_hit_roll": to_hit.roll,
            "target_point": list(geo.point) if geo is not None else None,
            "deviated_m": deviated_m,
            "victims": [c for c, _ in victims],
            "constructs": [getattr(c, "obj_id", None) for c in constructs],
            "segment": s.timeline.segment,
        },
    )
    s = _record(s, use)
    s = _spend_attack_end(s, attacker, end_cost(attack.power), template,
                          power=attack.power, roller=roller)
    s = apply_side_effects(s, attack, template, roller=roller, failed=False)
    return AreaUse(session=s, failed=None, use=use, to_hit=to_hit, geo=geo,
                   victims=victims, constructs=constructs, decl_id=decl_id,
                   landed=landed, combat_type=combat_type)


def resolve_area_attack_in_session(
    session: "CombatSession",
    attack: "AttackInput",
    template: "CombatTemplate",
    *,
    roller,
    declaration_event_id: str | None,
    action_type: str,
    combat_type: str | None,
    payload_extras: "Callable[[AttackResult], dict[str, Any]] | None",
) -> tuple["CombatSession", "AttackResult"]:
    """Resolve an Area Of Effect use: one roll, then every victim.

    Returns the session and the NAMED target's result (a miss result when
    the area did not catch him), so a caller that asked "did I hit the man I
    aimed at" is answered truthfully.
    """
    from kirby_combat.actions.recording import (
        resolve_attack_in_session,
    )
    from kirby_combat.endurance import end_cost
    from kirby_combat.models import AttackResult

    spec: AreaSpec = attack.power.area
    if spec.shape is AreaShape.SURFACE:
        # A Surface is not an area on the ground: it covers a thing, and
        # another man "has his standard DCV" (6E1 p.321). See
        # `standing_areas.resolve_surface_use`.
        from kirby_combat.standing_areas import resolve_surface_use

        return resolve_surface_use(
            session, attack, template, roller=roller,
            declaration_event_id=declaration_event_id,
            action_type=action_type, combat_type=combat_type,
            payload_extras=payload_extras,
        )
    placed = area_use(session, attack, template, roller=roller,
                      declaration_event_id=declaration_event_id,
                      action_type=action_type, combat_type=combat_type)
    if placed.failed is not None:
        return placed.session, placed.failed
    s, use, to_hit, geo = placed.session, placed.use, placed.to_hit, placed.geo
    victims, constructs, decl_id = placed.victims, placed.constructs, placed.decl_id
    landed, combat_type = placed.landed, placed.combat_type
    attacker = s.combatants[attack.attacker.id]
    named = attack.target

    # EVERY VICTIM, through the door, with the one roll and the one damage
    # roll. The power goes in without its Area so the door does not come
    # back here.
    bare = replace(attack.power, area=None)
    named_result: AttackResult | None = None

    def _extras(result):
        extra = {"area_use_id": use.id}
        if payload_extras is not None:
            extra.update(payload_extras(result))
        return extra

    # A DAMAGE OVER TIME AREA DOES NOTHING ON THE USE: the first dose lands one
    # interval after the attack is used (6E1 p.329), and the zone keeps that
    # clock (p.330). A Constant one hits now, the target takes the damage as
    # usual (6E1 p.127), and then stays.
    dot_zone = getattr(attack.power, "damage_over_time", None) is not None
    caught: list[str] = []
    from kirby_combat.talents.dc_talents import his_share, in_an_area

    struck = [] if dot_zone else victims
    aimed, one_roll = in_an_area(s, attacker.id, bare, attack.dice,
                                 [v for v, _ in struck], roller=roller)
    for victim_id, distance in struck:
        victim = s.combatants[victim_id]
        power = aimed[victim_id]
        dice = his_share(one_roll, power) if power.deadly_blow_dcs else attack.dice
        if spec.explosion:
            dice, power = explosion_at(dice, power, spec, distance)
        # EACH VICTIM'S OWN HIT LOCATION. The damage is rolled once and each
        # victim takes it (6E1 p.319); where it lands on him is rolled for
        # him. Western Hero p.152 leaves Areas with Hit Locations to the GM
        # (roll as normal, or ignore them); RULING (Peter, 2026-11-27): roll
        # as normal, for each victim. One roll for all put one blast in eight
        # men's Stomachs.
        from kirby_combat.resolution.hit_location import uses_hit_locations

        if uses_hit_locations(template, victim):
            dice = replace(dice, hit_location=roller.roll_dice(3, 6))
        per_target = spec.targeting in (AreaTargeting.SELECTIVE,
                                        AreaTargeting.NONSELECTIVE)
        if per_target:
            # 6E1 p.324: one Attack Roll for each target in the area against that
            # target's own DCV, with every OCV modifier that applies, such as the
            # Range Modifier.
            dice = replace(dice, to_hit=roller.roll_dice(3, 6))
        # HIS DISTANCE FROM THE SHOOTER, not from the area's centre (the
        # Explosion falloff above is the one measured from the centre).
        # It prices the Range Modifier of a per-target roll (6E1 p.324) and
        # a Reduced By Range power's lost DCs (6E1 p.388; RULING (controller,
        # 2026-12-03): an Area victim's range is his distance from the
        # shooter). Left None for any other Area, whose one roll is fixed.
        dist = None
        if per_target or bare.reduced_by_range:
            dist = distance_between(s, attacker.id, victim_id)
        victim_attack = replace(
            attack, target=victim, power=power, dice=dice,
            distance_m=dist,
            fixed_to_hit=None if per_target else to_hit,
        )
        s, result = resolve_attack_in_session(
            s, victim_attack, template, declaration_event_id=decl_id,
            action_type=action_type, roller=roller, combat_type=combat_type,
            payload_extras=_extras, paid_use_event_id=use.id,
        )
        if victim_id == named.id:
            named_result = result
        if result.hit:
            caught.append(victim_id)

    for construct in ([] if dot_zone else constructs):
        s = _damage_construct(s, attacker, bare, attack.dice, construct,
                              template, roller, decl_id, use.id)

    # AND THEN IT STAYS. A Constant or Damage Over Time Area is a zone from
    # here on (`kirby_combat/standing_areas.py`): where it landed --- even
    # where a miss scattered it --- or, with No Range, on him. A No Range
    # miss affects nobody at all (6E1 p.320), so no zone.
    from kirby_combat.standing_areas import establish, is_standing

    if landed and is_standing(attack.power):
        s = establish(
            s, owner_id=attacker.id, power=attack.power,
            point=geo.point if geo is not None else None,
            axis=geo.axis if geo is not None else (1.0, 0.0),
            covered_id=None,
            # Selective: whoever the per-target rolls caught (6E1 p.324).
            # Damage Over Time: whoever was in it, whose clocks start now.
            affected=([c for c, _ in victims] if dot_zone else caught),
            use_event_id=use.id,
        )

    if named_result is None:
        named_result = AttackResult(
            critical=False, location=None, hit=False, to_hit=to_hit, damage=None, defense=None,
            stun_dealt=0, body_dealt=0, end_spent=end_cost(attack.power),
            knockback=None, status_changes=[], power_xmlid=attack.power.xmlid,
            audit_trail=list(to_hit.audit) + [
                f"Area Of Effect ({spec.shape.value} {spec.size_m:g}m) "
                f"did not catch {named.id}"],
        )
    return s, named_result


def _damage_construct(s, attacker, power, dice, construct, template, roller,
                      decl_id, use_id):
    """A construct in the area takes the same damage roll (6E1 p.319)."""
    from kirby_combat.resolution.object_damage import apply_attack_to_construct
    from kirby_combat.session.events import ActionResolved, make_author_combatant

    outcome = apply_attack_to_construct(power, dice, construct, template)
    caught: list = []
    if outcome.destroyed:
        from kirby_combat.collapse import bring_it_down

        s, caught = bring_it_down(s, construct, roller=roller, template=template,
                                  caused_by=attacker.id)
    return _record(s, ActionResolved(
        id=str(uuid.uuid4()), session_id=s.id,
        sequence=len(s.event_log) + 1, timestamp=datetime.now(timezone.utc),
        author=make_author_combatant(attacker.id),
        declaration_event_id=decl_id,
        # "attack_construct" so `constructs.damage_by_object` --- the one
        # ledger of what a building has lost --- counts it.
        result_payload={
            "kind": "attack_construct", "target_id": construct.obj_id,
            "body_dealt": outcome.body_through,
            "destroyed": outcome.destroyed, "collapsed_onto": caught,
            "area_use_id": use_id,
        },
    ))


def mark_area_catches(session, actor, menu: list) -> list:
    """Each Area attack offer, marked with who it would catch as aimed now.

    The same geometry the use reads (`aimed_area`). Its summary says so,
    naming the actor's own men: Doc Holliday's cone caught Wyatt and Virgil
    Earp on his first Phase, and nothing on the offer said they stood in it
    (2026-11-27). A man down is still in the way, and still counted.
    """
    from dataclasses import replace as _replace

    from kirby_combat.side import Side

    scene = getattr(session, "scene", None)
    if scene is None:
        return menu
    mine = Side.of(actor)
    out = []
    for offer in menu:
        view = getattr(offer, "_attack_view", None)
        if (getattr(view, "area", None) is None or offer.target_id is None
                or offer.target_id not in session.combatants):
            out.append(offer)
            continue
        aimed = aimed_area(session, actor.id, offer.target_id, view)
        if aimed is None:
            out.append(offer)
            continue
        caught = tuple(sorted(
            cid for cid in session.combatants
            if (here := _position(session, cid)) is not None and aimed.holds(_xyz(here))))
        own = tuple(c for c in caught
                    if c == actor.id or Side.of(session.combatants[c]) == mine)
        if not caught:
            out.append(offer)
            continue

        def name(cid):
            c = session.combatants[cid]
            return "yourself" if cid == actor.id else (getattr(getattr(c, "hero", None), "name", None) or cid)

        note = f" --- the area catches {len(caught)}: " + ", ".join(name(c) for c in caught)
        if own:
            note += "; YOUR OWN SIDE: " + ", ".join(name(c) for c in own)
        out.append(_replace(offer, summary=offer.summary + note,
                            _area_catches=caught, _area_allies=own))
    return out
