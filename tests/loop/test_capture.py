"""Capture: the Phase the engine would offer next, read WITHOUT running it.

A networked consumer shows a player whose Phase it is and what he may do
before he declares, and shows a paused question's live menu before it is
answered. Both are the engine's own `PhaseSituation`, built by `run_phase`
over some eighty lines; a consumer that assembled one itself would grow a
second enumeration. So the engine stops its own Phase at the seat and hands
the situation back: `capture_situation` for the actor's own page,
`capture_question` for the question a paused Phase stopped on. Nothing is
chosen, resolved or written.

Ported from kirby-api's harness (`situation_now`, `paused_situation` and the
spies behind them): the capture halves of `test_harness_step.py`,
`test_out_of_turn.py` and `test_opening_split.py`, against engine objects.
"""
from __future__ import annotations

from dataclasses import replace

import pytest
from kirby_dice import RandomRoller
from shaped import armed, encounter_on, scene_with, shaped_blast

from kirby_combat.encounter import Encounter
from kirby_combat.hero_view import HeroCombatant
from kirby_combat.loop import (
    AnswerTape,
    FightGuards,
    TapedAnswer,
    TapeDiverged,
    capture_question,
    capture_situation,
    run_guarded_phase,
)
from kirby_combat.loop.chooser import OutOfTurnReason
from kirby_combat.session.state_view import state_view
from kirby_combat.side import Side
from kirby_combat.squads import KEEP_ORDERS
from tests.corpus import require_authored
from tests.loop.conftest import encounter_of, fighter

#: The fights here are short; their guards are stated, and far off.
GUARDS = FightGuards(max_turns=20, stalemate_after=40)

HEROES, VILLAINS = Side.named("heroes"), Side.named("villains")


class Unanswered(Exception):
    """A player's seat with nothing to say: what makes a Phase pause."""


class Script:
    """A seat that answers by kind: ``{(combatant, reason): kind}``, the first
    offer otherwise; raises `Unanswered` for a question named in ``pause``.
    Records every question it is asked."""

    def __init__(self, script=None, *, pause=()):
        self.script = dict(script or {})
        self.pause = set(pause)
        self.asked: list[tuple[str, OutOfTurnReason | None]] = []

    def give_orders(self, page):
        return KEEP_ORDERS

    def choose(self, situation):
        oot = situation.out_of_turn
        key = (str(situation.actor.id), oot.reason if oot is not None else None)
        self.asked.append(key)
        if key in self.pause:
            raise Unanswered(key)
        offer = situation.menu[0]
        if offer.choice is not None:
            return offer.action_id + offer.choice.answer(offer.choice.presets[0].points)
        want = self.script.get(key)
        for offer in situation.menu:
            if want is not None and offer.kind == want:
                return offer.action_id
        return situation.menu[0].action_id


def _record(encounter: Encounter):
    session = encounter.sessions[0]
    return state_view(session), len(session.event_log), (encounter.turn, encounter.segment)


def _held(seed: int = 3):
    """``a`` (DEX 30) Holds his first Phase; ``b``'s Phase is next, and the
    engine asks ``a`` first whether he uses his Held Action (6E2 p.20)."""
    a = fighter("a", side=HEROES, dex=30)
    b = fighter("b", side=VILLAINS, dex=10)
    first = run_guarded_phase(encounter_of(a, b), Script({("a", None): "hold"}),
                              roller=RandomRoller(seed=seed), on_unresolvable="raise",
                              guards=GUARDS, campaign=None)
    assert first.actor_id == "a" and first.kind == "hold"
    return first.encounter


def _hero(name: str, side: Side) -> HeroCombatant:
    return replace(HeroCombatant.from_build(require_authored(name), id=name.lower()),
                   side=side)


