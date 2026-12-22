"""A fight of nothing but Held Actions stalemates (plan 3b item 8).

The stalemate guard counts the quiet Phases at the tail of the fight's log (`quiet_phases`), and a
Phase is quiet when nothing happened TO SOMEBODY in it (`progress.something_happened`). A hold is
the holder's own declaration, and its lapse is the clock: 6E2 p.20 says a Held Action is kept
until the Segment of the holder's next Phase begins and is lost as soon as that Segment begins,
and that Holding does not by itself change his Combat Value. Neither is anything happening to anybody.

The engine writes both as a `StatusEffectsChanged` naming ``holding`` (added when he Holds,
removed when it lapses). That row is written only when the hold changes between two of the
log's status checks: with Ravel and Bokor it lands at the Segments where both act (12 and 3), so
around each Turn's end (6E2 p.16's Post-Segment 12 falls between them), and with two fighters of
one SPD it lands in every Phase. Counted as progress, it reset the quiet count each time, so a
hold-only fight never stalemated when ``stalemate_after`` exceeded the Phases between two such
rows (plan 3 ledger 169, final review M2); only ``max_turns`` ended it.

A status change counts unless the only ids it moves are a Held Action's (`HOLD_ONLY_STATUSES`).
"""
from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

from conftest import encounter_of, fighter  # tests/loop/conftest.py
from kirby_dice import RandomRoller

from kirby_combat import FightGuards, run_guarded_phase
from kirby_combat.ending import Ending, ended
from kirby_combat.hero_view import HeroCombatant
from kirby_combat.loop.progress import NO_PHASE_TO_USE, something_happened
from kirby_combat.side import Side
from kirby_combat.squads import KEEP_ORDERS
from kirby_combat.statuses import HOLDING, STUNNED
from tests.corpus import require_authored


class _Holds:
    """Holds every Phase it is given, and keeps holding when asked whether to act. Opens a
    Multipower with its first preset (set-up, not a Phase)."""

    def give_orders(self, page):
        return KEEP_ORDERS

    def choose(self, situation):
        offer = situation.menu[0]
        if offer.choice is not None:
            return offer.action_id + offer.choice.answer(offer.choice.presets[0].points)
        for wanted in ("hold", "keep_holding"):
            for offer in situation.menu:
                if offer.kind == wanted:
                    return offer.action_id
        raise AssertionError(f"no hold offered: {[o.kind for o in situation.menu]}")


def _stepped(encounter, *, guards, limit=400):
    steps = []
    for i in range(limit):
        phase = run_guarded_phase(encounter, _Holds(), roller=RandomRoller(seed=3 + i),
                                  guards=guards, on_unresolvable="raise", campaign=None)
        steps.append(phase)
        encounter = phase.encounter
        if phase.actor_id is None:
            return steps
    raise AssertionError("the stepped fight never stopped")


def _live_phases(steps):
    """The Phases a fighter could use that the steps spent (what the guard counts)."""
    return sum(1 for p in steps for e in p.events
               if e.kind == "PhaseSpent" and e.reason not in NO_PHASE_TO_USE)


def _turns_played(steps):
    return {p.encounter.turn for p in steps if p.actor_id is not None}


def _assert_stalemated_on_count(steps, stalemate_after):
    last = steps[-1]
    assert last.guard is Ending.STALEMATE, (last.guard, last.notes)
    assert ended(last.session).ending == Ending.STALEMATE.value
    assert _live_phases(steps) == stalemate_after, _live_phases(steps)


def test_two_fighters_of_one_speed_who_only_hold_stalemate_across_turns():
    """Same SPD: every Phase's hold lapses in the next fighter's step, so every Phase wrote a
    ``holding`` row and the count never passed nought."""
    encounter = encounter_of(fighter("a", side=Side.named("x")), fighter("b", side=Side.named("y")))
    steps = _stepped(encounter, guards=FightGuards(max_turns=40, stalemate_after=10))
    _assert_stalemated_on_count(steps, 10)
    assert len(_turns_played(steps)) > 1, "the count carried across a Turn's end"


def _hero(name, side):
    return replace(HeroCombatant.from_build(require_authored(name), id=name.lower()), side=side)


def test_ravel_and_bokor_holding_stalemate_across_turns():
    """The measured case (plan 3 Task 13): with Ravel and Bokor holding, the ``holding`` row
    landed at Segments 12 and 3 of every Turn, so the quiet count was nought at every Turn's
    end. 12 is more live Phases than lie between two of those rows."""
    encounter = encounter_of(_hero("Ravel", Side.named("heroes")),
                             _hero("Bokor", Side.named("villains")))
    steps = _stepped(encounter, guards=FightGuards(max_turns=40, stalemate_after=12))
    _assert_stalemated_on_count(steps, 12)
    assert len(_turns_played(steps)) > 1, "the count carried across a Turn's end"


def _status_row(added=(), removed=()):
    return SimpleNamespace(kind="StatusEffectsChanged", combatant_id="a",
                           added=frozenset(added), removed=frozenset(removed))


def _moved(*added_rows):
    before = SimpleNamespace(event_log=[])
    return something_happened(before, SimpleNamespace(event_log=list(added_rows)))


def test_a_hold_taken_or_lost_is_not_progress():
    assert not _moved(_status_row(added={HOLDING}))
    assert not _moved(_status_row(removed={HOLDING}))


def test_a_status_that_lands_beside_a_hold_is_progress():
    """A man Stunned while Holding loses the hold (6E2 p.105): the row moves both, and the
    Stun is something that happened to him."""
    assert _moved(_status_row(added={STUNNED}, removed={HOLDING}))
    assert _moved(_status_row(added={STUNNED}))
