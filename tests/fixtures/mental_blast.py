"""A Mental Blast, written by hand as `hero_view` writes one off a build."""
from __future__ import annotations

from kirby_combat.models import AttackPower


def mental_blast(dice: int) -> AttackPower:
    return AttackPower(
        xmlid="EGOATTACK", name="Mind Blast", damage_dice=dice, half_die=False,
        plus_one=False, damage_type="mental", defense_type="mental",
        # 10 points a die, so ½d6 a Damage Class: the +1 column (6E2 p.97).
        dc_advantage=1.0,
        range_m=0.0, is_ranged=True, line_of_sight=True, weapon_reach_m=0.0,
        uses_str=False, str_min=0, armor_piercing=0, penetrating=0,
        increased_stun_mult=0, reduced_penetration=False, reduced_by_range=False)
