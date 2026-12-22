"""STR Minimum, in a money fight only (6E2 p.199).

Below a weapon's STR Minimum its wielder is -1 OCV and -1 DC for every 5
STR, or fraction, he is short. A melee weapon adds damage only for STR above
the minimum (the Doubling Rule still caps it). A gun never adds STR. With
"STR Min. Cannot Add/Subtract Damage" (CANNOTADD) STR adds nothing.

Rulings (controller, 2026-12-02): STR Minimum is read only in a MONEY fight
and only on money gear (the build's Equipment section). The number is
STRMINIMUM's option alias, which the arsenal writes (kirby-cost's
`AliasedPick`). It is never guessed from the band. If the number cannot be
read, the fight refuses to start (`check_str_minimums`). A POINTS fight is
unchanged.

Every character is builder-built on the Heroic template (STRMINIMUM exists
only there).
"""
from __future__ import annotations

from dataclasses import replace

import pytest
from fixtures.familiarity import groups_stated, wf_group
from fixtures.hands import all_gripped
from fixtures.terms import (
    MONEY_LAST_SIDE_STANDING_AUTO,
    POINTS_LAST_SIDE_STANDING_AUTO,
    terms_stated,
)
from kirby_combat.scene.scene import (
    AmbientConditions,
    Position,
    Scene,
    SceneBounds,
)
from kirby_dice import RandomRoller

import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
from kirby_combat import weapons as W
from kirby_combat.actions.recording import _fold_session_cvs
from kirby_combat.encounter import Encounter
from kirby_combat.hero_view import HeroCombatant
from kirby_combat.loop import run_guarded_phase
from kirby_combat.models import AttackInput, AttackPower, DiceValues
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.side import Side
from kirby_combat.template import CombatTemplate
from tests.guards import OUT_OF_REACH

TEMPLATE = CombatTemplate.default_6e_superheroic()

OAF = {"xmlid": "FOCUS", "option_id": "OAF", "base_cost": -1.0}
_CHARS = [{"xmlid": x, "levels": 0} for x in (
    "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED", "REC", "OCV", "DCV")]


def _str_min(number, band="9-13", *, cannot_add=False):
    mod = {"xmlid": "STRMINIMUM", "option_id": band}
    if number is not None:
        mod["option_alias"] = number
    if cannot_add:
        mod["adders"] = [{"xmlid": "CANNOTADD"}]
    return mod


def _pistol(minimum="12", **kw):
    return {"id": "880301", "xmlid": "RKA", "name": "Pistol", "levels": 1,
            "modifiers": [OAF, _str_min(minimum, **kw)]}


def _knife(dice=2, minimum="10", **kw):
    return {"id": "880302", "xmlid": "HKA", "name": "Knife", "levels": dice,
            "modifiers": [OAF, _str_min(minimum, **kw)]}


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _man(id_, side, *, strength=10, powers=(), equipment=(), skills=()):
    from kirby_cost.io.build_json import build_from_json

    hero = build_from_json({
        "name": id_, "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0,
        "characteristics": [{"xmlid": "STR", "levels": strength - 10}] + _CHARS,
        "powers": list(powers), "skills": list(skills), "perks": [], "talents": [],
        "martial_arts": [], "disadvantages": [], "equipment": list(equipment),
    })
    return replace(HeroCombatant.from_build(hero, id=id_), side=Side.named(side))


def _fight(terms, *combatants, hands="right"):
    """``hands``: the grip stated for every weapon (STR Minimum follows the
    hands on the weapon, 6E2 p.199-200, so a money weapon needs one). None
    states none, for a test of the refusal."""
    scene = Scene(
        id="room", name="Room", bounds=SceneBounds(0, 0, 0, 40, 40, 10),
        surfaces=[], walls=[], hazards=[], ambient=AmbientConditions(),
        combatant_positions={c.id: Position(10.0 + 4 * i, 10.0, 0.0)
                             for i, c in enumerate(combatants)},
    )
    session = terms_stated(CombatSession.create(
        id="s", combatants=list(combatants), scene=scene, template=TEMPLATE,
        dice_roller=RandomRoller(seed=1)).start(), terms)
    return session if hands is None else all_gripped(session, hands)


