"""Whose Charges a use comes out of, by what the Charges are bought on.

Peter's ruling, 2026-12-02 ("yes fix it"):

- A Power Framework's Charges (Multipower reserve, VPP pool, Elemental
  Control) are ONE supply for every slot (6E1 p.403; p.373 on a
  Multipower's overall Charges; Hero Designer's manual p.29 names Charges as
  the exception to its "the item's own modifier wins" rule).
- A List is Hero Designer's grouping of powers that share common modifiers
  (HD manual p.29). A common Charges modifier on a List applies to EACH item:
  every item has its own supply. Powers meant to share fuel buy an Endurance
  Reserve instead (6E1 p.373).
- A Compound Power is one power: its Charges are spent per use of the whole,
  so its parts draw on the Compound's supply.

Every character here is builder-built.
"""
from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fixtures.terms import POINTS_LAST_SIDE_STANDING_AUTO, terms_stated

from kirby_combat.charges import charge_pool, has_charges_left, spent_charges
from kirby_combat.hero_view import HeroCombatant
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.session.events import (
    ActionDeclared,
    ActionResolved,
    make_author_engine,
)
from kirby_combat.side import Side
from kirby_combat.synthetic import synthetic_combatant
from kirby_combat.template import RAW_SUPERHEROIC

_CHARS = [{"xmlid": x, "levels": 0} for x in (
    "STR", "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED", "REC", "OCV", "DCV")]
FOUR = {"id": "c", "xmlid": "CHARGES", "option_id": "FOUR"}
TWO = {"id": "c2", "xmlid": "CHARGES", "option_id": "TWO"}


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _blast(id_, name, parent=None, mods=()):
    out = {"id": id_, "xmlid": "ENERGYBLAST", "name": name, "levels": 4,
           "input": "ED", "modifiers": list(mods)}
    if parent:
        out["parent"] = parent
    return out


def _man(powers):
    from kirby_cost.io.build_json import build_from_json

    hero = build_from_json({
        "name": "Shooter", "template": "Main6E", "base_points": 400,
        "disad_points": 75, "experience": 0, "characteristics": _CHARS,
        "powers": powers, "skills": [], "perks": [], "talents": [],
        "disadvantages": [],
    })
    return replace(HeroCombatant.from_build(hero, id="l"), side=Side.named("a"))


def _fight(man):
    other = synthetic_combatant(id="o", name="o", spd=3, side=Side.named("b"))
    return terms_stated(CombatSession.create(
        id="s", combatants=[man, other], scene=None, template=RAW_SUPERHEROIC,
        dice_roller=None).start(), POINTS_LAST_SIDE_STANDING_AUTO)


def _fired(session, source_id, times=1):
    def base(seq):
        return {"id": str(uuid.uuid4()), "session_id": "s", "sequence": seq,
                "timestamp": datetime.now(UTC), "author": make_author_engine()}
    for _ in range(times):
        n = len(session.event_log)
        d = ActionDeclared(**base(n + 1), combatant_id="l", action_type="attack",
                           targets=["o"])
        r = ActionResolved(**base(n + 2), declaration_event_id=d.id,
                           result_payload={"kind": "attack",
                                           "power_source_id": source_id})
        session = replace(session, event_log=[*session.event_log, d, r])
    return session


def _power(man, name):
    from kirby_combat.parts import parts_of

    stack = list(man.hero.powers)
    while stack:
        p = stack.pop()
        if getattr(p, "name", None) == name:
            return p
        stack.extend(parts_of(p))
    raise AssertionError(name)


# ---------------------------------------------------------------- a List

def _list_of_two(charges=FOUR):
    return _man([
        {"id": "L", "xmlid": "LIST", "name": "Gadgets", "modifiers": [charges]},
        _blast("A", "Dart", parent="L"),
        _blast("B", "Flare", parent="L"),
    ])


