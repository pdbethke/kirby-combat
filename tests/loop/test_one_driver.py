"""One driver: `run_encounter` with a per-Phase hook (plan 3, Task 3).

kirby-api drove fights with two loops of its own beside this one: `/run`
(`routes.run_session`) and the random fight's `run_until_resolved`. Each
stepped `run_phase`, stored and published the step, and stopped on limits
of its own. Neither had the stalemate guard, because its predicate was
private here. With a hook called after every step, a caller does its own
storing and stopping from the hook, and the engine's guards apply to every
fight.

What the hook promises:
  - it is REQUIRED: a caller with nothing to do passes `nothing_after_phase`;
  - it is called once for each step the run takes, after that step's events
    are in the log and before the next step begins, so the events handed to
    it, in order, are every event the run wrote;
  - an exception from it stops the run and comes out unchanged.

And `EncounterResult.ending` says how the run ended, in `Ending`'s words.
"""
from __future__ import annotations

import dataclasses

import pytest
from conftest import LOOP_TERMS, encounter_of, fighter  # tests/loop/conftest.py
from kirby_cost.builder import GearEconomy
from kirby_cost.engine.damage import Doubling
from kirby_dice import RandomRoller

from kirby_combat.ending import (
    Ending,
    EndMode,
    FightTerms,
    StopKind,
    call_fight,
    ended,
    open_proposal,
    verdict_of,
)
from kirby_combat.loop import FirstLegalChooser, run_encounter
from kirby_combat.loop.run import OPENING_KIND, nothing_after_phase
from kirby_combat.side import Side

ASK = FightTerms(stop=StopKind.LAST_SIDE_STANDING, end_mode=EndMode.ASK,
                 gear=GearEconomy.POINTS, real_objects=False, doubling=Doubling.STRENGTH)


def _duel(**kw):
    return encounter_of(fighter("a", side=Side.named("x"), dex=23),
                        fighter("b", side=Side.named("y"), dex=18), **kw)


def _harmless(**kw):
    return encounter_of(fighter("a", side=Side.named("x"), dice=1),
                        fighter("b", side=Side.named("y"), dice=1), **kw)


class Recorder:
    """A hook that writes down what it was handed, and what the log held
    at the moment it was called."""

    def __init__(self):
        self.calls = []

    def __call__(self, phase):
        log = phase.session.event_log
        self.calls.append((phase, len(log), list(log[len(log) - len(phase.events):])))


# ---- The hook ---------------------------------------------------------------

def test_the_hook_is_a_required_argument():
    with pytest.raises(TypeError, match="after_phase"):
        run_encounter(_duel(), FirstLegalChooser(), roller=RandomRoller(seed=7),
                      max_turns=10,
                      stalemate_after=40, on_unresolvable="raise",
                      expected_sides=None, campaign=None)


def test_nothing_after_phase_is_a_named_no_op():
    enc = _duel()
    assert nothing_after_phase(None) is None
    quiet = run_encounter(enc, FirstLegalChooser(), roller=RandomRoller(seed=7),
                          after_phase=nothing_after_phase, on_unresolvable="skip",
                          max_turns=10, stalemate_after=40, expected_sides=None, campaign=None)
    heard = run_encounter(enc, FirstLegalChooser(), roller=RandomRoller(seed=7),
                          after_phase=Recorder(), on_unresolvable="skip", max_turns=10,
                          stalemate_after=40, expected_sides=None, campaign=None)
    assert [e.kind for e in quiet.encounter.sessions[0].event_log] == [
        e.kind for e in heard.encounter.sessions[0].event_log]


def test_the_hook_sees_each_step_after_its_events_are_in_the_log():
    hook = Recorder()
    result = run_encounter(_duel(), FirstLegalChooser(), roller=RandomRoller(seed=7),
                           after_phase=hook, on_unresolvable="skip", max_turns=10,
                           stalemate_after=40, expected_sides=None, campaign=None)

    assert result.complete and hook.calls
    for phase, _length, tail in hook.calls:
        # The step's events are the end of the log it was handed: written,
        # and nothing written after them yet.
        assert [e.id for e in tail] == [e.id for e in phase.events]
    # Before the next step: each call's log ends where the next step began.
    for earlier, later in zip(hook.calls, hook.calls[1:]):
        assert later[1] - len(later[0].events) == earlier[1]
    assert hook.calls[-1][1] == len(result.encounter.sessions[0].event_log)


