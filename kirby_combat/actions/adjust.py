"""Using an Aid, a Drain or a Healing on someone (6E1 p.169, p.197, p.234).

The resolvers in `loop/resolvers.py` delegate here; the rule lives in one
place and the registry keeps its one-line doors.

THE CONSUMER'S OLD DRIVER (deleted in kirby-api 70ad60f) is where this was
ported from, and it was wrong in ways this corrects:

- it fell back to STR when the power named something it did not parse
  (`_AID_STAT_DEFAULT`, `_DRAIN_STAT_DEFAULT`). 6E1 p.137: the user names
  exactly which Characteristic or Power of the target he adjusts. A power
  naming what this engine cannot adjust is NOT OFFERED;
- it applied the dice total as POINTS of the stat. 6E1 p.137 divides by the
  characteristic's cost per point, and p.143 halves the effect against a
  defensive one;
- it rolled no Attack Roll for a Drain (6E1 p.197) and subtracted no Power
  Defense;
- its Aid had no maximum effect (6E1 p.169) and also added the roll to the
  target's current STUN whatever was being Aided;
- its Healing restored the roll as STUN and a quarter of it as BODY, "as a
  heuristic". 6E1 p.234 heals the Characteristic the power is bought for,
  never above its starting value, at half effect for BODY and STUN (p.143;
  the p.234 example: a 2d6 Healing BODY spell (12 points at most, so 6 BODY)),
  and only by the margin over earlier rolls (p.234).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from kirby_combat.fight_dice import owed
from kirby_combat.sight import surprise_per_dice

from kirby_combat.adjustments import (
    AdjustedCharacteristic, AdjustedPower, characteristic_choice, characteristic_targets,
    cost_per_die,
    cost_per_point, expendable_vital, halved_for, live_adjustments,
    maximum_effect, points_for, power_targets_on, roll_effect,
)

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession
    from kirby_combat.models import ToHitResult

#: The tail on a Variable Effect offer's id; the seat's answer appends the
#: characteristics: ``<offer id>=CON+STUN`` (`adjustments.CharacteristicChoice`).
CHOICE_SUFFIX = "chars"


AID = "aid"
DRAIN = "drain"
HEAL = "heal"


# ---------------------------------------------------------------------------
# What an offer names
# ---------------------------------------------------------------------------

def power_action_suffix(target: AdjustedPower) -> str:
    """The tail an offer's action_id carries when it names one of the
    target's powers (6E1 p.137: he names which Blast he means)."""
    return f"power={target.source_id}"


def targets_for(action, power, target) -> tuple:
    """What this offer adjusts on ``target``: its characteristics, or the
    one power the action_id names. Raises when it names neither --- an
    offer enumeration could not have written."""
    chars = characteristic_targets(power)
    if chars is not None:
        return chars
    tail = action.action_id.rsplit(":", 1)[-1]
    if tail.startswith(CHOICE_SUFFIX + "="):
        # A Variable Effect answer (6E1 p.144): the characteristics the seat
        # named, held to the power's choice again here --- a resolver does
        # not trust an id it did not see validated.
        choice = characteristic_choice(power)
        if choice is None:
            raise ValueError(f"{action.action_id!r} names a choice "
                             f"{getattr(power, 'name', power)!r} does not offer")
        return choice.parse(tail[len(CHOICE_SUFFIX) + 1:])
    if tail.startswith("power="):
        wanted = tail[len("power="):]
        for candidate in power_targets_on(power, target):
            if candidate.source_id == wanted:
                return (candidate,)
    raise ValueError(
        f"{action.action_id!r} names nothing {getattr(power, 'name', power)!r} "
        f"can adjust on {target.id!r}"
    )


def is_ranged(power) -> bool:
    """6E1 p.169 (Aid) and p.233 (Healing) are No Range; p.197's Drain
    ranges 10 m per Base Point; the Ranged Advantage (6E1 p.132, p.344) makes a No
    Range power ranged. The cost engine says which: `is_ranged` (kirby-cost
    0.13.1, HD's own ``range_value != 0`` test). HD's ``range`` field says
    only whether a power is ranged BY DEFAULT and stays "No" on a Ranged
    Aid; reading it made every Ranged Aid and Healing touch."""
    return bool(power.is_ranged)


