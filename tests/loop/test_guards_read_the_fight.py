"""The run's two guards read the FIGHT, not the call (plan 3 Task 13, rulings N1 and N2).

A networked caller drives one fight in many `run_encounter` calls: a GM presses "run a Turn"
again and again, and the service stops each call from its hook. Two guards used to count
inside one call:

  - ``max_turns`` counted Turns from the start of the call, so a fight run one Turn per call
    never reached a twenty-Turn limit;
  - ``stalemate_after`` kept its count of quiet Phases in memory, so a fight run a few Phases
    per call never stalemated.

Both are now readings of the fight itself: ``max_turns`` is measured against the fight's own
Turn number, and the quiet Phases are counted off the log's tail (`quiet_phases`). A fight run
in many calls ends exactly as the same fight run in one.
"""
from __future__ import annotations

import dataclasses

import pytest
from conftest import encounter_of, fighter  # tests/loop/conftest.py
from kirby_cost.builder import GearEconomy
from kirby_cost.engine.damage import Doubling
from kirby_dice import RandomRoller
from test_stalemate_guard import _AlwaysSets

from kirby_combat.ending import (
    Ending,
    EndMode,
    FightTerms,
    StopKind,
    answer_end,
    ended,
    open_proposal,
)
from kirby_combat.loop import FirstLegalChooser, run_encounter
from kirby_combat.loop.progress import quiet_phases
from kirby_combat.side import Side

ASK = FightTerms(stop=StopKind.LAST_SIDE_STANDING, end_mode=EndMode.ASK,
                 gear=GearEconomy.POINTS, real_objects=False, doubling=Doubling.STRENGTH)


class _Stop(Exception):
    """The caller's own budget, raised from its hook."""


def _harmless(**kw):
    return encounter_of(fighter("a", side=Side.named("x"), dice=1),
                        fighter("b", side=Side.named("y"), dice=1), **kw)


def _setters(**kw):
    return encounter_of(fighter("a", side=Side.named("x"), dex=23),
                        fighter("b", side=Side.named("y"), dex=18), **kw)


def _in_calls(encounter, chooser, *, roller, stop_after, **guards):
    """Run ``encounter`` in calls of ``stop_after`` steps each, carrying the fight (and the one
    roller) from each call to the next, until a call returns. Returns that result and the kinds
    of every event written, in order."""
    written: list = []
    while True:
        steps: list = []
        try:
            return run_encounter(encounter, chooser, roller=roller,
                                 after_phase=_budget(steps, written, stop_after),
                                 on_unresolvable="skip", **guards,
                                 expected_sides=None, campaign=None), written
        except _Stop:
            encounter = steps[-1].encounter


def _budget(steps: list, written: list, stop_after: int):
    """One call's hook: keeps what it wrote, and stops the call after ``stop_after`` steps. A
    step with no actor is the run's end (ended, or put to the GM): the call returns after it, so
    the caller's budget never stops one."""

    def hook(phase):
        written.extend(phase.events)
        steps.append(phase)
        if phase.actor_id is not None and len(steps) >= stop_after:
            raise _Stop

    return hook


def _in_one_call(encounter, chooser, *, roller, **guards):
    written: list = []
    result = run_encounter(encounter, chooser, roller=roller,
                           after_phase=lambda phase: written.extend(phase.events),
                           on_unresolvable="skip", **guards, expected_sides=None, campaign=None)
    return result, written


def _kinds(events):
    return [(e.sequence, e.kind) for e in events]


def test_the_turn_guard_is_the_fights_turn_not_the_calls():
    """Run one step per call: before, each call had a fresh twenty Turns. Now the fight ends at
    its own Turn limit, on the same event as the fight run in one call."""
    one, one_written = _in_one_call(_harmless(), FirstLegalChooser(),
                                    roller=RandomRoller(seed=2), max_turns=2,
                                    stalemate_after=400)
    many, many_written = _in_calls(_harmless(), FirstLegalChooser(),
                                   roller=RandomRoller(seed=2), stop_after=1, max_turns=2,
                                   stalemate_after=400)
    assert one.ending is Ending.TURN_LIMIT
    assert many.ending is Ending.TURN_LIMIT
    assert _kinds(many_written) == _kinds(one_written)
    assert many.encounter.sessions[0].timeline.turn == 3


def test_a_fight_already_past_its_turn_limit_runs_no_further():
    """A call that starts beyond the fight's limit concludes it before running a Phase."""
    enc = _harmless()
    enc = dataclasses.replace(enc, turn=5)
    steps = []
    result = run_encounter(enc, FirstLegalChooser(), roller=RandomRoller(seed=2),
                           after_phase=steps.append, on_unresolvable="skip", max_turns=4,
                           stalemate_after=400, expected_sides=None, campaign=None)
    assert result.ending is Ending.TURN_LIMIT and result.phases == 0
    assert [p.actor_id for p in steps] == [None]


def test_a_stalemate_counts_the_quiet_phases_on_the_log_not_in_the_call():
    """Run a few steps per call: before, the count of quiet Phases began at nought in each call
    and the fight never stalemated. Now it stalemates on the same event as one long run."""
    one, one_written = _in_one_call(_setters(), _AlwaysSets(), roller=RandomRoller(seed=3),
                                    max_turns=40, stalemate_after=6)
    many, many_written = _in_calls(_setters(), _AlwaysSets(), roller=RandomRoller(seed=3),
                                   stop_after=2, max_turns=40, stalemate_after=6)
    assert one.ending is Ending.STALEMATE
    assert many.ending is Ending.STALEMATE
    assert _kinds(many_written) == _kinds(one_written)


