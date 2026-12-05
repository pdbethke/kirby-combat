"""Close and strike takes the man it can reach THIS Phase.

Found in the arsenal fight (2026-12-05), all six seeds: the Swordsman's first
Phase went to a Presence Attack and then a Dodge while `move_strike` at the
Pikeman sat on his menu. `close_and_strike` named the most dangerous enemy
(the Shotgunner, out of a half move) for every step of its plan; the menu
offered `move_strike` only at the Pikeman, so the chooser found the KIND,
missed the MAN, and dropped the whole tactic --- walking at the Shotgunner
(its third step, on the menu) included. An unchosen offer is a defect report.

Two fixes, both doctrine:
- the tactic's own basis ("closing and striking in one phase denies the
  target a phase to retreat") names a strike THIS Phase: each step aims at
  the most dangerous enemy the menu offers that step against;
- the chooser reads a plan's steps as preferences: a step whose man is not
  offered gives way to the plan's next step, not to the next tactic.

Hand-built fighters only (Peter's own kind of thing).
"""
from __future__ import annotations

from conftest import LOOP_TERMS, blast, fighter  # tests/loop/conftest.py
from kirby_dice import RandomRoller

import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
from kirby_combat.encounter import Encounter
from kirby_combat.ending import state_terms
from kirby_combat.enumeration import LegalAction
from kirby_combat.loop import TacticChooser, run_phase
from kirby_combat.loop.chooser import PhaseSituation
from kirby_combat.models import AttackPower
from kirby_combat.scene.scene import AmbientConditions, Position, Scene, SceneBounds
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side
from kirby_combat.tactics.base import Plan, PlanStep, Situation
from kirby_combat.tactics.library import all_tactics
from kirby_combat.template import CombatTemplate

HEROES, VILLAINS = Side.named("heroes"), Side.named("villains")


def _claws(id_="ravel"):
    c = fighter(id_, side=HEROES, armed=False, dex=30)
    c.attacks.append(AttackPower(
        xmlid="HKA", name="Rending", damage_dice=2, half_die=False,
        plus_one=False, damage_type="killing", defense_type="pd",
        range_m=0.0, uses_str=True, str_min=0, armor_piercing=0,
        penetrating=0, increased_stun_mult=0, is_ranged=False, reach_m=1.0,
        source_id=f"{id_}-hka", reduced_penetration=False, reduced_by_range=False,
        weapon_reach_m=0.0, line_of_sight=False,
    ))
    return c


def _session():
    near = fighter("bokor", side=VILLAINS, dice=1, dex=10)
    far = fighter("powerlad", side=VILLAINS, dice=14, dex=10)
    scene = Scene(
        id="lot", name="Lot", bounds=SceneBounds(0, 0, 0, 100, 100, 10),
        surfaces=[], walls=[], hazards=[], ambient=AmbientConditions(),
        combatant_positions={"ravel": Position(5.0, 5.0, 0.0),
                             "bokor": Position(8.0, 5.0, 0.0),
                             "powerlad": Position(65.0, 5.0, 0.0)},
    )
    return state_terms(CombatSession.create(
        id="s", combatants=[_claws(), near, far], scene=scene,
        template=CombatTemplate.default_6e_superheroic(),
        dice_roller=RandomRoller(seed=7)).start(), LOOP_TERMS)


def test_the_tactic_aims_its_strike_at_a_man_the_menu_offers():
    tactic = next(t for t in all_tactics() if t.name == "close_and_strike")
    situation = Situation(
        actor=_claws(), allies=[],
        enemies=[fighter("bokor", side=VILLAINS, dice=1),
                 fighter("powerlad", side=VILLAINS, dice=14)],
        menu_targets=frozenset({("move_strike", "bokor"), ("move", "bokor"),
                                ("move", "powerlad")}))
    steps = {s.kind: s.target_id for s in tactic.execute(situation).steps}
    assert steps["move_strike"] == "bokor", "strike the man he can reach now"
    assert steps["move"] == "powerlad", "walking still goes at the worst of them"


def test_the_chooser_reads_on_when_a_step_names_a_man_not_offered():
    class _Plan:
        name, priority, basis, narrative_summary = "p", 999, None, ""

        def applicable(self, s):
            return True

        def execute(self, s):
            return Plan(tactic_name="p", rationale="", steps=[
                PlanStep(kind="move_strike", target_id="powerlad"),
                PlanStep(kind="move", target_id="powerlad")])

    def offer(kind, target):
        return LegalAction(action_id=f"{kind}:{target}", kind=kind, target_id=target,
                           power_xmlid=None, power_name=None, summary=kind)

    from kirby_combat.loop import chooser as chooser_module

    situation = PhaseSituation(
        actor=_claws(), allies=[], segment=12, turn=1,
        enemies=[fighter("bokor", side=VILLAINS), fighter("powerlad", side=VILLAINS)],
        # A decoy first: the fallback would take it.
        menu=[offer("dodge", None), offer("move_strike", "bokor"),
              offer("move", "powerlad")])
    real = chooser_module.tactics_for
    chooser_module.tactics_for = lambda s: [_Plan()]
    try:
        assert TacticChooser().choose(situation) == "move:powerlad"
    finally:
        chooser_module.tactics_for = real


def test_offered_resolved_folded_and_replayed():
    """The seam: in a real fight the doctrine seat closes and strikes the man
    within a half move, not the Presence Attack the fallback would take."""
    session = _session()
    chooser = TacticChooser()
    result = run_phase(Encounter(id="e", turn=session.timeline.turn,
                                 segment=session.timeline.segment, sessions=[session]),
                       chooser, roller=RandomRoller(seed=3), on_unresolvable="raise")
    assert result.actor_id == "ravel"
    pick = next(p for p in chooser.picks if p.actor_id == "ravel")
    assert (pick.tactic, pick.fell_back) == ("close_and_strike", False), pick
    assert result.kind == "move_strike", result.kind
    assert pick.action_id.startswith("move_strike:bokor"), pick.action_id
    assert divergence(result.session) == []