def line_of_sight(power) -> bool:
    """A Line Of Sight power (6E1 p.346): no Range limit and no Range
    Modifier, but he must see the target. kirby-cost's ``range_value`` -1
    (HD's getRangeValue)."""
    return int(power.range_value) == -1


def range_m(power) -> float:
    """Its maximum Range in metres (6E1 p.131, kirby-cost's ``range_value``):
    0 for a touch power and for a Line Of Sight one, which has no metres
    (`line_of_sight`)."""
    value = int(power.range_value)
    return float(value) if value > 0 else 0.0


# ---------------------------------------------------------------------------
# The Attack Roll
# ---------------------------------------------------------------------------

def _attack_view(power):
    """The power as the to-hit door wants it: an `AttackPower` with no
    damage dice, its range and its identity."""
    from kirby_combat.hero_view import _has_modifier, weapon_reach_m
    from kirby_combat.models import AttackPower

    reach = range_m(power)
    return AttackPower(
        xmlid=(getattr(power, "xmlid", "") or "").upper(),
        name=getattr(power, "name", None) or getattr(power, "alias", "") or "",
        damage_dice=0, half_die=False, plus_one=False, damage_type="normal",
        defense_type="power", range_m=reach, uses_str=False, str_min=0,
        armor_piercing=0, penetrating=0, increased_stun_mult=0,
        # 6E1 p.346: a Line Of Sight power is not subject to the Range
        # Modifier.
        no_range_modifier=(_has_modifier(power, "NORANGEMODIFIER")
                           or line_of_sight(power)),
        active_points=int(float(getattr(power, "active_cost", 0) or 0)),
        is_ranged=is_ranged(power), source_id=str(getattr(power, "id", "") or ""), reduced_penetration=False, reduced_by_range=False,
        # A touch Drain bought on a long weapon reaches with it (6E2 p.203,
        # 6E1 p.286); a ranged one has no Reach (RULING R22).
        weapon_reach_m=0.0 if is_ranged(power) else weapon_reach_m(power),
        line_of_sight=line_of_sight(power),
    )


def attack_roll(session: "CombatSession", actor, target, power, roller, template
                ) -> tuple["CombatSession", "ToHitResult"]:
    """6E1 p.197: Drain needs an Attack Roll ---
    against DCV, with every condition of the fight on both CVs, through the
    same door every attack takes (`recording.fold_with_surprise`).

    Returns the session too: whether the target is Surprised (6E2 p.52) may
    need his PER roll, made here with the fight's dice and recorded before
    the fold reads it (fix round 1, review I1). Until then this door folded
    without it, so an Invisible drainer at his elbow Surprised him every
    time."""
    from kirby_combat.actions.recording import fold_with_surprise
    from kirby_combat.models import AttackInput, DiceValues
    from kirby_combat.resolution.to_hit import resolve_to_hit
    from kirby_world.geometry import distance_3d
    from kirby_world.occupancy import position_of

    distance = None
    if session.scene is not None:
        here = position_of(session.scene, actor.id)
        there = position_of(session.scene, target.id)
        if here is not None and there is not None:
            distance = distance_3d(here, there)
    session, attack = fold_with_surprise(session, AttackInput(
        attacker=actor, target=target, power=_attack_view(power),
        distance_m=distance, aim=None, shots_fired=1,
        dice=DiceValues(to_hit=owed(roller, "the Attack Roll (6E1 p.197)").roll_dice(3, 6)),
    ), None, roller)
    return session, resolve_to_hit(attack, template)


# ---------------------------------------------------------------------------
# Recording
# ---------------------------------------------------------------------------

def _now():
    return datetime.now(timezone.utc)


def _vitals(session, actor_id: str, target_id: str, vital: str, amount: int, reason: str):
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import VitalsChanged, make_author_combatant

    if not amount:
        return session
    return apply_event(session, VitalsChanged(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=_now(),
        author=make_author_combatant(actor_id), combatant_id=target_id,
        reason=reason, caused_by=actor_id, **{vital: int(amount)},
    ))


