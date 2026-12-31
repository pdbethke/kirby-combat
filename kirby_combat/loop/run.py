"""The turn loop — whose Phase it is, what they chose, and when it is over.

PeterB, 2026-09-06: *"the -api should not own the turn loop. it just should
extrude it for a networked session"* and *"just all the rules, with a
grounded local-based heart."*

The loop is rules. Which combatants have a Phase in a Segment (6E2 p.16),
who among them acts first (6E2 p.19), when the Turn wraps and the free
Post-Segment 12 Recovery fires (6E2 p.129), and when a combatant is out of
the fight (6E2 p.106-107) are all book rules, and until now every one of them
lived in a web service's driver --- 258 lines of DB-bound "whose Phase is
it" and 38 more of SQL-backed "is it over".

WHAT EACH FUNCTION RETURNS IS THE NETWORK CONTRACT. Every one returns new
state plus the events that produced it. A networked consumer persists and
broadcasts those events; it decides nothing. That is the whole of what
"extrude it for a networked session" asks for, and it is why none of these
functions take a database, a socket, or a callback.

THE LOOP DOES NOT DECIDE ANYTHING. It asks a ``Chooser`` (see
``loop/chooser.py``), validates the answer against the menu it offered, and
resolves it through the registry. A chooser that consults a model lives
outside this engine.
"""
from __future__ import annotations

from kirby_combat.actions import haymaker as _haymaker

import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Callable

from kirby_combat.encounter import SEGMENTS_PER_TURN, is_stabilized
from kirby_combat.enumeration import enumerate_actions, is_down
from kirby_combat.pre_attacks.presence_effects import PresenceEffects, can_act
from kirby_combat.pre_attacks.landing import stating_the_dice, without_spent_shouts
from kirby_combat.framework import REALLOCATE_KIND, reallocated_this_phase
from kirby_combat.pre_attacks.in_the_phase import (
    PRESENCE_KINDS, acted_this_phase, can_yield_to, hesitation_owed,
    phase_already_begun, presence_attack_made_this_phase,
    yield_phase,
)
from kirby_combat.action_time import (
    KIND_TIMES, ActionTime, breakout_time, fits_in_a_half, halves_left,
    holds_only_a_half, is_casual, phase_so_far, record_time, rest_of_phase,
    time_of,
)
from kirby_combat.concentration import begin_if_concentrating, not_after_moving
from kirby_combat.entangle_offers import attack_entangle_offers, ladder_for
from kirby_combat.half_phase_offers import half_move_offers, snap_out_offers
from kirby_combat.identity import IDENTITY_KINDS, identity_changed_this_phase
from kirby_combat.rage import RageMenu, rage_menu, rage_phase_start, rage_post_segment_12
from kirby_combat.actions.reactive.abort import is_aborting
from kirby_combat.charges import spent_charges
from kirby_combat.statuses import STUN_RECOVERY, stunned_or_recovering_for
from kirby_combat.standing import breakfall_to_feet, is_prone
from kirby_combat.mental.continuing import (
    ENTRANCED, WITHDRAW_KINDS, obey, roll_breakouts,
)
from kirby_combat.concealment import break_hide
from kirby_combat.sight import Sight
from kirby_combat.actions.decoys import decoy_targets_for
from kirby_combat.kept_up import kept_up
from kirby_combat.loop.reactions import (
    Reaction, ask_holders, expire_lapsed_holds, react_to_attack,
)
from kirby_combat.framework import allocation_for
from kirby_combat.holding import held_object
from kirby_combat.lockout import blocked_lockout_ids
from kirby_combat.actions.dispel import restart_dispelled
from kirby_combat.loop.chooser import Chooser, PhaseSituation, validate_choice
from kirby_combat.loop.progress import quiet_phases
from kirby_combat.loop.registry import (
    ResolvedAction, UnresolvableAction, resolve_chosen,
)
from kirby_combat.roster import Roster
from kirby_combat.self_destruct import judge_the_squad, self_destruct_offers
from kirby_combat.session.apply import apply_event
from kirby_combat.session.events import PhaseSpent, make_author_engine
from kirby_combat.constructs import constructs_in
from kirby_world.geometry import distance_3d
from kirby_combat.side import Side

if TYPE_CHECKING:
    from kirby_combat.encounter import Encounter
    from kirby_combat.ending import Ending
    from kirby_combat.session.combat_session import CombatSession
    from kirby_combat.template import CombatTemplate


class NoOpeningSplit(RuntimeError):
    """A Segment was about to begin with a Multipower nobody had opened.

    6E1 p.402-404 divides a Multipower's reserve among its slots, and the
    fight starts with that division stated (spec §5.2, decision 7): an
    unopened framework would otherwise read as the build written, every
    slot on at once. `run_guarded_phase` poses every opening before it advances the
    clock, so this is defensive: reaching it means a caller started a
    Segment some other way.
    """

    def __init__(self, pending: list[tuple[str, str]]) -> None:
        self.pending = pending
        super().__init__(
            f"a Segment cannot begin while these Multipowers have no opening "
            f"split (combatant, framework): {pending} (6E1 p.402-404)")


#: The menu kind of the split a fight begins with (`resolvers`).
OPENING_KIND = "opening_split"


def pending_openings(session: "CombatSession") -> list[tuple[str, str]]:
    """``(combatant_id, framework_id)`` for every Multipower in the fight
    with no split stated yet, in roster order and then framework order.

    Every Multipower counts, fixed-only ones too: the gap the opening closes
    (nothing divided, so every slot reads as on) is the same there. Elemental
    Controls and VPPs have no reserve to divide and are not asked. "Opened"
    is a `CombatantState.slot_points` entry, which only `SlotsAllocated`
    writes.

    Only a BUILD carries frameworks (`HeroCombatant.framework_view`). A
    stat block (`StatBlockCombatant`: an object, a vehicle) has none, by
    what it is; a combatant of neither kind is refused rather than read as
    having none.
    """
    from kirby_combat.hero_view import HeroCombatant
    from kirby_combat.models import StatBlockCombatant

    out = []
    for combatant in session.combatants.values():
        if isinstance(combatant, StatBlockCombatant):
            continue
        if not isinstance(combatant, HeroCombatant):
            raise TypeError(
                f"{getattr(combatant, 'id', combatant)!r} is a "
                f"{type(combatant).__name__}, neither a build (HeroCombatant) "
                f"nor a stat block: cannot say whether he carries a Multipower")
        for view in combatant.framework_view():
            if (view.kind == "multipower"
                    and view.framework_id not in combatant.state.slot_points):
                out.append((str(combatant.id), view.framework_id))
    return out


@dataclass(frozen=True)
class FightGuards:
    """A fight's two guards, stated by whoever made the fight (its terms).

    ``max_turns`` is the last Turn the fight may play, by its own Turn
    number; ``stalemate_after`` is how many quiet Phases on its log
    (`progress.quiet_phases`) stalemate it. Guards, not rules: neither is
    in the book, both stop a fight that would otherwise not stop.

    ONE READING FOR EVERY DOOR (plan 3 Task 19a, finding F2). They were
    read only inside `run_encounter`'s loop, so a fight stepped one Phase
    at a time through `run_phase` (a player's fight) ignored both and
    played Turn 4 of a three-Turn fight. `run_guarded_phase` is the step
    with them, and `run_encounter` is a loop over it.

    Both are required and must be positive: a guard of nought would end
    every fight before its first Phase, which no caller means.
    """

    max_turns: int
    stalemate_after: int

    def __post_init__(self) -> None:
        for name in ("max_turns", "stalemate_after"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"FightGuards.{name} must be a whole number of at least 1, "
                                 f"got {value!r}")


@dataclass
class PhaseResult:
    """One combatant's Phase, and the fight it left behind.

    `encounter` rather than a bare session, because a Phase may now be
    the one that ends a Segment: `run_guarded_phase` advances the clock itself
    (see its docstring), and an `Encounter` is where the clock lives. The
    `session` a consumer reads is a VIEW of it rather than a second
    field, so the two cannot drift.
    """

    encounter: "Encounter"
    actor_id: str | None = None
    action_id: str | None = None
    kind: str | None = None
    result: Any = None
    #: EVERY event this `run_guarded_phase` call appended to the session's log,
    #: in order --- the clock's included. A consumer persists what it is
    #: handed, so a list assembled from the sub-calls (which is what this
    #: was) is a second account of the Phase that can disagree with the
    #: record, and did: the acting order, the Segment advance and the
    #: free Post-Segment 12 Recovery were written to the log and never
    #: handed back, and a consumer replaying what it had persisted hit a
    #: sequence gap on its second step.
    events: list[Any] = field(default_factory=list)
    #: Set when the chosen kind has no resolver and ``on_unresolvable="skip"``.
    skipped_kind: str | None = None
    notes: list[str] = field(default_factory=list)
    #: The guard (`FightGuards`) that concluded the fight in this step:
    #: ``Ending.STALEMATE`` or ``Ending.TURN_LIMIT``, the one that tripped,
    #: even when the fight it stopped was concluded as decided. None for
    #: every step a guard did not stop. ``notes`` then says what it read.
    guard: "Ending | None" = None

    @property
    def session(self) -> "CombatSession":
        """The fight this Phase happened in."""
        return self.encounter.sessions[0]

    @property
    def acted(self) -> bool:
        return self.action_id is not None and self.skipped_kind is None

    # PROPERTIES, NOT FIELDS. Both are read off what the result already
    # carries (its events, its session), so no exit of `run_guarded_phase` can state
    # them wrongly or forget them, and a result built by hand says the same
    # as one `run_guarded_phase` returned. As fields every construction site would
    # have to compute them: a second account of the Phase beside the log,
    # the defect `events` above was measured to have.

    @property
    def phase_spent(self) -> bool:
        """Did this step end the actor's Phase? A `PhaseSpent` for him among
        the step's own events. False for a Zero Phase or first Half Phase
        Action (the Phase is still his, 6E2 p.18), an opening split, and a
        step with no actor."""
        return any(isinstance(e, PhaseSpent) and e.combatant_id == self.actor_id
                   for e in self.events)

    @property
    def decided(self) -> bool:
        """Did THIS Phase decide the fight?

        The engine writes ``SessionEnded`` at the step AFTER the deciding
        one (`run_guarded_phase` concludes a decided fight by its terms before it
        moves the clock, with no actor). So the deciding Phase is one that
        ran (``actor_id`` set) and left the fight's own stop condition
        (`ending.verdict_of`) over. The later step on a decided fight has no
        actor and is not: the end is reported once.
        """
        if self.actor_id is None:
            return False
        from kirby_combat.ending import verdict_of

        return bool(verdict_of(self.session).over)


@dataclass
class TurnResult:
    """One full Turn: Segments 1..12, then the wrap."""

    encounter: "Encounter"
    phases: list[PhaseResult] = field(default_factory=list)
    complete: bool = False
    winner: "Side | None" = None


@dataclass
class EncounterResult:
    """A fight, driven to its end or to a cap."""

    encounter: "Encounter"
    turns: int = 0
    phases: int = 0
    complete: bool = False
    winner: "Side | None" = None
    skipped_kinds: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    #: How the run ended, in the engine's own words: the `Ending` written in
    #: ``SessionEnded`` (DECIDED, CALLED, STALEMATE, TURN_LIMIT), or None
    #: when the fight has not ended (an ask fight awaiting the GM's answer).
    #: Required, so no result can leave it unstated.
    ending: "Ending | None" = field(kw_only=True)


def distances_from(scene, actor, others) -> dict[str, float] | None:
    """Metres from ``actor`` to each of ``others``, read off the Scene.

    ``enumerate_actions`` gates range-dependent offers on this: an unknown
    distance means "scene-less, no gate", so returning ``None`` is not the
    same as returning an empty dict and the difference is load-bearing. A
    combatant the scene has no position for is simply absent from the map
    rather than at range 0.
    """
    if scene is None:
        return None
    positions = getattr(scene, "combatant_positions", None) or {}
    here = positions.get(actor.id)
    if here is None:
        return None
    out: dict[str, float] = {}
    for other in others:
        there = positions.get(other.id)
        if there is not None:
            out[other.id] = distance_3d(here, there)
    return out