# --------------------------------------------------------------------------- capture_situation
def test_the_captured_page_is_the_one_the_next_phase_shows_its_seat():
    encounter = encounter_of(fighter("a", side=HEROES, dex=30),
                             fighter("b", side=VILLAINS, dex=10))

    captured = capture_situation(encounter, roller=RandomRoller(seed=5), guards=GUARDS)

    seat = Script()
    run_guarded_phase(encounter, seat, roller=RandomRoller(seed=5), on_unresolvable="raise",
                      guards=GUARDS, campaign=None)
    assert captured is not None
    assert str(captured.actor.id) == "a" == seat.asked[0][0]
    assert captured.out_of_turn is None
    assert [o.action_id for o in captured.menu]  # a menu, the engine's


def test_capture_writes_nothing():
    encounter = _held()
    before = _record(encounter)

    capture_situation(encounter, roller=RandomRoller(seed=5), guards=GUARDS)

    assert _record(encounter) == before


def test_a_holders_question_on_the_way_is_passed_and_the_actor_is_captured():
    """Since kirby-combat 0.22 the first seat call of a Phase can be a
    Holder's question, asked before the actor is offered anything. Captured
    there, the Holder's menu would be shown as somebody else's Phase. The
    capture passes it with the engine's own ``keep_holding``."""
    encounter = _held()

    captured = capture_situation(encounter, roller=RandomRoller(seed=4), guards=GUARDS)

    assert captured is not None
    assert str(captured.actor.id) == "b"
    assert captured.out_of_turn is None
    assert "keep_holding" not in [o.action_id for o in captured.menu]


def test_a_squad_leaders_orders_are_kept_standing_on_the_way():
    """A leader is asked for orders before his page (`give_orders`); the read
    keeps them standing with the engine's ``KEEP_ORDERS`` (ledger R41) rather
    than failing for a seat that has none."""
    bolt = shaped_blast("bolt", 4, name="Bolt", range_m=100, is_ranged=True)
    places = {"her": (0, 0, 0), "l": (20, 0, 0), "b": (20, 6, 0)}
    encounter = encounter_on(
        scene_with(places),
        armed("her", bolt, side=VILLAINS, dex=10),
        armed("l", bolt, side=HEROES, dex=30, squad="alpha"),
        armed("b", bolt, side=HEROES, dex=29, squad="alpha"),
    )

    captured = capture_situation(encounter, roller=RandomRoller(seed=2), guards=GUARDS)

    assert captured is not None and str(captured.actor.id) == "l"


def test_the_opening_split_is_captured_as_a_one_offer_menu():
    """Ravel's Multipower has no split stated before the fight starts, so
    the first Phase is his opening (6E1 p.402-404): one offer, ``opening``
    set."""
    encounter = encounter_of(_hero("Ravel", HEROES), _hero("Bokor", VILLAINS))

    captured = capture_situation(encounter, roller=RandomRoller(seed=10), guards=GUARDS)

    assert captured is not None and captured.opening is True
    assert str(captured.actor.id) == "ravel"
    [offer] = captured.menu
    assert offer.action_id.startswith("opening_split:")


def test_no_phase_to_offer_is_none():
    """A decided fight offers nobody a Phase: the engine returns before any
    seat, and that absence is its answer."""
    a = fighter("a", side=HEROES, dex=30)
    down = fighter("b", side=VILLAINS, dex=10, stun=-20)
    encounter = encounter_of(a, down)

    assert capture_situation(encounter, roller=RandomRoller(seed=1), guards=GUARDS) is None


# --------------------------------------------------------------------------- capture_question
def _paused_at_the_holders_question():
    """``b`` (a player, no orders) is asked nothing yet: ``a``'s Held Action
    question is the first of ``b``'s Phase, and ``a``'s seat cannot answer."""
    encounter = _held()
    tape = AnswerTape(Script(pause={("a", OutOfTurnReason.HELD_ACTION)}), replay=[])
    with pytest.raises(Unanswered):
        run_guarded_phase(encounter, tape, roller=RandomRoller(seed=4), on_unresolvable="raise",
                          guards=GUARDS, campaign=None)
    return encounter, tape