def _live_cp(session, target_id: str, stat: str) -> int:
    return sum(a.character_points for a in live_adjustments(session, target_id)
               if a.stat == stat)


def _per_point(target, adjusted) -> float:
    if isinstance(adjusted, AdjustedCharacteristic):
        return cost_per_point(target, adjusted.xmlid)
    attack = next(a for a in target.attacks if str(a.source_id) == adjusted.source_id)
    return cost_per_die(attack)


def apply_adjustment(
    session: "CombatSession", actor_id: str, target_id: str, adjusted,
    character_points: int, *, fade_rate_per_turn: int, fade_interval_turns: int,
) -> tuple["CombatSession", int]:
    """Record ``character_points`` (signed) on one stat of the target, and
    move the current value of an expendable one with it.

    6E1 p.138, Decreasing Expendable Abilities: a Drain changes both the
    Characteristic's current value and its maximum; an Aid to STUN or
    END adds to what he has now (p.169, the aided hero "gaining 10 STUN and 20
    END"). Returns the session and the points of the stat that moved.
    """
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import AdjustmentApplied, make_author_combatant

    target = session.combatants[target_id]
    per_point = _per_point(target, adjusted)
    before = points_for(_live_cp(session, target_id, adjusted.stat), per_point)
    session = apply_event(session, AdjustmentApplied(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=_now(),
        author=make_author_combatant(actor_id), target_id=target_id,
        stat=adjusted.stat, delta=int(character_points),
        fade_rate_per_turn=int(fade_rate_per_turn), cost_per_point=per_point,
        fade_interval_turns=int(fade_interval_turns),
    ))
    after = points_for(_live_cp(session, target_id, adjusted.stat), per_point)
    moved = after - before
    if isinstance(adjusted, AdjustedCharacteristic):
        vital = expendable_vital(adjusted.xmlid)
        if vital is not None:
            session = _vitals(session, actor_id, target_id, vital, moved,
                              reason="drain" if moved < 0 else "aid")
    return session, moved


#: 6E1 p.141: points gained or lost to an Adjustment Power, Healing aside, fade or
#: come back at 5 Character Points a Turn.
STANDARD_FADE_PER_TURN = 5

#: Delayed Return Rate (6E1 p.142; HD's DELAYEDRETURNRATE options): still 5
#: Character Points, once per this many Turns. A Turn is 12 Segments of one
#: second (6E2 p.18), so a Minute is 5 Turns. RULING for the calendar steps
#: the Time Chart names without a length: a Month is 30 Days, a Season 3
#: Months, a Year 365 Days. None of them ends inside a fight.
_TURN_S = 12
_DAY_S = 24 * 3600
DELAYED_RETURN_TURNS = {
    "MINUTE": 60 // _TURN_S,
    "FIVEMINUTES": 5 * 60 // _TURN_S,
    "20MINUTES": 20 * 60 // _TURN_S,
    "HOUR": 3600 // _TURN_S,
    "6HOURS": 6 * 3600 // _TURN_S,
    "DAY": _DAY_S // _TURN_S,
    "WEEK": 7 * _DAY_S // _TURN_S,
    "MONTH": 30 * _DAY_S // _TURN_S,
    "SEASON": 90 * _DAY_S // _TURN_S,
    "YEAR": 365 * _DAY_S // _TURN_S,
    "FIVEYEARS": 5 * 365 * _DAY_S // _TURN_S,
    "TWENTYFIVEYEARS": 25 * 365 * _DAY_S // _TURN_S,
    "CENTURY": 100 * 365 * _DAY_S // _TURN_S,
}


def fade_interval_turns(power) -> int:
    """Turns between fades for this Adjustment Power: 1, or its Delayed
    Return Rate's step. Raises on an option HD might write that is not on
    the Time Chart above, rather than fading it at the standard rate."""
    from kirby_cost.model.modifiers import find_modifier

    drr = find_modifier(power, "DELAYEDRETURNRATE")
    if drr is None:
        return 1
    option = str(drr.option_id or "").upper()
    if option not in DELAYED_RETURN_TURNS:
        raise ValueError(
            f"{getattr(power, 'name', power)!r}: Delayed Return Rate option "
            f"{option!r} is not on the Time Chart this engine reads")
    return DELAYED_RETURN_TURNS[option]