def board_facts(scene, actor, enemies) -> tuple[dict[str, float] | None, float]:
    """What the board says about ``actor``: metres to each of ``enemies``
    (`distances_from`; None when the Scene is silent) and his melee reach
    from `combat_stats()`.

    The one place these are computed: `_situation_for` (his own Phase, or a
    Held Action) and `_pose_opening` (the split before Segment 12) both hand
    them to the seat, so a seat weighing reach and distance sees the same
    board at the opening as in a Phase.
    """
    return (distances_from(scene, actor, enemies),
            float(getattr(actor.combat_stats(), "reach_m", 1.0)))


def _reserve_end_left(session: "CombatSession", actor) -> int | None:
    """END in the Endurance Reserve his reserve-powered powers would draw
    on, or None: no Reserve, or a campaign that does not count END."""
    from kirby_combat.endurance import drawing_reserve, tracks_endurance

    if not actor.reserves() or not tracks_endurance(session.template, actor):
        return None
    return drawing_reserve(session, actor.id)[1]


def _skip_reason(session: "CombatSession", combatant_id: str) -> str | None:
    """Why this combatant cannot use the Phase he has --- or None.

    THE ONE READING of "he has a slot and cannot use it". `resolve_next_
    actor` spends the slot and `next_actor_id` merely reports who is next,
    and if each asked the question its own way they would eventually
    answer differently about the same man.

    Downed combatants are skipped rather than asked (6E2 p.106): they had
    a Phase, and they are in no condition to use it.

    AND SO IS SOMEONE WHO HAS GONE. `Roster` already owns the definition
    of having left --- outside the scene's bounds --- and `standing`
    stopped counting such a man from the day `disengage` was built. This
    did not ask, so the loop kept handing Phases to a fighter who was
    already through the door: at the O.K. Corral, Billy Claiborne was
    off the field at y=-11 and was still asked to decide two Segments
    later, running to y=-23. The scoreboard knew; the loop did not.

    AND SO IS THE PHASE HE ABORTED. 6E2 p.22: The dodger aborts to Dodge in
    Segment 6, "when Segment 8 rolls around, the dodger can do nothing". The
    Abort WAS that Phase, taken early; handing it to him again gave every
    Dodge away for free.
    """
    combatant = session.combatants.get(combatant_id)
    if combatant is None or is_down(combatant):
        return "down"
    if Roster(session).has_left(combatant_id):
        return "left"
    if Roster(session).has_surrendered(combatant_id):
        return "surrendered"
    # A NEUTRAL BODY STANDS (the horses, `Side.neutral`): it takes no part in
    # the fight and is asked nothing, until it spooks (`spooking`) --- then
    # it is a man who ran, breaking off the field like one.
    from kirby_combat.nerve import nerve_state
    from kirby_combat.side import Side

    if Side.of(combatant).neutral and nerve_state(session, combatant_id) is None:
        return "stands"
    window = session.timeline.aborts.get(combatant_id)
    if window is not None and window.aborted == (
            session.timeline.turn, session.timeline.segment):
        return "aborted"
    return None


def resolve_next_actor(
    session: "CombatSession",
) -> tuple["CombatSession", str | None, list[PhaseSpent]]:
    """Whose Phase it is --- spending, IN THE LOG, the slots nobody can use.

    THE SKIP IS A SPEND AND IT WAS INVISIBLE. `next_actor_id` used to flip
    `has_acted` in place for a man who was down or gone, which is the
    right rule and the wrong place: `apply_event` deliberately folds no
    stun or body, so a consumer rebuilding the fight from its log alone
    could not know he was down, did not skip him, and handed the Phase to
    a different man than the fight that ran. Measured: the original
    reached `c`, the replay reached `b`.

    So the skip emits `PhaseSpent(reason="down"|"left")` like any other
    spend, through the same `_mark_acted` door, and rides out on
    `PhaseResult.events` with the rest. A consumer that folds no stats at
    all now lands on the same actor, because the log says who was passed
    over and why.

    Returns the new session (slots spent), the actor, and the events.
    """
    events: list[PhaseSpent] = []
    while True:
        actor_id: str | None = None
        skip: str | None = None
        for slot in session.timeline.acting_order:
            if slot.has_acted:
                continue
            reason = _skip_reason(session, slot.combatant_id)
            if reason is None:
                actor_id = slot.combatant_id
            else:
                actor_id, skip = slot.combatant_id, reason
            break
        if actor_id is None:
            return session, None, events
        if skip is None:
            return session, actor_id, events
        session, event = _mark_acted(session, actor_id, reason=skip)
        events.append(event)


def next_actor_id(session: "CombatSession") -> str | None:
    """The next combatant who can use a slot in this Segment's order.

    A QUESTION, NOT A MOVE. This used to spend the slot of anyone it
    passed over, so asking whose Phase it was changed the fight ---
    invisibly, and off stats a replayed session does not fold.
    `resolve_next_actor` does the spending now, in the log; this reports
    the same answer and writes nothing.

    Reads ``Timeline.acting_order`` --- which is why the stale-order repair
    had to land first: an order left over from an earlier Segment would
    carry its ``has_acted`` flags and skip combatants who had only acted
    then. ``apply_event`` clears the order on ``SegmentAdvanced``.
    """
    for slot in session.timeline.acting_order:
        if slot.has_acted:
            continue
        if _skip_reason(session, slot.combatant_id) is None:
            return slot.combatant_id
    return None


def _mark_acted(
    session: "CombatSession", combatant_id: str, *, reason: str = "acted",
) -> tuple["CombatSession", PhaseSpent]:
    """Spend this combatant's slot --- in the log, not just in memory.

    THE SPEND IS A DECISION AND BELONGS IN THE RECORD. This flipped
    `slot.has_acted` in place and told nobody, so a fight rebuilt from its
    log had every slot unspent and handed the same man the Segment's every
    Phase forever. The flag is now the EFFECT of applying the event (see
    `session/apply.py`), which is what makes the two paths --- the fight
    that ran and the fight replayed from its log --- produce the same
    timeline rather than two that agree by coincidence.

    THE ONE DOOR every spend goes through, whoever is spending and for
    whatever reason --- a Phase used, or one its owner was in no
    condition to use (`reason`, see `PhaseSpent`).

    Returns the new session AND the event, because the event is part of
    this Phase's output: a networked consumer persists and broadcasts what
    a `PhaseResult` hands it, and a spend it never sees is a spend it
    cannot replay.
    """
    event = PhaseSpent(
        id=str(uuid.uuid4()),
        session_id=session.id,
        sequence=len(session.event_log) + 1,
        timestamp=datetime.now(timezone.utc),
        author=make_author_engine(),
        combatant_id=combatant_id,
        segment=session.timeline.segment,
        turn=session.timeline.turn,
        reason=reason,
    )
    return apply_event(session, event), event


def _require_one_fight(encounter: "Encounter") -> None:
    """The loop steps ONE fight; refuse an Encounter holding any other number.

    `Encounter` can hold several sessions sharing one clock, and
    `run_segment` interleaves them into one scene-wide DEX order (6E2
    p.16). This loop was written for one: it reads `sessions[0]` for who
    acts, who has won and what to hand back, and `_with` puts the result
    back as `sessions=[session]`. Handed two fights it deleted the second
    without a word.

    Stepping several fights needs rulings the loop does not make yet ---
    whose Phase is next across fights, and when "the fight" is over when
    one ends and another has not --- so it says so instead.
    """
    if len(encounter.sessions) != 1:
        raise ValueError(
            f"the combat loop steps an Encounter holding exactly one "
            f"session; this one holds {len(encounter.sessions)} "
            f"({[s.id for s in encounter.sessions]}). Stepping several "
            "fights on one clock is not supported yet."
        )


def _with(encounter: "Encounter", session: "CombatSession") -> "Encounter":
    """The same Encounter carrying this session --- the one place the two
    are put back together, so a Phase cannot return a session the clock
    it came from has not seen."""
    return replace(encounter, sessions=[session])


def _advance_to_an_actor(
    encounter: "Encounter", *, campaign, tie_roller, roller, template,
    last_turn: int | None,
) -> tuple["Encounter", str | None]:
    """Find a Segment somebody can act in, advancing the clock to reach it.

    THE ADVANCE, IN ONE PLACE. `run_encounter` held this --- resolve the
    Segment's order, spend every slot in it, `advance_segment`, repeat ---
    so `run_guarded_phase` could not finish a fight and any consumer stepping by
    Phase had to copy it. Both now come through here.

    An order is resolved (`Encounter.run_segment`, 6E2 p.16-19) only when
    the session is carrying none: a rehydrated fight mid-Segment already
    has the order its log recorded, and resolving a second one would
    re-roll the tie-break and draw dice the fight that ran never drew.

    Advancing is `Encounter.advance_segment`, which is what fires 6E2
    p.129's free Post-Segment 12 Recovery, p.107's bleeding to death, the
    Adjustment fade and `SegmentAdvanced` --- one door for those too.

    BOUNDED BY A TURN, not by a number somebody picked: 6E2 p.16's Turn
    is twelve Segments and every combatant with a SPD of at least 1 has a
    Phase in one of them, so a whole Turn with nobody able to act means
    nobody can act at all. Returns `actor_id=None` in that case and lets
    the caller say so.

    Everything this writes down --- the `PhaseSpent` for everyone passed
    over, the `ActingOrderResolved` for each Segment resolved, the
    `SegmentAdvanced` and the free Post-Segment 12 `RecoveryTaken` --- is
    in the session's log when it returns, and `run_guarded_phase` hands the whole
    tail of that log back. Nothing is collected here to be assembled into
    a second account of the same Phase.

    ``last_turn`` is the turn guard's (`run_guarded_phase`; None when no
    turn guard stands): once the advance has carried the fight past it ---
    the Turn's Post-Segment 12 done, ``SegmentAdvanced`` written --- this
    returns with ``actor_id=None`` before the next Turn's first Segment is
    resolved, so nothing of a Turn the fight may not play happens (no
    acting order, no Segment-start effects). The caller concludes it.
    """
    for _ in range(SEGMENTS_PER_TURN + 1):
        if last_turn is not None and encounter.turn > last_turn:
            return encounter, None
        session = encounter.sessions[0]
        if not session.timeline.acting_order:
            # NO SEGMENT WITHOUT EVERY OPENING STATED (6E1 p.402-404, spec
            # §5.2). `run_guarded_phase` poses them first; this is the guard.
            pending = pending_openings(session)
            if pending:
                raise NoOpeningSplit(pending)
            encounter = encounter.run_segment(
                campaign=campaign, roller=tie_roller,
            )
            # WHAT THE SEGMENT DOES BY ITSELF, before anybody acts in it:
            # Damage Over Time doses fall due on their own clock (6E1
            # p.329) and hazard zones burn and drown whoever is in them.
            # Here, once per Segment, because this is where a Segment's
            # order is resolved --- exactly once, and never for a fight
            # rehydrated mid-Segment.
            encounter = _with(encounter, _start_of_segment(
                encounter.sessions[0], template=template, roller=roller,
            ))
            session = encounter.sessions[0]
        session, actor_id, _passed_over = resolve_next_actor(session)
        encounter = _with(encounter, session)
        if actor_id is not None:
            return encounter, actor_id
        # THE VERY END OF THE SEGMENT, after everyone in it has acted: a
        # Haymaker begun last Segment goes off now, or is ruined (6E2 p.68).
        encounter = _with(encounter, _haymaker.land_due(
            encounter.sessions[0], template=template, roller=roller))
        if encounter.segment >= SEGMENTS_PER_TURN:
            # 6E1 p.422: a raging man tries once more to recover, free, in
            # Post-Segment 12, if he has not tried that Turn. Rolled here, before
            # the wrap, because it belongs to the Turn that is ending.
            encounter = _with(encounter, rage_post_segment_12(
                encounter.sessions[0], roller))
        encounter = encounter.advance_segment(roller=roller, campaign=campaign)
    return encounter, None


def _start_of_segment(session, *, template, roller):
    """The rules that fire at the top of a Segment, whoever acts in it."""
    from kirby_combat.lingering import fire_due_doses
    from kirby_combat.standing_areas import tick_standing_areas
    from kirby_combat.zone_effects import zone_effects_for_segment

    # THE SEGMENT THAT JUST ENDED: a Darkness field or Image whose keeper is
    # still Stunned or Knocked Out goes down (6E1 p.345, 6E2 p.105) before
    # anyone acts in this one.
    from kirby_combat.kept_up import kept_up_at_segment_end

    session = kept_up_at_segment_end(session)
    session = fire_due_doses(session, template=template, roller=roller)
    # A Damage Over Time ZONE keeps its own clock too (6E1 p.330).
    session = tick_standing_areas(session, template=template, roller=roller)
    return zone_effects_for_segment(session, template=template, roller=roller)


