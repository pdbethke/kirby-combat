"""Every point of defense is counted once (6E1 p.277, 6E1 p.17).

A built character's defense Powers (Resistant Protection, and Mental, Power
and Flash Defense) are on his stat block: `combat_stats` composes them with
his natural PD/ED (`hero_view.compose_defences`), and that sheet is what
`compute_defense` totals. `defense_view` also lists each one as a
`DefenseItem`, for what the sheet cannot say (Hardened, Impenetrable). Until
0.43.0 `compute_defense` added those items' points on top of the sheet that
already held them: the total survived only because a Resistant Protection
item carries no non-resistant PD, but the resistant half was doubled and
then clamped to the total, so natural PD stopped Killing BODY; and Mental
Defense bought as a Power counted twice in full.

6E1 p.277: Resistant Protection gives resistant defense on top of the
character's PD and ED, split as he declares when he buys it. 6E1 p.17:
Normal defenses do not stop the BODY of Killing Damage; resistant ones do
(6E2 p.103-104).

Hand-built purchases only; no book items.
"""
from __future__ import annotations

from dataclasses import replace

import pytest

from kirby_combat.models import AttackPower, DiceValues
from kirby_combat.resolution.damage_taken import damage_taken
from kirby_combat.resolution.defense import compute_defense
from tests.templates import PLAIN

_CHARS = ("STR", "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED",
          "REC", "OCV", "DCV")


def _built(powers, equipment=()):
    """A Heroic man of base characteristics (natural PD 2, ED 2) with only
    ``powers`` and ``equipment``."""
    from kirby_cost.io.build_json import build_from_json

    from kirby_combat.hero_view import HeroCombatant
    from tests.corpus import require_template

    require_template()
    hero = build_from_json({
        "name": "t", "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0,
        "characteristics": [{"xmlid": x, "levels": 0} for x in _CHARS],
        "powers": list(powers), "skills": [], "perks": [], "talents": [],
        "martial_arts": [], "disadvantages": [], "equipment": list(equipment),
    })
    return HeroCombatant.from_build(hero, id="t")


def _rp(id_, name, *, pd, ed=0, modifiers=()):
    return {"id": id_, "xmlid": "FORCEFIELD", "name": name, "levels": pd + ed,
            "pd_levels": pd, "ed_levels": ed, "modifiers": list(modifiers)}


def _attack(*, killing=True, defense="pd", ap=0, dice=4) -> AttackPower:
    return AttackPower(
        xmlid="HKA" if killing else "HA", name="Claws", damage_dice=dice,
        half_die=False, plus_one=False,
        damage_type="mental" if defense == "mental" else (
            "killing" if killing else "normal"),
        defense_type=defense, range_m=0.0, uses_str=False, str_min=0,
        armor_piercing=ap, penetrating=0, increased_stun_mult=0,
        source_id="claws", is_ranged=False, reduced_penetration=False,
        reduced_by_range=False, weapon_reach_m=0.0)


def test_two_resistant_protections_and_natural_pd():
    """Natural PD 2, Resistant Protection 10 PD as a Power and 8 PD worn:
    20 PD, 18 of it resistant (it read 20 and 20)."""
    man = _built([_rp("990301", "Hide", pd=10)],
                 equipment=[_rp("990302", "Suit", pd=8)])
    d = compute_defense(man, _attack())
    assert (d.total_defense, d.resistant_defense) == (20, 18)
    assert d.non_resistant_defense == 2


def test_killing_body_is_stopped_by_resistant_defense_only():
    """4d6 Killing, 14 BODY, against natural PD 2 and Resistant Protection
    6 PD: 6 stops, 8 gets through (it was 6, natural PD counted)."""
    man = _built([_rp("990303", "Hide", pd=6)])
    dice = DiceValues(damage=[2, 3, 4, 5], stun_multiplier=[5])
    template = replace(PLAIN, killing_stun_mult_base=1,
                       killing_stun_mult_fixed=None)
    taken = damage_taken(_attack(), man, dice, template, distance_m=None)
    assert taken.damage.body == 14
    assert taken.body == 14 - 6


def test_natural_pd_alone_stops_no_killing_body():
    """No resistant defense at all: the whole 14 BODY gets through."""
    man = _built([])
    dice = DiceValues(damage=[2, 3, 4, 5], stun_multiplier=[5])
    template = replace(PLAIN, killing_stun_mult_base=1,
                       killing_stun_mult_fixed=None)
    taken = damage_taken(_attack(), man, dice, template, distance_m=None)
    assert compute_defense(man, _attack()).resistant_defense == 0
    assert taken.body == 14


def test_resistant_protection_split_as_bought():
    """The item and the sheet read the one split the build declares
    (6E1 p.277): 6 PD and 4 ED, not half and half."""
    man = _built([_rp("990304", "Hide", pd=6, ed=4)])
    (item,) = man.defense_view()
    assert (item.rpd, item.red) == (6, 4)
    assert compute_defense(man, _attack(defense="ed")).resistant_defense == 4
    assert compute_defense(man, _attack()).resistant_defense == 6


@pytest.mark.parametrize("xmlid,defense", [
    ("MENTALDEFENSE", "mental"), ("POWERDEFENSE", "power"),
    ("FLASHDEFENSE", "flash"),
])
def test_a_defense_power_counts_once(xmlid, defense):
    """5 points of Mental, Power or Flash Defense bought as a Power is 5
    (it read 10)."""
    power = {"id": "990305", "xmlid": xmlid, "name": "Ward", "levels": 5}
    if xmlid == "FLASHDEFENSE":
        power["option_id"] = "SIGHTGROUP"
    man = _built([power])
    assert compute_defense(man, _attack(defense=defense)).total_defense == 5


def test_hardened_resistant_protection_still_resists_armor_piercing():
    """6E1 p.149: AP halves only what is not Hardened. Natural PD 2 halves
    to 1; Hardened Resistant Protection 6 PD stays 6."""
    man = _built([_rp("990306", "Shell", pd=6,
                      modifiers=[{"xmlid": "HARDENED"}])])
    d = compute_defense(man, _attack(ap=1))
    assert (d.total_defense, d.resistant_defense) == (7, 6)


def test_a_recorded_defense_states_whether_it_is_on_the_sheet():
    """`on_sheet` goes over the wire; an item recorded before 0.43.0, which
    lacks it, is refused like any other pre-0.43.0 record."""
    from kirby_combat.models import DefenseItem
    from kirby_combat.serialization.from_dict import FightPredates043, from_dict
    from kirby_combat.serialization.to_dict import to_dict

    item = DefenseItem(name="Hide", pd=6, rpd=6, on_sheet=True)
    assert from_dict(to_dict(item)) == item
    old = {k: v for k, v in to_dict(item).items() if k != "on_sheet"}
    with pytest.raises(FightPredates043, match="Hide"):
        from_dict(old)