def test_every_event_the_run_writes_reaches_the_hook_once_in_order():
    """A caller storing what the hook hands it stores the whole fight."""
    enc = _duel()
    start = len(enc.sessions[0].event_log)
    hook = Recorder()
    result = run_encounter(enc, FirstLegalChooser(), roller=RandomRoller(seed=7),
                           after_phase=hook, on_unresolvable="skip", max_turns=10,
                           stalemate_after=40, expected_sides=None, campaign=None)
    handed = [e.id for phase, _l, _t in hook.calls for e in phase.events]
    assert handed == [e.id for e in result.encounter.sessions[0].event_log[start:]]


def test_the_hook_is_called_once_per_phase_the_run_counts():
    """`phases` counts Phases; the hook also hears the step that ends the
    fight (no actor). An opening split is a step too."""
    hook = Recorder()
    result = run_encounter(_duel(), FirstLegalChooser(), roller=RandomRoller(seed=7),
                           after_phase=hook, on_unresolvable="skip", max_turns=10,
                           stalemate_after=40, expected_sides=None, campaign=None)
    acted = [p for p, _l, _t in hook.calls
             if p.actor_id is not None and p.kind != OPENING_KIND]
    assert len(acted) == result.phases
    last = hook.calls[-1][0]
    assert last.actor_id is None and last.kind == "ended"
    assert last.events[-1].kind == "SessionEnded"


class Enough(Exception):
    """A caller's own reason to stop."""


def test_an_exception_from_the_hook_stops_the_run_and_comes_out_unchanged():
    raised = Enough("three is plenty")
    calls = []

    def hook(phase):
        calls.append(phase)
        if len(calls) == 3:
            raise raised

    with pytest.raises(Enough) as caught:
        run_encounter(_harmless(), FirstLegalChooser(), roller=RandomRoller(seed=2),
                      after_phase=hook, on_unresolvable="skip", max_turns=10,
                      stalemate_after=40, expected_sides=None, campaign=None)
    assert caught.value is raised
    assert caught.value.__cause__ is None and caught.value.__context__ is None
    assert len(calls) == 3, "no step after the one whose hook raised"


class StepBudgetSpent(Exception):
    """The caller's step budget, stated by the caller, not the engine."""


def test_a_caller_states_its_own_step_budget_by_stopping_from_the_hook():
    """The service's limits are its own: it passes `max_turns` and stops
    from its hook. The engine has no step budget."""
    budget = 5
    stored = []

    def store_and_count(phase):
        stored.append(phase)                      # what a service would commit
        if len(stored) >= budget:
            raise StepBudgetSpent(f"{budget} steps")

    with pytest.raises(StepBudgetSpent):
        run_encounter(_harmless(), FirstLegalChooser(), roller=RandomRoller(seed=2),
                      after_phase=store_and_count, on_unresolvable="skip", max_turns=10,
                      stalemate_after=40, expected_sides=None, campaign=None)
    assert len(stored) == budget
    # Where it stopped is what it stored: the fight can be picked up from there.
    assert ended(stored[-1].session) is None


# ---- How the run ended --------------------------------------------------------

def test_a_decided_fight_ends_decided():
    result = run_encounter(_duel(), FirstLegalChooser(), roller=RandomRoller(seed=7),
                           after_phase=nothing_after_phase, on_unresolvable="skip",
                           max_turns=10, stalemate_after=40, expected_sides=None, campaign=None)
    assert result.complete and result.ending is Ending.DECIDED


def test_the_turn_guard_ends_an_auto_stop_fight_at_the_turn_limit():
    hook = Recorder()
    result = run_encounter(_harmless(), FirstLegalChooser(), roller=RandomRoller(seed=2),
                           after_phase=hook, on_unresolvable="skip", max_turns=2,
                           stalemate_after=40, expected_sides=None, campaign=None)
    assert result.ending is Ending.TURN_LIMIT and result.winner is None
    # The guard's conclusion is a step the hook hears, like any other end. It
    # finishes the last Turn (its Post-Segment 12 and the advance) and plays
    # nothing of the next: no acting order, no Phase (plan 3 Task 19a).
    last = hook.calls[-1][0]
    kinds = [e.kind for e in last.events]
    assert last.actor_id is None and kinds[-1] == "SessionEnded", kinds
    assert "SegmentAdvanced" in kinds
    assert not {"ActingOrderResolved", "PhaseSpent"} & set(kinds), kinds