def _phase_result(
    encounter: "Encounter", session, log_before: int, **fields,
) -> PhaseResult:
    """Every exit from a Phase, through one place.

    TWO THINGS HAPPEN HERE AND BOTH ARE THE SAME THING. The conditions
    this Phase changed are written down --- `record_status_changes` is
    the one door a condition goes through to reach the log, and until
    2026-09-18 nothing anywhere called it, so no knockout, Stun, Trip,
    Entangle, Flash or Held Action this engine produced was ever a row a
    viewer could read. And `events` is measured off the log AFTER that,
    so the rows the Phase wrote down are among the rows it hands back;
    a consumer persisting what it is handed keeps a contiguous sequence.

    Written as one helper called from every `return` rather than
    repeated at each: five copies of "and also write the conditions
    down" is four places for the next exit to forget it.
    """
    from kirby_combat.actions.brace import record_brace_lost
    from kirby_combat.status_emission import record_status_changes

    session, _ = record_status_changes(session)
    # A Brace a move or a Stun ended this Phase (6E2 p.60): its `BraceLost`.
    session = record_brace_lost(session)
    return PhaseResult(
        encounter=_with(encounter, session),
        events=session.event_log[log_before:],
        **fields,
    )


def _situation_for(session: "CombatSession", actor_id: str) -> PhaseSituation:
    """What ``actor_id`` would be offered if it were his Phase now.

    The whole of `run_guarded_phase`'s menu-building, in one place, because a man
    may now act when it is NOT his Phase: a Held Action is used before
    somebody else's (6E2 p.20, `loop/reactions.py`), and it is "any action
    he could have taken" --- the same menu, built the same way, or the two
    would drift. So every narrowing lives here and binds a holder too:
    Mind Control's withdraw, Rage (6E1 p.422-423), the one free Presence
    Attack, and what is left of a Phase already begun --- the second Half
    Phase, or the very impressed man's only one (`action_time`). The situation
    carries the menu; an empty menu is returned as one, and the caller
    decides what that means.
    """
    actor = session.combatants[actor_id]
    roster = Roster(session)
    # MIND CONTROL. The order he is obeying decides who his enemies are (and
    # whether he may attack anybody at all); see `mental/continuing.obey`.
    own_enemies = roster.enemies_of(actor)
    obeyed = obey(
        session, actor, own_enemies,
        roster.allies_of(actor) + roster.fallen_allies_of(actor),
    )
    enemies = obeyed.enemies
    # A NEUTRAL BODY THAT SPOOKED runs from the whole fight, not from
    # enemies it has none of (`Roster.the_fight_around`); its menu is then
    # narrowed to breaking off, so nobody here becomes a target.
    from kirby_combat.nerve import FLED as _FLED, nerve_state as _nerve_state
    from kirby_combat.side import Side as _Side

    if _Side.of(actor).neutral and _nerve_state(session, actor_id) == _FLED:
        enemies = roster.the_fight_around(actor)
    # LOST IN A MENTAL ILLUSION (6E1 p.249, EGO+30): nothing he could choose
    # would happen. Asked again by `run_guarded_phase`, which spends his Phase
    # saying why; here it empties the menu, so a man lost in an Illusion
    # who is Holding an Action is offered nothing but to keep holding it.
    if obeyed.entranced:
        return PhaseSituation(
            actor=actor, menu=[], enemies=enemies, session=session,
            segment=session.timeline.segment, turn=session.timeline.turn,
        )
    allies = obeyed.allies
    # ENRAGED / BERSERK (6E1 p.422-423): he fights only his target ---
    # Berserk, even a friend --- helps nobody and makes no defensive move.
    rage = rage_menu(session, actor, enemies, allies)
    if rage is not None:
        enemies, allies = rage.enemies, rage.allies
    _held = held_object(session, actor_id)

    # THE SCENE, PLUMBED THROUGH. `CombatSession.scene` has always existed
    # and the loop simply never read it, so `has_scene` defaulted to False
    # and every scene-dependent offer -- movement, cover, Images, attacking
    # a construct -- was silently absent from every menu. A fight on a map
    # enumerated as though it were in a void.
    scene = session.scene
    # Bound once rather than computed inline: the PhaseSituation below
    # hands the SAME measurements to the tactic layer, and measuring
    # twice is how a tactic and the offer it names come to disagree.
    # HIS TRUCE PARTNERS TOO (`truce`; ruling 2026-11-30): not his enemies,
    # but a shot at one is offered like any other attack, so the menu is
    # built against them as well and `betrayal_offers` keeps only the
    # attacks, labelled as breaking the truce. Not while he obeys a Mind
    # Control order or a rage, which decide his targets for him.
    from kirby_combat.truce import betrayal_offers, truce_partners_of

    partners = ([] if rage is not None or obeyed.withdraw
                or [e.id for e in obeyed.enemies] != [e.id for e in own_enemies]
                else [c for c in truce_partners_of(session, actor)
                      if roster.on_the_board(c.id) and not is_down(c)])
    targets = list(enemies) + [c for c in partners if c not in enemies]
    distances, reach_m = board_facts(scene, actor, targets)
    # WHO THIS ACTOR IS HOLDING. `held_target_ids` gates the `throw`
    # offer and its own comment says the driver should pre-compute it:
    # "lets the driver pre-compute who's eligible without this function
    # needing DB access." The driver never did, so the parameter was
    # always None and `throw` has never been offered in any fight this
    # engine has run -- the same shape as `allow_coordinate`.
    #
    # `Grab.is_grabbed` was written for exactly this and never called. It
    # returns (held, grabber_id), so the grabber check is what stops a
    # man throwing somebody another man is holding.
    from kirby_combat.actions.grab import Grab

    held_by_actor = frozenset(
        e.id for e in enemies
        if Grab.is_grabbed(session, e.id) == (True, actor_id)
    )
    physical_hold, paralysis_hold = _entangle_holds(session, actor_id)
    from kirby_combat.actions.reactive.blocking import block_follow_ups
    from kirby_combat.weapons import weapons_in_play

    menu = enumerate_actions(
        actor, targets,
        has_scene=scene is not None,
        scene=scene,
        # Authored constructs AND the scene's own destructible walls ---
        # see `constructs_in`. The projection existed and nothing called
        # it, so no building in any fight this engine ever ran was a thing
        # you could hit.
        constructs=((constructs_in(scene, session=session) or None)
                    if scene is not None else None),
        distances=distances,
        # HOW HE CAN MOVE. `enumerate_actions` has a whole movement block ---
        # every mode he owns (Flight, Leaping, Teleportation ...) walked
        # through `movement_reach`, and the only `move_strike` offer that
        # checks the path --- gated on this parameter, and this caller never
        # passed it. So every fight ran the scene-without-movement fallback:
        # an unchecked running half-move, whatever the man could do. A
        # mentalist with 30 m of Flight was never offered a metre of it
        # (prod fight 33bf8bee, 2026-10-26), and closing offers walked into
        # walls. Same shape as `scene` and `concealment` above.
        # A movement power that draws on an empty Reserve goes nowhere
        # (6E1 p.205). RULING: offered only while the Reserve can pay for a
        # full move, so no offer promises metres it cannot buy.
        movement=[c for c in actor.movement_view()
                  if not getattr(c, "uses_end_reserve", False)
                  or _reserve_end_left(session, actor) is None
                  or c.end_cost <= _reserve_end_left(session, actor)],
        held_target_ids=held_by_actor or None,
        # AND WHO IS HOLDING HIM. 6E2 p.64 gives a grabbed man an
        # immediate Casual STR roll to break free; the ladder below was
        # keyed to Entangle only, so he had no offer at all.
        grabbed_by=Grab.is_grabbed(session, actor_id)[1],
        # THE FRAMEWORK GATE, fed from the build and the fight's own log.
        # `slot_allocation` was a parameter the caller had to keep in step
        # with reallocations it was not otherwise tracking; `allocation_for`
        # assembles it from `framework_view()` (the reserve and slot costs)
        # and the log (which slots this fight switched on).
        slot_allocation=allocation_for(session, actor),
        # ONE ABORT A PHASE. `mark_aborting` refuses a second and raises,
        # which escapes `on_unresolvable="skip"` and kills the fight --- it
        # killed the O.K. Corral benchmark the first time a man dodged
        # twice. Computed here because enumeration holds no session, the
        # same way `slot_allocation` above is assembled by this caller.
        # MAY HE ABORT AT ALL --- one question, and `mark_aborting`
        # refuses for two reasons. This asked only whether he had already
        # aborted; 6E2 p.104, a man Stunned or recovering from it cannot Abort to
        # a defensive Action was left to escape as a ValueError past
        # `on_unresolvable="skip"`, which is what it did to a model-driven street
        # fight.
        can_abort=not (
            is_aborting(session, actor_id)
            or stunned_or_recovering_for(session, actor_id)
            or (rage is not None and not rage.may_abort)
        ),
        # AMMUNITION. `used_charges` sat on `HeroCombatState` for a long
        # time, documented and serialized both ways, written by nothing
        # and read by nothing, so nobody ever had to reload. Folded from
        # the log here for the same reason everything else is.
        spent_charges=spent_charges(session, actor_id),
        # AND WHAT IS LEFT IN HIS BATTERY (6E1 p.205): a power that draws on
        # an Endurance Reserve is not offered when the Reserve cannot pay
        # for it. Folded from the log like the ammunition above.
        reserve_end_left=_reserve_end_left(session, actor),
        # WHAT HE IS CARRYING. `throw_object` is offered only when these
        # two are supplied, and nothing supplied them --- so a fighter
        # picked a wagon up and the next Phase's menu had no idea, offered
        # the pickup again, and he lifted the same wagon eleven times.
        # Folded from the log here for the same reason `slot_allocation`
        # is: it lives in the fight, not in the caller.
        actor_holding=_held is not None,
        held_construct_id=_held,
        # WHOM HE PERCEIVES, in one `Sight` read off the fight: who is
        # Hidden or Invisible (a man who had just vanished stayed on
        # everybody's list while this caller passed no concealment), his
        # Flashed Sense Groups (6E2 p.7, p.125: a Sight-Flashed man drops to
        # the blind tier), his Mind Scan locks (6E1 p.263's two-way
        # circuit), and this Phase's RECORDED perception dice
        # (`sight.roll_perception`, rolled at the top of his Phase; RULING
        # F10). The gate, the adjustment offers and the page all read it.
        sight=Sight.for_session(session, actor_id),
        # WHO IS ON HIS SIDE. Enumeration had only ever been handed
        # ENEMIES, so an ally-targeted offer had nothing to name --- Aid
        # and Healing surface with `target_id=None` for exactly that
        # reason. Stabilizing a dying man (6E2 p.107) cannot: the roll's
        # difficulty depends on WHICH man is bleeding. Already computed
        # just below for the PhaseSituation.
        # STANDING AND FALLEN BOTH. `allies_of` excludes the down,
        # which is right for "who can help me fight" and exactly wrong
        # for the man on the ground who needs somebody to kneel beside
        # him.
        allies=allies,
        # WHO IS ALREADY STABLE: a fallen ally someone has stopped bleeding
        # is offered no second roll (6E2 p.107), read off the log here.
        stabilized=frozenset(a.id for a in allies if is_stabilized(session, a.id)),
        # LOCKOUT (6E1 p.386): a framework slot bought with it shuts its
        # siblings out while it is in use. The parameter has existed since
        # the driver's PR-96 and this caller never passed it, so the
        # limitation cost nothing. Folded from the log; see `lockout.py`.
        blocked_lockout_ids=blocked_lockout_ids(session, actor) or None,
        # IMAGES HE TAKES FOR MEN (6E1 p.236-237). See `actions/decoys.py`.
        decoy_targets=decoy_targets_for(
            session, actor_id, {e.id for e in enemies}) or None,
        # WHAT HE KEEPS UP: a turn-off offer for each (6E2 p.18, `kept_up`).
        kept_up_items=kept_up(session, owner_id=actor_id),
        # ENTANGLED, PHYSICALLY OR MENTALLY: the menu is the escape ladder
        # (6E1 p.215, p.217). See `_entangle_holds`.
        physical_entangle=physical_hold,
        mental_paralysis=paralysis_hold,
        # ON THE GROUND. Prone had sources and no way out; the menu now
        # offers getting up (6E2 p.49).
        prone=is_prone(session, actor_id),
        # WHAT IS IN WHOSE HAND, AND WHAT IS ON THE GROUND (`kirby_combat.
        # weapons`): a Disarm or Takeaway names a weapon he is holding, and a
        # dropped one can be picked up. Folded from the log, like the rest.
        weapons=weapons_in_play(session),
        # WHOSE BLOW HE BLOCKED since he last acted: what a Must Follow Block
        # maneuver may answer (`reactive.blocking.block_follow_ups`).
        block_follow_ups=block_follow_ups(session, actor_id),
        # A HAYMAKER IN THE AIR (6E2 p.68): no second one until it lands.
        haymaker_pending=_haymaker.pending(session, actor_id) is not None,
    )
    # THE NUMBER SHOWN IS THE NUMBER ROLLED (RULING F14; size-rereview3.md
    # B7). Enumeration holds no session and prints the sheet's to-hit; the
    # fight's conditions and the Grab are folded here, by the door's own fold.
    from kirby_combat.loop.resolvers import menu_to_hit

    menu = menu_to_hit(session, actor, menu)
    if partners:
        partner_ids = {c.id for c in partners}
        aimed = [a for a in menu if a.target_id in partner_ids]
        menu = ([a for a in menu if a.target_id not in partner_ids]
                + betrayal_offers(session, actor, aimed))
    if physical_hold is None and paralysis_hold is None:
        # WHAT A PHASE IN HALVES ADDS: a Half Move (6E2 p.24), calling a
        # raging friend back (6E1 p.422), and breaking a friend's Entangle
        # off him (6E1 p.216-217). Not to a man in an Entangle, whose menu IS
        # his escape ladder (6E1 p.215).
        menu = (menu + half_move_offers(session, actor, menu)
                + snap_out_offers(session, actor, allies)
                + attack_entangle_offers(session, actor, allies, menu, reach_m))
        # A TRUCE, CALLED OR ANSWERED (`truce`; ruling 2026-11-30): free
        # speech. Not to a man in an Entangle or Mental Paralysis, whose
        # menu IS his escape ladder (a conservative call, not a ruling).
        from kirby_combat.truce import truce_offers

        menu = menu + truce_offers(session, actor)
    else:
        menu = ladder_for(session, actor_id, menu)
    # A LAST RESORT, and only then (squad tactics spec 7): a Self Only damaging
    # power, when capture is imminent or he judged the squad lost. Added BEFORE
    # the narrowings below so that they cut it like any other offer:
    #   * Mind Control's withdraw (`WITHDRAW_KINDS`) drops it: a man ordered
    #     to withdraw does nothing else;
    #   * a rage (`RageMenu.narrowed`) drops it: he fights only his target;
    #   * the Phase's time filters (`rest_of_phase` and the rest) price it as
    #     the Attack Action it is.
    menu = menu + self_destruct_offers(session, actor)
    # HIS HANDS AND HIS AMMUNITION (`holster`, `reload`, `clip_offers`):
    # draw, put away or drop a weapon; change Clips on a power bought with
    # them (6E1 p.369); take clips off a downed man, hand one to an ally, or
    # take the load out of a gun (realistic ammunition, rulings 5-7).
    from kirby_combat.actions.clip_offers import clip_offers
    from kirby_combat.holster import hand_offers
    from kirby_combat.reload import reload_offers

    menu = (menu + hand_offers(session, actor) + reload_offers(session, actor)
            + clip_offers(session, actor))
    if obeyed.withdraw:
        menu = [a for a in menu if a.kind in WITHDRAW_KINDS]
    if rage is not None:
        menu = RageMenu.narrowed(menu)
    # FLINCHING FROM A WOUND (6E2 p.108, `wounds`): a failed Wounding roll
    # takes the offence out of his next Phase. Dodge and cover stay.
    from kirby_combat.statuses import FLINCHING, statuses_for
    from kirby_combat.wounds import without_offence

    if FLINCHING in statuses_for(session, actor_id):
        menu = without_offence(menu)
    # HIS NERVE BROKE (`nerve`): he breaks off, and does nothing else; with
    # nowhere to break off to, only what keeps him alive.
    from kirby_combat.nerve import FLED, flee_menu, nerve_state

    if nerve_state(session, actor_id) == FLED:
        menu = flee_menu(menu) or without_offence(menu)
    # ONE FREE PRESENCE ATTACK A PHASE (a ruling; see `in_the_phase`).
    if presence_attack_made_this_phase(session, actor_id):
        menu = [a for a in menu if a.kind not in PRESENCE_KINDS]
    # AND NONE WITH NO DICE LEFT. Each repeat at the same man is -1d6 (6E2
    # p.138); a shout down to 0d6 can affect nobody and is not offered.
    menu = without_spent_shouts(session, actor, menu, enemies)
    menu = stating_the_dice(session, actor, menu, enemies)
    # ONE CHANGE OF IDENTITY A PHASE. After a Zero Phase change the same
    # Phase comes back to him (below, in `run_guarded_phase`), and offering the
    # change again would let him flicker in and out of costume for ever.
    if identity_changed_this_phase(session, actor_id):
        menu = [a for a in menu if a.kind not in IDENTITY_KINDS]
    # ONE MULTIPOWER REALLOCATION A PHASE (6E1 p.408), for the same reason:
    # it is a Zero Phase Action and the Phase comes back to him after it.
    if reallocated_this_phase(session, actor_id):
        menu = [a for a in menu if a.kind != REALLOCATE_KIND]
    # ONE JOIN A STRIKE, AND ONLY WITH AN ATTACK TO FOLLOW. Joining a
    # Coordinated attack is a Half Phase (`action_time`) made for the attack
    # after it (6E2 p.44): not offered twice in a Segment, and not as the
    # second half of a Phase, which would leave him nothing to attack with.
    from kirby_combat.coordination import joined_this_segment

    if (joined_this_segment(session, actor_id)
            or phase_so_far(session, actor_id).half_kinds):
        menu = [a for a in menu if a.kind != "coordinate"]
    # WHAT IS LEFT OF THE PHASE (6E2 p.18). After a first Half Phase Action
    # only what fits in the second; and a very impressed man acts for only a Half
    # Phase in his next Phase (6E2 p.137) from the start.
    # See `kirby_combat/action_time.py`.
    menu = rest_of_phase(session, actor_id, menu)
    # NO CONCENTRATION AFTER MOVING: he may move no more than 2m a Phase (6E1
    # p.372), so not in a Phase whose first half moved him.
    menu = not_after_moving(phase_so_far(session, actor_id).half_kinds, menu)
    # A HELD HALF PHASE is used as one (6E2 p.20: he may take a Half Phase Action
    # and Hold the other Half Phase).
    if holds_only_a_half(session, actor_id):
        menu = [a for a in menu if fits_in_a_half(a)]
    # WHAT THE ENGINE CANNOT CARRY OUT IS NOT OFFERED: a shaped power
    # (Area, Constant, Damage Over Time, Side Effects) on a kind that never
    # reaches the attack door, any modifier part `power_modifiers` cannot
    # resolve, and a Locked Out Damage Over Time (6E1 p.330).
    from kirby_combat.attack_shapes import offers_the_engine_can_keep
    from kirby_combat.standing_areas import standing_offers

    menu = offers_the_engine_can_keep(session, actor_id, menu)
    # A Damage Shield is raised, never fired; an always-on aura is never
    # fired at all (6E1 p.128, p.321). See `standing_areas.standing_offers`.
    menu = standing_offers(session, actor_id, menu)
    # DESOLID OR SOLID (6E1 p.190-191): nothing crosses that line but what
    # the page lets through (`desolidification.across_the_line`). And the
    # personal powers he can switch on, Desolidification and Invisibility
    # (6E2 p.18, `switched_powers`).
    from kirby_combat.desolidification import across_the_line
    from kirby_combat.switched_powers import turn_on_offers

    menu = across_the_line(session, actor_id, menu)
    # WHAT THE GM HAS RULED CANNOT REACH HIM: an offer whose every delivery
    # route is closed on its target (a body fact, or Self-Contained
    # Breathing, 6E1 p.245) is not offered, and the page is told why
    # (`rulings.rulings_gate`).
    from kirby_combat.rulings import rulings_gate

    menu, withheld = rulings_gate(session, actor_id, menu)
    menu = menu + turn_on_offers(session, actor, template=session.template)
    # NO RECOVERY HOLDING HIS BREATH (6E2 p.130): not offered for nothing.
    from kirby_combat.recovery_limits import without_futile_recovery

    menu = without_futile_recovery(session, actor_id, menu)
    # A BRACE (6E2 p.60), a Zero Phase Action (6E2 p.23): read off the menu
    # as it now stands, so it is offered only beside a Ranged attack he may
    # still make; not once he has moved this Phase or while braced. Not to a
    # man in an Entangle or Mental Paralysis, whose menu IS his escape
    # ladder (6E1 p.215, p.217), as with the Half Phase offers above.
    if physical_hold is None and paralysis_hold is None:
        from kirby_combat.actions.brace import brace_offers

        menu = menu + brace_offers(session, actor, menu)
    # WHO AN AREA WOULD CATCH, on the offer (`area_attack.mark_area_catches`).
    from kirby_combat.actions.area_attack import mark_area_catches

    menu = mark_area_catches(session, actor, menu)
    # WHAT STRIKES THIS MAN: an offer at someone his Deadly Blow applies to
    # carries its Damage Classes and says so (6E1 p.113, `dc_talents`).
    from kirby_combat.talents.dc_talents import with_deadly_blows

    menu = with_deadly_blows(session, actor_id, menu)
    # A GRABBED MAN (RULINGS F16, F17; 6E2 p.63, p.66): no maneuver but
    # Strike and no movement. LAST, over the whole menu, so no offer added
    # above (Brace, a Half Move, a hand or reload offer) gets past it.
    if Grab.is_grabbed(session, actor_id)[0]:
        from kirby_combat.enumeration import held_man_menu

        menu = held_man_menu(menu)
    situation = PhaseSituation(
        actor=actor, menu=menu, enemies=enemies,
        allies=[a for a in allies if not is_down(a)],
        # THE MAN ON THE GROUND, kept in his own list. The menu above
        # already gets standing and fallen both; this object did not, so
        # the tactic layer could not see the ally it was supposed to
        # save and `stabilize` was offered 39 times and chosen never.
        # A separate field rather than a widened `allies` because three
        # tactics read that one as "who can help me fight".
        fallen_allies=[a for a in allies if is_down(a)],
        # THE SAME DISTANCES THE MENU WAS BUILT FROM. Computed once above
        # for `enumerate_actions` and handed on rather than measured
        # twice, so a tactic and the offer it names cannot disagree about
        # who is adjacent.
        distances_m=dict(distances or {}),
        reach_m=reach_m,
        session=session,
        segment=session.timeline.segment, turn=session.timeline.turn,
        withheld=withheld,
    )
    return situation