def _paused_at_the_abort():
    """``a`` keeps holding; ``b`` attacks him; ``a`` is asked whether he
    Aborts (6E2 p.22), and his seat cannot answer."""
    encounter = _held()
    tape = AnswerTape(Script({("a", OutOfTurnReason.HELD_ACTION): "keep_holding",
                              ("b", None): "attack"},
                             pause={("a", OutOfTurnReason.ABORT)}), replay=[])
    with pytest.raises(Unanswered):
        run_guarded_phase(encounter, tape, roller=RandomRoller(seed=4), on_unresolvable="raise",
                          guards=GUARDS, campaign=None)
    return encounter, tape


def test_the_question_a_phase_paused_on_is_captured_live():
    encounter, paused = _paused_at_the_abort()
    assert [(a.combatant_id, a.reason) for a in paused.answers] == [
        ("a", OutOfTurnReason.HELD_ACTION), ("b", None)]

    situation = capture_question(encounter, paused.answers, roller=RandomRoller(seed=4),
                                 guards=GUARDS)

    assert str(situation.actor.id) == "a"
    assert situation.out_of_turn.reason is OutOfTurnReason.ABORT
    assert [o.action_id for o in situation.menu] == [
        o.action_id for o in paused.asking.menu]


def test_a_question_with_nothing_on_the_tape_before_it_is_captured():
    encounter, paused = _paused_at_the_holders_question()
    assert paused.answers == []

    situation = capture_question(encounter, paused.answers, roller=RandomRoller(seed=4),
                                 guards=GUARDS)

    assert str(situation.actor.id) == "a"
    assert situation.out_of_turn.reason is OutOfTurnReason.HELD_ACTION


def test_capturing_a_question_writes_nothing():
    encounter, paused = _paused_at_the_abort()
    before = _record(encounter)

    capture_question(encounter, paused.answers, roller=RandomRoller(seed=4), guards=GUARDS)

    assert _record(encounter) == before


def test_a_replay_that_ends_without_asking_is_a_divergence():
    """The answer itself on the tape: the replay runs the Phase to its end
    and asks nothing more, so it is not the Phase that paused."""
    encounter, paused = _paused_at_the_abort()
    whole = [*paused.answers, TapedAnswer("a", OutOfTurnReason.ABORT, "no_abort")]

    with pytest.raises(TapeDiverged, match="without asking"):
        capture_question(encounter, whole, roller=RandomRoller(seed=4), guards=GUARDS)


def test_a_replay_asked_something_else_is_a_divergence():
    encounter, _ = _paused_at_the_abort()
    wrong = [TapedAnswer("b", None, "attack:a:b-eb")]

    with pytest.raises(TapeDiverged):
        capture_question(encounter, wrong, roller=RandomRoller(seed=4), guards=GUARDS)


def test_a_question_paused_in_a_squad_leaders_phase_is_read():
    """Orders are not on the tape; the read keeps them standing with
    ``KEEP_ORDERS``, as the own-Phase read does (ledger R41). Before the
    harness did so, every such read failed on the engine's TypeError."""
    bolt = shaped_blast("bolt", 4, name="Bolt", range_m=100, is_ranged=True)
    places = {"her": (0, 0, 0), "l": (20, 0, 0), "b": (20, 6, 0)}
    encounter = encounter_on(
        scene_with(places),
        armed("her", bolt, side=VILLAINS, dex=10),
        armed("l", bolt, side=HEROES, dex=30, squad="alpha"),
        armed("b", bolt, side=HEROES, dex=29, squad="alpha"),
    )
    tape = AnswerTape(Script({("l", None): "attack"},
                             pause={("her", OutOfTurnReason.ABORT)}), replay=[])
    with pytest.raises(Unanswered):
        run_guarded_phase(encounter, tape, roller=RandomRoller(seed=2), on_unresolvable="raise",
                          guards=GUARDS, campaign=None)

    situation = capture_question(encounter, tape.answers, roller=RandomRoller(seed=2),
                                 guards=GUARDS)

    assert str(situation.actor.id) == "her"
    assert situation.out_of_turn.reason is OutOfTurnReason.ABORT

