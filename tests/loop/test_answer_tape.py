"""The answer tape: how a Phase paused on a player's question runs again exactly.

`run_phase` is a pure function of the fight, the dice and the answers its
seats give. A Phase that pauses on a question (a player's Abort, a Holder,
his own page after somebody answered in it) writes nothing; when the
question is answered the Phase is run AGAIN from the same fight with the
same dice, and every answer given before the question is REPLAYED off the
tape rather than re-asked. So the second run is the first run, plus the
answer.

Ported from kirby-api's `tests/combat/test_tape.py` (the two rules the tape
owns) and the resume claim of `test_out_of_turn.py` ("the answer runs the
paused Phase exactly as an uninterrupted run would"), against `run_phase`.
"""
from __future__ import annotations

import pytest
from kirby_dice import RandomRoller

from kirby_combat.loop import AnswerTape, TapedAnswer, TapeDiverged, run_guarded_phase
from kirby_combat.loop.chooser import OutOfTurnReason
from kirby_combat.session.state_view import state_view
from kirby_combat.side import Side
from kirby_combat.squads import KEEP_ORDERS
from tests.guards import OUT_OF_REACH
from tests.loop.conftest import encounter_of, fighter

HEROES, VILLAINS = Side.named("heroes"), Side.named("villains")
HELD, ABORT = OutOfTurnReason.HELD_ACTION, OutOfTurnReason.ABORT


class Unanswered(Exception):
    """A player's seat with nothing to say."""


class Script:
    """Answers by kind per ``(combatant, reason)``; raises `Unanswered` for a
    question in ``pause``; counts what it is asked."""

    def __init__(self, script=None, *, pause=()):
        self.script = dict(script or {})
        self.pause = set(pause)
        self.asked = 0

    def give_orders(self, page):
        return KEEP_ORDERS

    def choose(self, situation):
        self.asked += 1
        oot = situation.out_of_turn
        key = (str(situation.actor.id), oot.reason if oot is not None else None)
        if key in self.pause:
            raise Unanswered(key)
        want = self.script.get(key)
        for offer in situation.menu:
            if want is not None and offer.kind == want:
                return offer.action_id
        return situation.menu[0].action_id


class Refuses:
    """A seat that must not be asked."""

    def choose(self, situation):
        raise AssertionError(f"a taped answer asked its seat ({situation.actor.id})")

    def give_orders(self, page):
        return KEEP_ORDERS


def _held():
    """``a`` Holds; ``b``'s Phase is next and asks ``a`` first (6E2 p.20)."""
    a = fighter("a", side=HEROES, dex=30)
    b = fighter("b", side=VILLAINS, dex=10)
    first = run_guarded_phase(encounter_of(a, b), Script({("a", None): "hold"}),
                              roller=RandomRoller(seed=3), on_unresolvable="raise",
                              guards=OUT_OF_REACH, campaign=None)
    return first.encounter


ANSWERS = {("a", HELD): "keep_holding", ("b", None): "attack", ("a", ABORT): "no_abort"}


def _fingerprint(result):
    return ([(e.kind, getattr(e, "combatant_id", None)) for e in result.events],
            state_view(result.session))


def test_a_replay_hands_back_every_answer_and_asks_nobody():
    encounter = _held()
    live = AnswerTape(Script(ANSWERS), replay=[])
    first = run_guarded_phase(encounter, live, roller=RandomRoller(seed=4), on_unresolvable="raise",
                              guards=OUT_OF_REACH, campaign=None)
    assert [(a.combatant_id, a.reason) for a in live.answers] == [
        ("a", HELD), ("b", None), ("a", ABORT)]

    replay = AnswerTape(Refuses(), replay=live.answers)
    again = run_guarded_phase(encounter, replay, roller=RandomRoller(seed=4),
                              on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)

    assert replay.answers == live.answers
    assert replay.unplayed == 0
    assert _fingerprint(again) == _fingerprint(first)