def check_fight_ready(session: "CombatSession", *, template: "CombatTemplate") -> None:
    """Refuse a fight that cannot step, before it does: the one readiness
    check both entry points (`run_guarded_phase`, `run_encounter`) call.

    In order, each raising by name:
      * no terms (`ending.terms_of`, `FightTermsMissing`): no default;
      * a MONEY fight with a fighter restored from a snapshot
        (`money_gear.check_builds_present`, `MoneyRulesNeedTheBuild`): no
        money rule could read him;
      * a money weapon whose STR Minimum cannot be read
        (`money_gear.check_str_minimums`, `StrMinimumUnreadable`), here
        rather than mid-swing;
      * a money weapon with no stated Weapon Familiarity group
        (`weapon_groups.check_weapon_groups`, `WeaponGroupMissing`);
      * a real-object weapon with Charges and no stated calibre
        (`ammunition.check_calibres`, `CalibreMissing`; 6E1 p.369): a no-op
        in a fight that tracks no real objects;
      * a real-object weapon with Charges whose clips were never issued
        (`ammunition.check_clips_issued`, `ClipsNotIssued`): without them
        it would count its Charges the old way; a no-op likewise;
      * a rolled money defense whose roll cannot be read, or, where the
        fight uses Hit Locations for him, whose coverage was never stated
        (`armor_coverage.check_armor_coverage`, `ArmorRollUnreadable`,
        `ArmorCoverageMissing`; 6E1 p.392, 6E2 p.110), under ``template``,
        the one the loop resolves (`Encounter._resolve_template`) and hands
        the attack door, so the start check and the hit cannot disagree;
      * a Reduced By Range attack that is Constant or Damage Over Time
        (`resolution.reduced_by_range.check_reduced_by_range`,
        `ReducedByRangeLingers`; 6E1 p.388, p.127, p.329): its later doses
        have no range to thin by. Any fight.
    The money checks (the second to the fifth, bar the calibre and clip
    ones) are no-ops in a POINTS fight.
    """
    from kirby_combat.ammunition import check_calibres, check_clips_issued
    from kirby_combat.armor_coverage import check_armor_coverage
    from kirby_combat.ending import terms_of
    from kirby_combat.money_gear import check_builds_present, check_str_minimums
    from kirby_combat.resolution.reduced_by_range import check_reduced_by_range
    from kirby_combat.weapon_groups import check_weapon_groups

    terms_of(session)
    check_builds_present(session)
    check_str_minimums(session)
    check_weapon_groups(session)
    check_calibres(session)
    check_clips_issued(session)
    check_armor_coverage(session, template=template)
    check_reduced_by_range(session)


