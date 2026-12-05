"""Encounter -- precise time for one Scene.

6E2 p.8, "COMBAT AND NONCOMBAT TIME": outside a fight (or a chase or the like
that must be run step by step) the GM need not track time and distance exactly.
An Encounter is that precisely-timed sequence -- it exists
only while a scene needs Segment-level accounting, and it need not
contain a fight at all: a rocket countdown with zero CombatSessions is a
legitimate Encounter.

Combat begins on Segment 12 (6E2 p.20, "BEGINNING COMBAT"), which is why
``segment`` defaults to 12. A Turn is 12 Segments (6E2 p.18, "SEGMENT"),
so advancing past Segment 12 wraps to Segment 1 of the next Turn.

Post-Segment 12 Recovery (6E2 p.131: after Segment 12 of every Turn, everyone,
Stunned men included, takes a free Post-Segment 12 Recovery) is
implemented here, in `advance_segment`, on the wrap step -- the acting
order (`run_segment`, below) now puts the participants in play, so the
Recovery this docstring used to defer "until the acting-order work"
lands with it.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Callable, Iterable

from kirby_combat.resolution.recovery import compute_recovery
from kirby_combat.session.apply import apply_event
from kirby_combat.session.events import (
    ActingOrderResolved, BleedingSuffered, RecoveryTaken, SegmentAdvanced,
    make_author_engine,
)
from kirby_combat.session.timeline import (
    ActionIntent,
    build_acting_order_for_segment,
    build_provisional_order_for_segment,
    consume_block_priority,
    resolve_acting_order,
)

if TYPE_CHECKING:
    from typing import Mapping

    from kirby_combat.campaign import Campaign
    from kirby_combat.models import StatBlockCombatant
    from kirby_combat.session.combat_session import CombatSession
    from kirby_combat.session.timeline import ActingSlot
    from kirby_combat.template import CombatTemplate

#: 6E2 p.18, "SEGMENT": a Turn consists of 12 Segments.
SEGMENTS_PER_TURN = 12


def _apply_post_12_recovery(
    session: "CombatSession", template: "CombatTemplate",
) -> "CombatSession":
    """Apply the free Post-Segment 12 Recovery (6E2 p.131) to every
    combatant in ``session``, emitting one ``RecoveryTaken`` event per
    combatant onto that same session's own event log.

    6E2 p.131, "POST-SEGMENT 12 RECOVERY": after Segment 12 of every Turn,
    everyone, Stunned men included, takes a free Post-Segment 12 Recovery. This
    applies to EVERY combatant unconditionally -- no consciousness/status
    filter belongs here. `compute_recovery`'s "post_12" branch
    (kirby_combat/resolution/recovery.py) already applies REC unconditionally:
    unlike its "phase_12" branch, which returns ``(0, 0)`` for a KO'd
    (``combatant.is_ko``) combatant, "post_12" has no such check and falls
    straight through to `stun_delta
    = min(rec, max_stun - current_stun)`. So the "even Stunned ones"
    carve-out is already honored one layer down; duplicating a filter
    here would contradict the rule, not implement it. (This engine DOES
    compute a Stunned condition distinct from KO -- `resolution/
    status.py`'s `determine_status_changes`: `stun_dealt > con`,
    independent of the `stun_after <= 0` Knocked Out check; also
    `mental/mental_blast.py`'s `target_stunned` -- but neither call site
    ever persists it: nothing constructs a `StatusChanged` event or
    writes "stunned" into `HeroCombatState.statuses`. So there is no
    state-level hook to build a "Stunned-but-conscious" combatant here,
    and "even Stunned ones" is exercised here via a KO'd/0-STUN
    combatant instead.)

    APPLIED BY THE EVENT, not beside it. This used to fold the STUN and
    END onto the combatants itself and then log a `RecoveryTaken` that
    changed nothing, because `apply_event` treated the kind as log-only.
    A consumer that rebuilt the fight from its rows therefore never gave
    anyone their wind back. `apply_event` folds `RecoveryTaken` now, so
    the numbers in the log ARE the numbers that happened.

    `compute_recovery` is asked about the combatant as the session holds
    him at the moment his Recovery is applied, which matters once the
    fold is real: `min(rec, max_stun - current_stun)` for the second man
    must be computed against a session the first man's Recovery has
    already landed on, or a Recovery could push a man past his maximum.
    """
    from kirby_combat.recovery_limits import allowed_recovery

    for combatant_id in list(session.combatants):
        stun_delta, end_delta = compute_recovery(
            session.combatants[combatant_id], template, "post_12",
        )
        # Not under water (6E2 p.132), and not the STUN a running Damage
        # Over Time has taken (6E1 p.333). See `recovery_limits`.
        stun_delta, end_delta = allowed_recovery(
            session, session.combatants[combatant_id], stun_delta, end_delta)
        # A CHEST, STOMACH OR VITALS WOUND (6E2 p.113, Impairing): loses his
        # Post-Segment 12 Recoveries. See `wounds`.
        from kirby_combat.wounds import no_post_twelve_recovery

        if no_post_twelve_recovery(session, combatant_id):
            stun_delta, end_delta = 0, 0
        session = apply_event(session, RecoveryTaken(
            id=str(uuid.uuid4()),
            session_id=session.id,
            sequence=len(session.event_log) + 1,
            timestamp=datetime.now(timezone.utc),
            author=make_author_engine(),
            combatant_id=combatant_id,
            stun_recovered=stun_delta,
            end_recovered=end_delta,
        ))

    # AND EVERY ENDURANCE RESERVE, on the same hook: an Endurance Reserve
    # recovers its REC in END each Turn, at every Post-Segment 12 Recovery (6E1
    # p.207). Its own row, because it is not his END. See
    # `endurance.recover_reserves`.
    from kirby_combat.endurance import recover_reserves

    return recover_reserves(session)


def _apply_bleeding(session: "CombatSession") -> "CombatSession":
    """6E2 p.109's bleeding to death, at the end of Segment 12.

    A man at 0 BODY or less is dying and loses 1 BODY every Turn at the end of
    Segment 12. That is THIS hook --- the one the free
    Post-Segment 12 Recovery already fires on --- and it only ever handed
    STUN back. So a dying man lay at -2 BODY for the rest of the fight,
    never got worse, never reached Death by attrition, and could not be
    saved either, because nothing could stabilize a condition that was
    not deteriorating.

    NOT CLAMPED AT DEATH. Once he is past -max BODY he is Dead, and
    `resolution/status.py` says so; continuing to subtract would be
    bookkeeping on a corpse. Stopping the loss is what a Paramedics roll
    is for (p.109), and this is the loss it stops.
    """
    from kirby_combat.resolution.bleeding import bleed_out_body

    for combatant_id in list(session.combatants):
        combatant = session.combatants[combatant_id]
        body = combatant.state.current_body
        max_body = max_body_of(combatant)
        if max_body is not None and body <= -max_body:
            continue                      # already Dead; nothing left to lose
        if is_stabilized(session, combatant_id):
            continue                      # 6E2 p.109: he stops losing BODY
        lost = bleed_out_body(current_body=body)
        if not lost:
            continue
        # THE EVENT TAKES THE BODY. `apply_event` folds
        # `BleedingSuffered` now; this used to subtract it here and log a
        # row that did nothing, so a replayed fight's dying men never got
        # any worse.
        session = apply_event(session, BleedingSuffered(
            id=str(uuid.uuid4()),
            session_id=session.id,
            sequence=len(session.event_log) + 1,
            timestamp=datetime.now(timezone.utc),
            author=make_author_engine(),
            combatant_id=combatant_id,
            body_lost=lost,
            rule="bleed_out",
        ))
    return session


def max_body_of(combatant) -> int | None:
    """Starting BODY --- 6E2 p.109's death threshold denominator.

    ``max_body`` is a property of the COMBATANT, not of its state: that
    is where `hero_view` puts it and where `actions/recording.py` reads
    it (`attack.target.max_body`) to decide Dead. Looking on the state
    first returned None for every real fighter, which silently disabled
    the "already Dead, stop bleeding" guard below.
    """
    value = getattr(combatant, "max_body", None)
    if value is not None:
        return int(value)
    return getattr(getattr(combatant, "state", None), "max_body", None)


def is_stabilized(session, combatant_id: str) -> bool:
    """Whether somebody made the Paramedics roll on this man (6E2 p.109).

    Folded from the log, like every other fight-fact in this engine, so a
    `dataclasses.replace` on a vitals change cannot drop it.

    A LATER WOUND UNDOES IT. p.109 stabilizes "his condition", and being
    shot again is a new one --- so a stabilize only counts while it is
    the most recent thing to have happened to him. Without this a man
    patched up once was immune to bleeding for the rest of the fight
    however many times he was hit afterwards.
    """
    stabilized = False
    for event in getattr(session, "event_log", None) or []:
        payload = getattr(event, "result_payload", None)
        if not isinstance(payload, dict):
            continue
        if payload.get("target_id") != combatant_id:
            continue
        if payload.get("kind") == "stabilize":
            # A MISSED ROLL CHANGES NO WOUND. p.109 stabilizes "his
            # condition"; a second man fumbling a roll he did not need
            # leaves it stable. This read the latest attempt, so a miss
            # after a made roll set him bleeding again.
            stabilized = stabilized or bool(payload.get("stabilized"))
        elif (payload.get("kind") == "heal"
              and "BODY" in (payload.get("rolled_by_stat") or {})):
            # 6E1 p.234: any Healing BODY that works stops Bleeding, though a
            # wound not fully Healed can open again --- which the next wound
            # below does.
            stabilized = True
        elif payload.get("body_dealt"):
            stabilized = False            # shot again; the wound is new
    return stabilized


def _damage_was_all_normal(session, combatant_id: str) -> bool:
    """Whether every hit this man took was Normal Damage.

    6E2 p.115: blunt weapons and Normal Damage of any kind bleed less, one
    level down on the Bleeding table. Read off the log, which has carried
    `damage_type` on every attack payload since the recording gained it,
    rather than kept as a second flag on the combatant that could drift.

    A man who has taken NOTHING has taken nothing killing, so the honest
    default is False -- he is not on the table at all and the caller's
    `body_lost` of zero settles it.
    """
    saw_any = False
    for event in getattr(session, "event_log", None) or []:
        payload = getattr(event, "result_payload", None)
        if not isinstance(payload, dict):
            continue
        if payload.get("target_id") != combatant_id:
            continue
        if not payload.get("body_dealt"):
            continue
        saw_any = True
        if payload.get("damage_type") == "killing":
            return False
    return saw_any


def _apply_wound_bleeding(
    session: "CombatSession", template: "CombatTemplate", roller,
) -> "CombatSession":
    """6E2 p.115's optional Bleeding, rolled on Segment 1 of each Turn.

    Any man who loses BODY bleeds, losing STUN and now and then more BODY, and
    a wounded man rolls on Segment 1 of each Turn.

    Gated on the template because the page frames it as optional. p.109's
    bleeding to DEATH is a different rule, is not optional, and fires at
    the END of Segment 12 -- both can take from the same man in the same
    Turn, which is why the event says which one did.
    """
    from kirby_combat.resolution.bleeding import bleeding_dice, bleeding_result

    if not getattr(template, "use_bleeding_rules", False):
        return session

    for combatant_id in list(session.combatants):
        combatant = session.combatants[combatant_id]
        max_body = max_body_of(combatant)
        if max_body is None:
            continue
        body_lost = max_body - combatant.state.current_body
        killing = not _damage_was_all_normal(session, combatant_id)
        dice = bleeding_dice(body_lost, killing=killing)
        if dice <= 0:
            continue
        # OWED, SO ROLLED: with no dice this skipped every bleed silently
        # (fix round 1, review I2); now it refuses by name.
        from kirby_combat.fight_dice import owed

        loss = bleeding_result(
            owed(roller, "a Bleeding roll (6E2 p.115)").roll_dice(dice, 6))
        session = apply_event(session, BleedingSuffered(
            id=str(uuid.uuid4()),
            session_id=session.id,
            sequence=len(session.event_log) + 1,
            timestamp=datetime.now(timezone.utc),
            author=make_author_engine(),
            combatant_id=combatant_id,
            body_lost=loss.body_lost,
            stun_lost=loss.stun_lost,
            rule="wound",
            dice=loss.rolled,
        ))
    return session


def _apply_adjustment_fade(session: "CombatSession") -> "CombatSession":
    """Fade every active Adjustment by its own rate, once per Turn.

    THE EMITTER THAT DID NOT EXIST. ``AdjustmentFaded`` has been declared
    in ``session/events.py`` since Adjustment was written, ``apply_event``
    passes it through, and ``session/effects.py`` folds it --- and a grep
    for ``AdjustmentFaded(`` found only the class definition. Nothing ever
    constructed one, so an Aid or a Drain applied in this engine lasted
    forever. Exactly the "class + reducer exist, emitter does not" shape as
    the Krackle ``RecoveryTaken`` finding.

    6E1 p.133 (Aid) and p.139 (Drain): the effect fades at a rate of Active
    Points per Turn --- 5 by default, carried on the ``AdjustmentApplied``
    that started it, so a power with a bought-up fade rate keeps its own.

    FADES TOWARD ZERO, NOT PAST IT. An Aid of +7 with a rate of 5 goes to
    +2 and then to 0; a Drain of -7 goes to -2 and then to 0. The magnitude
    shrinks and the sign never flips, because a Drain that kept "fading"
    would start boosting the stat it drained.

    THE EVENT CARRIES THE RESULTING VALUE, absolute, not the amount faded.
    That is the discipline `session/effects.py` requires of every
    state-changing event here, and the reason its fold can walk forward
    safely: `AdjustmentFaded` SETS the running total rather than adjusting
    it. A delta would be unrecoverable the moment one was missed.
    """
    from kirby_combat.session.effects import adjustment_instances
    from kirby_combat.session.events import AdjustmentFaded

    # EACH ADJUSTMENT ON ITS OWN (6E1 p.139: he recovers 5 points a Turn from
    # each Drain on its own), and each on its own clock: a Delayed Return Rate
    # fades only every ``fade_interval_turns`` Post-Segment 12s (6E1 p.142),
    # counting this one.
    for combatant_id in list(session.combatants):
        due = []
        for inst in adjustment_instances(session, combatant_id):
            rate = max(0, int(inst.fade_rate_per_turn))
            if rate == 0 or (inst.turn_ends + 1) % inst.fade_interval_turns:
                continue
            due.append(inst)
        before = {inst.stat: _expendable_points(session, combatant_id, inst.stat)
                  for inst in due}
        for inst in due:
            magnitude = abs(inst.character_points)
            remaining = max(0, magnitude - int(inst.fade_rate_per_turn))
            signed = remaining if inst.character_points > 0 else -remaining
            session = apply_event(session, AdjustmentFaded(
                id=str(uuid.uuid4()),
                session_id=session.id,
                sequence=len(session.event_log) + 1,
                timestamp=datetime.now(timezone.utc),
                author=make_author_engine(),
                target_id=combatant_id,
                stat=inst.stat,
                remaining_delta=signed,
                adjustment_id=inst.id,
            ))
        for stat, points in before.items():
            if points is not None:
                session = _expendable_fade(session, combatant_id, stat, points)
    return session


def _expendable_points(session, combatant_id: str, stat: str) -> int | None:
    """The points of STUN/BODY/END an Adjustment holds on him now, or None
    for any other stat (or a row recorded without a cost per point)."""
    from kirby_combat.adjustments import expendable_vital, live_adjustments

    if expendable_vital(stat) is None:
        return None
    for live in live_adjustments(session, combatant_id):
        if live.stat == stat:
            return live.points
    return None


def _expendable_fade(session, combatant_id: str, stat: str, before: int):
    """What a fading Adjustment does to the CURRENT value of an expendable.

    6E1 p.138: Drained points raise both his current Characteristic and the
    maximum he can Recover it to as they return. An Aided STUN or
    END that fades takes away only what is left of the boost: points lost or
    spent come off the added points first (p.169), so he loses
    nothing he has already spent and is cut back to his new maximum at most.
    """
    from kirby_combat.adjustments import expendable_vital, live_adjustments
    from kirby_combat.session.events import VitalsChanged

    vital = expendable_vital(stat)
    after = next((a.points for a in live_adjustments(session, combatant_id)
                  if a.stat == stat), 0)
    combatant = session.combatants[combatant_id]
    if before < 0:
        amount = after - before
    else:
        maximum = int(getattr(combatant.combat_stats(), f"max_{vital}"))
        current = int(getattr(combatant.state, f"current_{vital}"))
        amount = -max(0, current - maximum)
    if not amount:
        return session
    return apply_event(session, VitalsChanged(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1,
        timestamp=datetime.now(timezone.utc), author=make_author_engine(),
        combatant_id=combatant_id, reason="adjustment_fade", caused_by=None,
        **{vital: amount},
    ))



def _tick_presence(session):
    """One Segment off every live Presence effect in this session.

    `PresenceEffects.tick_all` is documented as "what a driver advancing a
    Segment calls" and NOTHING CALLED IT --- so the half-DCV half of a
    Presence result, which is the half that WAS wired in (through
    `cv_modifiers._CV_MODIFIER_SOURCES`), never expired. A man shouted at
    once in Segment 3 stayed at half DCV for the rest of the fight.

    Here because this is already where per-Segment clocks are wound: the
    Post-Segment 12 Recovery, the Adjustment fade, and `SegmentAdvanced`
    itself. On BOTH branches --- a clock wound only on the within-Turn
    branch would stop for a Segment every Turn.
    """
    from kirby_combat.pre_attacks.presence_effects import PresenceEffects

    return PresenceEffects.tick_all(session, segments=1)


def _tick_flash(session):
    """One Segment off every Flash in this session (6E1 p.228).

    `Flash.recover` existed and NOTHING CALLED IT, so a Flashed man stayed
    blind for the rest of the fight. Wound here, on both branches, for the
    reason `_tick_presence` is: a Flash is counted in Segments.
    """
    from kirby_combat.actions.flash import Flash

    return Flash.tick_all(session)

def _record_segment_advanced(
    session: "CombatSession", from_segment: int, to_segment: int, to_turn: int,
) -> "CombatSession":
    """Return a NEW session with one ``SegmentAdvanced`` event appended to
    ITS OWN log (`session/events.py:60`; handled by `apply_event`,
    `session/apply.py:36-43`).

    ``sequence`` is computed from THIS session's own ``event_log`` at call
    time -- ``len(session.event_log) + 1`` -- exactly like
    `_apply_post_12_recovery`'s `RecoveryTaken` above. Sessions have
    independent logs (each has its own `SessionStarted`, its own prior
    `RecoveryTaken`s, ...), so a sequence number computed once and reused
    across sessions would desync at least one of them and `apply_event`
    would reject it.
    """
    evt = SegmentAdvanced(
        id=str(uuid.uuid4()),
        session_id=session.id,
        sequence=len(session.event_log) + 1,
        timestamp=datetime.now(timezone.utc),
        author=make_author_engine(),
        from_segment=from_segment,
        to_segment=to_segment,
        to_turn=to_turn,
    )
    return apply_event(session, evt)


@dataclass
class Encounter:
    """Precise time for one Scene, existing only while a sequence needs it.

    Immutable-by-convention like ``Scene``: ``advance_segment`` returns a
    NEW ``Encounter`` via ``dataclasses.replace`` rather than mutating in
    place (``Scene.place_combatant`` sets this precedent).
    """

    id: str
    turn: int = 1
    segment: int = 12  # 6E2 p.20: combat begins on Segment 12.
    #: HAZARD -- TWO INDEPENDENT CLOCKS (PARTIALLY CLOSED). `Encounter(turn,
    #: segment, current_slot_index)` duplicates `Timeline(turn, segment,
    #: current_slot_index)` (kirby_combat/session/timeline.py) field for
    #: field, and the two do not automatically advance together.
    #:
    #: WIRED (was unwired): `current_slot_index` was the first field this
    #: comment described as fixed, by `run_segment` (below) resetting both
    #: sides to `0` whenever it builds a fresh order. `turn`/`segment` are
    #: now ALSO synced by that same write: `run_segment` was found to write
    #: `acting_order`/`current_slot_index` onto a session's `Timeline`
    #: without ever touching that Timeline's own `turn`/`segment` --
    #: meaning `session/apply.py`'s Lightning Reflexes Phase-restriction
    #: guard, which matches a resolved `ActingSlot` against
    #: `session.timeline.segment`, only ever matched when the Encounter
    #: happened to be sitting on whatever segment `CombatSession.create()`
    #: hardcodes (12, 6E2 p.20's combat-start default) -- a live Critical
    #: bug this docstring's own "NEITHER is authoritative" line had
    #: (wrongly) treated as already understood and merely unfixed. Fixed:
    #: `run_segment` now also sets `segment=self.segment, turn=self.turn`
    #: on every session's `Timeline` it writes, so a session's Timeline is
    #: guaranteed to agree with the Encounter for turn/segment/
    #: current_slot_index immediately after any `run_segment` call.
    #: (Regression coverage: `tests/session/test_apply.py::
    #: test_lightning_reflexes_restriction_fires_at_a_non_segment_12_phase`.)
    #:
    #: RESOLVED 2026-09-06, and the note that stood here was half stale.
    #: It read: "`advance_segment` moves ONLY the Encounter's own
    #: `turn`/`segment` ... measured: `run_segment@3` then three
    #: `advance_segment` calls leaves `enc.segment=6` against
    #: `tl.segment=3`, still carrying segment 3's resolved order."
    #:
    #: The CLOCKS half had already fixed itself: `advance_segment` emits a
    #: `SegmentAdvanced` per session (`_record_segment_advanced`) and
    #: `session/apply.py` syncs `Timeline.turn`/`segment` from it, so
    #: re-running that example gives `enc.segment=6` against
    #: `tl.segment=6`. The docstring simply predated the emitter.
    #:
    #: The ORDER half was real and is now fixed. Each `ActingSlot` carries
    #: the `segment` it was resolved for, and nothing cleared the list, so
    #: the example really did leave Segment 3's order --- `has_acted` flags
    #: and all --- describing Segment 6. `apply_event`'s `SegmentAdvanced`
    #: branch now clears `acting_order` and resets `current_slot_index`,
    #: which also covers the separate path noted below (a caller advancing
    #: a `CombatSession`'s Timeline directly, without any `Encounter`).
    #: Pinned by `tests/test_segment_advance_invalidates_order.py`,
    #: including the worked example above.
    #:
    #: This mattered because the engine's own turn loop reads
    #: `acting_order`; the parked kirby-api driver tracked its cursor in
    #: the database and so never touched the stale list.
    #:
    #: This is precisely why kirby-api's live clock path (`apply_event`'s
    #: `SegmentAdvanced` branch, above, is its ONLY clock path) re-inerts
    #: the Lightning Reflexes Phase-restriction guard one segment after
    #: every `run_segment` call -- see `session/apply.py`'s
    #: `_enforce_lightning_reflexes_phase_restriction` docstring, "STILL
    #: INERT, precisely" paragraph, case 2, for the measured sequence.
    current_slot_index: int = 0
    #: HAZARD -- CAN GO STALE. `Scene.encounter -> Encounter.sessions ->
    #: CombatSession.scene` is a reference cycle. `Scene` and `Encounter`
    #: are immutable-by-convention (mutation is via `dataclasses.replace`,
    #: never in place), so a `replace(scene, encounter=...)` produces a new
    #: `Scene` without touching any `CombatSession` already reachable
    #: through the OLD `encounter.sessions` -- that session's `.scene`
    #: keeps pointing at the Scene that was replaced. Nothing in this
    #: package enforces that the two ever agree; a caller that walks
    #: `encounter.sessions[i].scene` after replacing the owning Scene can
    #: read stale data. Kept (per spec: `Encounter -> CombatSession` is the
    #: named containment link) rather than deleted -- the follow-up that
    #: wires acting order through here is `run_segment`, below, in this
    #: same file; it does not touch this hazard.
    sessions: list["CombatSession"] = field(default_factory=list)
    template: "CombatTemplate | None" = None
    #: The scene-wide acting order for `self.segment`, as last built by
    #: `run_segment`. 6E2 p.18 counts DEX among the characters who have a
    #: Phase in a Segment -- it does not partition by fight -- so this is
    #: the ONE order `run_segment` resolves for the whole Encounter. Each
    #: session's `Timeline.acting_order` only ever gets the slice of this
    #: list that belongs to that session's own combatants (a session's
    #: timeline describes that fight); this field is where the scene-wide
    #: order itself is kept so it is not lost once it has been sliced up.
    #: `run_segment` copies each `ActingSlot` (`replace(slot)`) when it
    #: builds a session's slice, so this list and every session's
    #: `Timeline.acting_order` hold independent `ActingSlot` objects --
    #: mutating `has_acted` (or anything else) on one slot is NOT visible
    #: through the other, deliberately, since `ActingSlot` is an unfrozen
    #: dataclass and a cursor walking `Timeline.acting_order` marking
    #: slots acted is the expected future caller. Empty until
    #: `run_segment` is called.
    scene_acting_order: list["ActingSlot"] = field(default_factory=list)
    #: Carried Block "acts first" priority (6E2 p.60, "ACTING FIRST"):
    #: blocker_id -> attacker_id, as produced by
    #: `Block.acts_first_priority`. This is state, not a per-call
    #: argument, because the rule is explicit the benefit holds whether or
    #: not the attacker attacks him again -- it must survive from the
    #: successful Block until the blocker and that attacker next share a
    #: Segment, which can be more than one `run_segment` call away.
    #: `run_segment` reads this (when no explicit `acts_first=` is passed;
    #: see that method's docstring for how the two interact), forwards it
    #: into `resolve_acting_order`, and returns a NEW `Encounter` whose
    #: `acts_first` has been run through `consume_block_priority` so a
    #: priority spent this Segment is gone from the result. Defaults to an
    #: empty mapping -- this is a public shape kirby-api constructs
    #: directly, and a required field here would break every existing
    #: caller.
    #:
    #: NO LONGER THE CARRIER, and that is the point. A field on the
    #: Encounter is invisible to a consumer that persists the rows and
    #: rebuilds the Encounter from a session's own timeline between steps,
    #: so the blocker won his Block in the live fight and lost his
    #: priority in the replayed one. The priority a BLOCK earns now rides
    #: on `Timeline.block_priority`, gained by `BlockPriorityGained` and
    #: spent by `ActingOrderResolved` (see `session/apply.py`), and
    #: `run_segment` reads that. This field remains as an EXPLICIT
    #: override a caller may set by hand -- it is merged ON TOP of the
    #: folded value, so a hand-set entry still wins.
    acts_first: "Mapping[str, str]" = field(default_factory=dict)

    def carried_block_priority(self) -> dict[str, str]:
        """The Block "acts first" priority this fight is carrying (6E2
        p.60), folded off the sessions' own logs, with any hand-set
        `self.acts_first` merged on top.

        One reading, so a fight that ran and a fight rebuilt from its rows
        resolve the same Segment the same way.
        """
        carried: dict[str, str] = {}
        for session in self.sessions:
            carried.update(session.timeline.block_priority)
        carried.update(self.acts_first)
        return carried

    def record_block_priority(self, priority: "Mapping[str, str]") -> "Encounter":
        """Merge a just-recorded Block's "acts first" entry into
        `self.acts_first`.

        This is THE missing link `actions/reactive/block.py`'s
        `Block.acts_first_priority` docstring described: that pure
        function and `resolve_block_in_session` (`actions/recording.py`)
        already compute a Block's 6E2 p.60 priority as a
        `{blocker_id: attacker_id}` mapping, and `run_segment`/
        `consume_block_priority` already know how to spend an entry out
        of `self.acts_first` -- nothing previously carried a value from
        the first pair to the second. `resolve_block_in_session` returns
        `{}` on a failed Block and a one-entry mapping on a successful
        one; either is safe to pass here unconditionally.

        6E2 p.60, "ACTING FIRST": the priority is additive carried state,
        not a per-call argument -- it holds whether or not the attacker
        attacks him again, so it must survive across Segments the
        blocker and that attacker do not share, until they do. So this
        MERGES `priority` on top of `self.acts_first` (new entries win on
        a repeated blocker_id) rather than replacing it outright -- unlike
        `run_segment(acts_first=...)`'s explicit-argument-overrides
        semantics (see that method's docstring), which is a deliberate,
        different contract for a different caller: `run_segment` is told
        "here is the priority state to use for this one call", while this
        method is told "here is one more Block that just resolved -- add
        it to what's already carried."

        Returns a NEW `Encounter` (this dataclass is frozen); `self` is
        never mutated. `priority` is read-only here and is never mutated
        either -- the returned Encounter's `acts_first` is a fresh dict.
        """
        return replace(self, acts_first={**self.acts_first, **priority})
    # NOTE (2026-09-17): `resolve_block_in_session` now also emits a
    # `BlockPriorityGained`, so a caller that resolves a Block through it
    # does NOT have to call this for the priority to be carried --- the
    # log carries it. This stays for a caller setting a priority by hand.

    def _resolve_template(self, campaign: "Campaign | None") -> "CombatTemplate":
        """Resolve the CombatTemplate this Encounter should use right now.

        Shared by `advance_segment`, `acting_order`, and `run_segment`:
        when `campaign` is given, the template is resolved via
        `campaign.resolve_template` (encounter-level override, else the
        campaign's). Otherwise it is `self.template`, or, without one, the
        template its fights were created with --- every `CombatSession`
        states one --- when they all agree. Fights that disagree, an
        Encounter template that contradicts a fight's, or nothing to read
        at all, RAISE.

        It used to fall back to `DEFAULT_TEMPLATE` (Superheroic) whatever
        the fights inside were created with, so a heroic sweep whose
        Encounter named no template charged no END (2026-10-29): the fight
        said one thing and the Encounter quietly another.
        """
        if campaign is not None:
            from kirby_combat.campaign import resolve_template

            return resolve_template(campaign, self)
        theirs = {id(s.template): s.template for s in self.sessions}
        if self.template is not None:
            if any(t != self.template for t in theirs.values()):
                raise ValueError(
                    f"Encounter {self.id!r} runs under {self.template.name!r} "
                    "but holds a fight created under another template")
            return self.template
        distinct = {t for t in theirs.values()}
        if len(distinct) == 1:
            return next(iter(distinct))
        if len(distinct) > 1:
            raise ValueError(
                f"Encounter {self.id!r} holds fights under different templates "
                f"({', '.join(sorted(t.name for t in distinct))}): pass "
                "Encounter(template=...) or campaign=")
        raise ValueError(
            f"Encounter {self.id!r} has no template, no fights and no campaign: "
            "pass Encounter(template=...) or campaign=")

    def advance_segment(self, *, roller,
                        campaign: "Campaign | None" = None) -> "Encounter":
        """Return a new Encounter one Segment later.

        ``roller`` is the fight's dice, required (fix round 1, review I2):
        the wrap rolls 6E2 p.115's optional wound Bleeding with it, and a
        bleed that is owed with no dice refuses by name rather than being
        skipped. None is accepted when nothing on this advance rolls.

        6E2 p.18: a Turn is 12 Segments, so advancing past Segment 12
        wraps to Segment 1 of the next Turn.

        6E2 p.131, "POST-SEGMENT 12 RECOVERY": leaving Segment 12 (i.e.
        this wrap) additionally gives every combatant in every session a
        free Recovery -- see `_apply_post_12_recovery`. It fires ONLY on
        this branch; a plain within-Turn advance (the `else` below) does
        not touch anyone's STUN/END.

        Template resolution for that Recovery mirrors `acting_order`/
        `run_segment` above: `campaign`, when given, resolves the
        Encounter's template via `resolve_template(campaign, self)`
        (campaign -> encounter override); otherwise `self.template`, and
        neither raises. The CAMPAIGN/ENCOUNTER-resolved template is
        used deliberately, NOT any per-`CombatSession`'s own `template`
        field -- the campaign->encounter hierarchy exists so the campaign
        owns the rules, and a scene-wide Post-Segment 12 Recovery is an
        Encounter-level event, not a per-fight one. (`compute_recovery`
        currently ignores its `template` argument entirely -- see its
        docstring -- so this choice is not yet observable in any output;
        it is here so a future house-rule hook has an unambiguous,
        deliberately-chosen source to read from, rather than an accident
        of whichever template happened to be passed.)

        Every call also appends one ``SegmentAdvanced`` (`session/
        events.py:60`) onto EACH session's own log via
        `_record_segment_advanced`, carrying `from_segment`/`to_segment`/
        `to_turn` -- so a replayer can finally answer "has a Segment
        elapsed?" from the log alone, which it could not before this
        (`apply_event` already handled `SegmentAdvanced`,
        `session/apply.py:36-43`; nothing ever emitted one).

        ORDERING (deliberate, pinned by
        `tests/test_encounter.py::
        test_segment_advanced_is_recorded_after_post_12_recovery`): on the
        Segment-12 wrap, `RecoveryTaken` is logged BEFORE
        `SegmentAdvanced`. 6E2 p.131 names the free Recovery "POST-Segment
        12 Recovery" -- it is a consequence of Segment 12 finishing, so it
        belongs to the Segment that is ENDING (12), not the Segment 1 that
        is about to begin. Logging it first keeps a replayer's "what
        Segment was this combatant on when they recovered" answer at 12.
        """
        if self.segment >= SEGMENTS_PER_TURN:
            # Nobody to Recover in an Encounter with no fights, so no rules
            # to ask for: the template is resolved only when it is used.
            template = self._resolve_template(campaign) if self.sessions else None
            to_turn = self.turn + 1

            # ORDERING: Recovery, then the Adjustment fade, then the
            # SegmentAdvanced that closes the Turn. Both belong to the Turn
            # that is ENDING -- 6E1 p.133's fade is "per Turn", and logging
            # them before the advance keeps a replayer's "what Turn did this
            # happen in" answer on the Turn they happened in, exactly as the
            # RecoveryTaken ordering note above requires.
            new_sessions = [
                _record_segment_advanced(
                    _tick_flash(_tick_presence(
                        _apply_adjustment_fade(
                            # 6E2 p.109's bleeding to death goes here, on
                            # the same end-of-Segment-12 hook the free
                            # Recovery uses and AFTER it: the Recovery is
                            # STUN and END, the bleed is BODY, and a dying
                            # man getting his wind back does not stop him
                            # bleeding. Ordering matters only for the log,
                            # and both belong to the Turn that is ending.
                            # p.115's wound Bleeding belongs to Segment 1
                            # of the Turn now beginning, so it goes
                            # OUTSIDE p.109's end-of-Segment-12 bleed-out
                            # -- last in, first out: recovery and
                            # bleed-out close the old Turn, the wound roll
                            # opens the new one.
                            _apply_wound_bleeding(
                                _apply_bleeding(
                                    _apply_post_12_recovery(session, template),
                                ),
                                template,
                                roller,
                            ),
                        ),
                    )),
                    from_segment=self.segment, to_segment=1, to_turn=to_turn,
                )
                for session in self.sessions
            ]
            return replace(
                self, turn=to_turn, segment=1, sessions=new_sessions,
            )
        new_sessions = [
            _record_segment_advanced(
                _tick_flash(_tick_presence(session)),
                from_segment=self.segment, to_segment=self.segment + 1,
                to_turn=self.turn,
            )
            for session in self.sessions
        ]
        return replace(self, segment=self.segment + 1, sessions=new_sessions)

    def acting_order(
        self,
        combatants: Iterable["StatBlockCombatant"],
        *,
        campaign: "Campaign | None" = None,
        roller: Callable[[], int | list[int] | tuple[int, ...]] | None = None,
    ) -> list["ActingSlot"]:
        """Build the acting order for ``self.segment``, honoring the
        resolved CombatTemplate's ``tie_rule`` (6E2 p.21).

        This is the wiring `CombatTemplate.tie_rule` never had: it plumbs
        the resolved template's tie-breaking rule into
        `build_acting_order_for_segment`, which otherwise falls back to
        its own `TieRule.INT_THEN_PRE` default.

        Template resolution: when ``campaign`` is given, the template is
        resolved via `campaign.resolve_template` (encounter-level
        override, else the campaign's default -- see that function's
        docstring). When no ``campaign`` is given, ``self.template`` is
        used; with neither it raises
        (`TieRule.DEX_ROLL`, 6E2 p.21's default rule). This fallback lets
        an Encounter resolve acting order standalone -- a fight can exist
        before the Campaign/World hierarchy above it is populated, and
        requiring a Campaign here would make Encounter unusable on its
        own.

        `TieRule.DEX_ROLL` (6E2 p.21's default: a contested DEX Roll)
        requires a ``roller`` -- `build_acting_order_for_segment` raises
        `ValueError` if the resolved tie_rule needs one and none is
        supplied. Callers whose template resolves to `DEX_ROLL` (both
        RAW templates do) must pass a roller;
        this method does not silently substitute a rule that needs none.
        """
        template = self._resolve_template(campaign)

        return build_acting_order_for_segment(
            combatants, self.segment, tie_rule=template.tie_rule, roller=roller,
        )

    def run_segment(
        self,
        *,
        campaign: "Campaign | None" = None,
        intents: dict[str, "ActionIntent"] | None = None,
        roller: Callable[[], int | list[int] | tuple[int, ...]] | None = None,
        acts_first: "Mapping[str, str] | None" = None,
    ) -> "Encounter":
        """Resolve the acting order for ``self.segment``, scene-wide, and
        write it onto every session's timeline.

        This is the "whoever" `session/apply.py`'s Lightning Reflexes Phase
        restriction and `actions/reactive/block.py` have both been waiting
        on: nothing else in this codebase writes a resolved order onto
        `Timeline.acting_order`, which is why both of those guards have
        stood as documented no-ops.

        6E2 p.18, "SEGMENT": in a Segment, the men who have a Phase act in DEX
        order -- counting DEX among the characters PRESENT, not
        characters-in-your-fight. So the order below is built ONCE across
        every combatant in every one of `self.sessions`, exactly like
        `acting_order` builds one order for whatever combatants it is
        handed -- an Encounter holding two sessions produces one
        interleaved order, not two independent ones.

        The resulting scene-wide order is kept whole on
        `self.scene_acting_order` (so the ordering itself is never lost),
        while each session's own `Timeline.acting_order` receives only the
        slots for that session's own combatants -- a session's timeline
        describes that fight, not the whole scene.

        Does NOT advance the clock: this resolves the order for the
        CURRENT `self.segment`. Advancing to the next Segment/Turn is
        `advance_segment`'s job (6E2 p.18's Segment-12 wrap); composing the
        two is later work.

        `current_slot_index` finally becomes meaningful once an order
        exists to index into -- both the returned Encounter's and every
        returned session's `Timeline.current_slot_index` are reset to 0,
        since a freshly-built order has nothing yet marked as acted.

        Template resolution and the `roller`/`DEX_ROLL` requirement are
        identical to `acting_order` (see that method's docstring) -- this
        method resolves the template once, the same way, before building
        the provisional order.

        Block "acts first" priority (6E2 p.60, "ACTING FIRST"): when the
        caller passes `acts_first=`, that mapping is used for this call
        and `self.acts_first` is IGNORED -- an explicit argument OVERRIDES
        the carried field rather than merging with it. This mirrors how
        `campaign=`/`self.template` already work above (an explicit
        argument wins outright, no merge with instance state), and it
        keeps the semantics simple: a caller who passes `acts_first=`
        explicitly is asserting "this is the priority state for this
        call", not "add these on top of whatever the Encounter already
        carries" -- the two mappings could otherwise disagree about the
        same blocker_id with no defined precedence. A caller who wants to
        both use and update the carried state should read `self.acts_first`
        (merging in a new `Block.acts_first_priority` entry themselves if
        one was just recorded) and pass the merged result in; leaving
        `acts_first=None` (the default) uses `self.acts_first` as-is. Either
        way, whichever mapping was actually used is run through
        `consume_block_priority` below and becomes the returned
        Encounter's `acts_first` -- a priority spent this Segment (both
        the blocker and the named attacker had a Phase in `self.segment`)
        does not survive into the result; one that could not yet be spent
        (one or both had no Phase this Segment) is carried forward
        untouched.
        """
        template = self._resolve_template(campaign)

        intents = intents or {}

        # Scene-wide: every combatant from every session, not partitioned
        # by fight (6E2 p.18 -- see docstring above). `owner_of` remembers
        # which session each combatant_id came from so the resolved order
        # can be sliced back apart below.
        all_combatants: list["StatBlockCombatant"] = []
        owner_of: dict[str, int] = {}
        for session_index, session in enumerate(self.sessions):
            for combatant in session.combatants.values():
                all_combatants.append(combatant)
                owner_of[combatant.id] = session_index

        # THE LOG IS THE CARRIER. `self.acts_first` is merged on top by
        # `carried_block_priority` for a caller that set one by hand; the
        # priority a real Block earned comes off
        # `Timeline.block_priority`, which `apply_event` folds, so a
        # rehydrated fight carries it too.
        acts_first_used = (
            acts_first if acts_first is not None
            else self.carried_block_priority()
        )

        # A THROWER ACTS FIRST in the Segment both men's next Phases share
        # (6E2 p.84; `throw_effects`). Folded off the Throw rows for THIS
        # Segment only, and merged into the order without being carried:
        # the book's rule is about those two next Phases, so a priority
        # that does not fall in this Segment lapses rather than waits.
        from kirby_combat.throw_effects import thrower_first_in

        throws: dict[str, str] = {}
        for session in self.sessions:
            throws.update(thrower_first_in(session, self.turn, self.segment))

        provisional = build_provisional_order_for_segment(all_combatants, self.segment)
        resolved = resolve_acting_order(
            provisional, intents, tie_rule=template.tie_rule, roller=roller,
            acts_first={**acts_first_used, **throws},
        )
        remaining_acts_first = consume_block_priority(
            acts_first_used, all_combatants, self.segment,
        )

        new_sessions = []
        for session_index, session in enumerate(self.sessions):
            # `replace(slot)` copies each slot rather than reusing the
            # same `ActingSlot` instance kept whole on `scene_acting_order`
            # below: `ActingSlot` is an unfrozen dataclass with a mutable
            # `has_acted` field, so without this copy, a future caller
            # doing `session.timeline.acting_order[0].has_acted = True`
            # (the natural cursor operation) would silently mutate
            # `self.scene_acting_order` too, since both lists would be
            # holding the very same object. Nothing mutates slots today,
            # so this was latent, not live -- but it is the same shape as
            # shared-mutable Criticals shipped on preceding branches, so
            # it is closed here rather than left to bite a later caller.
            own_slots = [
                replace(slot) for slot in resolved
                if owner_of[slot.combatant_id] == session_index
            ]
            # Bring the session's own Timeline.segment/turn into step
            # with the Encounter's -- session/apply.py's Lightning
            # Reflexes guard matches a resolved ActingSlot against
            # `session.timeline.segment`, and `CombatSession.create()`
            # hardcodes `Timeline(turn=1, segment=12, ...)` (6E2 p.20's
            # combat-start default). Writing `acting_order` alone left
            # that guard comparing every slot's REAL segment against a
            # frozen 12: it only ever matched when `self.segment` also
            # happened to be 12 (which is why the guard's own driver test
            # passed at Encounter's default segment and nowhere else --
            # see `tests/session/test_apply.py::
            # test_lightning_reflexes_restriction_fires_at_a_non_segment_
            # 12_phase`, the regression test for exactly this). The
            # Encounter is the authoritative clock for the order it just
            # built, so a session's timeline must not be able to disagree
            # with it.
            # THE ORDER GOES IN THE RECORD, and it goes in HERE, because
            # this is the one place in the engine that resolves one. The
            # event carries the decision (who acts, in what order, in
            # which Segment of which Turn); `apply_event` is what writes
            # it onto the timeline, including the Segment/Turn this
            # Encounter is authoritative for -- so a session rebuilt by
            # replaying its log stands exactly where this one does.
            # Without it, a consumer that persists only the log (which is
            # the whole premise of an append-only record) could rehydrate
            # a fight and find nobody able to act.
            session = apply_event(session, ActingOrderResolved(
                id=str(uuid.uuid4()),
                session_id=session.id,
                sequence=len(session.event_log) + 1,
                timestamp=datetime.now(timezone.utc),
                author=make_author_engine(),
                order=[slot.combatant_id for slot in own_slots],
                segment=self.segment,
                turn=self.turn,
                # The declared intents that produced this order, carried
                # with it. They are not derivable from the ids: whether a
                # man elected Lightning Reflexes for the Action he named
                # (6E1 p.116(c)) decides what he may declare in the Phase
                # that follows, and that rule is enforced off the slot.
                intents={
                    slot.combatant_id: slot.intent for slot in own_slots
                    if slot.intent is not None
                },
            ))
            # AND NOTHING IS WRITTEN OVER IT. `apply_event` is the only
            # writer of the timeline here: the slots it rebuilds from this
            # event are the same combatants, in the same order, with the
            # same derived stats (one `slot_for`) and the same intents, so
            # laying the resolved list back on top would be a second copy
            # of a thing that already agrees -- and the moment it stopped
            # agreeing, the fight that runs and the fight replayed would
            # differ with nothing to say so.
            new_sessions.append(session)

        return replace(
            self,
            sessions=new_sessions,
            scene_acting_order=resolved,
            current_slot_index=0,
            acts_first=remaining_acts_first,
        )
