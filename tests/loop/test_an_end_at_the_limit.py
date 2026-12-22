"""The end at a fight's limit, written after the Phase that reached it (plan 3b item 7).

A player's fight is stepped one declaration at a time. When the declared Phase is the last the
fight's guards allow (the last Phase of its last Turn, or the Phase that makes the quiet count
reach ``stalemate_after``), the end was written only by the NEXT guarded step, and a player has
no next step: their page is withheld at the limit (`capture_situation` answers None), so the
fight waited for the GM. Peter, 2026-12-22: a player's declaration that reaches the limit writes
the end.

`end_if_due` is the engine's seam for that: after any step, it answers the step that writes the
end when the next guarded step would write it before anybody's Phase, and None when the next step
plays a Phase (nothing written). It IS that next step, run with a seat that may not be asked, so
the end it writes is exactly what `run_guarded_phase` writes, the clock's rows included.
"""
from __future__ import annotations

from conftest import encounter_of, fighter  # tests/loop/conftest.py
from kirby_dice import RandomRoller
from test_stalemate_guard import _AlwaysSets

from kirby_combat import FightGuards, end_if_due, run_guarded_phase
from kirby_combat.ending import Ending, ended
from kirby_combat.loop import FirstLegalChooser
from kirby_combat.side import Side


def _harmless():
    return encounter_of(fighter("a", side=Side.named("x"), dice=1),
                        fighter("b", side=Side.named("y"), dice=1))


def _setters():
    return encounter_of(fighter("a", side=Side.named("x"), dex=23),
                        fighter("b", side=Side.named("y"), dex=18))


def _rows(events):
    return [(e.sequence, e.kind) for e in events]


def _walk(encounter, chooser, *, guards, limit=500):
    """Before every step, ask `end_if_due`; then take the step with the same dice. Returns the
    (due, step) pairs up to and including the step that wrote the end."""
    pairs = []
    for i in range(limit):
        due = end_if_due(encounter, roller=RandomRoller(seed=100 + i), guards=guards,
                         campaign=None)
        step = run_guarded_phase(encounter, chooser, roller=RandomRoller(seed=100 + i),
                                 guards=guards, on_unresolvable="skip", campaign=None)
        pairs.append((due, step))
        if step.actor_id is None:
            return pairs
        encounter = step.encounter
    raise AssertionError("the fight never ended")


def _assert_due_only_at_the_end(pairs):
    *played, (due, end) = pairs
    assert played, "the fight played Phases before its limit"
    assert all(d is None for d, _ in played), "a Phase was still to play: nothing is due"
    assert due is not None, "the step after the last allowed Phase writes the end"
    assert (due.kind, due.guard, due.notes) == (end.kind, end.guard, end.notes)
    assert _rows(due.events) == _rows(end.events), "the end is the guarded step's, row for row"
    assert _rows(due.session.event_log) == _rows(end.session.event_log)
    assert (due.encounter.turn, due.encounter.segment) == (end.encounter.turn, end.encounter.segment)
    return due


def test_the_turn_limit_is_written_after_the_last_allowed_phase():
    due = _assert_due_only_at_the_end(
        _walk(_harmless(), FirstLegalChooser(),
              guards=FightGuards(max_turns=2, stalemate_after=400)))
    assert due.guard is Ending.TURN_LIMIT and due.actor_id is None
    assert ended(due.session).ending == Ending.TURN_LIMIT.value
    # The last Turn's wrap is the end's (its Post-Segment 12 Recovery, 6E2 p.129), never a Phase
    # of the next Turn.
    kinds = [e.kind for e in due.events]
    assert "SegmentAdvanced" in kinds and "PhaseSpent" not in kinds


def test_the_stalemate_is_written_after_the_phase_that_made_the_count():
    due = _assert_due_only_at_the_end(
        _walk(_setters(), _AlwaysSets(), guards=FightGuards(max_turns=40, stalemate_after=6)))
    assert due.guard is Ending.STALEMATE
    assert ended(due.session).ending == Ending.STALEMATE.value


def test_nothing_is_due_while_a_phase_is_to_play():
    encounter = _harmless()
    assert end_if_due(encounter, roller=RandomRoller(seed=1),
                      guards=FightGuards(max_turns=2, stalemate_after=400), campaign=None) is None


def test_an_ended_fight_answers_its_end_and_writes_nothing():
    pairs = _walk(_harmless(), FirstLegalChooser(),
                  guards=FightGuards(max_turns=1, stalemate_after=400))
    over = pairs[-1][1].encounter
    again = end_if_due(over, roller=RandomRoller(seed=9),
                       guards=FightGuards(max_turns=1, stalemate_after=400), campaign=None)
    assert again is not None and again.kind == "ended" and again.events == []
    assert again.guard is None, "no guard tripped in this step: the fight was already over"
