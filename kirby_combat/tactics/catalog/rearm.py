"""Rearm: an empty gun is dropped or reloaded, and the next one drawn.

THE DEFECT. A fighter whose Charged weapon ran dry had no attack on the menu
and no doctrine about it: Doc Holliday fired his shotgun's two shots at the
O.K. Corral and spent the rest of the fight hiding and dodging with a Colt
in its holster (2026-11-27). `reload` and `holster` made the actions exist;
this is the doctrine that takes them.

THE SECOND DEFECT (2026-12-08). It applied to any man with no ranged offer, so
a wounded Cowboy, flinching with rounds left (6E2 p.108), unloaded his own gun
and reloaded it. It now applies only to a man holding a gun with no shots left
(`ammunition.holds_an_empty_gun`), and a scavenged `unload` never names a gun he
holds (`ammunition.offer_fits_a_gun`).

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

from kirby_combat.ammunition import (
    PICK_UP_CLIP, TAKE_CLIPS, UNLOAD, holds_a_loaded_gun_in_hand, holds_an_empty_gun,
    offer_fits_a_gun,
)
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
        # AND A GUN MUST BE OUT OF SHOTS. No attack on the menu is not enough: a
        # flinching man (6E2 p.108), a held man, a man with no target has none
        # with a full clip, and rearming him unloaded his own gun (O.K. Corral,
        # 2026-12-08). Rearm is for a man holding an empty gun, or one with no
        # loaded gun in his hands who can draw one from its holster (a flinching
        # man's menu has no draw: 6E2 p.108). Without a session nothing says so.
        session = getattr(situation, "session", None)
        if session is None:
            return False
        empty = holds_an_empty_gun(session, situation.actor.id)
        can_draw = bool(kinds & {"draw_weapon", "fast_draw_weapon"}) \
            and not holds_a_loaded_gun_in_hand(session, situation.actor.id)
        if not (empty or can_draw):
            return False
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
        worth = self._worth_taking(situation)
        # Each clip move names the exact offer whose clip fits (the first such
        # one of its kind), so the chooser cannot take another of that kind.
        steps = []
        for kind in order:
            offer = next((o for o in worth if o.kind == kind), None)
            steps.append(PlanStep(kind=kind,
                                  target_id=offer.target_id if offer else None,
                                  action_id=offer.action_id if offer else None))
        return Plan(tactic_name=self.name,
                    rationale="nothing in your hands can fire: " + ", then ".join(order),
                    steps=steps)