def test_quiet_phases_counts_the_phases_since_anything_happened():
    result, _ = _in_one_call(_setters(), _AlwaysSets(), roller=RandomRoller(seed=3),
                             max_turns=40, stalemate_after=6)
    session = result.encounter.sessions[0]
    log = session.event_log
    # The fight ended on its sixth quiet Phase: the log's tail holds six Phases spent with
    # nothing happening to anybody (the ending itself moves nobody).
    assert quiet_phases(session) == 6
    assert log[-1].kind == "SessionEnded"


def test_a_phase_that_hurt_somebody_resets_the_count():
    """Read after each step: the step whose Phase hurt somebody leaves no quiet Phase on the
    log's tail. (This read the count once, at the end of a one-Turn run, and counted the
    PhaseSpent events after the hurt. Since plan 3 Task 19a the run stops at the end of its last
    Turn, whose Post-Segment 12 Recovery is itself progress, so the end of the run no longer
    shows the count the hurt left.)"""
    after_hurt: list[int] = []

    def hook(phase):
        if phase.actor_id is not None and any(
                e.kind == "VitalsChanged" and (e.stun or e.body) for e in phase.events):
            after_hurt.append(quiet_phases(phase.session))

    run_encounter(_setters(), FirstLegalChooser(), roller=RandomRoller(seed=2),
                  after_phase=hook, on_unresolvable="skip", max_turns=1, stalemate_after=400,
                  expected_sides=None, campaign=None)
    assert after_hurt, "nobody was hurt"
    assert all(count == 0 for count in after_hurt), after_hurt


def test_an_ask_fight_whose_turn_limit_the_gm_declined_runs_on_past_it():
    """The same verdict is not asked again (`ending`), so the guard does not stop the run on
    it: a GM who said "no" to the turn limit gets the fight back to run."""
    first, _ = _in_one_call(_harmless(terms=ASK), FirstLegalChooser(),
                            roller=RandomRoller(seed=2), max_turns=1, stalemate_after=400)
    session = first.encounter.sessions[0]
    assert open_proposal(session).ending == "turn_limit"
    declined = answer_end(session, accept=False, gm_id="gm")
    enc = dataclasses.replace(first.encounter, sessions=[declined])

    steps = []

    def three_steps(phase):
        steps.append(phase)
        if len(steps) >= 3:
            raise _Stop

    with pytest.raises(_Stop):
        run_encounter(enc, FirstLegalChooser(), roller=RandomRoller(seed=2),
                      after_phase=three_steps, on_unresolvable="skip", max_turns=1,
                      stalemate_after=400, expected_sides=None, campaign=None)
    assert all(p.actor_id is not None for p in steps)
    assert ended(steps[-1].session) is None


# ---- fix round 1: only Phases a fighter could use are counted -------------------------------

def _spent(combatant_id, reason="acted"):
    from types import SimpleNamespace

    return SimpleNamespace(kind="PhaseSpent", combatant_id=combatant_id, reason=reason)


def test_a_downed_fighters_skipped_slots_are_not_quiet_phases():
    """Two Segments, two live men Holding and one unconscious: the skips the loop writes for the
    downed man's slots (``reason="down"``) are not Phases anybody could have used, so the count
    is the live men's three, not five."""
    from types import SimpleNamespace

    log = [_spent("a"), _spent("c", "down"), _spent("b"),
           _spent("a"), _spent("c", "down")]
    assert quiet_phases(SimpleNamespace(event_log=log)) == 3


@pytest.mark.parametrize("reason", ["down", "left", "surrendered", "stands"])
def test_every_no_phase_to_use_skip_is_left_out(reason):
    from types import SimpleNamespace

    log = [_spent("a"), _spent("c", reason), _spent("b")]
    assert quiet_phases(SimpleNamespace(event_log=log)) == 2


@pytest.mark.parametrize("reason", ["acted", "aborted", "stunned", "entranced"])
def test_a_phase_the_fighter_had_and_spent_is_counted(reason):
    """Spent on an Abort taken early, on recovering from Stunned, or lost in an Illusion: he had
    the Phase, and it went by with nothing happening, so it counts."""
    from types import SimpleNamespace

    log = [_spent("a"), _spent("b", reason)]
    assert quiet_phases(SimpleNamespace(event_log=log)) == 2


def test_a_fight_with_a_man_down_stalemates_on_the_live_mens_phases():
    """A real run: a and b Set for ever while c lies unconscious. The fight stalemates after six
    Phases the live men spent, however many of c's slots the loop skipped in between (STUN -60:
    out for the fight, his Recoveries never bring him up)."""
    enc = encounter_of(fighter("a", side=Side.named("x"), dex=23),
                       fighter("b", side=Side.named("y"), dex=18),
                       fighter("c", side=Side.named("x"), stun=-60))
    result, _ = _in_one_call(enc, _AlwaysSets(), roller=RandomRoller(seed=3),
                             max_turns=40, stalemate_after=6)
    assert result.ending is Ending.STALEMATE
    log = result.encounter.sessions[0].event_log
    last_moved = max((i for i, e in enumerate(log) if _moved(e)), default=-1)
    tail = [e for e in log[last_moved + 1:] if e.kind == "PhaseSpent"]
    skipped = [e for e in tail if e.reason == "down"]
    used = [e for e in tail if e.reason != "down"]
    assert skipped, "the downed man's slots were skipped in the quiet stretch"
    # The first used Phase after the last progress may be the one that moved somebody.
    assert len(used) in (6, 7), [(e.combatant_id, e.reason) for e in tail]


def _moved(event) -> bool:
    from kirby_combat.loop.progress import _moves

    return _moves(event)
