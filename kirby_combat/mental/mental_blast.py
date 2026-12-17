"""Mental Blast — damage vs Mental Defense, no BODY/KB.

6E1 p.247: a Mental Blast does STUN only, does nothing to lifeless objects, and
does no Knockback. STUN is reduced by the target's Mental Defense (MD). No BODY
damage. No knockback. Stunning rules apply normally (STUN dealt > CON ->
Stunned).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from kirby_combat.models import AttackPower, StatBlockCombatant
from kirby_combat.template import CombatTemplate


@dataclass
class MentalBlastResult:
    target_id: str
    raw_stun: int                # rolled total before MD
    stun_dealt: int              # past his Mental Defense and the rest
    body_dealt: int              # 0 unless it Does BODY
    knockback_m: float           # always 0.0
    target_stunned: bool
    target_ko: bool              # current_stun went to 0 or below
    audit: list[str] = field(default_factory=list)


def resolve_mental_blast(
    attacker: StatBlockCombatant,
    target: StatBlockCombatant,
    power: AttackPower,
    damage_dice_values: list[int],
    *,
    template: CombatTemplate,
) -> MentalBlastResult:
    """Through the damage step every attack goes through (`damage_taken`), so
    Mental Damage Negation takes its dice (6E1 p.183-184: ½d6 for a DC, 6E2
    p.97), and Armor Piercing, Damage Reduction and Penetrating count."""
    from kirby_combat.models import DiceValues
    from kirby_combat.resolution.damage_taken import damage_taken

    if not attacker.is_mentalist:
        raise ValueError(
            f"Combatant {attacker.id} is not marked as mentalist; cannot use Mental Blast"
        )
    taken = damage_taken(power, target, DiceValues(damage=list(damage_dice_values)),
                         template, distance_m=None)
    raw_stun, stun_dealt, body_dealt = taken.damage.stun, taken.stun, taken.body

    new_current_stun = target.current_stun - stun_dealt
    # Raw int in hand: this is the PROJECTED post-damage STUN, not yet
    # written back onto `target.state`, so there is no participant object
    # to read `.is_ko` from here. The rule itself is defined once, on
    # kirby_combat.participant.Stunnable.is_ko.
    target_ko = new_current_stun <= 0
    target_stunned = stun_dealt > target.con

    audit = [
        *taken.audit,
        f"Mental Blast: raw_stun={raw_stun}, {stun_dealt} STUN through Mental Defense",
        "KB=0 (a mental attack does no Knockback, 6E1 p247)",
        f"Stunned={target_stunned} (STUN > CON {target.con}); KO={target_ko}",
    ]
    return MentalBlastResult(
        target_id=target.id, raw_stun=raw_stun,
        stun_dealt=stun_dealt, body_dealt=body_dealt, knockback_m=0.0,
        target_stunned=target_stunned, target_ko=target_ko,
        audit=audit,
    )
