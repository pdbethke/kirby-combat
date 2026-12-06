"""What the menu offers around an Entangle, beyond the victim's escape ladder.

1. AN OUTSIDE ATTACK ON THE ENTANGLE (6E1 p.216-217). Most Entangles can be
   targeted on their own, sparing the man inside, at -3 OCV against the
   Entangle's DCV 0 (p.216). A Mental Paralysis can likewise be targeted
   apart from its victim, at DMCV 3, and only a Mental Blast touches it,
   against its Mental Defense (p.217). The deleted api driver did neither;
   a man glued to the floor could be freed only by himself.

   WHAT IS PERCEIVED IS THE HOLD (fix round 3): an Entangle is in plain
   view, and gives away an Invisible man caught in it (6E1 p.240); RULING
   F9 (controller, 2026-12-05) reads a Hidden man's the same way. See
   `_in_reach`.

   NOT OFFERED, by the book or because it is not built:
   * Takes No Damage From Attacks +1 (STR_ONLY): no outside attack affects
     it at all (p.219).
   * Takes No Damage +1/4 or +1/2 (LIMITED / ALL), and Entangle And
     Character Both Take Damage: an attack on it carries on into the man
     inside (p.218-219). That overflow onto the victim is not built, so
     neither is offered.
   * An Area, Autofire, Constant or Damage Over Time power: one plain shot.
   RULING: offered for an ALLY's Entangle. Freeing a friend is what the rule
   is for; breaking an enemy out of his bonds is a gift nobody asks for.

2. THE VICTIM'S OWN LADDER, narrowed: a +1 Takes No Damage Entangle leaves
   him only his STR, or his EGO for a Mental Paralysis (p.219), so no
   escape by attacking it (`ladder_for`).
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Iterable

from kirby_combat.enumeration import LegalAction, _friendly, is_down

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession

ATTACK_ENTANGLE = "attack_entangle"

#: 6E1 p.216: -3 OCV, against the Entangle's DCV 0.
TARGETED_ENTANGLE_OCV = -3
TARGETED_ENTANGLE_DCV = 0
#: 6E1 p.217: a targeted Mental Paralysis is DMCV 3.
TARGETED_PARALYSIS_DMCV = 3


def _plain(power) -> bool:
    """One shot of an ordinary power: nothing the targeted-Entangle resolver
    does not carry out."""
    return (int(getattr(power, "damage_dice", 0) or 0) > 0
            and getattr(power, "area", None) is None
            and getattr(power, "autofire", None) is None
            and getattr(power, "damage_over_time", None) is None
            and not getattr(power, "constant", False))


def _powers(menu: Iterable[LegalAction]) -> list:
    """The distinct powers his own attack offers carry, by source id."""
    seen: dict[str, object] = {}
    for a in menu:
        view = a._attack_view
        if a.kind in ("attack", "strike", "mental_blast") and view is not None:
            seen.setdefault(str(getattr(view, "source_id", None) or view.xmlid), view)
    return list(seen.values())


def _in_reach(session, actor, victim, power, reach_m: float, *,
              paralysis: bool) -> bool:
    """Whether ``power`` reaches the hold on ``victim``.

    WHAT IS PERCEIVED IS THE HOLD, not the man (fix round 3, R2-1). The
    shot is at the Entangle, targeted on its own (6E1 p.216), and an
    Entangle is in plain view where he is: an Invisible man in one is given
    away by it (6E1 p.240), and a Hidden one likewise (RULING F9,
    controller 2026-12-05) --- `concealment.perception_of_entangle_on`, a
    READ without dice (`actions.reach.reaches_at_range`'s RULING).

    A Mental Paralysis is no thing in view: it is reached through the held
    man's mind, so it is HIS OWN perception of that man, read from his
    `sight.Sight` as the menu's gate reads it (final review M2): the man's
    concealment, his Flash, his Mind Scan locks and the perception dice he
    rolled at the top of his Phase. A Fringe roll that found an Invisible
    friend within 2 m finds him here too; no roll is drawn.
    """
    if paralysis:
        from kirby_combat.sight import Sight

        seen = Sight.for_session(session, actor.id).of(actor, victim, session.scene)
        return bool(seen.targetable_mental)     # a Mental Blast at his mind

    from kirby_combat.concealment import perception_of_entangle_on
    from kirby_combat.loop.run import distances_from
    from kirby_combat.perception import NoDice, WouldRoll

    try:
        seen = perception_of_entangle_on(session, actor, victim, roller=NoDice())
    except WouldRoll:
        return False
    if not seen.targetable_physical:
        return False
    distance = (distances_from(session.scene, actor, [victim]) or {}).get(victim.id)
    if distance is None:
        return True                      # a fight on no map gates no range
    if not power.is_ranged:
        return distance <= max(reach_m, float(power.reach_m))
    if power.line_of_sight:
        # A Line Of Sight power reaches what he perceives (6E1 p.344,
        # RULING F4), and the hold is perceived (above).
        return True
    # Standard Range by its metres (6E1 p.129), the one reading.
    from kirby_combat.actions.reach import reaches_at_range

    return reaches_at_range(session, actor, victim, power, distance_m=distance)


def attack_entangle_offers(session: "CombatSession", actor, allies: Iterable,
                           menu: Iterable[LegalAction], reach_m: float) -> list[LegalAction]:
    """Offers to shoot or strike an ally's Entangle off him."""
    from kirby_combat.actions.entangle import Entangle, Transparency

    menu = list(menu)
    powers = [p for p in _powers(menu) if _plain(p)]
    out: list[LegalAction] = []
    for ally in allies:
        if ally.id == actor.id or is_down(ally):
            continue
        for paralysis in (False, True):
            hold = Entangle.held(session, ally.id, mental_paralysis=paralysis)
            if hold is None:
                continue
            if paralysis:
                if hold.transparency is Transparency.STR_ONLY:
                    continue
            elif hold.transparency is not Transparency.NONE or hold.both_take_damage:
                continue
            for power in powers:
                blast = (power.xmlid or "").upper() == "MENTALBLAST"
                if paralysis and not blast:
                    continue             # only a Mental Blast touches it (6E1 p.217)
                if not paralysis and (blast or getattr(power, "is_mental", False)):
                    continue             # a mental power does not touch a physical Entangle
                if not _in_reach(session, actor, ally, power, reach_m,
                                 paralysis=paralysis):
                    continue
                which = "Mental Paralysis" if paralysis else "Entangle"
                cv = (f"against DMCV {TARGETED_PARALYSIS_DMCV}" if paralysis
                      else f"at {TARGETED_ENTANGLE_OCV} OCV against DCV "
                           f"{TARGETED_ENTANGLE_DCV}")
                out.append(LegalAction(
                    action_id=(f"{ATTACK_ENTANGLE}:{'paralysis' if paralysis else 'physical'}"
                               f":{ally.id}:{getattr(power, 'source_id', None) or power.xmlid}"),
                    kind=ATTACK_ENTANGLE, target_id=ally.id,
                    power_xmlid=power.xmlid, power_name=power.name,
                    summary=(f"Break {_friendly(ally)} out: {power.name or power.xmlid} "
                             f"at the {which} holding him ({cv}; BODY {hold.body}, "
                             f"{'MD ' + str(hold.md) if paralysis else f'DEF {hold.pd}/{hold.ed}'}"
                             f"; 6E1 p.216-217)"),
                    _attack_view=power,
                ))
    return out


def ladder_for(session: "CombatSession", actor_id: str,
               menu: Iterable[LegalAction]) -> list[LegalAction]:
    """His escape offers, less the ones his Entangle was bought to refuse."""
    from kirby_combat.actions.entangle import Entangle, Transparency

    paralysis = Entangle.held(session, actor_id, mental_paralysis=True)
    if paralysis is None or paralysis.transparency is not Transparency.STR_ONLY:
        return list(menu)
    # 6E1 p.219: only his EGO, for a Mental Paralysis.
    return [a for a in menu if not a.action_id.startswith("escape:paralysis:attack:")]
