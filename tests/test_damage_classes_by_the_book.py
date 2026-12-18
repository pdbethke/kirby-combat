"""Everything that adds or removes Damage Classes does it at what one is worth
to the attack's Advantages (6E2 p.97-101): STR, a Haymaker, a maneuver with a
weapon, Damage Negation, a DC penalty, Spread. A Push does not: its Advantages
come free (6E2 p.133). With the Hand-To-Hand Attack (6E1 p.231), No STR Bonus
and the STUN Multiplier Advantages (6E1 p.242)."""
from __future__ import annotations

from dataclasses import replace

import pytest
from kirby_dice import RandomRoller

import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
from fixtures.terms import POINTS_LAST_SIDE_STANDING_AUTO, terms_stated
from kirby_cost.engine.damage import Doubling
from kirby_combat.enumeration import dice_label
from kirby_combat.hero_view import HeroCombatant
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.loop.run import _situation_for
from kirby_combat.models import DefenseItem, DiceValues
from kirby_combat.resolution.damage_taken import damage_taken, pushed_power, trimmed_power
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.side import Side
from kirby_combat.synthetic import synthetic_combatant
from kirby_combat.template import CombatTemplate

TEMPLATE = CombatTemplate.default_6e_superheroic()
_CHARS = [{"xmlid": x, "levels": 0} for x in (
    "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED", "REC", "OCV", "DCV")]


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _mod(xmlid, cost, levels=1, **kw):
    return {"xmlid": xmlid, "base_cost": cost, "levels": levels, **kw}


#: Bought by the level, so nothing in the base cost.
AP = _mod("ARMORPIERCING", 0.0)
PEN = _mod("PENETRATING", 0.0)
STUN_UP = _mod("INCREASEDSTUNMULTIPLIER", 0.0)
STUN_DOWN = _mod("DECREASEDSTUNMULTIPLIER", 0.0)
FOCUS = {"xmlid": "FOCUS", "option_id": "OAF", "base_cost": -1.0}


def _power(xmlid, dice, *mods, **kw):
    return {"id": "880100", "xmlid": xmlid, "name": "It", "levels": dice,
            "modifiers": list(mods), **kw}


def _man(power, *, strength=10, maneuvers=()):
    from kirby_cost.io.build_json import build_from_json

    arts = list(maneuvers)
    if arts:
        arts.append({"id": "880190", "xmlid": "WEAPON_ELEMENT", "base_cost": 1.0})
    hero = build_from_json({
        "name": "m", "template": "Main6E", "base_points": 400, "disad_points": 75,
        "experience": 0,
        "characteristics": [{"xmlid": "STR", "levels": strength - 10}] + _CHARS,
        "powers": [power], "martial_arts": arts, "skills": [], "perks": [],
        "talents": [], "disadvantages": []})
    return replace(HeroCombatant.from_build(hero, id="m"), side=Side.named("a"))


def _it(power, **kw):
    return next(a for a in _man(power, **kw).attacks if a.name == "It")


def _foe(**kw):
    return synthetic_combatant(id="foe", name="Foe", spd=2, dex=5, side=Side.named("b"), **kw)


def _fight(man, foe=None):
    return terms_stated(CombatSession.create(
        id="s", combatants=[man, foe or _foe()], scene=None, template=TEMPLATE,
        dice_roller=RandomRoller(seed=1)).start(), POINTS_LAST_SIDE_STANDING_AUTO)


def _offer(session, kind):
    return next(a for a in _situation_for(session, "m").menu
                if a.kind == kind and a.target_id == "foe"
                and ("It" in (a.power_name or "") or a._wielded is not None))


class _Low(RandomRoller):
    def roll_dice(self, n, sides):
        return [1] * n


def _resolve(session, offer):
    out = resolve_chosen(session, session.combatants["m"], offer, template=TEMPLATE,
                         roller=_Low(seed=1))
    return next(e.result_payload for e in out.events if e.kind == "ActionResolved"
                and (e.result_payload or {}).get("dice_rolled"))


# -- STR (6E2 p.99-100; 6E1 p.242) -------------------------------------------

@pytest.mark.parametrize("mods, strength, dice", [
    ((), 10, "1½d6K"), ((AP,), 10, "1½d6K"), ((PEN,), 10, "1d6+1K"),
    ((PEN,), 4, "1d6K"), ((AP,), 60, "2d6K"),
    ((_mod("REDUCEDEND", 0.5, 0, option_id="ZERO"),), 10, "1½d6K"),
])
def test_str_adds_at_what_a_dc_is_worth_to_the_weapon(mods, strength, dice):
    assert dice_label(_it(_power("HKA", 1, *mods), strength=strength)) == dice


def test_no_str_bonus_takes_no_str():
    attack = _it(_power("HKA", 1, _mod("NOSTRBONUS", -0.5, 0)), strength=30)
    assert dice_label(attack) == "1d6K" and not attack.uses_str


# -- A Hand-To-Hand Attack (6E1 p.231; 6E2 p.99) -----------------------------

