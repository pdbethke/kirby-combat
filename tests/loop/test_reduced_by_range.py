"""Reduced By Range: the damage thins with distance (6E1 p.388).

6E1 p.388: a power bought with Reduced By Range (-1/4) does full damage out to
8m, then loses 2 DC for every doubling of the range beyond that (9-16m -2,
17-32m -4, 33-64m -6). It is the power's own construction, so it applies in
any fight. It comes off before the dice are rolled, the way Damage
Negation's does (6E1 p.183), and before Reduced Penetration splits what is
left (6E1 p.388): the book's shotgun.

RULING (controller, 2026-12-03), on 6E1 p.388 and p.319: an Area's victim
is at his own distance FROM THE SHOOTER, not from the area's centre (the
Explosion falloff, `explosion_dice_lost`, is the separate rule measured from
the centre).

Hand-built purchases only; no book items.
"""
from __future__ import annotations

from dataclasses import replace

import pytest
from shaped import (
    TEMPLATE, Dice, Picks, armed, encounter_on, payloads, scene_with,
    shaped_blast,
)

from kirby_combat.enumeration import LegalAction
from kirby_combat.loop import run_guarded_phase
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.models import DiceValues
from kirby_combat.power_modifiers import AreaShape, AreaSpec, AreaTargeting
from kirby_combat.resolution.damage_taken import damage_taken
from kirby_combat.resolution.reduced_by_range import reduced_by_range_dc_loss
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side
from tests.guards import OUT_OF_REACH

VILLAINS, HEROES = Side.named("villains"), Side.named("heroes")


def _gun(dice: int, *, rbr: bool = True, split: bool = False, name="gun"):
    return replace(shaped_blast(name, dice), reduced_by_range=rbr,
                   reduced_penetration=split)


def test_dc_loss_by_band():
    """6E1 p.388: nothing to 8m, then 2 DC per doubling."""
    assert [reduced_by_range_dc_loss(d) for d in (0, 1, 8, 9, 16, 17, 32, 33, 64)
            ] == [0, 0, 0, 2, 2, 4, 4, 6, 6]
    assert reduced_by_range_dc_loss(65) == 8


def test_no_distance_on_a_reduced_by_range_power_raises():
    """No default: a missing distance is a missing decision (6E1 p.388 needs
    the range). A power without it does not ask."""
    from fixtures.synthetic_hero import synthetic_combatant

    target = synthetic_combatant(id="t", name="t", pd=4, ed=4, max_stun=40,
                                 max_body=12)
    dice = DiceValues(damage=[3] * 6)
    with pytest.raises(ValueError, match="Reduced By Range.*distance"):
        damage_taken(_gun(6), target, dice, TEMPLATE, distance_m=None)
    assert damage_taken(_gun(6, rbr=False), target, dice, TEMPLATE,
                        distance_m=None).stun == 18 - 4


def test_the_loss_comes_off_before_the_roll_and_before_the_split():
    """8d6 Normal at 12m loses 2 DC (6E1 p.388): 6d6 rolled, STUN 18 where
    8d6 is 24. With Reduced Penetration too, the 6 DC left split 3 + 3 (the
    shotgun): two packets, the STUN still from the whole roll."""
    from fixtures.synthetic_hero import synthetic_combatant
    from kirby_combat.resolution.reduced_penetration import dice_to_roll

    target = synthetic_combatant(id="t", name="t", pd=4, ed=4, max_stun=60,
                                 max_body=20)
    dice = DiceValues(damage=[3] * 8)
    near = damage_taken(_gun(8), target, dice, TEMPLATE, distance_m=8.0)
    far = damage_taken(_gun(8), target, dice, TEMPLATE, distance_m=12.0)
    assert (near.damage.stun, far.damage.stun) == (24, 18)
    assert far.power.damage_dice == 6
    shotgun = damage_taken(_gun(8, split=True), target, dice, TEMPLATE,
                           distance_m=12.0)
    assert len(shotgun.damage.packets) == 2 and shotgun.damage.stun == 18
    assert dice_to_roll(shotgun.power, shotgun.power.damage_dice) == 6


