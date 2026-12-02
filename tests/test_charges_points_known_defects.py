"""Two pre-existing defects in how a POINTS fight counts Charges, recorded.

The money-gear line (0.42.0) briefly changed how every fight maps a slot to
its Charges reserve. The final review ruled that a POINTS fight must count
exactly as it did before (Peter's constraint: nothing changes a POINTS
fight), so the new mapping applies only to money weapons in a MONEY fight
(`charges._money_weapon_pools`). What the old POINTS count gets wrong is
recorded here as STRICT xfails, for Peter to rule on, not fixed:

  (i)  6E1 p.409: a charged reserve's Charges are one supply for all its
       slots. A slot that has left his build in play (out of the identity
       it was bought for, 6E1 p.388, or Dispelled) is no longer mapped to
       its reserve, so the uses it fired drop out of the reserve's count
       while it is gone.
  (ii) A part of a Compound Power whose Charges are on the Compound never
       runs dry: `charges.charge_pool` reads a part's ``parent``, and a
       Compound's part is linked by ``main_power``.

Strict: when either is fixed the xfail fails, and this file is updated.
Every character is builder-built.
"""
from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from fixtures.terms import POINTS_LAST_SIDE_STANDING_AUTO, terms_stated

from kirby_combat.charges import has_charges_left, spent_charges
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


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _man(powers):
    from kirby_cost.io.build_json import build_from_json

    hero = build_from_json({
        "name": "Shooter", "template": "Main6E", "base_points": 400,
        "disad_points": 75, "experience": 0, "characteristics": _CHARS,
        "powers": powers, "skills": [], "perks": [], "talents": [],
        "disadvantages": [],
    })
    return replace(HeroCombatant.from_build(hero, id="l"), side=Side.named("a"))


def _points_fight(man):
    other = synthetic_combatant(id="o", name="o", spd=3, side=Side.named("b"))
    return terms_stated(CombatSession.create(
        id="s", combatants=[man, other], scene=None, template=RAW_SUPERHEROIC,
        dice_roller=None).start(), POINTS_LAST_SIDE_STANDING_AUTO)


def _fired(session, source_id):
    def base(seq):
        return {"id": str(uuid.uuid4()), "session_id": "s", "sequence": seq,
                "timestamp": datetime.now(UTC), "author": make_author_engine()}
    n = len(session.event_log)
    d = ActionDeclared(**base(n + 1), combatant_id="l", action_type="attack",
                       targets=["o"])
    r = ActionResolved(**base(n + 2), declaration_event_id=d.id,
                       result_payload={"kind": "attack",
                                       "power_source_id": source_id})
    return replace(session, event_log=[*session.event_log, d, r])


@pytest.mark.xfail(strict=True, reason=(
    "pre-existing POINTS defect (i), recorded 2026-12-02 by the money-gear "
    "final review: a reserve slot out of his build in play drops its past "
    "uses from the reserve's count (charges._pools_of reads build_in_play)"))
def test_a_slot_out_of_identity_keeps_its_uses_on_the_reserve():
    man = _man([
        {"id": "MP", "xmlid": "MULTIPOWER", "name": "Rifle", "base_cost": 60.0,
         "modifiers": [FOUR]},
        {"id": "S1", "xmlid": "ENERGYBLAST", "name": "Hero Setting", "levels": 8,
         "input": "ED", "parent": "MP", "modifiers": [{"xmlid": "OIHID"}]},
        {"id": "S2", "xmlid": "ENERGYBLAST", "name": "Kill Setting", "levels": 8,
         "input": "ED", "parent": "MP"},
    ])
    slots = {a.name: str(a.source_id) for a in man.attacks}
    reserve = man.attacks[0].charge_pool
    session = _points_fight(man)
    session = _fired(_fired(session, slots["Hero Setting"]), slots["Hero Setting"])
    session = _fired(session, slots["Kill Setting"])
    assert spent_charges(session, "l") == {reserve: 3}   # in his Hero ID
    session.combatants["l"].state.in_hero_id = False
    assert spent_charges(session, "l") == {reserve: 3}   # the uses are gone


@pytest.mark.xfail(strict=True, reason=(
    "pre-existing POINTS defect (ii), recorded 2026-12-02 by the money-gear "
    "final review: a Compound Power's part never runs dry when the Charges "
    "are on the Compound (charges.charge_pool reads parent, not main_power)"))
def test_a_compound_part_runs_dry_with_its_compound():
    man = _man([
        {"id": "C", "xmlid": "COMPOUNDPOWER", "name": "Kit", "modifiers": [FOUR],
         "sub_powers": [{"xmlid": "ENERGYBLAST", "name": "Zap", "levels": 4,
                         "input": "ED"}]},
    ])
    (zap,) = man.attacks
    session = _points_fight(man)
    for _ in range(4):
        session = _fired(session, str(zap.source_id))
    part = man.hero.powers[0].powers[0]
    assert not has_charges_left(part, spent_charges(session, "l"))
