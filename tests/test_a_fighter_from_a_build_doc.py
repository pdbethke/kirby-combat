"""A fighter from a stored build doc: `hero_combatant_from_build_doc`.

Lifted from kirby-api's `builds/combatant_loader.py` (plan 3, ruling R8). A
fight is rebuilt from the build doc pinned on its participant row, so the
door from a doc to a combatant belongs to the engine, not to a service.
Unlike kirby-api's version it takes the combatant's ``id`` as required (no
name slug, no fallback id). As before, the fighter is costed against
kirby-cost's configured template (``KIRBY_COST_HDT``).

The compound-part tests are ported from kirby-api
`tests/builds/test_compound_part_ids.py`. kirby-combat names an attack by its
power's id, and a Compound Power's parts once came out of the stored doc
with no id, so every rebuild gave a part a fresh load-order counter and a
chosen part could not be found again. Ravel's Multipower holds two Compound
Powers.

Ravel only (the owner's own character), from the suite's build docs.
"""
from __future__ import annotations

import pytest
from kirby_dice import RandomRoller

from kirby_combat import hero_combatant_from_build_doc, state_view
from kirby_combat.hero_view import HeroCombatant
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.template import CombatTemplate
from tests.corpus import (
    require_authored,
    require_authored_doc,
    require_template,
)


def _in_a_fight(combatant) -> CombatSession:
    return CombatSession.create(
        id="s", combatants=[combatant], scene=None,
        template=CombatTemplate.default_6e_superheroic(),
        dice_roller=RandomRoller(seed=1),
    )


def _compound_parts(doc):
    return [sp for p in doc["powers"] for sp in p.get("sub_powers", [])]


#: Ravel's sheet, worked by hand from his .hdc (6E bases plus the levels he
#: bought): BODY 10+8, STUN 20+30, END 20+40, SPD 2+3, DEX 10+9 (Enhanced
#: Reflexes). Stated here, not read through kirby-cost, so a defect shared
#: by the door and the loaded build cannot pass both sides of the round trip.
RAVEL_ON_HIS_SHEET = {
    "name": "Ravel, The Unmade Man", "max_body": 18, "max_stun": 50, "max_end": 60,
    "spd": 5, "dex": 19,
}


def test_ravel_from_his_build_doc_has_the_numbers_on_his_sheet():
    doc = require_authored_doc("Ravel")
    [view] = state_view(_in_a_fight(hero_combatant_from_build_doc(doc, id="ravel"))).combatants
    assert {k: getattr(view, k) for k in RAVEL_ON_HIS_SHEET} == RAVEL_ON_HIS_SHEET
    assert (view.current_body, view.current_stun, view.current_end) == (18, 50, 60)


def test_ravel_from_his_build_doc_matches_his_loaded_build_on_every_viewed_field():
    """Every field `state_view` shows, and the attacks by id."""
    doc = require_authored_doc("Ravel")
    from_doc = hero_combatant_from_build_doc(doc, id="ravel")
    loaded = HeroCombatant.from_build(require_authored("Ravel"), id="ravel")

    assert state_view(_in_a_fight(from_doc)) == state_view(_in_a_fight(loaded))
    assert [a.source_id for a in from_doc.attacks] == [a.source_id for a in loaded.attacks]
    assert from_doc.combat_stats() == loaded.combat_stats()


def test_the_id_is_the_callers():
    doc = require_authored_doc("Ravel")
    fighter = hero_combatant_from_build_doc(doc, id="participant-7")
    assert fighter.id == "participant-7"


def test_the_id_is_required():
    with pytest.raises(TypeError, match="id"):
        hero_combatant_from_build_doc({})


def test_a_malformed_doc_is_refused_naming_the_fighter():
    require_template()
    with pytest.raises(ValueError, match="'participant-7'"):
        hero_combatant_from_build_doc({"name": "nobody"}, id="participant-7")


def test_every_compound_part_in_the_doc_has_an_id():
    parts = _compound_parts(require_authored_doc("Ravel"))
    assert parts, "fixture: Ravel carries a Compound Power"
    assert all(sp.get("id") for sp in parts)


def test_two_rebuilds_name_every_attack_the_same():
    doc = require_authored_doc("Ravel")
    first = hero_combatant_from_build_doc(doc, id="b")
    second = hero_combatant_from_build_doc(doc, id="b")
    assert [a.source_id for a in first.attacks] == [a.source_id for a in second.attacks]
