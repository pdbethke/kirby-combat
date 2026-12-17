"""Attacks that go on hurting: Constant and Damage Over Time.

WHAT THE DELETED DRIVER DID. kirby-api's `_add_continuous_effect` /
`_fire_continuous_effects` kept a list of effects in a JSON column on the
combatant row and fired them at the start of the VICTIM's Phase: roll the
dice, subtract PD (or ED, or MD), take that much STUN --- no BODY, no
Killing damage, no Stun. Before each it gave the victim a CON Roll to
"shake off" the effect, citing "6E1 p102". A plain Constant power lasted a
flat 4 Phases.

Almost none of that is in the book, and this module does not port it:

  * THERE IS NO CON SHAKE-OFF. 6E1 p.102 is not about Constant powers and
    no page gives a victim a CON Roll against one. 6E1 p.127 ends a Constant
    attack when the attacker turns the Power off, stops paying END to keep it
    up, or loses Line Of Sight to the target; 6E1 p.331
    ends a Damage Over Time when it runs its course, is negated by its
    stated counter, or is Adjusted to 0 Active Points. Nothing the victim
    rolls.
  * A CONSTANT ATTACK FIRES ON THE ATTACKER'S PHASES (6E1 p.127: in each
    Segment the attacker has a Phase in, on his DEX), and lasts as long as he
    maintains it --- not four Phases.
  * A DAMAGE OVER TIME FIRES ON ITS OWN CLOCK (6E1 p.329: the first dose lands
    one interval after the attack is used), in whatever Segment that falls, and
    the attack itself does no damage: a power meant to hit the target once on use
    could be bought as a Linked attack.
  * EACH DOSE IS THE WHOLE ATTACK: its dice, the victim's defenses "to each
    damage increment" (6E1 p.330), Killing or Normal, BODY and STUN, and it
    can Stun him. So each one goes through the attack door
    (`recording.resolve_attack_in_session`) with no Attack Roll (the attacker
    makes no more Attack Rolls, 6E1 p.127) and the use already paid for.
  * AVAD/NND (the driver's cobra venom) needs nothing here: the door's
    damage pipeline already applies the alternate defense and STUN-only.

The record is the house pattern (`session/effects.py`): a
`LingeringAttackApplied`, each dose an `ActionResolved` declared by it and
carrying the absolute ``increments_remaining``, and a
`LingeringAttackEnded`. `lingering_effects` folds them forward.

RULINGS, where the book leaves the call to the table (each labelled where
it is made): the attacker keeps maintaining a Constant attack while he can
(nothing in the engine chooses to switch one off) and stops when its target
is out of the fight; a
Damage Over Time's "can be negated by" condition is free text the engine
cannot act on, so nothing negates it in a fight.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Any

from kirby_combat.encounter import SEGMENTS_PER_TURN

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession


class LingeringMode(str, Enum):
    CONSTANT = "constant"
    DAMAGE_OVER_TIME = "damage_over_time"


class LingeringEnd(str, Enum):
    """Why a lingering attack stopped (`LingeringAttackEnded.reason`)."""

    RAN_ITS_COURSE = "ran_its_course"          # 6E1 p.329
    NO_END = "could_not_pay_end"               # 6E1 p.127
    LOST_LINE_OF_SIGHT = "lost_line_of_sight"  # 6E1 p.127
    ATTACKER_STUNNED = "attacker_stunned_or_out"   # 6E1 p.345
    SLOT_SWITCHED = "slot_switched_off"        # 6E1 p.400
    TARGET_DOWN = "target_out_of_the_fight"    # RULING
    POWER_NOT_ON_BUILD = "power_not_on_build"
    RECOVERED = "attacker_took_a_recovery"     # 6E2 p.129
    NO_CHARGES = "out_of_charges"              # 6E1 p.367, p.401


@dataclass(frozen=True)
class Lingering:
    """One lingering attack, as the log has it now."""

    id: str
    attacker_id: str
    target_id: str
    power_source_id: str
    mode: LingeringMode
    increments: int | None
    interval_segments: int | None
    applied_at: int              # absolute Segment, see `absolute_segment`
    applied_seq: int
    doses: int
    increments_remaining: int | None
    ended: bool
    #: What a Damage Over Time Drain drains each increment; () for an attack.
    adjusts: tuple[str, ...] = ()


def absolute_segment(turn: int, segment: int) -> int:
    """Segments since the start of Turn 1 (6E2 p.16: twelve to a Turn)."""
    return (int(turn) - 1) * SEGMENTS_PER_TURN + int(segment)


def lingering_effects(session: "CombatSession") -> list[Lingering]:
    """Every lingering attack in this fight, folded forward from the log."""
    by_id: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for event in session.event_log:
        kind = getattr(event, "kind", "")
        if kind == "LingeringAttackApplied":
            by_id[event.id] = {
                "id": event.id, "attacker_id": event.attacker_id,
                "target_id": event.target_id,
                "power_source_id": event.power_source_id,
                "mode": LingeringMode(event.mode),
                "increments": event.increments,
                "interval_segments": event.interval_segments,
                "applied_at": absolute_segment(event.applied_turn,
                                               event.applied_segment),
                "applied_seq": event.sequence,
                "doses": 0, "increments_remaining": event.increments,
                "ended": False,
                "adjusts": tuple(getattr(event, "adjusts", None) or ()),
            }
            order.append(event.id)
        elif kind == "ActionResolved":
            payload = getattr(event, "result_payload", None) or {}
            lid = payload.get("lingering_id")
            if lid in by_id:
                by_id[lid]["doses"] += 1
                if payload.get("increments_remaining") is not None:
                    by_id[lid]["increments_remaining"] = int(
                        payload["increments_remaining"])
        elif kind == "LingeringAttackEnded":
            if event.lingering_id in by_id:
                by_id[event.lingering_id]["ended"] = True
    return [Lingering(**by_id[i]) for i in order]


def active_lingering(session, *, attacker_id: str | None = None,
                     target_id: str | None = None,
                     mode: LingeringMode | None = None) -> list[Lingering]:
    return [
        e for e in lingering_effects(session)
        if not e.ended
        and (attacker_id is None or e.attacker_id == attacker_id)
        and (target_id is None or e.target_id == target_id)
        and (mode is None or e.mode is mode)
    ]


def locked_out(session, attacker_id: str, power, target_id: str) -> bool:
    """6E1 p.330's Lock Out: one use of a Damage Over Time attack locks it out against that target until that use stops affecting him."""
    dot = _dot_of(power)
    if dot is None or not dot.lockout:
        return False
    source = _source_of(power)
    return any(e.power_source_id == source for e in active_lingering(
        session, attacker_id=attacker_id, target_id=target_id,
        mode=LingeringMode.DAMAGE_OVER_TIME))


