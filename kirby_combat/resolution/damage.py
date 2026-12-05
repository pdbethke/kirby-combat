"""HERO System 6E damage calculation.

compute_damage(power, dice, template, hit_location=None) -> DamageResult

Normal damage
-------------
- STUN = sum of all full dice values
- BODY per full die: 1 → 0, 2-5 → 1, 6 → 2
- Half die (power.half_die=True): consume next dice value as half-die.
    STUN += ceil(value / 2)            (6E2 p.100: "multiplied by one-half
                                        and rounded up")
    BODY += 1 if value >= 4 else 0     (6E2 p.100: "1 BODY if the roll is
                                        a 4, 5, or 6")
- Plus one (power.plus_one=True): STUN += 1, no BODY change
- Minus one pip (power.minus_one=True): STUN -= 1, floored at 0

Killing damage
--------------
- BODY = sum of all full dice values
    (half_die: BODY += ceil(value / 2), the same 1-3 a ½d6 gives
     everywhere else -- see `half_die_face`)
    (plus_one: BODY += 1)
    (minus_one: BODY -= 1, floored at 0, before the STUN multiplier)
- STUN multiplier (per 6E2 p100 §Killing Damage Attacks):
    If template.killing_stun_mult_fixed is set → use that value.
    Otherwise: roll ½d6 (range 1-3) — caller passes a raw d6 in
    dice.stun_multiplier[0] (1-6) and we map to a half-die value
    via half_die = (raw_d6 + 1) // 2 (round-up halving).
    Final multiplier = base + (half_die - 1) + power.increased_stun_mult,
    minimum 1.
    Per 6E1 p244, Increased STUN Multiplier ADDS to the rolled ½d6.
- STUN = BODY × multiplier  (integer result)
"""
from __future__ import annotations

from kirby_combat.models import AttackPower, DamageResult, DiceValues
from kirby_combat.template import CombatTemplate


# ---------------------------------------------------------------------------
# BODY taken costs STUN
# ---------------------------------------------------------------------------

def stun_for_body_taken(stun_taken: int, body_taken: int) -> int:
    """The STUN a man takes once his defenses are done: never less than
    the BODY that got through.

    6E2 p.105: "Regardless of whether an attack does Normal Damage or
    Killing Damage, a character automatically takes 1 STUN for every 1
    point of BODY damage that gets through his defenses." Brannoch (PD 40, 5
    of it Resistant) takes "5 BODY, 0 STUN" from a .44 and so "takes 5
    STUN regardless of his defenses".

    A FLOOR, NOT AN ADDITION: STUN that already got through is not added
    to. Applied LAST, to the damage TAKEN (after defenses, Damage
    Reduction and any halving save), because "gets through his defenses"
    is about what reached him. Every door that subtracts defenses from a
    hit calls this, so a killing attack against a brick with no resistant
    defense cannot drop him to negative BODY without touching his STUN ---
    which it did in kirby-app's 0.22.0 demo (HARLOW, -1 BODY, 1 STUN lost).
    """
    stun_taken, body_taken = int(stun_taken), int(body_taken)
    return max(stun_taken, body_taken) if body_taken > 0 else stun_taken


def knockback_body_rolled(damage: DamageResult) -> int:
    """The BODY rolled that Knockback is figured from (6E2 p.116).

    The whole roll's BODY, except for Reduced Penetration, whose Knockback
    comes from the higher of its two BODY rolls (6E1 p.390). An unsplit
    attack has one packet, which IS its BODY, so this is one reading for
    both.
    """
    return max(damage.packets)


def body_through(damage: DamageResult, defense: int) -> int:
    """The BODY that gets past ``defense``, packet by packet (6E1 p.390).

    Each packet is applied against the defense on its own; an unsplit
    attack is one packet, so this is ``max(0, body - defense)`` for it.
    """
    return sum(max(0, int(p) - int(defense)) for p in damage.packets)


# ---------------------------------------------------------------------------
# The half die
# ---------------------------------------------------------------------------

def half_die_face(value: int) -> int:
    """What a ½d6 reads as: the d6 face halved and ROUNDED UP, 1-3.

    6E2 p.100: "The face value of the die is multiplied by one-half and
    rounded up to get the number of STUN done." This was ``value // 2``,
    which rounds DOWN: a 1 did no STUN at all, a 5 did 2, and every half
    die in the engine was worth half a point less than the book's on
    average. The STUN Multiplier's ½d6 (same page) was always read this
    way, round-up, so the two half dice in one killing attack disagreed.

    A killing attack's ½d6 of BODY uses the same reading: its dice total
    IS the BODY (p.100), and a half die totals 1-3 there as it does for
    the STUN Multiplier.
    """
    return (int(value) + 1) // 2