def test_it_thins_alongside_damage_negation():
    """Both are DCs off before the roll: they add (6E1 p.183, p.388)."""
    from fixtures.synthetic_hero import synthetic_combatant

    from kirby_combat.models import DefenseItem

    dn = DefenseItem(name="Negate Energy", damage_negation=1,
                     damage_class="energy", dr_resistant=True, on_sheet=False)
    target = synthetic_combatant(id="t", name="t", pd=4, ed=4, max_stun=60,
                                 max_body=20, defenses=[dn])
    far = damage_taken(_gun(8), target, DiceValues(damage=[3] * 8), TEMPLATE,
                       distance_m=12.0)
    assert far.power.damage_dice == 5


# ---- an Area: each victim at his own range from the SHOOTER -----------------

POSITIONS = {"a": (0, 0, 0), "e": (5, 0, 0), "c": (14, 0, 0), "b": (20, 0, 0),
             "d": (34, 0, 0)}


def _area():
    return AreaSpec(shape=AreaShape.RADIUS, size_m=16.0,
                    targeting=AreaTargeting.STANDARD, explosion=False,
                    personal_immunity=False, width_m=2.0, height_m=2.0,
                    thin_cone=False, unbuilt=())


def test_shot_two_victims_two_ranges():
    """One 8d6 blast aimed at b, 20m out. Each man takes it thinned by HIS
    distance from the shooter (5m: 0, 14m: -2, 20m: -4, 34m: -6), not by his
    distance from b, the centre (15, 6, 0, 14). Every die shows 3; ED 4."""
    power = replace(_gun(8, name="a-storm"), area=_area())
    people = [armed("a", power, side=VILLAINS, dex=30)] + [
        armed(who, None, side=HEROES) for who in "ecbd"]
    enc = encounter_on(scene_with(POSITIONS), *people)
    s = enc.sessions[0]
    offer = LegalAction(action_id="attack:b:a-storm", kind="attack",
                        target_id="b", power_xmlid=power.xmlid,
                        power_name=power.name, summary="", _attack_view=power)
    resolved = resolve_chosen(s, s.combatants["a"], offer, template=TEMPLATE,
                              roller=Dice(face=3))
    after = resolved.session
    taken = {who: 40 - after.combatants[who].state.current_stun for who in "ecbd"}
    assert taken == {"e": 24 - 4, "c": 18 - 4, "b": 12 - 4, "d": 6 - 4}
    assert divergence(after) == []


def test_an_area_victim_with_no_position_raises_rather_than_guessing():
    power = replace(_gun(8, name="a-storm"), area=_area())
    people = [armed("a", power, side=VILLAINS, dex=30),
              armed("b", None, side=HEROES)]
    enc = encounter_on(None, *people)
    s = enc.sessions[0]
    offer = LegalAction(action_id="attack:b:a-storm", kind="attack",
                        target_id="b", power_xmlid=power.xmlid,
                        power_name=power.name, summary="", _attack_view=power)
    with pytest.raises(ValueError, match="Reduced By Range"):
        resolve_chosen(s, s.combatants["a"], offer, template=TEMPLATE,
                       roller=Dice(face=3))


# ---- the seam: offered, resolved, folded, replayed ---------------------------

def test_offered_resolved_folded_and_replayed():
    """`run_phase` offers the shot, resolves it at 20m (-4 DC: 8d6 -> 4d6),
    the STUN lands on the log's fold and a rebuild from the log agrees."""
    power = _gun(8)
    enc = encounter_on(
        scene_with({"a": (0, 0, 0), "b": (20, 0, 0)}),
        armed("a", power, side=VILLAINS, dex=30),
        armed("b", None, side=HEROES))
    chooser = Picks(lambda a, _s: a.kind == "attack" and a.target_id == "b")
    step = run_guarded_phase(enc, chooser, roller=Dice(face=2), on_unresolvable="raise",
                             guards=OUT_OF_REACH, campaign=None)
    assert any(a.kind == "attack" and a.target_id == "b" for a in chooser.menus[0])
    (row,) = payloads(step.session, target_id="b")
    assert row["hit"] is True
    assert step.session.combatants["b"].state.current_stun == 40 - (8 - 4)
    assert row["dice_rolled"]["damage"] == [2] * 8
    assert divergence(step.session) == []


