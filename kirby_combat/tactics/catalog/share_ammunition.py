"""Share ammunition: a man with a spare clip hands it to an ally whose gun is dry.

THE GAP. Realistic ammunition (kirby-combat 0.47.0) offers `hand_clip` (an
ally within reach is given one clip he carries), but no doctrine ever chose
it: a man could stand beside a partner with an empty gun and a clip in his
own pocket and never part with it.

THE RULE behind the move: clips are 6E1 p.369; the hand-off's Half Phase is
the engine's CALL, for Peter to check.

JUDGEMENT: only when his own Phase has nothing better to do (a man who can
attack, attacks: this sits below every attacking tactic), and only to an ally
whose gun of the clip's calibre is empty (`ammunition.gun_is_dry`): a clip
that fits no empty gun is not help, and a loaded ally does not need it.
An ally with ANY dry gun of that calibre qualifies, even if he also holds a
loaded one of it.
"""
from __future__ import annotations

from kirby_combat.ammunition import HAND_CLIP, gun_is_dry, hand_clip_parts
from kirby_combat.tactics.base import Basis, Plan, PlanStep, Situation, Tactic
from kirby_combat.tactics.library import register


@register
class ShareAmmunition(Tactic):
    name = "share_ammunition"
    basis = Basis(mechanism="6E1 p369",
                  judgement="an ally's gun is dry and I carry a clip that fits it")
    #: Below every tactic that attacks (`coordinated_focus_fire` 30 and up),
    #: above `presence_attack_demoralize` 25.
    priority = 29
    narrative_summary = (
        "An ally's gun is empty and you carry a clip that fits it, and you "
        "have nothing better to do this Phase. Hand him the clip (6E1 p.369; "
        "a Half Phase, timing for Peter to check)."
    )

    def applicable(self, situation: Situation) -> bool:
        return self._offer(situation) is not None

    @staticmethod
    def _offer(situation: Situation):
        """The first `hand_clip` on his menu whose clip fits a dry gun of the
        recipient's, or None. Not out of turn, and not while he can shoot."""
        if getattr(situation, "out_of_turn", None) is not None:
            return None
        session = getattr(situation, "session", None)
        if session is None:
            return None            # nothing to read the guns off
        if situation.has_ranged_offer:
            return None            # a man who can attack, attacks
        from kirby_combat.ammunition import clips

        held = clips(session)
        for offer in situation.clip_offers:
            if offer.kind != HAND_CLIP:
                continue
            found = held.get(hand_clip_parts(offer.action_id)[0])
            if found is not None and gun_is_dry(session, offer.target_id, found[0].calibre):
                return offer
        return None

    def execute(self, situation: Situation) -> Plan:
        offer = self._offer(situation)
        return Plan(tactic_name=self.name,
                    rationale=f"{offer.target_id}'s gun is dry and this clip fits it",
                    steps=[PlanStep(kind=HAND_CLIP, target_id=offer.target_id,
                                    action_id=offer.action_id)])