def _record(session, actor, action, payload: dict):
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import (
        ActionDeclared, ActionResolved, make_author_combatant,
    )

    declared = ActionDeclared(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=_now(),
        author=make_author_combatant(actor.id), combatant_id=actor.id,
        action_type=action.kind,
        targets=[action.target_id] if action.target_id else [], parameters={},
    )
    session = apply_event(session, declared)
    return apply_event(session, ActionResolved(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=_now(),
        author=make_author_combatant(actor.id),
        declaration_event_id=declared.id, result_payload=payload,
    ))


# ---------------------------------------------------------------------------
# Aid and Drain
# ---------------------------------------------------------------------------

def resolve_aid_or_drain(session, actor, action, *, which: str, roller, template):
    """Aid (6E1 p.169) or Drain (6E1 p.197). Returns (session, payload)."""
    if action.target_id is None:
        raise ValueError(f"{action.action_id!r}: an Adjustment names its target")
    power = action._attack_view
    from kirby_combat.actions.area_effects import is_area_effect

    if which == DRAIN and is_area_effect(power):
        # Everyone in the Area (6E1 p.143), from one roll.
        from kirby_combat.actions.area_effects import resolve_area_drain

        return resolve_area_drain(session, actor, action, template=template,
                                  roller=roller)
    target = session.combatants[action.target_id]
    adjusted = targets_for(action, power, target)

    payload: dict = {
        "kind": action.kind, "target_id": target.id,
        "power_source_id": str(getattr(power, "id", "") or ""),
        "stats": [a.stat for a in adjusted],
        # 6E1 p.142: how many Turns between each 5-point return.
        "fade_interval_turns": fade_interval_turns(power),
    }
    if which == DRAIN:
        session, to_hit = attack_roll(session, actor, target, power, roller, template)
        payload.update(hit=to_hit.hit, roll=to_hit.roll,
                       target_number=to_hit.target_number,
                       surprise_per_dice=surprise_per_dice(session, target.id, actor.id))
        if not to_hit.hit:
            return _record(session, actor, action, payload), payload
        dot = _damage_over_time(power)
        if dot is not None:
            # 6E1 p.331: the first dose lands one interval after the attack is used. The use
            # is the Attack Roll; each increment is a Drain of its own,
            # dosed on the clock by `lingering.fire_due_doses`.
            from kirby_combat.lingering import begin_lingering

            payload.update(damage_over_time=True, increments=dot.increments,
                           interval_segments=dot.interval_segments)
            session = _record(session, actor, action, dict(payload))
            session = begin_lingering(session, attacker_id=actor.id,
                                      target_id=target.id, power=power,
                                      adjusts=tuple(a.stat for a in adjusted))
            return session, payload
    else:
        # 6E1 p.169: against a willing target, the user himself included, the
        # Aid's Attack Roll succeeds automatically. Aid is offered only on the
        # actor and his own side.
        payload.update(hit=True)

    rolled = roll_effect(power, roller)
    payload["rolled"] = rolled
    if which == DRAIN:
        # Less the target's Power Defense, if he has any (p.197).
        power_defense = int(target.combat_stats().power_defense)
        rolled = max(0, rolled - power_defense)
        payload["power_defense"] = power_defense

    # Everything decided BEFORE anything is written, so the resolution row
    # says what happened and is never edited after it is on the log.
    planned: list[tuple] = []
    for element in adjusted:
        points = halved_for(element, rolled)
        already = _live_cp(session, target.id, element.stat)
        if which == AID:
            # MAXIMUM EFFECT (6E1 p.169, p.138): what is already Aided on this
            # stat counts against it, the highest maximum among the Powers used
            # -- which, for one power, is this one's.
            cap = halved_for(element, maximum_effect(power))
            signed = max(0, min(points, cap - max(0, already)))
        else:
            # Drain has no cap on the points it can take (p.197); the stat floors
            # at 0 where it is read.
            signed = -points
        per_point = _per_point(target, element)
        moved = points_for(already + signed, per_point) - points_for(already, per_point)
        planned.append((element, signed, moved))
    payload["character_points"] = {e.stat: cp for e, cp, _ in planned}
    payload["points_moved"] = {e.stat: m for e, _, m in planned}

    session = _record(session, actor, action, dict(payload))
    for element, signed, _ in planned:
        if signed:
            session, _ = apply_adjustment(
                session, actor.id, target.id, element, signed,
                fade_rate_per_turn=STANDARD_FADE_PER_TURN,
                fade_interval_turns=fade_interval_turns(power),
            )
    return session, payload