def _dot_of(power):
    """The Damage Over Time on an attack view (`models.AttackPower` carries
    it) or on a build's own power (a Drain's offer carries the build power,
    which does not, so it is read off the build)."""
    if hasattr(power, "damage_over_time"):
        return power.damage_over_time
    from kirby_combat.power_modifiers import damage_over_time_of

    return damage_over_time_of(power)


def _source_of(power) -> str:
    """The power's identity: an attack view's ``source_id``, a build
    power's ``id``."""
    return str(getattr(power, "source_id", None) or getattr(power, "id", "") or "")


def mode_of(power) -> LingeringMode | None:
    if _dot_of(power) is not None:
        return LingeringMode.DAMAGE_OVER_TIME
    if getattr(power, "constant", False):
        return LingeringMode.CONSTANT
    return None


# ---------------------------------------------------------------------------
# Writing it down
# ---------------------------------------------------------------------------

def _apply(session, event):
    from kirby_combat.session.apply import apply_event

    return apply_event(session, event)


def _end(session, lingering_id: str, reason: LingeringEnd):
    from kirby_combat.session.events import LingeringAttackEnded, make_author_engine

    return _apply(session, LingeringAttackEnded(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1,
        timestamp=datetime.now(timezone.utc), author=make_author_engine(),
        lingering_id=lingering_id, reason=reason.value,
    ))


