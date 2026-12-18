"""The GM's ruling on doubling (6E2 p.99-100): a character cannot more than
double the Damage Classes of his base attack "unless [the GM] rules
otherwise". The fight's terms state the ruling, one of three: nothing is
limited, his STR alone is, or everything he adds is. A weapon with a STR
Minimum is doubled at most by STR whatever the ruling (6E2 p.199)."""
from __future__ import annotations

from dataclasses import replace

import pytest
from kirby_cost.engine.damage import KILLING, NORMAL, Dice, Doubling
from kirby_dice import RandomRoller

import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
from fixtures.terms import POINTS_LAST_SIDE_STANDING_AUTO, terms_stated
from kirby_combat.ending import FightTerms, doubling_ruling, terms_of
from kirby_combat.enumeration import dice_label
from kirby_combat.loop.run import _situation_for
from kirby_combat.models import OnTop
from kirby_combat.session.combat_session import CombatSession
from test_damage_classes_by_the_book import (
    AP, FOCUS, TEMPLATE, _foe, _man, _power,
)

NOTHING, STRENGTH, EVERYTHING = Doubling.NOTHING, Doubling.STRENGTH, Doubling.EVERYTHING


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _fight(man, doubling):
    return terms_stated(
        CombatSession.create(id="s", combatants=[man, _foe()], scene=None, template=TEMPLATE,
                             dice_roller=RandomRoller(seed=1)).start(),
        replace(POINTS_LAST_SIDE_STANDING_AUTO, doubling=doubling))


def _its(session):
    return dice_label(next(a for a in session.combatants["m"].attacks if a.name == "It"))


def _d(full, half=False, plus=False, minus=False):
    return Dice(full=full, half=half, plus_one=plus, minus_one=minus)


# -- The ruling is one of the fight's terms ----------------------------------

def test_a_fight_must_state_its_ruling():
    with pytest.raises(TypeError):
        FightTerms(stop=POINTS_LAST_SIDE_STANDING_AUTO.stop,
                   end_mode=POINTS_LAST_SIDE_STANDING_AUTO.end_mode,
                   gear=POINTS_LAST_SIDE_STANDING_AUTO.gear, real_objects=False)


@pytest.mark.parametrize("doubling", list(Doubling))
def test_the_ruling_is_read_back_from_the_log(doubling):
    session = _fight(_man(_power("HKA", 1)), doubling)
    assert terms_of(session).doubling is doubling
    assert doubling_ruling(session) is doubling


def test_terms_without_a_ruling_are_refused():
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import FightTermsStated, make_author_engine

    stated = _fight(_man(_power("HKA", 1)), STRENGTH)
    row = next(e for e in stated.event_log if e.kind == "FightTermsStated")
    bare = replace(stated, event_log=[e for e in stated.event_log if e is not row])
    event = FightTermsStated(id="t", session_id="s", sequence=row.sequence,
                             timestamp=row.timestamp, author=make_author_engine(),
                             stop=row.stop, end_mode=row.end_mode, gear=row.gear,
                             real_objects=False)
    with pytest.raises(ValueError, match="doubling"):
        apply_event(bare, event)


def test_terms_stated_before_the_ruling_existed_limited_his_str():
    """Until 0.50 the engine cut only what STR added: a historical fact."""
    from kirby_combat.session.event_formats import UPGRADES
    from kirby_combat.session.events import FightTermsStated

    assert FightTermsStated.FORMAT == 4
    assert UPGRADES[("FightTermsStated", 3)]({"gear": "points"})["doubling"] == "strength"


# -- His STR on a weapon (6E2 p.99) ------------------------------------------

@pytest.mark.parametrize("doubling, dice", [
    (STRENGTH, "2d6K"), (EVERYTHING, "2d6K"),
    # Twelve DCs down the +1/4 column from 1d6 (6E2 p.101).
    (NOTHING, "4d6K"),
])
def test_the_ruling_decides_what_his_str_adds(doubling, dice):
    assert _its(_fight(_man(_power("HKA", 1, AP), strength=60), doubling)) == dice


@pytest.mark.parametrize("doubling", list(Doubling))
def test_a_str_minimum_weapon_stops_at_double_whatever_the_ruling(doubling):
    """6E2 p.199."""
    sword = _power("HKA", 1, AP, FOCUS,
                   {"xmlid": "STRMINIMUM", "option_id": "9-13", "option_alias": "10"})
    assert _its(_fight(_man(sword, strength=60), doubling)) == "2d6K"


def test_before_the_terms_are_stated_his_sheet_says_what_it_did():
    man = _man(_power("HKA", 1, AP), strength=60)
    assert dice_label(next(a for a in man.attacks if a.name == "It")) == "2d6K"


# -- What goes on top of his STR ---------------------------------------------

