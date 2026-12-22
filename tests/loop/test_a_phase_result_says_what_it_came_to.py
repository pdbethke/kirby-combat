"""`PhaseResult.phase_spent` and `.decided`: what a Phase came to, said once.

kirby-api derived both from engine output on its own side (inventory flag
D9): `phase_spent` from a `PhaseSpent` for the actor among the step's events
(`routes._phase_spent`), `decided` from the fight's own stop condition being
over after a Phase that had an actor (`harness._phase_decided_the_fight`).
Interpreting the engine's output is the engine's job, so the result says it.
"""
from __future__ import annotations

from dataclasses import replace

from kirby_dice import RandomRoller

from kirby_combat.hero_view import HeroCombatant
from kirby_combat.loop import run_guarded_phase
from kirby_combat.side import Side
from kirby_combat.squads import KEEP_ORDERS
from tests.corpus import require_authored
from tests.guards import OUT_OF_REACH
from tests.loop.conftest import encounter_of, fighter

HEROES, VILLAINS = Side.named("heroes"), Side.named("villains")


class Seat:
    """Opens every Multipower with its first preset, then attacks."""

    def give_orders(self, page):
        return KEEP_ORDERS

    def choose(self, situation):
        offer = situation.menu[0]
        if offer.choice is not None:
            return offer.action_id + offer.choice.answer(offer.choice.presets[0].points)
        if situation.out_of_turn is not None:
            return offer.action_id
        for offer in situation.menu:
            if offer.kind == "attack":
                return offer.action_id
        return situation.menu[0].action_id


def _hero(name, side):
    return replace(HeroCombatant.from_build(require_authored(name), id=name.lower()),
                   side=side)


def _ravel_one_shots_bokor():
    """Ravel opens, Bokor opens, Ravel's blow ends it, the next step ends the
    fight with no actor. Seeds chosen so the third step decides it."""
    encounter = encounter_of(_hero("Ravel", HEROES), _hero("Bokor", VILLAINS))
    steps = []
    for i in range(4):
        result = run_guarded_phase(encounter, Seat(), roller=RandomRoller(seed=10 + i),
                                   on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)
        steps.append(result)
        encounter = result.encounter
    return steps


def test_an_opening_split_does_not_spend_the_phase():
    opening = _ravel_one_shots_bokor()[0]
    assert opening.kind == "opening_split" and opening.actor_id == "ravel"
    assert opening.phase_spent is False


def test_an_attack_spends_the_phase():
    blow = _ravel_one_shots_bokor()[2]
    assert blow.actor_id == "ravel" and blow.kind == "attack"
    assert blow.phase_spent is True


def test_the_phase_that_left_the_fight_over_decided_it_and_is_reported_once():
    opening, _, blow, after = _ravel_one_shots_bokor()
    assert opening.decided is False
    assert blow.decided is True
    # The engine writes SessionEnded at the step AFTER the deciding one,
    # with no actor: the end is reported once.
    assert after.actor_id is None and after.kind == "ended"
    assert after.decided is False
    assert after.phase_spent is False


def test_another_mans_spend_is_not_the_actors():
    """A Phase whose events spend somebody else's slot (the down man skipped,
    say) is not the actor's own spend."""
    a = fighter("a", side=HEROES, dex=30)
    b = fighter("b", side=VILLAINS, dex=10)
    first = run_guarded_phase(encounter_of(a, b), Seat(), roller=RandomRoller(seed=3),
                              on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)
    assert first.actor_id == "a" and first.phase_spent is True
    relabelled = replace(first, actor_id="b")
    assert relabelled.phase_spent is False


class HalfMoveThenShoot:
    """A half move first, then an attack with the second half (6E2 p.18)."""

    def __init__(self):
        self.moved = False

    def give_orders(self, page):
        return KEEP_ORDERS

    def choose(self, situation):
        if situation.out_of_turn is not None:
            return situation.menu[0].action_id
        if not self.moved:
            self.moved = True
            return next(o.action_id for o in situation.menu
                        if o.action_id.startswith("half_move"))
        return next(o.action_id for o in situation.menu if o.kind == "attack")


def test_a_half_phase_action_leaves_the_phase_his_and_the_second_half_spends_it():
    """Ported from kirby-api's `test_a_player_half_moves_then_attacks_in_one_phase`:
    a Half Phase Action writes `PhaseTimeUsed` and leaves the Phase his; the
    attack with the second half spends it."""
    from shaped import armed, encounter_on, scene_with, shaped_blast

    bolt = shaped_blast("bolt", 4, name="Bolt", range_m=100, is_ranged=True)
    encounter = encounter_on(scene_with({"a": (0, 0, 0), "b": (30, 0, 0)}),
                             armed("a", bolt, side=HEROES, dex=30),
                             armed("b", bolt, side=VILLAINS, dex=10))
    seat = HalfMoveThenShoot()

    first = run_guarded_phase(encounter, seat, roller=RandomRoller(seed=5), on_unresolvable="raise",
                              guards=OUT_OF_REACH, campaign=None)
    second = run_guarded_phase(first.encounter, seat, roller=RandomRoller(seed=6),
                               on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)

    assert first.actor_id == "a" and first.kind == "half_move"
    assert any(e.kind == "PhaseTimeUsed" for e in first.events)
    assert first.phase_spent is False
    assert second.actor_id == "a" and second.kind == "attack"
    assert second.phase_spent is True