def _damage_over_time(power):
    from kirby_combat.power_modifiers import damage_over_time_of

    return damage_over_time_of(power)


def adjustment_power_by_id(combatant, source_id: str):
    """The Adjustment Power on his build with this id, at his split (6E1
    p.404-406: a slot's dice are what its points buy), or None when he has
    none or its slot holds nothing: what a Damage Over Time Drain's later
    increments are rolled from."""
    from kirby_combat.identity import build_in_play
    from kirby_combat.parts import parts_of

    stack = list(build_in_play(combatant).powers or [])
    while stack:
        p = stack.pop()
        if str(getattr(p, "id", "") or "") == str(source_id):
            return combatant.at_split(p)
        stack.extend(parts_of(p))
    return None


def _element_of(stat: str):
    from kirby_combat.adjustments import is_power_stat, power_stat_source

    if is_power_stat(stat):
        return AdjustedPower(power_stat_source(stat))
    return AdjustedCharacteristic(stat)


def _power_defense_spent(session, lingering_id: str) -> int:
    """Power Defense this one Damage Over Time Drain has already used up
    (6E1 p.331, the target's defenses count only once)."""
    return sum(
        int((e.result_payload or {}).get("power_defense_absorbed", 0) or 0)
        for e in session.event_log
        if e.kind == "ActionResolved"
        and (e.result_payload or {}).get("lingering_id") == lingering_id)


def drain_dose(session, effect, power, *, roller, increments_remaining: int):
    """One increment of a Damage Over Time Drain (6E1 p.330-332).

    Its own effect roll, no Attack Roll (the use made it), less the target's
    Power Defense --- each increment, or, bought with "defenses only apply
    once" (p.331), out of what is left of ONE application of it, as
    `lingering._dose_against_one_defense` spends PD/ED for damage. Each
    increment is a separate Adjustment and returns at its own rate (p.141).
    """
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import ActionResolved, make_author_combatant

    target = session.combatants.get(effect.target_id)
    if target is None:
        return session
    dot = _damage_over_time(power)
    rolled = roll_effect(power, roller)
    defense = int(target.combat_stats().power_defense)
    if dot is not None and dot.one_defense:
        defense = max(0, defense - _power_defense_spent(session, effect.id))
    soaked = min(rolled, defense)
    net = rolled - soaked
    planned = []
    for stat in effect.adjusts:
        element = _element_of(stat)
        points = halved_for(element, net)
        already = _live_cp(session, target.id, element.stat)
        per_point = _per_point(target, element)
        moved = points_for(already - points, per_point) - points_for(already, per_point)
        planned.append((element, -points, moved))
    session = apply_event(session, ActionResolved(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=_now(),
        author=make_author_combatant(effect.attacker_id),
        declaration_event_id=effect.id,
        result_payload={
            "kind": DRAIN, "hit": True, "target_id": target.id,
            "power_source_id": effect.power_source_id,
            "power_name": getattr(power, "name", None),
            "stats": list(effect.adjusts), "rolled": rolled,
            "power_defense": int(target.combat_stats().power_defense),
            "power_defense_absorbed": soaked,
            "character_points": {e.stat: cp for e, cp, _ in planned},
            "points_moved": {e.stat: m for e, _, m in planned},
            "lingering_id": effect.id, "lingering_mode": "damage_over_time",
            "increments_remaining": increments_remaining,
            "segment": session.timeline.segment,
        },
    ))
    for element, signed, _ in planned:
        if signed:
            session, _ = apply_adjustment(
                session, effect.attacker_id, target.id, element, signed,
                fade_rate_per_turn=STANDARD_FADE_PER_TURN,
                fade_interval_turns=fade_interval_turns(power),
            )
    return session


