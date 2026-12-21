"""A fight stepped one Phase at a time keeps its own guards (plan 3 Task 19a, finding F2).

``max_turns`` and ``stalemate_after`` are the fight's guards, and they were evaluated only inside
`run_encounter`'s loop. A consumer that steps a fight one Phase at a time (a player's fight: a
step, a declaration, an answer to a question) called `run_phase`, which has no guards, so a fight
with ``max_turns`` 3 played Turn 4.

`run_guarded_phase` is the one guarded step: it is `run_phase` with the fight's `FightGuards`,
and `run_encounter` is a loop over it. The turn guard is checked again after the clock moves,
so no Phase is played in a Turn past the last one the fight may play, whichever door drove it.
"""
from __future__ import annotations

import dataclasses

import pytest
from conftest import encounter_of, fighter  # tests/loop/conftest.py
from kirby_dice import RandomRoller
from test_stalemate_guard import _AlwaysSets

from kirby_combat import FightGuards, capture_situation, run_guarded_phase
from kirby_combat.ending import Ending, ended
from kirby_combat.loop import FirstLegalChooser, run_encounter
from kirby_combat.side import Side


def _harmless():
    return encounter_of(fighter("a", side=Side.named("x"), dice=1),
                        fighter("b", side=Side.named("y"), dice=1))


def _setters():
    return encounter_of(fighter("a", side=Side.named("x"), dex=23),
                        fighter("b", side=Side.named("y"), dex=18))


def _stepped(encounter, chooser, *, roller, guards, limit=500):
    """Step ``encounter`` with `run_guarded_phase` until a step has no actor. Answers every step."""
    steps = []
    for _ in range(limit):
        phase = run_guarded_phase(encounter, chooser, roller=roller, guards=guards,
                                  on_unresolvable="skip", campaign=None)
        steps.append(phase)
        encounter = phase.encounter
        if phase.actor_id is None:
            return steps
    raise AssertionError("the stepped fight never stopped")


def _kinds(events):
    return [(e.sequence, e.kind) for e in events]


def test_a_stepped_fight_ends_at_its_turn_limit_and_plays_no_phase_past_it():
    steps = _stepped(_harmless(), FirstLegalChooser(), roller=RandomRoller(seed=2),
                     guards=FightGuards(max_turns=2, stalemate_after=400))
    last = steps[-1]
    assert ended(last.session).ending == Ending.TURN_LIMIT.value
    assert last.kind == "ended" and last.events, "the step that concluded it wrote the end"
    played = [p for p in steps if p.actor_id is not None]
    assert played, "the fight played Phases before its limit"
    assert all(p.encounter.turn <= 2 for p in played), [p.encounter.turn for p in played]


def test_a_stepped_fight_ends_where_the_one_driver_ends_it():
    """Stepped by hand or run by `run_encounter`, the same fight writes the same record."""
    stepped = _stepped(_harmless(), FirstLegalChooser(), roller=RandomRoller(seed=2),
                       guards=FightGuards(max_turns=2, stalemate_after=400))
    written: list = []
    result = run_encounter(_harmless(), FirstLegalChooser(), roller=RandomRoller(seed=2),
                           after_phase=lambda phase: written.extend(phase.events),
                           on_unresolvable="skip", max_turns=2, stalemate_after=400,
                           expected_sides=None, campaign=None)
    assert result.ending is Ending.TURN_LIMIT
    assert _kinds([e for p in stepped for e in p.events]) == _kinds(written)


def test_the_one_driver_plays_no_phase_past_the_turn_limit():
    """``max_turns`` is the last Turn the fight may play. The guard was read only before each
    step, so the step that moved the clock into the next Turn went on to play a Phase in it."""
    turns: list[int] = []

    def hook(phase):
        if phase.actor_id is not None:
            turns.append(phase.encounter.turn)

    result = run_encounter(_harmless(), FirstLegalChooser(), roller=RandomRoller(seed=2),
                           after_phase=hook, on_unresolvable="skip", max_turns=2,
                           stalemate_after=400, expected_sides=None, campaign=None)
    assert result.ending is Ending.TURN_LIMIT
    assert turns and max(turns) == 2, turns


def test_a_stepped_fight_stalemates_where_the_one_driver_does():
    stepped = _stepped(_setters(), _AlwaysSets(), roller=RandomRoller(seed=3),
                       guards=FightGuards(max_turns=40, stalemate_after=6))
    assert ended(stepped[-1].session).ending == Ending.STALEMATE.value
    written: list = []
    result = run_encounter(_setters(), _AlwaysSets(), roller=RandomRoller(seed=3),
                           after_phase=lambda phase: written.extend(phase.events),
                           on_unresolvable="skip", max_turns=40, stalemate_after=6,
                           expected_sides=None, campaign=None)
    assert result.ending is Ending.STALEMATE
    assert _kinds([e for p in stepped for e in p.events]) == _kinds(written)


def test_a_fight_already_past_its_limit_is_concluded_before_any_phase():
    enc = dataclasses.replace(_harmless(), turn=5)
    phase = run_guarded_phase(enc, FirstLegalChooser(), roller=RandomRoller(seed=2),
                              guards=FightGuards(max_turns=4, stalemate_after=400),
                              on_unresolvable="skip", campaign=None)
    assert phase.actor_id is None and phase.kind == "ended"
    assert ended(phase.session).ending == Ending.TURN_LIMIT.value
    assert not any(e.kind == "PhaseSpent" for e in phase.events)


def test_no_page_is_offered_for_a_phase_the_guard_will_not_play():
    """The page a player declares against is the guarded step's: a fight its guard ends offers
    nothing (None), never a Phase in a Turn it may not play."""
    enc = dataclasses.replace(_harmless(), turn=5)
    assert capture_situation(enc, roller=RandomRoller(seed=2),
                             guards=FightGuards(max_turns=4, stalemate_after=400)) is None
    assert capture_situation(enc, roller=RandomRoller(seed=2),
                             guards=FightGuards(max_turns=5, stalemate_after=400)) is not None


@pytest.mark.parametrize("bad", [{"max_turns": 0, "stalemate_after": 4},
                                 {"max_turns": 3, "stalemate_after": 0}])
def test_a_guard_must_be_positive(bad):
    with pytest.raises(ValueError):
        FightGuards(**bad)
