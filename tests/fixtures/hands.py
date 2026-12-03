"""Grips for hand-built money fights (6E2 p.201-202).

STR Minimum follows the hands on the weapon, so a MONEY fight's weapon with
a STR Minimum (or Required Hands One-and-a-Half) needs its grip stated
(`grips.state_grips`, `GripsMissing` otherwise: no hand is assumed). Tests
written before that state them here, by weapon name.
"""
from __future__ import annotations

from kirby_combat import weapons as W
from kirby_combat.grips import Grip, state_grips


def grips_stated(session, hands_by_name: dict[str, str]):
    """``session`` with each fighter's accessible foci gripped as
    ``hands_by_name`` says (by the weapon's name; a weapon it does not name
    raises KeyError: no hand is assumed). A fighter with no weapon states
    nothing."""
    for cid, combatant in session.combatants.items():
        grips = tuple(Grip(w.weapon_id, hands_by_name[w.name])
                      for w in W.accessible_foci(combatant))
        if grips:
            session = state_grips(session, cid, grips)
    return session


def all_gripped(session, hands: str):
    """Every fighter's every accessible focus in ``hands`` (right, left,
    both). For a fight with one weapon a man; the hands are the caller's
    statement, not a default."""
    for cid, combatant in session.combatants.items():
        grips = tuple(Grip(w.weapon_id, hands)
                      for w in W.accessible_foci(combatant))
        if grips:
            session = state_grips(session, cid, grips)
    return session
