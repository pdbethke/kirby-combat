"""A martial maneuver made as part of a Full Move ("FMove").

Flying Tackle, Passing Strike / Throw / Disarm, Charge, Flying Grab, Sacrifice
Lunge: HD's builder marks each with the HERO System Martial Arts element
``FMove`` --- the maneuver is performed at the end of, or during, a Full Move.
6E2 has the mechanic in its own words: a Move By is a Full Move that carries
him past the target and a Move Through runs into him (6E2 p.70), both resolved
at the end of the charge with the damage the velocity buys. So an FMove
maneuver is the charge of `actions/velocity_maneuvers.py` around the maneuver's
own blow (`martial_resolution.blow`).

THE RULE, element by element:

* THE CHARGE is `actions/charge.py`'s, by whichever of his movements the offer
  names and at the velocity its run-up buys. A charge that cannot end in
  contact is refused, exactly as the menu refuses to offer it.
* THE BLOW is the maneuver's: its OCV on the roll, its DCV until his next
  Phase, its damage (STR + DCs, plus +1d6 per full 10m of velocity for
  ``+v/10``, 6E2 p.99), its Grab or Disarm. RULING: the maneuver's own CV
  modifiers REPLACE Move By's -2/-2 and Move Through's -v/10/-3, as a Martial
  Maneuver's modifiers replace the Combat Maneuver it improves on (they work
  the same way, with other modifiers, 6E2 p.91).
* NO RECOIL. Move By and Move Through hurt the attacker (6E2 p.70) because
  they ARE the collision; HD's elements for these maneuvers name no damage to
  the attacker, and none is invented. Flying Tackle's cost is its own "You
  Fall".
* THE FOLLOW-THROUGH, from the elements: a maneuver that takes hold (a Grab)
  or puts him down too (You Fall) ends where it hit, as a Move Through that
  hits may halt where he struck the target (6E2 p.71); every other one is a
  Move By, and whether he hits or not, he ends at the end of his path (6E2
  p.70). One that misses runs on, as a Move Through that misses
  carries on in a straight line through the spot where the target stood (6E2 p.70).
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from kirby_combat.actions.maneuver_effects import MartialEffect

if TYPE_CHECKING:
    from kirby_combat.enumeration import LegalAction
    from kirby_combat.loop.registry import ResolvedAction


def stops_at_contact(effect: MartialEffect) -> bool:
    """Whether a landed FMove maneuver ends where it hit (see the docstring)."""
    return effect.grab or effect.actor_falls


def resolve_fmove(session, actor, action: "LegalAction", mv, effect: MartialEffect,
                  *, template, roller) -> "ResolvedAction":
    from kirby_combat.actions.martial_resolution import blow
    from kirby_combat.actions.charge import CannotCharge, carry_on, plan_charge
    from kirby_combat.actions.reach import maneuver_reach_m
    from kirby_combat.loop.registry import ResolvedAction, UnresolvableAction, _events_since
    from kirby_combat.loop.resolvers import _move_capacity, _recorded
    from kirby_combat.placement import move_toward
    from kirby_world.occupancy import position_of

    start_session = session
    target_id = action.target_id
    if action.mode is None:
        raise UnresolvableAction(action.kind, action.action_id)
    scene = session.scene
    there = position_of(scene, target_id) if scene is not None else None
    # The charge ends where the blow reaches: barehanded his Reach (6E2
    # p.54), with a weapon the weapon's (6E2 p.99, p.201). The offer
    # was gated at the same `maneuver_reach_m`.
    try:
        charge = plan_charge(scene, actor, target_id, mode=action.mode,
                             combat_m=_move_capacity(actor, action.mode),
                             reach_m=maneuver_reach_m(actor, action._wielded))
    except CannotCharge as why:
        return _recorded(session, actor, action, None, {
            "kind": action.kind, "target_id": target_id, "hit": False,
            "maneuver_id": mv.maneuver_id, "out_of_reach": True,
            "stun_dealt": 0, "body_dealt": 0, "note": f"no {mv.name}: {why}",
        })
    if charge.contact is not None:
        session, _ = move_toward(session, actor.id, charge.contact, mode=charge.mode,
                                 distance_m=_move_capacity(actor, charge.mode),
                                 template=template, roller=roller)

    target = session.combatants[target_id]
    me = session.combatants[actor.id]
    session, result = blow(session, me, target, action, mv, effect,
                           template=template, roller=roller, velocity_mps=charge.velocity_m)

    if not (result.hit and stops_at_contact(effect)):
        session = carry_on(session, actor.id, charge, there, template=template, roller=roller)
    return ResolvedAction(
        session=session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(start_session, session),
    )