def _conclude_decided(session: "CombatSession") -> "CombatSession | None":
    """The fight's stop condition says it is over: conclude it as
    ``Ending.DECIDED`` with the verdict's winner, by its terms (ended, or put
    to the GM). None when the verdict is not over, or when nothing was
    written because the GM already declined this verdict.

    The one place both ends of a fight conclude a decision: the step that
    finds it decided (`_end_of_the_fight`) and the turn guard
    (`_conclude_by_guard`)."""
    from kirby_combat.ending import Ending, conclude, verdict_of

    verdict = verdict_of(session)
    if not verdict.over:
        return None
    after = conclude(session, Ending.DECIDED,
                     verdict.winner.id if verdict.winner is not None else None)
    return None if after is session else after


def _end_of_the_fight(encounter: "Encounter", log_before: int, *,
                      template: "CombatTemplate") -> "PhaseResult | None":
    """The PhaseResult that stops this step at the end of the fight, or None
    to step on. See `run_guarded_phase`'s docstring and `kirby_combat.ending`."""
    from kirby_combat.ending import ended, open_proposal

    session = encounter.sessions[0]
    check_fight_ready(session, template=template)  # no terms, or a money rule it cannot read
    if ended(session) is not None:
        return PhaseResult(encounter=encounter, kind="ended",
                           notes=["the fight has ended"])
    if open_proposal(session) is not None:
        return PhaseResult(encounter=encounter, kind="end_question",
                           notes=["the end is proposed; awaiting the GM"])
    after = _conclude_decided(session)
    if after is None:
        return None  # not decided, or the GM declined this verdict: it carries on
    return PhaseResult(
        encounter=_with(encounter, after),
        kind="ended" if ended(after) is not None else "end_question",
        events=list(after.event_log[log_before:]),
    )


def run_phase(
    encounter: "Encounter",
    chooser: Chooser,
    *,
    roller,
    on_unresolvable: str = "raise",
    campaign: Any = None,
) -> PhaseResult:
    """The step WITHOUT THE FIGHT'S GUARDS: `run_guarded_phase` with neither guard read.

    NOT THE IMPORT SURFACE (0.51.0, plan 3b item 6). An unguarded public step is how plan 3's
    F2 happened (a player's fight stepped through it played Turn 4 of a three-Turn fight), so
    it left ``kirby_combat.__all__`` and nothing in this repository calls it; a docstring
    warning was the rejected alternative, because a warning is not a control. It stays only
    while consumers' tests (kirby-ai, the campaign service) still import it from
    ``kirby_combat.loop``, and goes once they have moved. Its defaults go with it.
    """
    return _step(encounter, chooser, roller=roller, on_unresolvable=on_unresolvable,
                 campaign=campaign, guards=None)


def run_guarded_phase(
    encounter: "Encounter",
    chooser: Chooser,
    *,
    roller,
    guards: FightGuards,
    on_unresolvable: str,
    campaign: Any,
) -> PhaseResult:
    """Step the WHOLE fight by one Phase, the clock included, with the fight's guards:
    the step a consumer that drives a fight one Phase at a time takes, and the step
    `run_encounter` loops over. The one step door on the import surface (plan 3b item 6).

    THE GUARDS ARE READ OFF THE FIGHT, after the end of the fight is asked
    (an ended fight, an open question to the GM and a decided fight are
    answered first, as for every step) and before anything moves:
    ``stalemate_after`` against the quiet Phases on its log, ``max_turns``
    against its own Turn number. The turn guard is read AGAIN as the clock
    moves to the next actor: the step that finishes the last allowed Turn
    (its Post-Segment 12 included) stops the clock there, before the next
    Turn's first Segment is resolved, and concludes the fight. So nothing
    of a Turn past ``max_turns`` happens: no acting order, no Segment-start
    effects, no Phase. (Read only before the step, the run played the first
    Phase of the next Turn and stopped after it.)

    When one trips, the fight is concluded by its terms with the guard's
    `Ending` (an auto-stop fight ends; an ask fight puts it to the GM) and
    the step answers with no actor: ``kind`` "ended" or "end_question",
    ``guard`` the guard that tripped, ``events`` everything it wrote (the
    clock's included). The turn guard does not split a decision from its
    end: a fight already decided is concluded as decided. A guard the GM has
    declined does not stop the fight again. Every argument is required (no
    defaults).

    THE ONE STEP DOOR. This used to take a session and stop dead at the
    end of a Segment: once the order was spent it returned
    ``actor_id=None`` for ever, and only ``Encounter.run_segment`` /
    ``advance_segment`` could move on. ``run_encounter`` knew that and
    held the advance logic itself, so a consumer that steps a fight one
    Phase at a time --- which is exactly what a networked consumer does
    --- could not finish one, and the only alternative was a second copy
    of the advance.

    So the advance lives here, in the one place, and ``run_encounter`` is
    a loop over this function plus its guards. When the current Segment's
    order is spent (or none has been resolved yet) this resolves the next
    one, advancing the Segment and the Turn through
    ``Encounter.advance_segment`` --- which is what fires 6E2 p.129's
    free Post-Segment 12 Recovery, p.107's bleeding, the Adjustment fade
    and ``SegmentAdvanced`` --- until it finds a Segment somebody can act
    in.

    It takes the ``Encounter`` because that is where the clock is; the
    template is resolved from the Encounter and the campaign exactly as
    ``advance_segment`` and ``run_segment`` resolve it, rather than being
    passed in beside them where the two could disagree. The result
    carries the new ``Encounter``; ``result.session`` is a view of it.

    THE OPENING SPLITS COME FIRST. While any Multipower in the fight has no
    split stated (`pending_openings`), a call poses the first of them and
    returns, before any Segment begins: ``actor_id`` is that combatant and
    ``kind`` is ``"opening_split"`` (`_pose_opening`, 6E1 p.402-404).

    ``actor_id`` is ``None`` only at the END OF THE FIGHT
    (`kirby_combat.ending`): ``kind="ended"`` once ``SessionEnded`` is in
    the log, ``kind="end_question"`` while an ``EndProposed`` awaits the
    GM. The fight's own TERMS (``FightTermsStated``) say when it is over
    and who confirms it; a fight without them raises ``FightTermsMissing``.
    Every other return has an actor.

    ``roller`` serves both contracts. Resolvers want a dice object; 6E2
    p.19's tie-break wants a zero-argument callable, because it is a
    contested DEX Roll. The adaptation is here rather than in every
    caller --- and here rather than in ``run_encounter``, so a fight
    stepped one Phase at a time draws the same dice in the same order as
    one driven by ``run_encounter``.

    ``on_unresolvable`` governs a chosen kind the registry cannot execute.
    ``"raise"`` surfaces ``UnresolvableAction`` naming the
    kind. ``"skip"`` records it on the result and spends the Phase, for a
    caller who wants a long fight to make progress while the registry is
    still filling --- 52 kinds are enumerable and 4 are resolvable today.
    A skip is never silent.
    """
    if not isinstance(guards, FightGuards):
        raise TypeError(f"guards must be FightGuards, got {type(guards).__name__}")
    return _step(encounter, chooser, roller=roller, on_unresolvable=on_unresolvable,
                 campaign=campaign, guards=guards)


class _WouldPlay(Exception):
    """Raised by `end_if_due`'s seat when the step asks it anything: a Phase (or an opening
    split, a Holder's question, a leader's orders) is to come, so no end is due. Never leaves
    this module."""


class _MayNotBeAsked:
    """`end_if_due`'s seat. Any question means a Phase is to play."""

    def give_orders(self, page: Any) -> Any:
        raise _WouldPlay

    def choose(self, situation: PhaseSituation) -> str:
        raise _WouldPlay


def end_if_due(
    encounter: Encounter,
    *,
    roller,
    guards: FightGuards,
    campaign: Any,
) -> PhaseResult | None:
    """The step that writes the fight's end, when the next guarded step would write it before
    anybody's Phase; None when that step plays a Phase (and nothing is written).

    THE SEAM FOR AN END AT THE LIMIT (plan 3b item 7). A player's fight is stepped one
    declaration at a time, and when the declared Phase is the last one its guards allow (the
    last Phase of Turn ``max_turns``, or the one that brings the quiet count to
    ``stalemate_after``), only the NEXT `run_guarded_phase` writes the end. The player has no
    next step: their page is withheld at the limit (`capture_situation` answers None). A
    consumer that has just run the declared Phase asks this, and stores what it answers.

    IT IS THAT NEXT STEP. `run_guarded_phase` runs with a seat that may not be asked: where the
    step would ask anyone anything (an opening split, a Holder's question, a leader's orders,
    a Phase's page) a Phase is to come, the run is dropped and the answer is None. Otherwise the
    step's own result is the answer, so the end is written exactly as `run_guarded_phase` writes
    it: the guard's ``Ending`` by the fight's terms (``guard`` set, ``notes`` saying what it
    read), the last Turn's wrap before a turn limit, a decision concluded as decided. A step
    that ran a Phase without asking anyone (a man with nothing he may choose) is not an end,
    and answers None too. ``encounter`` is never changed (a session is a value); an end is in
    the answer's ``encounter``.

    Also answers an end the step finds rather than writes: a fight already ended (``kind``
    "ended", no events) or awaiting the GM's answer (``kind`` "end_question"), each with
    ``guard`` None.

    STORE EVERY ANSWER THAT IS NOT None. Each one is what the next step would write without
    asking anybody, and ``guard`` is only a label for what tripped: after a player's deciding
    Phase the answer is the fight concluded as decided, with ``guard`` None, and a consumer that
    stored only answers with ``guard`` set would leave that fight unconcluded until some later
    step came along. Read ``guard`` to say WHY it ended, never to decide WHETHER to store it.

    ``roller`` is the dice of the step this stands in for, as in `capture_situation`: the
    advance to the end of the last Turn can roll (Segment-start effects, a Haymaker, the Post-
    Segment 12 rage roll). WHEN THE ANSWER IS None THE ROLLER HAS BEEN SPENT: the advance may
    have rolled before the seat was asked and the run dropped. The real step must get a fresh
    roller made from the same seed (or the consumer's own per-step derivation), never the
    object handed here. Every argument is required.
    """
    if not isinstance(guards, FightGuards):
        raise TypeError(f"guards must be FightGuards, got {type(guards).__name__}")
    try:
        step = run_guarded_phase(encounter, _MayNotBeAsked(), roller=roller, guards=guards,
                                 on_unresolvable="raise", campaign=campaign)
    except _WouldPlay:
        return None
    return step if step.actor_id is None else None