def test_the_answer_runs_the_paused_phase_exactly_as_an_uninterrupted_run_would():
    """The Phase pauses on ``a``'s Abort; nothing of it is written. Run again
    with the taped answers and ``a``'s answer on the end, it is the Phase an
    uninterrupted run with the same answers ran: same events, same dice,
    and the attacker's seat is not asked again."""
    encounter = _held()
    uninterrupted = run_guarded_phase(encounter, AnswerTape(Script(ANSWERS), replay=[]),
                                      roller=RandomRoller(seed=4), on_unresolvable="raise",
                                      guards=OUT_OF_REACH, campaign=None)

    paused = AnswerTape(Script(ANSWERS, pause={("a", ABORT)}), replay=[])
    with pytest.raises(Unanswered):
        run_guarded_phase(encounter, paused, roller=RandomRoller(seed=4), on_unresolvable="raise",
                          guards=OUT_OF_REACH, campaign=None)
    assert paused.asking is not None
    assert str(paused.asking.actor.id) == "a" and paused.asking.out_of_turn.reason is ABORT
    assert len(encounter.sessions[0].event_log) == len(_held().sessions[0].event_log)

    resumed_tape = AnswerTape(Refuses(), replay=[
        *paused.answers, TapedAnswer("a", ABORT, "no_abort")])
    resumed = run_guarded_phase(encounter, resumed_tape, roller=RandomRoller(seed=4),
                                on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)

    assert resumed_tape.unplayed == 0
    assert _fingerprint(resumed) == _fingerprint(uninterrupted)


def test_a_question_the_tape_does_not_expect_is_a_divergence_not_a_re_ask():
    encounter = _held()
    tape = AnswerTape(Refuses(), replay=[TapedAnswer("a", ABORT, "no_abort")])

    with pytest.raises(TapeDiverged, match="'a' \\(abort\\)"):
        run_guarded_phase(encounter, tape, roller=RandomRoller(seed=4), on_unresolvable="raise",
                          guards=OUT_OF_REACH, campaign=None)


def test_unplayed_counts_the_answers_a_run_never_reached():
    encounter = _held()
    live = AnswerTape(Script(ANSWERS), replay=[])
    run_guarded_phase(encounter, live, roller=RandomRoller(seed=4), on_unresolvable="raise",
                      guards=OUT_OF_REACH, campaign=None)

    extra = AnswerTape(Refuses(), replay=[*live.answers, TapedAnswer("b", None, "dodge")])
    run_guarded_phase(encounter, extra, roller=RandomRoller(seed=4), on_unresolvable="raise",
                      guards=OUT_OF_REACH, campaign=None)

    assert extra.unplayed == 1


def test_the_tape_does_not_consume_the_callers_sequence():
    taped = [TapedAnswer("a", HELD, "keep_holding")]
    tape = AnswerTape(Script(ANSWERS), replay=taped)
    run_guarded_phase(_held(), tape, roller=RandomRoller(seed=4), on_unresolvable="raise",
                      guards=OUT_OF_REACH, campaign=None)
    assert taped == [TapedAnswer("a", HELD, "keep_holding")]


def test_the_seats_other_questions_reach_the_seat():
    """A squad leader's ``give_orders`` (the `OrdersChooser` protocol) and any
    other seam of the seat stay reachable through the tape."""
    seat = Script()
    seat.persist = lambda: "kept"
    tape = AnswerTape(seat, replay=[])
    assert tape.give_orders(None) is KEEP_ORDERS
    assert tape.persist() == "kept"
    with pytest.raises(AttributeError):
        tape.not_a_seam  # noqa: B018


def test_each_mans_latest_question_is_kept():
    """The Phase asks other men too (a Holder, an Abort out of turn), so the
    latest question is not always the Phase actor's. `situation_of` is each
    man's own: the narrator voiced an out-of-turn Abort as the attacker's line
    when it read only the latest (kirby-api, 2026-11-15)."""
    tape = AnswerTape(Script(ANSWERS), replay=[])
    run_guarded_phase(_held(), tape, roller=RandomRoller(seed=4), on_unresolvable="raise",
                      guards=OUT_OF_REACH, campaign=None)

    assert str(tape.asking.actor.id) == "a"
    b = tape.situation_of("b")
    assert b is not None and b.out_of_turn is None and str(b.actor.id) == "b"
    assert tape.situation_of("a").out_of_turn.reason is ABORT
    assert tape.situation_of("nobody") is None


def test_a_reason_is_the_engines_enum_never_a_bare_string():
    with pytest.raises(TypeError, match="OutOfTurnReason"):
        TapedAnswer("a", "abort", "no_abort")
    assert TapedAnswer("a", None, "dodge").reason is None


def test_the_replay_is_required():
    with pytest.raises(TypeError):
        AnswerTape(Script())  # type: ignore[call-arg]