def begin_lingering(session, *, attacker_id: str, target_id: str, power,
                    adjusts: tuple[str, ...] = ()):
    """Record that a Constant or Damage Over Time attack has hit.

    A Constant power used again is a SECOND maintained effect, not a
    replacement. 6E1 p.127: he could attack the same man again and so affect
    him twice, paying END to start and keep up each use, and the caster's example
    keeps two Darkness fields burning at once (20 END a Phase in all). Batch C
    ruled that a new use ended the old one; the page says otherwise, and
    the ruling is gone.
    """
    from kirby_combat.session.events import LingeringAttackApplied, make_author_combatant

    mode = mode_of(power)
    if mode is None:
        raise ValueError(f"power {getattr(power, 'name', '?')!r} neither "
                         "Constant nor Damage Over Time")
    source = _source_of(power)
    if not source:
        raise ValueError(
            f"lingering power {getattr(power, 'name', '?')!r} has no "
            "source_id; a later dose has to find the power again by its id")
    dot = _dot_of(power)
    return _apply(session, LingeringAttackApplied(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1,
        timestamp=datetime.now(timezone.utc),
        author=make_author_combatant(attacker_id),
        attacker_id=attacker_id, target_id=target_id,
        power_source_id=source, power_name=str(getattr(power, "name", "")),
        mode=mode.value,
        increments=dot.increments if dot is not None else None,
        interval_segments=dot.interval_segments if dot is not None else None,
        applied_turn=session.timeline.turn,
        applied_segment=session.timeline.segment,
        adjusts=list(adjusts),
    ))


def _power_of(session, effect: Lingering):
    attacker = session.combatants.get(effect.attacker_id)
    if attacker is None:
        return None
    attacks = attacker.attacks
    attacks = attacks() if callable(attacks) else attacks
    for ap in attacks or []:
        if str(getattr(ap, "source_id", "") or "") == effect.power_source_id:
            return ap
    if effect.adjusts:
        # A Damage Over Time Drain: the build's own power, by its id.
        from kirby_combat.actions.adjust import adjustment_power_by_id

        return adjustment_power_by_id(attacker, effect.power_source_id)
    return None


def _dose(session, effect: Lingering, power, *, template, roller,
          increments_remaining: int | None):
    """One dose: the attack's damage, no Attack Roll, already paid for."""
    from kirby_combat.talents.dc_talents import deadly_blow_against

    power = deadly_blow_against(session, effect.attacker_id, power, effect.target_id,
                                as_of=effect.applied_seq)
    dot = getattr(power, "damage_over_time", None)
    if (effect.mode is LingeringMode.DAMAGE_OVER_TIME and dot is not None
            and dot.one_defense):
        return _dose_against_one_defense(
            session, effect, power, template=template, roller=roller,
            increments_remaining=increments_remaining)
    from kirby_combat.actions.recording import resolve_attack_in_session
    from kirby_combat.models import AttackInput, DiceValues, ToHitResult

    attacker = session.combatants[effect.attacker_id]
    target = session.combatants[effect.target_id]
    page = "6E1 p.127" if effect.mode is LingeringMode.CONSTANT else "6E1 p.329"
    fixed = ToHitResult(
        hit=True, roll=0, target_number=0, margin=0,
        effective_ocv=0, effective_dcv=0, range_penalty=0,
        hit_location_penalty=0, csl_bonus=0,
        audit=[f"{effect.mode.value}: no further Attack Roll ({page})"],
    )
    bare = replace(power, constant=False, damage_over_time=None, area=None,
                   side_effects=None)
    # Its whole dice and half die, or both Reduced Penetration packets
    # (6E1 p.388): `dice_to_roll` owns the count.
    from kirby_combat.resolution.reduced_penetration import (
        dice_to_roll, whole_dice_rolled,
    )

    count = dice_to_roll(bare, whole_dice_rolled(bare))
    damage = roller.roll_dice(count, 6)
    # Every dose hurts where the attack landed, no fresh location roll:
    # Damage Over Time (RULING, Peter 2026-12-05, with R19) and Constant
    # alike (RULING F2, controller 2026-12-05).
    aim, location_dice = landing_location(session, effect)
    attack = AttackInput(
        attacker=attacker, target=target, power=bare, distance_m=None,
        aim=aim,
        dice=DiceValues(
            to_hit=[], damage=damage,
            hit_location=location_dice, stun_multiplier=roller.roll_dice(1, 6),
        ),
        fixed_to_hit=fixed, shots_fired=1
    )
    session, _ = resolve_attack_in_session(
        session, attack, template, declaration_event_id=effect.id,
        action_type="attack", roller=roller, paid_use_event_id=effect.id,
        payload_extras=lambda _r: {
            "lingering_id": effect.id,
            "lingering_mode": effect.mode.value,
            "increments_remaining": increments_remaining,
        },
    )
    return session