def half_die_body(value: int) -> int:
    """A normal attack's ½d6 BODY: "1 BODY if the roll is a 4, 5, or 6"
    (6E2 p.100). This said ``>= 5``, so a 4 did none."""
    return 1 if int(value) >= 4 else 0


# ---------------------------------------------------------------------------
# BODY-per-die table for normal damage
# ---------------------------------------------------------------------------

def _body_for_normal_die(value: int) -> int:
    """Return the BODY contribution of a single normal-damage die face."""
    if value == 1:
        return 0
    if value == 6:
        return 2
    return 1  # 2-5


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def compute_damage(
    power: AttackPower,
    dice: DiceValues,
    template: CombatTemplate,
    hit_location: str | None = None,
) -> DamageResult:
    """Compute raw damage from rolled dice, returning a DamageResult.

    Parameters
    ----------
    power:
        The attacking power/weapon (determines damage_type, half_die, plus_one,
        increased_stun_mult).
    dice:
        Raw dice values.  ``dice.damage`` holds the individual die results.
        If ``power.half_die`` is True, the *last* value in ``dice.damage`` is
        treated as the half-die result; the preceding values are full dice.
        ``dice.stun_multiplier`` is consumed for killing attacks (first element).
    template:
        Campaign template governing the stun-multiplier rules.
    hit_location:
        Optional hit location string (reserved for future location modifiers).

    Returns
    -------
    DamageResult
    """
    if power.reduced_penetration:
        return _compute_split(power, dice, template, hit_location)
    audit: list[str] = []
    damage_values = list(dice.damage)

    # ------------------------------------------------------------------
    # Split full dice vs half-die
    # ------------------------------------------------------------------
    if power.half_die and damage_values:
        half_die_value = damage_values[-1]
        full_dice = damage_values[:-1]
        audit.append(
            f"Half-die enabled: full dice={full_dice}, half-die raw value={half_die_value}"
        )
    else:
        half_die_value = None
        full_dice = damage_values

    audit.append(f"Full dice: {full_dice}")

    # ------------------------------------------------------------------
    # Delegate to damage-type-specific calculation
    # ------------------------------------------------------------------
    if power.damage_type == "killing":
        stun, body, stun_mult = _compute_killing(
            power, full_dice, half_die_value, dice, template, audit
        )
    else:
        # Treat anything that is not "killing" as normal damage
        stun, body, stun_mult = _compute_normal(
            power, full_dice, half_die_value, audit
        )

    audit.append(f"Final → STUN={stun}, BODY={body}")

    return DamageResult(
        stun=stun,
        body=body,
        dice_values=dice,
        damage_type=power.damage_type,
        hit_location=hit_location or "",
        stun_multiplier=stun_mult,
        body_multiplier=1.0,
        is_partial=False,
        audit=audit,
        packets=(body,),
        half_dice_at=((len(damage_values) - 1,) if half_die_value is not None else ()),
    )


def _compute_split(
    power: AttackPower,
    dice: DiceValues,
    template: CombatTemplate,
    hit_location: str | None,
) -> DamageResult:
    """Reduced Penetration (6E1 p.390): each packet's BODY on its own dice,
    the STUN on the whole roll.

    The roll is cut into its packets by `reduced_penetration.values_by_packet`
    (first packet's dice, then the second's; a packet's 1/2d6 last within
    it), which raises if the roll does not cover both. A Killing attack's
    STUN is the summed BODY times ONE STUN Multiplier; a Normal attack's is
    the summed STUN of both packets.
    """
    from dataclasses import replace

    from kirby_combat.resolution.reduced_penetration import values_by_packet

    audit: list[str] = [(
        f"Reduced Penetration (6E1 p.390): {power.damage_dice}"
        f"{'½' if power.half_die else ''}d6 {power.damage_type} in two packets")]
    killing = power.damage_type == "killing"
    bodies: list[int] = []
    half_at: list[int] = []
    stun = 0
    start = 0
    for n, (packet, values) in enumerate(values_by_packet(power, dice.damage), 1):
        if packet.half:
            half_at.append(start + len(values) - 1)
        start += len(values)
        part = replace(power, damage_dice=packet.full, half_die=packet.half,
                       plus_one=packet.plus_one, minus_one=packet.minus_one)
        half = values[-1] if packet.half else None
        full = values[:-1] if packet.half else values
        audit.append(f"Packet {n}: dice {values}")
        if killing:
            bodies.append(_killing_body(part, full, half, audit))
        else:
            packet_stun, packet_body, _ = _compute_normal(part, full, half, audit)
            stun += packet_stun
            bodies.append(packet_body)
    body = sum(bodies)
    stun_mult = 1
    if killing:
        stun_mult = _killing_stun_multiplier(power, dice, template, audit)
        stun = body * stun_mult
        audit.append(f"Killing STUN: {body} BODY (both packets) × {stun_mult} = {stun}")
    audit.append(f"Final → STUN={stun}, BODY={body} in packets {tuple(bodies)}")
    return DamageResult(
        stun=stun,
        body=body,
        dice_values=dice,
        damage_type=power.damage_type,
        hit_location=hit_location or "",
        stun_multiplier=stun_mult,
        body_multiplier=1.0,
        is_partial=False,
        audit=audit,
        packets=tuple(bodies),
        half_dice_at=tuple(half_at),
    )


