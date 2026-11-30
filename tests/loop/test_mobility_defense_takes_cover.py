"""`mobility_defense` means cover, not a run at the enemy.

The tactic says what it is for: "reposition behind cover, break LoS",
then "use remaining action for a ranged attack from the new position". Its
plan's step was the bare kind `move`, and `TacticChooser` reads a step's
kind and nothing else, so it took the first `move` on the menu, which is
a Full Move TOWARD the first enemy listed. The whole Phase, no attack.

Found by putting a man with bought Running (Leg Bone And Muscle
Augmentations) on the O.K. Corral lot, 2026-11-30. He stood within reach
of the Earps with his pistols in hand and attacks that hit on 12- to 15-
on his menu, and "moved toward" Virgil Earp 190 times in 40 Turns, every
move landing where he already stood. Thirteen fights of fourteen hit the
40-Turn cap.

The step now names `move_to_cover`, the kind that does what the tactic
says. With no cover move on the menu the tactic is skipped (the chooser's
rule for a recommendation the menu cannot honour), and the Phase falls to
the next tactic.
"""
from __future__ import annotations

from conftest import fighter                     # tests/loop/conftest.py
from kirby_combat.enumeration import LegalAction
from kirby_combat.loop.chooser import PhaseSituation, TacticChooser
from kirby_combat.side import Side
from kirby_combat.tactics.catalog.mobility_defense import MobilityDefense


def _offer(action_id: str, kind: str, target_id: str | None = None) -> LegalAction:
    return LegalAction(action_id=action_id, kind=kind, target_id=target_id,
                       power_xmlid="", power_name="", summary=action_id)


ATTACK = _offer("attack:wyatt:gun", "attack", "wyatt")
TOWARD = _offer("move:wyatt", "move", "wyatt")
COVER = _offer("move_to_cover:crates", "move_to_cover")


class _HasRunning(MobilityDefense):
    """The gate (bought movement) is not what is under test; the plan is."""

    def applicable(self, situation) -> bool:
        return True


def _choose(menu):
    situation = PhaseSituation(
        actor=fighter("runner", side=Side.named("drifters")), menu=menu,
        enemies=[fighter("wyatt", side=Side.named("law"))], allies=[],
        segment=12, turn=1)
    from kirby_combat.loop import chooser as chooser_module
    real = chooser_module.tactics_for
    chooser_module.tactics_for = lambda s: [_HasRunning()]
    try:
        return TacticChooser().choose(situation)
    finally:
        chooser_module.tactics_for = real


def test_it_takes_cover_when_cover_is_offered():
    assert _choose([TOWARD, ATTACK, COVER]) == "move_to_cover:crates"


def test_it_never_spends_the_phase_running_at_the_enemy():
    """No cover on the menu: the tactic is skipped, so the Phase is not
    spent on a Full Move toward the man it meant to get away from. (The
    fallback takes the first offer, so the attack is listed first: before
    the fix the tactic matched `move` and took the move instead.)"""
    assert _choose([ATTACK, TOWARD]) == "attack:wyatt:gun"