def landing_row(session, effect: Lingering) -> dict:
    """The row of the hit that landed ``effect``: the last `ActionResolved`
    before its `LingeringAttackApplied`, on the same target, from the same
    power. Raises when no row landed it."""
    before = [e for e in session.event_log if e.sequence < effect.applied_seq]
    for event in reversed(before):
        if getattr(event, "kind", None) != "ActionResolved":
            continue
        payload = event.result_payload or {}
        if (payload.get("target_id") == effect.target_id
                and str(payload.get("power_source_id")) == effect.power_source_id):
            return payload
    raise KeyError(f"no row landed lingering attack {effect.id!r}")


def landing_location(session, effect: Lingering) -> tuple[str | None, list[int]]:
    """``(aim, 3d6 location dice)`` the lingering attack landed with: a
    Damage Over Time (RULING, Peter 2026-12-05) or a Constant attack (RULING
    F2, controller 2026-12-05). A recording made before the landing kept
    them is refused by name rather than read as an unaimed, unrolled hit."""
    payload = landing_row(session, effect)
    if "hit_location_dice" not in payload:
        since = ("0.43.0" if effect.mode is LingeringMode.DAMAGE_OVER_TIME
                 else "0.44.0")
        raise KeyError(
            f"the row that landed {effect.mode.value} attack {effect.id!r} "
            "carries no hit location; it was recorded before every dose "
            f"kept the landing's (kirby-combat {since})")
    return payload["aim"], list(payload["hit_location_dice"])


def _absorbed_so_far(session, effect: Lingering) -> tuple[int, int]:
    """STUN and BODY the victim's defense has already soaked from this one
    Damage Over Time (6E1 p.330: his defense applies once against the whole attack)."""
    stun = body = 0
    for event in session.event_log:
        if event.kind != "ActionResolved":
            continue
        payload = event.result_payload or {}
        if payload.get("lingering_id") == effect.id:
            stun += int(payload.get("defense_absorbed_stun", 0) or 0)
            body += int(payload.get("defense_absorbed_body", 0) or 0)
    return stun, body