# ---------------------------------------------------------------------------
# Normal damage
# ---------------------------------------------------------------------------

def _compute_normal(
    power: AttackPower,
    full_dice: list[int],
    half_die_value: int | None,
    audit: list[str],
) -> tuple[int, int, int]:
    """Return (stun, body, stun_multiplier=1) for a normal damage roll."""
    stun = sum(full_dice)
    body = sum(_body_for_normal_die(v) for v in full_dice)
    audit.append(f"Normal STUN from full dice: {stun}")
    audit.append(f"Normal BODY from full dice: {body}")

    # Half-die contribution
    if half_die_value is not None:
        hd_stun = half_die_face(half_die_value)
        hd_body = half_die_body(half_die_value)
        stun += hd_stun
        body += hd_body
        audit.append(
            f"Half-die value={half_die_value}: STUN +{hd_stun}, BODY +{hd_body}"
        )

    # Plus-one contribution (STUN only, no BODY)
    if power.plus_one:
        stun += 1
        audit.append("Plus-one: STUN +1, BODY +0")

    # Minus-one pip: the ladder's "+1d6 -1" rung. The added die is already
    # in the dice; this takes the pip back off the STUN, never below zero.
    if getattr(power, "minus_one", False):
        stun = max(0, stun - 1)
        audit.append("Minus-one pip: STUN -1")

    return stun, body, 1


# ---------------------------------------------------------------------------
# Killing damage
# ---------------------------------------------------------------------------

def _compute_killing(
    power: AttackPower,
    full_dice: list[int],
    half_die_value: int | None,
    dice: DiceValues,
    template: CombatTemplate,
    audit: list[str],
) -> tuple[int, int, int]:
    """Return (stun, body, stun_multiplier) for a killing damage roll."""
    body = _killing_body(power, full_dice, half_die_value, audit)
    stun_mult = _killing_stun_multiplier(power, dice, template, audit)
    stun = body * stun_mult
    audit.append(f"Killing STUN: {body} BODY × {stun_mult} multiplier = {stun}")

    return stun, body, stun_mult


def _killing_body(
    power: AttackPower,
    full_dice: list[int],
    half_die_value: int | None,
    audit: list[str],
) -> int:
    """A killing roll's BODY: the dice's faces, its half die and pips."""
    # BODY = sum of full dice (raw face values, not normal-damage counting)
    body = sum(full_dice)
    audit.append(f"Killing BODY from full dice: {body}")

    # Half-die adds its 1-3 to BODY (6E2 p.100, round up)
    if half_die_value is not None:
        hd_body = half_die_face(half_die_value)
        body += hd_body
        audit.append(f"Half-die value={half_die_value}: BODY +{hd_body}")

    # Plus-one adds 1 to BODY
    if power.plus_one:
        body += 1
        audit.append("Plus-one: BODY +1")

    # Minus-one pip: the ladder's "+1d6 -1" rung. The added die is already
    # in the dice; this takes the pip back off the BODY, never below zero.
    # BODY is taken before the STUN multiplier, so the pip is worth the
    # multiplier in STUN too -- which is what 2d6-1 means at the table.
    if getattr(power, "minus_one", False):
        body = max(0, body - 1)
        audit.append("Minus-one pip: BODY -1")
    return body


def _killing_stun_multiplier(
    power: AttackPower,
    dice: DiceValues,
    template: CombatTemplate,
    audit: list[str],
) -> int:
    """The killing STUN Multiplier (6E2 p.100), rolled once per attack."""
    if template.killing_stun_mult_fixed is not None:
        stun_mult = template.killing_stun_mult_fixed
        audit.append(f"Killing STUN multiplier: fixed={stun_mult} (from template)")
    else:
        # Per 6E2 p100: roll ½d6 (range 1-3). Caller passes a raw d6 (1-6);
        # we map to a half-die via round-up halving: (n+1)//2 → 1,1,2,2,3,3.
        stun_mult_die = dice.stun_multiplier[0] if dice.stun_multiplier else 1
        half_die = (stun_mult_die + 1) // 2
        base = template.killing_stun_mult_base
        inc = power.increased_stun_mult or 0
        raw_mult = base + (half_die - 1) + inc
        stun_mult = max(1, raw_mult)
        audit.append(
            f"Killing STUN multiplier: ½d6 from die={stun_mult_die} → half_die={half_die}, "
            f"base={base}, +increased={inc} → final={stun_mult}"
        )
    return stun_mult
