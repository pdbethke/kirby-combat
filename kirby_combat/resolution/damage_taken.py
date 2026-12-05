"""What one hit does to a man: the damage step of the attack door.

LIFTED FROM `actions/base.py` (2026-11-10), verbatim but for the names its
inputs arrive under, so the resolver and anything that prices an attack
before it is rolled (`kirby_combat.odds`) ask ONE function and cannot
disagree. kirby-ai's EV seat assembled its own copy from the pieces and
missed the Penetrating minimum; a rule with two homes drifts.

Defense (6E1 p.185: Damage Negation before the roll), the damage, the
defenses (Hit Location multipliers in the order the book gives), the shot
that found the cover, AVAD's STUN only, Damage Reduction, Penetrating's
minimum, a save that halves the damage taken, and the STUN a BODY costs.
WHERE it landed --- the Hit Location roll and whether it found the cover ---
is the caller's (it needs the attack's aim and the cover it was rolled
against), and arrives as ``location`` and ``blocked_by_cover``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from kirby_combat.models import DamageResult, DefenseProfile, DiceValues
from kirby_combat.resolution.damage import (
    body_through,
    compute_damage,
    stun_for_body_taken,
)
from kirby_combat.resolution.defense import compute_defense
from kirby_combat.resolution.hit_location import killing_damage, normal_damage


@dataclass(frozen=True)
class DamageTaken:
    """What got through, and what it was worked out from."""

    stun: int
    body: int
    damage: DamageResult
    defense: DefenseProfile
    #: The attack as it landed: Damage Negation and a DC penalty take dice
    #: off it before the roll (6E1 p.185), and Knockback and status read it.
    power: Any
    dice: DiceValues
    audit: tuple[str, ...]


def through_defenses(damage: DamageResult, damage_type: str,
                     defense: DefenseProfile, *, location,
                     surprise_stun_x: int) -> tuple[int, int]:
    """(STUN, BODY) past the defenses, before cover, AVAD, Damage Reduction,
    Penetrating and the rest of `damage_taken`.

    BODY PACKET BY PACKET (6E1 p.390): Reduced Penetration's two halves each
    meet the defenses on their own, and with a Hit Location each goes
    through the location's BODY step on its own (6E2 p.110). The STUN is
    figured once, on the whole roll (a Killing attack's summed BODY times
    the location's STUNx). An unsplit attack is one packet, so this is the
    same arithmetic it always was. ``location`` is a `LocationEffect` or
    None (no Hit Location); ``surprise_stun_x`` is 6E2 p.52's doubling, 1
    when he is not Surprised. The one reading: `damage_taken` and the
    decision grader (`critique._best_case`) both call it.
    """
    killing = damage_type == "killing"
    if location is not None:
        if killing:
            stun, _ = killing_damage(
                damage.body, total_defense=defense.total_defense,
                resistant_defense=defense.resistant_defense,
                effect=location, stun_multiplier=surprise_stun_x)
            body = sum(killing_damage(
                packet, total_defense=defense.total_defense,
                resistant_defense=defense.resistant_defense,
                effect=location, stun_multiplier=surprise_stun_x,
            )[1] for packet in damage.packets)
        else:
            stun, _ = normal_damage(
                damage.stun, damage.body, total_defense=defense.total_defense,
                effect=location, stun_multiplier=surprise_stun_x)
            body = sum(normal_damage(
                0, packet, total_defense=defense.total_defense,
                effect=location, stun_multiplier=surprise_stun_x,
            )[1] for packet in damage.packets)
        return stun, body
    stun = max(0, damage.stun * surprise_stun_x - defense.total_defense)
    body = body_through(damage, defense.resistant_defense if killing
                        else defense.total_defense)
    return stun, body


def dice_label(power) -> str:
    """``power``'s dice as the book writes them: ``2d6+1``, ``1½d6``, ``3d6``,
    and a lone half die ``½d6`` (6E2 p.101), never ``0½d6``."""
    count = "" if power.damage_dice == 0 and power.half_die else str(power.damage_dice)
    whole = f"{count}{'½' if power.half_die else ''}d6"
    if power.plus_one:
        return whole + "+1"
    if power.minus_one:
        return whole + "-1"
    return whole


def trimmed_power(power, dcs_remove: int):
    """``power`` with ``dcs_remove`` Damage Classes gone, before any roll: the
    one trim Damage Negation (6E1 p.185), a DC penalty (6E2 p.49) and Reduced
    By Range (6E1 p.390) all go through.

    RULING R16 (controller, 2026-12-03): the trim works in Damage Classes
    through kirby-cost, as `reduced_penetration.packets_of` does. A Killing
    die is 3 DC, a half die 2, a +1 pip 1 (6E2 p.99 table): 2d6+1 is
    7 DC, minus 2 is 1 1/2d6 (5 DC), not the 1d6+1 a half-die-step count
    gave. A Normal die is one DC and its half die and pips are not DCs
    (6E2 p.101), so the trim takes whole dice and leaves them.
    """
    return _shifted_by_dcs(power, -dcs_remove)


def pushed_power(power, dcs_add: int):
    """``power`` with ``dcs_add`` Damage Classes added: a Push (6E2 p.135
    adds Active Points; 6E2 p.99: a DC is 5 of them). A Normal attack gains
    a die per DC; a Killing attack climbs its own ladder, 3 DC to the die,
    so 1d6 pushed one DC is 1d6+1, not 2d6."""
    if dcs_add < 0:
        raise ValueError(f"a Push adds Damage Classes; {dcs_add} is a trim")
    return _shifted_by_dcs(power, dcs_add)


def _shifted_by_dcs(power, delta: int):
    """``power`` moved ``delta`` Damage Classes, never below none: the one
    reading `trimmed_power` and `pushed_power` share (RULING R16)."""
    from dataclasses import replace

    from kirby_cost.engine.damage import KILLING, damage_classes, dice_for

    from kirby_combat.resolution.reduced_penetration import attack_dice

    if power.damage_type == KILLING:
        moved = dice_for(max(0, damage_classes(
            attack_dice(power, power.damage_dice), KILLING) + delta),
            KILLING)
        return replace(power, damage_dice=moved.full, half_die=moved.half,
                       plus_one=moved.plus_one, minus_one=moved.minus_one)
    return replace(power, damage_dice=max(0, power.damage_dice + delta))


def damage_taken(power, target, dice, template, *, distance_m,
                 aim=None, location=None,
                 blocked_by_cover: bool = False, surprise=None,
                 dc_modifier: int = 0,
                 damage_taken_factor: float = 1.0) -> DamageTaken:
    """The STUN and BODY one hit puts on ``target``. See the module."""
    audit_trail: list[str] = []
    # ------------------------------------------------------------------
    # 2. Defense (computed first so we can apply Damage Negation
    #    pre-damage-roll: 6E1 p.185 has Damage Negation come off the
    #    attack before his other defenses, and before the attacker rolls
    #    its effect.)
    # ------------------------------------------------------------------
    defense = compute_defense(target, power)
    audit_trail.extend(defense.audit)

    # ------------------------------------------------------------------
    # 3. Damage Negation: trim DCs from the attack BEFORE the roll.
    # ------------------------------------------------------------------
    effective_power = power
    effective_dice = dice
    # AND THE ATTACKER'S OWN DC PENALTY (6E2 p.48-49's -2 DCs from a
    # difficult climb, `climbing_state`), trimmed the same way. A DC
    # BONUS on this channel has no reader: raise rather than ignore it.
    if dc_modifier > 0:
        raise ValueError(
            f"AttackInput.dc_modifier {dc_modifier} is a bonus; "
            "only a DC penalty is read here")
    # AND THE RANGE (6E1 p.390, Reduced By Range): -2 DC per doubling of the
    # shooter's distance past 8m, off before the roll and before Reduced
    # Penetration splits what is left. A missing distance raises there.
    from kirby_combat.resolution.reduced_by_range import dc_loss_for

    range_dcs = dc_loss_for(power, distance_m)
    if defense.damage_negation > 0 or dc_modifier < 0 or range_dcs > 0:
        from dataclasses import replace as _replace
        dcs_remove = defense.damage_negation - int(dc_modifier) + range_dcs
        effective_power = trimmed_power(power, dcs_remove)
        new_full = effective_power.damage_dice
        # Also truncate the rolled dice — compute_damage reads
        # dice.damage, not power.damage_dice. Keep the leading dice the
        # trimmed attack rolls (its whole dice and half die, or both
        # Reduced Penetration packets of it, 6E1 p.390); rest are discarded.
        from kirby_combat.resolution.reduced_penetration import dice_to_roll

        n_keep = dice_to_roll(effective_power, new_full)
        effective_dice = _replace(
            dice, damage=list(dice.damage[:n_keep]),
        )
        audit_trail.append(
            f"Damage Negation / DC penalty / range ({range_dcs} DC) applied "
            f"pre-roll: -{dcs_remove} DC "
            f"({dice_label(power)} → {dice_label(effective_power)} "
            f"{power.damage_type})"
        )

    # ------------------------------------------------------------------
    # 4. Damage
    # ------------------------------------------------------------------
    damage = compute_damage(
        effective_power, effective_dice, template, hit_location=aim,
    )
    audit_trail.extend(damage.audit)

    # 6E2 p.52's doubling for a target Surprised OUT of combat: the STUN
    # is doubled before defenses, and with Hit Locations before the
    # location's STUN multiplier too. It is passed INTO each damage
    # function rather than applied to a result here, because the two
    # damage types put the subtraction in different places and only
    # they know where "before defenses" falls.
    surprise = surprise
    surprise_stun_x = surprise.stun_multiplier if surprise else 1

    stun_dealt, body_dealt = through_defenses(
        damage, effective_power.damage_type, defense, location=location,
        surprise_stun_x=surprise_stun_x)
    if location is not None:
        audit_trail.append(
            f"Hit Location {location.name}: STUNx {location.stun_x}, "
            f"N STUN x{location.normal_stun_x}, BODYx {location.body_x} "
            f"(6E2 p110-111) -> STUN {stun_dealt}, BODY {body_dealt}"
        )
    if len(damage.packets) > 1:
        audit_trail.append(
            f"Reduced Penetration (6E1 p.390): BODY packets {damage.packets} "
            f"each against defenses -> BODY {body_dealt}")

    if surprise_stun_x != 1:
        audit_trail.append(
            f"{surprise}: STUN doubled before defenses (6E2 p52)"
        )

    # THE SHOT WENT INTO THE COVER. Applied after the branches above
    # so the audit still shows what the attack would have done, and
    # before Penetrating, whose minimum is a minimum of damage TO THE
    # TARGET and there is none.
    if blocked_by_cover:
        stun_dealt = 0
        body_dealt = 0

    # AVAD/NND attacks do STUN only (6E1 p328) unless they bought Does BODY (+1).
    if (getattr(effective_power, "avad", False)
            and not getattr(effective_power, "avad_does_body", False)):
        if body_dealt:
            audit_trail.append(
                f"AVAD/NND does STUN only (no Does BODY adder): BODY {body_dealt}→0"
            )
        body_dealt = 0

    audit_trail.append(
        f"Damage after defenses: STUN={stun_dealt}, BODY={body_dealt}"
    )

    # ------------------------------------------------------------------
    # 6. Damage Reduction: % cut applied AFTER subtractive defenses
    #    (6E1 p.185: after Damage Negation the effect is rolled as usual,
    #    then his ordinary defenses, Damage Reduction and the rest apply.)
    # ------------------------------------------------------------------
    if defense.damage_reduction_pct > 0:
        mult = (100 - defense.damage_reduction_pct) / 100.0
        stun_after_dr = int(stun_dealt * mult)
        body_after_dr = int(body_dealt * mult)
        audit_trail.append(
            f"Damage Reduction {defense.damage_reduction_pct}%: "
            f"STUN {stun_dealt}→{stun_after_dr}, "
            f"BODY {body_dealt}→{body_after_dr}"
        )
        stun_dealt = stun_after_dr
        body_dealt = body_after_dr

    # PENETRATING (6E1 p.344): a minimum for the roll made --- STUN on a
    # Normal attack, BODY on a Killing one --- replacing a smaller result
    # and never adding to a larger. AFTER Damage Reduction, which leaves a
    # Penetrating attack's minimum alone (6E1 p.188; Damage Negation's lost dice already lowered the
    # roll, p.186). Not through the cover: the shot never touched him.
    from kirby_combat.resolution.penetrating import penetrating_minimum

    minimum = penetrating_minimum(effective_power, target, effective_dice.damage)
    if not blocked_by_cover and (minimum.stun > stun_dealt or minimum.body > body_dealt):
        audit_trail.append(
            f"Penetrating minimum (6E1 p344): STUN {stun_dealt}->"
            f"{max(stun_dealt, minimum.stun)}, BODY {body_dealt}->"
            f"{max(body_dealt, minimum.body)}")
        stun_dealt = max(stun_dealt, minimum.stun)
        body_dealt = max(body_dealt, minimum.body)

    # A SAVE THAT HALVES THE DAMAGE TAKEN (6E2 p.85, the Thrown
    # character's Breakfall). After defenses and Damage Reduction,
    # because that is what "taken" means.
    factor = damage_taken_factor
    if factor not in (1.0, 0.5):
        raise ValueError(
            f"damage_taken_factor must be 1.0 or 0.5 (6E2 p.85 halves), "
            f"got {factor!r}")
    if factor == 0.5:
        audit_trail.append(
            f"Damage taken halved (6E2 p85): STUN {stun_dealt}→"
            f"{stun_dealt // 2}, BODY {body_dealt}→{body_dealt // 2}")
        stun_dealt //= 2
        body_dealt //= 2

    # BODY THAT GOT THROUGH COSTS STUN (6E2 p.105), whatever the
    # defenses did to the STUN: a killing attack against a man with no
    # resistant defense took his BODY and left his STUN untouched.
    floored = stun_for_body_taken(stun_dealt, body_dealt)
    if floored != stun_dealt:
        audit_trail.append(
            f"1 STUN per BODY taken (6E2 p105): STUN {stun_dealt}→{floored}"
        )
        stun_dealt = floored

    audit_trail.append(
        f"Damage applied: STUN dealt={stun_dealt}, BODY dealt={body_dealt}"
    )
    return DamageTaken(stun=stun_dealt, body=body_dealt, damage=damage,
                       defense=defense, power=effective_power,
                       dice=effective_dice, audit=tuple(audit_trail))
