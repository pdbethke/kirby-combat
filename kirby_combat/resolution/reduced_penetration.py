"""Reduced Penetration: an attack's BODY in two packets (6E1 p.390).

6E1 p.390: Reduced Penetration (-1/4) splits the attack's damage into two
equal halves. Each half is rolled as its own dice, and each half's BODY is
applied against the target's defenses separately. The STUN is figured from
the whole roll (one STUN Multiplier for a Killing attack), and Knockback
from the higher of the two BODY rolls. Damage Classes added to the attack
(STR, a Martial maneuver's, a Push) go in BEFORE the split, so the split is
taken of the attack as it lands.

This module owns the SPLIT and the dice COUNT, and nothing else:

* `packets_of` says what each half is;
* `dice_to_roll` says how many d6 the attack draws, so every roller in the
  engine draws enough for both halves (`loop/resolvers._with_half_die`
  asks it);
* `values_by_packet` cuts a recorded roll back into its halves.

`resolution/damage.compute_damage` reads the halves; the defenses are
applied per packet by `resolution/damage_taken`. The Damage Class arithmetic
is kirby-cost's (`damage_classes`, `dice_for`), not a second copy here.

RULING (controller, 2026-12-03), on 6E1 p.390: an odd number of Damage
Classes splits ceil and floor, the larger half first.

RULING R15 (controller, 2026-12-03), on 6E1 p.390 and 6E2 p.101 (a half die
is not a Damage Class): a Normal attack splits its WHOLE dice ceil/floor, and
its 1/2d6 goes with the first, larger packet, as the odd Damage Class does:
7 1/2d6 is 4 1/2d6 and 3d6; 6 1/2d6 is 3 1/2d6 and 3d6. A Normal attack's
pips (+1 or the "+1d6 -1" rung) touch only STUN, which is figured on the
whole roll, so they ride on the first packet too.

RECORDED ROLL (ruling R3, controller 2026-12-03): both halves are drawn from
the attack's own roller into `DiceValues.damage`, the first packet's dice
then the second's, each packet's 1/2d6 last within it. A replay reads the
same dice the same way.
"""
from __future__ import annotations

from typing import Any

from kirby_cost.engine.damage import KILLING, NORMAL, Dice, damage_classes, dice_for


def attack_dice(power: Any, full_dice: int) -> Dice:
    """``full_dice`` whole dice of ``power``, with its half die and pips."""
    return Dice(full=int(full_dice), half=bool(power.half_die),
                plus_one=bool(power.plus_one), minus_one=bool(power.minus_one))


def packets_of(power: Any, full_dice: int) -> tuple[Dice, ...]:
    """The packets ``full_dice`` whole dice of ``power`` are rolled in.

    One packet, the attack's own dice, unless it was bought with Reduced
    Penetration; then two (6E1 p.390), the larger first (RULING, controller
    2026-12-03). ``full_dice`` is passed rather than read so a caller rolling
    a changed count (a Push's added DC, a trimmed Spread) splits what it
    rolls.
    """
    whole = attack_dice(power, full_dice)
    if not power.reduced_penetration:
        return (whole,)
    if power.damage_type == KILLING:
        dcs = damage_classes(whole, KILLING)
        return (dice_for(dcs - dcs // 2, KILLING), dice_for(dcs // 2, KILLING))
    if power.damage_type != NORMAL:
        raise ValueError(
            f"Reduced Penetration on {power.name!r}: no split for damage type "
            f"{power.damage_type!r}; 6E1 p.390 splits Normal or Killing damage")
    # Normal: a whole die is a Damage Class (6E2 p.99).
    big, small = whole.full - whole.full // 2, whole.full // 2
    # RULING R15 (controller, 2026-12-03): the 1/2d6 goes with the first,
    # larger packet (see the module).
    first = Dice(full=big, half=whole.half, plus_one=whole.plus_one,
                 minus_one=whole.minus_one)
    second = Dice(full=small, half=False, plus_one=False, minus_one=False)
    return (first, second)


def dice_in(packet: Dice) -> int:
    """How many d6 one packet rolls: its whole dice, and its 1/2d6 as one."""
    return packet.full + (1 if packet.half else 0)


def dice_to_roll(power: Any, full_dice: int) -> int:
    """How many d6 an attack of ``full_dice`` whole dice draws, every packet
    counted. A 1d6+1 Killing attack with Reduced Penetration rolls TWO (1/2d6
    and 1/2d6, 6E1 p.390); a 2 1/2d6 one rolls two where unsplit it rolls
    three."""
    return sum(dice_in(p) for p in packets_of(power, full_dice))


def whole_dice_rolled(power: Any) -> int:
    """The whole dice an attack is ROLLED with, at the doors that roll the
    attack as written.

    At least one for an attack that is not split: the floor those doors have
    always applied (so a 1/2d6 or 0d6+1 attack draws a whole die; a
    pre-existing reading, not this rule's, and kept so a fight that does not
    involve Reduced Penetration rolls exactly as before).

    A Reduced Penetration attack is rolled as its own Damage Classes split
    in two (6E1 p.390), and `compute_damage` reads that split off
    `power.damage_dice`; a floored die would be a die neither packet has. A
    1/2d6 Killing bite (2 DC) is +1 and +1, and rolls none.
    """
    whole = int(power.damage_dice or 0)
    return whole if power.reduced_penetration else max(1, whole)


def values_by_packet(power: Any, values: list[int]) -> tuple[tuple[Dice, list[int]], ...]:
    """A recorded roll cut back into its packets, for a power whose
    ``damage_dice`` is the attack as rolled.

    Raises when the roll does not cover exactly the packets: the dice the
    resolver drew and the attack it resolves must agree, and a silent
    reading of a short roll would put a die in the wrong half.
    """
    packets = packets_of(power, int(power.damage_dice))
    needed = sum(dice_in(p) for p in packets)
    values = [int(v) for v in values]
    if len(values) != needed:
        raise ValueError(
            f"Reduced Penetration on {power.name!r}: {len(values)} dice rolled, "
            f"but its {power.damage_dice}d6 split into "
            f"{' + '.join(_label(p) for p in packets)} needs {needed} "
            "(6E1 p.390; draw them with `dice_to_roll`)")
    out, at = [], 0
    for p in packets:
        out.append((p, values[at:at + dice_in(p)]))
        at += dice_in(p)
    return tuple(out)


def _label(p: Dice) -> str:
    pip = "+1" if p.plus_one else "-1" if p.minus_one else ""
    return f"{p.full}{'½' if p.half else ''}d6{pip}"
