"""Rearm: an empty gun is dropped or reloaded, and the next one drawn.

THE DEFECT. A fighter whose Charged weapon ran dry had no attack on the menu
and no doctrine about it: Doc Holliday fired his shotgun's two shots at the
O.K. Corral and spent the rest of the fight hiding and dodging with a Colt
in its holster (2026-11-27). `reload` and `holster` made the actions exist;
this is the doctrine that takes them.

THE RULES behind each step: changing Clips is a Full Phase (6E1 p.369), a
Half Phase on a made Fast Draw roll (6E1 p.76); drawing a weapon is a Half
Phase, a Zero Phase with Fast Draw (6E1 p.76); dropping one is a Zero Phase
Action (Peter's ruling, 2026-11-27).

CLIP MOVES (realistic ammunition, kirby-combat 0.47.0; clips are 6E1 p.369):
with no spare clip and no other gun to draw, a man scavenges, in this order,
and only a clip that fits one of his own guns ("if the calibre fits"):
take the clips off a downed man in reach, pick one up off the ground, or take
the load out of a gun that is not his. A loaded holstered gun is quicker than
any of that, so a draw always wins over scavenging. The timings of the three
moves are the engine's CALLs, for Peter to check.

JUDGEMENT: with nothing to shoot, rearming beats every other use of the
Phase; reload before swapping guns (the gun he chose to carry first), and a
gun he cannot reload is let fall rather than holstered when he needs the
hand now.
"""
from __future__ import annotations

from kirby_combat.ammunition import PICK_UP_CLIP, TAKE_CLIPS, UNLOAD
from kirby_combat.tactics.base import Basis, Plan, PlanStep, Situation, Tactic
from kirby_combat.tactics.library import register

#: The ways to a loaded gun that cost no scavenging: a spare clip, or the next
#: gun. Tried first, in this order.
_RELOAD_OR_DRAW = ("reload", "fast_reload", "fast_draw_weapon", "draw_weapon")
#: Only when none of those is on the menu: ammunition off a downed man, off the
#: ground, or out of a gun that is not his (realistic ammunition, 6E1 p.369).
_SCAVENGE = (TAKE_CLIPS, PICK_UP_CLIP, UNLOAD)


def _has_another_gun(situation: Situation) -> bool:
    from kirby_combat.grips import holstered_weapon_ids

    session = getattr(situation, "session", None)
    return session is not None and bool(holstered_weapon_ids(session, situation.actor.id))


@register
class Rearm(Tactic):
    name = "rearm"
    basis = Basis(mechanism="6E1 p369",
                  judgement="with nothing to shoot, reload or swap guns before anything else")
    #: Above `fight_from_cover` and the withdrawals: a man with an empty gun
    #: in cover is not fighting from it.
    priority = 58
    narrative_summary = (
        "Your weapon is empty and nothing else in your hands can fire. Reload "
        "if you have a spare clip (a Full Phase, 6E1 p.369); otherwise draw "
        "the next gun (a Half Phase, 6E1 p.76), letting the empty one fall (no "
        "time). With neither, take the clips off a downed man in reach, pick "
        "one up off the ground, or take the load out of a gun that is not "
        "yours (6E1 p.369; timings for Peter to check)."
    )

    def applicable(self, situation: Situation) -> bool:
        if getattr(situation, "out_of_turn", None) is not None:
            return False
        kinds = set(situation.menu_kinds)
        if situation.has_ranged_offer:
            return False                    # something still fires; a punch is not a gun
        return bool(self._steps(situation, kinds))

    def _steps(self, situation: Situation, kinds: set) -> list[str]:
        out = [k for k in _RELOAD_OR_DRAW if k in kinds]
        if not out:
            out = self._scavenge(situation)
        # Let the empty gun fall only to free a hand for another (ruling-free
        # judgement: dropping with nothing to draw is a gun thrown away).
        if "drop_weapon" in kinds and _has_another_gun(situation) and not out:
            out.append("drop_weapon")
        return out

    @staticmethod
    def _worth_taking(situation: Situation) -> list:
        """The clip-move offers worth a Half Phase: on his menu, and the clip
        each would yield fits one of his own guns (`ammunition.
        offer_fits_a_gun`), in `_SCAVENGE` order."""
        from kirby_combat.ammunition import offer_fits_a_gun

        session = getattr(situation, "session", None)
        if session is None:
            return []              # nothing to read the clips off: no scavenging
        worth = [o for o in situation.clip_offers
                 if o.kind in _SCAVENGE and offer_fits_a_gun(session, situation.actor.id, o)]
        return sorted(worth, key=lambda o: _SCAVENGE.index(o.kind))

    def _scavenge(self, situation: Situation) -> list[str]:
        return list(dict.fromkeys(o.kind for o in self._worth_taking(situation)))

    def execute(self, situation: Situation) -> Plan:
        order = self._steps(situation, set(situation.menu_kinds))
        return Plan(tactic_name=self.name,
                    rationale="nothing in your hands can fire: " + ", then ".join(order),
                    steps=[PlanStep(kind=k, target_id=self._victim(situation, k))
                           for k in order])

    def _victim(self, situation: Situation, kind: str) -> str | None:
        """Whose clips to take: the downed man whose clips fit, so the chooser
        cannot take the first man's that do not. The other clip moves name
        no man on the menu."""
        if kind != TAKE_CLIPS:
            return None
        return next((o.target_id for o in self._worth_taking(situation)
                     if o.kind == kind), None)