def _step(
    encounter: "Encounter",
    chooser: Chooser,
    *,
    roller,
    on_unresolvable: str,
    campaign: Any,
    guards: FightGuards | None,
) -> PhaseResult:
    """`run_phase` (``guards`` None) and `run_guarded_phase`: one body."""
    _require_one_fight(encounter)
    if on_unresolvable not in ("raise", "skip"):
        raise ValueError(f"on_unresolvable must be 'raise' or 'skip', got {on_unresolvable!r}")

    template = encounter._resolve_template(campaign)

    # EVERYTHING THIS CALL WRITES DOWN, measured rather than assembled.
    # `PhaseResult.events` used to be built piecewise from the sub-calls
    # -- the skips, the resolver's own events, the spend -- and the
    # clock's events were simply not among them: `run_segment`'s
    # `ActingOrderResolved`, `advance_segment`'s `SegmentAdvanced` and the
    # free Post-Segment 12 `RecoveryTaken` went into the log and were
    # never handed back. Measured by a consumer over eight Phases: four
    # steps lost events outright and one returned three of its nine, so a
    # consumer persisting what it is handed raised `event sequence
    # mismatch: expected 2, got 3` on its second step.
    #
    # A list assembled from the parts is a second statement of "what
    # happened this Phase", and it disagreed with the log. The log is the
    # record; this is the tail of it.
    log_before = len(encounter.sessions[0].event_log)

    # TWO ROLLER CONTRACTS, RECONCILED HERE --- see the docstring. Passing
    # the dice object straight into the tie-break raises `'RandomRoller'
    # object is not callable`, which reads like a bad argument and is
    # really this mismatch.
    def tie_roller() -> list[int]:
        return roller.roll_dice(3, 6)

    # THE END OF THE FIGHT, BEFORE THE CLOCK MOVES (`kirby_combat.ending`).
    # Asked first, so a decided fight cannot be advanced a Segment by
    # somebody asking it for one more Phase. An ended fight writes nothing;
    # an open question to the GM holds it still; a verdict the terms say is
    # final ends it, or is put to the GM. A verdict the GM has declined
    # lets the fight carry on.
    ending = _end_of_the_fight(encounter, log_before, template=template)
    if ending is not None:
        return ending

    # THE FIGHT'S GUARDS, BEFORE ANYTHING MOVES (`run_guarded_phase`).
    if guards is not None:
        stopped = _guard_stop(encounter, guards, log_before, stalemate=True)
        if stopped is not None:
            return stopped

    # THE OPENING SPLITS, BEFORE THE CLOCK MOVES (6E1 p.402-404; spec §5.2,
    # decision 7). One per call, so a seat that cannot answer now (a player:
    # kirby-ai's NoChoice, which kirby-api turns into a paused question)
    # stops the fight exactly where a Phase question would, with nothing
    # written.
    openings = pending_openings(encounter.sessions[0])
    if openings:
        return _pose_opening(encounter, chooser, *openings[0],
                             template=template, roller=roller,
                             log_before=log_before)

    from kirby_combat.ending import Ending

    encounter, actor_id = _advance_to_an_actor(
        encounter, campaign=campaign, tie_roller=tie_roller, roller=roller,
        template=template,
        last_turn=(guards.max_turns if guards is not None
                   and _guard_stands(encounter.sessions[0], Ending.TURN_LIMIT) else None),
    )
    # THE TURN GUARD AGAIN, NOW THE CLOCK HAS MOVED: the advance may have
    # carried the fight to the end of its last Turn (it stops there, before
    # the next Turn's first Segment is resolved). Concluded here, before
    # anybody acts in a Turn the fight may not play.
    if guards is not None:
        stopped = _guard_stop(encounter, guards, log_before, stalemate=False)
        if stopped is not None:
            return stopped
    session = encounter.sessions[0]
    # THE LEADERS ARE NAMED BEFORE ANYBODY ACTS, and again if the clock's own
    # events (bleeding) downed one: `name_leaders` writes only what changed.
    from kirby_combat.squads import name_leaders

    named = name_leaders(session)
    if named is not session:
        encounter = _with(encounter, named)
        session = named
    if actor_id is None:
        # `_advance_to_an_actor` exhausts a whole Turn before giving up,
        # and every combatant with a SPD of at least 1 has a Phase
        # somewhere in a Turn -- so this is not "wait for the next
        # Segment", it is "nobody in this fight can ever act again", and
        # the fight is not decided either (that was asked above). Saying
        # so is the only honest answer; returning a quiet `actor_id=None`
        # is what let a consumer spin.
        raise ValueError(
            f"no combatant in session {session.id!r} could act in a whole "
            f"Turn (Segment {session.timeline.segment}, Turn "
            f"{session.timeline.turn}) and the fight is not decided"
        )

    # HELD ACTIONS, before anything about his Phase (6E2 p.20): a hold whose
    # holder's next Phase Segment has begun is lost, and everyone still
    # Holding is asked whether he acts before this man does. See
    # `loop/reactions.py`.
    session = expire_lapsed_holds(session)
    session, held_before, held_after = ask_holders(
        session, actor_id, chooser, situation_for=_situation_for, roller=roller,
    )
    notes: list[str] = []
    for holder_id, held_action, note in held_before:
        session, note_out = _resolve_out_of_turn(
            session, holder_id, held_action, template=template, roller=roller,
            on_unresolvable=on_unresolvable, note=note,
        )
        notes.append(note_out)

    def _done(session, **fields) -> PhaseResult:
        """Every exit from here on: the Held Actions that lost 6E2 p.20's
        DEX contest go straight after his, whatever his Phase came to."""
        session = _resolve_held_after(
            session, held_after, notes, template=template, roller=roller,
            on_unresolvable=on_unresolvable,
        )
        # A FLIER STUNNED OR KNOCKED OUT FALLS (6E2 p.106), before the zones
        # are asked who came into them, so he can land in one.
        from kirby_combat.out_of_the_air import drop_the_helpless

        session = drop_the_helpless(session, template=template, roller=roller)
        # WHO WALKED INTO A ZONE THIS PHASE, and whether he Recovered and so
        # kept no Constant power up (6E1 p.127, p.330; 6E2 p.129). Here,
        # because every exit of his Phase comes through here.
        from kirby_combat.standing_areas import after_the_phase

        session = after_the_phase(
            session, actor_id, since=log_before,
            recovered=fields.get("kind") == "recover",
            template=template, roller=roller,
        )
        if fields.get("kind") == "recover":
            # Nor his Darkness fields or Images (6E2 p.129).
            from kirby_combat.kept_up import after_a_recovery

            session = after_a_recovery(session, actor_id)
        # WHO WAS FORCED OFF THE BOARD THIS PHASE, and how long he will be
        # gone. Here, after everything his Phase and the Holds did.
        from kirby_combat.off_board import announce

        session = announce(session)
        # WHICH MINOR NPCs ARE DEAD BY RULE (6E2 p.119-120), before the
        # statuses are written, so the DEAD reaches the log this Phase.
        from kirby_combat.mooks import check_mooks

        session = check_mooks(session)
        # WHO LEADS EACH SQUAD, again at once if this Phase downed one
        # (`kirby_combat/squads.py`), after the minor-NPC deaths so a mook
        # leader killed by rule is replaced in the same step.
        from kirby_combat.squads import name_leaders

        session = name_leaders(session)
        fields["notes"] = notes + list(fields.get("notes") or [])
        return _phase_result(encounter, session, log_before,
                             actor_id=actor_id, **fields)

    if is_down(session.combatants[actor_id]):
        # A Held Action used before his Phase put him down: he had a Phase
        # and is in no condition to use it, as `resolve_next_actor` rules.
        session, spent = _mark_acted(session, actor_id, reason="down")
        return _done(session, notes=[f"{actor_id} went down before his Phase"])

    actor = session.combatants[actor_id]

    # BREAKOUT ROLLS FIRST. 6E1 p.149: from his next Phase after a
    # continuing-effect Mental Power lands, he may try to break free; the attempt
    # is subconscious and costs no time, so pass or fail he still acts that
    # Phase. Before anything else about his Phase, because he always gets exactly
    # one Breakout Roll before the effect takes hold (6E1 p.149).
    #
    # NOT TWICE IN ONE PHASE. A Phase can come back to the same man: after a
    # free Presence Attack (No Time, 6E2 p.23) or after he hesitated behind
    # the man who impressed him (6E2 p.137). What is owed "at the top of his
    # Phase" was settled the first time.
    continuing = phase_already_begun(session, actor_id)
    if not continuing:
        # NERVE FIRST (Western Hero p.121, `nerve`): with his side breaking
        # he rolls PRE before he does anything, and a man who surrenders
        # spends the Phase on nothing.
        from kirby_combat.nerve import SURRENDERED as _SURR, nerve_check, nerve_state

        session = nerve_check(session, actor_id, roller=roller)
        if nerve_state(session, actor_id) == _SURR:
            session, spent = _mark_acted(session, actor_id, reason="surrendered")
            return _done(session, notes=[f"{actor_id} surrendered"])
        session = roll_breakouts(session, actor_id, roller)
        # BREAKFALL TO HIS FEET, also taking no time (6E1 p.66: stands up as a
        # Zero Phase Action), so it comes before anything
        # else he does with the Phase. See `standing.breakfall_to_feet`.
        session = breakfall_to_feet(session, actor_id, roller)
        # HIS CONSTANT ATTACKS, paid for and landing before he does
        # anything else (6E1 p.128: paid at the start of his Phase, before he
        # does anything). Before the Stunned gate deliberately: a Stunned man's
        # Constant power turns off (6E1 p.345), and that is decided here.
        from kirby_combat.lingering import maintain_constant_attacks

        session = maintain_constant_attacks(
            session, actor_id, template=template, roller=roller,
        )
        # AND HIS CONSTANT ZONES AND DAMAGE SHIELDS, on the same rule.
        from kirby_combat.standing_areas import maintain_standing_areas

        session = maintain_standing_areas(
            session, actor_id, template=template, roller=roller,
        )
        # AND HIS DARKNESS FIELDS AND IMAGES (6E1 p.186, p.236: up as long as
        # he pays). Their Stunned/Knocked Out check is the end of the
        # Segment's, not this.
        from kirby_combat.kept_up import maintain_kept_up

        session = maintain_kept_up(
            session, actor_id, template=template, roller=roller,
        )
    actor = session.combatants[actor_id]

    # STUNNED. 6E2 p.104: a man Stunned or recovering from it takes no Actions;
    # p.105: in his next full Phase after being Stunned he recovers, and
    # recovering is all he does that Phase. `stunned_or_recovering_for`
    # has folded that window for a long time and gated the CV penalty, the
    # Abort and the move --- and NOTHING gated the Phase, so a Stunned man
    # chose an action every time his Phase came round. In prod fight
    # 33bf8bee a Stunned fighter chose a close-and-strike twice; the move
    # was refused (he cannot move) and the menu offered it again.
    if stunned_or_recovering_for(session, actor_id):
        session, spent = _mark_acted(session, actor_id, reason=STUN_RECOVERY)
        return _done(
            session,
            notes=[f"{actor_id} is Stunned and spends the Phase recovering"],
        )

    # HELD BY TERROR. 6E2 p.137 stops the target outright from `awed`
    # upward, and `presence_effects.can_act` has said so all along --- it
    # was called NOWHERE outside its own module, so a man the rules had
    # frozen took his Phase and shot somebody. Only the half-DCV half of
    # the result was wired in (through the CV seam); the "takes no Action"
    # half did nothing at all.
    #
    # He forfeits ONE Full Phase, not the tier's whole duration: `awed` is
    # five minutes and `overwhelmed` an hour, and gating every Phase would
    # delete a combatant from the fight on one good shout. `forfeit_phase`
    # records the spend so the next Phase is his again.
    #
    # Consumed silently, the same way `next_actor_id` consumes the slot of
    # someone unconscious or gone: they had a Phase and were in no
    # condition to use it.
    if not can_act(session, actor_id):
        session = PresenceEffects.forfeit_phase(session, actor_id)
        session, spent = _mark_acted(session, actor_id)
        return _done(
            session,
            notes=[f"{actor_id} is held by a Presence Attack and forfeits "
                   f"the Phase"],
        )

    # A DISPELLED POWER COMES BACK ON. "Activating a Power" is a Zero Phase
    # Action at the start of a Phase (6E2 p.18), and he can take Actions this
    # Phase (the Stunned and Presence gates above have let him through), so
    # whatever was Dispelled off him is turned on before he chooses
    # (6E1 p.193: the victim of a Dispel may start the power again).
    if not continuing:
        session = restart_dispelled(session, actor_id)
        actor = session.combatants[actor_id]

    # RAGE. 6E1 p.422: each Phase he is in a situation that could Enrage him, he
    # rolls for it; and a raging man rolls to recover when he has finished with
    # his target or run out of END. Only a man who will actually act this Phase
    # rolls.
    if not continuing:
        session = rage_phase_start(session, actor_id, roller)
        actor = session.combatants[actor_id]

    # IMPRESSED. 6E2 p.137: he pauses long enough that the attacker may act
    # before him that Phase. `presence_state` folded who he yields to
    # and nothing read it. If that man still has a Phase to come in this
    # Segment, this one steps back behind it and the Phase is not spent.
    # Only before he has done anything with the Phase: a man who has taken
    # his first Half Phase Action has stopped hesitating.
    owed = hesitation_owed(session, actor_id)
    if (owed is not None and not phase_so_far(session, actor_id).begun
            and can_yield_to(session, actor_id, owed)):
        session = yield_phase(session, actor_id, owed)
        return _done(
            session,
            notes=[f"{actor_id} hesitates; {owed} acts first (6E2 p.137)"],
        )

    # LOST IN A MENTAL ILLUSION (6E1 p.249, EGO+30): the victim no longer deals
    # with his surroundings and does not really carry out those actions. See
    # `_situation_for`, which builds an empty menu for him.
    _roster = Roster(session)
    if obey(
        session, actor, _roster.enemies_of(actor),
        _roster.allies_of(actor) + _roster.fallen_allies_of(actor),
    ).entranced:
        session, spent = _mark_acted(session, actor_id, reason=ENTRANCED)
        return _done(
            session,
            notes=[f"{actor_id} is lost in a Mental Illusion and stands still"],
        )

    # OFF THE BOARD, COMING BACK (Peter's ruling, 2026-10-29). A man
    # Knocked Back, Thrown or shoved past the map's edge spends his Phase
    # getting back to where he crossed it, by the way that gets him there
    # soonest. He is handed no menu: every offer is worked out from a
    # position on the board. See `kirby_combat/off_board.py`.
    if _roster.is_off_board(actor_id):
        from kirby_combat.off_board import come_back

        session, goes_on, note = come_back(session, actor_id, roller=roller)
        if not goes_on:
            session, spent = _mark_acted(session, actor_id)
        return _done(session, notes=[note])

    # SQUAD ORDERS, before his first pick of the Phase. Zero Phase (a RULING
    # on 6E2 p.23, `squads.py`): he still takes his action below. Asked once
    # a Phase: not again when it comes back after a Zero Phase or first Half
    # Phase Action, but NOT `continuing` either --- a leader who hesitated
    # (6E2 p.137) has his Phase back having chosen nothing, and is asked now.
    if not acted_this_phase(session, actor_id):
        session = _ask_for_orders(session, actor_id, chooser)
        # And his INT Roll for the squad being lost, owed once a Phase
        # (`self_destruct.judge_the_squad`).
        session = judge_the_squad(session, actor_id, roller)
        # And his read of the fight (6E1 p.91): Tactics, else INT, once a
        # Phase, for every seat to read (`fight_reading`).
        from kirby_combat.fight_reading import read_the_fight

        session = read_the_fight(session, actor_id, roller)
        # And whom he can find (RULING F10): a Fringe PER roll within 2 m
        # of an Invisible man, a Hidden man's Stealth contest, rolled with
        # the Phase's dice and recorded, so his menu replays it (`sight`).
        from kirby_combat.sight import roll_perception

        session = roll_perception(session, actor_id, roller)

    situation = _situation_for(session, actor_id)
    menu = situation.menu
    if not menu:
        session, spent = _mark_acted(session, actor_id)
        return _done(
            session,
            notes=[f"{actor_id} had no legal action"],
        )

    action = validate_choice(chooser.choose(situation), menu)
    # A SHOT AT A TRUCE PARTNER ends the truce before anything else happens
    # (`truce.end_if_attacking`; ruling 2026-11-30), so the man shot at is
    # an enemy again for his Abort, the attack, and everything after. A shot at
    # a side he only called a truce to takes his offer back (2026-12-29).
    from kirby_combat.truce import end_if_attacking

    session = end_if_attacking(session, actor, action)

    # THE TARGET MAY ABORT, NOW: when an attacker says he is attacking the man,
    # before any dice are rolled (6E2 p.22). His own chooser decides; the Dodge
    # or Block he takes is read at the attack door. See
    # `loop/reactions.react_to_attack`.
    session, reactions = react_to_attack(session, actor, action, chooser,
                                         roller=roller)
    for defender_id, reaction in reactions:
        if reaction is not Reaction.NONE:
            notes.append(f"{defender_id} Aborted to {reaction.value} "
                         f"against {actor_id}")

    try:
        resolved: ResolvedAction = resolve_chosen(
            session, actor, action, template=template, roller=roller,
        )
    except UnresolvableAction:
        if on_unresolvable == "raise":
            raise
        session, spent = _mark_acted(session, actor_id)
        return _done(
            session,
            action_id=action.action_id,
            kind=action.kind, skipped_kind=action.kind,
            notes=[f"no resolver for {action.kind!r}; Phase spent"],
        )

    # AN ATTACK OUT OF HIDING GIVES HIM AWAY --- after it lands, so the
    # attack itself is still Surprised. See `concealment.REVEALING_KINDS`.
    session = break_hide(resolved.session, actor_id, by_kind=action.kind)
    # A POWER BOUGHT WITH CONCENTRATION holds him at 1/2 or 0 DCV until his
    # next Phase (6E1 p.372-373). See `kirby_combat/concentration.py`.
    session = begin_if_concentrating(session, actor_id, action)

    # HOW MUCH OF THE PHASE IT TOOK (6E2 p.18, p.23). The one decision every
    # exit used to make its own way: four Zero Phase kinds each had a branch
    # here and everything else spent the slot, so standing up took the Phase
    # and nobody ever moved and then chose his blow. `action_time` prices
    # every kind; a break-out is priced by how well it went (6E2 p.124).
    time = time_of(action)
    if time is ActionTime.BREAKOUT:
        time = breakout_time(resolved)
    if time is ActionTime.ROLLED:
        from kirby_combat.action_time import rolled_time

        time = rolled_time(resolved)
    if time in (ActionTime.NO_TIME, ActionTime.ZERO, ActionTime.HALF):
        session = record_time(session, actor_id, action, time)
        if time is not ActionTime.HALF or halves_left(session, actor_id) > 0:
            # THE SLOT IS NOT SPENT: the next `run_guarded_phase` hands him the same
            # Phase, with `rest_of_phase` cutting the menu to what is left.
            return _done(
                session, action_id=action.action_id, kind=action.kind,
                result=resolved.result,
                notes=[_goes_on_note(actor_id, action, time)],
            )
        # His last Half Phase Action: the Phase is used up.
    session, spent = _mark_acted(session, actor_id)
    return _done(
        session, action_id=action.action_id, kind=action.kind,
        result=resolved.result,
    )


