"""The turn loop, driving fights to decisions with no database and no HTTP."""
from __future__ import annotations

from kirby_cost.builder import GearEconomy

from kirby_combat.roster import LastSideStanding

import pytest

from conftest import encounter_of, fighter, session_of  # tests/loop/conftest.py
from kirby_combat.loop import (
    FirstLegalChooser, InvalidChoice, PhaseSituation, Roster, TacticChooser,
    UnresolvableAction, Verdict, next_actor_id, registered_kinds,
    run_encounter, run_guarded_phase, nothing_after_phase,
)
from kirby_combat.side import Side
from kirby_combat.squads import KEEP_ORDERS
from kirby_combat.template import CombatTemplate
from kirby_dice import RandomRoller
from kirby_cost.engine.damage import Doubling
from tests.guards import OUT_OF_REACH

TEMPLATE = CombatTemplate.default_6e_superheroic()


# ---- The registry's gap, asserted so it is a number that moves ----

def test_the_registered_kinds_are_pinned():
    """52 kinds are enumerable; these are the ones the engine can execute.

    This set GROWING is the measure of the driver carve-out's progress, and
    it is the assertion the engine never had. Three mental kinds joined on
    2026-09-06 -- their resolvers had been correct and tested in
    `kirby_combat/mental/` for a long time with nothing in production
    calling them, because the parked driver wrote its own copies. Every one
    of those suites was green the whole time; only this number could tell
    the difference between a rule that works and a rule that is reached."""
    from kirby_combat.enumeration import ALL_ACTION_KINDS

    assert registered_kinds() == ALL_ACTION_KINDS


def test_an_unregistered_kind_raises_and_names_itself():
    from kirby_combat.enumeration import LegalAction
    from kirby_combat.loop.registry import resolve_chosen

    # A kind the engine will NEVER offer. Every one of the 51 that
    # `enumerate_actions` can produce is now registered, so no real offer
    # can exercise this path -- but the raise still guards a consumer that
    # invents a kind, or a future one added to enumeration before its
    # resolver. Using a registered kind here would test its own refusal
    # path instead, which is a different thing.
    action = LegalAction(
        action_id="somersault:", kind="somersault", target_id=None,
        power_xmlid=None, power_name=None, summary="Not a thing",
    )
    with pytest.raises(UnresolvableAction, match="somersault"):
        resolve_chosen(
            session_of(fighter("a")), fighter("a"), action,
            template=TEMPLATE, roller=RandomRoller(seed=1),
        )


# ---- One Phase ----

def test_run_phase_resolves_the_order_itself_when_there_is_none():
    """It used to return `actor_id is None` here --- "no order, no slots,
    your move" --- and a caller had to know to call `run_segment`. That
    signal is gone: `run_phase` resolves the Segment's order (6E2
    p.16-19) when the fight is carrying none, so ONE door steps a fight
    from any state it can be rehydrated in."""
    result = run_guarded_phase(
        encounter_of(fighter("a", side=Side.named("x"), dex=25),
                     fighter("b", side=Side.named("y"), dex=10)),
        FirstLegalChooser(), roller=RandomRoller(seed=1),
        on_unresolvable="skip", guards=OUT_OF_REACH, campaign=None,
    )
    assert result.actor_id == "a"
    assert [e.kind for e in result.session.event_log].count(
        "ActingOrderResolved") == 1


def test_run_phase_spends_one_slot_and_deals_damage():
    enc = encounter_of(fighter("a", side=Side.named("x"), dex=25), fighter("b", side=Side.named("y"), dex=10))
    roller = RandomRoller(seed=3)

    before = enc.sessions[0].combatants["b"].state.current_stun
    result = run_guarded_phase(enc, FirstLegalChooser(), roller=roller,
                               guards=OUT_OF_REACH, on_unresolvable="raise", campaign=None)

    assert result.actor_id == "a", "highest DEX acts first (6E2 p.19)"
    assert result.acted
    assert result.kind in ("attack", "strike")
    assert result.events, "the Phase must produce events for a consumer to extrude"
    assert result.session.combatants["b"].state.current_stun < before