@pytest.mark.parametrize("dice, mods, strength, label", [
    (2, (), 40, "10d6"), (2, (), 13, "4½d6"), (4, (AP,), 20, "7d6"),
])
def test_an_ha_adds_to_all_his_str_damage(dice, mods, strength, label):
    attack = _it(_power("HANDTOHANDATTACK", dice, *mods), strength=strength)
    assert dice_label(attack).rstrip("N") == label


def test_no_ha_without_half_a_die_of_str():
    assert all(a.name != "It" for a in _man(_power("HANDTOHANDATTACK", 4), strength=2).attacks)


def test_an_ha_weapon_with_a_str_minimum_still_stops_at_double():
    """6E2 p.199."""
    club = _power("HANDTOHANDATTACK", 2, FOCUS,
                  {"xmlid": "STRMINIMUM", "option_id": "9-13", "option_alias": "10"})
    assert dice_label(_it(club, strength=40)).rstrip("N") == "4d6"


# -- Haymaker (6E2 p.68, p.99) -----------------------------------------------

@pytest.mark.parametrize("power, dice", [
    (_power("RKA", 2), "3d6+1K"), (_power("RKA", 2, AP), "3d6K"),
    (_power("RKA", 2, PEN), "3d6K"), (_power("RKA", 2, STUN_UP), "3d6K"),
    (_power("ENERGYBLAST", 8, AP, input="ED"), "11d6"),
])
def test_a_haymaker_of_any_attack(power, dice):
    from kirby_combat.actions.haymaker import with_bonus

    session = _fight(_man(power))
    offer = _offer(session, "haymaker")
    assert f"+4 DC ({dice}" in offer.summary
    assert dice_label(with_bonus(offer._attack_view, doubling=Doubling.STRENGTH)).startswith(dice)


# -- A maneuver made with a weapon (6E2 p.99) --------------------------------

@pytest.mark.parametrize("mods, dice", [((), "2d6+1"), ((PEN,), "2d6-1"), ((AP,), "2d6")])
def test_a_martial_strike_with_an_advantaged_sword(mods, dice):
    """1d6, STR 10's two DCs and the Strike's two, down one column."""
    from tests.loop.test_maneuvers_with_weapons import _strike

    session = _fight(_man(_power("HKA", 1, FOCUS, *mods), maneuvers=[_strike(True)]))
    offer = next(a for a in _situation_for(session, "m").menu
                 if a.kind == "maneuver" and a._wielded is not None)
    assert f"HKA {dice} with his It" in offer.summary
    assert len(_resolve(session, offer)["dice_rolled"]["damage"]) == 2


# -- Damage Classes taken off (6E1 p.183-184, p.388) -------------------------

@pytest.mark.parametrize("mods, dcs, dice", [
    ((), 6, "4d6"), ((AP,), 2, "9d6"), ((PEN,), 4, "7d6"), ((PEN,), 1, "9d6"),
])
def test_damage_negation_takes_dcs_at_the_attacks_own_rate(mods, dcs, dice):
    blast = _it(_power("ENERGYBLAST", 10, *mods, input="ED"))
    assert dice_label(trimmed_power(blast, dcs)).startswith(dice)
    foe = _foe(ed=0, pd=0, defenses=[DefenseItem(
        name="Negation", damage_negation=dcs, damage_class="energy", dr_resistant=True,
        on_sheet=False)])
    got = damage_taken(blast, foe, DiceValues(damage=[2] * 10), TEMPLATE, distance_m=1.0)
    assert dice_label(got.power).startswith(dice)


def test_an_attack_that_states_an_advantage_must_state_its_worth():
    blast = replace(_it(_power("ENERGYBLAST", 10, AP, input="ED")), dc_advantage=None)
    with pytest.raises(ValueError, match="dc_advantage"):
        trimmed_power(blast, 1)
    assert trimmed_power(replace(blast, armor_piercing=0), 1).damage_dice == 9


# -- Push (6E2 p.133) and Spread (6E2 p.49-50) -------------------------------

def test_a_push_gets_its_advantages_free():
    """The book's Armor Piercing Blast, 8d6 pushed 10 points, is 10d6."""
    blast = _it(_power("ENERGYBLAST", 8, AP, input="ED"))
    assert pushed_power(blast, 2).damage_dice == 10


@pytest.mark.parametrize("power, dice, rolled", [
    (_power("ENERGYBLAST", 10, input="ED"), "8d6", 8),
    (_power("ENERGYBLAST", 10, PEN, input="ED"), "8½d6", 9),
    (_power("RKA", 3), "2d6+1", 2),
])
def test_a_spread_sells_damage_classes(power, dice, rolled):
    session = _fight(_man(power))
    offer = _offer(session, "spread")
    assert f"→ {dice}" in offer.summary and "+2 OCV" in offer.summary
    assert len(_resolve(session, offer)["dice_rolled"]["damage"]) == rolled