def _dose_against_one_defense(session, effect: Lingering, power, *,
                              template, roller, increments_remaining):
    """A dose against what is left of ONE application of his defense.

    6E1 p.330's acid on the armored man (PD 3/ED 3): 2 BODY, "his armor protects
    him"; then 4, his armor stops one more point and the rest, 3, gets through;
    then 3, takes all of it with no defense, because his defense was already
    overcome. The pool is the defense the attack works against
    (`compute_defense`, so an AVAD's alternate defense too): resistant against
    a Killing attack's BODY, total against STUN and against Normal BODY, as for
    any hit (6E2 p.103). Damage Reduction is not reapplied: the page spends the
    defense, not a share of the damage.
    """
    from kirby_combat.adjustments import adjusted_con
    from kirby_combat.models import DiceValues
    from kirby_combat.resolution.damage import compute_damage, stun_for_body_taken
    from kirby_combat.resolution.damage_taken import trimmed_power
    from kirby_combat.resolution.defense import compute_defense
    from kirby_combat.resolution.hit_location import bought_stun_x
    from kirby_combat.resolution.status import determine_status_changes
    from kirby_combat.session.events import ActionResolved, make_author_combatant
    from kirby_combat.vitals import record_vitals_change

    target = session.combatants[effect.target_id]
    bare = replace(power, constant=False, damage_over_time=None, area=None,
                   side_effects=None)
    # Its whole dice and half die, or both Reduced Penetration packets
    # (6E1 p.388): `dice_to_roll` owns the count.
    from kirby_combat.resolution.reduced_penetration import (
        dice_to_roll, whole_dice_rolled,
    )

    # His armor as the attack found it where it landed (RULING R19): the
    # pool below is that defense, spent across the doses (6E1 p.330).
    from kirby_combat.armor_coverage import dose_target

    struck, armor_rows = dose_target(session, effect.id, target)
    defense = compute_defense(struck, bare)
    # Damage Negation comes off before the dose is rolled (6E1 p.183).
    bare = trimmed_power(bare, defense.damage_negation)
    count = dice_to_roll(bare, whole_dice_rolled(bare))
    damage = compute_damage(
        bare, DiceValues(damage=roller.roll_dice(count, 6),
                         stun_multiplier=roller.roll_dice(1, 6)), template)
    spent_stun, spent_body = _absorbed_so_far(session, effect)
    stun_pool = max(0, int(defense.total_defense) - spent_stun)
    body_def = (defense.resistant_defense if bare.damage_type == "killing"
                else defense.total_defense)
    body_pool = max(0, int(body_def) - spent_body)
    # WHERE IT LANDED, ITS MULTIPLIERS (RULING F3, controller 2026-12-05;
    # 6E2 p.108-109), in the order `resolution/hit_location.py` and
    # `damage_taken.through_defenses` use, the pool standing for the
    # defenses: a Killing dose's STUN is its BODY times STUNx BEFORE the
    # pool (no STUN Multiplier); a Normal dose's STUN is multiplied by N
    # STUNx AFTER it; BODY is multiplied by BODYx after it, packet by
    # packet. The pool spends in unmultiplied points, the defense's own.
    # An Increased STUN Multiplier raises the location's (6E1 p.242).
    location = bought_stun_x(_landing_effect(session, effect, target, template), bare)
    killing = bare.damage_type == "killing"
    if location is not None and killing:
        stun_rolled = int(damage.body * location.stun_x)
    else:
        stun_rolled = int(damage.stun)
    soak_stun = min(stun_rolled, stun_pool)
    stun = stun_rolled - soak_stun
    if location is not None and not killing:
        stun = int(stun * location.normal_stun_x)
    # RULING R14 (controller, 2026-12-03): where defenses apply only once
    # (6E1 p.330), a Reduced Penetration dose's two packets (6E1 p.388)
    # draw on ONE shared pool, packet by packet, so what the defense absorbs
    # never exceeds the defense. p.330 is the more specific rule. Drawn in
    # order, the packets soak min(their sum, the pool): the unsplit reading.
    soak_body = 0
    body = 0
    for packet in damage.packets:
        soaked = min(int(packet), body_pool - soak_body)
        soak_body += soaked
        through = int(packet) - soaked
        body += (int(through * location.body_x) if location is not None
                 else through)
    if bare.avad and not bare.avad_does_body:
        body = 0                      # 6E1 p.326: AVAD does STUN only
    stun = stun_for_body_taken(stun, body)    # 6E2 p.103
    if stun or body:
        session, _ = record_vitals_change(session, effect.target_id,
                                          stun=-stun, body=-body,
                                          reason="damage",
                                          caused_by=effect.attacker_id)
    status = determine_status_changes(
        stun_before=target.current_stun, stun_after=target.current_stun - stun,
        body_before=target.current_body, body_after=target.current_body - body,
        con=adjusted_con(session, target), max_body=target.max_body,
    )
    return _apply(session, ActionResolved(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1,
        timestamp=datetime.now(timezone.utc),
        author=make_author_combatant(effect.attacker_id),
        declaration_event_id=effect.id,
        result_payload={
            "kind": "attack", "hit": True, "target_id": effect.target_id,
            "power_name": getattr(bare, "name", None),
            "damage_type": bare.damage_type,
            "stun_dealt": stun, "body_dealt": body, "status_changes": status,
            "lingering_id": effect.id,
            "lingering_mode": effect.mode.value,
            "increments_remaining": increments_remaining,
            "defense_absorbed_stun": soak_stun,
            "defense_absorbed_body": soak_body,
            # WHERE IT LANDED (6E2 p.108), None with no Hit Locations.
            "location": location.name if location is not None else None,
            "armor": armor_rows,
            "segment": session.timeline.segment,
        },
    ))