def _pose_opening(
    encounter: "Encounter", chooser: Chooser, actor_id: str,
    framework_id: str, *, template, roller, log_before: int,
) -> PhaseResult:
    """Ask ``actor_id``'s seat for the split ``framework_id`` opens with,
    hold the answer to the rule, and record it.

    6E1 p.402-404: the reserve is divided among the slots, fixed ones whole
    or not at all, variable ones in any share, within the reserve. The menu
    is ONE `opening_split` offer, a completion offer (`SplitChoice`, nothing
    in force) carrying the presets, the player's standing splits first and
    his standard combat set marked (`SplitChoice.standard`). Its bare id is
    not an answer, so a seat must state a split: none is chosen for him.

    Recorded through the `opening_split` resolver, as `SlotsAllocated(
    opening=True)`. Not a re-split, so 6E1 p.408's once a Phase is not spent
    (`reallocated_this_phase` counts only ``reallocate``). Not a Phase
    either: no Segment has begun, so nothing a Phase owes (Constant powers,
    Held Actions, END) happens here.
    """
    from kirby_combat.enumeration import LegalAction
    from kirby_combat.split_menu import opening_offer

    session = encounter.sessions[0]
    actor = session.combatants[actor_id]
    view = actor.priced_framework(framework_id)
    if view is None:
        # Listed by `framework_view` and not priceable: the split could not
        # be held to the rule (R10), so nothing is asked rather than half.
        raise ValueError(
            f"{actor_id!r} lists Multipower {framework_id!r} and cannot price "
            f"it, so its opening split cannot be checked (6E1 p.402-404)")
    choice, summary = opening_offer(
        view, actor.state.standing_splits.get(framework_id, ()))
    offer = LegalAction(
        action_id=f"{OPENING_KIND}:{framework_id}:split", kind=OPENING_KIND,
        target_id=None, power_xmlid=view.xmlid, power_name=view.name,
        summary=summary, choice=choice,
    )
    roster = Roster(session)
    enemies = roster.enemies_of(actor)
    distances, reach_m = board_facts(session.scene, actor, enemies)
    situation = PhaseSituation(
        actor=actor, menu=[offer],
        enemies=enemies, allies=roster.allies_of(actor),
        fallen_allies=roster.fallen_allies_of(actor),
        session=session, segment=session.timeline.segment,
        turn=session.timeline.turn, opening=True,
        distances_m=dict(distances or {}), reach_m=reach_m,
    )
    action = validate_choice(chooser.choose(situation), [offer])
    # Never skipped (``on_unresolvable``): a split not recorded would be a
    # fight starting on one nobody stated.
    resolved = resolve_chosen(session, actor, action, template=template,
                              roller=roller)
    return _phase_result(
        encounter, resolved.session, log_before, actor_id=actor_id,
        action_id=action.action_id, kind=action.kind, result=resolved.result,
        notes=[f"{actor_id} opens {view.name} (6E1 p.402-404)"],
    )


def _ask_for_orders(session: "CombatSession", actor_id: str, chooser) -> "CombatSession":
    """If ``actor_id`` leads his squad, ask his seat for orders, validate
    them and record them; return the session. See `squads.py`.

    A seat with no ``give_orders`` cannot lead a squad, and is told so by
    name rather than skipped: a leader who silently gives no orders would
    look like a leader who chose to keep them.
    """
    from kirby_combat.side import Side
    from kirby_combat.squads import (
        KEEP_ORDERS, leader_of, orders_page, record_orders, squads_of,
        validate_orders,
    )

    actor = session.combatants[actor_id]
    name = getattr(actor, "squad", None)
    if name is None:
        return session
    side = Side.of(actor)
    if leader_of(session, name, side) != actor_id:
        return session
    give = getattr(chooser, "give_orders", None)
    if give is None:
        raise TypeError(
            f"{actor_id!r} leads squad {name!r} and his chooser "
            f"{type(chooser).__name__} has no give_orders: a squad leader's "
            f"seat must implement OrdersChooser (kirby_combat.loop.chooser)")
    (squad,) = [q for q in squads_of(session) if q.name == name and q.side == side]
    page = orders_page(session, squad, actor_id, situation_for=_situation_for)
    orders = validate_orders(page, give(page))
    if orders is KEEP_ORDERS:
        return session
    return record_orders(session, squad, actor_id, orders)


def _goes_on_note(actor_id: str, action, time: ActionTime) -> str:
    """Say what the Action took, and that the Phase is still his."""
    if is_casual(action):
        why = "Use STR Casually: 0 Phase (6E2 p.23), once a Segment (6E1 p.132)"
    elif KIND_TIMES[action.kind][0] is ActionTime.BREAKOUT:
        why = ("free by twice the BODY needed, so it took no time"
               if time is ActionTime.ZERO else "free with a Half Phase to act") + " (6E2 p.124)"
    else:
        why = KIND_TIMES[action.kind][1]
    taken = {ActionTime.NO_TIME: "takes no time", ActionTime.ZERO: "is a Zero Phase Action",
             ActionTime.HALF: "is a Half Phase Action"}[time]
    return f"{actor_id}'s {action.kind} {taken} ({why}); his Phase goes on"


def _resolve_out_of_turn(
    session: "CombatSession", holder_id: str, action, *,
    template, roller, on_unresolvable: str, note: str,
) -> tuple["CombatSession", str]:
    """Resolve one Held Action used outside the holder's own Phase.

    His Phase was spent when he declared the Hold, so nothing is spent
    here. A defence taken from a Hold is an Abort that costs no further
    Phase (6E2 p.22), so it opens its window through
    `mark_aborting_with_held` rather than the `dodge`/`block` resolvers,
    which would give up his next Phase as well.
    """
    from kirby_combat.actions.reactive.abort import mark_aborting_with_held

    if action.kind in (Reaction.DODGE.value, Reaction.BLOCK.value):
        session, _ = mark_aborting_with_held(
            session, holder_id, to_action=action.kind)
        return session, f"{holder_id} used his Held Action to {action.kind} ({note})"
    holder = session.combatants[holder_id]
    if is_down(holder):
        return session, f"{holder_id} went down before his Held Action"
    # A Held shot at a truce partner breaks the truce too (`truce`).
    from kirby_combat.truce import end_if_attacking

    session = end_if_attacking(session, holder, action)
    try:
        resolved = resolve_chosen(
            session, holder, action, template=template, roller=roller,
        )
    except UnresolvableAction:
        if on_unresolvable == "raise":
            raise
        return session, f"no resolver for {action.kind!r}; {holder_id}'s Held Action lost"
    session = break_hide(resolved.session, holder_id, by_kind=action.kind)
    session = begin_if_concentrating(session, holder_id, action)
    return session, f"{holder_id} used his Held Action: {action.kind} ({note})"