def test_an_area_attack_is_not_spread():
    """6E2 p.50."""
    aoe = _mod("AOE", 0.25, 8, option_id="RADIUS")
    session = _fight(_man(_power("ENERGYBLAST", 10, aoe, input="ED")))
    assert not [a for a in _situation_for(session, "m").menu if a.kind == "spread"]


# -- The STUN Multiplier (6E1 p.242) -----------------------------------------

@pytest.mark.parametrize("mods, stun", [
    ((), 12), ((STUN_UP,), 18), ((_mod("INCREASEDSTUNMULTIPLIER", 0.0, 2),), 24),
    ((STUN_DOWN,), 6), ((_mod("DECREASEDSTUNMULTIPLIER", 0.0, 2),), 6),
])
def test_the_multiplier_bought_changes_the_one_rolled(mods, stun):
    """6 BODY on a multiplier roll of 2; never under x1."""
    gun = _it(_power("RKA", 2, *mods))
    got = damage_taken(gun, _foe(pd=0, ed=0), DiceValues(damage=[3, 3], stun_multiplier=[3]),
                       TEMPLATE, distance_m=1.0)
    assert (got.body, got.stun) == (6, stun)


def test_it_changes_a_fixed_multiplier_too():
    gun = _it(_power("RKA", 2, STUN_UP))
    got = damage_taken(gun, _foe(pd=0, ed=0), DiceValues(damage=[3, 3]),
                       replace(TEMPLATE, killing_stun_mult_fixed=2), distance_m=1.0)
    assert got.stun == 18


@pytest.mark.parametrize("mods, stun", [((), 18), ((STUN_UP,), 24), ((STUN_DOWN,), 12)])
def test_with_hit_locations_it_changes_the_locations(mods, stun):
    """The Chest is STUNx 3 (6E2 p.109)."""
    from kirby_combat.resolution.hit_location import effect_for

    gun = _it(_power("RKA", 2, *mods))
    got = damage_taken(gun, _foe(pd=0, ed=0), DiceValues(damage=[3, 3], stun_multiplier=[3]),
                       TEMPLATE, distance_m=1.0, location=effect_for("Chest", template=TEMPLATE))
    assert got.stun == stun


# -- An Explosion with other Advantages (6E1 p.323) --------------------------

@pytest.mark.parametrize("mods, distance, kept", [
    ((), 5.0, [1, 2, 3, 3, 4, 5]),          # the book's Blast: the two sixes go
    ((PEN,), 5.0, [1, 2, 3, 3, 4, 5, 6]),   # 8d6 is row 12: two rows up, 6½d6
])
def test_an_explosion_loses_dcs_not_dice(mods, distance, kept):
    from kirby_combat.actions.area_attack import explosion_at

    aoe = _mod("AOE", 0.5, 18, option_id="RADIUS", adders=[{"xmlid": "EXPLOSION"}])
    blast = _it(_power("ENERGYBLAST", 8, aoe, *mods, input="ED"))
    assert blast.area.explosion
    dice, power = explosion_at(DiceValues(damage=[1, 2, 3, 3, 4, 5, 6, 6]), blast,
                               blast.area, distance)
    assert dice.damage == kept and power.damage_dice + power.half_die == len(kept)


# -- Mental Blast (6E2 p.97; 6E1 p.183, p.247) -------------------------------

def test_mental_damage_negation_and_reduction_meet_a_mental_blast():
    """10 points a die: 1 DC is ½d6, so 2 DCs off 4d6 leave 3d6."""
    from kirby_combat.mental.mental_blast import resolve_mental_blast

    blast = _it(_power("EGOATTACK", 4))
    foe = _foe(md=2, defenses=[
        DefenseItem(name="Shell", damage_negation=2, damage_class="mental",
                    dr_resistant=True, on_sheet=False),
        DefenseItem(name="Half", damage_reduction_pct=50, damage_class="mental",
                    dr_resistant=True, on_sheet=False)])
    mentalist = _man(_power("EGOATTACK", 4))
    got = resolve_mental_blast(mentalist, foe, blast, [4, 4, 4, 4],
                               template=TEMPLATE)
    assert (got.raw_stun, got.stun_dealt) == (12, 5)


# -- A Drain of its dice (6E1 p.195) -----------------------------------------

@pytest.mark.parametrize("power, strength, change, dice", [
    (_power("HKA", 2), 60, -1, "2d6K"),             # 1d6, which his STR can double
    (_power("HKA", 1), 60, 1, "4d6K"),              # an Aid: 2d6, doubled
    (_power("HKA", 3, PEN), 10, -1, "2d6+1K"),
    (_power("HANDTOHANDATTACK", 4), 40, -1, "11d6"),
    (_power("RKA", 3), 60, -1, "2d6K"),
])
def test_his_str_goes_on_what_the_drain_left(power, strength, change, dice):
    man = _man(power, strength=strength)
    own = str(next(a for a in man.attacks if a.name == "It").source_id)
    man = replace(man, state=replace(man.state, adjusted_dice={own: change}))
    attack = next(a for a in man.attacks if a.name == "It")
    assert dice_label(attack).startswith(dice)