def test_a_lists_charges_are_each_items_own():
    man = _list_of_two()
    dart, flare = _power(man, "Dart"), _power(man, "Flare")
    assert charge_pool(dart) == (str(dart.id), 4)
    assert charge_pool(flare) == (str(flare.id), 4)


def test_firing_one_list_item_does_not_spend_the_other():
    man = _list_of_two()
    dart, flare = _power(man, "Dart"), _power(man, "Flare")
    session = _fired(_fight(man), str(dart.id), times=4)
    spent = spent_charges(session, "l")
    assert not has_charges_left(dart, spent)
    assert has_charges_left(flare, spent)
    assert spent == {str(dart.id): 4}


def test_a_list_items_own_charges_still_win():
    man = _man([
        {"id": "L", "xmlid": "LIST", "name": "Gadgets", "modifiers": [FOUR]},
        _blast("A", "Dart", parent="L", mods=[TWO]),
    ])
    assert charge_pool(_power(man, "Dart")) == (str(_power(man, "Dart").id), 2)


def test_a_compound_in_a_list_is_one_item():
    """The List's Charges apply to the item, and the item is the whole
    Compound Power: its part draws on the Compound's own supply."""
    man = _man([
        {"id": "L", "xmlid": "LIST", "name": "Gadgets", "modifiers": [FOUR]},
        {"id": "K", "xmlid": "COMPOUNDPOWER", "name": "Kit", "parent": "L",
         "sub_powers": [{"xmlid": "ENERGYBLAST", "name": "Zap", "levels": 4,
                         "input": "ED"}]},
        _blast("B", "Flare", parent="L"),
    ])
    kit, zap = _power(man, "Kit"), _power(man, "Zap")
    assert charge_pool(zap) == (str(kit.id), 4)
    session = _fired(_fight(man), str(zap.id), times=4)
    spent = spent_charges(session, "l")
    assert not has_charges_left(zap, spent)
    assert has_charges_left(_power(man, "Flare"), spent)


# ------------------------------------------------------- the frameworks

@pytest.mark.parametrize("framework", [
    {"id": "F", "xmlid": "MULTIPOWER", "name": "Rifle", "base_cost": 60.0},
    {"id": "F", "xmlid": "VPP", "name": "Gadget Pool", "levels": 30},
    {"id": "F", "xmlid": "ELEMENTALCONTROL", "name": "Fire", "base_cost": 10.0},
], ids=["multipower", "vpp", "elemental_control"])
def test_a_frameworks_charges_are_one_supply(framework):
    man = _man([{**framework, "modifiers": [FOUR]},
                _blast("A", "Dart", parent="F"),
                _blast("B", "Flare", parent="F")])
    frame = man.hero.powers[0]
    dart, flare = _power(man, "Dart"), _power(man, "Flare")
    assert charge_pool(dart) == charge_pool(flare) == (str(frame.id), 4)
    session = _fired(_fired(_fight(man), str(dart.id), times=3), str(flare.id))
    spent = spent_charges(session, "l")
    assert spent == {str(frame.id): 4}
    assert not has_charges_left(dart, spent)
    assert not has_charges_left(flare, spent)


def test_a_compound_slot_draws_on_the_reserve():
    """A Compound Power bought as a slot: its part is two levels down
    (part -> Compound -> Multipower) and still draws on the reserve."""
    man = _man([
        {"id": "MP", "xmlid": "MULTIPOWER", "name": "Rifle", "base_cost": 60.0,
         "modifiers": [FOUR]},
        {"id": "K", "xmlid": "COMPOUNDPOWER", "name": "Kit", "parent": "MP",
         "sub_powers": [{"xmlid": "ENERGYBLAST", "name": "Zap", "levels": 4,
                         "input": "ED"}]},
        _blast("B", "Flare", parent="MP"),
    ])
    reserve = str(man.hero.powers[0].id)
    zap = _power(man, "Zap")
    assert charge_pool(zap) == (reserve, 4)
    session = _fired(_fight(man), str(zap.id), times=4)
    assert spent_charges(session, "l") == {reserve: 4}
    assert not has_charges_left(_power(man, "Flare"), spent_charges(session, "l"))


