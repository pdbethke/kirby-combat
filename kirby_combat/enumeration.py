"""Per-phase legal-action enumeration for the combat driver.

Given an actor + the enemies they can see, return the list of actions
the engine considers legal for the actor's current phase. The list
is what gets handed to whatever picks one -- the list is the interface,
and the picker is already pluggable -- so it
can choose ONE.

Deferred / partial:
  * PRE attacks as a first-class action (see kirby_combat.pre_attacks)
  * Indirect advantage on LoS gating (driver defaults to False)

Movement (``move`` / ``move_to_cover``) and scene-aware attack modifiers
are enumerated when the caller passes ``has_scene=True``.

Everything here is a pure function — no DB, no engine state mutation.
The caller drives resolution by passing the chosen LegalAction's
``_attack_view`` to ``kirby_combat.actions.resolve_attack``.
"""
from __future__ import annotations

from kirby_combat.parts import parts_of
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from kirby_combat import within_reach
from kirby_combat.actions.reach import attack_reach_m
from kirby_world.cover import cover_ocv_modifier
from kirby_combat.placing import has_a_place_near_an_enemy
from kirby_combat.identity import build_in_play, identity_change_offer
from kirby_combat.resolution.bleeding import (
    EVERYMAN_PARAMEDICS as _EVERYMAN_PARAMEDICS,
    stabilize_target as _stabilize_target,
)
from kirby_combat.health import STUN_WOUNDED_PCT, stun_percent
from kirby_combat.endurance import costs_end
from kirby_combat.actions.throw import resolve_object_throw
from kirby_combat.hero_view import HeroCombatant
from kirby_combat.perception import flash_groups

if TYPE_CHECKING:
    from kirby_world import Construct

    from kirby_combat.sight import Sight

# Movement spec §3: tolerance for "lands meaningfully closer" + within-reach.
_EPS_M = 1e-6

# Throwing spec §4: debris mass proxy. A debris chunk's mass (kg) is its BODY
# times this constant — the input to the weight gate (can the actor lift it?).
# 50 kg/BODY is the v1 default (a BODY-3 stone chunk ≈ 150 kg, a one-hand-able
# rubble lump for a brick but not a normal). Tunable; documented per spec §4.
_DEBRIS_KG_PER_BODY = 50.0


def cover_half_move(actor: Any) -> float:
    """How far a `move_to_cover` offer can take him: a Half Move (6E2 p.40,
    one offer per feature within a Half Move) in Running. RUNNING, not
    `dive_mode`: the resolver moves the offer by ``action.mode or "running"``,
    so an offer is judged by the move that will be made. The menu and
    `threat_picture` both read it here.

    OFF `movement_view`, the way `loop.resolvers._full_move` reads a move:
    the Running entry's ``combat_m``, halved. It read
    ``hero.characteristic_value("RUNNING")``, which agrees for every build
    (tests/test_cover_half_move_reads_movement.py) but needs a build, so a
    combatant that answers only `movement_view` could not be shown a Brief.
    A man with no Running entry has no Half Move to take cover with."""
    running = [c for c in actor.movement_view() if c.mode == "running"]
    return max(0.0, max((float(c.combat_m) for c in running), default=0.0) / 2.0)


def can_shoot_from(scene: Any, spot: Any, enemies: Any) -> bool:
    """Whether a man standing at ``spot`` has a clear line to at least one of
    ``enemies``: the test the menu applies before it offers a `move_to_cover`
    spot, and the one `threat_picture` lists cover by, so the two cannot
    disagree about what cover is worth offering.

    Cover he cannot shoot from is withheld (Virgil Earp, behind Fly's Studio,
    shot the building: see the comment at the call in `enumerate_actions`).
    No enemies means nothing to be blinded to, so any spot passes; an enemy
    with no position is no claim, so he passes too.
    """
    from kirby_world.geometry import first_blocking_wall

    enemies = list(enemies)
    if not enemies:
        return True
    positions = getattr(scene, "combatant_positions", None) or {}
    walls = getattr(scene, "walls", None) or []
    for enemy in enemies:
        enemy_pos = positions.get(enemy.id)
        if enemy_pos is None:
            return True
        if first_blocking_wall(spot, enemy_pos, walls) is None:
            return True
    return False