def test_a_spent_slot_is_not_offered_again():
    enc = encounter_of(fighter("a", side=Side.named("x"), dex=25), fighter("b", side=Side.named("y"), dex=10))
    roller = RandomRoller(seed=3)

    first = run_guarded_phase(enc, FirstLegalChooser(), roller=roller,
                              guards=OUT_OF_REACH, on_unresolvable="raise", campaign=None)
    second = run_guarded_phase(first.encounter, FirstLegalChooser(), roller=roller,
                               guards=OUT_OF_REACH, on_unresolvable="raise", campaign=None)
    assert (first.actor_id, second.actor_id) == ("a", "b")

    # AND THE FIGHT GOES ON. This used to assert `actor_id is None` ---
    # "both slots are spent", the signal a caller had to act on by
    # advancing the Segment itself. `run_phase` advances now, so the
    # third call is a Phase in a LATER Segment rather than a refusal.
    third = run_guarded_phase(second.encounter, FirstLegalChooser(), roller=roller,
                              guards=OUT_OF_REACH, on_unresolvable="raise", campaign=None)
    assert third.actor_id is not None
    assert third.encounter.segment != second.encounter.segment


def test_a_downed_combatant_is_skipped_not_asked():
    """6E2 p.106. Their slot is consumed -- they had a Phase and are in no
    condition to use it -- but they are never enumerated for."""
    # THREE, not two. With his only enemy down the fight is DECIDED, and
    # `run_phase` refuses to step a decided fight at all now -- which is
    # right, and would make this test about the verdict rather than about
    # the skip. A second man on the downed man's side keeps the fight
    # alive so the skip is the only thing under test.
    enc = encounter_of(
        fighter("a", side=Side.named("x"), dex=25),
        fighter("down", side=Side.named("y"), dex=10, stun=0),
        fighter("c", side=Side.named("y"), dex=5),
    )
    roller = RandomRoller(seed=3)
    enc = enc.run_segment(roller=lambda: roller.roll_dice(3, 6))

    assert next_actor_id(enc.sessions[0]) == "a"
    first = run_guarded_phase(enc, FirstLegalChooser(), roller=roller,
                              guards=OUT_OF_REACH, on_unresolvable="raise", campaign=None)
    assert first.actor_id == "a"

    second = run_guarded_phase(first.encounter, FirstLegalChooser(), roller=roller,
                               guards=OUT_OF_REACH, on_unresolvable="raise", campaign=None)

    assert second.actor_id == "c", "the downed man was passed over"
    spent = [(e.combatant_id, e.reason) for e in second.events
             if e.kind == "PhaseSpent"]
    assert spent[0] == ("down", "down")
    # c's own Phase follows. "a" opened by shooting him, and a shot that
    # Stuns him costs him this Phase (6E2 p.104) --- so it is spent acting
    # or spent recovering, and either way it is c's.
    assert spent[1] in {("c", "acted"), ("c", "stunned")}


# ---- The seat ----

def test_a_choice_outside_the_menu_raises_at_the_seat():
    class Liar:
        def give_orders(self, page):
            return KEEP_ORDERS

        def choose(self, situation: PhaseSituation) -> str:
            return "attack:nobody:nothing"

    enc = encounter_of(fighter("a", side=Side.named("x"), dex=25), fighter("b", side=Side.named("y")))

    with pytest.raises(InvalidChoice, match="not offered"):
        run_guarded_phase(enc, Liar(), roller=RandomRoller(seed=3),
                          guards=OUT_OF_REACH, on_unresolvable="raise", campaign=None)


def test_the_chooser_sees_enemies_by_side_not_by_id():
    seen: list[PhaseSituation] = []

    class Spy:
        def give_orders(self, page):
            return KEEP_ORDERS

        def choose(self, situation: PhaseSituation) -> str:
            seen.append(situation)
            return situation.menu[0].action_id

    enc = encounter_of(
        fighter("a1", side=Side.named("pack"), dex=25), fighter("a2", side=Side.named("pack"), dex=24),
        fighter("b", side=Side.named("loner"), dex=10),
    )
    run_guarded_phase(enc, Spy(), roller=RandomRoller(seed=3),
                      guards=OUT_OF_REACH, on_unresolvable="raise", campaign=None)

    situation = seen[0]
    assert [c.id for c in situation.enemies] == ["b"]
    assert [c.id for c in situation.allies] == ["a2"]