def _attack(session, who, name):
    return next(a for a in session.combatants[who].attacks if a.name == name)


def _deltas(session, who, name):
    from kirby_combat.money_gear import str_minimum_deltas
    return str_minimum_deltas(session, who, _attack(session, who, name), shots=1)


def _purchase(hero_combatant, name):
    return next(p for p in hero_combatant.hero.equipment if p.name == name)


# ---------------------------------------------------------------------------
# Reading the number
# ---------------------------------------------------------------------------

def test_the_number_is_the_alias():
    from kirby_combat.money_gear import cannot_add_of, str_minimum_of

    man = _man("m", "a", equipment=[_pistol("12"), _knife(minimum="10", cannot_add=True)])
    assert str_minimum_of(_purchase(man, "Pistol")) == 12
    assert str_minimum_of(_purchase(man, "Knife")) == 10
    assert cannot_add_of(_purchase(man, "Knife")) is True
    assert cannot_add_of(_purchase(man, "Pistol")) is False


def test_no_str_minimum_is_zero():
    from kirby_combat.money_gear import str_minimum_of

    bare = {"id": "880303", "xmlid": "RKA", "name": "Bare", "levels": 1,
            "modifiers": [OAF]}
    assert str_minimum_of(_purchase(_man("m", "a", equipment=[bare]), "Bare")) == 0


@pytest.mark.parametrize("alias", [None, "", "twelve"])
def test_an_unreadable_number_raises_naming_the_purchase(alias):
    """R1: never a guess from the band."""
    from kirby_combat.money_gear import StrMinimumUnreadable, str_minimum_of

    man = _man("m", "a", equipment=[_pistol(alias)])
    with pytest.raises(StrMinimumUnreadable, match="Pistol"):
        str_minimum_of(_purchase(man, "Pistol"))


# ---------------------------------------------------------------------------
# The deltas (6E2 p.199)
# ---------------------------------------------------------------------------

def test_short_of_the_minimum_is_minus_one_ocv_and_dc():
    """STR 8 with a STR Min 12 pistol: 4 short, one step of 5."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", strength=8, equipment=[_pistol("12")]),
                     _man("o", "b"))
    assert _deltas(session, "m", "Pistol") == (-1, -1)


def test_six_short_is_two_steps():
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", strength=6, equipment=[_pistol("12")]),
                     _man("o", "b"))
    assert _deltas(session, "m", "Pistol") == (-2, -2)


def test_at_or_above_the_minimum_a_gun_is_unchanged():
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", strength=13, equipment=[_pistol("12")]),
                     _man("o", "b"))
    assert _deltas(session, "m", "Pistol") == (0, 0)


def test_a_knife_adds_only_the_str_above_its_minimum():
    """STR 25, Min 10, a 2d6 HKA (6 DC): STR 25 would add 5 DC, but only
    the 15 above the minimum counts, so it adds 3."""
    from kirby_cost.engine.damage import Dice, damage_classes

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", strength=25, equipment=[_knife(2, "10")]),
                     _man("o", "b"))
    knife = _attack(session, "m", "Knife")
    as_built = damage_classes(Dice(full=knife.damage_dice, half=knife.half_die,
                                   plus_one=knife.plus_one,
                                   minus_one=knife.minus_one), "killing")
    assert as_built == 6 + 5                    # today's view: all of his STR
    assert knife.unaugmented is not None
    assert damage_classes(knife.unaugmented, "killing") == 6
    ocv, dc = _deltas(session, "m", "Knife")
    assert (ocv, dc) == (0, -2)
    assert as_built + dc == 6 + 3


def test_the_doubling_cap_still_holds():
    """1d6 HKA (3 DC): 25 STR and the 15 above Min 10 are both capped at +3."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", strength=25, equipment=[_knife(1, "10")]),
                     _man("o", "b"))
    assert _deltas(session, "m", "Knife") == (0, 0)