def _xyz_dist(a: Any, b: Any) -> float:
    """3D Euclidean distance between two engine ``Position``-likes."""
    return math.sqrt(
        (a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2
    )


def _construct_point(construct: Any) -> tuple[float, float, float] | None:
    """A construct's representative point for reach gating: segment midpoint
    (avg of the two endpoints) or polygon centroid (mean of vertices). None
    when the geometry is unreadable. Mirrors the consumer driver's construct-centroid helper
    — kept here so enumeration stays DB/engine-layer-clean (it only reads the
    Construct's own geometry, which is already threaded in)."""
    seg = getattr(construct, "segment", None)
    if seg is not None:
        a, b = seg
        return ((a.x + b.x) / 2.0, (a.y + b.y) / 2.0, (a.z + b.z) / 2.0)
    poly = getattr(construct, "polygon_xy", None)
    if poly:
        n = len(poly)
        cx = sum(p[0] for p in poly) / n
        cy = sum(p[1] for p in poly) / n
        zlo, _zhi = getattr(construct, "elevation_range_m", (0.0, 0.0))
        return (cx, cy, float(zlo))
    return None


# Perception §4: a combatant counts as "adjacent to cover" for the Hide action
# when a cover-bearing feature (a wall or surface with cover_level > 0) sits
# within this radius of their position. Mirrors sim_ai.cover_at's adjacency_m.
_COVER_ADJACENCY_M = 2.0


def _distance_to_cover(pos: Any, feature: Any) -> float | None:
    """Metres from `pos` to the NEAREST part of a cover feature, or None
    when the feature has no geometry this can read.

    A wall is measured to its segment, a surface to its area (zero when
    standing on it), each with the vertical gap added: a rooftop's cover
    is no use to a man in the street below it. This was a CENTROID (a
    surface's) or MIDPOINT (a wall's), so the corner of a forty-metre wood
    or the end of a long wall did not count as being near it; and it read
    `polygon_xy` as a flat list when `Surface` stores (x, y) tuples, so
    every Surface raised and none ever offered Hide.
    """
    from kirby_world.geometry import distance_to_polygon_xy, distance_to_segment_xy

    seg = getattr(feature, "segment", None)
    if seg is not None:
        a, b = seg
        flat = distance_to_segment_xy((pos.x, pos.y), (a.x, a.y), (b.x, b.y))
        base = min(a.z, b.z)
        top = base + float(getattr(feature, "height_m", 0.0) or 0.0)
        rise = max(0.0, base - pos.z, pos.z - top)
        return (flat * flat + rise * rise) ** 0.5
    poly = getattr(feature, "polygon_xy", None)
    if poly:
        flat = distance_to_polygon_xy((pos.x, pos.y), list(poly))
        rise = abs(pos.z - float(getattr(feature, "elevation_m", 0.0) or 0.0))
        return (flat * flat + rise * rise) ** 0.5
    return None


def _actor_has_cover(actor: HeroCombatant, scene: Any) -> bool:
    """True when ``actor`` is within ~2 m of a cover-bearing scene feature
    (a wall or surface with ``cover_level > 0``), measured to the nearest
    part of it (`_distance_to_cover`). This is the Hide-availability
    predicate --- Hide is offered only when there's cover or concealment to
    break line-of-sight. Scene-less / no actor position -> False (no cover
    info => no Hide)."""
    if scene is None:
        return False
    actor_pos = (
        (getattr(scene, "combatant_positions", None) or {}).get(actor.id)
    )
    if actor_pos is None:
        return False
    features = list(getattr(scene, "walls", None) or [])
    features += list(getattr(scene, "surfaces", None) or [])
    for feat in features:
        if (getattr(feat, "cover_level", 0) or 0) <= 0:
            continue
        distance = _distance_to_cover(actor_pos, feat)
        if distance is not None and distance <= _COVER_ADJACENCY_M + _EPS_M:
            return True
    return False


def _debris_mass_kg(body: int | None) -> float:
    """Mass proxy (kg) for a debris chunk of the given BODY."""
    return float(body or 1) * _DEBRIS_KG_PER_BODY


def _primary_lift_kg(str_value: int) -> float:
    """Cost-engine STR→lift (kg): ``25 · 2^(STR/5)`` (hero-designer
    ``Strength.primary_lift``). Computed directly from the integer STR so the
    gate never depends on the ``HeroCombatant``/``attack_view`` carrying a live
    ``hero`` (the bulk attacks builder doesn't always pass ``hero=``)."""
    return 25.0 * (2.0 ** (str_value / 5.0))


def _point_within_reach(actor_pos: Any, enemy_pos: Any, reach_m: float) -> Any:
    """A point on the actor→enemy line that sits ``reach_m`` short of the enemy
    (so a mover landing there is within melee reach). Returns an engine
    ``Position``. If the actor is already within reach, returns ``actor_pos``:
    no move. It returned the enemy's own point, onto him."""
    from kirby_world.scene import Position

    d = _xyz_dist(actor_pos, enemy_pos)
    # The reach decision is the engine's (6E2 p54); the `d < _EPS_M` arm is a
    # degenerate-geometry guard (co-located actor and enemy — nothing to walk
    # back along), not a rule.
    if within_reach(d, reach_m).in_reach or d < _EPS_M:
        return actor_pos
    # Walk back from the enemy toward the actor by reach_m.
    frac = (d - reach_m) / d
    return Position(
        x=actor_pos.x + (enemy_pos.x - actor_pos.x) * frac,
        y=actor_pos.y + (enemy_pos.y - actor_pos.y) * frac,
        z=actor_pos.z + (enemy_pos.z - actor_pos.z) * frac,
        facing=getattr(enemy_pos, "facing", 0.0),
    )

# PR-37: xmlids that map to mental-attack resolution (OMCV/DMCV, Mental
# Defense).  Defined at module level so the construct-enumeration block
# (below) can reuse it without duplicating the set.
_MENTAL_ATTACK_XMLIDS: frozenset[str] = frozenset(
    {"MENTALBLAST", "EGO_ATTACK", "EGOATTACK"}
)

# Perception §2: action ``kind``s that target an enemy's MIND (OMCV/DMCV, no
# line-of-sight) rather than its body. These gate on ``targetable_mental``;
# everything else targeted at an enemy gates on ``targetable_physical``.
_MENTAL_ACTION_KINDS: frozenset[str] = frozenset({
    "mental_blast", "mind_control", "mental_entangle",
    "mental_illusion", "telepathy", "mind_scan",
})


def _has_modifier(power: Any, xmlid: str) -> bool:
    """Whether ``power`` carries the modifier ``xmlid`` (an Advantage or a
    Limitation), on either load shape --- ``assigned_modifiers`` from the
    loader, ``modifiers`` on a synthetic stub."""
    for m in (getattr(power, "assigned_modifiers", None)
              or getattr(power, "modifiers", None) or []):
        if (getattr(m, "xmlid", None) or getattr(m, "XMLID", None) or "").upper() == xmlid:
            return True
    return False

# Perception §2 (tier-2): targeted ``kind``s that are inherently HAND-TO-HAND
# (require adjacency, no range). When an enemy is adjacent but unperceived, only
# these physical offers survive (carrying ``blind=True``); ranged physical
# offers are dropped.
_HTH_ACTION_KINDS: frozenset[str] = frozenset({
    "strike", "grab", "trip", "disarm", "throw", "maneuver",
})

# Perception §2: MOVEMENT kinds are repositioning, not a target-lock — moving
# toward (or past) where an enemy was last perceived is legitimate even when the
# actor can't currently perceive it (you move to GET line-of-sight). They carry
# ``target_id`` only to name the destination, so the targeting gate skips them;
# perception is re-evaluated at strike-resolution time. (``move_by`` /
# ``move_through`` are velocity attacks but are movement-led, same reasoning.)
# The escape ladder (6E2 p.64-66, 6E1 p.215): its ``target_id`` names the
# man or Entangle HOLDING the actor, not a target he must perceive.
_ESCAPE_KINDS: frozenset[str] = frozenset({
    "escape_str", "escape_attack", "escape_ego", "escape_teleport",
})

_MOVEMENT_ACTION_KINDS: frozenset[str] = frozenset({
    "move", "move_strike", "move_by", "move_through",
})


def source_power_of(actor: Any, view: Any):
    """The build object an attack view came from, by id, or None."""
    target = _src_id(view)
    if not target:
        return None
    seen: set[int] = set()

    def _find(power_list):
        for pw in power_list or []:
            if id(pw) in seen:
                continue
            seen.add(id(pw))
            if str(getattr(pw, "id", "")) == target:
                return pw
            found = _find(parts_of(pw))
            if found is not None:
                return found
        return None

    return (_find(getattr(build_in_play(actor), "powers", None))
            or _find(getattr(build_in_play(actor), "equipment", None)))


def _src_id(power: Any) -> str:
    """The identity of a power or of the view built from it.

    Accepts either an engine object (``.id``) or an ``AttackPower`` view
    (``.source_id``, which carries the source object's id). Returns "" only
    when neither is present, which should no longer happen: kirby-combat
    >=0.3.22 gives every view an id, including the bare STR strike.
    """
    for attr in ("source_id", "id"):
        v = getattr(power, attr, None)
        if v is not None and v != "":
            return str(v)
    return ""


def _power_action_id(kind: str, target_id: str, ap: Any) -> str:
    """The token that names ONE power-based attack against ONE target.

    Identity is the source power's object id (kirby-combat >= 0.3.21 carries
    it as ``AttackPower.source_id``). The xmlid is a TYPE ("this is an Energy
    Blast") and the name is a display string; a character may legitimately
    carry two powers agreeing on both, and keying on them produced the same
    token for both — 630 measured cases across the corpus. The picker then had
    no way to say which one it meant, and whichever the lookup found first
    won, silently.

    The readable label is NOT lost: it lives in the action's ``summary``, so
    the model READS "Billy Club (2d6K)" while RETURNING an unambiguous token.

    Fallback for synthetic views with no source power (the bare STR strike):
    framework slots key on ``slot_id`` (stable per slot), everything else
    keeps the historical string form. Deliberately not "make the string more
    unique" — that is the same mistake with more decoration.
    """
    src_id = _src_id(ap)
    if src_id:
        return f"{kind}:{target_id}:{src_id}"
    # Framework slots carry the slot power's own id (kirby-combat's slot_id is
    # that id since >=0.3.22). Reached only if a view somehow arrives without
    # a source object at all.
    if getattr(ap, "slot_id", ""):
        return f"{kind}:{target_id}:{ap.slot_id}"
    raise ValueError(
        f"cannot build an action_id for {getattr(ap, 'xmlid', '?')!r}: the "
        f"view carries no id. Identity is an id — falling back to xmlid+name "
        f"is what made 630 corpus objects share a token, silently."
    )


@dataclass
class LegalAction:
    """One thing the actor could legally do this phase.

    ``action_id`` is a stable short token the picker returns to identify
    its choice. Format: ``<kind>:<target_id?>:<power_xmlid?>:<power_name?>``
    Kinds: ``attack`` | ``strike`` | ``dodge`` | ``set`` | ``recover``

    The ``attack`` / ``mental_blast`` offers do NOT follow that format: they
    key on the source power's object id (``<kind>:<target_id>:<source_id>``)
    because xmlid is a type and name is a display string, and the pair
    collided in 630 measured corpus cases. See ``_power_action_id``.

    Movement (spec §3): ``move:<enemy>`` / ``move_strike:<enemy>:<xmlid>`` are
    the RUNNING aliases (``mode="running"``); other modes encode the mode as
    ``move:<mode>:<enemy>`` / ``move_strike:<mode>:<enemy>:<xmlid>`` AND carry
    it on the ``mode`` field for the resolver.
    """
    action_id: str
    kind: str
    target_id: str | None
    power_xmlid: str | None
    power_name: str | None
    summary: str
    # Engine-side handle; only populated for attack/strike kinds.
    _attack_view: Any = None
    # The ``MartialManeuverView`` a ``maneuver`` offer names --- the same kind
    # of handle as ``_attack_view``, so the resolver acts on the maneuver the
    # menu described rather than looking one up again. None for every other
    # kind.
    _maneuver_view: Any = None
    # The `weapons.Weapon` a ``disarm`` / Takeaway ``maneuver`` /
    # ``pick_up_weapon`` offer names: which object in which hand (or on which
    # spot of ground). None for every other kind.
    _weapon: Any = None
    # The actor's OWN weapon a ``maneuver`` offer is made with (6E2 p.92,
    # p.99): the ``AttackPower`` of a hand-to-hand weapon in his hand. None
    # for a barehanded maneuver and every other kind.
    _wielded: Any = None
    # The (OCV, DCV, needs) an ``attack`` offer's summary prints in
    # `to_hit_phrase`, so `restate_to_hit` can put the rolled numbers in
    # their place. None on every offer that prints no to-hit.
    _to_hit_shown: tuple[int, int, int] | None = None
    # Movement spec §3: the movement mode for move / move_strike kinds
    # (running | leaping | flight | teleportation | swimming | tunneling).
    # None for non-movement actions. Defaults to "running" for the bare
    # ``move:<enemy>`` / ``move_strike:<enemy>:<xmlid>`` running aliases.
    mode: str | None = None
    # The summary a "judged" page prints in its place (CombatTemplate.
    # page_knowledge): set only on an offer whose `summary` interpolates an
    # ENEMY's sheet number (today the `attack` offer's "vs DCV n -- needs
    # m-"). The enumerator does not know the template, so it states both and
    # `Brief` picks. None means the summary carries nothing of his sheet.
    judged_summary: str | None = None
    # Mind Control's ORDER (`mental/mind_control.ORDERS`), or a Mental
    # Illusion's ILLUSION (`mental/mental_illusion.ILLUSIONS`, by name): the
    # book names either before the roll and it sets the level needed (6E1
    # p.253, p.248), so it is part of the offer, not something chosen after.
    # None for every other kind.
    order: str | None = None
    # True when this action is aimed at TERRAIN (a wall/construct) rather than
    # a combatant. Terrain offers led the action list -- six of the first six
    # entries in a 21-action menu -- while "Flight toward <enemy>" sat at #18,
    # so the picker spent 8 of 19 real actions demolishing scenery. Used for
    # PRESENTATION ORDER only; the legal set is unchanged.
    targets_construct: bool = False
    # Perception §2 (tier-2): set when this is an HtH offer kept against an
    # enemy the actor is adjacent to but does NOT perceive (occluded / invisible
    # / hidden). The resolver applies the ½ OCV / ½ DCV blind-combat penalty
    # (negated by Combat Sense) — Task 2. False for every perceived offer.
    blind: bool = False
    # AN AREA'S CATCH (`area_attack.mark_area_catches`): everyone standing
    # in the area as aimed now, and of them, the actor's own side (himself
    # included). Set by the loop, which has the map; empty for every offer
    # that is not an Area attack. Doctrine will not fire through its own
    # side (Peter, 2026-11-27); a model seat reads the names on the summary.
    _area_catches: tuple = ()
    _area_allies: tuple = ()
    # Repositioning §2: for a ``reposition_strike`` (offensive: move to a LoS-
    # clear vantage and fire) / ``reposition`` (defensive: break contact), the
    # engine ``Position`` destination as an (x, y, z) tuple. Enumeration computes
    # it (via ``nearest_visible_point`` / ``nearest_hidden_point``); the resolver
    # consumes it (no recompute → no drift). A ``dive_for_cover`` reaction
    # carries its destination here too (`loop/reactions.dive_destination`,
    # 6E2 p.85), with its mode on ``mode``. None for every other kind.
    reposition_dest: tuple[float, float, float] | None = None
    # Spec §7: for a ``reposition_push``, the extra metres bought by Pushing
    # the movement power and the END that costs. Both 0 for every other kind.
    # push_move_m is DERIVED from the cost engine's active_cost — see
    # ``push_move_metres`` — never a constant.
    push_move_m: float = 0.0
    push_end: int = 0
    # A choice the SEAT completes (`adjustments.CharacteristicChoice`): a
    # Variable Effect Drain or Aid picks which characteristics each use
    # affects (6E1 p.142-143). The offer stands for every legal pick, and the
    # seat answers ``<action_id>=A+B``; `loop.chooser.validate_choice` holds
    # the answer to the rule. The bare id is NOT an answer. None for every
    # offer that is complete as offered.
    choice: Any = None
    # Climbing: the wall this climb is against. None for every other kind.
    climb_wall_id: str | None = None
    # Sweep / Multiple Attack: the enemies this offer names, in shot order.
    # Enumeration decides who is in Reach and quotes the OCV for exactly
    # that many; the resolver strikes these and no others. It used to
    # rebuild the list from the whole roster, so a Sweep offered against
    # "the 2 of 3 enemies in reach" also struck the man 64 m away, at the
    # three-target penalty. Same rule as ``reposition_dest``: enumeration
    # computes it, the resolver consumes it, nothing recomputes. Empty for
    # every other kind.
    target_ids: tuple[str, ...] = ()


# Pushing a Power adds up to +10 Active Points at 1 END per Character Point
# (6E2 p133). PUSH_END is that END cost; PUSH_ACTIVE_POINTS is the RAW cap.
PUSH_ACTIVE_POINTS = 10
PUSH_END = 10


def push_move_metres(cap) -> float:
    """Extra metres a Push buys on this movement mode, or 0.0 when the mode
    cannot be pushed.

    The metres come OFF THE COST ENGINE: ``metres_per_point = combat_m /
    active_cost``, both computed by the engine, divided here. A hardcoded
    metres-per-point would be hand-rolled cost math in a consumer, which the
    north star forbids.

    Returns 0.0 — meaning "no push offer" — when ``active_cost`` is missing,
    zero, negative or non-numeric. That covers the characteristic-derived
    modes (RUNNING / LEAPING), which have no power to read a cost from; a
    guessed constant for them would be exactly the forbidden thing.
    """
    try:
        active_cost = float(getattr(cap, "active_cost", None))
        combat_m = float(getattr(cap, "combat_m", 0.0))
    except (TypeError, ValueError):
        return 0.0
    if active_cost <= 0.0 or combat_m <= 0.0:
        return 0.0
    return PUSH_ACTIVE_POINTS * (combat_m / active_cost)


def cover_where_he_stands(scene: Any, at: Any, threats: dict[str, Any]) -> int:
    """The best cover level (0-4) he has where he stands, against any of
    ``threats`` (``{id: position}``); 0 with no threats.

    Cover is a fact about the target against one shooter (6E2 p.43), so this
    is the best of his levels against each. One computation, two callers
    who pass DIFFERENT threats. RULING: the menu passes every live enemy, to
    withhold cover no better than what he has (its existing behaviour);
    `squads.order_fit` passes only the enemies he perceives, because its
    answer is shown to his seat and an unseen man must not move it. So the
    two can disagree when he cannot see somebody, by design.
    """
    from kirby_world.cover import compute_cover_level

    return max(
        (compute_cover_level(
            shooter_pos=t, target_pos=at,
            target_is_prone_or_diving=False, scene=scene,
        ) for t in threats.values()),
        default=0,
    )


def is_down(c: HeroCombatant) -> bool:
    """KO'd at STUN ≤ 0; unconscious / dying at BODY ≤ 0 per 6E2 p106-107.

    Used by both this module (gate enumeration) and the driver loop
    (skip phases for downed combatants, detect win condition).
    """
    return (c.state.current_stun <= 0 or c.state.current_body <= 0
            # A minor NPC dead by rule (6E2 p.119-120; `mooks.py`).
            or bool(getattr(c.state, "dead_by_minor_rule", False)))


def _biggest_attack_dice(c: HeroCombatant) -> float:
    """The combatant's heaviest single-attack damage, in dice — the max of
    their enumerated attacks' damage_dice and their bare STR strike (STR/5).
    A blunt threat proxy; we don't resolve type (the matchup nudge is a
    heuristic, not a damage calc). Single-sourced here so both the matchup
    consumer's situation summary and the defensive-reposition gate use one calc."""
    attack_dice = [float(getattr(a, "damage_dice", 0) or 0) for a in c.attacks]
    st = c.combat_stats()
    str_strike = float(getattr(st, "str_", 0) or 0) / 5.0
    return max(attack_dice + [str_strike] + [0.0])


def _is_fragile_vs(actor: HeroCombatant, enemy: HeroCombatant) -> bool:
    """The ``kite_grapple`` matchup predicate: is ``actor`` the faster-but-fragile
    side vs ``enemy`` — a heavier hitter it should AVOID trading blows with, kiting
    away / using Dodge + grapple-throws instead?

    True when ALL hold (the matchup math ``_build_matchup_lines`` renders, lifted
    here so the defensive-reposition enumeration reuses it without duplicating the
    threat calc — repositioning §2):
      * ``actor`` acts more often (SPD higher, or SPD tie + higher DEX);
      * ``enemy``'s heaviest hit, net of the actor's worst-case defense, is
        ≥ ~30 % of the actor's STUN in ONE blow (one hit ≥ ⅓ of your STUN);
      * the actor has a Dodge or a throw maneuver to spend that speed edge on.

    Fail-open: any error reading a view → not fragile (no defensive nudge)."""
    try:
        a_st = actor.combat_stats()
        e_st = enemy.combat_stats()
        a_def = min(a_st.pd + a_st.rpd, a_st.ed + a_st.red)  # worst-case defense
        a_stun = max(1, int(a_st.max_stun))
        faster = (a_st.spd > e_st.spd) or (
            a_st.spd == e_st.spd and a_st.dex > e_st.dex
        )
        # Their heaviest hit, net of your worst-case defense (normal-attack
        # STUN ≈ dice × 3.5). A blunt proxy for "how hard do they hit you".
        e_net = max(0.0, _biggest_attack_dice(enemy) * 3.5 - a_def)
        fragile = (e_net / a_stun) >= 0.30  # one hit ≥ ~⅓ of your STUN
        try:
            mv = actor.maneuver_view()
        except Exception:  # noqa: BLE001
            mv = []
        has_dodge = any(getattr(m, "is_dodge", False) for m in mv)
        has_throw = any(getattr(m, "target_falls", False) for m in mv)
        return bool(faster and fragile and (has_dodge or has_throw))
    except Exception:  # noqa: BLE001 — never break enumeration over the predicate
        return False


# ── shared capability predicates ─────────────────────────────────────────────
# These are the single-source-of-truth predicates for enumerate_actions and
# for whatever renders a terrain summary for a chooser. Both call sites MUST
# use these helpers so the capability logic can't drift.


def forcewall_power(hero: Any) -> Any | None:
    """Return the first FORCEWALL power on ``hero``, or None.

    Scans ``hero.powers``; callers should NOT inline this scan — use
    this helper so a XMLID spelling change only needs updating here.
    """
    for p in (getattr(hero, "powers", None) or []):
        if (getattr(p, "xmlid", "") or "").upper() == "FORCEWALL":
            return p
    return None


def _reallocate_summary(framework: str, reserve: float, drawn: float,
                        on: Any, off: list[str], *, names: dict[str, str],
                        kinds: dict[str, str], points: dict[str, float],
                        kept_on: dict[str, list[str]]) -> str:
    """A `reallocate` offer in words: which slots it turns on, by name, each
    fixed or variable and what it draws; which it turns off; and what a
    slot turning off takes down with it (6E1 p.400)."""
    def _named(sid: str) -> str:
        return names.get(sid) or sid

    text = (f"Switch {framework} ({reserve:.0f}-point reserve) to: "
            + (", ".join(f"{_named(sid)} ({kinds.get(sid, 'fixed')}, "
                         f"{points[sid]:.0f} pts)" for sid in on)
               or "nothing on")
            + f"; draws {drawn:.0f} of {reserve:.0f}")
    if off:
        text += "; switches off " + ", ".join(_named(sid) for sid in off)
        ends = [f"{what} ({_named(sid)})" for sid in off
                for what in kept_on.get(sid, ())]
        if ends:
            text += (" --- which ends " + ", ".join(ends)
                     + ": a Constant power stops when its slot loses the "
                       "reserve (6E1 p.400)")
    return text


def _multipower_offers(actor: Any, fw_views: list, *, actions: list,
                       alive_enemies: list, kept_up_items: Any) -> list["LegalAction"]:
    """The reallocate offers for each OPENED Multipower of ``actor``.

    A Multipower with a variable slot gets ONE offer, ``reallocate_slots:
    <fw>:split``, which a seat completes with points per slot
    (`framework.SplitChoice`, 6E1 p.402-404), carrying neutral presets
    (`split_menu`). One with only fixed slots keeps whole-set offers, each a
    complete id with every slot named at its full Active Points or off.

    A framework not yet opened (no `slot_points` entry) is offered nothing:
    stating the first split is part of setting up the fight, not a re-split,
    and the resolver refuses a re-split of it.
    """
    from kirby_combat.framework import slot_points_for
    from kirby_combat.split_menu import split_offer

    out: list[LegalAction] = []
    for fv in fw_views:
        if fv.kind != "multipower":
            continue
        current = slot_points_for(actor, fv.framework_id)
        if current is None:
            continue
        if any(sl.variable for sl in fv.slots):
            # THE PRICED VIEW (R10): the presets and the summary read each
            # slot's ladder, and the choice holds an answer to it. Only THIS
            # framework is priced, so a ladder error in another one cannot
            # take the menu away; an error pricing this one still raises.
            choice, summary = split_offer(
                actor.priced_framework(fv.framework_id), current,
                actor.state.standing_splits.get(fv.framework_id, ()))
            # NO "DON'T DISARM HIM" GUARD HERE (spec §5.3). It existed
            # because a first-on-menu fallback took the first switch it
            # saw; this offer has no answerable id of its own, so a chooser
            # must state a split, and everything into Flight to get away is
            # a legal and sometimes smart one.
            out.append(LegalAction(
                action_id=f"reallocate_slots:{fv.framework_id}:split",
                kind="reallocate", target_id=None,
                power_xmlid=fv.xmlid, power_name=fv.name,
                summary=summary, choice=choice,
            ))
        elif fv.slots:
            out.extend(_fixed_set_offers(
                actor, fv, current, actions=actions,
                alive_enemies=alive_enemies, kept_up_items=kept_up_items))
    return out


def _fixed_set_offers(actor: Any, fv: Any, current: dict, *, actions: list,
                      alive_enemies: list, kept_up_items: Any) -> list["LegalAction"]:
    """Whole-set offers for a Multipower whose slots are all fixed (6E1
    p.402-403: each on at its full Active Points or off).

    Each id is a completed split (``reallocate_slots:<fw>:split=<sid>@<AP>
    +...``) the resolver holds to the rule like any other answer.
    """
    from kirby_combat.framework import SPLIT_AT, SPLIT_JOIN, SPLIT_SUFFIX

    # WHAT THE RESERVE CAN ACTUALLY PAY FOR. This used to name every slot in
    # one id and let the resolver refuse it: Power Lad's five 44-45 point
    # slots against a 45-point reserve draw 224, so the resolver refused it
    # with `ReserveExceeded` every time. He chose it 152 times in one fight
    # and the O.K. Corral ran to `max_turns` undecided --- the menu offering
    # what the engine rejects, for ever. 6E1 p.402 makes the reserve the
    # total a Multipower's slots may draw AT ONCE.
    from kirby_combat.split_menu import whole_sets

    reserve = int(fv.reserve_or_pool)
    from kirby_combat.framework import slot_max_points

    _points = {sl.slot_id: slot_max_points(sl) for sl in fv.slots}

    # Everything at once when the reserve is generous enough, else one offer
    # per slot he can actually switch TO (`split_menu.whole_sets`, shared
    # with the opening's presets). A Multipower of ONE fixed slot has one
    # whole set, so it also gets the empty one: on and off are its only two
    # splits, and an opening may leave it off (R13, 6E1 p.402-403).
    _sets = whole_sets(fv)
    if len(fv.slots) == 1:
        _sets.append(())
    # A FIGHTER HOLDING NOTHING HAS ONE THING WORTH DOING: pick up
    # something that fights. At the O.K. Corral Power Lad --- whose
    # claws are a slot that was not switched on, so he had no attack
    # offers and no tactic matched --- shuffled his own powers for two
    # hundred and eighty-nine Phases while one cowboy aimed at him. The
    # signal is "nothing on this MENU can attack", not "the build has no
    # attacks": his claws are gated off the menu while their slot draws
    # nothing. (A single "everything" set has nothing to order.)
    if not any(a.kind in _ATTACKING_KINDS for a in actions):
        _attackish = {sl.slot_id for sl in fv.slots if sl.kind == "attack"}
        _sets.sort(key=lambda st: 0 if _attackish.intersection(st) else 1)

    # AND IT MUST CHANGE SOMETHING: Power Lad once reallocated to the slot
    # he already had, 152 times, for 289 Phases.
    _live = {sid for sid, pts in current.items() if pts > 0}

    # AND IT MUST NOT DISARM HIM --- kept for fixed-only Multipowers only
    # (spec §5.3). These offers are complete ids a first-on-menu fallback can
    # still pick, and that fallback, with his claws on and enemies up, took
    # the first switch it saw and put his only weapon down; next Phase he
    # switched back. ARMED MEANS "CAN HIT SOMEBODY ON THIS MENU", not "owns
    # a weapon" (PeterB: "powerlad can also superleap"): with nobody in
    # reach, trading claws for legs is what a Multipower is for.
    _attack_slots = {sl.slot_id for sl in fv.slots if sl.kind == "attack"}
    _armed_now = any(a.kind in _ATTACKING_KINDS for a in actions)

    # WHAT EACH SLOT IS, BY NAME, and what keeps going on it: 6E1 p.400
    # takes down a Constant power whose slot loses the reserve, so a switch
    # that ends a Darkness field or an Image he is keeping up says so.
    _slot_name = {sl.slot_id: sl.name for sl in fv.slots}
    _slot_kind = {sl.slot_id: "fixed" for sl in fv.slots}
    from kirby_combat.kept_up import KeptKind
    from kirby_combat.upkeep import framework_slot

    _kept_on: dict[str, list[str]] = {}
    for _item in kept_up_items or ():
        _src = (darkness_power if _item.kind is KeptKind.DARKNESS
                else images_power)(build_in_play(actor))
        _where = framework_slot(actor, _src) if _src is not None else None
        if _where is not None and _where[0] == fv.framework_id:
            _kept_on.setdefault(_where[1], []).append(
                "a Darkness field" if _item.kind is KeptKind.DARKNESS
                else "an Image")

    out: list[LegalAction] = []
    for _set in _sets:
        if set(_set) == _live:
            continue
        if (alive_enemies and _armed_now and _attack_slots
                and not (set(_set) & _attack_slots)):
            continue
        tail = SPLIT_JOIN.join(f"{sid}{SPLIT_AT}{_points[sid]}" for sid in _set)
        out.append(LegalAction(
            action_id=(f"reallocate_slots:{fv.framework_id}:"
                       f"{SPLIT_SUFFIX}={tail}"),
            kind="reallocate",
            target_id=None,
            power_xmlid=fv.xmlid,
            power_name=fv.name,
            summary=_reallocate_summary(
                fv.name, reserve, sum(_points[sid] for sid in _set), _set,
                sorted(_live - set(_set)), names=_slot_name, kinds=_slot_kind,
                points=_points, kept_on=_kept_on,
            ),
        ))
    return out


def barrier_not_built(power: Any) -> list[str]:
    """What on a Barrier changes how it lasts and is not carried out here.

    6E1 p.170: a Barrier he must keep up takes the Limitation Costs Endurance
    (to maintain; -1/2), and p.374: such a power costs END every Phase and
    switches off when he is Stunned or Knocked Out. Raised as a plain Barrier
    it would stand until destroyed, which is the thing that Limitation was
    taken to give up. No Barrier in the corpus carries it (2026-11-12), so it
    is refused rather than built.
    """
    from kirby_combat.power_modifiers import _find

    if power is not None and _find(power, "COSTSEND") is not None:
        return ["Costs Endurance (to maintain) on a Barrier (6E1 p.170, p.374)"]
    return []


def darkness_power(hero: Any) -> Any | None:
    """Return the first DARKNESS power on ``hero``, or None.

    Scans ``hero.powers``; callers should NOT inline this scan — use
    this helper so a XMLID spelling change only needs updating here.
    """
    for p in (getattr(hero, "powers", None) or []):
        if (getattr(p, "xmlid", "") or "").upper() == "DARKNESS":
            return p
    return None


def images_power(hero: Any) -> Any | None:
    """Return the first IMAGES power on ``hero``, or None (sense-affecting §3,
    the create-decoy enumeration gate).

    Scans ``hero.powers``; callers should NOT inline this scan — use this helper
    so a XMLID spelling change only needs updating here (mirror of
    ``darkness_power`` / ``forcewall_power``).
    """
    for p in (getattr(hero, "powers", None) or []):
        if (getattr(p, "xmlid", "") or "").upper() == "IMAGES":
            return p
    return None


def ranged_damaging_attacks(attacks: list[Any]) -> list[Any]:
    """Return the subset of ``attacks`` that are ranged, damaging,
    and non-mental — the same capability filter used by both the
    rapid_fire construct enumeration (Task 4) and the terrain-summary
    autofire nudge (Task 9).

    Predicate: damage_dice > 0, `is_ranged` (a Line Of Sight attack has no
    metres and is ranged, 6E1 p.130), xmlid NOT in _MENTAL_ATTACK_XMLIDS.  The
    mental exclusion matters because constructs are physical objects that do
    not have Mental Defense.
    """
    return [
        ap for ap in attacks
        if (ap.damage_dice or 0) > 0
        and ap.is_ranged
        and (ap.xmlid or "").upper() not in _MENTAL_ATTACK_XMLIDS
    ]


#: The names the menu puts on the standard maneuvers anyone may make
#: (`LegalAction.power_name`). Named once, here, because a player's Held
#: Action order names its action by these (`loop.reactions.nameable_powers`).
GRAB_NAME = "Grab"
TRIP_NAME = "Trip"
MOVE_BY_NAME = "Move-By"
MOVE_THROUGH_NAME = "Move-Through"
STANDARD_MANEUVER_NAMES = (GRAB_NAME, TRIP_NAME, MOVE_BY_NAME, MOVE_THROUGH_NAME)

#: PR-50: Interaction Skills as social-combat actions (APG p32), by skill
#: xmlid: (offer kind, the name the menu gives it).
INTERACTION_SKILLS = {
    "CHARM": ("charm", "Charm"),
    "PERSUASION": ("persuasion", "Persuasion"),
    "CONVERSATION": ("conversation", "Conversation"),
    "TRADING": ("trading", "Trading"),
}


def _friendly(c: HeroCombatant) -> str:
    return getattr(c.hero, "name", None) or c.id


@dataclass(frozen=True)
class PhysicalEntangleState:
    """The actor's own live physical Entangle, read off its combatant row
    (spec 2026-08-31). ``pd``/``ed`` are the ENTANGLE's defenses (escape
    damage soaks against them, 6E1 p216)."""
    body: int
    pd: int
    ed: int
    no_teleport: int
    takes_no_damage: bool


@dataclass(frozen=True)
class MentalParalysisState:
    """The actor's own live Mental Paralysis (6E1 p.217), a separate Entangle
    from any physical one. ``md`` is its Resistant Mental Defense, which an
    EGO or Mental Blast escape must get through."""
    body: int
    md: int


def _cover_midpoint(wall) -> tuple[float, float, float]:
    """The representative point of a cover feature --- its segment's middle.

    A wall is a line, not a spot, so "how far is that cover" needs one
    point to measure to. The midpoint is the same one `scene/cover.py`
    uses when it picks the nearest blocking wall, so the distance a menu
    quotes and the cover the rules compute refer to the same place.
    """
    a, b = wall.segment
    return ((a.x + b.x) / 2.0, (a.y + b.y) / 2.0, (a.z + b.z) / 2.0)


def _multi_attack_ocv(base_ocv: int, count: int) -> int:
    """The single OCV every shot of a `count`-attack sequence is taken at.

    STATE THE NUMBER, NOT THE RULE. A single-attack offer reads "(1d6K,
    OCV 5)" -- an absolute figure a reader can compare. A Multiple Attack
    used to read "cumulative -2 OCV per additional target", which is the
    same information only if the reader does the arithmetic. Anything
    choosing between the two was comparing a number against a rule.

    This was a LADDER ("5/3/1") until 2026-09-07, because the resolver
    charged one. 6E2 p.73 charges (N-1) x -2 on every roll instead, so
    there is one number to quote and the menu quotes it. Kept delegating
    to `MultipleAttack.compute` so the offer and the resolution cannot
    drift apart again.
    """
    from kirby_combat.actions.multiple_attack import MultipleAttack

    return MultipleAttack.compute(
        base_ocv=base_ocv, num_targets=max(1, count)).per_shot_ocv[0]


#: EVERY kind ``enumerate_actions`` can put on a menu.
#:
#: DECLARED, NOT DERIVED, and that is the point. Three of the offers below
#: build their kind from a VARIABLE rather than a literal --- ``kind =
#: "sweep" if is_hth else "multiple_attack"``, the interaction-skill loop,
#: and the climb loop --- so a scan matching ``kind="..."`` sees 51 of them
#: and misses eight. A test asserting "every offered kind has a resolver"
#: passed for a while against that incomplete set, and the gap only
#: surfaced when a real fight spent 27 of 31 Phases picking
#: ``multiple_attack`` and having it skipped.
#:
#: So the list lives here, by hand, and ``tests/loop/test_run.py`` checks
#: the resolver registry against it. Adding an offer means adding its kind
#: here, which is a deliberate step rather than something an AST walk can
#: quietly get wrong.
ALL_ACTION_KINDS = frozenset({
    "aid", "attack", "attack_construct", "block", "charm", "climb",
    "climb_fast", "conversation", "coordinate", "darkness_zone", "disarm",
    "drop_darkness", "drop_image",
    # Desolidification on and off (`desolidification`, 6E1 p.190; 6E2 p.18).
    "desolidify", "drop_desolid",
    # Invisibility on and off (`switched_powers`, 6E1 p.239; 6E2 p.18).
    "turn_invisible", "drop_invisible",
    "disengage",
    "dispel", "dodge", "drain", "entangle", "escape_attack", "escape_ego",
    "escape_str",
    "escape_teleport", "flash", "force_wall", "grab", "haymaker", "heal",
    "hide", "hold", "image_decoy", "maneuver", "mental_blast",
    "mind_scan", "move_to_cover", "opening_split",
    "mental_entangle", "mental_illusion", "mind_control", "move", "move_by",
    "move_strike", "move_through", "multiple_attack", "persuasion",
    "pickup", "pick_up_weapon", "presence_attack", "presence_attack_group", "push",
    # `holster`, `reload` (offered by the loop, which knows grips and ammunition)
    "draw_weapon", "fast_draw_weapon", "holster_weapon", "fast_holster_weapon",
    "drop_weapon", "reload", "fast_reload",
    # `actions.clip_offers` (the loop's, and ``pick_up_clip`` enumeration's)
    "take_clips", "hand_clip", "pick_up_clip", "unload",
    # `truce` (offered by the loop, which knows who has said what)
    "offer_truce", "accept_truce",
    "rapid_fire", "reallocate", "reconfigure_vpp", "recover",
    "release_held", "reposition", "reposition_push", "reposition_strike",
    "stabilize", "stand_up",
    "reposition_vantage", "set", "spread", "strike", "sweep", "telepathy",
    "throw", "throw_object", "trading", "trip",
    "change_identity", "change_identity_instant",
    # Offered by `autofire_offers.autofire_offers` (6E2 p.42-43).
    "autofire", "autofire_spray",
    # Offered by `actions.brace.brace_offers` (6E2 p.60), which the loop
    # adds to this menu: it knows whether he has moved or is braced.
    "brace",
    # Offered by `self_destruct.self_destruct_offers` (squad tactics spec 7).
    "self_destruct",
    # Offered by `standing_areas.standing_offers` (6E1 p.321), which the
    # loop runs over this menu.
    "raise_damage_shield",
    # Offered by `half_phase_offers` (6E2 p.24; 6E1 p.422) and
    # `entangle_offers` (6E1 p.216-217), which the loop adds to this menu.
    "half_move", "snap_out_of_rage", "attack_entangle",
})

#: What a Grabbed man may NOT do.
#:
#: RULING F16 (controller, from the book): by default he uses NO Combat or
#: Martial Maneuver other than Strike unless the GM permits (6E2 p.66),
#: since they need a freedom of movement the hold takes away; 6E2 p.56's
#: table lists Dodge, Block, Set and Brace among the Combat Maneuvers, so
#: they go with the rest, and so does Rolling With A Punch (6E2 p.88, an
#: optional maneuver). His own attacks (`attack`) and Strike stay; so does
#: breaking out (`escape_*`).
#:
#: RULING F17 (controller, from the book): he cannot use any form of
#: movement while Grabbed (6E2 p.63), so every movement kind is
#: refused, and so is any offer that moves him first (`reposition_dest`).
#: The page adds that Teleportation lets a man escape most Grabs; the engine
#: has no Teleport-out-of-a-Grab escape (`escape_teleport` is the Entangle's,
#: 6E1 p.216), and a Teleport MOVE would leave him away and still held, so
#: it is refused too until that escape is built (a Known limit).
#:
#: RULING (fix round 5): the page's other default -- against third parties
#: only attacks the hold leaves free -- is not gated, since the engine does
#: not know which limbs a power uses; his 1/2 OCV against them stands
#: (`grappling.grab_cv`).
HELD_MAN_REFUSED_KINDS = frozenset({
    # maneuvers that attack
    "grab", "trip", "disarm", "haymaker", "move_by", "move_through",
    "move_strike", "reposition_strike", "multiple_attack", "rapid_fire",
    "sweep", "throw", "push",
    # the other Combat Maneuvers (F16), on his Phase and as Aborts
    "dodge", "block", "set", "brace", "roll_with_punch",
    # movement (F17)
    "move", "half_move", "disengage", "reposition", "reposition_vantage",
    "reposition_push", "move_to_cover", "climb", "climb_fast",
    "dive_for_cover",
})


def _a_plain_strike(offer: "LegalAction") -> bool:
    """A martial maneuver whose only effect is damage: a Strike (6E2 p.66).
    It must deal damage, and do nothing else besides."""
    from kirby_combat.actions.maneuver_effects import ManeuverDamage, decode_maneuver

    mv = offer._maneuver_view
    if mv is None:
        return False
    e = decode_maneuver(mv)
    return e.damage is not ManeuverDamage.NONE and not (
        e.grab or e.disarm or e.grab_weapon or e.shove or e.crush
        or e.fmove or e.target_falls or e.actor_falls
        or e.flash_sense or e.must_follow)


def refused_while_held(offer: "LegalAction") -> bool:
    """Whether a Grabbed man may not take ``offer`` (F16, F17)."""
    return (offer.kind in HELD_MAN_REFUSED_KINDS
            or offer.reposition_dest is not None
            or (offer.kind == "maneuver" and not _a_plain_strike(offer)))


def held_man_menu(menu: list["LegalAction"]) -> list["LegalAction"]:
    """``menu`` as a Grabbed man may use it (`refused_while_held`)."""
    return [o for o in menu if not refused_while_held(o)]


#: Kinds that mean "this offer hits somebody". Used to tell a fighter who
#: has no way to fight from one who simply has not been offered his best
#: option yet.
_ATTACKING_KINDS = frozenset({
    "attack", "strike", "move_strike", "move_by", "move_through",
    "multiple_attack", "rapid_fire", "sweep", "haymaker", "push",
    "mental_blast", "maneuver", "throw", "throw_object",
    "autofire", "autofire_spray",
})


#: How close is "the same place". A JUDGEMENT: 6E has no rule about two
#: characters in one space because it assumes a hex map. Half a metre is
#: near enough that a man walking there would be walking into somebody.
_SAME_SPACE_M = 0.5


#: Headings tried when looking for a way out, as degrees off "straight
#: away from the enemies' centroid". Straight away comes first so it wins
#: every tie: it is the honest answer on open ground, and the fan only
#: matters when something is in the way. Nothing behind ±150° --- past
#: that the actor is running back through the people they are fleeing.
_DISENGAGE_HEADINGS_DEG = (0, -30, 30, -60, 60, -90, 90, -120, 120, -150, 150)

#: How much further from the enemy a disengage must actually get you
#: before it is worth offering. Below a metre nobody has broken off ---
#: they have shuffled, and an offer that says otherwise is a trap a
#: chooser will take again next Phase.
_DISENGAGE_MIN_GAIN_M = 1.0


#: 6E2's attack roll: 3d6 <= OCV + 11 - DCV.
BASE_TO_HIT = 11


def _to_hit_number(ocv: int, enemy) -> int:
    """What this attack must roll under, on 3d6.

    THE BASELINE OFFER SAID THE LEAST OF ANY OF THEM. `attack` is taken
    nine times in ten by every chooser measured, and it read "OCV 7" with
    no target number --- while every alternative quoted a CV modifier.
    A -2 OCV is uncomparable without the number it modifies: -2 off a
    comfortable 14- is a different decision from -2 off a marginal 9-.

    Situational modifiers (cover, range, a maneuver) are NOT folded in.
    They belong to the offer that causes them and are quoted there; this
    is the number they modify.
    """
    return int(ocv) + BASE_TO_HIT - int(enemy.combat_stats().dcv)


def to_hit_phrase(ocv: int, dcv: int, needs: int) -> str:
    """The attack offer's "OCV X vs DCV Y -- needs N- on 3d6". One phrase,
    written here and only here, so `restate_to_hit` replaces exactly what the
    offer printed."""
    return f"OCV {ocv} vs DCV {dcv} \u2014 needs {needs}- on 3d6"


def judged_to_hit_phrase(ocv: int) -> str:
    """The same, on a page that keeps the enemy's sheet to itself."""
    return f"OCV {ocv} vs his DCV"


def restate_to_hit(offer: "LegalAction", *, ocv: int, dcv: int,
                   needs: int) -> "LegalAction":
    """The offer with the to-hit the roll will USE printed in place of the
    sheet's (RULING F14; size-rereview3.md B7).

    Enumeration holds no session, so it prints the sheet: his OCV against
    the enemy's DCV. The loop, which has the fight, restates it from the
    door's own fold (`loop.resolvers.shown_to_hit`): a held man at half OCV
    was shown "needs 15-" and rolled against 11-. Raises when the offer does
    not carry the phrase it is said to, rather than leaving the sheet's
    number standing.
    """
    from dataclasses import replace

    if offer._to_hit_shown is None:
        raise ValueError(f"{offer.action_id}: prints no to-hit to restate")
    was_ocv, was_dcv, was_needs = offer._to_hit_shown
    old, new = to_hit_phrase(was_ocv, was_dcv, was_needs), to_hit_phrase(ocv, dcv, needs)
    if old not in offer.summary:
        raise ValueError(f"{offer.action_id}: summary lacks {old!r}")
    judged = offer.judged_summary
    if judged is not None:
        old_j = judged_to_hit_phrase(was_ocv)
        if old_j not in judged:
            raise ValueError(f"{offer.action_id}: judged summary lacks {old_j!r}")
        judged = judged.replace(old_j, judged_to_hit_phrase(ocv))
    return replace(offer, summary=offer.summary.replace(old, new),
                   judged_summary=judged, _to_hit_shown=(ocv, dcv, needs))


def _friendly_id(combatant_id: str) -> str:
    """A readable name for an id, when only the id is in hand."""
    return (combatant_id or "").replace("_", " ").title() or "your attacker"



#: The Damage Classes a Spread offer gives up, for as much OCV (6E2 p.50).
SPREAD_DCS = 2


def _ruling_for(actor):
    from kirby_combat.damage_classes import ruling_for

    return ruling_for(actor)


def dice_label(attack) -> str:
    """The dice an attack rolls, as an offer states them: ``2½d6+1K``.

    Whole dice, the half die, the pip, and K(illing) or N(ormal) -- the same
    four fields ``resolution/damage.py`` rolls, so the page and the roll
    cannot disagree. Writing only ``damage_dice`` offered a 2½d6 attack as
    "2d6" and a 0d6+1 one as "0d6K".
    """
    return (f"{attack.damage_dice or 0}{'½' if attack.half_die else ''}d6"
            f"{'+1' if attack.plus_one else '-1' if attack.minus_one else ''}"
            f"{'K' if attack.damage_type == 'killing' else 'N'}")


def enumerate_actions(
    actor: HeroCombatant,
    enemies: list[HeroCombatant],
    *,
    has_scene: bool = False,
    constructs: list[Construct] | None = None,
    distances: dict[str, float] | None = None,
    movement: list[Any] | None = None,
    scene: Any = None,
    held_target_ids: frozenset[str] | None = None,
    grabbed_by: str | None = None,
    block_mental_powers: bool = False,
    open_held_action_ids: list[str] | None = None,
    blocked_lockout_ids: frozenset[str] | None = None,
    allow_coordinate: bool = True,
    actor_holding: bool = False,
    held_construct_id: str | None = None,
    sight: "Sight",
    kept_up_items: list | None = None,
    decoy_targets: list[tuple[str, str]] | None = None,
    slot_allocation: dict[str, tuple] | None = None,
    extra_attacks: list | None = None,
    physical_entangle: PhysicalEntangleState | None = None,
    mental_paralysis: MentalParalysisState | None = None,
    can_abort: bool = True,
    spent_charges: dict[str, int] | None = None,
    reserve_end_left: int | None = None,
    allies: list[HeroCombatant] | None = None,
    prone: bool = False,
    weapons: Any = None,
    block_follow_ups: frozenset[str] | None = None,
    haymaker_pending: bool = False,
    stabilized: frozenset[str] | None = None,
) -> list[LegalAction]:
    """Return the legal action menu for ``actor`` this phase.

    Empty list when the actor is KO'd / dying. Otherwise:
      * one Attack action per (alive enemy × actor's available
        attack power).
      * one Strike action per alive enemy (unarmed, STR/5 dice) if
        the actor has STR ≥ 5 and isn't already enumerating a
        HANDTOHANDATTACK / HA via ``actor.attacks``.
      * one Dodge action.
      * one Set action.
      * one Recover action when the actor is below half STUN --- the
        same rung `kirby_combat.health.classify_health` calls "wounded",
        read through `health.stun_percent` so there is one expression of
        the number --- or low on END (<⅓ END). Deliberately the STUN rung
        and not the whole ladder: the ladder also calls a man at 0 BODY
        critical, and 6E2 p.129 prices a Recovery in STUN and END.
      * (PR-9) one ``move`` action per alive enemy when
        ``has_scene=True`` — the driver will read positions and
        step toward the chosen target.

    ``slot_allocation``: per-framework allocation. Maps
    ``framework_id -> framework.Allocation`` (``reserve, used,
    active, slot_costs, points``). When provided:
      * a slot with no points (not in ``active``) is skipped
        (6E1 p.400, p.402-404): the split was checked against the reserve
        when it was made, so no remainder is computed here.
      * None / missing → no gate (all slots offered; existing
        single-attack behavior unchanged).
    Also offers, per opened Multipower, one re-split
    (``reallocate_slots:{framework_id}:split``, completed with points) or,
    when every slot is fixed, whole-set switches (`_multipower_offers`;
    6E1 p.402-404, a Zero Phase Action once a Phase: p.408).

    ``extra_attacks`` (Task 6): additional ``AttackPower`` instances to offer
    alongside ``actor.attacks`` — used to hydrate a VPP-built power (carrying
    framework_id + slot_id) so it's enumerated and resolves like any
    native attack. Merged before the empty-attacks str-strike fallback.
    """
    # BUILD-BACKED ACTORS ONLY, said plainly rather than as an AttributeError.
    #
    # This function reads `actor.hero` at 21 sites -- powers, skills, RUNNING,
    # the Force Wall / Darkness / Images power lookups -- so it enumerates for
    # a `HeroCombatant` and not for a flat `StatBlockCombatant`. That is
    # inherited, not chosen: it was carved out of a driver whose actors were
    # always build-backed.
    #
    # It matters because `StatBlockCombatant` is a first-class participant
    # elsewhere in this engine -- vehicles and breakable objects subclass it,
    # and `resolve_attack` takes either shape without dispatch. So a caller
    # can build a fight the resolver handles fine and the enumerator cannot,
    # which surfaced the moment the turn loop tried to drive one.
    #
    # Raising here names the limitation at the boundary. Widening enumeration
    # to flat stat blocks is real work (what does a wall's menu contain?) and
    # is deliberately not smuggled in behind a getattr default that would
    # silently return a shorter menu.
    if not hasattr(actor, "hero"):
        raise TypeError(
            f"enumerate_actions needs a build-backed combatant (HeroCombatant); "
            f"{type(actor).__name__} {getattr(actor, 'id', '?')!r} is a flat stat "
            f"block, which carries no `hero` to read powers and skills from."
        )
    actions: list[LegalAction] = []
    if is_down(actor):
        return actions

    s = actor.combat_stats()
    # Task 6: hydrated VPP-built powers (extra_attacks) are merged into the
    # actor's native attacks BEFORE the str-strike fallback, so a VPP-only
    # actor still gets its built power offered as an attack. These carry a
    # framework_id + slot_id and resolve through the existing
    # attack path. The VPP's framework_id is not a key in slot_allocation
    # (that dict is Multipower/EC only) → the reserve gate fails open for them.
    attack_powers = list(actor.attacks) + list(extra_attacks or [])
    # PR-43: Mental Paralysis (Mental Entangle) blocks mental power
    # use. Strip any mental-attack-shaped power from the menu before
    # the per-enemy expansion so mental_blast doesn't appear.
    if block_mental_powers:
        attack_powers = [
            ap for ap in attack_powers
            if (ap.xmlid or "").upper() not in _MENTAL_ATTACK_XMLIDS
        ]
    # PR-96: filter sibling LOCKOUT slots. The actor has fired one
    # LOCKOUT-modified slot earlier in this phase; the implicit
    # multipower group restricts them to that slot only until the
    # next phase. ``blocked_lockout_ids`` is the sibling set
    # (not including the locked-to slot itself).
    if blocked_lockout_ids:
        attack_powers = [
            ap for ap in attack_powers
            if _src_id(ap) not in blocked_lockout_ids
        ]

    # Pure brawler: no listed attack powers. Synthesize a Strike via STR.
    def _has_ammunition(ap: Any) -> bool:
        """Is there anything left in it? 6E1 p.332: Charges are uses.

        `used_charges` has been on `HeroCombatState` for a long time,
        documented and serialized both ways, written by nothing and read
        by nothing --- so nobody in any fight this engine ran ever had to
        reload. Doc Holliday's coach gun holds ONE and he fires it four
        times a fight.

        Counted by the power's own id, never its xmlid: Doc's Shotgun and
        his Colt are both RKA, and counting by type would empty one gun by
        firing the other.
        """
        from kirby_combat.charges import has_charges_left

        return has_charges_left(source_power_of(actor, ap), spent_charges)

    # AN EMPTY GUN IS NOT A WEAPON. Filtered at the source rather than at
    # each offer site, so every kind built from an attack power --- attack,
    # push, spread, multiple attack, move_strike --- goes at once when the
    # thing is out of ammunition. Before the bare-STR fallback below, so a
    # man whose revolver is empty falls back to his fists rather than to
    # nothing.
    if spent_charges:
        attack_powers = [ap for ap in attack_powers if _has_ammunition(ap)]

    # AN EMPTY BATTERY RUNS NOTHING. 6E1 p.205: when an Endurance Reserve cannot
    # work, he draws no END from it, and a power fed only by it cannot be used
    # --- and STUN cannot stand in for Endurance Reserve END. Filtered at the
    # source with the ammunition, for the same reason. ``reserve_end_left`` is
    # the END in the Reserve he would draw on (`endurance.drawing_reserve`), or
    # None when the campaign does not count END.
    if reserve_end_left is not None:
        from kirby_combat.endurance import end_cost

        attack_powers = [
            ap for ap in attack_powers
            if not getattr(ap, "uses_end_reserve", False)
            or end_cost(ap) <= reserve_end_left
        ]

    if not attack_powers and s.str_ >= 5:
        try:
            attack_powers = [actor.str_strike_view()]
        except Exception:
            attack_powers = []

    # A GRABBED MAN MAY STRUGGLE. 6E2 p.64: and he may at once try a Casual STR
    # roll to get free. The ladder below is keyed to `physical_entangle` and
    # answers 6E1 p.215's Entangle only, so a man held by a Grab was offered no
    # escape at all --- while `Grab.escape` sat in the package unused, tie rule
    # and all.
    #
    # ITS OWN PAIR, not the Entangle ladder: an Entangle escape chews
    # through BODY and DEF, a Grab escape is STR against the grabber's
    # STR. Sharing the offers would put an Entangle's numbers in a Grab's
    # summary and route a STR contest through `str_escape_dice`. The
    # `escape:grab:*` ids keep the resolver's routing unambiguous.
    if grabbed_by:
        actions.append(LegalAction(
            action_id="escape:grab:full", kind="escape_str",
            target_id=grabbed_by, power_xmlid=None, power_name=None,
            summary=(f"Break {_friendly_id(grabbed_by)}'s hold with full "
                     f"STR — your action this phase (6E2 p64)"),
        ))
        actions.append(LegalAction(
            action_id="escape:grab:casual", kind="escape_str",
            target_id=grabbed_by, power_xmlid=None, power_name=None,
            summary=(f"Twist out of {_friendly_id(grabbed_by)}'s grip with "
                     f"Casual STR (half STR, ZERO phase — you keep your "
                     f"action either way)"),
        ))

    # Spec 2026-08-31: an Entangled character must escape before doing
    # anything else (6E1 p215) — the menu IS the escape ladder. Fail-open:
    # no entangle state, no change.
    ladder: list[LegalAction] = []
    if physical_entangle is not None and physical_entangle.body > 0:
        pe = physical_entangle
        ladder += [
            LegalAction(
                action_id="escape:str_full", kind="escape_str",
                target_id=None, power_xmlid=None, power_name=None,
                summary=(f"Break free with full STR (Entangle BODY {pe.body},"
                         f" DEF {pe.pd}/{pe.ed}) — your action this phase"),
            ),
            LegalAction(
                action_id="escape:str_casual", kind="escape_str",
                target_id=None, power_xmlid=None, power_name=None,
                summary=("Shrug at the Entangle with Casual STR (half STR, "
                         "ZERO phase — you keep your action either way)"),
            ),
        ]
        if not pe.takes_no_damage:
            for ap in attack_powers:
                if (ap.damage_dice or 0) <= 0 or getattr(ap, "is_mental", False):
                    continue
                ladder.append(LegalAction(
                    action_id=f"escape:attack:{getattr(ap, 'source_id', None) or ap.xmlid}",
                    kind="escape_attack", target_id=None,
                    power_xmlid=ap.xmlid, power_name=ap.name,
                    summary=(f"Blast the Entangle apart with {ap.name or ap.xmlid}"
                             " (auto-hit, 6E1 p216)"),
                    _attack_view=ap,
                ))
        from kirby_combat import armor_piercing_levels
        # A Teleport slot holding nothing cannot carry him out (6E1 p.402).
        _tp = next(iter(actor.powers_at_split({"TELEPORTATION"})), None)
        if _tp is not None and armor_piercing_levels(_tp) >= pe.no_teleport:
            ladder.append(LegalAction(
                action_id="escape:teleport", kind="escape_teleport",
                target_id=None, power_xmlid="TELEPORTATION", power_name=None,
                summary="Teleport out of the Entangle (6E1 p216)",
            ))
    # MENTAL PARALYSIS (6E1 p.217): an Entangle he breaks with EGO, 1d6 for each
    # 5 EGO, or with a Mental Blast (Mental Blasts, not other Mental Powers can
    # affect it); attacks with a physical form cannot harm a Mental Paralysis,
    # and Teleporting leaves him still paralysed, so neither is offered. Its own
    # ladder: the two Entangles never add to each other, and a man in both must
    # break both.
    if mental_paralysis is not None and mental_paralysis.body > 0:
        mp = mental_paralysis
        from kirby_combat.actions.entangle import ego_escape_dice

        ladder.append(LegalAction(
            action_id="escape:ego_full", kind="escape_ego",
            target_id=None, power_xmlid=None, power_name=None,
            summary=(f"Break the Mental Paralysis with EGO "
                     f"({ego_escape_dice(int(s.ego))}d6 vs its BODY {mp.body}, "
                     f"Mental Defense {mp.md}) — your action this phase (6E1 p217)"),
        ))
        for ap in attack_powers:
            if (ap.xmlid or "").upper() != "MENTALBLAST" or (ap.damage_dice or 0) <= 0:
                continue
            ladder.append(LegalAction(
                action_id=f"escape:paralysis:attack:{getattr(ap, 'source_id', None) or ap.xmlid}",
                kind="escape_attack", target_id=None,
                power_xmlid=ap.xmlid, power_name=ap.name,
                summary=(f"Blast the Mental Paralysis apart with {ap.name or ap.xmlid} "
                         f"(its dice count as Normal Damage BODY vs MD {mp.md}, 6E1 p217)"),
                _attack_view=ap,
            ))
    if ladder:
        return ladder

    alive_enemies = [e for e in enemies if not is_down(e)]

    # Reach spec §2: gate melee enumeration by real distance vs reach.
    # reach_m = actor's effective melee reach (1m base per 6E2 p54, plus 1m
    # per level of Stretching — the engine's figure, carried on the combat
    # stats view); half_move_m = how far RUNNING can close this phase.
    # `distances` maps enemy_id → metres (None / unknown ⇒ scene-less ⇒ no
    # gate, melee offered freely). Every stats view states it (a stat block,
    # with no build, the 6E2 p.54 base: `StatBlockCombatant.reach_m`).
    reach_m = float(s.reach_m)
    running_m = float(actor.hero.characteristic_value("RUNNING") or 0)
    half_move_m = max(0.0, running_m / 2.0)

    def _melee_gate(enemy_id: str) -> str:
        """Return 'direct' | 'close' | 'block' for a melee action vs enemy,
        at HIS OWN reach (bare hands, Grab, Trip and the other STR
        maneuvers). An attack with a weapon is gated at its own reach:
        `_attack_gate`.

        'block' ⇒ don't offer this melee at all.
        """
        return _gate_at(enemy_id, reach_m)

    def _attack_gate(enemy_id: str, ap: Any) -> str:
        """`_melee_gate` for one attack, at THAT attack's reach: his own
        plus its weapon's (6E2 p.201; `actions.reach.attack_reach_m`). A
        pole reaches 3m though his fist reaches 1m."""
        return _gate_at(enemy_id, attack_reach_m(actor, ap))

    def _gate_at(enemy_id: str, reach: float) -> str:
        """The band for a melee action reaching ``reach`` metres."""
        if not distances:                       # scene-less / unknown → no gate; only reached when enemies is empty
            return "direct"
        d = distances.get(enemy_id)
        if d is None:
            return "direct"
        # Ask the engine, do not re-derive. This used to be a bare
        # `d <= reach_m` with no epsilon while the engine (and the other
        # comparisons in this file) allowed `d <= reach_m + _EPS_M`, so
        # enumeration could refuse to offer a melee that the RESOLUTION gate
        # would have allowed. Sharing the engine's predicate ends that class
        # of disagreement.
        verdict = within_reach(d, reach)
        if verdict.in_reach:
            return "direct"
        # `shortfall_m` is exactly the gap a half-move has to cover.
        if half_move_m >= verdict.shortfall_m:
            return "close"
        return "block"

    def _is_melee(ap: Any) -> bool:
        # `is_ranged`, the one field `attack_reach_m` asks (6E2 p.34, p.54).
        return not ap.is_ranged

    def _no_range_area_covers(ap: Any, enemy_id: str) -> bool:
        """A No Range Radius, Cone or Line centred on him (6E1 p.319-320)
        that would take in this enemy: a Radius reaches its size every way,
        and a Cone or Line opens toward the man it is aimed at."""
        area = getattr(ap, "area", None)
        if area is None or ap.is_ranged:
            return False
        if getattr(area.shape, "value", "") not in ("radius", "cone", "line"):
            return False
        d = (distances or {}).get(enemy_id)
        return d is not None and d <= float(area.size_m)

    def _pushable(ap: Any) -> bool:
        """Can this attack be Pushed at all? 6E2 p.133.

        Only Powers that cost END can be. Ones that never cost END, are
        bought to 0 END, or run on CHARGES cannot --- but one bought to
        1/2 END still can, so "has a Reduced Endurance modifier" is the
        wrong test and would ban half the cases the book allows.

        The engine already answers this to Java parity in
        `GenericObject.uses_end`, which reads the power's modifiers AND
        its parent List's. So ASK the source power rather than keeping a
        second copy of the rule here that can disagree with it.

        A view with no findable source --- the bare STR strike, an
        AUTHORED weapon, and every synthetic attack this suite builds ---
        used to be pushable unconditionally, on the reasoning that STR
        costs END and the absence of a source object is not evidence of
        Charges. True as far as it went, and far too permissive: the
        VIEW itself carries `charges` and `reduced_end`, both read off
        the build, and `endurance.costs_end` is already the book's own
        test over exactly those two fields. Falling back to a blanket yes
        threw that away, so every man at the O.K. Corral was offered a
        Push of a six-shot Colt --- 37 offers in one opening menu --- and
        taking one charged him the 5 END of 6E2 p.131 for a Power that
        can never spend END at all.
        """
        target = _src_id(ap)
        if not target:
            return True
        seen: set[int] = set()

        def _find(power_list):
            for pw in power_list or []:
                if id(pw) in seen:
                    continue
                seen.add(id(pw))
                if str(getattr(pw, "id", "")) == target:
                    return pw
                found = _find(parts_of(pw))
                if found is not None:
                    return found
            return None

        src = (_find(getattr(build_in_play(actor), "powers", None))
               or _find(getattr(build_in_play(actor), "equipment", None)))
        if src is None:
            return costs_end(ap)
        return bool(getattr(src, "uses_end", True))

    # PR-37: _MENTAL_ATTACK_XMLIDS is module-level; referenced below for
    # the per-enemy loop AND the construct damaging-pool filter.

    def _limitation_label(actor: HeroCombatant, ap: Any) -> str:
        """PR-99: lift LIMITEDPOWER text from ap or its source power
        and format as ``" [limited: <text>; <text>]"``. Empty string
        when no limitations found. Truncated to 120 chars to keep
        action summaries scannable.
        """
        modifiers: list = list(
            getattr(ap, "assigned_modifiers", []) or [],
        )
        if not modifiers:
            # Find the SOURCE POWER by id. Matching on xmlid + name read the
            # limitation off whichever same-named power came first, so an
            # unrestricted attack could be labelled with its twin's
            # limitation — worse than no label, because the AI believes it.
            target_src = _src_id(ap)
            for src in (build_in_play(actor).powers or []):
                if not target_src or str(getattr(src, "id", "")) != target_src:
                    continue
                modifiers = list(
                    getattr(src, "assigned_modifiers", []) or [],
                )
                break
        descriptions: list[str] = []
        for m in modifiers:
            if (getattr(m, "xmlid", "") or "").upper() != "LIMITEDPOWER":
                continue
            alias = (getattr(m, "alias", None) or "").strip()
            notes = (getattr(m, "notes", None) or "").strip()
            iv = (getattr(m, "input_value", None) or "").strip()
            if alias and notes:
                descriptions.append(f"{alias}: {notes}")
            elif alias:
                descriptions.append(alias)
            elif iv:
                descriptions.append(iv)
            elif notes:
                descriptions.append(notes)
        if not descriptions:
            return ""
        joined = "; ".join(descriptions)
        if len(joined) > 120:
            joined = joined[:117] + "..."
        return f" [limited: {joined}]"
    # Attack action per (enemy × power)
    for enemy in alive_enemies:
        for ap in attack_powers:
            pname = ap.name or ap.xmlid.lower()
            dmg_summary = dice_label(ap)
            xmlid_upper = (ap.xmlid or "").upper()
            limit_tag = _limitation_label(actor, ap)
            if xmlid_upper in _MENTAL_ATTACK_XMLIDS:
                aid = _power_action_id("mental_blast", enemy.id, ap)
                actions.append(LegalAction(
                    action_id=aid,
                    kind="mental_blast",
                    target_id=enemy.id,
                    power_xmlid=ap.xmlid,
                    power_name=ap.name or None,
                    summary=(
                        f"Mental Blast {_friendly(enemy)} with {pname} "
                        f"({ap.damage_dice or 0}d6 STUN-only, OMCV {s.omcv} "
                        f"vs DMCV — reduced by target's Mental Defense)"
                        f"{limit_tag}"
                    ),
                    _attack_view=ap,
                ))
                continue
            # Reach spec §2: gate melee (non-ranged) attacks by distance.
            # Ranged attacks are unaffected (their range is gated elsewhere).
            # A No Range AREA is not a blow: it is laid on himself and covers
            # whoever stands in it (6E1 p.319-320), so it reaches every enemy
            # inside its size, not only the one within arm's length.
            if _is_melee(ap) and not _no_range_area_covers(ap, enemy.id):
                # At THIS attack's reach (6E2 p.54 plus its weapon's,
                # 6E2 p.201), not his own: a pole is offered at 3m.
                gate = _attack_gate(enemy.id, ap)
                if gate == "block":
                    continue
                if gate == "close":
                    # OFFERED BY THE MOVEMENT BLOCK, which walks the path.
                    # This branch offered a close-and-strike on straight-line
                    # distance alone, so a wall between the two men made an
                    # offer the resolver then stopped at the wall: prod fight
                    # 33bf8bee, three `move_strike`s in a row that left the
                    # mover standing where he was.
                    continue
            # A Multipower slot is usable iff it holds points (6E1 p.400,
            # p.402-404): the split was checked against the reserve when it
            # was made (`framework.validate_split`), so there is no
            # "does it fit what is left" to ask here. Plain top-level powers
            # (framework_id empty) are never gated; no entry for the
            # framework (not opened) or None slot_allocation = the build as
            # written. Keyed on the framework OBJECT's id, so a character
            # with two Multipowers keeps two allocations.
            ap_fw = getattr(ap, "framework_id", "") or ""
            ap_sid = getattr(ap, "slot_id", "") or ""
            if slot_allocation is not None and ap_fw:
                alloc = slot_allocation.get(ap_fw)
                if alloc is not None and ap_sid not in alloc.active:
                    continue  # no points in this slot: it is off

            aid = _power_action_id("attack", enemy.id, ap)
            label = ap.name or pname
            if getattr(ap, "avad", False):
                label += f" (NND vs {ap.avad_defense} — bypasses normal PD/ED)"
            actions.append(LegalAction(
                action_id=aid,
                kind="attack",
                target_id=enemy.id,
                power_xmlid=ap.xmlid,
                power_name=ap.name or None,
                summary=(
                    f"Attack {_friendly(enemy)} with {label} "
                    f"({dmg_summary}, "
                    f"{to_hit_phrase(s.ocv, enemy.combat_stats().dcv, _to_hit_number(s.ocv, enemy))}"
                    f"){limit_tag}"
                ),
                judged_summary=(
                    f"Attack {_friendly(enemy)} with {label} "
                    f"({dmg_summary}, {judged_to_hit_phrase(s.ocv)}){limit_tag}"
                ),
                _attack_view=ap,
                _to_hit_shown=(int(s.ocv), int(enemy.combat_stats().dcv),
                               _to_hit_number(s.ocv, enemy)),
            ))

    # Martial-arts §4 (Task 4.1): the actor's OWN martial maneuvers.
    # ``actor.maneuver_view()`` (engine, already filtered to xmlid=="MANEUVER")
    # returns the character's real maneuvers (Defensive Strike, Joint Lock/Throw,
    # …) with their CV deltas. We offer only the ATTACK maneuvers offensively —
    # Dodge / Block / Escape (``is_attack`` False) are defensive and surface via
    # the abort path (Task 4.3), not here. Ranged maneuvers (none in 6E unarmed
    # MA, but the field exists) are skipped — they aren't melee and the reach
    # gate doesn't model their range.
    #
    # Reach gating reuses ``_melee_gate`` verbatim (same bands as melee attacks):
    #   "direct" → a ``maneuver`` offer; "close" → a ``move_strike`` composite
    #   that closes via half-move then performs the maneuver; "block" → skip.
    #
    # action_id encoding (Task 4.2 parses this back to the maneuver):
    #   direct → ``maneuver:{enemy.id}:{mv.maneuver_id}``
    #   close  → ``move_strike:maneuver:{enemy.id}:{mv.maneuver_id}``
    # The token names the maneuver OBJECT. It used to carry the maneuver's
    # INDEX in ``actor.maneuver_view()``, because the old maneuver_id was
    # "MANEUVER:Display Name" and its colon would have been ambiguous here.
    # An index is not an identity: it means "the Nth item as this process
    # built the list", so it silently renames every outstanding token if the
    # list changes, and it cannot survive the request boundary. kirby-combat
    # >=0.3.22 makes maneuver_id the object's own id, colon-free.
    # Wrapped defensively: a non-martial actor returns ``[]`` and a raising view
    # yields no maneuver offers (never breaks the rest of the menu).
    try:
        maneuvers = list(actor.maneuver_view())
    except Exception:
        maneuvers = []
    # ONLY WHAT THE ENGINE CAN RESOLVE, gated on what each maneuver must
    # follow and how it reaches him: `actions/martial_offers.py`. Every one
    # used to be offered and raise `UnresolvableAction` (prod 2026-10-26: a
    # 500 on /run); a refused maneuver is not offered.
    from kirby_combat.actions.martial_offers import maneuver_offers

    actions.extend(maneuver_offers(
        actor, maneuvers=maneuvers, enemies=alive_enemies,
        gate_at=_gate_at, friendly=_friendly, strength=int(s.str_),
        scene=scene, held_target_ids=held_target_ids or frozenset(),
        block_follow_ups=block_follow_ups or frozenset(), weapons=weapons,
        own_attacks=attack_powers, doubling=_ruling_for(actor),
    ))

    # MULTIPOWER RE-SPLITS (6E1 p.402-404; once a Phase, p.408, which the
    # loop enforces: `loop.run`). The VPP offer below reuses ``fw_views``.
    # Wrapped defensively as before: a raising framework_view yields no
    # framework offers rather than breaking the menu.
    try:
        fw_views = actor.framework_view()
    except Exception:  # noqa: BLE001
        fw_views = []
    actions.extend(_multipower_offers(
        actor, fw_views, actions=actions, alive_enemies=alive_enemies,
        kept_up_items=kept_up_items))

    # Task 5: Variable Power Pool reconfigure offer. For each VPP framework,
    # offer one ``reconfigure_vpp:{framework_id}`` action: the actor builds
    # a brand-new power from the catalog (proposed + pool-validated by the
    # reconfigure service), gated on the VPP's control mechanics and persisted
    # as the new active config. Zero-phase like reallocate (consumes the phase,
    # no attack). Same defensive framework_view() above; reuse fw_views.
    for fv in fw_views:
        if fv.kind != "vpp":
            continue
        actions.append(LegalAction(
            action_id=f"reconfigure_vpp:{fv.framework_id}",
            kind="reconfigure_vpp",
            target_id=None,
            power_xmlid=fv.xmlid,
            power_name=fv.name,
            summary=(
                f"Reconfigure {fv.name} VPP (pool {fv.reserve_or_pool} AP) — "
                f"build a new power from the catalog"
            ),
        ))

    # Destructible constructs the actor can attack (break cover / clear a lane).
    # spec §3: one offer per construct (actor's highest-damage ranged attack;
    # fall back to highest-damage melee if no ranged powers exist).
    # Mental attacks (MENTALBLAST/EGOATTACK) are excluded — constructs are
    # physical objects that don't have Mental Defense.
    if has_scene and constructs:
        damaging = [
            ap for ap in attack_powers
            if (ap.damage_dice or 0) > 0
            and (ap.xmlid or "").upper() not in _MENTAL_ATTACK_XMLIDS
        ]
        ranged_damaging = ranged_damaging_attacks(attack_powers)
        best_pool = ranged_damaging or damaging
        # Pick the single highest-dice attack so the AI has the strongest option.
        primary = (
            max(best_pool, key=lambda ap: ap.damage_dice or 0)
            if best_pool else None
        )
        if primary is not None:
            pname = primary.name or (primary.xmlid or "").lower()
            # 6E2 p54: when the actor owns no ranged attack, `best_pool` falls
            # back to their best MELEE power — and a melee attack on a wall
            # still needs the wall inside their Reach. Without this filter a
            # melee-only actor was offered every destructible construct in the
            # arena and the resolver auto-hit it, punching a wall from across
            # the map. A ranged primary is never distance-filtered here (the
            # line-of-sight gate is what governs it). Melee is `is_ranged`
            # False, the one field `attack_reach_m` also asks (6E2 p.34,
            # p.54), so the gate never asks a ranged attack its Reach.
            _primary_is_melee = not primary.is_ranged
            _c_actor_pos = (
                (getattr(scene, "combatant_positions", None) or {}).get(actor.id)
                if scene is not None else None
            )
            for c in constructs:
                if not getattr(c, "destructible", False):
                    continue
                # Never offer the actor's own spawned wall as a target —
                # shooting down your own Force Wall is self-sabotage.
                # Authored walls carry source_combatant_id None (unaffected).
                if getattr(c, "source_combatant_id", None) == actor.id:
                    continue
                # OFFERED MEANS RESOLVABLE (review M2): a thing with no
                # segment and no footprint has no size and nowhere to aim.
                if not c.has_geometry:
                    continue
                if _primary_is_melee and _c_actor_pos is not None:
                    # The SAME point the roll measures range and cover to
                    # (`object_attack.aim_point`, the nearest point; review
                    # M4): a man touching one end of a long wall reaches it.
                    from kirby_combat.actions.object_attack import aim_point

                    if not within_reach(
                        _xyz_dist(_c_actor_pos, aim_point(c, _c_actor_pos)),
                        attack_reach_m(actor, primary),
                    ).in_reach:
                        continue
                actions.append(LegalAction(
                    action_id=f"attack:construct:{c.obj_id}:{_src_id(primary)}",
                    kind="attack_construct",
                    target_id=c.obj_id,
                    targets_construct=True,
                    power_xmlid=primary.xmlid,
                    power_name=primary.name or None,
                    summary=(
                        f"Attack the {c.kind} (DEF {c.def_value} BODY {c.body}, "
                        f"{c.target_size.name} {c.target_size.ocv_modifier:+d} OCV "
                        f"to hit, DCV 3) with {pname} — destroy it to open a "
                        f"lane / strip cover (6E2 p.170)"
                    ),
                    _attack_view=primary,
                ))
        # A MULTIPLE ATTACK at the object (6E2 p.73: several attacks at a
        # single target with a single attack; offer kind `rapid_fire`, a
        # stored name). Each attack is a separate roll and a separate hit,
        # so DEF applies to EACH: several shots shred soft cover (wood)
        # while barely chipping hard cover (steel). A ranged power; mental
        # attacks already filtered out of `damaging`. 6E2 p.75: not an
        # Autofire power (see the combatant offer).
        rf_candidates = [ap for ap in ranged_damaging
                         if getattr(ap, "autofire", None) is None]
        rf_primary = (
            max(rf_candidates, key=lambda ap: ap.damage_dice or 0)
            if rf_candidates else None
        )
        if rf_primary is not None:
            rf_pname = rf_primary.name or (rf_primary.xmlid or "").lower()
            for c in constructs:
                if not getattr(c, "destructible", False):
                    continue
                # Same ownership filter as the attack:construct offer above.
                if getattr(c, "source_combatant_id", None) == actor.id:
                    continue
                if not c.has_geometry:
                    continue
                actions.append(LegalAction(
                    action_id=f"{_power_action_id('rapid_fire', c.obj_id, rf_primary)}:3",
                    kind="rapid_fire",
                    target_id=c.obj_id,
                    targets_construct=True,
                    power_xmlid=rf_primary.xmlid,
                    power_name=rf_primary.name or None,
                    summary=(
                        f"MULTIPLE ATTACK with {rf_pname} at the {c.kind} "
                        f"(DEF {c.def_value} BODY {c.body}, "
                        f"{c.target_size.name} {c.target_size.ocv_modifier:+d} OCV "
                        f"to hit, DCV 3): 3 attacks, -4 OCV on each, ½ DCV; "
                        f"a miss ends it; DEF applies to each hit (6E2 p.73, p.170)"
                    ),
                    _attack_view=rf_primary,
                ))

    # THE THINGS HE CAN PUT ON THE BOARD: a Barrier (6E1 p.169-171), a
    # Darkness field (p.186), an Image (p.236). Each is offered when he can
    # use the power NOW, which the book asks four things of:
    #   * the map can say where it goes --- the resolvers put it short of
    #     the nearest enemy and refuse when the map cannot (these offers
    #     were once made on `has_scene` alone: 99 of 99 raised in a
    #     20-fight sweep). `placing.has_a_place_near_an_enemy`.
    # * its Framework slot holds the reserve (p.400: putting reserve or Pool
    # points into a Constant or Persistent Power means he then has to turn it on;
    # switching to it is the `reallocate` offer). `upkeep.slot_on`.
    #   * a Charge is left, if it has Charges (p.332). `has_charges_left`.
    #   * nothing on it changes how it lasts in a way the engine does not
    #     carry out (`upkeep.not_built`; for a Barrier also Costs Endurance
    #     to maintain, p.170 and p.374).
    # NOTHING LIMITS HOW MANY. The one-wall, one-field and one-Image guards
    # this replaced were menu rulings with no page behind them: p.170's
    # Barrier lasts until it is destroyed, p.186 lets a man
    # Keep several Darkness fields up together as long as he pays END for each,
    # and p.127, the caster keeps two uses of one Constant power going at once. What
    # limits him is END, Charges and the reserve.
    from kirby_combat.charges import has_charges_left
    from kirby_combat.upkeep import not_built, slot_on

    def _can_use_now(power: Any, *, extra_unbuilt: list[str] = ()) -> bool:
        return (power is not None
                and not not_built(power) and not list(extra_unbuilt)
                and slot_on(actor, power, slot_allocation)
                and has_charges_left(power, spent_charges))

    _placeable = has_scene and has_a_place_near_an_enemy(
        scene, actor.id, [e.id for e in enemies if not is_down(e)])
    _build = build_in_play(actor)
    if _placeable:
        # AT THE SPLIT (6E1 p.402-404): None for a slot holding nothing, the
        # priced copy for a part share (`HeroCombatant.at_split`).
        fw_power = actor.at_split(forcewall_power(_build))
        if _can_use_now(fw_power, extra_unbuilt=barrier_not_built(fw_power)):
            actions.append(LegalAction(
                action_id=f"force_wall:{_src_id(fw_power)}",
                kind="force_wall",
                target_id=None,
                power_xmlid="FORCEWALL",
                power_name=getattr(fw_power, "name", None) or "Force Wall",
                summary=(
                    "Raise a Force Wall between you and the nearest enemy "
                    "(blocks LoS and movement; can be attacked down). An "
                    "Attack Roll against DCV 3 places it at Range (6E1 "
                    "p.170); once up it stays until destroyed, and costs "
                    "END only to raise"
                ),
                _attack_view=fw_power,
            ))
        dk_power = actor.at_split(darkness_power(_build))
        if _can_use_now(dk_power):
            actions.append(LegalAction(
                action_id=f"darkness_zone:{_src_id(dk_power)}",
                kind="darkness_zone",
                target_id=None,
                power_xmlid="DARKNESS",
                power_name=getattr(dk_power, "name", None) or "Darkness",
                summary=(
                    "Put a Darkness field between you and the nearest enemy "
                    "(nobody targets across it by the Senses it blocks; you "
                    "see through your own if you have Personal Immunity). "
                    "It is Constant: every field you keep up costs its END "
                    "or a Charge at the start of each of your Phases"
                ),
            ))
        img_power = actor.at_split(images_power(_build))
        if _can_use_now(img_power):
            actions.append(LegalAction(
                action_id=f"image_decoy:{_src_id(img_power)}",
                kind="image_decoy",
                target_id=None,
                power_xmlid="IMAGES",
                power_name=getattr(img_power, "name", None) or "Images",
                summary=(
                    "Conjure an Image decoy near the nearest enemy, a "
                    "lifelike illusion that draws fire; an enemy that fails "
                    "a PER roll to disbelieve wastes attacks on the phantom. "
                    "It is Constant: every Image you keep up costs its END "
                    "or a Charge at the start of each of your Phases"
                ),
            ))

    # TURNING ONE OFF: a Zero Phase Action (6E2 p.18), one offer per thing he
    # keeps up, so he chooses which (`kept_up`).
    from kirby_combat.kept_up import DROP_KIND, KeptKind

    for item in kept_up_items or ():
        if item.kind in (KeptKind.DESOLID, KeptKind.INVISIBLE):
            desolid = item.kind is KeptKind.DESOLID
            actions.append(LegalAction(
                action_id=f"{DROP_KIND[item.kind]}:{item.id}",
                kind=DROP_KIND[item.kind], target_id=None,
                power_xmlid="DESOLIDIFICATION" if desolid else "INVISIBILITY",
                power_name="Desolidification" if desolid else "Invisibility",
                summary=(("Become solid again (a Zero Phase Action, 6E2 p.18): "
                          "you can hit, Grab and use your powers on solid "
                          "targets, and they can hit you") if desolid else
                         ("Turn your Invisibility off (a Zero Phase Action, "
                          "6E2 p.18): it stops costing END, and you can be seen")),
            ))
            continue
        what = "Darkness field" if item.kind is KeptKind.DARKNESS else "Image"
        actions.append(LegalAction(
            action_id=f"{DROP_KIND[item.kind]}:{item.id}",
            kind=DROP_KIND[item.kind],
            target_id=None,
            power_xmlid="DARKNESS" if item.kind is KeptKind.DARKNESS else "IMAGES",
            power_name=what,
            summary=(
                f"Turn off your {what} {item.id} (a Zero Phase Action, 6E2 "
                f"p.18): it stops costing END or Charges and leaves the board"
            ),
        ))

    # Throwing spec §4 (Task 2B.3): pick up an adjacent PORTABLE object to
    # throw next phase. For each ``portable`` construct whose representative
    # point sits within the actor's melee ``reach_m`` (segment midpoint /
    # polygon centroid vs the actor's scene position), offer a single
    # ``pickup:<obj_id>`` — gated on: the actor isn't already holding one
    # (``actor_holding``), STR ≥ 5, and the actor can LIFT the chunk's mass
    # (weight gate, below). Non-debris constructs (walls / hazards / force_
    # walls) are never offered — only spawned rubble is throwable.
    #
    # THAT RULE WAS THE BUG. It filtered on ``kind == "debris"``, a kind
    # that is not in `ConstructKind` and that NOTHING in this engine has
    # ever created, so `pickup` and `throw_object` could never once fire.
    # PeterB, standing a brick over a whiskey barrel: "why is that not an
    # option". Because a barrel is not rubble and never becomes any.
    # `portable` is now a property of the object, which is what the weight
    # gate below was always really asking about.
    #
    # Weight gate (spec §4, v1): a debris chunk's mass ≈ ``BODY ·
    # _DEBRIS_KG_PER_BODY`` (50 kg/BODY default); offer only when the actor's
    # cost-engine primary lift (``25 · 2^(STR/5)`` kg) covers it. The lift is
    # computed straight from the integer STR (``_primary_lift_kg``) so it never
    # depends on a live ``hero`` riding the attack_view — the bulk attacks
    # builder doesn't always pass ``hero=``, but ``s.str_`` is always present.
    if (
        has_scene and constructs and not actor_holding and s.str_ >= 5
        and scene is not None
    ):
        actor_pos = (
            (getattr(scene, "combatant_positions", None) or {}).get(actor.id)
        )
        if actor_pos is not None:
            actor_lift_kg = _primary_lift_kg(s.str_)
            for c in constructs:
                if not getattr(c, "portable", False):
                    continue
                cpt = _construct_point(c)
                if cpt is None:
                    continue
                from kirby_world.scene import Position as _Pos

                cpos = _Pos(x=cpt[0], y=cpt[1], z=cpt[2])
                if not within_reach(
                    _xyz_dist(actor_pos, cpos), reach_m,
                ).in_reach:
                    continue
                pd = c.def_value if c.def_value is not None else 0
                # ``c.body`` is the chunk's CURRENT body (== max_body for a
                # fresh chunk); it's the figure the throw-damage cap reads.
                body = c.body if getattr(c, "body", None) is not None else 1
                if _debris_mass_kg(body) > actor_lift_kg + _EPS_M:
                    continue  # too heavy for this actor to lift/throw
                actions.append(LegalAction(
                    action_id=f"pickup:{c.obj_id}",
                    kind="pickup",
                    target_id=None,
                    power_xmlid=None,
                    power_name=None,
                    summary=(
                        f"Pick up the debris chunk (DEF {pd} BODY {body}) "
                        f"— throw it next phase"
                    ),
                ))

    # Throwing spec §4 (Task 2B.4): hurl the held debris chunk at an enemy.
    # When the actor is HOLDING a chunk (``actor_holding`` + ``held_construct_id``
    # threaded from the actor's row), offer one ``throw_object:<held_id>:<enemy>``
    # per LIVING enemy. This is a ranged-ish attack — NO reach gate (a brick
    # lobs a wall-chunk across the field). Damage = ``min(STR dice, PD+BODY)``
    # (codex cap), so the summary names the expected dice using the SAME engine
    # ``resolve_object_throw`` the resolver applies — enumeration and resolution
    # can't drift on the cap. The chunk's PD = ``def_value`` + BODY = current
    # ``body`` are read from the matching construct in ``constructs``.
    if actor_holding and held_construct_id and alive_enemies:
        held = None
        for c in (constructs or []):
            if getattr(c, "obj_id", None) == held_construct_id:
                held = c
                break
        if held is not None:
            held_pd = held.def_value if held.def_value is not None else 0
            held_body = held.body if getattr(held, "body", None) is not None else 0
            # blunt rubble → normal damage (v1: debris is always blunt).
            dice, _dtype = resolve_object_throw(
                s.str_, held_pd, held_body, "normal",
            )
            for enemy in alive_enemies:
                actions.append(LegalAction(
                    action_id=f"throw_object:{held_construct_id}:{enemy.id}",
                    kind="throw_object",
                    target_id=enemy.id,
                    power_xmlid=None,
                    power_name=None,
                    summary=(
                        f"Hurl the object (DEF {held_pd} BODY {held_body}) "
                        f"at {_friendly(enemy)} — {dice}d6N, "
                        f"min(STR dice, PD+BODY); consumes the object"
                    ),
                ))

            # AND AT THE SCENERY. PeterB: "throw a wagon at a house that
            # ike is hiding in and collapse it". This offered one target
            # shape --- `for enemy in alive_enemies` --- so the only thing a
            # brick could throw a wagon at was a person, even once walls
            # became destructible.
            #
            # Not at the thing in his hands, which is the one construct he
            # demonstrably cannot hit with itself.
            for c in (constructs or []):
                if getattr(c, "obj_id", None) == held_construct_id:
                    continue
                if not getattr(c, "destructible", False):
                    continue
                actions.append(LegalAction(
                    action_id=(
                        f"throw_object:{held_construct_id}:construct:{c.obj_id}"
                    ),
                    kind="throw_object",
                    target_id=c.obj_id,
                    targets_construct=True,
                    power_xmlid=None,
                    power_name=None,
                    summary=(
                        f"Hurl the object (DEF {held_pd} BODY {held_body}) at "
                        f"the {c.kind} (DEF {c.def_value} BODY {c.body}) — "
                        f"{dice}d6N; bring it down"
                    ),
                ))

    # Unarmed Strike if STR ≥ 5 and no HtH attack already in the list.
    # A gated HtH (move_strike) also counts so we don't double-offer a bare
    # punch alongside a HANDTOHANDATTACK close-and-strike.
    has_unarmed = any(
        a.power_xmlid in {"HANDTOHANDATTACK", "HA"}
        and a.kind in ("attack", "move_strike")
        for a in actions
    )
    if s.str_ >= 5 and not has_unarmed:
        try:
            strike = actor.str_strike_view()
        except Exception:
            strike = None
        if strike is not None:
            for enemy in alive_enemies:
                # Reach spec §2: gate the bare STR strike by distance too.
                gate = _melee_gate(enemy.id)
                if gate == "block":
                    continue
                if gate == "close":
                    # Offered by the movement block, which walks the path.
                    continue
                actions.append(LegalAction(
                    action_id=f"strike:{enemy.id}",
                    kind="strike",
                    target_id=enemy.id,
                    power_xmlid="STRIKE",
                    power_name="Strike",
                    summary=(
                        f"Punch {_friendly(enemy)} (STR/5 = "
                        f"{strike.damage_dice}d6N, OCV {s.ocv})"
                    ),
                    _attack_view=strike,
                ))

    # PR-11: Presence attacks. One option per alive enemy. The
    # picker can choose to demoralize/rattle/cow rather than deal
    # damage — useful when the target has high defenses or when an
    # ally needs the target's OCV/DCV cut for the next attack.
    pre = actor.combat_stats().pre
    base_dice = pre // 5
    if base_dice >= 1:
        for enemy in alive_enemies:
            actions.append(LegalAction(
                action_id=f"presence_attack:{enemy.id}",
                kind="presence_attack",
                target_id=enemy.id, power_xmlid=None, power_name=None,
                summary=(
                    f"Presence Attack on {_friendly(enemy)} "
                    f"(PRE {pre} → {base_dice}d6 vs target's PRE) — "
                    f"demoralize / cower instead of damage"
                ),
            ))

    # Defensive / utility. NOT "always available", which is what this
    # comment used to say: `mark_aborting` is the single choke point for
    # every reactive abort and REFUSES a second one in a Phase, so an
    # offer here to a fighter who has already aborted is a promise the
    # engine will break. It did break it -- a `ValueError` out of the
    # middle of the turn loop, past `on_unresolvable="skip"`, killing the
    # O.K. Corral benchmark the first time a man dodged twice.
    #
    # ONE QUESTION, NOT ONE REASON. This was `already_aborted`, and
    # `mark_aborting` refuses for TWO reasons: a second abort in a Phase,
    # and 6E2 p.104, a man Stunned or recovering from it cannot Abort to a
    # defensive Action. Gating only the first left the second to escape exactly
    # as the paragraph above describes --- a ValueError past
    # `on_unresolvable="skip"`, killing a model-driven street fight on its second
    # seed. Naming the gate after the QUESTION rather than one of its answers is
    # what stops the next reason leaking the same way.
    #
    # Passed in rather than read: enumeration holds no session, exactly as
    # `actor_holding` and the lockout ids are computed by the caller.
    if can_abort:
        # A BOUGHT MARTIAL DODGE FEEDS THIS OFFER (6E2 p.91): the summary
        # states the number `Dodge.dcv_bonus` will actually apply.
        from kirby_combat.actions.reactive.martial import dodge_maneuver

        _dodge = dodge_maneuver(actor)
        actions.append(LegalAction(
            action_id="dodge",
            kind="dodge",
            target_id=None, power_xmlid=None, power_name=None,
            summary=(
                f"{_dodge.name or 'Dodge'} — +{_dodge.dcv} DCV against all "
                "attacks until your next phase (no attack)"
            ),
        ))
    # DRAWING A BEAD, at a MAN, with a GUN. 6E2 p.79: Set is for Ranged attacks
    # only, and must be on a named target, a man or an object, not one that has
    # yet to appear.
    #
    # This was one offer per Phase with `target_id=None` and a summary
    # calling it a "telegraphed strike" -- melee flavour on a ranged-only
    # maneuver, promising "+1 OCV next phase" where the rule grants it
    # On every attack at that target for as long as his Set holds (6E2 p.79).
    # Offered 520 times across the western benchmarks, taken zero.
    # Computed here rather than reusing the `_has_ranged_attack` below it:
    # that binding is established further down for the Haymaker offer, and
    # reading it from up here is an UnboundLocalError, not a shortcut.
    if any(not _is_melee(ap) for ap in attack_powers):
        for enemy in alive_enemies:
            actions.append(LegalAction(
                action_id=f"set:{enemy.id}",
                kind="set",
                target_id=enemy.id, power_xmlid=None, power_name=None,
                summary=(
                    f"SET on {_friendly(enemy)}: spend the Phase aiming "
                    f"(no moving, no firing). +1 OCV against them while "
                    f"the Set holds (6E2 p79)"
                ),
            ))
    # Perception §4: Hide — a self-targeted action (mirrors Dodge) offered only
    # when the actor has cover/concealment available (a cover feature within
    # reach) AND isn't already hidden. Resolving it sets the actor's is_hidden
    # flag; the perception gate then drops targeted offers against the actor
    # from enemies who can't perceive them. Hide breaks on the actor's next
    # overt attack (break-on-attack, driver-side).
    _actor_already_hidden = bool(sight.concealment.get(actor.id, (False, False))[1])
    # RULING: not while Grabbed. A Grab holds him against the grabber (6E2
    # p.65-66), and nobody breaks line of sight from the man whose hands are
    # on him. tests/test_a_held_man_cannot_hide.py.
    if not _actor_already_hidden and not grabbed_by:
        # NO `except Exception` here. One swallowed every Surface's
        # TypeError and turned "this code is broken" into "there is no
        # cover", so Hide was silently never offered next to a Surface.
        if _actor_has_cover(actor, scene):
            actions.append(LegalAction(
                action_id="hide",
                kind="hide",
                target_id=None, power_xmlid=None, power_name=None,
                summary=(
                    "Hide — break line-of-sight behind cover. An enemy who "
                    "can't perceive you can't target you, and is SURPRISED "
                    "when you break cover to shoot: half DCV against that "
                    "attack (6E2 p50). Hiding is the only way to cause it. "
                    "Ends the moment you attack."
                ),
            ))
    # ADJUSTMENT AND HEALING POWERS (6E1 p.167, p.195, p.232). Offered on
    # the actor and each ally by name, and on enemies in range --- see
    # `adjustment_offers` for what changed and why.
    from kirby_combat.adjustment_offers import adjustment_offers

    # WHOM HE CAN SEE, for a ranged one (RULINGS F4, F11): the one `Sight`
    # the perception gate below reads (fix round 1, review M5).
    _sight = sight
    actions.extend(adjustment_offers(
        actor, enemies=alive_enemies, allies=list(allies or []), scene=scene,
        distances=distances, limitation_label=_limitation_label, sight=_sight,
    ))
    # DISPEL (6E1 p.193): one offer per enemy power it is bought against,
    # in range --- see `adjustment_offers.dispel_offers`.
    from kirby_combat.adjustment_offers import dispel_offers

    actions.extend(dispel_offers(
        actor, enemies=alive_enemies, scene=scene, distances=distances,
        limitation_label=_limitation_label, sight=_sight,
    ))
    # PR-73: Block as a first-class declaration (not just abort).
    # 6E2 p57: Block has -2 OCV penalty BUT successful Block grants
    # +1 OCV initiative bonus next phase against the blocked attacker.
    # Useful as a defensive setup when expecting a specific incoming.
    # Block reaches `mark_aborting` too (see `recording.py`), so it wears
    # the same gate. Gating one defence and not the others is how this
    # class of defect survived its first fix.
    if alive_enemies and can_abort:
        from kirby_combat.actions.reactive.martial import block_maneuver

        _block = block_maneuver(actor)
        for enemy in alive_enemies:
            # YOU CANNOT BLOCK A BULLET. 6E2 p.57: a Block works against Ranged
            # attacks only if the GM allows it, under special rules, and the
            # maneuver otherwise covers "any HTH Combat attack". `_melee_gate`
            # already decides reach for melee attacks, Move By, Move Through,
            # Coordinate and Spreading; this offer never asked it, so a man forty
            # metres from a rifle was invited to block it -- 1,388 times across
            # the western benchmarks, taken zero times.
            #
            # 'direct' only, not 'close': a Block is declared against an
            # attack already coming, so a half-move to reach the attacker
            # first is not available.
            #
            # THE SPECIAL RULES ARE MISSILE DEFLECTION and this engine has
            # no concept of it -- nothing in the package names it, and no
            # western character buys it. If Deflection is ever built, this
            # is the gate that has to learn about it.
            if _melee_gate(enemy.id) != "direct":
                continue
            actions.append(LegalAction(
                action_id=f"block:{enemy.id}",
                kind="block",
                target_id=enemy.id,
                power_xmlid=None, power_name=None,
                summary=(
                    f"{_block.name or 'Block'} — ready for "
                    f"{_friendly(enemy)}'s attack: until your next phase, "
                    f"roll OCV{_block.ocv:+d} against the OCV of each "
                    f"hand-to-hand attack made at you; a success stops it "
                    f"(6E2 p57), each later Block at a further -2 (6E2 p58). "
                    f"{_block.dcv:+d} DCV meanwhile"
                ),
            ))
    # PR-50: Interaction skills as social-combat actions per APG p32.
    # Charm / Persuasion / Conversation / Trading map to the same
    # MC degree ladder when used in combat (EGO+10/20/30 thresholds).
    # Detection: the actor's hero.skills carries the interaction skill.
    _INTERACTION_SKILL_XMLIDS = INTERACTION_SKILLS
    actor_skills = {
        (getattr(s, "xmlid", "") or "").upper()
        for s in (getattr(build_in_play(actor), "skills", []) or [])
    }
    for sx, (kind, label) in _INTERACTION_SKILL_XMLIDS.items():
        if sx not in actor_skills:
            continue
        for enemy in alive_enemies:
            actions.append(LegalAction(
                action_id=f"{kind}:{enemy.id}",
                kind=kind,
                target_id=enemy.id,
                power_xmlid=sx, power_name=label,
                summary=(
                    f"{label} {_friendly(enemy)}: skill roll vs "
                    f"target's complications/EGO; success bands map "
                    f"to MC degree ladder (APG p32)"
                ),
            ))
    # STABILIZE A DYING ALLY (6E2 p.107). This end can be avoided: a successful
    # Paramedics roll by someone else stabilizes a man at 0 BODY or below, at -1
    # for each 2 BODY below 0.
    #
    # ALLIES ARE NEW HERE. This function has only ever been handed
    # ENEMIES; Aid and Healing target allies and work around it by
    # surfacing them with `target_id=None`, which is tolerable for a
    # power the actor aims himself and useless for a roll whose
    # difficulty depends on WHICH man is bleeding. The driver already
    # computes `roster.allies_of(actor)` for the PhaseSituation, so
    # passing it costs nothing.
    #
    # Offered on the ALLY's condition, not the actor's skill: 6E2 p.113
    # gives the attempt to anyone, even the everyman 8- roll.
    for _ally in (allies or []):
        if _ally.state.current_body > 0:
            continue
        # ALREADY STABLE: p.107's roll stops his losing BODY, and it holds
        # until he is wounded again (`encounter.is_stabilized`, read off the
        # log by the loop, since enumeration holds no session).
        if _ally.id in (stabilized or ()):
            continue
        # DEAD IS PAST SAVING: at negative his starting BODY (6E2 p.107).
        _max_body = getattr(_ally, "max_body", None)
        if _max_body is not None and _ally.state.current_body <= -int(_max_body):
            continue
        _para = actor.skill_roll_value("PARAMEDICS") or _EVERYMAN_PARAMEDICS
        _target = _stabilize_target(paramedics_roll=_para,
                                    current_body=_ally.state.current_body)
        actions.append(LegalAction(
            action_id=f"stabilize:{_ally.id}",
            kind="stabilize",
            target_id=_ally.id,
            power_xmlid=None, power_name=None,
            summary=(
                f"Stabilize {getattr(_ally, 'name', None) or _ally.id} at "
                f"{_ally.state.current_body} BODY — Paramedics {_target}- "
                f"to stop the bleeding (6E2 p107)"
            ),
        ))

    # PR-48/RAW: Coordinate attacks with same-phase allies against one
    # target. The driver resolves roll + join + execution semantics.
    # A MAN ON HIS OWN CANNOT COORDINATE. 6E2 p.44: a man cannot Coordinate with
    # himself. The offer was gated on `alive_enemies and allow_coordinate`, and
    # `allow_coordinate` is a parameter defaulting True that nothing in this
    # package ever sets -- so the only condition ever really tested was that
    # somebody was left to shoot at. Measured on the corral: 12 of 187 offers
    # went to a man with no standing ally, the last Cowboy alive invited to
    # coordinate with the dead. `run.py` passes fallen allies on purpose so a
    # chooser knows who it has lost; that list must not read as a partner.
    #
    # STILL UNENFORCED, and not enforceable here: 6E2 p.44 also requires
    # the partners to strike on the same DEX in the same Phase. This
    # function takes no `segment` and holds no phase table, so that half
    # belongs to the driver, which already resolves roll, join and
    # execution semantics.
    _standing_allies = [a for a in (allies or []) if not is_down(a)]
    if alive_enemies and allow_coordinate and _standing_allies:
        # A coordinate offer is power-agnostic (the attack is declared later),
        # so it is only worth offering against an enemy this actor could
        # actually contribute an attack to. Two conditions, and they are
        # deliberately NOT the same:
        #
        #   * a RANGED attack reaches across the map, and 6E2 p34 does not put
        #     it behind Reach — so an actor holding one can coordinate at any
        #     distance. Gating the offer on Reach alone would stop two snipers
        #     forty metres from a target from ever coordinating, which is the
        #     same over-gating this whole line of work exists to avoid.
        #   * an actor with only MELEE attacks can contribute nothing unless
        #     the enemy is already inside their Reach (6E2 p54). Coordination
        #     resolves on the pool's timing window, not after a half-move, so
        #     a "close" verdict is worth nothing here — "direct" only, the
        #     same standard Sweep and Throw use.
        # This is the construct the HAYMAKER offer below already uses
        # (``_has_ranged_attack or _has_landable_melee``), for the same reason:
        # Haymaker is likewise a power-agnostic declaration whose attack comes
        # later. Use ``_is_melee`` rather than a raw ``range_m > 0`` test so
        # the two agree — they diverge for any power with ``is_ranged=True``
        # and ``range_m=0``, which is exactly the shape a NORANGE limitation
        # will produce once the engine reads that modifier.
        _coord_has_ranged = any(not _is_melee(ap) for ap in attack_powers)
        for enemy in alive_enemies:
            if not _coord_has_ranged and _melee_gate(enemy.id) != "direct":
                continue
            actions.append(LegalAction(
                action_id=f"coordinate:{enemy.id}",
                kind="coordinate",
                target_id=enemy.id,
                power_xmlid=None, power_name=None,
                # WHAT IT BUYS, said to whoever chooses. A model seat
                # never took this offer (prod fight a7efcb02: 0 of 71), and
                # the summary told it only what the roll was.
                summary=(
                    f"Coordinate vs {_friendly(enemy)}, then attack him this "
                    f"Phase: a Teamwork roll (or Tactics/DEX 8-), Half Phase. "
                    f"Allies who join this Segment pool their STUN against "
                    f"his CON to Stun him (6E2 p44); where the campaign "
                    f"uses Multiple Attackers he is also -1 DCV per joined "
                    f"attacker after the first, to 1/2 DCV (6E2 p49)"
                ),
            ))
    # PR-18: Hold action — declare a held action to react when a
    # trigger fires. Phase is consumed on declare per 6E2 p20. Useful
    # when no current target deserves the attack but an ally is about
    # to act, OR when waiting for an enemy to leave cover.
    if alive_enemies:
        actions.append(LegalAction(
            action_id="hold",
            kind="hold",
            target_id=None, power_xmlid=None, power_name=None,
            summary=(
                "Hold action — wait for a trigger before acting "
                "(phase consumed; release on next phase to react)"
            ),
        ))
    # PR-69: release a previously-declared held action. One option
    # per open held-action row, passed in via open_held_action_ids: this
    # module is layer-clean and reads no database.
    if open_held_action_ids and alive_enemies:
        for held_id in open_held_action_ids:
            actions.append(LegalAction(
                action_id=f"release_held:{held_id}",
                kind="release_held",
                target_id=None, power_xmlid=None, power_name=None,
                summary=(
                    f"Release held action {held_id[:8]} — your "
                    f"trigger has fired; resolve the held intent now"
                ),
            ))
    # HAYMAKER (6E2 p.68, p.69): one per attack or Strike already on the
    # menu that +4 DC is a number for (`actions/haymaker.can_haymaker`). It
    # names THAT attack and lands at the end of the next Segment; -5 DCV
    # until then. Not while one is already in the air.
    if not haymaker_pending:
        from kirby_combat.actions import haymaker as _hay

        for wound in [a for a in actions if a.kind in ("attack", "strike")
                      and a.target_id and _hay.can_haymaker(a._attack_view)]:
            heavier = _hay.with_bonus(wound._attack_view, doubling=_ruling_for(actor))
            dice = dice_label(heavier)
            tail = (f" --- +4 DC ({dice}), lands at the end of the next "
                    f"Segment; -5 DCV until then")
            actions.append(LegalAction(
                action_id=f"{_hay.PREFIX}{wound.action_id}",
                kind="haymaker", target_id=wound.target_id,
                power_xmlid=wound.power_xmlid, power_name=wound.power_name,
                summary=f"Haymaker: {wound.summary}{tail}",
                # A judged page hides his DCV in the attack's own summary;
                # the Haymaker of it must not give it back.
                judged_summary=(f"Haymaker: {wound.judged_summary}{tail}"
                                if wound.judged_summary is not None else None),
                _attack_view=wound._attack_view,
            ))
    # PR-24: PRE attack vs the entire group of witnessing enemies
    # (6E2 p137). One roll, applied against each enemy's PRE. Useful
    # when the actor's PRE/5 is high enough to plausibly cow several
    # foes at once. Same dice eligibility (PRE/5 >= 1) as the single-
    # target version.
    if alive_enemies and len(alive_enemies) >= 2 and (s.pre // 5) >= 1:
        actions.append(LegalAction(
            action_id="presence_attack_group",
            kind="presence_attack_group",
            target_id=None, power_xmlid="PRESENCE_GROUP",
            power_name="Presence Attack (group)",
            summary=(
                f"Group PRE attack vs {len(alive_enemies)} enemies "
                f"(PRE/5 = {s.pre // 5}d6, one roll, individual "
                f"resolution per target)"
            ),
        ))

    # A CLIP GUN FIRES WHAT IS IN THE CLIP (6E1 p.332: a Charge a use; the
    # rounds loaded, `ammunition.clips`). The rounds loaded in each clip gun
    # he can fire, keyed as `spent_charges` keys its pool; None for every
    # other power, whose offers below are unchanged.
    def _clip_rounds_of(ap) -> int | None:
        from kirby_combat.charges import charge_pool

        if weapons is None:
            return None
        rounds = weapons.clip_rounds[actor.id]
        if not rounds:
            return None
        pool = charge_pool(source_power_of(actor, ap))
        return None if pool is None else rounds.get(pool[0])

    # A MULTIPLE ATTACK AT ONE TARGET (6E2 p.73-74; offer kind `rapid_fire`,
    # a stored name): three ranged attacks at one man, each at -4, ½ DCV,
    # Full Phase, a miss ends it. The other offer below spreads its
    # attacks across enemies. Ranged powers only. From a clip gun, no more
    # shots than the rounds loaded, and none below two (one shot is an
    # attack).
    if alive_enemies and attack_powers:
        for enemy in alive_enemies:
            for ap in attack_powers:
                if not ap.is_ranged:
                    continue
                # 6E2 p.75: an Autofire attack can be part of a Multiple Attack
                # only with the Rapid Autofire Skill (not modelled). Its own
                # burst is the `autofire` offer (`autofire_offers.py`).
                if getattr(ap, "autofire", None) is not None:
                    continue
                xmlid_upper = (ap.xmlid or "").upper()
                if xmlid_upper in {"MENTALBLAST", "EGO_ATTACK", "EGOATTACK"}:
                    continue
                # A BULLET DOES NOT WIDEN. Equipment Guide p.68: a bullet cannot
                # be Spread. Every firearm in the corral
                # arsenal carries the limitation and this offer ignored
                # it, so a gunfighter was invited 95 times across the
                # benchmarks to do something the rules forbid.
                if getattr(ap, "beam", False):
                    continue
                pname = ap.name or ap.xmlid.lower()
                # 3 shots, carried on the id (the resolver's `_offer_count`);
                # a clip gun's are capped to the rounds loaded.
                loaded = _clip_rounds_of(ap)
                shots = 3 if loaded is None else min(3, loaded)
                if shots < 2:
                    continue
                penalty = ("(-4 for three)" if shots == 3
                           else f"(-{2 * (shots - 1)} for {shots}, the rounds loaded)")
                actions.append(LegalAction(
                    action_id=f"{_power_action_id('rapid_fire', enemy.id, ap)}:{shots}",
                    kind="rapid_fire",
                    target_id=enemy.id,
                    power_xmlid=ap.xmlid,
                    power_name=ap.name or None,
                    summary=(
                        f"MULTIPLE ATTACK with {pname} at {_friendly(enemy)}: "
                        f"{shots} attacks, all at OCV {_multi_attack_ocv(s.ocv, shots)} "
                        f"{penalty}, ½ DCV, full-phase; a miss ends it "
                        f"(6E2 p.73)"
                    ),
                    _attack_view=ap,
                ))
    # PR-59: Multiple Attack — strike all alive enemies in one phase
    # at cumulative -2 OCV per additional target, half DCV per 6E2
    # p73. Surfaces as one action per attack power (target_id=None
    # signals "all alive enemies"). Only enumerated when there are
    # 2+ enemies — pointless for single-target.
    # PR-68: Sweep — HtH-only flavor of Multiple Attack (range_m
    # absent or 0). Same math, different framing for the picker.
    if len(alive_enemies) >= 2 and attack_powers:
        for ap in attack_powers:
            xmlid_upper = (ap.xmlid or "").upper()
            if xmlid_upper in {"MENTALBLAST", "EGO_ATTACK", "EGOATTACK"}:
                continue
            # 6E2 p.75, as the one-target offer above: no Autofire attack in a
            # Multiple Attack sequence without Rapid Autofire.
            if getattr(ap, "autofire", None) is not None:
                continue
            pname = ap.name or ap.xmlid.lower()
            is_hth = not ap.is_ranged
            kind = "sweep" if is_hth else "multiple_attack"
            label = "SWEEP" if is_hth else "MULTIPLE ATTACK"
            # 6E2 p54: every shot of a Sweep is a hand-to-hand attack, so it
            # can only touch enemies already inside the actor's Reach. Sweep
            # is FULL-PHASE, so there is no half-move in front of it — a
            # 'close' verdict is no use here and only 'direct' counts.
            # Without this the offer read "hit all N enemies" no matter how
            # far away they stood, and the resolver hit them all at
            # distance_m=0.0. Multiple Attack (ranged) is unaffected.
            if is_hth:
                reachable_enemies = [
                    e for e in alive_enemies
                    if _melee_gate(e.id) == "direct"
                ]
                # Fewer than 2 in reach is not a Sweep — the outer gate already
                # says the maneuver is pointless single-target, and a Sweep
                # narrowed to one enemy is a plain strike at ½ DCV.
                if len(reachable_enemies) < 2:
                    continue
            else:
                reachable_enemies = alive_enemies
                # A clip gun with fewer rounds than enemies: no Multiple
                # Attack at all of them, and which to leave out is not the
                # menu's to choose (`rapid_fire` still offers its shots).
                loaded = _clip_rounds_of(ap)
                if loaded is not None and loaded < len(reachable_enemies):
                    continue
            n = len(reachable_enemies)
            scope = (
                f"hit all {n} enemies" if n == len(alive_enemies)
                else f"hit the {n} of {len(alive_enemies)} enemies in reach"
            )
            actions.append(LegalAction(
                action_id=f"{_power_action_id(kind, 'self', ap)}:all",
                kind=kind,
                target_id=None,
                power_xmlid=ap.xmlid,
                power_name=ap.name or None,
                summary=(
                    f"{label} with {pname}: {scope}, EVERY shot at OCV "
                    f"{_multi_attack_ocv(s.ocv, n)} "
                    f"(-{2 * max(0, n - 1)} for {n} attacks); miss one and "
                    f"the rest miss too; full-phase, ½ DCV (6E2 p73)"
                ),
                _attack_view=ap,
                target_ids=tuple(e.id for e in reachable_enemies),
            ))
    # PR-47: Push — spend +5 END for +1 DC on a specific attack
    # (6E2 p.133). Per-power × per-enemy variant of attack with the
    # cost/damage tradeoff. We surface one "push" option per
    # (attack power × alive enemy) so the picker can choose which
    # attack to push without exploding the menu.
    if attack_powers:
        for enemy in alive_enemies:
            for ap in attack_powers:
                pname = ap.name or ap.xmlid.lower()
                xmlid_upper = (ap.xmlid or "").upper()
                if xmlid_upper in {"MENTALBLAST", "EGO_ATTACK", "EGOATTACK"}:
                    continue
                # A BULLET DOES NOT WIDEN. Equipment Guide p.68: a bullet cannot
                # be Spread. Every firearm in the corral
                # arsenal carries the limitation and this offer ignored
                # it, so a gunfighter was invited 95 times across the
                # benchmarks to do something the rules forbid.
                if getattr(ap, "beam", False):
                    continue  # mental attacks have their own kind
                # Reach spec §2 (extended): pushing a MELEE attack at range is
                # the same phantom-punch bug — gate it. Pushing a RANGED attack
                # at range is legal, so only gate when the power is melee.
                if _is_melee(ap) and _attack_gate(enemy.id, ap) != "direct":
                    continue
                # 6E2 p.133: nothing to spend, nothing to Push.
                if not _pushable(ap):
                    continue
                from kirby_combat.resolution.damage_taken import pushed_power

                # The dice as the resolver will roll them: a Killing die is
                # 3 DC (6E2 p.97), so 1d6K pushed is 1d6+1K, not 2d6K.
                pushed = pushed_power(ap, 1)
                actions.append(LegalAction(
                    action_id=_power_action_id("push", enemy.id, ap),
                    kind="push",
                    target_id=enemy.id,
                    power_xmlid=ap.xmlid,
                    power_name=ap.name or None,
                    summary=(
                        f"PUSH {pname} vs {_friendly(enemy)}: "
                        f"+1 DC ({dice_label(pushed)} instead of "
                        f"{dice_label(ap)}) for +5 END (6E2 p.133)"
                    ),
                    _attack_view=ap,
                ))
    # PR-47: Spread — each Damage Class given up is +1 OCV (6E2 p.49-50).
    # Surfaced as one "spread by 2" option per attack power × enemy when a
    # whole die is left of the attack (so its damage is non-trivial).
    if attack_powers:
        from kirby_combat.resolution.damage_taken import trimmed_power

        for enemy in alive_enemies:
            for ap in attack_powers:
                if ap.damage_type not in ("normal", "killing"):
                    continue
                # 6E2 p.50: an Area Of Effect does not Spread.
                if ap.area is not None:
                    continue
                spread = trimmed_power(ap, SPREAD_DCS)
                if spread.damage_dice < 1:
                    continue
                xmlid_upper = (ap.xmlid or "").upper()
                if xmlid_upper in {"MENTALBLAST", "EGO_ATTACK", "EGOATTACK"}:
                    continue
                # A BULLET DOES NOT WIDEN. Equipment Guide p.68: a bullet cannot
                # be Spread. Every firearm in the corral
                # arsenal carries the limitation and this offer ignored
                # it, so a gunfighter was invited 95 times across the
                # benchmarks to do something the rules forbid.
                if getattr(ap, "beam", False):
                    continue
                # Reach spec §2 (extended): spreading a MELEE attack at range is
                # phantom-punching — gate it. Ranged spread at range is legal.
                if _is_melee(ap) and _attack_gate(enemy.id, ap) != "direct":
                    continue
                pname = ap.name or ap.xmlid.lower()
                actions.append(LegalAction(
                    action_id=f"{_power_action_id('spread', enemy.id, ap)}:{SPREAD_DCS}",
                    kind="spread",
                    target_id=enemy.id,
                    power_xmlid=ap.xmlid,
                    power_name=ap.name or None,
                    summary=(
                        f"SPREAD {pname} vs {_friendly(enemy)}: "
                        f"sacrifice {SPREAD_DCS} Damage Classes "
                        f"({dice_label(ap)} → {dice_label(spread)}) "
                        f"for +{SPREAD_DCS} OCV (6E2 p50)"
                    ),
                    _attack_view=ap,
                ))
    # PR-22: Grab — physical hold on a single target. -1 OCV to hit and
    # -2 DCV while attempting it (6E2 p.66; p.56's table): a miss leaves
    # him at -2 DCV until his next Phase, a hold puts him at 1/2 DCV in its
    # place until it ends (6E2 p.66). The summary said "-2 DCV until
    # released", which was wrong both ways. Target loses actions until they
    # break free (STR contest) or the grabber releases.
    if s.str_ >= 5:
        for enemy in alive_enemies:
            # Reach spec §2 (extended): Grab is a pure STR melee maneuver —
            # inherently adjacency-required. Spec A has no move-and-grab
            # composite, so offer ONLY when within reach (gate == 'direct');
            # suppress on 'close'/'block' (AI closes via move/move_strike).
            if _melee_gate(enemy.id) != "direct":
                continue
            actions.append(LegalAction(
                action_id=f"grab:{enemy.id}",
                kind="grab",
                target_id=enemy.id,
                power_xmlid="GRAB", power_name=GRAB_NAME,
                summary=(
                    f"Grab {_friendly(enemy)} (-1 OCV to hit; -2 DCV until "
                    f"your next Phase if it misses, 1/2 DCV while you hold "
                    f"him)"
                ),
            ))
    # PR-32: Throw — only available when an enemy is currently held
    # (is_held flag on their session_combatant row). Damage = STR/5
    # d6N, target lands STR-scaled meters away. v1 assumes the actor
    # is the grabber (true in 1v1; multi-combatant disambiguation
    # via held_by_combatant_id is a follow-up). The held_target_ids
    # parameter lets the driver pre-compute who's eligible without
    # this function needing DB access.
    if s.str_ >= 5 and held_target_ids:
        held_set = set(held_target_ids)
        for enemy in alive_enemies:
            if enemy.id not in held_set:
                continue
            # 6E2 p56/p62: a Throw is hand-to-hand — you cannot hurl someone
            # you are not holding on to. ``held_target_ids`` is built from the
            # TARGET's bare ``is_held`` boolean, which records that SOMEBODY
            # has hold of them, not that THIS actor does and not where either
            # of them is standing. So an ally's Grab, or the actor's own Grab
            # followed by a move, left a held-but-distant enemy throwable from
            # across the arena — and the resolver auto-hits. Throw resolves
            # IMMEDIATELY, so a "close" verdict is worth nothing here: require
            # "direct", exactly as Sweep does.
            if _melee_gate(enemy.id) != "direct":
                continue
            throw_dc = s.str_ // 5
            from kirby_combat.actions.throw import standing_throw_distance_m
            actions.append(LegalAction(
                action_id=f"throw:{enemy.id}",
                kind="throw",
                target_id=enemy.id,
                power_xmlid="THROW", power_name="Throw",
                summary=(
                    f"Throw {_friendly(enemy)}: an Attack Roll at +0 OCV "
                    f"against his halved DCV; {throw_dc}d6N normal damage, "
                    f"{standing_throw_distance_m(s.str_):.0f}m away and "
                    f"prone (6E2 p.62, p.82); hit or miss, the hold ends"
                ),
            ))
    # PR-38: Mind Control — derived directly from hero.powers since
    # MINDCONTROL isn't in the engine's "attacks" filter (which is
    # damage-shaped powers only). On success, target gets a degree
    # ladder (none / ego_push / simple / contrary / violent) that
    # gates what commands the controller can issue.
    # PR-43: skip ALL mental-source powers when paralysis is active.
    if block_mental_powers:
        mind_control_powers: list = []
    else:
        # AT THE SPLIT (6E1 p.402-404): a slot holding nothing is not
        # offered, one holding part of its cost is offered at the dice its
        # points buy (`HeroCombatant.powers_at_split`). The same door for
        # every source-power scan below.
        mind_control_powers = actor.powers_at_split({"MINDCONTROL", "MIND_CONTROL"})
    from kirby_combat.mental.mind_control import ORDERS as _MC_ORDERS
    from kirby_combat.side import Side as _Side

    def _avg_md_ego(enemy) -> tuple[int, int]:
        return int(enemy.ego), int(enemy.md)

    for mc_power in mind_control_powers:
        # The dice count for a Mind Control power = levels (1d6 per
        # 5 Active Points, simplified to 1d6 per level for v1).
        mc_dice = getattr(mc_power, "levels", 0) or 0
        for enemy in alive_enemies:
            ego, md = _avg_md_ego(enemy)
            # WHO ELSE THE TARGET COULD FIGHT, and who his friends are, seen
            # from here: the actor's enemies other than the target, split by
            # the target's side. `spare` needs somebody else for him to
            # fight (else it is "stop fighting", beyond EGO+10 --- 6E1
            # p.254); `turn` needs friends for him to turn on.
            others = [e for e in alive_enemies if e.id != enemy.id]
            his_friends = [e for e in others if _Side.of(e) == _Side.of(enemy)]
            his_foes = [e for e in others if _Side.of(e).hostile_to(_Side.of(enemy))]
            for order, level in _MC_ORDERS.items():
                if order == "spare" and not his_foes:
                    continue
                if order == "turn" and not his_friends:
                    continue
                need = ego + level + md
                what = {
                    "spare": "leave you and yours alone and fight someone else",
                    "withdraw": "stop attacking and get out of the fight",
                    "turn": "attack his own allies",
                }[order]
                actions.append(LegalAction(
                    action_id=f"{_power_action_id('mind_control', enemy.id, mc_power)}:{order}",
                    kind="mind_control",
                    target_id=enemy.id,
                    power_xmlid=mc_power.xmlid,
                    power_name=getattr(mc_power, "name", None) or "Mind Control",
                    summary=(
                        f"Mind Control {_friendly(enemy)}: order him to {what}. "
                        f"OMCV {s.omcv} vs his DMCV to hit, then {mc_dice}d6 "
                        f"(avg {mc_dice * 3.5:.0f}) must reach {need} "
                        f"(EGO {ego} + {level} + Mental Defense {md}) or "
                        f"nothing happens; he gets a Breakout Roll before "
                        f"he obeys"
                    ),
                    _attack_view=mc_power,
                    order=order,
                ))
    # Mind Scan (6E1 p.261): how a mentalist finds a mind he cannot see.
    # Offered against each enemy he has NO mental line of sight to --- the
    # perception gate below drops it again for anyone he can already reach,
    # since scanning a mind in plain view buys nothing.
    if block_mental_powers:
        mind_scan_powers: list = []
    else:
        mind_scan_powers = actor.powers_at_split({"MINDSCAN", "MIND_SCAN"})
    for ms_power in mind_scan_powers:
        ms_dice = getattr(ms_power, "levels", 0) or 0
        for enemy in alive_enemies:
            if enemy.id in sight.mind_scan_locks:
                continue
            ego, md = _avg_md_ego(enemy)
            actions.append(LegalAction(
                action_id=_power_action_id("mind_scan", enemy.id, ms_power),
                kind="mind_scan",
                target_id=enemy.id,
                power_xmlid=ms_power.xmlid,
                power_name=getattr(ms_power, "name", None) or "Mind Scan",
                summary=(
                    f"Mind Scan for {_friendly(enemy)}'s mind (you cannot "
                    f"see him): OMCV {s.omcv} vs his DMCV, less a penalty "
                    f"for the minds around, then {ms_dice}d6 must reach "
                    f"{ego + 10 + md} to lock on. A lock lets your other "
                    f"mental powers reach him from your next Phase --- and "
                    f"lets his reach you"
                ),
                _attack_view=ms_power,
            ))
    # Sense-affecting §1 (Flash): a FLASH power blinds a target's Sense
    # Group(s) for ``max(0, BODY - Flash Defense)`` Segments. Like Mind
    # Control, FLASH isn't damage-shaped so it's absent from the engine's
    # ``attacks`` filter — read it straight off ``hero.powers``. It's a
    # RANGED, physical offer: the perception gate below keys it on
    # ``targetable_physical`` (the actor must perceive the target to blind
    # it), and the dedicated resolver (_resolve_flash) rolls Flash BODY vs
    # the target's Flash Defense and persists per-Sense-Group flashed rows.
    flash_powers = actor.powers_at_split({"FLASH"})
    for fl_power in flash_powers:
        fl_dice = getattr(fl_power, "levels", 0) or 0
        groups = sorted(flash_groups(fl_power)) or ["sight"]
        groups_label = "/".join(groups)
        for enemy in alive_enemies:
            actions.append(LegalAction(
                action_id=_power_action_id("flash", enemy.id, fl_power),
                kind="flash",
                target_id=enemy.id,
                power_xmlid=fl_power.xmlid,
                power_name=getattr(fl_power, "name", None) or "Flash",
                summary=(
                    f"Flash {_friendly(enemy)} ({fl_dice}d6 Flash BODY vs "
                    f"{groups_label}; blinds for BODY − Flash Defense "
                    f"Segments — drops them into the blind-combat tier)"
                ),
                _attack_view=fl_power,
            ))

    # PR-43: Mental Entangle — ENTANGLE power with a child modifier
    # whose xmlid is VERSUSEGO ("Works Against EGO" advantage).
    # Defended by Mental Defense, escape via 3d6 EGO Roll, mental
    # paralysis (target can't use mental powers while bound).
    def _has_versus_ego(power) -> bool:
        for m in getattr(power, "assigned_modifiers", []) or []:
            mx = (getattr(m, "xmlid", "") or "").upper()
            if mx == "VERSUSEGO":
                return True
        return False

    if block_mental_powers:
        mental_entangle_powers: list = []
    else:
        mental_entangle_powers = [
            p for p in actor.powers_at_split({"ENTANGLE"}) if _has_versus_ego(p)]
    # PR-63: physical Entangle (6E1 p215). ENTANGLE without VERSUSEGO.
    # Persisted separately on the row; escape via STR contest.
    physical_entangle_powers = [
        p for p in actor.powers_at_split({"ENTANGLE"}) if not _has_versus_ego(p)]
    for pe_power in physical_entangle_powers:
        body_dice = getattr(pe_power, "levels", 0) or 0
        for enemy in alive_enemies:
            actions.append(LegalAction(
                action_id=_power_action_id("entangle", enemy.id, pe_power),
                kind="entangle",
                target_id=enemy.id,
                power_xmlid=pe_power.xmlid,
                power_name=getattr(pe_power, "name", None) or "Entangle",
                summary=(
                    f"Entangle {_friendly(enemy)} ({body_dice}d6 BODY "
                    f"vs PD; target trapped, escape via STR contest)"
                ),
                _attack_view=pe_power,
            ))
    for me_power in mental_entangle_powers:
        body_dice = getattr(me_power, "levels", 0) or 0
        for enemy in alive_enemies:
            actions.append(LegalAction(
                action_id=_power_action_id("mental_entangle", enemy.id, me_power),
                kind="mental_entangle",
                target_id=enemy.id,
                power_xmlid=me_power.xmlid,
                power_name=getattr(me_power, "name", None) or "Mental Entangle",
                summary=(
                    f"Mental Entangle vs {_friendly(enemy)} "
                    f"({body_dice}d6 BODY vs Mental Defense; "
                    f"target paralyzed mental-powers-only until "
                    f"they roll EGO to escape)"
                ),
                _attack_view=me_power,
            ))
    # PR-42: Mental Illusion — same source-power discovery pattern as
    # Mind Control. Effect dice → degree ladder vs target EGO. The
    # target perceives a sensory hallucination until they make a
    # disbelief check. Doesn't directly damage STUN/BODY (6E1 p251).
    if block_mental_powers:
        mental_illusion_powers: list = []
    else:
        mental_illusion_powers = actor.powers_at_split(
            {"MENTALILLUSION", "MENTAL_ILLUSION"})
    # PR-44: Telepathy — read thoughts. Effect roll vs target EGO →
    # degree (surface_thoughts → specific_memories → deep_thoughts →
    # subconscious). Doesn't damage. Intel arrives via the resolver's
    # result_payload, which lands in ActionResolved and is visible
    # in subsequent turn history.
    if block_mental_powers:
        telepathy_powers: list = []
    else:
        telepathy_powers = actor.powers_at_split({"TELEPATHY"})
    for tp_power in telepathy_powers:
        tp_dice = getattr(tp_power, "levels", 0) or 0
        for enemy in alive_enemies:
            actions.append(LegalAction(
                action_id=_power_action_id("telepathy", enemy.id, tp_power),
                kind="telepathy",
                target_id=enemy.id,
                power_xmlid=tp_power.xmlid,
                power_name=getattr(tp_power, "name", None) or "Telepathy",
                summary=(
                    f"Read {_friendly(enemy)}'s thoughts "
                    f"({tp_dice}d6 effect vs target EGO; degree gates "
                    f"intel depth: surface → memories → deep → "
                    f"subconscious)"
                ),
                _attack_view=tp_power,
            ))
    # Mental Illusions (6E1 p.248): like Mind Control's order, the illusion is
    # named BEFORE the roll and sets the level needed, so it is part of the
    # offer --- one per (target x illusion x power). See
    # `mental/mental_illusion.ILLUSIONS` for the set and its pages.
    from kirby_combat.mental.mental_illusion import (
        ILLUSIONS as _ILLUSIONS, illusory_attack_dice as _illusory_dice,
    )

    for mi_power in mental_illusion_powers:
        mi_dice = getattr(mi_power, "levels", 0) or 0
        mi_ap = int(float(getattr(mi_power, "active_cost", 0) or 0))
        for enemy in alive_enemies:
            ego, md = _avg_md_ego(enemy)
            his_friends = [e for e in alive_enemies
                           if e.id != enemy.id and _Side.of(e) == _Side.of(enemy)]
            for illusion in _ILLUSIONS:
                # Friends shown as foes needs friends to show.
                if illusion.allies_as_foes and not his_friends:
                    continue
                # 6E1 p.251 caps an illusory attack at the power's Active
                # Points; a power that states none cannot be priced.
                if illusion.harm is not None and mi_ap <= 0:
                    continue
                need = ego + illusion.level + md
                harm = ""
                if illusion.harm is not None:
                    harm = (f"; if he believes it, up to "
                            f"{_illusory_dice(need, mi_ap)}d6 against his ED, once")
                actions.append(LegalAction(
                    action_id=(f"{_power_action_id('mental_illusion', enemy.id, mi_power)}"
                               f":{illusion.name}"),
                    kind="mental_illusion",
                    target_id=enemy.id,
                    power_xmlid=mi_power.xmlid,
                    power_name=getattr(mi_power, "name", None) or "Mental Illusion",
                    summary=(
                        f"Mental Illusion on {_friendly(enemy)}: {illusion.shows}. "
                        f"OMCV {s.omcv} vs his DMCV to hit, then {mi_dice}d6 "
                        f"(avg {mi_dice * 3.5:.0f}) must reach {need} "
                        f"(EGO {ego} + {illusion.level} + Mental Defense {md}) or "
                        f"nothing happens; he gets a Breakout Roll before he "
                        f"believes it{harm}"
                    ),
                    _attack_view=mi_power,
                    order=illusion.name,
                ))
    # PR-35: Trip — knock the target prone (6E2 p83). -1 OCV, no
    # damage, on hit the target's is_prone flag flips. Prone targets
    # take +2 OCV from melee attackers, -2 to their own OCV. Half-
    # phase action.
    if s.str_ >= 5:
        for enemy in alive_enemies:
            # Reach spec §2 (extended): Trip is a pure STR melee maneuver —
            # offer ONLY within reach (direct band). Suppress on close/block.
            if _melee_gate(enemy.id) != "direct":
                continue
            actions.append(LegalAction(
                action_id=f"trip:{enemy.id}",
                kind="trip",
                target_id=enemy.id,
                power_xmlid="TRIP", power_name=TRIP_NAME,
                summary=(
                    f"Trip {_friendly(enemy)}: half-phase, -1 OCV, "
                    f"target falls prone (-2 to their OCV, +2 to "
                    f"melee attackers next phase)"
                ),
            ))
    # Disarm --- knock a weapon out of the target's hand (6E2 p.60). Offered
    # per weapon in his hand (`kirby_combat.weapons`): a man holding nothing
    # has nothing to be disarmed of. And picking one up off the ground (6E2
    # p.23, p.60), within reach or a Half Move.
    from kirby_combat.actions.martial_offers import disarm_offers, pick_up_offers

    if s.str_ >= 5:
        actions.extend(disarm_offers(
            enemies=alive_enemies, melee_gate=_melee_gate, friendly=_friendly,
            weapons=weapons))
    actions.extend(pick_up_offers(
        actor, scene=scene, weapons=weapons, reach_m=reach_m,
        half_move_m=half_move_m))
    # And a clip off the ground, the same way (`actions.clip_offers`; 6E2 p.60).
    from kirby_combat.actions.clip_offers import pick_up_clip_offers

    actions.extend(pick_up_clip_offers(
        actor, scene=scene, weapons=weapons, reach_m=reach_m,
        half_move_m=half_move_m))
    # PR-33: Move-By + Move-Through — velocity-based maneuvers per
    # 6E2 p70. Both require a scene (positions must exist) and at
    # least minimal RUNNING. Move-By is half-phase, Move-Through
    # full-phase; the picker chooses based on damage-vs-self-risk
    # tradeoff. Damage scales with velocity, so high-RUNNING
    # combatants make these their bread and butter.
    if has_scene and s.str_ >= 5:
        try:
            running_m = actor.hero.characteristic_value("RUNNING")
        except Exception:
            running_m = 12.0
        if running_m and running_m >= 6.0:
            # Pre-compute the damage envelope so the summary can LEAD
            # with what the picker cares about (DCs landed) instead of
            # the cost (-OCV / -DCV / self-damage). Magnum-class
            # models take the first numeric they see as the salient
            # tradeoff; burying damage behind penalties biases them
            # away from these maneuvers.
            mb_str_dc = (s.str_ // 2) // 5
            mb_vel_dc = int(running_m // 10)
            mb_total = mb_str_dc + mb_vel_dc
            mt_str_dc = s.str_ // 5
            mt_vel_dc = int(running_m // 6)
            mt_total = mt_str_dc + mt_vel_dc
            mt_ocv_pen = int(running_m // 10)
            # 6E2 p54 + p70: a velocity maneuver is a CONTACT attack — the
            # damage comes from running into someone. So the offer is gated
            # not on where the enemy is now (the actor is meant to be far
            # away and charge) but on whether the charge can actually END in
            # contact: run ``movement_reach`` toward them with this
            # maneuver's own movement budget and ask the engine whether the
            # landing is within reach. Without this the offer was
            # unconditional and the resolver teleported the attacker to the
            # target's x/y with z untouched — 34 STUN delivered from a
            # rooftop to a street six metres below.
            #
            # This gate got MORE load-bearing as a side effect of correcting
            # base reach to 1m: direct strikes are refused more often, so an
            # unconditional velocity maneuver is picked more.
            #
            # Budgets follow the maneuvers' own phase costs, as the resolver
            # states them: Move-Through is full-phase and spends the whole
            # running allowance; Move-By is half-phase and spends half.
            # No scene geometry (legacy ``has_scene`` without positions) ⇒
            # nothing to judge ⇒ ungated, as everywhere else.
            def _charge_connects(enemy_id: str, budget_m: float) -> bool:
                # `martial_offers.charge_connects`: the Running case of
                # `reach.closes_on`, with the menu's no-geometry contract.
                from kirby_combat.actions.martial_offers import charge_connects

                try:
                    return charge_connects(actor, enemy_id, scene=scene,
                                           budget_m=budget_m, reach_m=reach_m)
                except Exception:  # noqa: BLE001
                    # A scene this enumerator cannot walk is a scene it cannot
                    # judge, so it does not gate — the same fail-open contract
                    # every other gate here follows, and the resolution-side
                    # check still fires. (Several suites pass a stub scene
                    # object that carries only the fields THEY need.)
                    return True

            for enemy in alive_enemies:
                # A FULL MOVE for both. 6E2 p.70: a Move By is a Full Move that
                # carries him past the target (the flyer covers his whole 30m);
                # it is a Half Phase of TIME, not a Half Move of distance.
                if _charge_connects(enemy.id, running_m):
                    actions.append(LegalAction(
                        action_id=f"move_by:{enemy.id}",
                        kind="move_by",
                        target_id=enemy.id,
                        power_xmlid="MOVE_BY", power_name=MOVE_BY_NAME,
                        summary=(
                            f"Move-By {_friendly(enemy)}: "
                            f"{mb_total}d6N normal damage "
                            f"(STR/2 + vel/10, half-phase). "
                            f"Cost: -2 OCV / -2 DCV, 1/3 self-damage."
                        ),
                    ))
                if _charge_connects(enemy.id, running_m):
                    actions.append(LegalAction(
                        action_id=f"move_through:{enemy.id}",
                        kind="move_through",
                        target_id=enemy.id,
                        power_xmlid="MOVE_THROUGH", power_name=MOVE_THROUGH_NAME,
                        summary=(
                            f"Move-Through {_friendly(enemy)}: "
                            f"{mt_total}d6N normal damage "
                            f"(STR + vel/6, full-phase, BIG hit). "
                            f"Cost: -{mt_ocv_pen} OCV / -3 DCV, "
                            f"1/2 self-damage."
                        ),
                    ))
    # WOUNDED IS A RUNG, AND THE RUNG LIVES IN ONE PLACE. This kept its
    # own reading of "<½ STUN" -- `current_stun < max_stun // 2`, integer
    # division against a rounded percentage -- so the menu and the tactic
    # layer could disagree about the same fighter: at max_stun 45, `//2`
    # is 22, half is 22.5, and a man at 22 STUN was offered a Recover by
    # the menu while `classify_health` called him healthy. It asks
    # `stun_percent` now: one expression of the number, one reading of it.
    #
    # THE STUN RUNG, NOT THE LADDER. `classify_health` would be the
    # tidier-looking call and it is the WRONG one here: it answers
    # "critical" for BODY at or below zero whatever the STUN is, so it
    # would offer a Recovery to a man at full STUN and 0 BODY who was
    # never offered one before. 6E2 p.129 prices a Recovery in STUN and
    # END; no page was found that makes a Recovery the answer to a BODY
    # wound, and a rule change with no citation is a rule invented. The
    # offer stays where it was, said through the one door.
    #
    # The END half likewise stays here. It is not a health rung at all --
    # a fresh fighter low on END is offered a Recovery and is not
    # "wounded" by any reading -- and the ladder deliberately knows
    # nothing about END.
    if (
        stun_percent(actor) < STUN_WOUNDED_PCT
        or actor.state.current_end < s.max_end // 3
    ):
        actions.append(LegalAction(
            action_id="recover",
            kind="recover",
            target_id=None, power_xmlid=None, power_name=None,
            summary=(
                f"Recover — regain {s.rec} STUN + {s.rec} END "
                f"(skip phase, sitting-duck DCV ½)"
            ),
        ))

    # Getting up (6E2 p.49): standing up takes a Half Phase Action. Offered only
    # to a man on the ground; `prone` is folded from the fight by the caller
    # (`loop/run.py`), the same way `can_abort` is.
    if prone:
        actions.append(LegalAction(
            action_id="stand_up",
            kind="stand_up",
            target_id=None, power_xmlid=None, power_name=None,
            summary=(
                "Stand up — get off the ground (takes this Phase; until you "
                "do you are at ½ DCV and -2 OCV, 6E2 p.49, p.127)"
            ),
        ))

    # ── Movement (PR-9 + movement spec §3) ──────────────────────────────────
    #
    # Movement only makes sense when the session has a scene with positions.
    #
    # When the driver threads the actor's ``movement_view()`` (``movement``) +
    # the hydrated ``scene`` (with positions in ``scene.combatant_positions``),
    # we enumerate EVERY available mode (running / leaping / flight /
    # teleportation / swimming / tunneling), each gated by the engine
    # ``movement_reach`` against the real geometry — so a runner blocked by a
    # wall + elevation gets NO running offer while a leaper that clears the wall
    # does (spec §3 done-means). RUNNING keeps the bare ``move:<enemy>`` /
    # ``move_strike:<enemy>:<xmlid>`` ids (low churn — existing move tests are
    # unchanged); every other mode adds a ``:<mode>:`` segment.
    #
    # Action-id shape: ``move:<enemy>`` (running alias) / ``move:<mode>:<enemy>``;
    #                  ``move_strike:<enemy>:<xmlid>`` / ``move_strike:<mode>:<enemy>:<xmlid>``.
    # The mode is also carried explicitly on ``LegalAction.mode`` for the
    # resolver (Task 2.2).
    #
    # Distance rule: a pure reposition ``move`` uses the FULL combat distance
    # toward the enemy and is offered only when ``movement_reach`` is
    # ``reachable`` (a blocked mode lands short → not offered — keeps the gate
    # crisp + consistent with the move_strike gate). A ``move_strike`` composite
    # uses the HALF-move distance (move + strike in one phase, mirroring the
    # RUNNING half-move) and is offered when the half-move lands within melee
    # ``reach_m`` of the enemy.
    _gated_movement = (
        has_scene and movement and scene is not None
        and (getattr(scene, "combatant_positions", None) or {}).get(actor.id)
        is not None
    )
    if _gated_movement:
        from kirby_combat.reach import movement_reach

        positions = scene.combatant_positions
        actor_pos = positions[actor.id]
        # Dedup the capability list by mode, keeping the max combat_m (a VPP can
        # surface two FLIGHT entries — mirror movement_view's note).
        best_by_mode: dict[str, Any] = {}
        for cap in movement:
            cap_mode = getattr(cap, "mode", None)
            if not cap_mode:
                continue
            cur = best_by_mode.get(cap_mode)
            if cur is None or (cap.combat_m or 0) > (cur.combat_m or 0):
                best_by_mode[cap_mode] = cap

        # Best melee attack for the move_strike composite (highest dice). Mirrors
        # the RUNNING close+strike; None ⇒ no melee ⇒ no move_strike offered.
        melee_attacks = [ap for ap in attack_powers if _is_melee(ap)]
        # EVERY melee attack he has, and his bare hands --- the same set the
        # reach-gated blocks above offer when he is already adjacent. This
        # used to be the single best one, while three other blocks offered
        # the rest on straight-line distance alone (see the attack block).
        # The bare STR strike joins unless a Hand-to-Hand Attack power
        # already stands for it, the same rule the STR block applies.
        _close_with = list(melee_attacks)
        if s.str_ >= 5 and not any(
                (ap.xmlid or "").upper() in {"HANDTOHANDATTACK", "HA"}
                for ap in melee_attacks):
            try:
                bare = actor.str_strike_view()
            except Exception:
                bare = None
            # A man with no attack to use already has his bare hands AS his
            # attack (`attack_powers` above), and one choice is offered once.
            if bare is not None and _src_id(bare) not in {_src_id(ap) for ap in melee_attacks}:
                _close_with.append(bare)

        def _close_to_reach(mode: str, actor_pos: Any, enemy_pos: Any,
                            half_m: float, reach: float) -> Any:
            """Where a half move in ``mode`` lands within ``reach`` of him,
            or None when it cannot (6E2 p.54: a blow needs him in Reach)."""
            strike_pt = _point_within_reach(actor_pos, enemy_pos, reach)
            ms = movement_reach(
                mode, actor_pos, strike_pt, half_m, scene,
                combatant_id=actor.id,
            )
            # Require reachable=True so a blocked/unknown mode whose
            # landing falls back to from_pos never fires move_strike
            # just because the actor already stands adjacent to the enemy.
            if ms.reachable and within_reach(
                    _xyz_dist(ms.landing, enemy_pos), reach).in_reach:
                return ms.landing
            # Modes that must land on a supported surface (teleport)
            # can't aim at a mid-air point ``reach`` short of an
            # elevated enemy; retry aiming at the enemy's own
            # (supported) position — landing there is within reach.
            # Only count this retry if the mode is actually reachable.
            ms2 = movement_reach(
                mode, actor_pos, enemy_pos, half_m, scene,
                combatant_id=actor.id,
            )
            if ms2.reachable and within_reach(
                    _xyz_dist(ms2.landing, enemy_pos), reach).in_reach:
                return ms2.landing
            return None

        for enemy in alive_enemies:
            enemy_pos = positions.get(enemy.id)
            if enemy_pos is None:
                continue
            for mode, cap in best_by_mode.items():
                combat_m = float(cap.combat_m or 0)
                if combat_m <= 0:
                    continue
                half_m = combat_m / 2.0
                is_running = mode == "running"

                # ── pure reposition: full combat distance toward the enemy.
                repos = movement_reach(
                    mode, actor_pos, enemy_pos, combat_m, scene,
                    combatant_id=actor.id,
                )
                # move_strike (half-move + strike) is offered independently of
                # whether the full reposition ``move`` succeeds — intentional per
                # HERO half-move-and-strike rules: the actor may be able to close
                # to striking range on a half-move even when a full reposition is
                # blocked, so an enemy may get a move_strike offer without a move
                # offer.
                # PROGRESS, NOT ARRIVAL. `reachable` means the move gets all
                # the way there, so gating on it offered a step toward a man
                # only when one move would reach him --- and twenty metres
                # off on open ground, nobody could walk toward anybody. The
                # move is worth offering when the landing `movement_reach`
                # found is genuinely closer; where it stops (short, or at a
                # wall) is the resolver's honest answer, the same call.
                #
                # AND PROGRESS ONLY, TO WHERE THE MOVE REALLY STOPS. This read
                # `reachable or closer`, with `closer` measured to the
                # enemy's own spot, which `movement_reach` calls reachable.
                # The move never ends there: it stops at the edge of his
                # personal space (`placement.PERSONAL_SPACE_M`, Peter's
                # 2026-10-31 ruling; `placement.landing_of` acts on it). A
                # man already inside that edge was offered the whole Phase to
                # cover no ground, and doctrine took it 190 times in one
                # fight (tests/loop/test_no_move_to_nowhere.py).
                from kirby_combat.placement import PERSONAL_SPACE_M

                closer = (_xyz_dist(actor_pos, enemy_pos)
                          - max(_xyz_dist(repos.landing, enemy_pos), PERSONAL_SPACE_M))
                if closer >= _SAME_SPACE_M:
                    aid = (
                        f"move:{enemy.id}" if is_running
                        else f"move:{mode}:{enemy.id}"
                    )
                    # A FULL MOVE (6E2 p.24; `action_time`: "move" is
                    # FULL). It called itself a "Half-move" that "cuts
                    # range penalty next phase", so a shooter read it as
                    # step-up-and-fire; the Half Move that is that offer
                    # is `half_phase_offers.half_move_offers`.
                    summary = (
                        f"Full Move toward {_friendly(enemy)} "
                        f"({mode}, up to {combat_m:g}m): the whole Phase, "
                        f"no attack (6E2 p.24)"
                    )
                    actions.append(LegalAction(
                        action_id=aid, kind="move", target_id=enemy.id,
                        power_xmlid=None, power_name=None, summary=summary,
                        mode=mode,
                    ))

                # ── move-and-strike: HALF-move to within melee reach, strike.
                # move_strike is offered independently of the full reposition
                # move above — see the comment there for the HERO rationale.
                # EACH ATTACK CLOSES TO ITS OWN REACH (6E2 p.54, plus its
                # weapon's, 6E2 p.201): a pole stops 3m short of him, a fist
                # 1m. One landing per distinct reach, so a man with a pole
                # and his hands has two; the longest is the pole's.
                landings: dict[float, Any] = {}
                for ap in _close_with:
                    r = attack_reach_m(actor, ap)
                    if r not in landings:
                        landings[r] = _close_to_reach(
                            mode, actor_pos, enemy_pos, half_m, r)
                    landing = landings[r]
                    if landing is None:
                        continue
                    # THE LANDING THE CHECK FOUND is where the resolver goes:
                    # `reposition_dest`, the same contract the reposition
                    # offers keep. The resolver used to re-derive its own
                    # destination on a straight line, so the menu could
                    # check one place and the engine walk to another.
                    pname = ap.name or (ap.xmlid or "").lower()
                    src = _src_id(ap) or ap.xmlid
                    aid = (
                        f"move_strike:{enemy.id}:{src}" if is_running
                        else f"move_strike:{mode}:{enemy.id}:{src}"
                    )
                    summary = (
                        f"Close to within reach via Running, then strike "
                        f"{_friendly(enemy)} with {pname}"
                    ) if is_running else (
                        f"Close via {mode.title()} (up to {half_m:g}m), "
                        f"then strike {_friendly(enemy)} with {pname}"
                    )
                    actions.append(LegalAction(
                        action_id=aid, kind="move_strike",
                        target_id=enemy.id, power_xmlid=ap.xmlid,
                        power_name=ap.name or None, summary=summary,
                        _attack_view=ap, mode=mode,
                        reposition_dest=(landing.x, landing.y, landing.z),
                    ))

    elif has_scene:
        # Legacy / scene-without-positions fallback (PR-9): no movement view or
        # no positions threaded → offer the unconditional RUNNING half-move per
        # enemy (the pre-§3 behavior; ungated). Scene-less callers + tests that
        # pass ``has_scene=True`` without ``movement``/``scene`` rely on this.
        running_m = actor.hero.characteristic_value("RUNNING")
        half_move_m = max(0, running_m // 2)
        if half_move_m > 0:
            for enemy in alive_enemies:
                actions.append(LegalAction(
                    action_id=f"move:{enemy.id}",
                    kind="move",
                    target_id=enemy.id, power_xmlid=None, power_name=None,
                    summary=(
                        f"Full Move toward {_friendly(enemy)} "
                        f"(running, up to {running_m}m): the whole Phase, "
                        f"no attack (6E2 p.24)"
                    ),
                    mode="running",
                ))

    # ── Perception §2: the targeting gate ───────────────────────────────────
    #
    # An actor may only TARGET an enemy its character perceives. We compute the
    # engine ``perceive(actor, enemy, scene)`` ONCE per enemy (threading the
    # per-enemy invisible/hidden concealment the driver supplies) and apply a
    # three-tier, attack-type-aware gate to every targeted offer for that enemy:
    #
    #   * PHYSICAL offer (anything targeted that isn't a mental-attack kind):
    #       - kept as-is iff ``perceive.targetable_physical``;
    #       - else, if the enemy is ADJACENT (``_melee_gate == "direct"``), keep
    #         HtH-only physical offers, marking them ``blind`` (Task 2 applies
    #         the ½ OCV/½ DCV penalty), and DROP ranged physical offers;
    #       - else DROP all physical offers vs this enemy.
    #   * MENTAL offer (kind in ``_MENTAL_ACTION_KINDS``): kept iff
    #     ``perceive.targetable_mental``; else dropped.
    #
    # A scene-less call (no positions for either combatant) → perceive
    # returns targetable, so nothing is gated. Offers that are NOT targeted at
    # an alive enemy (dodge / set / recover / move / force_wall / construct
    # attacks / ally aid+heal / group/multi-target) pass through untouched.
    #
    # THE ONE DOOR, AND NO FAIL-OPEN (fix round 1, review I4, RULING F10).
    # Each enemy is read through `sight.Sight.of`: the stat-block grounding
    # (6E2 p.7's normal human), the concealment, his Flash, his Mind Scan
    # locks and this Phase's RECORDED perception dice (`sight.roll_perception`,
    # rolled by the loop with the Phase's roller). It draws no dice, so the
    # menu is the same however many times it is built. It used to call
    # `perceive` bare, which drew fresh unseeded dice for a Fringe roll or a
    # Stealth contest, inside an ``except Exception`` that read any fault as
    # "he sees him".
    _enemy_ids = {e.id for e in alive_enemies}

    def _gate_targeted(action: LegalAction, perc: Any, gate_band: str) -> LegalAction | None:  # noqa: E501
        """Return the (possibly ``blind``-marked) action to keep, or None to
        drop it, given the per-enemy ``perceive`` result + reach band."""
        if action.kind == "mind_scan":
            # A scan is how you GET mental line of sight; a mind already in
            # reach has nothing to find (6E1 p.261).
            return None if perc.targetable_mental else action
        if action.kind in _MENTAL_ACTION_KINDS:
            if not perc.targetable_mental:
                return None
            # Mind Control through a Mind Scan lock alone: he needs the
            # Telepathic Advantage on his Mind Control, Telepathy through the
            # lock at the same time, or some other way to speak at a distance
            # (6E1 p.264). An order nobody can hear is not given.
            if (action.kind == "mind_control" and perc.via == ("mindscan",)
                    and not _has_modifier(action._attack_view, "TELEPATHIC")):
                return None
            return action
        # Physical offer.
        if perc.targetable_physical:
            return action
        # Unperceived physically. Only HtH offers survive, and only when the
        # actor is adjacent (within reach) — then they resolve blind.
        if gate_band == "direct" and action.kind in _HTH_ACTION_KINDS:
            action.blind = True
            return action
        return None

    if _enemy_ids:
        perc_by_enemy = {enemy.id: sight.of(actor, enemy, scene)
                         for enemy in alive_enemies}

        gated: list[LegalAction] = []
        for a in actions:
            tid = a.target_id
            if tid is None or tid not in _enemy_ids:
                gated.append(a)          # not an enemy-targeted offer
                continue
            if a.kind in _MOVEMENT_ACTION_KINDS:
                gated.append(a)          # movement is repositioning, not a lock
                continue
            if a.kind in _ESCAPE_KINDS:
                # Breaking free of the man who HOLDS him is not a shot at
                # somebody he must see: he has hold of him. The gate dropped
                # a Grab's escape whenever the grabber was Invisible or out
                # of sight, so a man held by Ravel (Active Camouflage) was
                # offered no way out in any fight (6E2 p.62-64 give him one).
                gated.append(a)
                continue
            kept = _gate_targeted(a, perc_by_enemy[tid], _melee_gate(tid))
            if kept is not None:
                gated.append(kept)
        actions = gated

        # Repositioning §2 (offensive ``reposition_strike``): when an enemy is
        # OCCLUDED (a wall blocks the line of fire) or OUT-OF-RANGE, offer a
        # move-to-a-clear-vantage-and-fire composite — IF a movement mode can
        # reach a line-of-sight-clear vantage. We REUSE the per-enemy
        # ``perceive`` result already computed for the gate above (``Perception.
        # kind``), so perception is never recomputed.
        #
        # For each qualifying enemy, for each movement mode the actor has, ask
        # the engine ``nearest_visible_point`` for a vantage within reach
        # (radius = half-move = combat_m/2; a reposition spends a half-move so
        # the other half-phase can fire). ``require_support`` is derived from
        # the mode: a mode that cannot hover is never offered a mid-air
        # destination it would be rejected from by ``movement_reach``. Validate
        # it's actually reachable + supported via ``movement_reach``, and —
        # for TELEPORTATION — require the
        # destination be VISIBLE from the actor (``has_line_of_sight``): no blind
        # blink to an unseen landing. One best offer per (enemy × mode), capped
        # at ≤3 per enemy so the menu stays scannable. The destination rides on
        # ``reposition_dest`` for the Task-2 resolver.
        #
        # FAIL-OPEN: any visibility / movement error → no offer for that mode
        # (never breaks the menu). Scene-less / no positions → no reposition.
        # Only OCCLUDED triggers offensive repositioning — the engine's
        # perceive() emits visible/occluded/hidden/invisible, never a distinct
        # "out_of_range" kind (a far-but-visible enemy is `visible`/targetable).
        # "Move closer because you're out of *range*" is a separate follow-up
        # (needs a distance-vs-attack-range check, not a perception kind) and is
        # partly covered by the existing move-toward / move_strike close.
        _REPOSITION_TRIGGER_PERCEPTIONS = ("occluded",)
        positions = (getattr(scene, "combatant_positions", None) or {}) if scene is not None else {}
        actor_pos = positions.get(actor.id)
        if scene is not None and actor_pos is not None:
            try:
                movement_caps = list(actor.movement_view())
            except Exception:
                movement_caps = []
            # The fire half of the composite uses the actor's strongest RANGED
            # damaging attack (you reposition to restore a LINE OF FIRE). Fall
            # back to the strongest damaging attack of any kind so a melee-only
            # actor still gets a reposition-and-hit offer.
            _ranged = ranged_damaging_attacks(attack_powers)
            _damaging = [ap for ap in attack_powers if (ap.damage_dice or 0) > 0]
            _best_pool = _ranged or _damaging
            best_attack = (
                max(_best_pool, key=lambda ap: ap.damage_dice or 0)
                if _best_pool else None
            )
            # NOT gated on best_attack. reposition_vantage is documented as a
            # full-move NO-ATTACK move toward a line of fire, yet it sat under
            # `best_attack is not None`, so a character with no ranged attack
            # pool was never offered it. That is precisely the brick with a
            # wall in front of him: the direct run is blocked (_running is a
            # straight-line check and stops at any wall), no vantage is
            # offered, and the only remaining way to make progress is to
            # demolish the wall. Which is what he did, repeatedly.
            # The STRIKE loop below still requires an attack; the vantage
            # loop no longer does.
            if movement_caps:
                from kirby_combat.resolution.line_of_sight import (
                    has_line_of_sight,
                )
                from kirby_world.movement_legality import mode_requires_support
                from kirby_combat.reach import movement_reach
                from kirby_world.visibility import nearest_visible_point

                # Named only when there IS one: the vantage loop below runs
                # without an attack (see above), and reading the name first
                # crashed the menu of a man whose attacks do no damage dice.
                best_name = ((best_attack.name or (best_attack.xmlid or "").lower())
                             if best_attack is not None else None)
                for enemy in alive_enemies:
                    perc = perc_by_enemy[enemy.id]
                    if perc.kind not in _REPOSITION_TRIGGER_PERCEPTIONS:
                        continue
                    enemy_pos = positions.get(enemy.id)
                    if enemy_pos is None:
                        continue
                    offered_for_enemy = 0
                    strike_dests: set[tuple[str, tuple[float, float, float]]] = set()
                    for cap in movement_caps:
                        # Move-and-fire needs something to fire.
                        if best_attack is None:
                            break
                        # Evaluate EVERY mode's free half-move reach, even
                        # after the offer cap below is hit — strike_dests
                        # feeds the paid-Push suppression guard further down,
                        # which must hold regardless of the cap. Only
                        # whether we APPEND an offer is capped at 3.
                        half_move = float(getattr(cap, "combat_m", 0.0)) / 2.0
                        if half_move <= 0.0:
                            continue
                        try:
                            dest = nearest_visible_point(
                                actor_pos, enemy_pos, scene,
                                radius=half_move,
                                vertical_reach=float(getattr(cap, "vertical_m", 0.0)),
                                require_support=mode_requires_support(cap.mode),
                            )
                            if dest is None or dest == actor_pos:
                                continue
                            outcome = movement_reach(
                                cap.mode, actor_pos, dest, half_move, scene,
                                combatant_id=actor.id,
                            )
                            if not outcome.reachable:
                                continue
                            if cap.mode == "teleportation" and not has_line_of_sight(
                                scene, actor_pos, dest,
                            ):
                                continue  # no blind blink to an unseen landing
                        except Exception:
                            continue  # fail-open: no offer on error
                        strike_dests.add((cap.mode, (dest.x, dest.y, dest.z)))
                        if offered_for_enemy >= 3:
                            continue
                        actions.append(LegalAction(
                            action_id=f"reposition_strike:{cap.mode}:{offered_for_enemy}",
                            kind="reposition_strike",
                            target_id=enemy.id,
                            power_xmlid=best_attack.xmlid,
                            power_name=best_attack.name or None,
                            summary=(
                                f"Reposition via {cap.mode} to a clear vantage "
                                f"({dest.x:.1f}, {dest.y:.1f}, {dest.z:.1f}) and "
                                f"fire at {_friendly(enemy)} with {best_name}"
                            ),
                            mode=cap.mode,
                            reposition_dest=(dest.x, dest.y, dest.z),
                            _attack_view=best_attack,
                        ))
                        offered_for_enemy += 1

                    # XCOM's Dash: spend the WHOLE phase moving to a vantage
                    # the half-move cannot reach, forgoing this phase's
                    # attack. Offered ALONGSIDE reposition_strike, never as a
                    # fallback for it — a better position next phase can be
                    # worth a phase of fire, and that is a judgement about the
                    # fight, not a default.
                    vantage_offered = 0
                    for cap in movement_caps:
                        if vantage_offered >= 2:
                            break
                        full_move = float(getattr(cap, "combat_m", 0.0))
                        if full_move <= 0.0:
                            continue
                        try:
                            dest = nearest_visible_point(
                                actor_pos, enemy_pos, scene,
                                radius=full_move,
                                vertical_reach=float(getattr(cap, "vertical_m", 0.0)),
                                require_support=mode_requires_support(cap.mode),
                            )
                            if dest is None or dest == actor_pos:
                                continue
                            dest_xyz = (dest.x, dest.y, dest.z)
                            # An identical spot for strictly more cost is
                            # never the right offer.
                            if (cap.mode, dest_xyz) in strike_dests:
                                continue
                            outcome = movement_reach(
                                cap.mode, actor_pos, dest, full_move, scene,
                                combatant_id=actor.id,
                            )
                            if not outcome.reachable:
                                continue
                            if cap.mode == "teleportation" and not has_line_of_sight(
                                scene, actor_pos, dest,
                            ):
                                continue  # no blind blink to an unseen landing
                        except Exception:
                            continue  # fail-open: no offer on error
                        actions.append(LegalAction(
                            action_id=f"reposition_vantage:{cap.mode}:{vantage_offered}",
                            kind="reposition_vantage",
                            target_id=enemy.id,
                            power_xmlid=None,
                            power_name=None,
                            summary=(
                                f"Reposition via {cap.mode} to a clear vantage "
                                f"({dest.x:.1f}, {dest.y:.1f}, {dest.z:.1f}) "
                                f"on {_friendly(enemy)} — forgoes this phase's "
                                f"attack"
                            ),
                            mode=cap.mode,
                            reposition_dest=dest_xyz,
                        ))
                        vantage_offered += 1

                    # Spec §7: a vantage the free half-move cannot reach may
                    # be bought with END by Pushing the movement power
                    # (+10 Active Points at 1 END per Character Point,
                    # 6E2 p133). Unlike the full-move vantage this KEEPS the
                    # attack, so it takes the HALF-move radius plus the push.
                    # Offered only where the free option found nothing —
                    # paying END for a reachable destination is dominated.
                    push_offered = 0
                    # The pushed vantage KEEPS the attack and the offer
                    # carries it, so with no damaging attack there is no
                    # push offer (the free full-move vantage above stands).
                    for cap in (movement_caps if best_attack is not None else ()):
                        if push_offered >= 2:
                            break
                        if any(m == cap.mode for m, _d in strike_dests):
                            continue        # free option already reaches
                        bonus_m = push_move_metres(cap)
                        if bonus_m <= 0.0:
                            continue        # mode cannot be pushed
                        half_move = float(getattr(cap, "combat_m", 0.0)) / 2.0
                        if half_move <= 0.0:
                            continue
                        pushed_radius = half_move + bonus_m
                        try:
                            dest = nearest_visible_point(
                                actor_pos, enemy_pos, scene,
                                radius=pushed_radius,
                                vertical_reach=float(getattr(cap, "vertical_m", 0.0)),
                                require_support=mode_requires_support(cap.mode),
                            )
                            if dest is None or dest == actor_pos:
                                continue
                            outcome = movement_reach(
                                cap.mode, actor_pos, dest, pushed_radius, scene,
                                combatant_id=actor.id,
                            )
                            if not outcome.reachable:
                                continue
                            if cap.mode == "teleportation" and not has_line_of_sight(
                                scene, actor_pos, dest,
                            ):
                                continue  # no blind blink to an unseen landing
                        except Exception:
                            continue  # fail-open: no offer on error
                        actions.append(LegalAction(
                            action_id=f"reposition_push:{cap.mode}:{push_offered}",
                            kind="reposition_push",
                            target_id=enemy.id,
                            power_xmlid=best_attack.xmlid,
                            power_name=best_attack.name or None,
                            summary=(
                                f"Reposition via PUSHED {cap.mode} "
                                f"(+{bonus_m:.0f}m for +{PUSH_END} END, "
                                f"6E2 p133) to a clear vantage "
                                f"({dest.x:.1f}, {dest.y:.1f}, {dest.z:.1f}) "
                                f"and fire at {_friendly(enemy)} with {best_name}"
                            ),
                            mode=cap.mode,
                            reposition_dest=(dest.x, dest.y, dest.z),
                            push_move_m=bonus_m,
                            push_end=PUSH_END,
                            _attack_view=best_attack,
                        ))
                        push_offered += 1

        # Repositioning §2 (DEFENSIVE ``reposition`` — break contact): when the
        # actor is the matchup-fragile side (faster but fragile vs a heavier
        # hitter — ``_is_fragile_vs``, the shared ``kite_grapple`` predicate) AND
        # that hitter is in / near melee reach (``_melee_gate`` says we can be
        # struck this phase), offer a move to a HIDDEN / open-range point so the
        # fragile fighter can kite away instead of trading blows.
        #
        # Unlike the offensive ``reposition_strike`` (which spends a HALF-move to
        # leave a half-phase for firing), a defensive break-contact uses the FULL
        # combat move budget (``cap.combat_m``) — getting clear is the whole
        # phase. ``target_id`` is None (it is a move, not a target-lock). One best
        # offer per (enemy × mode), capped at ≤2 total so the menu stays scannable.
        #
        # FAIL-OPEN: any visibility / movement error → no offer (never breaks the
        # menu). Scene-less / no positions → no defensive reposition.
        if scene is not None and actor_pos is not None:
            try:
                _def_caps = list(actor.movement_view())
            except Exception:
                _def_caps = []
            if _def_caps:
                from kirby_world.movement_legality import mode_requires_support
                from kirby_combat.reach import movement_reach
                from kirby_world.visibility import nearest_hidden_point

                _def_offered = 0
                for enemy in alive_enemies:
                    if _def_offered >= 2:
                        break
                    # In / near reach: the hitter can land a blow this phase
                    # (adjacent now, or one half-move closes). Out of reach →
                    # no contact to break.
                    if _melee_gate(enemy.id) not in ("direct", "close"):
                        continue
                    if not _is_fragile_vs(actor, enemy):
                        continue
                    enemy_pos = positions.get(enemy.id)
                    if enemy_pos is None:
                        continue
                    for cap in _def_caps:
                        if _def_offered >= 2:
                            break
                        full_move = float(getattr(cap, "combat_m", 0.0))
                        if full_move <= 0.0:
                            continue
                        try:
                            dest = nearest_hidden_point(
                                actor_pos, enemy_pos, scene,
                                radius=full_move,
                                vertical_reach=float(getattr(cap, "vertical_m", 0.0)),
                                require_support=mode_requires_support(cap.mode),
                            )
                            if dest is None or dest == actor_pos:
                                continue
                            outcome = movement_reach(
                                cap.mode, actor_pos, dest, full_move, scene,
                                combatant_id=actor.id,
                            )
                            if not outcome.reachable:
                                continue
                        except Exception:
                            continue  # fail-open: no offer on error
                        actions.append(LegalAction(
                            action_id=f"reposition:{cap.mode}:{_def_offered}",
                            kind="reposition",
                            target_id=None,
                            power_xmlid=None,
                            power_name=None,
                            summary=(
                                f"Reposition via {cap.mode} to break contact "
                                f"({dest.x:.1f}, {dest.y:.1f}, {dest.z:.1f})"
                            ),
                            mode=cap.mode,
                            reposition_dest=(dest.x, dest.y, dest.z),
                        ))
                        _def_offered += 1
                        break  # one best mode per enemy

    # Climbing (6E1 p68). Offered when the actor is on or beside a climbable
    # face — independent of whether any enemy is present (an empty
    # ``alive_enemies``/``_enemy_ids`` must not suppress climbing). Base
    # 2m/Phase; the optional +2m-per--3 trade is capped at one step, which
    # the rule's own GM-cap permits. Positions are read fresh here (not the
    # ``actor_pos``/``positions`` locals above, which are scoped inside
    # ``if _enemy_ids:``).
    # ------------------------------------------------------------------
    # MOVE TO COVER. Nobody used cover because nobody was ever OFFERED it.
    #
    # The engine gained walls with `cover_level`, `compute_cover_level` to
    # read them, and a Brief that names them -- and no action that put a
    # combatant behind one. Measured on the O.K. Corral benchmark: four
    # cover features on the page, zero cover picks across three fights.
    # The parked kirby-api driver HAD this (`_cover_move_actions`) and it
    # was left behind in the carve-out.
    #
    # OFFERED ONLY WHERE IT WOULD ACTUALLY HELP, which is how a tactics
    # game does it: cover is evaluated for the SPOT against the ACTUAL
    # threats, not asserted from the feature's own cover_level. A wall
    # behind you shields you from nobody, and an offer to hide behind it
    # is an option that cannot work -- the first version made exactly that
    # offer, and the actor moved, stopped against a wall it could not
    # cross, and ended the Phase no safer than it began.
    #
    # One offer per feature within a Half Move (6E2 p.40), so taking cover
    # still leaves an attack. Anything further is a full Move.
    _cover_positions = (
        (getattr(scene, "combatant_positions", None) or {})
        if scene is not None else {}
    )
    _cover_actor_pos = _cover_positions.get(actor.id)
    if scene is not None and _cover_actor_pos is not None:
        import math as _cover_math

        from kirby_world.cover import cover_spots

        from kirby_combat.actions.recording import cover_ocv_for_level
        from kirby_combat.resolution.hit_location import (
            MAX_LOCATION_ROLL as _MAX_LOC, ROLLS_HIDDEN_PER_COVER_LEVEL as _PER_LEVEL)
        from kirby_world.geometry import first_blocking_wall

        _threats = {
            e.id: _cover_positions[e.id] for e in alive_enemies
            if e.id in _cover_positions
        }
        _cover_walls = getattr(scene, "walls", None) or []
        # No wall (a furnishing's edges are walls too) or no threat means no
        # spot at any reach, so no Half Move is asked for: pricing one reads
        # Running's END from the template when Running is not bought up.
        _cover_half_move = (
            cover_half_move(actor) if _cover_walls and _threats else 0.0
        )

        # ONE DOOR. `cover_spots` places a spot behind every wall against the
        # actual threats, folds a Furnishing's four derived edges into one
        # spot and drops what shields him from nobody. This loop used to
        # walk `scene.walls` itself, as the Brief did, so the two could (and
        # did) disagree about what counts as cover.
        #
        # RUNNING, NOT `dive_mode`: the resolver moves a `move_to_cover`
        # offer by `action.mode or "running"` over a Half Move, and an offer
        # must be judged by the move that will be made.
        _spots = cover_spots(
            scene, from_pos=_cover_actor_pos, threats=_threats,
            reach_m=_cover_half_move, mode="running",
        )
        # The menu's order is scene order (the order the walls were
        # written), not cover_spots' best-first order: a chooser that takes
        # the first offer must not change its mind because the listing did.
        _wall_order: dict[str, int] = {}
        for _i, _w in enumerate(_cover_walls):
            _owner = _w.part_of if scene.is_furnishing_edge(_w) else None
            _wall_order.setdefault(_owner or _w.id, _i)
        _spots = sorted(_spots, key=lambda s: _wall_order[s.feature_id])
        _names = {w.id: getattr(w, "name", None) or w.id for w in _cover_walls}
        _names.update({f.id: f.name for f in getattr(scene, "furnishings", [])})

        # COVER YOU ALREADY HAVE IS NOT AN ACTION. Read where he stands, once,
        # against the same threats.
        _here_now = cover_where_he_stands(scene, _cover_actor_pos, _threats)
        for _cs in _spots:
            _spot = _cs.position
            _level = max(_cs.cover_by_threat.values())
            if _level <= _here_now:
                continue        # no better than where they already stand

            # AND THE SPOT MUST BE REACHABLE (`reachable_this_phase`, which
            # asks `movement_reach` over this Half Move and wants him to
            # ARRIVE, not merely get somewhere along the way). The covered
            # side of a movement-blocking wall is often on the far side of it, and
            # you cannot walk through a wall to get behind it -- going
            # round the end is a longer path than `movement_reach` will
            # find, because it clamps toward the destination rather than
            # pathfinds. Without this the menu offered cover the actor
            # could only walk INTO: measured, the mover stopped against
            # the wall and finished the Phase no safer than it began.
            if not _cs.reachable_this_phase:
                continue
            # AND NOBODY IS STANDING THERE. `move_to_cover` computes ONE
            # covered spot per wall and sends whoever asks to it, so at
            # the O.K. Corral five men all chose `move_to_cover:barrels`
            # in the same Segment and finished the fight in pairs, inside
            # each other: billy_clanton and tom_mclaury both on
            # (1.30, 3.20), morgan_earp and wyatt_earp both on
            # (3.30, 3.20).
            #
            # A JUDGEMENT, and there is nothing to cite: 6E assumes a hex
            # map, where one character to a hex is a convention rather
            # than a printed rule. What is not a judgement is that a man
            # does not walk into another man and stop there.
            #
            # THE MOVE'S OWN DISTANCE, `placement.PERSONAL_SPACE_M` (Peter's
            # ruling, 2026-10-31). This used `_SAME_SPACE_M` (0.5m) while
            # 0.27.0's moves stop 1m short of anybody, so a spot 0.5-1m from
            # a man was offered and could not be reached; he stopped short,
            # where he was worse off than the spot, and was offered it again
            # every half Phase (20 of 24 cover moves at the corral went
            # nowhere).
            from kirby_combat.placement import PERSONAL_SPACE_M

            if any(
                _xyz_dist(_other, _spot) < PERSONAL_SPACE_M
                for _cid, _other in (
                    (getattr(scene, "combatant_positions", None) or {}).items()
                )
                if _cid != actor.id
            ):
                continue
            # AND HE MUST BE ABLE TO SHOOT FROM IT. Cover is not an end
            # in itself --- it is somewhere to fire FROM. Virgil Earp took
            # cover behind Fly's Studio at (6.5, 1.0), could target NOBODY
            # through it, and spent half the fight shooting the building
            # he was hiding behind because `attack` had vanished from his
            # menu and the only fight-shaped offer left was the wall.
            #
            # Measured over 25 seeded runs: he fell through to the
            # fallback on 51% of his decisions, more than any man in the
            # lot. PeterB: "virgil's goal should be kill the cowboys, not
            # shoot buildings".
            #
            # Cover that blinds him to SOME of them is still cover and is
            # still offered --- the covered/total count exists precisely because
            # hiding from one man while others walk round is a real trade.
            # What is withheld is a spot that blinds him to everybody.
            if not can_shoot_from(scene, _spot, alive_enemies):
                continue

            # STATE THE TRADE, NOT JUST THE NUMBER. Cover is applied per
            # shooter, so "cover 2/4" alone invites hiding from one man
            # while four others walk around it. The offer says how many of
            # them it actually covers.
            _d = _cover_math.dist(
                (_cover_actor_pos.x, _cover_actor_pos.y), (_spot.x, _spot.y),
            )
            _name = _names[_cs.feature_id]
            _covered = sum(1 for lv in _cs.cover_by_threat.values() if lv > 0)
            _total = len(_cs.cover_by_threat)
            _exposed = _total - _covered
            _flank = (
                "" if _exposed <= 0
                else f"; {_exposed} of {_total} would still have a clear shot"
            )
            actions.append(LegalAction(
                action_id=f"move_to_cover:{_cs.feature_id}",
                kind="move_to_cover",
                target_id=None,
                power_xmlid=None,
                power_name=_name,
                summary=(
                    f"Take cover behind {_name} "
                    f"({_d:.1f}m away) — cover {_level}/4 against "
                    f"{_covered} of {_total} of them, so those attackers take "
                    f"{cover_ocv_for_level(_level):+d} OCV against you, or, "
                    f"with Hit Locations, any location roll of "
                    f"{_MAX_LOC - _PER_LEVEL * _level}+ hits the cover instead"
                    f"{_flank}. Half Move, so you may still attack (6E2 p43)"
                ),
                reposition_dest=(_spot.x, _spot.y, _spot.z),
            ))

    # ── Disengage: leave the fight ────────────────────────────────────────
    #
    # THE DIRECTION NOTHING ELSE WENT. Every `move` offer is `move:<enemy>`
    # -- toward somebody. `reposition` breaks contact but only for a
    # fragile-versus-heavy matchup already inside melee reach, so in a
    # gunfight it never fires. Between them the engine offered sixty kinds
    # and no way to walk away, which is why every fight it has ever run
    # ended in unconsciousness: those were the only two ways the loop knew
    # a fighter could stop.
    #
    # The book needs no Flee maneuver -- moving away is moving. What was
    # missing is an offer pointing the other way. 6E2 p.137 supplies the
    # consequence side at PRE+30 (may give up, flee or faint),
    # whose 0 DCV the engine already consumes and whose running it could
    # not express.
    #
    # Directly away from the enemies' CENTROID, not from the nearest one:
    # running from the closest man can walk you into the other three. Full
    # combat move, because getting clear is the whole Phase.
    _dis_positions = (
        (getattr(scene, "combatant_positions", None) or {})
        if scene is not None else {}
    )
    _dis_actor_pos = _dis_positions.get(actor.id)
    if scene is not None and _dis_actor_pos is not None and alive_enemies:
        import math as _dis_math

        from kirby_world.scene import Position as _DisPosition

        _foes = [
            _dis_positions[e.id] for e in alive_enemies
            if e.id in _dis_positions
        ]
        if _foes:
            _cx = sum(p.x for p in _foes) / len(_foes)
            _cy = sum(p.y for p in _foes) / len(_foes)
            _dx, _dy = _dis_actor_pos.x - _cx, _dis_actor_pos.y - _cy
            _mag = _dis_math.hypot(_dx, _dy)
            if _mag > 1e-6:
                try:
                    _run = next(
                        (c for c in actor.movement_view()
                         if getattr(c, "mode", "") == "running"), None,
                    )
                except Exception:
                    _run = None
                _budget = float(getattr(_run, "combat_m", 0.0) or 0.0)
                if _budget > 0:
                    from kirby_combat.reach import movement_reach as _dis_reach

                    # GEOMETRY IS NOT PERMISSION. Straight away from the
                    # centroid is where the actor WANTS to go; a wall
                    # decides where they can. Ike Clanton, unarmed, with
                    # his back to the Harwood House wall, was offered "run
                    # 12m, opening the range by about 12m" three Phases
                    # running, moved zero metres on two of them, and was
                    # shot standing still. A man with his back to a wall
                    # runs ALONG it, so ask for each heading in turn and
                    # keep the one that actually opens the range.
                    #
                    # Fixed in the MENU rather than in a chooser, for the
                    # same reason `move_to_cover` was: a chooser reading
                    # the doctrine will take an offer that says it gets
                    # them clear, and take it again next Phase.
                    _here = (_dis_actor_pos.x, _dis_actor_pos.y)
                    _before = _dis_math.dist(_here, (_cx, _cy))
                    _aim = _dis_math.atan2(_dy, _dx)
                    _best = None
                    for _off in _DISENGAGE_HEADINGS_DEG:
                        _th = _aim + _dis_math.radians(_off)
                        _try = _DisPosition(
                            _dis_actor_pos.x + _dis_math.cos(_th) * _budget,
                            _dis_actor_pos.y + _dis_math.sin(_th) * _budget,
                            _dis_actor_pos.z,
                        )
                        _land = _dis_reach(
                            mode="running", from_pos=_dis_actor_pos,
                            to_pos=_try, distance_m=_budget, scene=scene,
                            combatant_id=actor.id,
                        ).landing
                        _gain = _dis_math.dist(
                            (_land.x, _land.y), (_cx, _cy),
                        ) - _before
                        # Strictly greater, so a tie keeps the earlier
                        # heading and the fan's first entry is straight
                        # away --- the honest default when nothing blocks.
                        if _best is None or _gain > _best[0]:
                            _best = (_gain, _land,
                                     _dis_math.dist((_land.x, _land.y), _here))

                    if _best is not None and _best[0] >= _DISENGAGE_MIN_GAIN_M:
                        _gain, _dest, _ran = _best
                        actions.append(LegalAction(
                            action_id="disengage",
                            kind="disengage",
                            target_id=None,
                            power_xmlid=None,
                            power_name=None,
                            summary=(
                                f"Break off and get clear — run {_ran:.0f}m "
                                f"away from them, opening the range by "
                                f"about {_gain:.0f}m. Costs the whole Phase, "
                                f"so no attack; leaving the field ends your "
                                f"part in the fight"
                            ),
                            reposition_dest=(_dest.x, _dest.y, _dest.z),
                        ))

    _climb_positions = (
        (getattr(scene, "combatant_positions", None) or {})
        if scene is not None else {}
    )
    _climb_actor_pos = _climb_positions.get(actor.id)
    if scene is not None and _climb_actor_pos is not None:
        actor_pos = _climb_actor_pos
        from kirby_combat.climbing import (
            CLIMB_BASE_M, CLIMB_FAST_M, CLIMB_FAST_PENALTY,
        )
        from kirby_world.movement_legality import CLIMB_FACE_REACH_M, _nearest_point_on_segment_xy
        from kirby_combat.reach import movement_reach
        from kirby_world.scene import Position as _ClimbPos
        from kirby_world.scene import is_climbable

        # 6E1 p68 gating needs only "does the hero HAVE the Skill" here;
        # the roll TARGET is read in the resolver via _skill_roll_target.
        # This module already reads skills this way at :1296.
        _has_climbing = any(
            (getattr(s, "xmlid", "") or "").upper() == "CLIMBING"
            for s in (getattr(build_in_play(actor), "skills", []) or [])
        )
        for wall in (scene.walls or []):
            if not is_climbable(wall):
                continue
            difficulty = int(wall.climb_difficulty or 0)
            # 6E1 p68: difficult faces need the Skill; ordinary ones do not.
            if difficulty > 0 and not _has_climbing:
                continue
            a, b = wall.segment
            near = _nearest_point_on_segment_xy(
                actor_pos.x, actor_pos.y, a.x, a.y, b.x, b.y,
            )
            import math as _math
            if _math.hypot(near[0] - actor_pos.x,
                           near[1] - actor_pos.y) > CLIMB_FACE_REACH_M:
                continue
            base_z = min(a.z, b.z)
            top_z = base_z + wall.height_m
            if actor_pos.z >= top_z - 1e-6:
                continue        # already at the top; nothing to climb
            for kind, rate, extra in (
                ("climb", CLIMB_BASE_M, 0),
                ("climb_fast", CLIMB_FAST_M, CLIMB_FAST_PENALTY),
            ):
                # 6E1 p.68's faster climb is +2m a Phase for each -3 he takes on
                # the Climbing roll -- a man with no Climbing roll has
                # nothing to take the penalty on.
                if kind == "climb_fast" and not _has_climbing:
                    continue
                dest_z = min(actor_pos.z + rate, top_z)
                dest = _ClimbPos(near[0], near[1], dest_z)
                # The move this Phase covers the climb rate PLUS whatever
                # slack was needed to close onto the exact face point from
                # within CLIMB_FACE_REACH_M — pass the actual 3D distance
                # so movement_reach validates legality (wall crossing,
                # face/base-top bounds) rather than re-gating on the rate
                # alone.
                _climb_dist = _math.dist(
                    (actor_pos.x, actor_pos.y, actor_pos.z),
                    (dest.x, dest.y, dest.z),
                )
                try:
                    if not movement_reach(
                        "climbing", actor_pos, dest, _climb_dist, scene,
                    ).reachable:
                        continue
                except Exception:
                    continue        # fail-open: no offer on error
                penalty = -difficulty + extra
                dcv_text = ("½ DCV and -2 DCs" if difficulty > 0
                            else "-1 DCV")
                actions.append(LegalAction(
                    action_id=f"{kind}:{wall.id}",
                    kind=kind,
                    target_id=None,
                    power_xmlid=None,
                    power_name=None,
                    summary=(
                        f"Climb {wall.name} "
                        f"({'difficult' if difficulty else 'ordinary'}"
                        f"{f', {penalty}' if penalty else ''}): "
                        f"{rate:.0f}m this Phase, "
                        f"{dest_z:.0f}m of {top_z:.0f} done, "
                        f"{dcv_text} while climbing; "
                        f"a bad roll drops you {actor_pos.z:.0f}m"
                    ),
                    mode="climbing",
                    reposition_dest=(dest.x, dest.y, dest.z),
                    climb_wall_id=str(wall.id),
                ))

    # AUTOFIRE (6E1 p.327, 6E2 p.42-43): a burst at a man, a spray along
    # several, built from the `attack` offers that survived the perception
    # gate just above, so a burst goes only where one shot could. See
    # `autofire_offers.py`.
    from kirby_combat.autofire_offers import autofire_offers

    actions.extend(autofire_offers(
        actor, actions, enemies=alive_enemies, scene=scene,
        spent_charges=spent_charges,
    ))

    # Sense-affecting §3 (Images): attack offers against Image DECOYS the actor
    # perceives and has NOT disbelieved (the driver supplies the filtered
    # ``decoy_targets`` = (decoy_id, apparent_name); it excludes the caster's own
    # decoy + any observer who has disbelieved). Appended AFTER the perception
    # gate so they survive (decoys aren't in ``_enemy_ids`` — the gate passes
    # them through anyway, but the pre-filter already encodes "perceived"). The
    # offers are byte-identical in shape to a real-foe attack (apparent_name,
    # same summary) so the AI/player can't tell — that's the full-fool. Only
    # NON-mental attacks (an Image fools targeting senses, not the mind; a decoy
    # has no DMCV). v1: no reach gate on decoys — attacking one wastes the action
    # into the void regardless (the resolver + disbelief roll handle that).
    for decoy_id, apparent_name in (decoy_targets or []):
        dname = apparent_name or decoy_id
        for ap in attack_powers:
            if (ap.xmlid or "").upper() in _MENTAL_ATTACK_XMLIDS:
                continue
            pname = ap.name or ap.xmlid.lower()
            dmg_summary = (
                f"{ap.damage_dice or 0}d6K"
                if ap.damage_type == "killing"
                else f"{ap.damage_dice or 0}d6N"
            )
            # Same limitation tag the real-foe attack line carries, so a decoy
            # attack offer for a limited power is byte-identical (full-fool).
            limit_tag = _limitation_label(actor, ap)
            # A decoy attack must be as nameable as a real one — same rule.
            actions.append(LegalAction(
                action_id=_power_action_id("attack", decoy_id, ap),
                kind="attack",
                target_id=decoy_id,
                power_xmlid=ap.xmlid,
                power_name=ap.name or None,
                summary=(
                    f"Attack {dname} with {pname} "
                    f"({dmg_summary}, OCV {s.ocv}){limit_tag}"
                ),
                _attack_view=ap,
            ))

    # CHANGING IDENTITY (6E1 p.386-387). Whatever he bought Only In Alternate
    # Identity works only in it, so the change is an action of its own: a
    # Full Phase, or a Zero Phase with Instant Change. See `identity.py`.
    change = identity_change_offer(actor)
    if change is not None:
        actions.append(change)

    # REDUCED BY RANGE NEEDS THE RANGE (6E1 p.388). An attack bought with it
    # is thinned by the distance to the man it is resolved against, and an
    # unknown distance (no Scene, or a man the Scene has no position for) has
    # nothing to thin by. `range_is_known_for` is the very test
    # `dc_loss_for` raises on, so an offer that survives here resolves.
    # Withheld, not refused: the same as an offer the map has no place for.
    from kirby_combat.models import AttackPower
    from kirby_combat.resolution.reduced_by_range import range_is_known_for

    enemy_ids = {e.id for e in enemies}
    actions = [
        a for a in actions
        if not isinstance(a._attack_view, AttackPower)
        or a.target_id not in enemy_ids
        or range_is_known_for(a._attack_view,
                              (distances or {}).get(a.target_id))
    ]

    return _interleaved_by_kind(actions)


def _interleaved_by_kind(actions: list[LegalAction]) -> list[LegalAction]:
    """One offer of each kind, then the second of each, and so on.

    THE ORDER WAS AN ACCIDENT. `enumerate_actions` appended offers in the
    order its blocks happen to sit in the function, and attacks are built
    first and built per (power x enemy) --- so with four enemies they fill
    the top of the list and every distinct option lands wherever its block
    falls. Ike Clanton's menu at the O.K. Corral ran to 70 offers with
    `move_to_cover` at #67 and `disengage` at #68: the two actions that
    would have let an unarmed man behave like a man, at the bottom of a
    list whose first eight entries were four ways to punch one Earp and
    four ways to punch another.

    This RANKS NOTHING. Within a kind the original sequence is untouched,
    the set of offers is identical, and no kind is preferred to another
    --- kinds appear in the order they were first enumerated. All it stops
    is the number of TARGETS deciding what a reader sees first.

    A consumer wanting a different order can sort the list. What it cannot
    do is recover an option it never read.
    """
    by_kind: dict[str, list[LegalAction]] = {}
    for action in actions:
        by_kind.setdefault(action.kind, []).append(action)

    out: list[LegalAction] = []
    while by_kind:
        for kind in list(by_kind):
            out.append(by_kind[kind].pop(0))
            if not by_kind[kind]:
                del by_kind[kind]
    return out
