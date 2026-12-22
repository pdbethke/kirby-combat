"""A Phase read before it runs, paused on a question, and run again.

A consumer that steps a fight one Phase at a time over a network (a player
at a browser, a GM at a table) needs three things the turn loop does not
hand back in its result:

  1. THE PAGE BEFORE THE PHASE. Whose Phase it is and what he may do, shown
     before he declares: `capture_situation` runs the Phase up to the seat
     and stops there. Nothing is chosen, rolled past that point or written.
  2. A PAUSE THAT CAN BE RESUMED. A defender asked whether he Aborts (6E2
     p.22) may be a player who is not at the keyboard. His seat raises, the
     Phase writes nothing, and the answers given before the question are on
     an `AnswerTape`. When he answers, the Phase is run AGAIN from the same
     fight with the same dice, the tape replaying every earlier answer
     without asking its seat. `capture_question` shows the live question in
     the meantime.
  3. A SPLIT OFFER LAID OUT. A Multipower's opening split (6E1 p.402-404) is
     answered with points per slot; `split_view` lays out the reserve, each
     slot's ladder and the presets with their complete answers.

The third part needs a HERO Designer template to cost Merrick's slots
(KIRBY_COST_HDT); without it that part says so and is skipped.

Run with:
    .venv/bin/python examples/a_paused_question.py
"""
from __future__ import annotations

import os
from dataclasses import replace

from kirby_cost.builder import GearEconomy
from kirby_cost.engine.damage import Doubling
from kirby_dice import RandomRoller

from kirby_combat.encounter import Encounter
from kirby_combat.ending import EndMode, FightTerms, StopKind, state_terms
from kirby_combat.framework import split_view
from kirby_combat.loop import (
    AnswerTape,
    FightGuards,
    TapedAnswer,
    capture_question,
    capture_situation,
    run_guarded_phase,
)
from kirby_combat.loop.chooser import OutOfTurnReason
from kirby_combat.models import AttackPower
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.side import Side
from kirby_combat.squads import KEEP_ORDERS
from kirby_combat.synthetic import synthetic_combatant
from kirby_combat.template import CombatTemplate

#: The fight's terms, stated: the engine assumes none (kirby_combat.ending).
TERMS = FightTerms(stop=StopKind.LAST_SIDE_STANDING, end_mode=EndMode.AUTO_STOP,
                   gear=GearEconomy.POINTS, real_objects=False,
                   doubling=Doubling.STRENGTH)
#: Its guards, stated too: the page and the replay are the guarded step's.
GUARDS = FightGuards(max_turns=20, stalemate_after=40)
HEROES, VILLAINS = Side.named("heroes"), Side.named("villains")


def rule(title: str) -> None:
    print("\n" + "═" * 70)
    print(f"  {title}")
    print("═" * 70)


def _man(id_: str, *, side: Side, dex: int):
    blast = AttackPower(
        xmlid="ENERGYBLAST", name="Blast", damage_dice=4, half_die=False,
        plus_one=False, damage_type="normal", defense_type="ed", range_m=100,
        uses_str=False, str_min=0, armor_piercing=0, penetrating=0,
        increased_stun_mult=0, source_id=f"{id_}-eb", is_ranged=True,
        reduced_penetration=False, reduced_by_range=False, weapon_reach_m=0.0,
        line_of_sight=False)
    return synthetic_combatant(
        id=id_, name=id_, ocv=9, dcv=5, omcv=5, dmcv=5, spd=4, dex=dex, ego=15,
        str_=15, con=18, pre=15, rec=6, pd=20, ed=20, rpd=0, red=0, md=3,
        power_defense=0, flash_defense=0, max_stun=200, max_body=50,
        max_end=200, current_stun=200, current_body=50, current_end=200,
        side=side, attacks=[blast])


def _encounter(*men) -> Encounter:
    session = state_terms(CombatSession.create(
        id="s", combatants=list(men), scene=None,
        template=CombatTemplate.default_6e_superheroic(),
        dice_roller=RandomRoller(seed=7)).start(), TERMS)
    return Encounter(id="e", turn=1, segment=12, sessions=[session])


class NotHere(Exception):
    """The player is not at the keyboard: the seat has nothing to say."""


class Seat:
    """Ana holds, then keeps holding; Bo attacks; Ana's Abort is a player's
    question with no standing order, unless ``answers_abort`` is set."""

    def __init__(self, *, answers_abort: bool):
        self.answers_abort = answers_abort

    def give_orders(self, page):
        return KEEP_ORDERS

    def choose(self, situation):
        oot = situation.out_of_turn
        if oot is not None and oot.reason is OutOfTurnReason.ABORT:
            if not self.answers_abort:
                raise NotHere(situation.actor.id)
            return "no_abort"
        if oot is not None:
            return "keep_holding"
        kind = "hold" if str(situation.actor.id) == "ana" else "attack"
        return next(o.action_id for o in situation.menu if o.kind == kind)