# ---------------------------------------------------------------------------
# Healing
# ---------------------------------------------------------------------------

#: What HD writes in a Healing's INPUT for 6E1 p.236's Simplified Healing:
#: the Healing dice's total heals STUN and their Normal Damage BODY count heals BODY.
_SIMPLIFIED = frozenset({"SIMPLIFIED", "SIMPLIFIED HEALING"})


def is_simplified(power) -> bool:
    return (getattr(power, "input", None) or "").strip().upper() in _SIMPLIFIED


def healing_targets(power) -> tuple[AdjustedCharacteristic, ...] | None:
    """What a Healing restores, or None when it is not built here.

    Any characteristic: 6E1 p.234, Healing restores BODY or any Characteristic
    lost to any cause, such as wounds, disease, poison or a Drain. A fight
    takes away only BODY, STUN and END by damage; every characteristic can be
    Drained, and Healing cancels what a Drain took (`drained_points`).
    """
    if is_simplified(power):
        return (AdjustedCharacteristic("STUN"), AdjustedCharacteristic("BODY"))
    return characteristic_targets(power)


def drained_points(session, target_id: str, stat: str) -> int:
    """Points of ``stat`` a Drain holds him below his starting value: the net
    of every Adjustment on it, when negative. 6E1 p.236: a characteristic an
    Aid holds above its starting value cannot be Healed even when a negative Adjustment has trimmed the positive one a little --- so the NET is what counts."""
    for live in live_adjustments(session, target_id):
        if live.stat == stat and live.character_points < 0:
            return -live.points
    return 0


def _cancel_drains(session, actor_id: str, target_id: str, stat: str, points: int):
    """Heal ``points`` of a Drained ``stat`` away: the Drains' Character Points
    come off, oldest Drain first (RULING: the book treats a loss as "a single
    unit", 6E1 p.235, and says nothing of which Drain goes first), recorded
    as what is LEFT of each (`AdjustmentFaded`). Healed points do not fade
    back (6E1 p.234), and a Drain that is gone returns nothing."""
    import math as _math

    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.effects import adjustment_instances
    from kirby_combat.session.events import AdjustmentFaded, make_author_combatant

    live = next(a for a in live_adjustments(session, target_id) if a.stat == stat)
    to_cancel = min(-live.character_points,
                    _math.ceil(points * live.per_point - 1e-9))
    for inst in adjustment_instances(session, target_id):
        if to_cancel <= 0:
            break
        if inst.stat != stat or inst.character_points >= 0:
            continue
        take = min(to_cancel, -inst.character_points)
        to_cancel -= take
        session = apply_event(session, AdjustmentFaded(
            id=str(uuid.uuid4()), session_id=session.id,
            sequence=len(session.event_log) + 1, timestamp=_now(),
            author=make_author_combatant(actor_id), target_id=target_id,
            stat=stat, remaining_delta=inst.character_points + take,
            adjustment_id=inst.id,
        ))
    return session


def _best_prior_roll(session, target_id: str, stat: str) -> int:
    """6E1 p.234, Repeated Healing: within a Day, a later Healing must beat his earlier roll to Heal him more, and heals only by the margin he beats it by it --- whoever made the earlier one
    (one healer against another's earlier 4). A fight is shorter than a
    Day, so every earlier Healing of this stat in it counts."""
    best = 0
    for evt in session.event_log:
        if getattr(evt, "kind", None) != "ActionResolved":
            continue
        p = getattr(evt, "result_payload", None) or {}
        if p.get("kind") == HEAL and p.get("target_id") == target_id:
            best = max(best, int((p.get("rolled_by_stat") or {}).get(stat, 0)))
    return best


