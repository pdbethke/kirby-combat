"""Capture: the situation a Phase would put to its seat, read without running it.

WHY THIS EXISTS. `PhaseResult` carries the encounter, the actor, the action
and every event, and NOT the `PhaseSituation` they came out of. A networked
consumer needs that situation twice before anything is chosen: to show a
player whose Phase it is and what he may do (and to check that the caller
may declare for that man), and to show the live menu of a question a paused
Phase stopped on (a split offer's `SplitChoice` is read live, never
stored). `run_phase` builds the situation over some eighty lines (whose
Phase it is, the menu, the distances, the concealment, the framework
allocation); a consumer assembling a second one would grow a second
enumeration. So the engine runs its own Phase up to the seat and stops
there.

HOW. `run_phase` is handed a capturing seat. Where the Phase would ask it,
the seat raises a private exception holding the situation, and the call
returns it. Nothing is chosen, validated, resolved or rolled past that
point. The encounter is not changed: a session is a value (`apply_event`
returns a new one), and the new one `run_phase` was building is dropped.
The capture draws from the roller it is handed, so that roller is spent:
make it from the step's seed, and make a fresh one from the same seed for
the step itself.

Lifted from kirby-api's harness (`situation_now`, `paused_situation` and the
spies `SeatSpy`, `OwnPhaseSpy`, `QuestionSpy` behind them; plan 3, Task 2).
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from kirby_combat.loop import run as _run
from kirby_combat.loop.chooser import OutOfTurnReason, PhaseSituation
from kirby_combat.loop.run import FightGuards
from kirby_combat.loop.tape import AnswerTape, TapedAnswer, TapeDiverged

if TYPE_CHECKING:
    from kirby_combat.encounter import Encounter


class _Captured(Exception):
    """Raised by a capturing seat once it has the situation. Not an error:
    how a read stops the engine at the seat. Never leaves this module."""

    def __init__(self, situation: PhaseSituation) -> None:
        super().__init__("captured")
        self.situation = situation


class _KeepsOrders:
    """A squad leader is asked for orders at the top of his Phase
    (`give_orders`), before his page. A read asks no seat, so it keeps the
    orders standing with the engine's own ``KEEP_ORDERS``, which records
    nothing (`run._ask_for_orders` moves on); the step that runs the Phase
    asks the leader's real seat, whose new orders may change the page
    (ledger R41)."""

    def give_orders(self, page: Any) -> Any:
        from kirby_combat.squads import KEEP_ORDERS

        return KEEP_ORDERS


class _OwnPhaseCapture(_KeepsOrders):
    """Stops at the ACTOR's own page, not at a Holder's.

    Since kirby-combat 0.22 the first seat call of a Phase can be a Holder's
    question (6E2 p.20), asked before the actor is offered anything. Captured
    there, the Holder's menu would be shown as somebody else's Phase. So a
    Held Action question met on the way is passed with the engine's own first
    offer, ``keep_holding``: it resolves nothing and rolls nothing
    (`reactions.ask_holders` moves on), and the page captured is the actor's
    Phase as it stands now, before any Holder acts. The step that runs the
    Phase asks every Holder's own seat, and a Holder who acts first can
    change the menu, which the engine then judges the declaration against.
    """

    def choose(self, situation: PhaseSituation) -> str:
        from kirby_combat.loop.reactions import KEEP_HOLDING

        oot = situation.out_of_turn
        if oot is not None and oot.reason is OutOfTurnReason.HELD_ACTION:
            return KEEP_HOLDING
        raise _Captured(situation)


class _QuestionCapture(_KeepsOrders):
    """Stops at the first question it is handed: the tape hands it the
    question after the last taped answer."""

    def choose(self, situation: PhaseSituation) -> str:
        raise _Captured(situation)


def capture_situation(encounter: Encounter, *, roller,
                      guards: FightGuards) -> PhaseSituation | None:
    """The actor's own page in the Phase `run_phase` would run next, without
    running it.

    The engine decides whose Phase it is, enumerates the menu and builds the
    situation; nothing is chosen, resolved or written, and ``encounter`` is
    left as it was. A Holder's question on the way is passed with
    ``keep_holding`` and a squad leader's orders are kept standing (see the
    capturing seats above). An opening split is the actor's page
    (``opening`` set).

    None when there is no Phase to offer: the fight is decided or ended, the
    end awaits the GM, or the actor has nothing to choose (no legal action,
    Stunned, held by a Presence Attack, and the like). `run_phase` returns
    before any seat in each of those, so the absence is the engine's answer.

    ``roller`` is the step's dice: the same seed the next step will run with
    gives the page that step will present, because the acting order is rolled
    off the dice.

    ``guards`` are the fight's (`FightGuards`): the page is the guarded
    step's (`run_guarded_phase`), so a fight its guard ends offers nothing
    (None), never a Phase in a Turn it may not play.
    """
    try:
        _run.run_guarded_phase(encounter, _OwnPhaseCapture(), roller=roller,
                               guards=guards, on_unresolvable="raise", campaign=None)
    except _Captured as captured:
        return captured.situation
    return None


def capture_question(encounter: Encounter, tape: Sequence[TapedAnswer], *,
                     roller, guards: FightGuards) -> PhaseSituation:
    """The situation of the question a paused Phase stopped on, as the engine
    builds it now, without answering it.

    The Phase is run again exactly as the step that answers the question
    would run it: the same fight, the same dice (``roller`` re-made from the
    seed the paused run drew from) and an `AnswerTape` replaying ``tape``,
    the answers given before the question. Where the step would hand the
    question to its seat, the tape hands it to a capturing seat instead.
    ``encounter`` is left as it was.

    Raises `TapeDiverged` when the replay asks something other than the tape
    holds, and when it ends without asking anything after the tape: either
    way it is not the Phase that paused, and its menu is not the question's.
    Whether the question reached is the one the consumer stored is the
    consumer's check (`tape.question_of` reads the key).

    ``guards`` are the fight's (`FightGuards`), as the answering step runs
    with them (`run_guarded_phase`), so the replay is that step.
    """
    answering = AnswerTape(_QuestionCapture(), replay=tape)
    try:
        _run.run_guarded_phase(encounter, answering, roller=roller, guards=guards,
                               on_unresolvable="raise", campaign=None)
    except _Captured as captured:
        return captured.situation
    raise TapeDiverged(
        f"the replay of the paused Phase ended without asking its question "
        f"({len(tape)} taped answer(s), {answering.unplayed} never asked for)")


__all__ = ["capture_question", "capture_situation"]