def test_odds_price_the_thinning_at_the_range_he_would_shoot_from():
    """`odds.average_through` goes through the door's own `damage_taken`, so
    a Reduced By Range shot is priced at its range, against a man with no
    defense: 8d6 at 5m averages 28 STUN, at 20m (-4 DC) it is 4d6 and
    averages 14. Pricing the 8d6's leading four dice instead gave 6.6."""
    from fixtures.synthetic_hero import synthetic_combatant
    from kirby_combat.odds import average_through

    target = synthetic_combatant(id="t", name="t", pd=4, ed=0, max_stun=60,
                                 max_body=20)
    near = average_through(_gun(8), target, TEMPLATE, distance_m=5.0)
    far = average_through(_gun(8), target, TEMPLATE, distance_m=20.0)
    assert near.stun == pytest.approx(28.0)
    assert far.stun == pytest.approx(14.0)
    with pytest.raises(ValueError, match="Reduced By Range"):
        average_through(_gun(8), target, TEMPLATE, distance_m=None)


def test_a_killing_attack_loses_damage_classes_not_half_dice():
    """An RKA 2d6+1 (7 DC) at 12m loses 2 DC to range and rolls 1 1/2d6
    (5 DC), not the 1d6+1 a half-die-step count gave (RULING R16, 6E2 p.97;
    6E1 p.388). Two dice are drawn, and a max roll (6 and 6, the second
    the half die, worth 3) is 9 BODY."""
    from fixtures.synthetic_hero import synthetic_combatant

    from kirby_combat.resolution.damage_taken import dice_label
    from kirby_combat.resolution.reduced_penetration import dice_to_roll

    rka = replace(_gun(2, name="rka"), damage_type="killing", plus_one=True,
                  defense_type="pd")
    target = synthetic_combatant(id="t", name="t", pd=0, ed=0, rpd=0, red=0,
                                 max_stun=60, max_body=30)
    taken = damage_taken(rka, target, DiceValues(damage=[6, 6, 6],
                                                 stun_multiplier=[1]),
                         TEMPLATE, distance_m=12.0)
    assert dice_label(taken.power) == "1½d6"
    assert dice_to_roll(taken.power, taken.power.damage_dice) == 2
    assert taken.damage.body == 9
    assert any("2d6+1 → 1½d6" in line for line in taken.audit)


def test_reduced_by_range_on_a_real_purchase_reaches_the_attack():
    """REDUCEDBYRANGE on a built RKA sets `reduced_by_range` through
    `hero_view` and no more (the sibling limitation is its own flag)."""
    from kirby_cost.io.build_json import build_from_json

    from kirby_combat.hero_view import HeroCombatant
    from tests.corpus import require_template

    require_template()
    chars = [{"xmlid": x, "levels": 0} for x in (
        "STR", "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED", "REC",
        "OCV", "DCV")]

    def attacks(modifiers):
        hero = build_from_json({
            "name": "Hunter", "template": "builtIn.Heroic6E.hdt",
            "base_points": 175, "disad_points": 50, "experience": 0,
            "characteristics": chars,
            "powers": [{"id": "990101", "xmlid": "RKA", "name": "Longbow",
                        "levels": 2, "modifiers": modifiers}],
            "skills": [], "perks": [], "talents": [], "martial_arts": [],
            "disadvantages": [], "equipment": [],
        })
        return next(a for a in HeroCombatant.from_build(hero, id="h").attacks
                    if a.name == "Longbow")

    ranged = attacks([{"xmlid": "REDUCEDBYRANGE"}])
    assert (ranged.reduced_by_range, ranged.reduced_penetration) == (True, False)
    plain = attacks([])
    assert (plain.reduced_by_range, plain.reduced_penetration) == (False, False)


# ---- an unknown range: not offered, never raised mid-fight (I1) -------------

def test_one_predicate_decides_both_the_offer_and_the_thinning():
    """`range_is_known_for` is the test `dc_loss_for` raises on, and the one
    enumeration withholds an offer on: a Reduced By Range power needs the
    distance (6E1 p.388), any other power does not."""
    from kirby_combat.resolution.reduced_by_range import (
        dc_loss_for,
        range_is_known_for,
    )

    assert range_is_known_for(_gun(8), 12.0) is True
    assert range_is_known_for(_gun(8), None) is False
    assert range_is_known_for(_gun(8, rbr=False), None) is True
    assert dc_loss_for(_gun(8, rbr=False), None) == 0
    with pytest.raises(ValueError, match="Reduced By Range"):
        dc_loss_for(_gun(8), None)