def _landing_effect(session, effect: Lingering, target, template):
    """The landing location's multipliers (`hit_location.LocationEffect`),
    or None when the campaign does not use Hit Locations against him.

    The aim beats the roll, as at the attack door (`actions/base.py`; 6E2
    p.109's Placed Shot); otherwise the landing's own 3d6 (RULING, Peter
    2026-12-05). A location the campaign has taken out of play has none.
    """
    from kirby_combat.resolution.hit_location import (
        effect_for, location_for_roll, uses_hit_locations,
    )

    if not uses_hit_locations(template, target):
        return None
    aim, location_dice = landing_location(session, effect)
    location = effect_for(aim, template=template)
    if location is None:
        location = effect_for(location_for_roll(sum(location_dice)),
                              template=template)
    return location


def _attacker_out_since(session, effect: Lingering) -> bool:
    """6E1 p.345: a Constant power switches off at the end of the Segment whenever he is asleep, Stunned or Knocked Out."""
    from kirby_combat.enumeration import is_down
    from kirby_combat.statuses import stunned_or_recovering_for

    attacker = session.combatants.get(effect.attacker_id)
    if attacker is None or is_down(attacker):
        return True
    if stunned_or_recovering_for(session, effect.attacker_id):
        return True
    for event in session.event_log:
        if event.sequence <= effect.applied_seq or event.kind != "ActionResolved":
            continue
        payload = event.result_payload or {}
        if payload.get("target_id") == effect.attacker_id and (
                {"Stunned", "Knocked Out"} & set(payload.get("status_changes") or ())):
            return True
    return False


def _line_of_sight(session, effect: Lingering) -> bool:
    scene = getattr(session, "scene", None)
    if scene is None:
        return True                       # no map: nothing can block it
    positions = getattr(scene, "combatant_positions", None) or {}
    a = positions.get(effect.attacker_id)
    t = positions.get(effect.target_id)
    if a is None or t is None:
        return True
    from kirby_world.geometry import line_of_sight_clear

    return line_of_sight_clear(a, t, getattr(scene, "walls", None) or [])


def _slot_still_on(session, effect: Lingering, power) -> bool:
    """6E1 p.400, the one copy every maintained power shares (`upkeep`)."""
    from kirby_combat.upkeep import slot_still_allocated

    return slot_still_allocated(session, effect.attacker_id, power)


def maintain_constant_attacks(session, actor_id: str, *, template, roller):
    """At the start of the attacker's Phase: pay, then hurt, or let it go.

    6E1 p.128: END to keep a Constant Power going is paid at the start of his
    Phase, before he does anything. Then the target takes the damage, in each
    Segment the attacker has a Phase in. Maintaining takes no Action, so the
    Phase is still his.
    """
    from kirby_combat.enumeration import is_down
    from kirby_combat.upkeep import pay_for_the_phase

    for effect in active_lingering(session, attacker_id=actor_id,
                                   mode=LingeringMode.CONSTANT):
        power = _power_of(session, effect)
        target = session.combatants.get(effect.target_id)
        if power is None:
            session = _end(session, effect.id, LingeringEnd.POWER_NOT_ON_BUILD)
            continue
        if _attacker_out_since(session, effect):
            session = _end(session, effect.id, LingeringEnd.ATTACKER_STUNNED)
            continue
        if target is None or is_down(target):
            session = _end(session, effect.id, LingeringEnd.TARGET_DOWN)
            continue
        if not _line_of_sight(session, effect):
            session = _end(session, effect.id, LingeringEnd.LOST_LINE_OF_SIGHT)
            continue
        if not _slot_still_on(session, effect, power):
            session = _end(session, effect.id, LingeringEnd.SLOT_SWITCHED)
            continue
        # A Charge or its END (6E1 p.127, p.367, p.401), the price every
        # maintained power pays (`upkeep`; its RULING: he stops rather than
        # burn STUN for END).
        session, unpaid = pay_for_the_phase(session, actor_id, power,
                                            template=template, roller=roller)
        if unpaid is not None:
            session = _end(session, effect.id, LingeringEnd(unpaid.value))
            continue
        session = _dose(session, effect, power, template=template,
                        roller=roller, increments_remaining=None)
    return session


