"""A Compound Power bought as a Multipower slot follows the split.

6E1 p.402-404: a Multipower slot holds the points its split gives it, and a
slot holding none is off. 6E1 p.119: a Compound Power is two or more powers
bought as one. kirby-cost prices a Compound slot only as bought: it has no
ladder (`kirby_cost.engine.allocation.shares`: "A slot with no steps (Skill
Levels, a Compound Power) is on as bought"), so like any slot kirby-cost
cannot ladder (controller ruling R9) it takes 0 or its full Active Points,
and `framework._check_split` refuses a share in between.

What was wrong: the slot is not itself an attack or a defense, so the
readers that price a slot by its kind (`HeroCombatant._fitted`, the attack
walk) read its PARTS as bought whatever the split. Switched off, its Blast
was still on the menu; and a rebuilt combatant's slot effect held nothing
of its parts, so rebuilt he kept its Blast and its Resistant Protection at
any split.

Hand-built, the Multipower ("Tricks", reserve 60) holds two variable
slots: "Shellblast", a Compound Power of a Blast 6d6 ("Zap", 30 Active
Points) and Resistant Protection 5 PD / 5 ED ("Shell", 15), 45 in all; and
a Blast 4d6 ("Bolt", 20). kirby-cost's builder cannot write a Compound slot
(`MultipowerPurchase` slots are single `Purchase`s), so the build doc is
written as HD writes one: the COMPOUNDPOWER names the Multipower as its
``parent`` and carries its parts as ``sub_powers``.
"""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from tests.corpus import require_template

_CHARS = ("STR", "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED",
          "REC", "OCV", "DCV")


def _man():
    return _man_with_parts([])


def _man_with_parts(more_parts: list[dict]):
    """`_man`, with ``more_parts`` added to Shellblast after Zap and Shell."""
    from kirby_cost.io.build_json import build_from_json

    from kirby_combat.hero_view import HeroCombatant

    require_template()
    hero = build_from_json({
        "name": "t", "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0,
        "characteristics": [{"xmlid": x, "levels": 0} for x in _CHARS],
        "powers": [
            {"id": "990901", "xmlid": "MULTIPOWER", "name": "Tricks",
             "base_cost": 60.0},
            {"id": "990902", "xmlid": "COMPOUNDPOWER", "name": "Shellblast",
             "base_cost": 0.0, "parent": "990901", "ultra_slot": False,
             "sub_powers": [
                 {"id": "990903", "xmlid": "ENERGYBLAST", "name": "Zap",
                  "levels": 6, "input": "ED"},
                 {"id": "990904", "xmlid": "FORCEFIELD", "name": "Shell",
                  "levels": 10, "pd_levels": 5, "ed_levels": 5},
                 *more_parts,
             ]},
            {"id": "990905", "xmlid": "ENERGYBLAST", "name": "Bolt",
             "levels": 4, "input": "ED", "parent": "990901",
             "ultra_slot": False},
        ],
        "skills": [], "perks": [], "talents": [], "martial_arts": [],
        "disadvantages": [], "equipment": []})
    return HeroCombatant.from_build(hero, id="t")


def _rebuilt(man):
    from kirby_combat.serialization import from_dict, to_dict

    return from_dict(json.loads(json.dumps(to_dict(man))))


def _split(man, *, shellblast: int, bolt: int):
    (fw,) = man.framework_view()
    ids = {sl.name: sl.slot_id for sl in fw.slots}
    return replace(man, state=replace(man.state, slot_points={
        fw.framework_id: {ids["Shellblast"]: shellblast, ids["Bolt"]: bolt}}))


@pytest.mark.parametrize("shellblast,bolt,attacks,resistant", [
    (45, 0, [("Zap", 6)], (5, 5)),          # the Compound on in full
    (0, 20, [("Bolt", 4)], (0, 0)),         # the Compound off: no Zap, no Shell
    (45, 15, [("Zap", 6), ("Bolt", 3)], (5, 5)),
])
def test_the_compound_slot_is_on_or_off_with_its_parts(
        shellblast, bolt, attacks, resistant):
    live = _split(_man(), shellblast=shellblast, bolt=bolt)
    for who in (live, _rebuilt(live), _rebuilt(_rebuilt(live))):
        assert [(a.name, a.damage_dice) for a in who.attacks] == attacks
        s = who.combat_stats()
        assert (s.rpd, s.red) == resistant
        assert [d.name for d in who.defense_view()] == (
            ["Shell"] if resistant != (0, 0) else [])