# --------------------------------------------------- a dispelled slot

def test_a_dispelled_slots_uses_stay_on_its_reserve():
    from kirby_combat.actions.dispel import HeroWithPowersOff

    man = _man([
        {"id": "MP", "xmlid": "MULTIPOWER", "name": "Rifle", "base_cost": 60.0,
         "modifiers": [FOUR]},
        _blast("A", "Dart", parent="MP"),
        _blast("B", "Flare", parent="MP"),
    ])
    reserve = str(man.hero.powers[0].id)
    dart = _power(man, "Dart")
    session = _fired(_fight(man), str(dart.id), times=3)
    assert spent_charges(session, "l") == {reserve: 3}
    off = replace(session.combatants["l"],
                  hero=HeroWithPowersOff(man.hero, frozenset({str(dart.id)}), ()))
    session = replace(session, combatants={**session.combatants, "l": off})
    assert spent_charges(session, "l") == {reserve: 3}


# ------------------------------------- one rule for counting and checking

def test_every_use_is_counted_under_the_key_that_is_checked():
    """`_pools_of` (where a use is counted) and `charge_pool` (what
    `has_charges_left` checks) agree for every purchase, at any depth."""
    from kirby_combat.charges import _pools_of
    from kirby_combat.parts import parts_of

    man = _man([
        {"id": "L", "xmlid": "LIST", "name": "Gadgets", "modifiers": [FOUR]},
        _blast("A", "Dart", parent="L"),
        {"id": "K", "xmlid": "COMPOUNDPOWER", "name": "Kit", "parent": "L",
         "sub_powers": [{"xmlid": "ENERGYBLAST", "name": "Zap", "levels": 4,
                         "input": "ED"}]},
        {"id": "MP", "xmlid": "MULTIPOWER", "name": "Rifle", "base_cost": 60.0,
         "modifiers": [FOUR]},
        _blast("S", "Slug", parent="MP"),
        {"id": "C", "xmlid": "COMPOUNDPOWER", "name": "Pack", "modifiers": [TWO],
         "sub_powers": [{"xmlid": "ENERGYBLAST", "name": "Bolt", "levels": 4,
                         "input": "ED"}]},
    ])
    pools = _pools_of(man)
    stack, checked = list(man.hero.powers), 0
    while stack:
        p = stack.pop()
        stack.extend(parts_of(p))
        pool = charge_pool(p)
        if pool is None:
            continue
        pid = str(p.id)
        assert pools.get(pid, pid) == pool[0], p.name
        checked += 1
    assert checked >= 6


def test_a_list_items_clips_are_the_lists():
    """6E1 p.371: the Clips adder rides on the Charges modifier, which the
    List carries; each item's supply comes in those clips."""
    from kirby_combat.charges import charge_carrier, clips_on

    clipped = {**FOUR, "adders": [{"xmlid": "CLIPS", "levels": 1,
                                   "base_cost": 0.0, "selected": True}]}
    man = _list_of_two(clipped)
    dart = _power(man, "Dart")
    assert charge_carrier(dart) is man.hero.powers[0]
    assert clips_on(charge_carrier(dart)) == 2


def test_a_spent_list_item_is_offered_its_own_fresh_clip():
    from kirby_combat.reload import reload_offers

    clipped = {**FOUR, "adders": [{"xmlid": "CLIPS", "levels": 1,
                                   "base_cost": 0.0, "selected": True}]}
    man = _list_of_two(clipped)
    dart = _power(man, "Dart")
    session = _fired(_fight(man), str(dart.id))
    offers = reload_offers(session, session.combatants["l"])
    assert [(o.action_id.split(":", 1)[1], o.power_name) for o in offers] == [
        (str(dart.id), "Dart")]