def fire_due_doses(session, *, template, roller):
    """Every Damage Over Time dose due by now, in the order it fell due.

    6E1 p.330: it goes on working by itself, even if the caster is Stunned,
    Knocked Out or loses Line Of Sight to the target. So nothing about the
    attacker is asked --- only the clock.
    """
    now = absolute_segment(session.timeline.turn, session.timeline.segment)
    for effect in active_lingering(session, mode=LingeringMode.DAMAGE_OVER_TIME):
        remaining = int(effect.increments_remaining or 0)
        interval = int(effect.interval_segments or 0)
        given = effect.doses
        power = _power_of(session, effect)
        if power is None:
            session = _end(session, effect.id, LingeringEnd.POWER_NOT_ON_BUILD)
            continue
        while remaining > 0 and effect.applied_at + interval * (given + 1) <= now:
            if effect.target_id not in session.combatants:
                break
            remaining -= 1
            given += 1
            if effect.adjusts:
                from kirby_combat.actions.adjust import drain_dose

                session = drain_dose(session, effect, power, roller=roller,
                                     increments_remaining=remaining)
                continue
            session = _dose(session, effect, power, template=template,
                            roller=roller, increments_remaining=remaining)
        if remaining <= 0:
            session = _end(session, effect.id, LingeringEnd.RAN_ITS_COURSE)
    return session