def test_an_ask_fight_at_the_turn_guard_has_no_ending_yet():
    hook = Recorder()
    result = run_encounter(_harmless(terms=ASK), FirstLegalChooser(),
                           roller=RandomRoller(seed=2), after_phase=hook,
                           on_unresolvable="skip", max_turns=2,
                           stalemate_after=40, expected_sides=None, campaign=None)
    assert result.complete is False and result.ending is None
    assert open_proposal(result.encounter.sessions[0]).ending == "turn_limit"
    kinds = [e.kind for e in hook.calls[-1][0].events]
    assert kinds[-1] == "EndProposed", kinds
    assert not {"ActingOrderResolved", "PhaseSpent"} & set(kinds), kinds


def test_an_ask_fight_decided_has_no_ending_until_the_gm_answers():
    result = run_encounter(_duel(terms=ASK), FirstLegalChooser(),
                           roller=RandomRoller(seed=7), after_phase=nothing_after_phase,
                           on_unresolvable="skip", max_turns=10,
                           stalemate_after=40, expected_sides=None, campaign=None)
    assert result.complete is False and result.ending is None
    assert open_proposal(result.encounter.sessions[0]).ending == "decided"


def test_a_fight_the_gm_called_reports_called():
    enc = _duel()
    called = call_fight(enc.sessions[0], gm_id="gm", reason="a test call")
    enc = dataclasses.replace(enc, sessions=[called])
    result = run_encounter(enc, FirstLegalChooser(), roller=RandomRoller(seed=7),
                           after_phase=nothing_after_phase, max_turns=10,
                           stalemate_after=40, on_unresolvable="raise",
                           expected_sides=None, campaign=None)
    assert result.ending is Ending.CALLED and result.phases == 0


def test_a_stalemate_ends_as_a_stalemate():
    from test_stalemate_guard import _AlwaysSets

    result = run_encounter(_duel(), _AlwaysSets(), roller=RandomRoller(seed=3),
                           after_phase=nothing_after_phase, on_unresolvable="skip",
                           max_turns=40, stalemate_after=40, expected_sides=None, campaign=None)
    assert result.ending is Ending.STALEMATE


def test_the_turn_guard_does_not_split_a_decision_from_its_end():
    """A Phase on the last allowed Turn that decides the fight is concluded
    as decided, with its winner, not as a turn limit nobody won.

    kirby-api's `/run` took the one more step for this (api44 review I6);
    the engine's own loop did not, and called such a fight a TURN_LIMIT with
    no winner while its stop condition said it was won. Seed 1, one Turn,
    was measured to land the decision in a Phase of the last allowed Turn
    (Turn 1, Segment 12). Since plan 3 Task 19a the next step asks the end
    of the fight before any guard is read, so this is the ordinary decided
    path; a decision made by the last Turn's own end, which only the guard
    concludes, is `test_a_decision_made_at_the_end_of_the_last_turn_is_
    concluded_decided_by_the_guard`. (Seed 4, measured first, decided it in
    the first Phase of Turn 2, which the guard played before Task 19a and
    no longer does.)"""
    enc = encounter_of(fighter("a", side=Side.named("x"), dex=23, dice=12),
                       fighter("b", side=Side.named("y"), dex=18, dice=12))
    hook = Recorder()
    result = run_encounter(enc, FirstLegalChooser(), roller=RandomRoller(seed=1),
                           after_phase=hook, on_unresolvable="skip", max_turns=1,
                           stalemate_after=40, expected_sides=None, campaign=None)
    session = result.encounter.sessions[0]
    assert verdict_of(session).over
    assert result.ending is Ending.DECIDED
    assert result.winner == verdict_of(session).winner
    assert ended(session).winner == result.winner.id
    assert not any("guard" in n for n in result.notes), result.notes


def test_loop_terms_are_auto_stop():
    """The tests above read auto-stop off the loop tests' terms."""
    assert LOOP_TERMS.end_mode is EndMode.AUTO_STOP