def main() -> None:
    ana, bo = _man("ana", side=HEROES, dex=30), _man("bo", side=VILLAINS, dex=10)
    encounter = run_guarded_phase(_encounter(ana, bo), Seat(answers_abort=True),
                                  roller=RandomRoller(seed=3), guards=GUARDS,
                                  on_unresolvable="raise", campaign=None).encounter

    rule("1. The page before the Phase")
    page = capture_situation(encounter, roller=RandomRoller(seed=4), guards=GUARDS)
    print(f"\n  {page.actor.id}'s Phase; Ana's Held Action question on the way was "
          f"passed with keep_holding.")
    print(f"  offers: {', '.join(o.action_id for o in page.menu[:4])}, ...")
    assert str(page.actor.id) == "bo"
    log = len(encounter.sessions[0].event_log)

    rule("2. Paused on Ana's Abort, then run again")
    tape = AnswerTape(Seat(answers_abort=False), replay=[])
    try:
        run_guarded_phase(encounter, tape, roller=RandomRoller(seed=4), guards=GUARDS,
                          on_unresolvable="raise", campaign=None)
    except NotHere:
        pass
    assert len(encounter.sessions[0].event_log) == log, "a paused Phase wrote something"
    print(f"\n  on the tape: {[(a.combatant_id, a.action_id) for a in tape.answers]}")
    question = capture_question(encounter, tape.answers, roller=RandomRoller(seed=4),
                                guards=GUARDS)
    print(f"  the live question: {question.actor.id}, "
          f"{question.out_of_turn.reason.value}: "
          f"{[o.action_id for o in question.menu]}")
    resumed = AnswerTape(Seat(answers_abort=False), replay=[
        *tape.answers, TapedAnswer("ana", OutOfTurnReason.ABORT, "no_abort")])
    result = run_guarded_phase(encounter, resumed, roller=RandomRoller(seed=4), guards=GUARDS,
                               on_unresolvable="raise", campaign=None)
    uninterrupted = run_guarded_phase(encounter, Seat(answers_abort=True),
                                      roller=RandomRoller(seed=4), guards=GUARDS,
                                      on_unresolvable="raise", campaign=None)
    assert resumed.unplayed == 0
    assert ([e.kind for e in result.events]
            == [e.kind for e in uninterrupted.events])
    print(f"  resumed: {result.actor_id} {result.kind}, Phase spent: "
          f"{result.phase_spent}, the same events as a run never paused")

    rule("3. Merrick's opening split, laid out")
    if not os.environ.get("KIRBY_COST_HDT"):
        print("\n  Merrick's slots are costed against a HERO Designer template.")
        print("  Set KIRBY_COST_HDT to a .hdt file to run this part. Skipped.")
        return
    page = capture_situation(_encounter(_merrick(), _man("bo", side=VILLAINS, dex=10)),
                             roller=RandomRoller(seed=1), guards=GUARDS)
    assert page.opening
    view = split_view(page.menu[0])
    print(f"\n  reserve {view.reserve}")
    for slot in view.slots:
        rungs = ", ".join(f"{s.points}: {s.display or 'off'}" for s in slot.steps[:4])
        print(f"  {slot.name} ({'variable' if slot.variable else 'fixed'}): {rungs}, ...")
    for preset in view.presets:
        print(f"  [{preset.action_id}] {preset.name}")


def _merrick():
    """Merrick's Multipower (6E1 p.404) without its Resistant Protection,
    from a build doc the way a service holds one: the doc and the fighter's
    id, costed against kirby-cost's configured template."""
    from kirby_combat import hero_combatant_from_build_doc

    chars = [{"xmlid": x, "levels": 0} for x in (
        "STR", "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED", "REC",
        "OCV", "DCV")]
    doc = {
        "name": "Merrick", "template": "Main6E", "base_points": 400,
        "disad_points": 75, "experience": 0, "characteristics": chars,
        "powers": [
            {"id": "MP", "xmlid": "MULTIPOWER", "name": "Merrick", "base_cost": 60.0},
            {"id": "Blast", "xmlid": "ENERGYBLAST", "name": "Blast", "levels": 12,
             "input": "ED", "parent": "MP", "ultra_slot": False},
            {"id": "Flight", "xmlid": "FLIGHT", "name": "Flight", "levels": 60,
             "parent": "MP", "ultra_slot": False},
        ],
        "skills": [], "perks": [], "talents": [], "disadvantages": [],
    }
    merrick = hero_combatant_from_build_doc(doc, id="merrick")
    return replace(merrick, side=HEROES)


if __name__ == "__main__":
    main()