def test_a_compound_slot_takes_no_share_between_off_and_full():
    """No ladder, so no part-share (6E1 p.402-404, ruling R9): the split
    is refused by name rather than read as on or off."""
    from kirby_combat.framework import validate_split

    man = _man()
    (fw,) = man.priced_framework_view()
    ids = {sl.name: sl.slot_id for sl in fw.slots}
    with pytest.raises(ValueError, match="Shellblast.*cannot be split"):
        validate_split(fw, {ids["Shellblast"]: 25, ids["Bolt"]: 0})


def test_a_compound_parts_attack_is_in_its_slot():
    """Fix round 1, M8. Slot rules (the split's END, Lockout, one slot a
    Phase) key on the attack's ``slot_id``/``framework_id``. A Compound
    part's parent is the compound, not the framework, so its attack had an
    empty ``slot_id`` and no slot rule saw it as the Multipower's. It now
    carries its slot's, live and rebuilt."""
    live = _split(_man(), shellblast=45, bolt=15)
    (fw,) = live.framework_view()
    ids = {sl.name: sl.slot_id for sl in fw.slots}
    for who in (live, _rebuilt(live)):
        zap = next(a for a in who.attacks if a.name == "Zap")
        assert zap.slot_id == ids["Shellblast"]
        assert zap.framework_id == fw.framework_id


def test_the_framework_view_shows_a_compound_slot_whole():
    """Re-review N2. After M8 every attack part of a Compound slot carries
    the slot's id, and the framework view kept one attack per slot id, so a
    slot with two attack parts showed only the last (6E1 p.119: a Compound
    Power is all its powers at once). The view carries every attack part,
    in the order they are written, live and rebuilt, and the page's slot
    line names each."""
    from kirby_combat.brief_detail import framework_lines

    sear = {"id": "990906", "xmlid": "ENERGYBLAST", "name": "Sear",
            "levels": 2, "input": "ED"}
    live = _split(_man_with_parts([sear]), shellblast=55, bolt=0)
    for who in (live, _rebuilt(live)):
        (fw,) = who.framework_view()
        slot = next(sl for sl in fw.slots if sl.name == "Shellblast")
        assert slot.kind == "attack"
        assert [(a.name, a.damage_dice) for a in slot.attacks] == [
            ("Zap", 6), ("Sear", 2)]
        bolt = next(sl for sl in fw.slots if sl.name == "Bolt")
        assert [a.name for a in bolt.attacks] == ["Bolt"]
    from types import SimpleNamespace

    page = framework_lines(SimpleNamespace(actor=live, menu=[]))
    line = next(ln for ln in page if "Shellblast" in ln)
    assert "Zap 6d6 normal as bought" in line and "Sear 2d6 normal as bought" in line


def test_a_slot_recorded_with_one_attack_is_refused_by_name():
    """A snapshot from before 0.44.0 carries `attack`, not `attacks`: it is
    refused, not read as a slot that attacks nobody (old fights are
    disposable, Peter 2026-12-03)."""
    from kirby_combat.serialization import from_dict, to_dict
    from kirby_combat.serialization.from_dict import FightPredates044

    data = json.loads(json.dumps(to_dict(_split(_man(), shellblast=45, bolt=15))))

    def _old(node):
        if isinstance(node, dict):
            if "attacks" in node and "steps" in node:
                atks = node.pop("attacks")
                node["attack"] = atks[-1] if atks else None
            for v in node.values():
                _old(v)
        elif isinstance(node, list):
            for v in node:
                _old(v)

    _old(data)
    with pytest.raises(FightPredates044, match="attacks"):
        from_dict(data)
