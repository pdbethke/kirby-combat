"""Close and Strike — get in fast, hit hard.

When a combatant's best attack is melee, the correct opening play is to
close the distance and hit.  Half-move to get adjacent, then swing with
the strongest HTH or HKA.  If already adjacent, skip the move and
strike immediately.

Preconditions:
  * Actor's best attack (highest damage_dice) is melee (not is_ranged
    or uses_str True with no range).

The STR-based strike through ``actor.attacks`` already reflects the
STR/5 damage dice contribution, so a 40 STR combatant shows 8d6 for
their unarmed strike and 12d6 for a levels=4 HANDTOHANDATTACK — that
is the comparison baseline.
"""
from __future__ import annotations

from kirby_combat.tactics.base import Basis, Plan, PlanStep, Situation, Tactic
from kirby_combat.tactics.catalog._filters import _best_attack, _is_melee
from kirby_combat.tactics.library import register


@register
class CloseAndStrike(Tactic):
    name = "close_and_strike"
    basis = Basis(judgement="closing and striking in one phase denies the target a phase to retreat")
    priority = 38
    narrative_summary = (
        "Your strongest attack is melee range. Close the distance fast — "
        "half-move to get adjacent, then hit with everything. "
        "Don't waste a phase waiting for them to come to you. "
        "Once adjacent use your hardest hitting power each phase. "
        "If enemies are spread, target the most dangerous one first."
    )

    def applicable(self, situation: Situation) -> bool:
        best = _best_attack(situation)
        if best is None:
            return False
        return _is_melee(best)

    def execute(self, situation: Situation) -> Plan:
        best = _best_attack(situation)
        # The most dangerous enemy, not the first listed --- same
        # correction `keep_range` took today.
        threat = situation.threat

        def aim(kind: str) -> str | None:
            # ...OF THOSE THE MENU OFFERS THIS STEP AGAINST. The basis is a
            # strike THIS Phase, so a lesser man within a half move beats
            # the worst one out of it (the arsenal fight's Swordsman,
            # 2026-12-05: `move_strike` at the Pikeman was on his menu, the
            # plan named the Shotgunner, and he fell through to a Presence
            # Attack).
            if not situation.enemies:
                return None
            offered = [e for e in situation.enemies
                       if (kind, e.id) in situation.menu_targets]
            if offered:
                return max(offered, key=lambda e: threat.get(e.id, 0.0)).id
            # No enemy offered this kind: the step names the most dangerous
            # man, as the plan did before, and the chooser, finding him not
            # offered, does not take it (legality wins). Not a substitute
            # target: nothing is aimed at a man the menu does not offer.
            return max(situation.enemies, key=lambda e: threat.get(e.id, 0.0)).id

        return Plan(
            tactic_name=self.name,
            rationale=(
                f"Best attack is melee ({best.name}, {best.damage_dice}d6, "
                f"range_m={best.range_m}). Close immediately and strike."
            ),
            steps=[
                # CLOSING IS A STEP, not a note. This plan used to be one
                # step, `kind="attack"`, with the closing described in
                # prose ("Half-move to get adjacent, then strike... If
                # already adjacent, skip the move") and in a
                # `close_first` param. Nothing read either. Attack offers
                # are gated by REACH, so a melee fighter whose enemy is at
                # range had no attack on the menu, this tactic matched
                # nothing and fell through --- and Power Lad stood two
                # metres from the last Cowboy doing nothing until the
                # stalemate guard fired.
                #
                # `move_strike` is the engine's own word for closing and
                # hitting in one action; he killed five men with it in the
                # same fight.
                PlanStep(
                    kind="move_strike",
                    target_id=aim("move_strike"),
                    power_xmlid=best.xmlid,
                    notes="Close and strike in one action.",
                ),
                # And the plain strike for when he is already in reach,
                # where closing is not on the menu at all.
                PlanStep(
                    kind="attack",
                    target_id=aim("attack"),
                    power_xmlid=best.xmlid,
                    notes="Already adjacent — strike.",
                ),
                # AND SIMPLY WALKING, when the gap is too wide for either.
                # Measured: Power Lad's claws were ON and the nearest
                # Cowboy stood 7.8m away against an 8m run, so `attack`
                # was gated by reach (1m) and `move_strike` by the half
                # move a strike leaves him (4m) --- both correctly. His
                # menu held four `move` offers and no tactic matched, so
                # the fallback aimed thirty-eight times while a monster
                # and a gunman stood looking at each other.
                #
                # Last, deliberately: spending a whole Phase walking is
                # what you do when you cannot do anything better.
                PlanStep(
                    kind="move",
                    target_id=aim("move"),
                    notes="Too far to strike at all — close the distance.",
                ),
            ],
            expected_outcome=(
                f"{best.damage_dice}d6 landing this phase. Enemy must absorb "
                "or abort — either outcome is advantageous."
            ),
        )