def test_an_advantaged_knife_counts_its_str_at_its_own_rate():
    """2d6 Penetrating (+½) is row 9 of its column (6E2 p.101): STR 25 takes
    it to row 14, the 15 above Min 10 to row 12 (6E2 p.199-200)."""
    from kirby_combat.resolution.damage_taken import trimmed_power

    knife = _knife(2, "10")
    knife["modifiers"].append({"xmlid": "PENETRATING", "base_cost": 0.0, "levels": 1})
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", strength=25, equipment=[knife]), _man("o", "b"))
    knife = _attack(session, "m", "Knife")
    assert (knife.damage_dice, knife.dc_row) == (3, 14)
    assert _deltas(session, "m", "Knife") == (0, -2)
    left = trimmed_power(knife, 2)
    assert (left.damage_dice, left.half_die) == (2, True)


def test_the_doubling_cap_is_met_later_at_that_rate():
    """1d6 Penetrating: STR 25 takes row 4 to row 9, 2d6, just double; the 15
    above the minimum to row 7. Without the Advantage both are capped at 2d6."""
    knife = _knife(1, "10")
    knife["modifiers"].append({"xmlid": "PENETRATING", "base_cost": 0.0, "levels": 1})
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", strength=25, equipment=[knife]), _man("o", "b"))
    assert _deltas(session, "m", "Knife") == (0, -2)


def test_cannot_add_adds_no_str():
    """CANNOTADD: the 2d6 knife stays 6 DC at STR 25."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", strength=25,
                          equipment=[_knife(2, "10", cannot_add=True)]),
                     _man("o", "b"))
    assert _deltas(session, "m", "Knife") == (0, -5)


def test_a_knife_below_its_minimum_takes_the_short_penalty_too():
    """STR 8, Min 10: 2 short (-1 OCV, -1 DC) and nothing above it to add,
    so the -1 DC is all of the DC change."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", strength=8, equipment=[_knife(2, "10")]),
                     _man("o", "b"))
    knife = _attack(session, "m", "Knife")
    from kirby_cost.engine.damage import augment_with_str, damage_classes
    with_his_str = damage_classes(augment_with_str(knife.unaugmented, "killing", 8),
                                  "killing")
    above = damage_classes(knife.unaugmented, "killing")
    assert _deltas(session, "m", "Knife") == (-1, -1 + above - with_his_str)


# ---------------------------------------------------------------------------
# Nothing changes outside a money fight's money gear
# ---------------------------------------------------------------------------

def test_points_fight_is_unchanged():
    """Review Focus 3: the same man in a POINTS fight gets (0, 0), and the
    folded attack carries today's numbers."""
    from kirby_combat.money_gear import str_minimum_deltas

    def folded(equipment):
        session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                         _man("m", "a", strength=8, equipment=equipment),
                         _man("o", "b"))
        power = _attack(session, "m", "Pistol")
        attack = AttackInput(attacker=session.combatants["m"],
                             target=session.combatants["o"], power=power,
                             distance_m=2, aim=None, dice=DiceValues(), shots_fired=1)
        assert str_minimum_deltas(session, "m", power, shots=1) == (0, 0)
        out = _fold_session_cvs(session, attack)
        return out.ocv_modifier, out.dc_modifier, power.damage_dice

    plain = {"id": "880301", "xmlid": "RKA", "name": "Pistol", "levels": 1,
             "modifiers": [OAF]}
    assert folded([_pistol("12")]) == folded([plain])


def test_points_fight_never_reads_an_unreadable_number():
    """R2: nothing on the POINTS path calls the raising parser."""
    from kirby_combat.money_gear import check_str_minimums

    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", strength=8, equipment=[_pistol(None)]),
                     _man("o", "b"))
    assert _deltas(session, "m", "Pistol") == (0, 0)
    check_str_minimums(session)          # a no-op


def test_a_points_focus_in_powers_has_no_str_minimum_check():
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", strength=8, powers=[_pistol("12")]),
                     _man("o", "b"))
    assert _deltas(session, "m", "Pistol") == (0, 0)


