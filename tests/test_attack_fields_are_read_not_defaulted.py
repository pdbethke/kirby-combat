"""An attack's own fields are read, never defaulted (batch B item 2).

Each reader below asked for a field with a fallback (`getattr(..., default)`
or a `range_m > 0` stand-in) though the field is required on `AttackPower`
(`is_ranged`, `damage_type`, `half_die`) or is the rule's own (a man's Reach,
6E2 p.54). A fallback that is never taken hides nothing; one that is taken
answers for a field the caller forgot. Melee or ranged is `is_ranged`, the
one field `actions.reach.attack_reach_m` asks (6E2 p.34, p.54): a Line Of
Sight attack (6E1 p.130, range -1, no metres) is ranged, and a reader that
asked `range_m > 0` called it melee.
"""
from __future__ import annotations

from dataclasses import replace

import pytest

from kirby_combat.models import AttackPower, BASE_REACH_M


def _ap(*, is_ranged: bool, range_m: float) -> AttackPower:
    return AttackPower(
        xmlid="ENERGYBLAST", name="Beam", damage_dice=6, half_die=False,
        plus_one=False, damage_type="normal", defense_type="ed",
        range_m=range_m, uses_str=False, str_min=0, armor_piercing=0,
        penetrating=0, increased_stun_mult=0, is_ranged=is_ranged,
        reduced_penetration=False, reduced_by_range=False, weapon_reach_m=0.0, line_of_sight=False)


def test_a_ranged_attack_with_no_metres_is_ranged_to_the_construct_offers():
    """`ranged_damaging_attacks` (the construct and Rapid Fire offers'
    filter) asks `is_ranged`, not `range_m > 0`."""
    from kirby_combat.enumeration import ranged_damaging_attacks

    los = _ap(is_ranged=True, range_m=0.0)
    fist = _ap(is_ranged=False, range_m=0.0)
    assert ranged_damaging_attacks([los, fist]) == [los]


def test_build_attack_power_needs_the_wielders_str():
    """`_build_attack_power`'s STR had a default of 0: a caller that forgot
    it got a STR-using attack with none of his STR added (6E2 p.100: STR
    adds to the damage of an attack that uses it). It is required, by
    keyword."""
    import inspect

    from kirby_combat.hero_view import _build_attack_power

    p = inspect.signature(_build_attack_power).parameters["str_for_augmentation"]
    assert p.default is inspect.Parameter.empty
    assert p.kind is inspect.Parameter.KEYWORD_ONLY


def test_a_stat_block_states_its_reach():
    """A stat block (no build, so no Stretching) reaches the 6E2 p.54 base,
    the same figure its own Strike carries; the menu read it through a
    `getattr(..., 1.0)`."""
    from kirby_combat.models import StatBlockCombatant

    man = StatBlockCombatant(
        id="mook", name="Mook", ocv=6, dcv=6, omcv=3, dmcv=3,
        spd=3, dex=15, ego=10, str_=15, con=15, pre=10, rec=5,
        pd=5, ed=5, rpd=0, red=0, md=0, power_defense=0, flash_defense=0,
        max_stun=40, max_body=15, max_end=30,
        current_stun=40, current_body=15, current_end=30)
    assert man.combat_stats().reach_m == BASE_REACH_M
    assert man.str_strike_view().reach_m == man.combat_stats().reach_m


def test_odds_reads_the_power_it_is_given():
    """`odds.is_mental` asks the power's own fields: an object that is not
    an attack is refused, not priced as a physical one."""
    from kirby_combat.odds import is_mental

    assert is_mental(replace(_ap(is_ranged=True, range_m=10.0),
                             damage_type="mental", defense_type="mental"))
    with pytest.raises(AttributeError):
        is_mental(object())
