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
    NORMAL, Dice, Doubling, add_strength, at_most_double, hand_to_hand_dice,
    shift_damage_classes, str_damage_classes,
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
    # What it was before anything was added is its base attack (`base_of`).
    base = (dice_of(attack) if dcs > 0 and attack.base is None and attack.on_top is None
            else attack.base)
    return replace(with_dice(attack, dice), dc_row=row, base=base)


def _kind(attack: AttackPower) -> str:
    return NORMAL if attack.damage_type == "mental" else attack.damage_type


def base_of(attack: AttackPower) -> Dice:
    """The base attack a GM may rule cannot be more than doubled (6E2
    p.99-100): a weapon's or an Attack Power's own dice, before his STR and
    anything else he adds. A Hand-To-Hand Attack counts as STR damage, so
    with it the base is the HA and all his STR."""
    if attack.on_top is not None and attack.unaugmented is not None:
        if attack.on_top.doubles_at_most:
            return attack.unaugmented
        return hand_to_hand_dice(attack.unaugmented, attack.on_top.strength,
                                 advantage=advantage_of(attack))[0]
    return attack.base if attack.base is not None else dice_of(attack)


def limited(attack: AttackPower, doubling: Doubling) -> AttackPower:
    """``attack`` as the GM's ruling on doubling leaves it once something has
    been added to it: cut to double its base attack when he rules that
    everything added is limited (6E2 p.99), and as it is otherwise."""
    if Doubling(doubling) is not Doubling.EVERYTHING:
        return attack
    cut = at_most_double(dice_of(attack), base_of(attack), _kind(attack))
    if cut == dice_of(attack):
        return attack
    return replace(with_dice(attack, cut), dc_row=None)


def ruling_for(combatant) -> Doubling:
    """The GM's ruling on doubling as ``combatant`` fights under it: the one
    the fight's terms put on him (`FightTermsStated`). Before any are stated
    his attacks are as his sheet builds them, his STR alone limited."""
    ruling = combatant.state.doubling
    return Doubling.STRENGTH if ruling is None else Doubling(ruling)


def wielded(own: Dice, damage_type: str, on_top: OnTop, *,
            advantage: float, doubling: Doubling) -> tuple[Dice, int | None]:
    """An attack's own dice with ``on_top`` on them, and the row they came to:
    his STR (6E2 p.99-100; an HA's, 6E1 p.231), then the Damage Classes, under
    the GM's ruling on doubling (6E2 p.99). His STR is cut to double the
    weapon unless he rules nothing is limited, and always for a weapon with a
    STR Minimum (6E2 p.199); everything is cut to double the base attack when
    he rules that everything is."""
    doubling = Doubling(doubling)
    base = own
    if not on_top.doubles_at_most:
        dice, row = hand_to_hand_dice(own, on_top.strength, advantage=advantage)
        base = dice
    elif doubling is Doubling.NOTHING and not on_top.str_minimum:
        dice, row = shift_damage_classes(
            own, damage_type, str_damage_classes(max(0, on_top.strength)),
            advantage=advantage, row=None)
    else:
        dice, row = add_strength(own, damage_type, on_top.strength, advantage=advantage)
    dice, row = shift_damage_classes(dice, damage_type, on_top.damage_classes,
                                     advantage=advantage, row=row)
    if doubling is Doubling.EVERYTHING:
        cut = at_most_double(dice, base, damage_type)
        if cut != dice:
            return cut, None
    return dice, row


__all__ = ["advantage_of", "base_of", "dice_of", "limited", "moved_by", "ruling_for",
           "wielded",
           "with_dice"]