def test_a_hand_built_attack_is_unchanged():
    from kirby_combat.money_gear import str_minimum_deltas

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", strength=8), _man("o", "b"))
    power = AttackPower(xmlid="RKA", name="Hand", damage_dice=1, half_die=False,
                        plus_one=False, damage_type="killing", defense_type="pd",
                        range_m=10.0, uses_str=False, str_min=0, armor_piercing=0,
                        penetrating=0, increased_stun_mult=0, reduced_penetration=False, reduced_by_range=False, weapon_reach_m=0.0, is_ranged=True, line_of_sight=False)
    assert power.unaugmented is None
    assert str_minimum_deltas(session, "m", power, shots=1) == (0, 0)


def test_a_gun_keeps_no_unaugmented_dice():
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", strength=8, equipment=[_pistol("12")]),
                     _man("o", "b"))
    assert _attack(session, "m", "Pistol").unaugmented is None


# ---------------------------------------------------------------------------
# Through the door, and in another man's hand
# ---------------------------------------------------------------------------

def test_the_door_folds_the_deltas():
    # Familiar with the pistol (WF Small Arms), so the door's other money
    # rule, Weapon Familiarity's -3 (6E2 p.198), is not in the difference.
    session = groups_stated(_fight(
        MONEY_LAST_SIDE_STANDING_AUTO,
        _man("m", "a", strength=8, equipment=[_pistol("12")],
             skills=wf_group("SMALLARMS")),
        _man("o", "b")), {"Pistol": "HANDGUNS"})
    power = _attack(session, "m", "Pistol")
    bare = replace(power, source_id=None)       # what a hand-built one reads
    def fold(p):
        attack = AttackInput(attacker=session.combatants["m"],
                             target=session.combatants["o"], power=p,
                             distance_m=2, aim=None, dice=DiceValues(), shots_fired=1)
        out = _fold_session_cvs(session, attack)
        return out.ocv_modifier, out.dc_modifier
    (ocv, dc), (ocv0, dc0) = fold(power), fold(bare)
    assert (ocv - ocv0, dc - dc0) == (-1, -1)


def test_a_held_weapon_reads_the_holders_str():
    """The owner (STR 15) meets Min 12; the weak man holding it (STR 8)
    does not. The held view's id is namespaced ("own/880301")."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", strength=15, equipment=[_pistol("12")]),
                     _man("hold", "b", strength=8))
    assert _deltas(session, "own", "Pistol") == (0, 0)
    weapon = next(w for w in W.accessible_foci(session.combatants["own"])
                  if w.name == "Pistol")
    after = W.move_weapon(session, weapon, by_id="hold", cause=W.TAKEN,
                          holder_id="hold", position=None)
    held = next(a for a in after.combatants["hold"].attacks
                if str(a.source_id) == "own/880301")
    from kirby_combat.money_gear import str_minimum_deltas
    assert str_minimum_deltas(after, "hold", held, shots=1) == (-1, -1)


# ---------------------------------------------------------------------------
# R3: an unreadable number refuses the fight before it starts
# ---------------------------------------------------------------------------

def _encounter(session):
    return Encounter(id="e", turn=session.timeline.turn,
                     segment=session.timeline.segment, sessions=[session])


class _First:
    def give_orders(self, page):
        from kirby_combat.squads import KEEP_ORDERS
        return KEEP_ORDERS

    def choose(self, situation):
        return situation.menu[0].action_id


def test_money_fight_with_an_unreadable_minimum_refuses_to_step():
    from kirby_combat.money_gear import StrMinimumUnreadable, check_str_minimums

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[_pistol("")]), _man("o", "b"))
    with pytest.raises(StrMinimumUnreadable, match="m.*Pistol|Pistol.*m"):
        check_str_minimums(session)
    with pytest.raises(StrMinimumUnreadable, match="Pistol"):
        run_guarded_phase(_encounter(session), _First(), roller=RandomRoller(seed=1),
                          guards=OUT_OF_REACH, on_unresolvable="raise", campaign=None)


def test_run_encounter_refuses_too():
    from kirby_combat.loop import nothing_after_phase
    from kirby_combat.loop.run import run_encounter
    from kirby_combat.money_gear import StrMinimumUnreadable

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[_pistol(None)]), _man("o", "b"))
    with pytest.raises(StrMinimumUnreadable, match="Pistol"):
        run_encounter(_encounter(session), _First(), roller=RandomRoller(seed=1),
                      max_turns=1, after_phase=nothing_after_phase,
                      stalemate_after=40, on_unresolvable="raise",
                      expected_sides=None, campaign=None)


def test_the_same_build_in_a_points_fight_runs():
    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[_pistol("")]), _man("o", "b"))
    run_guarded_phase(_encounter(session), _First(), roller=RandomRoller(seed=1),
                      guards=OUT_OF_REACH, on_unresolvable="raise", campaign=None)


def test_a_framework_slot_under_a_money_weapon_is_checked():
    """A Multipower bought as one OAF: its slot's STR Min is read too."""
    from kirby_combat.money_gear import StrMinimumUnreadable, check_str_minimums

    rig = {"id": "880310", "xmlid": "MULTIPOWER", "name": "Rig", "levels": 10,
           "modifiers": [OAF]}
    barrel = {"id": "880311", "xmlid": "RKA", "name": "Barrel", "levels": 1,
              "parent": "880310", "modifiers": [_str_min("")]}
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[rig, barrel]), _man("o", "b"))
    with pytest.raises(StrMinimumUnreadable, match="Barrel"):
        check_str_minimums(session)