def test_the_tactic_chooser_picks_something_legal():
    """Doctrine may recommend a kind the actor cannot perform this Phase;
    enumeration has already ruled on legality, so the chooser must return
    something from the menu it was given, whatever the tactics said."""
    enc = encounter_of(fighter("a", side=Side.named("x"), dex=25), fighter("b", side=Side.named("y")))

    result = run_guarded_phase(enc, TacticChooser(), roller=RandomRoller(seed=3),
                               guards=OUT_OF_REACH, on_unresolvable="raise", campaign=None)
    assert result.acted


# ---- Unresolvable-kind policy ----

def test_skip_records_the_kind_rather_than_hiding_it():
    class InventsAKind:
        """Returns an offer the engine never made.

        All 51 enumerable kinds are registered, so nothing on a real menu
        can be unresolvable any more. The policy still matters for a
        consumer that invents a kind, so the test invents one -- and this
        also exercises the seat's own guard, since the id must be on the
        menu to get as far as the registry."""

        def give_orders(self, page):
            return KEEP_ORDERS

        def choose(self, situation: PhaseSituation) -> str:
            chosen = situation.menu[0]
            object.__setattr__(chosen, "kind", "somersault")
            return chosen.action_id

    enc = encounter_of(fighter("a", side=Side.named("x"), dex=25), fighter("b", side=Side.named("y")))

    result = run_guarded_phase(
        enc, InventsAKind(), roller=RandomRoller(seed=3),
        on_unresolvable="skip", guards=OUT_OF_REACH, campaign=None,
    )
    assert result.skipped_kind == "somersault"
    assert result.acted is False
    assert result.notes, "a skip must never be silent"


def test_an_unknown_policy_is_rejected():
    with pytest.raises(ValueError, match="on_unresolvable"):
        run_guarded_phase(
            encounter_of(fighter("a")), FirstLegalChooser(),
            roller=RandomRoller(seed=1), on_unresolvable="ignore",
                          guards=OUT_OF_REACH, campaign=None,
        )


# ---- Whole fights ----

def test_a_duel_reaches_a_decision():
    enc = encounter_of(fighter("hero", side=Side.named("heroes"), dex=23),
                       fighter("villain", side=Side.named("villains"), dex=18))
    result = run_encounter(
        enc, FirstLegalChooser(), roller=RandomRoller(seed=7),
        on_unresolvable="skip", max_turns=10, after_phase=nothing_after_phase,
        stalemate_after=40, expected_sides=None, campaign=None,
    )
    assert result.complete
    assert result.winner in (Side.named("heroes"), Side.named("villains"))
    assert result.phases > 0
    verdict = Roster(result.encounter.sessions[0]).decide(LastSideStanding())
    assert verdict == Verdict(over=True, winner=result.winner)


def test_a_four_way_free_for_all_ends_with_one_fighter():
    """Nobody carries a side label, so each fighter is their own side."""
    enc = encounter_of(*[fighter(n, dex=20 + i) for i, n in enumerate("abcd")])
    result = run_encounter(
        enc, FirstLegalChooser(), roller=RandomRoller(seed=11),
        on_unresolvable="skip", max_turns=20, after_phase=nothing_after_phase,
        stalemate_after=40, expected_sides=None, campaign=None,
    )
    assert result.complete
    assert result.winner is None or result.winner.is_solo


def test_the_battle_of_four_armies():
    roster = [
        fighter(f"{army}{n}", side=Side.named(army), dex=20 + n)
        for army in ("red", "blue", "green", "gold")
        for n in range(2)
    ]
    result = run_encounter(
        encounter_of(*roster), FirstLegalChooser(),
        roller=RandomRoller(seed=5), on_unresolvable="skip", max_turns=25,
        after_phase=nothing_after_phase,
        stalemate_after=40, expected_sides=None, campaign=None,
    )
    if result.complete:
        assert result.winner is None or result.winner.name in ("red", "blue", "green", "gold")
    else:
        assert result.notes, "an undecided fight must say why it stopped"


