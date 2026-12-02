"""Weapon Familiarity for hand-built test fights (6E2 p.200, 6E1 p.96).

A MONEY fight refuses to step until every money weapon's WF group is stated
(`kirby_combat.weapon_groups`; Peter's ruling, 2026-12-02), and a man with
no familiarity covering it is -3 OCV with it. Tests written before that
ruling state their groups here, by weapon name, and buy the familiarity
through kirby-cost's builder when they need the -3 kept out of a number.
"""
from __future__ import annotations

from kirby_combat import weapons as W
from kirby_combat.weapon_groups import WeaponGroup, state_weapon_groups


def wf_skills(*picks) -> list[dict]:
    """The build doc's ``skills`` list holding one Weapon Familiarity with
    ``picks`` (kirby-cost `Pick` / `NestedPick`), bought through the builder
    on the Heroic template."""
    from kirby_cost.builder import Kind, Purchase, Template, apply, buy, new_build
    from kirby_cost.template.hdt_provider import HDTTemplateProvider

    provider = HDTTemplateProvider()
    heroic = provider.for_template(Template.HEROIC.value)
    doc = new_build(Template.HEROIC, template_provider=provider, name="wf",
                    base_points=175, disad_points=0, experience=0)
    purchase = Purchase(Kind.SKILL, "WEAPON_FAMILIARITY", 0, "wf", None,
                        tuple(picks), (), None)
    return apply(doc, [buy(doc, purchase, template=heroic)])["skills"]


def wf_group(xmlid: str) -> list[dict]:
    """WF with a whole group (``SMALLARMS``): every kind under it."""
    from kirby_cost.builder import Pick
    return wf_skills(Pick(xmlid, 0, None))


def wf_kind(group: str, xmlid: str) -> list[dict]:
    """WF with one kind (``HANDGUNS`` under ``SMALLARMS``)."""
    from kirby_cost.builder import NestedPick, Pick
    return wf_skills(NestedPick(group, 0, None, picks=(Pick(xmlid, 0, None),)))


def groups_stated(session, by_name: dict[str, str]):
    """``session`` with every fighter's money weapons' groups stated
    (`weapons.money_attack_sources`: Equipment that makes an attack), each
    looked up by the weapon's name in ``by_name`` (a weapon it does not
    name raises KeyError: no group is assumed)."""
    for cid, combatant in session.combatants.items():
        groups = tuple(WeaponGroup(w.source_id, by_name[w.name])
                       for w in W.money_attack_sources(combatant))
        session = state_weapon_groups(session, cid, groups)
    return session
