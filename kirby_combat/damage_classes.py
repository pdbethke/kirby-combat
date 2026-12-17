"""Adding Damage Classes to an attack, and taking them off.

6E2 p.97-101: a Damage Class is 5 Active Points, so it buys less on an attack
whose Advantages change how the victim takes damage, and the book's table says
how much. The table is kirby-cost's (`kirby_cost.engine.damage`); this moves an
``AttackPower`` along it. Everything that adds or removes DCs comes here: a
Haymaker, a maneuver with a weapon, the DC Talents, Damage Negation (6E1
p.183-184), a DC penalty, Reduced By Range (6E1 p.388) and a Spread (6E2
p.49). A Push does not: its Advantages come free (6E2 p.133,
`resolution.damage_taken.pushed_power`).
"""
from __future__ import annotations

from dataclasses import replace

from kirby_cost.engine.damage import (
    NORMAL, Dice, add_strength, hand_to_hand_dice, shift_damage_classes,
)

from kirby_combat.models import AttackPower, OnTop


def dice_of(attack: AttackPower) -> Dice:
    return Dice(full=int(attack.damage_dice), half=bool(attack.half_die),
                plus_one=bool(attack.plus_one), minus_one=bool(attack.minus_one))


def with_dice(attack: AttackPower, dice: Dice) -> AttackPower:
    return replace(attack, damage_dice=dice.full, half_die=dice.half,
                   plus_one=dice.plus_one, minus_one=dice.minus_one)


def advantage_of(attack: AttackPower) -> float:
    """The column of 6E2 p.101 the attack's DCs are in. One read off a build
    always states it; one written by hand with an Advantage that counts (6E2
    p.98) and no ``dc_advantage`` is refused, not read as having none."""
    if attack.dc_advantage is not None:
        return attack.dc_advantage
    counted = [name for name in (
        "armor_piercing", "penetrating", "avad", "autofire", "area", "constant",
        "damage_over_time", "double_knockback", "does_knockback", "uncontrolled",
    ) if getattr(attack, name)]
    if attack.increased_stun_mult > 0:
        counted.append("increased_stun_mult")
    if counted:
        raise ValueError(
            f"{attack.name!r} has {', '.join(counted)}, which changes what a Damage "
            "Class is worth (6E2 p.98): state dc_advantage, the total of its "
            "Advantages that affect how the victim takes damage")
    return 0.0


def moved_by(attack: AttackPower, dcs: int) -> AttackPower:
    """``attack`` with ``dcs`` Damage Classes more, or fewer when negative."""
    if not dcs:
        return attack
    # A Mental Blast rolls Normal dice, at 10 points each (6E2 p.97): its
    # dc_advantage already says so.
    kind = NORMAL if attack.damage_type == "mental" else attack.damage_type
    dice, row = shift_damage_classes(dice_of(attack), kind, dcs,
                                     advantage=advantage_of(attack), row=attack.dc_row)
    return replace(with_dice(attack, dice), dc_row=row)


def wielded(own: Dice, damage_type: str, on_top: OnTop, *,
            advantage: float) -> tuple[Dice, int | None]:
    """An attack's own dice with ``on_top`` on them, and the row they came to:
    his STR (6E2 p.99-100; an HA's, 6E1 p.231), then the Damage Classes."""
    if on_top.doubles_at_most:
        dice, row = add_strength(own, damage_type, on_top.strength, advantage=advantage)
    else:
        dice, row = hand_to_hand_dice(own, on_top.strength, advantage=advantage)
    return shift_damage_classes(dice, damage_type, on_top.damage_classes,
                                advantage=advantage, row=row)


__all__ = ["advantage_of", "dice_of", "moved_by", "wielded", "with_dice"]