def resolve_damage_over_time_use(session, attack, template, *, roller,
                                 declaration_event_id, action_type,
                                 combat_type, payload_extras):
    """Use a Damage Over Time power: the Attack Roll, and no damage yet.

    Reached from the attack door. 6E1 p.329: the first dose lands one interval
    after the attack is used. 6E1 p.330: a Damage Over Time power costs END
    once, when it is used. So the roll is made here with every condition
    the door folds onto any other attack (cover, blindness, Dodge, Drained
    CV), the END is paid once, and a hit is written down as a
    `LingeringAttackApplied` for `fire_due_doses` to dose.
    """
    from kirby_combat.actions.recording import (
        _activation_check, _cover_against,
        _record_failed_activation, _spend_attack_end, apply_side_effects,
        fold_with_surprise, surprise_row,
    )
    from kirby_combat.endurance import end_cost
    from kirby_combat.models import AttackResult
    from kirby_combat.resolution.to_hit import resolve_to_hit
    from kirby_combat.session.events import (
        ActionDeclared, ActionResolved, make_author_combatant,
    )

    activated = _activation_check(session, attack, roller)
    if activated is not None and not activated["activated"]:
        s, result = _record_failed_activation(
            session, attack, activated,
            declaration_event_id=declaration_event_id, action_type=action_type,
        )
        return apply_side_effects(s, attack, template, roller=roller,
                                  failed=True), result

    session, folded = fold_with_surprise(session, attack, combat_type, roller)
    cover_level, cover_ocv = _cover_against(session, folded, template)
    if cover_ocv:
        folded = replace(folded, ocv_modifier=folded.ocv_modifier + cover_ocv)
    if cover_level:
        folded = replace(folded, target_cover_level=cover_level)
    from kirby_combat.armor_coverage import _judged_here, check_aim, judge

    check_aim(session, folded, template)
    to_hit = resolve_to_hit(folded, template)
    # WHERE IT LANDED, ITS ARMOR IS JUDGED, ONCE (RULING R19, controller
    # 2026-12-03; 6E1 p.392, 6E2 p.110): every dose reads this row's answer
    # back (`armor_coverage.landing_rows`) and draws no dice.
    armor_rows: list[dict] = []
    if to_hit.hit and _judged_here(session, folded.target):
        _totals, armor_rows = judge(session, folded, template, roller=roller)
    dot = attack.power.damage_over_time
    cost = end_cost(attack.power)
    # A LANDING ON THE COVER (6E2 p.43) hit the cover, not him: no dose
    # follows (RULING F6, controller 2026-12-05). The location a dose would
    # resolve at is the landing's, and the landing never touched him.
    from kirby_combat.resolution.hit_location import landing_finds_cover

    on_cover = to_hit.hit and landing_finds_cover(folded, template=template)
    result = AttackResult(
        critical=False, location=None, hit=to_hit.hit, to_hit=to_hit,
        damage=None, defense=None,
        stun_dealt=0, body_dealt=0, end_spent=cost, knockback=None,
        status_changes=[], power_xmlid=attack.power.xmlid,
        audit_trail=list(to_hit.audit) + ([
            f"Hit Location roll {sum(folded.dice.hit_location)} finds the "
            f"cover, not the target (cover {folded.target_cover_level}/4, "
            "6E2 p43): no damage, and no increments follow (RULING F6)"]
            if on_cover else [
            f"Damage Over Time: {dot.increments} increments, one every "
            f"{dot.interval_segments} Segments, the first one interval after "
            "the hit (6E1 p.329)"]),
    )

    now = datetime.now(timezone.utc)
    s = session
    attacker_id, target_id = attack.attacker.id, attack.target.id
    decl_id = declaration_event_id
    if decl_id is None:
        declared = ActionDeclared(
            id=str(uuid.uuid4()), session_id=s.id,
            sequence=len(s.event_log) + 1, timestamp=now,
            author=make_author_combatant(attacker_id),
            combatant_id=attacker_id, action_type=action_type,
            targets=[target_id],
            parameters={"power_xmlid": attack.power.xmlid},
        )
        s = _apply(s, declared)
        decl_id = declared.id
    payload = {
        "kind": action_type, "hit": to_hit.hit,
        "stun_dealt": 0, "body_dealt": 0, "status_changes": [],
        "power_xmlid": attack.power.xmlid,
        "power_source_id": getattr(attack.power, "source_id", None),
        "power_name": getattr(attack.power, "name", None),
        "damage_type": getattr(attack.power, "damage_type", None),
        "is_ranged": attack.power.is_ranged,
        "target_id": target_id, "cover_level": cover_level,
        "cover_ocv": cover_ocv, "segment": s.timeline.segment,
        "effective_ocv": to_hit.effective_ocv,
        "target_dcv": to_hit.effective_dcv, "margin": to_hit.margin,
        "damage_over_time": True,
        # The armor judgement where it landed (`armor_coverage.judge`): each
        # rolled money defense's location or 3d6 total, and whether it counts.
        "armor": armor_rows,
        # WHERE IT LANDED, kept for every dose (RULING, Peter 2026-12-05;
        # 6E2 p.108-109): the aim, else the 3d6 the hit drew. A dose reads
        # these back (`landing_location`) and rolls no location of its own.
        "aim": folded.aim,
        "hit_location_dice": list(folded.dice.hit_location),
        # It hit, and the hit found the cover, not him (6E2 p.43; RULING
        # F6): no increments follow.
        "found_cover": on_cover,
        # The Surprise roll the fold read (fix round 1, review M1).
        **surprise_row(s, folded),
    }
    if activated is not None:
        payload.update({"activated": True, "activation_roll": activated["roll"],
                        "activation_target": activated["target"]})
    if payload_extras is not None:
        payload.update(payload_extras(result))
    s = _apply(s, ActionResolved(
        id=str(uuid.uuid4()), session_id=s.id,
        sequence=len(s.event_log) + 1, timestamp=now,
        author=make_author_combatant(attacker_id),
        declaration_event_id=decl_id, result_payload=payload,
    ))
    s = _spend_attack_end(s, attack.attacker, cost, template, power=attack.power, roller=roller)
    s = apply_side_effects(s, attack, template, roller=roller, failed=False)
    if to_hit.hit and not on_cover:
        s = begin_lingering(s, attacker_id=attacker_id, target_id=target_id,
                            power=attack.power)
    return s, result