def test_an_area_weapon_rolls_against_its_point_with_the_penalty():
    """`area_attack._aim` rolls against the target point without taking the
    attack door, so it adds the STR Minimum OCV itself."""
    from kirby_combat.actions.area_attack import _aim

    def aimed_ocv(terms):
        bomb = {"id": "880320", "xmlid": "RKA", "name": "Bomb", "levels": 1,
                "modifiers": [OAF, _str_min("12"),
                              {"xmlid": "AOE", "option_id": "RADIUS", "levels": 2}]}
        # Familiar with it (WF Small Arms covers Thrown Grenades), so only
        # the STR Minimum separates the two fights.
        session = _fight(terms, _man("m", "a", strength=8, equipment=[bomb],
                                     skills=wf_group("SMALLARMS")),
                         _man("o", "b"))
        if terms is MONEY_LAST_SIDE_STANDING_AUTO:
            session = groups_stated(session, {"Bomb": "THROWNGRENADES"})
        power = _attack(session, "m", "Bomb")
        assert power.area is not None
        attack = AttackInput(attacker=session.combatants["m"],
                             target=session.combatants["o"], power=power,
                             distance_m=4, aim=None, dice=DiceValues(), shots_fired=1)
        return _aim(session, attack, None).roll_input.ocv_modifier

    assert aimed_ocv(MONEY_LAST_SIDE_STANDING_AUTO) - aimed_ocv(
        POINTS_LAST_SIDE_STANDING_AUTO) == -1


# ---------------------------------------------------------------------------
# One definition of a money weapon (final review F1)
# ---------------------------------------------------------------------------

OIF = {"xmlid": "FOCUS", "option_id": "OIF", "base_cost": -0.5}


def test_an_inaccessible_money_gun_has_its_str_minimum():
    """6E2 p.199 is about money weapons, not only Accessible ones: an OIF
    gun bought in Equipment takes the short penalty too."""
    mounted = {"id": "880320", "xmlid": "RKA", "name": "Mounted Gun", "levels": 1,
               "modifiers": [OIF, _str_min("12")]}
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", strength=8, equipment=[mounted]), _man("o", "b"))
    assert _deltas(session, "m", "Mounted Gun") == (-1, -1)


def test_equipment_that_makes_no_attack_is_not_read():
    """Binoculars are money gear but no weapon: their STR Minimum is never
    read, so an unreadable one does not refuse the fight."""
    from kirby_combat.money_gear import check_str_minimums

    binoculars = {"id": "880321", "xmlid": "TELESCOPIC", "name": "Binoculars",
                  "levels": 4, "modifiers": [OAF, _str_min("")]}
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[binoculars]), _man("o", "b"))
    check_str_minimums(session)
