"""Every die one attack needs, rolled in one place.

The resolvers (`loop/resolvers.py`, `loop/autofire_resolvers.py`,
`loop/half_phase_resolvers.py`) and the command line (`cli.py`) roll an
attack's dice through these functions, so there is one implementation of
what an attack draws: its whole dice and its half die (and both packets of a
Reduced Penetration attack), the 3d6 to hit, the 3d6 Hit Location and the
STUN Multiplier die. Each comment below names a defect a separate copy of
this once carried.
"""
from __future__ import annotations

from kirby_combat.models import DiceValues
from kirby_combat.resolution.reduced_penetration import dice_to_roll, whole_dice_rolled


def rolled_dice_count(power, full_dice: int) -> int:
    """How many dice to ROLL for ``full_dice`` whole dice of ``power``.

    `compute_damage` reads the LAST die of `DiceValues.damage` as the
    power's ½d6 whenever `power.half_die` is set (6E2 p.98: roll the half die
    on its own). Every site here rolled `damage_dice` dice -- the whole
    dice only -- so a 4½d6 attack rolled four, `compute_damage` took the
    fourth as the half die, and the attack did 3½d6. One whole die short on
    every half-die attack in the engine: every 1½d6 HKA, every STR 15
    punch (2½d6), every half-die Blast.

    Asked of the power rather than passed as a flag so no site can forget
    it; a missile built here with `half_die=False` gets nothing added.

    AND BOTH PACKETS OF A REDUCED PENETRATION ATTACK (6E1 p.388): it is
    rolled as two halves, each with its own dice, and the count can differ
    from the whole attack's (1d6+1 Killing is 1/2d6 + 1/2d6, two dice).
    `reduced_penetration.dice_to_roll` owns that count; an unsplit attack is
    its whole dice and its half die, as before.
    """
    return dice_to_roll(power, int(full_dice))


def attack_dice(roller, dice_count: int) -> DiceValues:
    """Every die one attack on a PERSON needs, rolled in one place.

    THE STUN MULTIPLIER WAS NEVER ROLLED. 6E2 p.98: the STUN is a rolled STUN
    Multiplier (1/2d6) times the BODY done. `compute_damage`
    implements that exactly, reading the die from
    `DiceValues.stun_multiplier`, and not one construction site in this
    module (`loop/resolvers.py`) ever wrote the field. Its fallback is 1, `(1 + 1) // 2` is 1,
    and so every killing attack came out at the template's base
    multiplier: STUN equal to BODY, forever.

    Heroic campaigns hid it. 6E2 p.98 offers the Hit Location table
    in place of a rolled STUN Multiplier and `actions/base` takes that
    branch, so the O.K. Corral's shotgun to the shoulder really did do
    x3 and the benchmark looked right. Turn Hit Locations off -- the
    default superheroic template, and everything the model-driven line
    runs on -- and the roll underneath stands exposed at its minimum.

    AND FIVE OF THE SIX SITES ROLLED NO LOCATION EITHER. Only the plain
    attack passed `hit_location`; a Push, a Haymaker, a sweep, a
    move-through and the autofire sequence did not, so a heroic fight
    quietly lost Hit Locations for exactly the dramatic attacks most
    likely to decide it.

    Both dice are rolled WHETHER OR NOT the campaign uses them, which is
    the rule this module already followed for the location: resolution
    ignores a value the template does not want, and rolling
    unconditionally keeps ONE dice sequence for a given seed instead of
    two that diverge by template.
    """
    return DiceValues(
        to_hit=roller.roll_dice(3, 6),
        damage=roller.roll_dice(dice_count, 6) if dice_count > 0 else [],
        hit_location=roller.roll_dice(3, 6),
        # 6E2 p.98's 1/2d6, passed as a raw d6 -- `compute_damage` does
        # the round-up halving, and has done all along.
        stun_multiplier=roller.roll_dice(1, 6),
    )


def roll_attack(roller, power) -> DiceValues:
    """Every die one plain use of ``power`` needs: `attack_dice` for the
    dice it rolls (`rolled_dice_count` of its whole dice). The same draw,
    in the same order, as the engine's own attack resolver."""
    return attack_dice(roller, rolled_dice_count(power, whole_dice_rolled(power)))


__all__ = ["attack_dice", "roll_attack", "rolled_dice_count"]
