"""apply_event — total dispatcher from (session, event) to new session."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone

from kirby_combat.session.combat_session import CombatSession, SessionStatus
from kirby_combat.session.events import (
    ActingOrderResolved, ActionDeclared, BleedingSuffered,
    BlockPriorityGained, CombatEvent, MovementResolved, PhaseSpent,
    RecoveryTaken, SegmentAdvanced, StatusEffectsChanged, VitalsChanged,
)
from kirby_combat.session.timeline import AbortWindow, restore_acting_order
from kirby_combat.talents.lightning_reflexes import restriction_for_slot


def apply_event(session: CombatSession, event: CombatEvent) -> CombatSession:
    """Apply one event, returning the new session state.

    Raises ValueError if event.sequence is not the next expected sequence.
    Raises TypeError on unknown event kinds.
    """
    expected = len(session.event_log) + 1
    if getattr(event, "sequence", None) != expected:
        raise ValueError(
            f"event sequence mismatch: expected {expected}, got {getattr(event, 'sequence', None)}"
        )

    new_log = [*session.event_log, event]
    now = datetime.now(timezone.utc)

    kind = getattr(event, "kind", None)

    if kind in ("ChargeSpent", "ActionResolved", "ClipChanged", "ClipsMoved"):
        # A shot past the rounds loaded in a clip gun, a reload of a clip
        # he does not carry or that does not fit, or a clip moved from where
        # it is not, is refused as it is applied
        # (`ammunition.check_clip_use`), so a replay refuses it too.
        # A fight with no clips issued reads only its start window here.
        from kirby_combat.ammunition import check_clip_use

        check_clip_use(session, event)

    if kind == "SessionStarted":
        return replace(session, event_log=new_log, status=SessionStatus.ACTIVE, updated_at=now)

    if kind == "StructureBroughtDown":
        # The board after a construct came down (`collapse.fold_brought_down`).
        from kirby_combat.collapse import fold_brought_down
        return replace(fold_brought_down(session, event),
                       event_log=new_log, updated_at=now)

    if kind in ("FightTermsStated", "EndProposed", "EndDeclined", "SessionEnded"):
        _check_ending_event(session, event)
        if kind == "SessionEnded":
            return replace(session, event_log=new_log, status=SessionStatus.ENDED, updated_at=now)
        if kind == "FightTermsStated":
            # Every man's attacks are read under the GM's ruling on doubling
            # (6E2 p.99; `HeroCombatant.attacks`).
            from kirby_cost.engine.damage import Doubling

            ruling = Doubling(event.doubling)
            return replace(
                session, event_log=new_log, updated_at=now,
                # A stat block is its own state (`StatBlockCombatant.state`).
                combatants={cid: (replace(c, doubling=ruling) if c.state is c
                                  else replace(c, state=replace(c.state, doubling=ruling)))
                            for cid, c in session.combatants.items()})
        return replace(session, event_log=new_log, updated_at=now)

    if kind == "SegmentAdvanced":
        assert isinstance(event, SegmentAdvanced)
        # The resolved acting order describes ONE Segment -- every ActingSlot
        # carries the `segment` it was built for -- so leaving the Segment
        # invalidates it. Clearing it here, rather than in
        # `Encounter.advance_segment`, keeps any consumer that applies this
        # event coherent, including one replaying a log.
        #
        # This is timeline bookkeeping, not a combatant stat mutation: it
        # does not put this dispatcher in the business the comment further
        # down rules out. The `has_acted` flags are the sharp edge -- a
        # surviving order would carry them into the next Segment and skip a
        # combatant who had only acted in the previous one.
        #
        # An Abort whose bonus Phase is now behind the clock is over (6E2
        # p.22). The usual close is his spending that Phase (`PhaseSpent`
        # below); this one is for a consumer that moves the clock without
        # spending slots, so the Dodge cannot outlive the Segment the book
        # ends it in.
        clock = (event.to_turn, event.to_segment)
        new_timeline = replace(
            session.timeline,
            segment=event.to_segment,
            turn=event.to_turn,
            acting_order=[],
            current_slot_index=0,
            aborts={
                combatant_id: window
                for combatant_id, window in session.timeline.aborts.items()
                if window.bonus_until >= clock
            },
        )
        return replace(session, event_log=new_log, timeline=new_timeline, updated_at=now)

    if kind == "ActingOrderResolved":
        assert isinstance(event, ActingOrderResolved)
        # THE LOOP'S DECISION, APPLIED. Whoever resolved the order emitted
        # this; applying it is what puts the order on the timeline, so a
        # session rebuilt by replaying its log stands in the same Segment
        # with the same people waiting to act as the session that ran.
        #
        # The clock moves with it: the order describes ONE Segment (every
        # slot carries the Segment it was built for) and the Lightning
        # Reflexes guard below matches a slot against
        # `timeline.segment`, so an order arriving without its Segment
        # would be an order nothing could match.
        new_timeline = replace(
            session.timeline,
            segment=event.segment,
            turn=event.turn,
            acting_order=restore_acting_order(
                session.combatants, event.order, event.segment,
                event.intents),
            current_slot_index=0,
            # AND THE BLOCK PRIORITY IS SPENT HERE. 6E2 p.58 gives the
            # successful blocker priority in the next Phase both of them act in,
            # so an order containing both men IS the spend ---
            # applied AFTER the order was built from it, which is the
            # order `Encounter.run_segment` does these in. No second event
            # for the spend: it would be a second statement of one rule,
            # and the rule is already written down here.
            block_priority={
                blocker: attacker
                for blocker, attacker
                in session.timeline.block_priority.items()
                if not (blocker in set(event.order)
                        and attacker in set(event.order))
            },
        )
        return replace(session, event_log=new_log, timeline=new_timeline, updated_at=now)

    if kind == "PresenceYielded":
        # 6E2 p.137: the impressed man pauses long enough that the attacker may
        # act before him that Phase. His first unspent slot
        # goes to just behind the attacker's first unspent slot; nobody
        # else's place changes. A yield that no longer fits (the attacker
        # has no later unspent slot) changes no order --- the loop only
        # emits one that fits, and a replay must not invent a different one.
        order = list(session.timeline.acting_order)
        mine = next((i for i, slot in enumerate(order)
                     if not slot.has_acted
                     and slot.combatant_id == event.target_id), None)
        theirs = next((i for i, slot in enumerate(order)
                       if mine is not None and i > mine and not slot.has_acted
                       and slot.combatant_id == event.attacker_id), None)
        if mine is not None and theirs is not None:
            slot = order.pop(mine)
            order.insert(theirs, slot)   # `theirs` shifted down by the pop
        new_timeline = replace(session.timeline, acting_order=order)
        return replace(session, event_log=new_log, timeline=new_timeline, updated_at=now)

    if kind == "PhaseSpent":
        assert isinstance(event, PhaseSpent)
        # The FIRST unspent slot for this combatant, which is exactly what
        # the loop's own marking does -- a combatant with two Phases in
        # one Segment (SPD changes mid-Turn, 6E2 p.17) spends them in
        # order, and a spend event is not addressed to a particular one.
        #
        # A new slot rather than a flag flipped in place: this dispatcher
        # returns a new session, and a slot mutated here would also be
        # spent in the session the caller still holds.
        new_order = list(session.timeline.acting_order)
        for index, slot in enumerate(new_order):
            if slot.combatant_id == event.combatant_id and not slot.has_acted:
                new_order[index] = replace(slot, has_acted=True)
                break
        else:
            # Nothing to spend. Silence here would be the same failure as
            # an order naming a stranger: the replay carries on, one Phase
            # richer than the fight that ran, and nothing says so.
            raise ValueError(
                f"{event.combatant_id!r} has no unspent slot in Segment "
                f"{session.timeline.segment} to spend (order: "
                f"{[(s.combatant_id, s.has_acted) for s in new_order]})"
            )
        # Spending the Phase an Abort's bonus runs to ends it (6E2 p.22,
        # Until the Phase after his next one): the Dodge guards him up to
        # his DEX in that Segment and no further.
        new_aborts = dict(session.timeline.aborts)
        window = new_aborts.get(event.combatant_id)
        if window is not None and window.bonus_until == (event.turn, event.segment):
            del new_aborts[event.combatant_id]
        new_timeline = replace(
            session.timeline, acting_order=new_order, aborts=new_aborts)
        return replace(session, event_log=new_log, timeline=new_timeline, updated_at=now)

    if kind == "VitalsChanged":
        assert isinstance(event, VitalsChanged)
        return _fold_vitals(
            session, new_log, now, event.combatant_id,
            stun=event.stun, body=event.body, end=event.end,
        )

    if kind == "IdentityChanged":
        return _fold_identity(session, new_log, now, event)

    if kind == "MinorFoeKilled":
        # 6E2 p.119-120: a minor NPC dead by rule. On his state, because
        # `is_down` reads a combatant and not the log.
        dead = session.combatants[event.combatant_id]
        killed = replace(dead, state=replace(dead.state, dead_by_minor_rule=True))
        return replace(session, event_log=new_log, updated_at=now,
                       combatants={**session.combatants, event.combatant_id: killed})

    if kind == "RecoveryTaken":
        assert isinstance(event, RecoveryTaken)
        # 6E2 p.129's Recovery and its free Post-Segment 12 Recovery,
        # both of them. The event has carried the two numbers in typed
        # fields since it was written and the STUN and END were put back
        # on the combatant BESIDE it, by `Encounter.advance_segment` and
        # by the `recover` resolver -- so a replayed fight never got its
        # wind back. Signs are the event's own: a Recovery GIVES.
        return _fold_vitals(
            session, new_log, now, event.combatant_id,
            stun=event.stun_recovered, end=event.end_recovered,
        )

    if kind == "BleedingSuffered":
        assert isinstance(event, BleedingSuffered)
        # 6E2 p.107 (bleeding to death) and p.113 (the optional wound
        # Bleeding), which is why the event says which rule fired. Both
        # fields are stated as LOSSES, so the fold negates them; the
        # event stays readable as "he lost 1 BODY" rather than "-1".
        return _fold_vitals(
            session, new_log, now, event.combatant_id,
            body=-event.body_lost, stun=-event.stun_lost,
        )

    if kind == "BlockPriorityGained":
        assert isinstance(event, BlockPriorityGained)
        # 6E2 p.58. Onto the timeline, so a fight rebuilt from its rows
        # carries the advantage the fight that ran earned --- see the
        # event's own docstring for the divergence this closes.
        new_timeline = replace(
            session.timeline,
            block_priority={
                **session.timeline.block_priority,
                event.blocker_id: event.attacker_id,
            },
        )
        return replace(session, event_log=new_log, timeline=new_timeline, updated_at=now)

    if kind == "MovementResolved":
        assert isinstance(event, MovementResolved)
        return _fold_position(session, new_log, now, event)

    if kind in ("AdjustmentApplied", "AdjustmentFaded"):
        # A running effect folded forward (`session/effects.py`), AND
        # projected onto the target's state so that every reader of the stat
        # reads it: see `adjustments.project_onto`. The projection is
        # rebuilt from the log, never accumulated here.
        from kirby_combat.adjustments import project_onto

        return project_onto(
            replace(session, event_log=new_log, updated_at=now), event.target_id)

    if kind == "SlotsAllocated":
        # A Multipower split (6E1 p.402-404) folded onto the combatant: the
        # framework's entry is replaced whole, other frameworks untouched.
        combatant = session.combatants.get(event.combatant_id)
        if combatant is None:
            raise ValueError(
                f"SlotsAllocated for {event.combatant_id!r} in session "
                f"{session.id!r}, which has no such combatant")
        state = replace(combatant.state, slot_points={
            **combatant.state.slot_points,
            event.framework_id: dict(event.slot_points)})
        return replace(
            session, event_log=new_log, updated_at=now,
            combatants={**session.combatants,
                        event.combatant_id: replace(combatant, state=state)})

    if kind in ("PowerDispelled", "PowerRestarted"):
        # The dispelled set is folded into the combatant's build, so every
        # reader of his powers reads it (`actions/dispel.py`).
        from kirby_combat.actions.dispel import fold_dispel

        who = event.target_id if kind == "PowerDispelled" else event.combatant_id
        return fold_dispel(replace(session, event_log=new_log, updated_at=now), who)

    if kind == "WeaponMoved":
        # Out of his hand is off for him, for every reader: the same fold a
        # Dispel takes (`kirby_combat.weapons`). In a MONEY fight a money
        # weapon in another man's hand is his (6E2 p.198, `held_gear`), so
        # the man it went to and the man it left are refolded too; in a
        # POINTS fight their folds add nothing (6E1 p.380 ruling).
        from kirby_combat.actions.dispel import fold_dispel
        from kirby_combat.weapons import InHand, locations

        was = locations(session).get((event.owner_id, event.weapon_id),
                                     InHand(event.owner_id))
        refold = [event.owner_id]
        for who in (event.holder_id,
                    was.holder_id if isinstance(was, InHand) else ""):
            if who and who not in refold:
                refold.append(who)
        session = replace(session, event_log=new_log, updated_at=now)
        for who in refold:
            session = fold_dispel(session, who)
        return session

    if kind == "BarrierRaised":
        return _fold_barrier(session, new_log, now, event)

    if kind == "DarknessPlaced":
        return _fold_darkness(session, new_log, now, event)

    if kind == "DarknessEnded":
        return _fold_darkness_ended(session, new_log, now, event)

    if kind == "ChargeSpent":
        # Counted where Charges are counted (`charges.spent_charges`), from
        # the log; nothing on the snapshot holds a Charge count.
        return replace(session, event_log=new_log, updated_at=now)

    if kind == "GripsStated":
        # Read from the log (`grips.grip_of`): grips his weapons can have.
        from kirby_combat.grips import GripsWrong, check_grips

        _check_start_statement(session, event, what="grips", wrong=GripsWrong)
        check_grips(session.combatants[event.combatant_id], event.grips)
        # A weapon stated holstered is off his sheet from the start.
        from kirby_combat.actions.dispel import fold_dispel

        return fold_dispel(replace(session, event_log=new_log, updated_at=now),
                           event.combatant_id)

    if kind == "WeaponGroupsStated":
        # Read from the log (`weapon_groups.group_of`): in a MONEY fight, and
        # only his money weapons, each with a group HD defines.
        from kirby_combat.weapon_groups import WeaponGroupWrong, check_statement

        _check_start_statement(session, event, what="weapon groups",
                               wrong=WeaponGroupWrong)
        check_statement(session, event.combatant_id, event.groups)
        return replace(session, event_log=new_log, updated_at=now)

    if kind == "DeadlyBlowStated":
        from kirby_combat.talents.dc_talents import check_statement
        check_statement(session, event)
        return replace(session, event_log=new_log, updated_at=now)

    if kind == "CalibresStated":
        # Read from the log (`ammunition.calibre_of`): only in a fight that
        # tracks real objects, only his real-object weapons with Charges.
        from kirby_combat.ammunition import CalibreWrong, check_statement

        _check_start_statement(session, event, what="calibres", wrong=CalibreWrong)
        check_statement(session, event.combatant_id, event.calibres)
        return replace(session, event_log=new_log, updated_at=now)

    if kind in ("ClipsIssued", "ClipsCarried", "ClipsPlaced"):
        # Read from the log (`ammunition.clips`): in the start window, in a
        # fight that tracks real objects, calibres the fight takes.
        from kirby_combat.ammunition import check_clip_event

        check_clip_event(session, event)
        return replace(session, event_log=new_log, updated_at=now)

    if kind == "ArmorCoverageStated":
        # Read from the log (`armor_coverage.covered`): in a MONEY fight, the
        # rolled money defenses of his that need it, each with locations the
        # table names (6E2 p.109).
        from kirby_combat.armor_coverage import ArmorCoverageWrong, check_statement

        _check_start_statement(session, event, what="armor coverage",
                               wrong=ArmorCoverageWrong)
        check_statement(session, event.combatant_id, event.coverage)
        return replace(session, event_log=new_log, updated_at=now)

    if kind == "GripChanged":
        # Drawn or holstered (`kirby_combat.holster`): refold his sheet.
        from kirby_combat.actions.dispel import fold_dispel
        from kirby_combat.grips import HANDS, GripsWrong

        if event.hands not in HANDS:
            raise GripsWrong(f"GripChanged: hands {event.hands!r} is not one of {HANDS}")
        return fold_dispel(replace(session, event_log=new_log, updated_at=now),
                           event.combatant_id)

    if kind == "ClipsMoved":
        # Folded by `ammunition.clips` (checked above); nothing on the
        # snapshot holds a clip.
        return replace(session, event_log=new_log, updated_at=now)

    if kind == "ClipChanged":
        # Counted where Charges are (`charges.spent_charges`), from the log;
        # one naming a clip is folded by `ammunition.clips` (checked above).
        return replace(session, event_log=new_log, updated_at=now)

    if kind in ("Braced", "BraceLost"):
        # Folded off the log by `actions.brace.braced` (6E2 p.60). A fighter
        # in the fight; a loss names a cause the brace module knows.
        from kirby_combat.actions.brace import LOST_CAUSES

        if event.combatant_id not in session.combatants:
            raise KeyError(f"{kind} for {event.combatant_id!r}: no such combatant")
        if kind == "BraceLost" and event.cause not in LOST_CAUSES:
            raise ValueError(f"BraceLost cause {event.cause!r} is not one of "
                             f"{LOST_CAUSES}")
        return replace(session, event_log=new_log, updated_at=now)

    if kind == "RulingsStated":
        # Read from the log (`rulings.rulings_for`); nothing on the snapshot
        # holds a ruling. Once per fighter, only a fighter in the fight, and
        # only BEFORE THE FIGHT HAS DONE ANYTHING: the window is the start
        # of the log, `SessionStarted`, `RulingsStated` and `FightTermsStated` rows only.
        # The first row of any other kind closes it --- in practice an
        # opening split's `ActionDeclared` or `SlotsAllocated` before
        # Segment 12, else the first `ActingOrderResolved` /
        # `SegmentAdvanced` --- so no menu changes mid-fight (spec §7a: an
        # edit applies from the next fight). Enforced here so a replay
        # refuses what the live fight would.
        late = next((e for e in session.event_log
                     if getattr(e, "kind", None) not in _START_WINDOW), None)
        if late is not None:
            raise ValueError(
                f"RulingsStated for {event.combatant_id!r} in session "
                f"{session.id!r} after a {late.kind} row (sequence "
                f"{late.sequence}): rulings are fixed when the fight starts, "
                "stated after SessionStarted and before anything else")
        if event.combatant_id not in session.combatants:
            raise KeyError(
                f"RulingsStated for {event.combatant_id!r} in session "
                f"{session.id!r}: no such combatant")
        if any(getattr(e, "kind", None) == "RulingsStated"
               and e.combatant_id == event.combatant_id
               for e in session.event_log):
            raise ValueError(
                f"RulingsStated for {event.combatant_id!r} in session "
                f"{session.id!r}: his rulings are already stated; they are "
                "fixed when the fight starts")
        return replace(session, event_log=new_log, updated_at=now)

    if kind == "StatusEffectsChanged":
        assert isinstance(event, StatusEffectsChanged)
        return _fold_statuses(session, new_log, now, event)

    if kind == "ActionDeclared":
        assert isinstance(event, ActionDeclared)
        _enforce_lightning_reflexes_phase_restriction(session, event)
        return replace(session, event_log=new_log, updated_at=now)

    # Declaration events don't mutate snapshot.
    if kind in {"HeldActionDeclared"}:
        return replace(session, event_log=new_log, updated_at=now)

    if kind == "AbortDeclared":
        from kirby_combat.session.events import AbortDeclared as _AD
        assert isinstance(event, _AD)
        # One window per man: a second Abort replaces the first, which is
        # 6E2 p.22, or until he Aborts to something else.
        new_aborts = dict(session.timeline.aborts)
        new_aborts[event.combatant_id] = AbortWindow(
            to_action=event.to_action,
            aborted=(event.aborted_turn, event.aborted_segment),
            bonus_until=(event.bonus_until_turn, event.bonus_until_segment),
        )
        new_timeline = replace(session.timeline, aborts=new_aborts)
        return replace(session, event_log=new_log, timeline=new_timeline, updated_at=now)

    # These events persist to the log and change no combatant stat --- not
    # because stat changes are forbidden here (they are this dispatcher's
    # job now, see `VitalsChanged` above), but because each of these
    # genuinely describes something else:
    #   - Adjustment / Entangle / Flash / Presence: a running effect, folded
    #     forward by kirby_combat/session/effects.py rather than stored
    #   - ActionResolved: the OUTCOME of an action -- what was rolled, what
    #     got through, who was Stunned by it. The STUN and BODY it cost now
    #     ride on their own `VitalsChanged`, emitted beside it, so no fold
    #     has to parse a free-form `result_payload`
    #   - GMOverride / EnvironmentalTriggered: structural log entries only
    #   - ConstructDamaged / ConstructSpawned: audit-only; construct state
    #     lives in the driver, not the engine session (Plan 2)
    if kind in {
        "ActionResolved", "HeldActionReleased",
        "EntangleApplied", "EntangleEscape",
        "FlashApplied", "FlashRecovered",
        "PresenceApplied", "PresenceFaded", "PresenceActionLost",
        "BreakoutRolled", "RageRolled", "RageTargeted", "SelfDestructRolled",
        # A nerve check and its outcome: folded by `kirby_combat/nerve.py`.
        "NerveRolled",
        # A truce called and answered: folded by `kirby_combat/truce.py`.
        "TruceOffered", "TruceAccepted", "TruceBroken",
        "TruceWithdrawn",
        "FightRead",
        # A perception roll, replayed by `kirby_combat/sight.py`.
        "PerceptionRolled",
        # A Dive for Cover's roll and its outcome: folded by
        # `kirby_combat/statuses.py` (prone, in the air); the move rides on
        # its own `MovementResolved`.
        "DivedForCover",
        # The time an Action took, and a Concentration begun: folded by
        # `kirby_combat/action_time.py` and `kirby_combat/concentration.py`.
        "PhaseTimeUsed", "ConcentrationBegan",
        # A lingering attack's running state is folded by
        # `kirby_combat/lingering.py`; its damage rides on `VitalsChanged`.
        "LingeringAttackApplied", "LingeringAttackEnded",
        # So is a standing zone's, by `kirby_combat/standing_areas.py`.
        "StandingAreaEstablished", "StandingAreaEnded",
        # Who is off the board is read off positions and the forced move
        # that put him there, by `kirby_combat/off_board.py`.
        "ForcedOffTheBoard", "ReturnedToTheBoard",
        # A squad's leader and its orders are folded off the log by
        # `kirby_combat/squads.py`.
        "SquadLeaderNamed", "SquadOrdersGiven",
        # An Endurance Reserve's END is folded off the log by
        # `kirby_combat/endurance.py`.
        "EnduranceReserveChanged",
        "EnvironmentalTriggered", "GMOverride",
        "ConstructDamaged", "ConstructSpawned",
    }:
        return replace(session, event_log=new_log, updated_at=now)

    raise TypeError(f"unhandled event kind: {kind!r}")


def _fold_vitals(
    session: CombatSession, new_log, now, combatant_id: str,
    *, stun: int = 0, body: int = 0, end: int = 0,
) -> CombatSession:
    """THE ONE WRITER of a combatant's STUN, BODY and END.

    Every event that moves a vital lands here, and nothing outside
    `apply_event` writes one --- which is the whole of what makes a fight
    rebuilt from its rows the same fight. The arithmetic itself, and the
    two combatant shapes it has to dispatch between, stay in
    `kirby_combat.vitals.apply_vitals_delta`; this is the seam between
    the log and that fold, not a second copy of it.

    A combatant the session does not know RAISES. Silence here is the
    failure this whole line of work exists to remove: a replay one man's
    damage lighter than the fight that ran, with nothing saying so. It is
    the same refusal `PhaseSpent` makes for a stranger in the acting
    order.
    """
    from kirby_combat.vitals import apply_vitals_delta

    combatant = session.combatants.get(combatant_id)
    if combatant is None:
        raise ValueError(
            f"{combatant_id!r} is not a combatant in session {session.id!r}: "
            f"known combatants are {sorted(session.combatants)}"
        )
    new_combatants = dict(session.combatants)
    new_combatants[combatant_id] = apply_vitals_delta(
        combatant, stun=stun, body=body, end=end,
    )
    return replace(
        session, event_log=new_log, combatants=new_combatants, updated_at=now,
    )


def _fold_barrier(session: CombatSession, new_log, now, event) -> CombatSession:
    """THE ONE WRITER of a Barrier raised in the fight (6E1 p.169).

    A NEW wall list on a new Scene, never an append to the old one: the
    resolver this replaced appended in place, so the wall leaked into every
    other session sharing that Scene object --- and into the "before" of
    the same fight, which is what a rewind reads.

    A session with no Scene has no board to put a wall on, and a raise is
    only ever offered on a map (`enumerate_actions(has_scene=...)`), so a
    row that arrives without one RAISES rather than being kept quietly.
    """
    from kirby_world.scene import Position, Wall

    if session.scene is None:
        raise ValueError(
            f"BarrierRaised {event.wall_id!r} in session {session.id!r}, "
            f"which has no Scene to raise it on"
        )
    wall = Wall(
        id=event.wall_id, name=event.name,
        segment=(
            Position(float(event.start["x"]), float(event.start["y"]),
                     float(event.start["z"])),
            Position(float(event.end["x"]), float(event.end["y"]),
                     float(event.end["z"])),
        ),
        height_m=float(event.height_m),
        body=int(event.body), def_value=int(event.def_value),
        ed_value=int(event.ed_value),
    )
    scene = replace(session.scene, walls=[*session.scene.walls, wall])
    return replace(session, event_log=new_log, scene=scene, updated_at=now)


def _fold_darkness(session: CombatSession, new_log, now, event) -> CombatSession:
    """THE ONE WRITER of a Darkness field placed in the fight (6E1 p.186).

    A NEW construct list on a new Scene, never an append to the old one,
    for the reason `_fold_barrier` gives: an in-place write leaks into the
    authored Scene and into the "before" a rewind reads.

    A session with no Scene has no board, and Darkness is only placed on a
    map, so a row that arrives without one RAISES rather than being kept
    quietly --- as `_fold_barrier` does.
    """
    from kirby_world.construct import construct_from_spawn_spec

    if session.scene is None:
        raise ValueError(
            f"DarknessPlaced {event.construct_id!r} in session {session.id!r}, "
            f"which has no Scene to place it on"
        )
    bottom, top = event.elevation_range_m
    zone = construct_from_spawn_spec(
        obj_id=event.construct_id,
        kind="darkness_zone",
        polygon_xy=[(float(x), float(y)) for x, y in event.polygon_xy],
        elevation_range_m=(float(bottom), float(top)),
        source_combatant_id=event.source_combatant,
        created_at_seq=event.sequence,
        sense_group=event.sense_group,
        creator_immune=event.creator_immune,
    )
    scene = replace(session.scene,
                    constructs=[*(session.scene.constructs or []), zone])
    return replace(session, event_log=new_log, scene=scene, updated_at=now)


def _fold_darkness_ended(session: CombatSession, new_log, now, event) -> CombatSession:
    """THE ONE REMOVER of a Darkness field: the fields ``construct_ids``
    names leave the board, on a NEW construct list (see `_fold_darkness`).

    An id that is not on the board RAISES rather than passing quietly: a
    field ended twice, or ended without being placed, is a broken log."""
    if session.scene is None:
        raise ValueError(
            f"DarknessEnded {event.construct_ids!r} in session {session.id!r}, "
            f"which has no Scene"
        )
    gone = set(event.construct_ids)
    live = {c.obj_id for c in (session.scene.constructs or [])}
    if not gone or not gone <= live:
        raise ValueError(
            f"DarknessEnded {sorted(gone)!r} in session {session.id!r}: "
            f"not all of them are on the board ({sorted(gone - live)!r} missing)"
        )
    scene = replace(session.scene, constructs=[
        c for c in session.scene.constructs if c.obj_id not in gone])
    return replace(session, event_log=new_log, scene=scene, updated_at=now)


def _fold_identity(session: CombatSession, new_log, now, event) -> CombatSession:
    """THE ONE WRITER of which identity a combatant is in (6E1 p.386).

    `HeroCombatState.in_hero_id` is what every view reads (see
    `kirby_combat/identity.py`); it changes here and nowhere else, so a
    fight rebuilt from its rows is in the same identity as the fight that
    ran. A combatant the session does not know, or one with no identity (a
    flat stat block), RAISES --- the refusal `_fold_vitals` makes.
    """
    combatant = session.combatants.get(event.combatant_id)
    if combatant is None:
        raise ValueError(
            f"{event.combatant_id!r} is not a combatant in session "
            f"{session.id!r}: known combatants are {sorted(session.combatants)}"
        )
    state = getattr(combatant, "state", None)
    if state is None or not hasattr(state, "in_hero_id"):
        raise TypeError(
            f"{event.combatant_id!r} is a {type(combatant).__name__}, which has "
            "no identity to change"
        )
    new_combatants = dict(session.combatants)
    new_combatants[event.combatant_id] = replace(
        combatant, state=replace(state, in_hero_id=bool(event.in_hero_id)))
    return replace(
        session, event_log=new_log, combatants=new_combatants, updated_at=now,
    )


def _fold_position(
    session: CombatSession, new_log, now, event: MovementResolved,
) -> CombatSession:
    """THE ONE WRITER of where a combatant is standing, and which way.

    `MovementResolved` was log-only and `scene/placement.py::commit_move`
    wrote the landing onto the Scene beside it --- the same mutate-then-log
    shape the vitals fold below was built to remove, one field over. The
    consequence was the same too: a session rebuilt from its rows (and so
    `state_view` and `rewind_to_sequence`) put every fighter at his
    starting placement for ever.

    A row with no `to_pos` MOVES NOBODY, and that is not a default: it is
    the row the deleted `MovementAction.resolve` wrote (until 0.26.0),
    which spent END for a distance and chose no destination. Old logs
    still hold them. A session with no Scene has no board to
    write on and the row is kept as it stands.

    A row addressed to a combatant this session does not know RAISES ---
    the same refusal `_fold_vitals` makes, for the same reason: a replay
    that quietly drops a man's movement is a replay that disagrees with
    the fight and says nothing.

    NOTHING IS JUDGED HERE. `scene/movement_legality.py::movement_reach`
    decided the landing, clamped by walls, reach and support, before the
    row was ever built; re-asking `Scene.place_combatant` (which refuses
    an out-of-bounds point) would be a second ruling on a decision the
    log has already recorded.
    """
    from kirby_world.scene import Position

    if event.combatant_id not in session.combatants:
        raise ValueError(
            f"{event.combatant_id!r} is not a combatant in session "
            f"{session.id!r}: known combatants are "
            f"{sorted(session.combatants)}"
        )
    if event.to_pos is None or session.scene is None:
        return replace(session, event_log=new_log, updated_at=now)

    landing = Position(
        x=float(event.to_pos["x"]),
        y=float(event.to_pos["y"]),
        z=float(event.to_pos["z"]),
        facing=float(event.to_pos["facing"]),
    )
    return replace(
        session, event_log=new_log,
        scene=session.scene.with_position(event.combatant_id, landing),
        updated_at=now,
    )


def _fold_statuses(
    session: CombatSession, new_log, now, event: StatusEffectsChanged,
) -> CombatSession:
    """THE ONE WRITER of `CombatSession.statuses`.

    The RULE for what a condition is stays in
    `kirby_combat.statuses.statuses_for`; this is the record of it.
    `status_emission.record_status_changes` is the one emitter, and it
    diffs that rule against this fold to decide a row is owed --- so the
    two cannot drift without a row saying so.

    `removed` is applied after `added`, which matters for nothing today
    (the emitter never puts one id in both) and makes the order stated
    rather than incidental.
    """
    if event.combatant_id not in session.combatants:
        raise ValueError(
            f"{event.combatant_id!r} is not a combatant in session "
            f"{session.id!r}: known combatants are "
            f"{sorted(session.combatants)}"
        )
    held = session.statuses[event.combatant_id]
    new_statuses = {
        **session.statuses,
        event.combatant_id: (held | event.added) - event.removed,
    }
    return replace(
        session, event_log=new_log, statuses=new_statuses, updated_at=now,
    )


def _enforce_lightning_reflexes_phase_restriction(
    session: CombatSession, event: ActionDeclared,
) -> None:
    """6E1 p.114(c): Lightning Reflexes covers only the Action or maneuver it was bought for, and nothing else: no movement, no acrobatics, no other Action in a Phase where he elects the bonus.

    THE SEAM THIS ADDED: before this, ``apply_event`` performed no
    action-legality validation at all -- ``ActionDeclared`` was a pure
    passthrough (see this module's history). This is the enforcement
    point, deliberately as small as the rule requires:
    it looks for a *resolved* ``ActingSlot`` (``session.timeline.
    acting_order``, this segment, this combatant -- populated by whoever
    ran ``resolve_acting_order`` for the segment and stored the result on
    the timeline) and, if one exists and `restriction_for_slot` says it is
    restricted, raises when ``event.action_type`` disagrees.

    HONEST LIMIT (WIRED -- was a documented no-op): ``Encounter.
    run_segment`` (``kirby_combat/encounter.py``) is now the "whoever" this
    docstring used to say did not exist -- it resolves one scene-wide
    order via ``resolve_acting_order`` and writes each session's slice of
    it onto that session's ``Timeline.acting_order``. A ``CombatSession``
    that has been through ``Encounter.run_segment`` for the current
    Segment therefore DOES carry a matching resolved slot here, and this
    check fires for real, through that path --
    ``tests/session/test_apply.py::
    test_lightning_reflexes_restriction_fires_through_driver_built_session``
    proves it by building its session with ``run_segment`` rather than by
    hand.

    INERT IN EXACTLY ONE CASE, now. A session whose ``acting_order`` is
    empty -- one that has never had an order resolved for it -- has no
    slot to match, so this stays a silent no-op for it;
    ``test_lightning_reflexes_restriction_is_inert_without_the_driver``
    proves that half with the identical scenario. An order is empty before
    the first resolution and again after ``SegmentAdvanced`` clears it,
    which is not the guard sleeping: until an order is resolved for the
    new Segment, nobody has a Phase in it to be restricted in.

    THE SECOND CASE IS GONE (2026-09-17). It used to be the one that
    mattered: a consumer whose only clock was ``SegmentAdvanced`` above
    left ``acting_order`` holding the PREVIOUS Segment's slots, every one
    of them failing ``slot.segment != session.timeline.segment``, so the
    guard woke for one Segment after each resolution and slept until the
    next. ``ActingOrderResolved`` closes it at both ends: the order and
    its Segment arrive together and ``SegmentAdvanced`` clears the old
    one, so a consumer that replays the log has the same order, the same
    Segment and the same declared intents as the fight that ran --- which
    is what makes this guard refuse, in a replayed fight, exactly what it
    refuses in a live one.
    """
    for slot in session.timeline.acting_order:
        if slot.combatant_id != event.combatant_id:
            continue
        if slot.segment != session.timeline.segment:
            continue
        restriction = restriction_for_slot(slot)
        if restriction is not None and restriction != event.action_type:
            raise ValueError(
                f"{event.combatant_id} elected Lightning Reflexes for "
                f"{restriction!r} this Phase (6E1 p.114): may not also "
                f"declare {event.action_type!r}"
            )
        return


def _check_start_statement(session: CombatSession, event, *, what: str,
                           wrong: type[Exception]) -> None:
    """The rules every per-fighter start statement shares (`GripsStated`,
    `WeaponGroupsStated`, `CalibresStated`, `ArmorCoverageStated`): made in the start window
    (`_START_WINDOW`), by a fighter in the fight, once. A late one raises
    ValueError, an unknown fighter KeyError, a second one ``wrong``."""
    late = next((e for e in session.event_log
                 if getattr(e, "kind", None) not in _START_WINDOW), None)
    if late is not None:
        raise ValueError(
            f"{event.kind} for {event.combatant_id!r} after a {late.kind} row "
            f"(sequence {late.sequence}): {what} must be stated as the fight starts")
    if event.combatant_id not in session.combatants:
        raise KeyError(f"{event.kind} for {event.combatant_id!r}: no such combatant")
    if any(getattr(e, "kind", None) == event.kind
           and e.combatant_id == event.combatant_id for e in session.event_log):
        raise wrong(f"{event.kind} for {event.combatant_id!r}: already stated")


#: Rows that may precede a fight's terms: the opening, and other statements
#: made as it starts. The first row of any other kind closes the window.
_START_WINDOW = ("SessionStarted", "RulingsStated", "FightTermsStated", "GripsStated",
                 "WeaponGroupsStated", "CalibresStated", "DeadlyBlowStated", "ClipsIssued", "ClipsCarried",
                 "ClipsPlaced", "ArmorCoverageStated")


def _check_ending_event(session, event) -> None:
    """Refuse an ending-family event the live fight would not have written,
    so a replay refuses it too (`kirby_combat.ending`)."""
    from kirby_combat.ending import (
        EndMode, Ending, StopKind, doubling_of, ended, gear_of, open_proposal,
        real_objects_of,
    )

    kind = event.kind
    if kind == "FightTermsStated":
        StopKind(event.stop)
        EndMode(event.end_mode)
        gear_of(event.gear, where=f"FightTermsStated in session {session.id!r}")
        real_objects_of(event.real_objects,
                        where=f"FightTermsStated in session {session.id!r}")
        doubling_of(event.doubling, where=f"FightTermsStated in session {session.id!r}")
        if any(getattr(e, "kind", None) == "FightTermsStated"
               for e in session.event_log):
            raise ValueError(
                f"FightTermsStated in session {session.id!r}: its terms are "
                "already stated; they are fixed when the fight starts")
        late = next((e for e in session.event_log
                     if getattr(e, "kind", None) not in _START_WINDOW), None)
        if late is not None:
            raise ValueError(
                f"FightTermsStated in session {session.id!r} after a "
                f"{late.kind} row (sequence {late.sequence}): terms are fixed "
                "when the fight starts")
        return

    Ending(event.ending)
    if ended(session) is not None:
        raise ValueError(f"{kind} in session {session.id!r}: the fight has "
                         "already ended")
    proposal = open_proposal(session)
    if kind == "EndProposed" and proposal is not None:
        raise ValueError(f"EndProposed in session {session.id!r}: an end is "
                         "already proposed and unanswered")
    if kind == "EndDeclined" and (
            proposal is None
            or (proposal.ending, proposal.winner) != (event.ending, event.winner)):
        raise ValueError(f"EndDeclined in session {session.id!r} answers no "
                         "open proposal")
