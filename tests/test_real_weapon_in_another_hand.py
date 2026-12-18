"""A Real Weapon bought with points is an object anyone can pick up (Peter's
ruling 2026-12-08; the Limitation itself is 6E2 p.200).

Points powers WITHOUT Real Weapon keep the 6E1 p.380 ruling: useless in
another man's hand. In the hand of another man a Real Weapon needs a Weapon
Familiarity group like any gear (6E2 p.198): -3 OCV without one. Its OWNER
takes none (CALL, 2026-12-08: the skill is in his Focus's price).
"""
from __future__ import annotations

import pytest
from kirby_cost.builder import GearEconomy

from kirby_combat import weapons as W
from kirby_combat.actions.martial_offers import pick_up_offers
from kirby_combat.ending import EndMode, FightTerms, StopKind, state_terms
from kirby_combat.grips import HOLSTERED, Grip, state_grips
from kirby_combat.money_gear import familiarity_ocv_delta
from kirby_combat.template import RAW_HEROIC
from kirby_combat.weapon_groups import (
    WeaponGroup, WeaponGroupMissing, WeaponGroupWrong, check_statement,
    check_weapon_groups, state_weapon_groups,
)
from tests.conftest_grips import OAF, gun, gunman, session_of
from kirby_cost.engine.damage import Doubling

REAL = {"xmlid": "REALWEAPON", "option_id": "", "base_cost": -0.25}


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _terms(gear=GearEconomy.POINTS, real=True):
    return FightTerms(stop=StopKind.LAST_SIDE_STANDING,
                      end_mode=EndMode.AUTO_STOP, gear=gear, real_objects=real, doubling=Doubling.STRENGTH)


def _pistol(real=True):
    g = gun("g", "Colt")
    g["modifiers"] = [OAF, REAL] if real else [OAF]
    return g


def _sword():
    return {"id": "sw", "xmlid": "HKA", "name": "Sabre", "levels": 1,
            "modifiers": [OAF, REAL]}


def _fight(power, *, gear=GearEconomy.POINTS, real=True, groups=True):
    ann, bo = gunman("ann", power), gunman("bo", side="b")
    session = state_terms(session_of(ann, bo, template=RAW_HEROIC),
                          _terms(gear, real))
    if groups:
        session = _grouped(session)
    return session


def _grouped(session):
    for cid, man in session.combatants.items():
        session = state_weapon_groups(session, cid, tuple(
            WeaponGroup(s.source_id, "HANDGUNS")
            for s in W.real_attack_sources(session, man)))
    return session


def _weapon(session):
    return W.accessible_foci(session.combatants["ann"])[0]


def _bo_has_it(session):
    """Ann drops it, bo picks it up; return the session and bo's attacks."""
    weapon = _weapon(session)
    session = W.move_weapon(session, weapon, by_id="ann", cause=W.DROPPED,
                            holder_id=None, position=None)
    session = W.move_weapon(session, weapon, by_id="bo", cause=W.PICKED_UP,
                            holder_id="bo", position=None)
    return session


def _attacks(session, who):
    return list(session.combatants[who].attacks)


def _pick_up_summary(session):
    weapon = _weapon(session)
    session = W.move_weapon(session, weapon, by_id="ann", cause=W.DROPPED,
                            holder_id=None, position=None)
    offers = pick_up_offers(session.combatants["bo"], scene=None,
                            weapons=W.weapons_in_play(session), reach_m=2.0,
                            half_move_m=0.0)
    return next(o for o in offers if o.power_name == weapon.name).summary


def test_another_man_fires_a_dropped_real_weapon():
    session = _bo_has_it(_fight(_pistol()))
    assert [a.name for a in _attacks(session, "bo")] == ["Colt"]
    assert not _attacks(session, "ann")


def test_he_takes_the_wf_penalty():
    session = _bo_has_it(_fight(_pistol()))
    (shot,) = _attacks(session, "bo")
    assert familiarity_ocv_delta(session, "bo", shot) == -3


def test_its_owner_takes_none():
    session = _fight(_pistol())
    (shot,) = _attacks(session, "ann")
    assert familiarity_ocv_delta(session, "ann", shot) == 0


def test_a_real_weapon_sword_is_usable_too():
    session = _bo_has_it(_fight(_sword()))
    (cut,) = _attacks(session, "bo")
    assert cut.name == "Sabre"
    assert familiarity_ocv_delta(session, "bo", cut) == -3
    (own,) = _attacks(_fight(_sword()), "ann")
    assert familiarity_ocv_delta(_fight(_sword()), "ann", own) == 0


def test_a_points_power_without_real_weapon_stays_useless():
    session = _bo_has_it(_fight(_pistol(real=False)))
    assert _attacks(session, "bo") == []
    assert "it is no use to you" in _pick_up_summary(_fight(_pistol(real=False)))


def test_a_real_object_pick_up_does_not_say_no_use():
    assert "no use to you" not in _pick_up_summary(_fight(_pistol()))


def test_a_money_weapon_pick_up_does_not_say_no_use():
    from kirby_cost.io.build_json import build_from_json
    from dataclasses import replace
    from kirby_combat.hero_view import HeroCombatant
    from kirby_combat.side import Side
    from tests.conftest_grips import _CHARS

    hero = build_from_json({
        "name": "ann", "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0, "characteristics": _CHARS,
        "powers": [], "skills": [], "perks": [], "talents": [],
        "martial_arts": [], "disadvantages": [], "equipment": [_pistol(real=False)]})
    ann = replace(HeroCombatant.from_build(hero, id="ann"), side=Side.named("a"))
    session = state_terms(session_of(ann, gunman("bo", side="b"),
                                     template=RAW_HEROIC),
                          _terms(GearEconomy.MONEY, real=False))
    session = _grouped(session)
    assert "no use to you" not in _pick_up_summary(session)


def test_groups_required_for_real_weapons_in_points():
    session = _fight(_pistol(), groups=False)
    with pytest.raises(WeaponGroupMissing, match="Colt"):
        check_weapon_groups(session)
    check_weapon_groups(_grouped(session))


def test_a_real_weapon_group_is_accepted_in_points_with_real_objects():
    session = _fight(_pistol(), groups=False)
    (source,) = W.real_attack_sources(session, session.combatants["ann"])
    check_statement(session, "ann", [WeaponGroup(source.source_id, "HANDGUNS")])


def test_real_objects_off_keeps_money_only():
    session = _fight(_pistol(), real=False, groups=False)
    check_weapon_groups(session)            # nothing to state: no-op
    with pytest.raises(WeaponGroupWrong, match="POINTS fight"):
        check_statement(session, "ann", [])
    assert W.real_attack_sources(session, session.combatants["ann"]) == []
    assert _attacks(_bo_has_it(session), "bo") == []