def resolve_heal(session, actor, action, *, roller, template):
    """Healing (6E1 p.234). Returns (session, payload).

    Healing is an Attack Action with an Attack Roll, which the GM may waive for
    a willing subject --- RULING: dispensed with, since it is offered only on
    the healer and his own side. Healing never raises a Characteristic or Power
    above its starting value, and points restored by Healing do not fade (6E1
    p.234), so it is a `VitalsChanged`, never an `AdjustmentApplied`.
    """
    from kirby_combat.resolution.damage import _body_for_normal_die, half_die_face
    from kirby_combat.adjustments import effect_dice

    if action.target_id is None:
        raise ValueError(f"{action.action_id!r}: a Healing names its target")
    power = action._attack_view
    target = session.combatants[action.target_id]
    targets = healing_targets(power)
    if targets is None:
        raise ValueError(f"{action.action_id!r}: this Healing is not built")

    full, half, pips = effect_dice(power)
    dice = roller.roll_dice(full + (1 if half else 0), 6)
    total = max(0, sum(dice[:full]) + (half_die_face(dice[-1]) if half else 0) + pips)

    # Per stat, the CHARACTER POINTS rolled (before the margin rule) and the
    # points of the stat they buy.
    if is_simplified(power):
        # 6E1 p.236: the total heals STUN; the dice counted as Normal Damage BODY
        # heal BODY. Simplified Healing restores those directly
        # --- the example heals "20 STUN and 6 BODY" off a 20 --- so no
        # halving. Its ½d6 counts BODY as 6E2 p.100's does.
        from kirby_combat.resolution.damage import half_die_body

        body = sum(_body_for_normal_die(v) for v in dice[:full]) + (
            half_die_body(dice[-1]) if half else 0)
        rolled_by_stat = {"STUN": total, "BODY": body}
        per_point = {"STUN": 1.0, "BODY": 1.0}
        halving = False
    else:
        rolled_by_stat = {t.stat: total for t in targets}
        per_point = {t.stat: cost_per_point(target, t.xmlid) for t in targets}
        halving = True

    margins = {
        stat: max(0, rolled - _best_prior_roll(session, target.id, stat))
        for stat, rolled in rolled_by_stat.items()
    }
    stats = target.combat_stats()
    maxima = {"STUN": stats.max_stun, "BODY": stats.max_body, "END": stats.max_end}
    healed: dict[str, int] = {}
    undrained: dict[str, int] = {}
    for element in targets:
        cp = margins[element.stat]
        if halving:
            cp = halved_for(element, cp)
        points = points_for(cp, per_point[element.stat])
        vital = expendable_vital(element.xmlid)
        # THE DAMAGE FIRST, THEN THE DRAIN (RULING). Both are one loss
        # (6E1 p.235) and Healing restores either (p.234); his current
        # value rises the same either way, but a Drain comes back on its own
        # (6E1 p.141) and an injury does not, so the healer mends what would
        # stay lost.
        damage_part = 0
        if vital is not None:
            current = int(getattr(target.state, f"current_{vital}"))
            damage_part = max(0, min(points, int(maxima[element.xmlid]) - current))
        drain_part = min(points - damage_part,
                         drained_points(session, target.id, element.stat))
        healed[element.stat] = damage_part + drain_part
        undrained[element.stat] = drain_part

    payload: dict = {
        "kind": action.kind, "target_id": target.id, "hit": True,
        "power_source_id": str(getattr(power, "id", "") or ""),
        "rolled": total, "rolled_by_stat": dict(rolled_by_stat),
        "healed": dict(healed), "drain_healed": dict(undrained),
    }
    session = _record(session, actor, action, dict(payload))
    for element in targets:
        # The Drain off first, so his maximum is back before his current
        # value rises to meet it (6E1 p.138: returning points raise both).
        if undrained[element.stat]:
            session = _cancel_drains(session, actor.id, target.id, element.stat,
                                     undrained[element.stat])
        vital = expendable_vital(element.xmlid)
        if vital is not None:
            session = _vitals(session, actor.id, target.id, vital,
                              healed[element.stat], reason="healing")
    return session, payload