def _resolve_held_after(
    session: "CombatSession", held_after, notes: list[str], *,
    template, roller, on_unresolvable: str,
) -> "CombatSession":
    """The Held Actions that lost 6E2 p.20's DEX contest go straight after."""
    for holder_id, held_action, note in held_after:
        session, note_out = _resolve_out_of_turn(
            session, holder_id, held_action, template=template, roller=roller,
            on_unresolvable=on_unresolvable, note=note,
        )
        notes.append(note_out)
    return session


def nothing_after_phase(phase: PhaseResult) -> None:
    """The `after_phase` of a caller with nothing to do after a step.

    Named rather than left as a default: a caller that stores, publishes or
    stops from the hook and forgot to pass it would otherwise run silently
    with none (no defaults)."""


def run_encounter(
    encounter: "Encounter",
    chooser: Chooser,
    *,
    roller,
    after_phase: Callable[[PhaseResult], None],
    max_turns: int,
    stalemate_after: int,
    on_unresolvable: str,
    expected_sides,
    campaign: Any,
) -> EncounterResult:
    """Drive a fight to its end, or to ``max_turns``.

    THE ONE DRIVER. A caller that stores, publishes or narrates each step,
    or stops on limits of its own, does it from ``after_phase`` rather than
    with a loop of its own, so every fight gets the engine's guards.

    ``after_phase`` is REQUIRED; a caller with nothing to do passes
    `nothing_after_phase`. It is called with a `PhaseResult`, exactly:

      - once after every `run_guarded_phase` call the run makes: each
        Phase, each opening split (``kind`` "opening_split", not counted in
        ``phases``), and the call that finds the fight over or concludes it
        by a guard (``actor_id`` None, ``kind`` "ended" or "end_question";
        ``guard`` set when a guard concluded it, with what that wrote).

    Each call comes after that step's events are in the log and before the
    next step begins, so the events handed to it, in order, are every event
    the run wrote. An exception from it stops the run and propagates
    unchanged; a caller states its own limits by raising its own exception
    from the hook.

    The fight's own TERMS (``FightTermsStated``, `kirby_combat.ending`) say
    which condition decides it and whether its end is final or put to the
    GM. Any number of sides is legal: two teams, a three-way, the battle of
    four armies, or a free-for-all where nobody carries a side label and
    each fighter is their own.

    ``max_turns`` and ``stalemate_after`` are guards, not rules, and both
    read the FIGHT, not the call: ``max_turns`` is the last Turn the fight
    may play (its own Turn number), and ``stalemate_after`` is compared
    with the quiet Phases on its log (`progress.quiet_phases`). So a fight
    driven in many calls, each stopped from the caller's hook, ends exactly
    where the same fight run in one call would, and a fight stepped one
    Phase at a time through `run_guarded_phase` ends there too: this is a
    loop over that step, so the guards have one reading. Once the GM has
    declined a guard's ending, that guard no longer stops the run. When one
    trips, the fight is concluded by its terms with ``Ending.TURN_LIMIT`` /
    ``Ending.STALEMATE``: an auto-stop fight ends; an ask fight puts it to
    the GM and returns ``complete=False`` awaiting the answer. The turn
    guard does not split a decision from its end: a fight its last allowed
    Phase decided is concluded as ``Ending.DECIDED`` with its winner.

    ``EncounterResult.ending`` is the `Ending` written in ``SessionEnded``,
    or None while the fight has not ended (an ask fight awaiting the GM).

    Sides are validated before the first Phase. Two labels differing only
    in case or spacing raise ``AmbiguousSides`` --- a typo that adds an
    army changes who wins, and is otherwise invisible. ``expected_sides``,
    when it names sides, also rejects a side that was never declared,
    which is the only thing that catches a real misspelling; None states
    that the roster is the declaration.

    EVERY ARGUMENT IS STATED (final review I-3): no default, as in
    `run_guarded_phase`, so a caller that forgets a guard is refused at
    the call rather than handed a twenty-Turn fight it never chose.
    ``campaign`` None states that the Encounter's own template rules.
    """
    _require_one_fight(encounter)
    Roster(encounter.sessions[0]).validate(expected=expected_sides)

    check_fight_ready(encounter.sessions[0],  # before anything runs
                      template=encounter._resolve_template(campaign))
    skipped: dict[str, int] = {}

    phases = 0
    turns = 0

    # NO SECOND COPY OF THE ADVANCE. This used to resolve the Segment's
    # order, spend every slot in it, and call `advance_segment` itself,
    # which is why `run_guarded_phase` stopped dead at the end of a Segment and a
    # consumer stepping by Phase could not finish a fight. All of that
    # lives in `run_guarded_phase` now; what is left here is what a DRIVER owns:
    # the loop, the counts and the result. The guards (how many Turns to
    # allow, when to call a fight stalled) are the step's own
    # (`run_guarded_phase`, plan 3 Task 19a), so a fight stepped one Phase
    # at a time keeps them too.
    #
    # BOTH GUARDS READ THE FIGHT, NOT THIS CALL (plan 3 Task 13, rulings N1
    # and N2). A service drives one fight in many calls, stopping each from
    # its hook. Counted per call, ``max_turns`` gave every call a fresh
    # allowance and the quiet count began at nought each time, so a fight
    # run a Turn at a time never reached either. ``max_turns`` is the last
    # Turn the fight may play (its own Turn number), and the quiet Phases are
    # read off its log (`quiet_phases`).
    #
    # A GUARD THE GM HAS DECLINED NO LONGER STOPS THE RUN. An ask fight puts
    # the guard's ending to the GM, and "no" carries on (`ending`): the same
    # verdict is not asked again, so the guard stays down for that fight.
    # Otherwise every later call would conclude on it at once, write nothing
    # and return, and a fight the GM wanted to go on could not be run. With
    # both guards declined, the caller's own budget (its hook) bounds a run.
    #
    # THE GUARDS ARE CHECKED IN EACH STEP, off the fight as it stands, so a
    # caller that stopped a run from its hook and starts another meets the
    # same check at the same place the one long run would have. A fight
    # already ended, or with its end put to the GM, is reported by the step
    # (``actor_id`` None) before any guard is read.
    guards = FightGuards(max_turns=max_turns, stalemate_after=stalemate_after)
    while True:
        start_turn = encounter.turn

        phase = run_guarded_phase(
            encounter, chooser, roller=roller, guards=guards,
            on_unresolvable=on_unresolvable, campaign=campaign,
        )
        encounter = phase.encounter
        turns += encounter.turn - start_turn
        after_phase(phase)

        if phase.actor_id is None:
            # The end of the fight: ended, or a question to the GM; by a
            # guard, the note says which and what it read.
            return _encounter_result(
                encounter, turns, phases, skipped,
                note=phase.notes[0] if phase.guard is not None and phase.notes else None)
        if phase.kind == OPENING_KIND:
            # An opening split is set-up, not a Phase (spec §5.2): not
            # counted, and not "nothing happened" for the stalemate guard.
            continue

        if phase.skipped_kind:
            skipped[phase.skipped_kind] = skipped.get(phase.skipped_kind, 0) + 1
        phases += 1


def _guard_stands(session: CombatSession, ending: Ending) -> bool:
    """False once the GM has declined ``ending`` as nobody's win (the verdict a guard puts):
    the guard is down for the rest of the fight (see `run_encounter`)."""
    from kirby_combat.ending import declined_verdicts

    return (ending.value, None) not in declined_verdicts(session)


def _guard_stop(encounter: "Encounter", guards: FightGuards, log_before: int, *,
                stalemate: bool) -> PhaseResult | None:
    """The step that a tripped guard ends, or None to step on. The stalemate
    guard is read only before the clock moves (``stalemate`` True): the
    advance plays no Phase, so it cannot make a fight quieter. The turn guard
    is read both times (`run_guarded_phase`)."""
    from kirby_combat.ending import Ending

    session = encounter.sessions[0]
    if stalemate:
        quiet = quiet_phases(session)
        if quiet >= guards.stalemate_after and _guard_stands(session, Ending.STALEMATE):
            return _conclude_by_guard(
                encounter, Ending.STALEMATE, log_before,
                note=f"stalemate: nothing happened to anybody for {quiet} Phases")
    if encounter.turn > guards.max_turns and _guard_stands(session, Ending.TURN_LIMIT):
        return _conclude_by_guard(
            encounter, Ending.TURN_LIMIT, log_before,
            note=f"reached the {guards.max_turns}-Turn guard without a decision")
    return None


def _conclude_by_guard(encounter: "Encounter", guard: "Ending", log_before: int, *,
                       note: str) -> PhaseResult:
    """A guard tripped: conclude the fight by its terms, and answer the step
    with everything it wrote since ``log_before`` (the clock's included).

    THE TURN GUARD DOES NOT SPLIT A DECISION FROM ITS END. A Phase on the
    last allowed Turn can decide the fight, and the clock's own events
    (bleeding) can decide it on the way to the next actor. It is concluded
    here as `run_guarded_phase` concludes it (``Ending.DECIDED`` with the verdict's
    winner, `_conclude_decided`), with no guard note, and as the guard's own
    ending only when the GM has already declined that verdict."""
    from kirby_combat.ending import Ending, conclude, ended

    session = encounter.sessions[0]
    after = session
    notes = [note]
    if guard is Ending.TURN_LIMIT:
        decided = _conclude_decided(session)
        if decided is not None:
            after, notes = decided, []
    if after is session:
        after = conclude(session, guard, None)
    encounter = _with(encounter, after)
    return PhaseResult(
        encounter=encounter,
        kind="ended" if ended(after) is not None else "end_question",
        events=list(after.event_log[log_before:]),
        notes=notes,
        guard=guard,
    )


def _encounter_result(encounter: "Encounter", turns: int, phases: int,
                      skipped: dict[str, int], *, note: str | None = None
                      ) -> EncounterResult:
    """What `run_encounter` hands back, read off the log: complete once
    ``SessionEnded`` is there, with its winner; otherwise awaiting the GM."""
    from kirby_combat.ending import Ending, ended, open_proposal

    session = encounter.sessions[0]
    end = ended(session)
    notes = [note] if note else []
    if end is None:
        if open_proposal(session) is not None:
            notes.append("the end is proposed; awaiting the GM")
        return EncounterResult(
            encounter=encounter, turns=turns, phases=phases, complete=False,
            winner=None, skipped_kinds=skipped, notes=notes, ending=None)
    winner = next((side for side in Roster(session).sides
                   if side.id == end.winner), None)
    return EncounterResult(
        encounter=encounter, turns=turns, phases=phases, complete=True,
        winner=winner, skipped_kinds=skipped, notes=notes,
        ending=Ending(end.ending))


def _entangle_holds(session: "CombatSession", actor_id: str):
    """The Entangles holding ``actor_id``, as enumeration's ladder wants them:
    (physical, Mental Paralysis), each None when absent (6E1 p.217 keeps them
    separate).

    THE LADDER WAS NEVER FED. `enumerate_actions` has taken
    `physical_entangle` since 0.7.2 and this loop never passed it --- the api
    driver that did was deleted --- so an Entangled man got his whole menu
    and shot people from inside the glue.

    `takes_no_damage` is the +1 Takes No Damage From Attacks (6E1 p.219),
    which `EntangleApplied` now records: he may use only his STR, so no
    `escape_attack`. The +1/4 and +1/2 levels make it transparent to OUTSIDE
    attacks only; the victim may still attack it from inside (6E1 p.216).
    """
    from kirby_combat.actions.entangle import Entangle, Transparency
    from kirby_combat.enumeration import MentalParalysisState, PhysicalEntangleState

    phys = Entangle.held(session, actor_id, mental_paralysis=False)
    para = Entangle.held(session, actor_id, mental_paralysis=True)
    return (
        PhysicalEntangleState(body=phys.body, pd=phys.pd, ed=phys.ed,
                              no_teleport=phys.no_teleport,
                              takes_no_damage=phys.transparency is Transparency.STR_ONLY)
        if phys is not None else None,
        MentalParalysisState(body=para.body, md=para.md) if para is not None else None,
    )