def _rbr_offers_at(menus, target_id):
    return [a for menu in menus for a in menu
            if a.target_id == target_id and a._attack_view is not None
            and getattr(a._attack_view, "reduced_by_range", False)]


def test_with_no_map_the_shot_is_not_offered_and_the_phase_runs():
    """No Scene, so no range to thin by (6E1 p.388): the Reduced By Range
    gun is not offered (the menu withholds what the map cannot price, as a
    Barrier with no place is withheld), and `run_phase` steps without
    raising. A plain gun beside it still is offered."""
    rbr, plain = _gun(8, name="thin"), _gun(4, rbr=False, name="plain")
    enc = encounter_on(None, armed("a", rbr, side=VILLAINS, dex=30, also=[plain]),
                       armed("b", None, side=HEROES))
    chooser = Picks(lambda a, _s: a.kind == "attack" and a.target_id == "b")
    step = run_guarded_phase(enc, chooser, roller=Dice(face=2), on_unresolvable="skip",
                             guards=OUT_OF_REACH, campaign=None)
    assert _rbr_offers_at(chooser.menus, "b") == []
    assert any(a.kind == "attack" and a._attack_view is plain
               for a in chooser.menus[0])
    assert divergence(step.session) == []


def test_a_target_off_the_map_is_not_offered_the_shot():
    """A Scene that has no position for b cannot say how far he is: the
    shot is withheld from b, and offered at c, 20m out."""
    rbr = _gun(8, name="thin")
    enc = encounter_on(scene_with({"a": (0, 0, 0), "c": (20, 0, 0)}),
                       armed("a", rbr, side=VILLAINS, dex=30),
                       armed("b", None, side=HEROES), armed("c", None, side=HEROES))
    chooser = Picks(lambda a, _s: False)
    run_guarded_phase(enc, chooser, roller=Dice(face=2), on_unresolvable="raise",
                      guards=OUT_OF_REACH, campaign=None)
    assert _rbr_offers_at(chooser.menus[:1], "b") == []
    assert _rbr_offers_at(chooser.menus[:1], "c") != []


@pytest.mark.parametrize("lingers", ["constant", "damage_over_time"])
def test_a_lingering_reduced_by_range_power_is_refused_at_the_start(lingers):
    """A Constant (6E1 p.127) or Damage Over Time (6E1 p.329) attack doses
    again with no new range, and Reduced By Range (6E1 p.388) has none to
    thin by: not built, so the fight is refused before it steps, naming the
    man and the power, rather than raising at the second dose."""
    from kirby_combat.power_modifiers import DamageOverTimeSpec
    from kirby_combat.resolution.reduced_by_range import ReducedByRangeLingers

    extra = ({"constant": True} if lingers == "constant" else
             {"damage_over_time": DamageOverTimeSpec(
                 increments=3, interval_segments=1, lockout=False,
                 one_defense=False, unbuilt=())})
    beam = replace(_gun(4, name="beam"), **extra)
    enc = encounter_on(scene_with({"a": (0, 0, 0), "b": (6, 0, 0)}),
                       armed("a", beam, side=VILLAINS, dex=30),
                       armed("b", None, side=HEROES))
    chooser = Picks(lambda a, _s: a.kind == "attack")
    with pytest.raises(ReducedByRangeLingers, match=r"'a'.*beam"):
        run_guarded_phase(enc, chooser, roller=Dice(face=2), on_unresolvable="raise",
                          guards=OUT_OF_REACH, campaign=None)
    assert chooser.menus == []


def test_a_lone_half_die_is_labelled_as_the_book_writes_it():
    """A 1/2d6 attack (6E2 p.99) reads "½d6", not "0½d6", with its pips."""
    from kirby_combat.resolution.damage_taken import dice_label

    half = replace(_gun(0, name="sting"), half_die=True)
    assert dice_label(half) == "½d6"
    assert dice_label(replace(half, plus_one=True)) == "½d6+1"
    assert dice_label(replace(_gun(1), half_die=True)) == "1½d6"
    assert dice_label(_gun(3)) == "3d6"