@pytest.mark.parametrize("doubling, dice", [
    (STRENGTH, _d(3)), (NOTHING, _d(3)),
    # 1d6 Killing is 3 DCs: 2d6 at most, his Weaponmaster included (6E2 p.99).
    (EVERYTHING, _d(2)),
])
def test_a_weaponmaster_is_something_added(doubling, dice):
    from kirby_combat.damage_classes import wielded

    on_top = OnTop(strength=15, doubles_at_most=True, str_minimum=False, damage_classes=3)
    assert wielded(_d(1), KILLING, on_top, advantage=0.0, doubling=doubling)[0] == dice


def test_an_ha_is_base_damage_with_his_str():
    """6E2 p.99: an HA counts as base STR damage, so it is never cut itself."""
    from kirby_combat.damage_classes import wielded

    on_top = OnTop(strength=40, doubles_at_most=False, str_minimum=False, damage_classes=0)
    assert wielded(_d(2), NORMAL, on_top, advantage=0.0, doubling=EVERYTHING)[0] == _d(10)


@pytest.mark.parametrize("doubling, dice", [
    (STRENGTH, "6d6"), (NOTHING, "6d6"), (EVERYTHING, "4d6"),
])
def test_a_haymaker_is_something_added(doubling, dice):
    from kirby_combat.actions.haymaker import with_bonus

    session = _fight(_man(_power("ENERGYBLAST", 2, input="ED")), doubling)
    offer = next(a for a in _situation_for(session, "m").menu
                 if a.kind == "haymaker" and "It" in (a.power_name or ""))
    assert f"({dice}" in offer.summary
    assert dice_label(with_bonus(offer._attack_view, doubling=doubling)).startswith(dice)


@pytest.mark.parametrize("doubling, dice", [
    # 1d6 with STR 25: 2d6 when his STR is limited, and four DCs more.
    (STRENGTH, "3d6+1K"),
    # All five DCs of his STR and the Haymaker's four: twelve.
    (NOTHING, "4d6K"),
    (EVERYTHING, "2d6K"),
])
def test_a_haymaker_of_a_sword(doubling, dice):
    from kirby_combat.actions.haymaker import with_bonus

    session = _fight(_man(_power("HKA", 1, FOCUS), strength=25), doubling)
    offer = next(a for a in _situation_for(session, "m").menu
                 if a.kind == "haymaker" and "It" in (a.power_name or ""))
    assert dice_label(with_bonus(offer._attack_view, doubling=doubling)) == dice


@pytest.mark.parametrize("doubling, dice", [
    # 1d6, STR 10's two DCs and the Strike's two: 2d6+1; double is 2d6.
    (STRENGTH, "2d6+1"), (NOTHING, "2d6+1"), (EVERYTHING, "2d6"),
])
def test_a_martial_maneuver_with_a_weapon_is_something_added(doubling, dice):
    from tests.loop.test_maneuvers_with_weapons import _strike

    session = _fight(_man(_power("HKA", 1, FOCUS), maneuvers=[_strike(True)]), doubling)
    offer = next(a for a in _situation_for(session, "m").menu
                 if a.kind == "maneuver" and a._wielded is not None)
    assert f"HKA {dice} with his It" in offer.summary


@pytest.mark.parametrize("doubling, extra, dice", [
    # STR 10 is 2d6; an Offensive Strike adds four DCs (6E2 p.91-92).
    (STRENGTH, 0, 6), (NOTHING, 0, 6), (EVERYTHING, 0, 4),
    # Extra DCs count as base damage unarmed (6E2 p.100): 4d6 base, 8d6.
    (EVERYTHING, 2, 8),
])
def test_an_unarmed_maneuver_adds_to_his_str_damage(doubling, extra, dice):
    from kirby_combat.actions.maneuver_effects import (
        ManeuverDamage, decode_effect, maneuver_power,
    )

    class _Mv:
        maneuver_id, name, reach_m = "880191", "Offensive Strike", 1.0
        effect = "[NORMALDC] Strike"

    effect = decode_effect(name=_Mv.name, effect=_Mv.effect, damage=ManeuverDamage.NORMAL,
                           damage_classes=4 + extra, extra_dcs=extra, adds_str=True,
                           hd_defense="", sense_input="")
    power = maneuver_power(_Mv, effect, strength=10, velocity_mps=0.0, doubling=doubling)
    assert power.damage_dice == dice


def test_a_deadly_blow_is_something_added():
    from kirby_combat.damage_classes import limited, moved_by

    gun = next(a for a in _man(_power("RKA", 1)).attacks if a.name == "It")
    aimed = moved_by(gun, 6)
    assert dice_label(limited(aimed, EVERYTHING)) == "2d6K"
    assert limited(aimed, STRENGTH) is aimed and limited(aimed, NOTHING) is aimed
