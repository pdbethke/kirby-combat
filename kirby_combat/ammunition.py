"""Which weapons are real objects, and so carry real ammunition.

A weapon is a REAL OBJECT in a fight that asks for it (`FightTerms.
real_objects`) when it is money gear in a money fight (6E2 p.198: bought with
the campaign's money, so it is a real thing) or a points purchase bought Real
Weapon (6E2 p.200). Points powers without Real Weapon are unchanged: nothing
here reads them.
"""
from __future__ import annotations

from typing import Any

from kirby_combat.ending import is_money_fight, real_objects_on


def is_real_weapon(purchase: Any) -> bool:
    """True when the purchase, or one enclosing it (a Multipower or Compound
    it sits in), carries the Real Weapon modifier (6E2 p.200)."""
    from kirby_cost.model.modifiers import find_modifier

    return find_modifier(purchase, "REALWEAPON") is not None


def real_object(session: Any, weapon: Any) -> bool:
    """True when ``weapon`` (a `weapons.Weapon`) is a real object in this
    fight: the fight tracks real objects AND it is money gear in a money
    fight, or its purchase is bought Real Weapon. Raises `FightTermsMissing`
    if the fight has no terms (no default)."""
    if not real_objects_on(session):
        return False
    if weapon.money and is_money_fight(session):
        return True
    from kirby_combat.grips import _purchase

    return is_real_weapon(_purchase(session.combatants[weapon.owner_id],
                                    weapon.weapon_id))


__all__ = ["is_real_weapon", "real_object"]