def test_an_ask_fight_decided_on_the_last_allowed_turn_puts_the_decision_to_the_gm():
    """The ask twin of the test above (the ordinary decided path: a Phase of
    the last allowed Turn decides it, and the next step puts it to the GM
    before any guard is read)."""
    enc = encounter_of(fighter("a", side=Side.named("x"), dex=23, dice=12),
                       fighter("b", side=Side.named("y"), dex=18, dice=12), terms=ASK)
    result = run_encounter(enc, FirstLegalChooser(), roller=RandomRoller(seed=1),
                           after_phase=nothing_after_phase, on_unresolvable="skip",
                           max_turns=1, stalemate_after=40, expected_sides=None, campaign=None)
    session = result.encounter.sessions[0]
    assert result.ending is None
    assert open_proposal(session).ending == "decided"
    assert open_proposal(session).winner == verdict_of(session).winner.id
    assert not any("guard" in n for n in result.notes), result.notes


# ---- A decision the last Turn's own end makes (plan 3 Task 19a, fix round 1) --------------

class _HaymakerInEleven:
    """``a`` winds up a Haymaker in Segment 11 (it goes off at the very end of
    Segment 12, 6E2 p.68); every other Phase, anybody's, is a Set or a Hold."""

    name = "haymaker-in-eleven"

    def give_orders(self, page):
        from kirby_combat.squads import KEEP_ORDERS

        return KEEP_ORDERS

    def choose(self, sit):
        if getattr(sit, "out_of_turn", None) is not None:
            return next(o.action_id for o in sit.menu if o.kind in ("no_abort", "keep_holding",
                                                                   "hold"))
        if sit.actor.id == "a" and sit.session.timeline.segment == 11:
            return next(o.action_id for o in sit.menu
                        if o.action_id.startswith("haymaker:attack:b:"))
        return next(o.action_id for o in sit.menu if o.kind in ("set", "hold"))


class _Ones(RandomRoller):
    """Every die shows 1: every Attack Roll hits (6E2 p.35); a Haymaker of
    ``a``'s 8d6 Blast is 12d6, 12 STUN, 8 through ED 4."""

    def roll_dice(self, n, sides):
        return [1] * n


def _the_last_blow_lands_on_the_wrap(terms):
    """One allowed Turn, begun at Segment 10: ``a`` (SPD 12) begins the
    Haymaker in Segment 11, ``b`` (STUN 1, SPD 4: his Phase is Segment 12)
    is still on his feet when the last Phase of the Turn is spent, and the
    blow goes off at the very end of Segment 12 (STUN 1 - 8 = -7), inside
    the step that also wraps the Turn; the Post-Segment 12 Recovery (REC 6)
    leaves him at -1, still out. Nothing but the guard can conclude it: the
    next step would be in Turn 2, which the fight may not play."""
    a = fighter("a", side=Side.named("x"), spd=12, dex=30)
    b = fighter("b", side=Side.named("y"), spd=4, dex=10, stun=1, armed=False)
    hook = Recorder()
    result = run_encounter(encounter_of(a, b, segment=10, terms=terms), _HaymakerInEleven(),
                           roller=_Ones(seed=1), after_phase=hook, on_unresolvable="raise",
                           max_turns=1, stalemate_after=400, expected_sides=None, campaign=None)
    last = hook.calls[-1][0]
    kinds = [e.kind for e in last.events]
    # The blow is in the concluding step itself, with the wrap, before the end.
    assert last.actor_id is None and "SegmentAdvanced" in kinds, kinds
    assert kinds.index("ActionResolved") < kinds.index("SegmentAdvanced"), kinds
    return result, last


def test_a_decision_made_at_the_end_of_the_last_turn_is_concluded_decided_by_the_guard():
    """The turn guard does not split a decision from its end when the decision
    is the last Turn's own (a Haymaker going off at the very end of Segment
    12): the guard stops the fight, and concludes it DECIDED with its winner,
    not TURN_LIMIT. ``guard`` still names the guard that stopped it."""
    result, last = _the_last_blow_lands_on_the_wrap(LOOP_TERMS)
    session = result.encounter.sessions[0]
    assert last.guard is Ending.TURN_LIMIT
    assert result.ending is Ending.DECIDED, result.notes
    assert result.winner is not None and result.winner.id == Side.named("x").id
    assert ended(session).winner == result.winner.id
    assert last.events[-1].kind == "SessionEnded"
    assert not any("guard" in n for n in result.notes), result.notes


def test_an_ask_fight_decided_at_the_end_of_the_last_turn_puts_the_decision_to_the_gm():
    result, last = _the_last_blow_lands_on_the_wrap(ASK)
    session = result.encounter.sessions[0]
    assert last.guard is Ending.TURN_LIMIT
    assert result.ending is None
    assert open_proposal(session).ending == "decided"
    assert open_proposal(session).winner == Side.named("x").id