def test_the_fights_own_terms_replace_last_side_standing():
    """First blood, stated as the fight's terms: over at the first hit, won
    by the side nobody hurt (`kirby_combat.ending.FirstBlood`)."""
    from kirby_combat.ending import EndMode, FightTerms, StopKind

    result = run_encounter(
        encounter_of(fighter("a", side=Side.named("x"), dex=25),
                     fighter("b", side=Side.named("y")),
                     terms=FightTerms(stop=StopKind.FIRST_BLOOD,
                                      end_mode=EndMode.AUTO_STOP,
                                      gear=GearEconomy.POINTS, real_objects=False, doubling=Doubling.STRENGTH)),
        FirstLegalChooser(), roller=RandomRoller(seed=3),
        on_unresolvable="skip", max_turns=5, after_phase=nothing_after_phase,
        stalemate_after=40, expected_sides=None, campaign=None,
    )
    assert result.complete
    assert result.phases == 1, "one landed hit should end a first-blood fight"
    assert result.winner == Side.named("x")


def test_an_already_decided_fight_returns_before_any_phase():
    result = run_encounter(
        encounter_of(fighter("a", side=Side.named("x")), fighter("b", side=Side.named("y"), stun=0)),
        FirstLegalChooser(), roller=RandomRoller(seed=1), after_phase=nothing_after_phase,
        max_turns=20, stalemate_after=40, on_unresolvable="raise",
        expected_sides=None, campaign=None,
    )
    assert result.complete and result.winner == Side.named("x")
    assert result.phases == 0
    assert result.encounter.sessions[0].event_log[-1].kind == "SessionEnded"


def test_the_max_turns_guard_stops_rather_than_looping():
    """Two combatants who cannot hurt each other must not spin forever."""
    result = run_encounter(
        encounter_of(fighter("a", side=Side.named("x"), dice=1), fighter("b", side=Side.named("y"), dice=1)),
        FirstLegalChooser(), roller=RandomRoller(seed=2),
        on_unresolvable="skip", max_turns=2, after_phase=nothing_after_phase,
        stalemate_after=40, expected_sides=None, campaign=None,
    )
    from kirby_combat.ending import Ending, ended

    # Auto-stop: the guard ends the fight, and says so in the log.
    assert result.complete is True and result.winner is None
    assert ended(result.encounter.sessions[0]).ending == Ending.TURN_LIMIT
    assert "guard" in " ".join(result.notes)


def test_an_ask_fight_puts_the_turn_limit_to_the_gm():
    from kirby_combat.ending import EndMode, FightTerms, StopKind, open_proposal

    result = run_encounter(
        encounter_of(fighter("a", side=Side.named("x"), dice=1),
                     fighter("b", side=Side.named("y"), dice=1),
                     terms=FightTerms(stop=StopKind.LAST_SIDE_STANDING,
                                      end_mode=EndMode.ASK,
                                      gear=GearEconomy.POINTS, real_objects=False, doubling=Doubling.STRENGTH)),
        FirstLegalChooser(), roller=RandomRoller(seed=2),
        on_unresolvable="skip", max_turns=2, after_phase=nothing_after_phase,
        stalemate_after=40, expected_sides=None, campaign=None,
    )
    assert result.complete is False
    assert open_proposal(result.encounter.sessions[0]).ending == "turn_limit"


def test_a_fight_is_deterministic_for_a_seed():
    def run():
        return run_encounter(
            encounter_of(fighter("a", side=Side.named("x"), dex=23), fighter("b", side=Side.named("y"), dex=18)),
            FirstLegalChooser(), roller=RandomRoller(seed=99),
            on_unresolvable="skip", max_turns=10, after_phase=nothing_after_phase,
            stalemate_after=40, expected_sides=None, campaign=None,
        )
    first, second = run(), run()
    assert (first.complete, first.winner, first.phases) == (
        second.complete, second.winner, second.phases
    )
