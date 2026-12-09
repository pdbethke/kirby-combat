"""Which Weapon Familiarity group each money weapon belongs to.

6E2 p.198: in a Heroic campaign a character using a weapon he has no Weapon
Familiarity with is -3 OCV with it. 6E1 p.94 sorts weapons into groups
(Small Arms) and kinds (Handguns); a familiarity with a group covers every
kind in it, and four kinds are free to everyone. kirby-cost reads what a
build is familiar with (`kirby_cost.engine.familiarity`); this module says
what each WEAPON is.

RULINGS (Peter, 2026-12-02):
  1. The group is STATED at the start of the fight, per fighter, for each of
     his money weapons (`weapons.money_attack_sources`: each top-level
     Equipment purchase that makes an attack, whatever its Focus), as HD's
     WF adder XMLID (``HANDGUNS``, ``RIFLES``,
     ``SHOTGUNS``, ``BLADES``...). It is never guessed from the weapon's name
     or its power. A MONEY fight in which any money weapon has no stated
     group refuses to step (`check_weapon_groups`, in
     `loop.run.check_fight_ready`), the stance `grips` and `money_gear.check_str_minimums`
     take.
  2. Familiarity applies to everyone firing a money weapon, its owner
     included (`money_gear.familiarity_ocv_delta`).

WHO STATES IT. The owner, once, in the start window (`WeaponGroupsStated`,
beside `GripsStated`). A held weapon keeps its owner's statement: the group
is a fact about the gun, and who holds it does not change it.

POINTS FIGHTS. A points-bought Focus is its owner's Power, bought with his
skill already in it, so nothing here applies. A statement in a POINTS fight
is refused, and `check_weapon_groups` is a no-op there.

ALTERNATIVE CONSIDERED: buying the group on the weapon itself (an adder on
the Equipment purchase). Rejected: HD has no such field, so an imported
build could never carry it, and an arsenal edit would be a licensed-data
change. A statement on the log, like grips, keeps the build as HD wrote it.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession


class WeaponGroupMissing(LookupError):
    """A money weapon in a MONEY fight whose group was never stated."""


class WeaponGroupWrong(ValueError):
    """A statement the fight cannot accept."""


@dataclass(frozen=True)
class WeaponGroup:
    """One money weapon and its WF adder XMLID. ``weapon_id`` is the
    `weapons.MoneyAttackSource.source_id`: the top-level Equipment
    purchase (a framework for its slots); for a takeable weapon focused on
    that purchase, its `weapons.Weapon.weapon_id` too."""

    weapon_id: str
    wf: str


#: (template path, mtime) -> its WEAPON_FAMILIARITY entry. A provider is
#: built once per template, not once per shot; keyed like kirby-cost's own
#: parse cache (`hdt_provider._parse_cached`), so an edited template is read
#: afresh.
_WF_TEMPLATES: dict[tuple[str, float], Any] = {}


def wf_template() -> Any:
    """The template's WEAPON_FAMILIARITY skill, read the way `hero_view`
    reads a template. Without a configured template kirby-cost raises
    `FileNotFoundError` naming ``KIRBY_COST_HDT``; a template without the
    skill raises here. Neither ever quietly skips the -3."""
    import os
    from pathlib import Path

    from kirby_cost.template.hdt_provider import HDTTemplateProvider

    raw = os.environ.get(HDTTemplateProvider.ENV_VAR)
    path = Path(raw) if raw else None
    key = ((str(path), path.stat().st_mtime)
           if path is not None and path.is_file() else None)
    if key is not None and key in _WF_TEMPLATES:
        return _WF_TEMPLATES[key]
    found = HDTTemplateProvider().get_template_data("WEAPON_FAMILIARITY")
    if found is None:
        raise LookupError("the configured template defines no WEAPON_FAMILIARITY "
                          "skill; a money fight cannot read Weapon Familiarity")
    if key is not None:
        _WF_TEMPLATES[key] = found
    return found


def wf_vocabulary() -> tuple[str, ...]:
    """Every WF adder XMLID the template defines, sorted: the groups a GM may
    state. `check_statement` validates against this same function, so a list
    shown to a caller and the engine's refusal cannot disagree."""
    from kirby_cost.engine.familiarity import wf_xmlids

    return tuple(sorted(wf_xmlids(wf_template())))


def check_statement(session: CombatSession, combatant_id: str,
                    groups: Iterable[WeaponGroup]) -> None:
    """Refuse a statement the fight cannot accept: one in a POINTS fight
    that tracks no real objects, a weapon that is not one of his money
    weapons or Real Weapons (`weapons.real_attack_sources`), a group HD does not define, one weapon
    stated twice, or a statement that leaves any of his money weapons out
    (a statement is made once, so a partial one could never be completed).
    Raises `WeaponGroupWrong`."""
    from kirby_combat.ending import is_money_fight, real_objects_on
    from kirby_combat.weapons import real_attack_sources

    if not is_money_fight(session) and not real_objects_on(session):
        raise WeaponGroupWrong(
            f"WeaponGroupsStated for {combatant_id!r} in a POINTS fight: "
            "groups are stated only for money gear, in a MONEY fight, or "
            "for Real Weapons, in a fight that tracks real objects")
    mine = {s.source_id: s
            for s in real_attack_sources(session, session.combatants[combatant_id])}
    known = set(wf_vocabulary())
    seen: set[str] = set()
    for group in groups:
        if group.weapon_id not in mine:
            raise WeaponGroupWrong(
                f"{combatant_id!r} has no money weapon {group.weapon_id!r}")
        if group.wf not in known:
            raise WeaponGroupWrong(
                f"{combatant_id!r}'s {group.weapon_id!r}: {group.wf!r} is not a "
                "Weapon Familiarity adder the template defines")
        if group.weapon_id in seen:
            raise WeaponGroupWrong(
                f"{combatant_id!r}'s {group.weapon_id!r} is stated twice")
        seen.add(group.weapon_id)
    missing = [s for sid, s in mine.items() if sid not in seen]
    if missing:
        named = ", ".join(f"{s.name!r} (id {s.source_id})" for s in missing)
        raise WeaponGroupWrong(
            f"{combatant_id!r}'s statement leaves out {named}: state every "
            "money weapon's group at once (6E2 p.198)")


def state_weapon_groups(session: CombatSession, combatant_id: str,
                        groups: tuple[WeaponGroup, ...]) -> CombatSession:
    """Put one fighter's weapon groups on the log (`WeaponGroupsStated`), as
    the fight starts."""
    import uuid
    from datetime import UTC, datetime

    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import WeaponGroupsStated, make_author_engine

    return apply_event(session, WeaponGroupsStated(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=datetime.now(UTC),
        author=make_author_engine(), combatant_id=combatant_id,
        groups=tuple(groups)))


def stated_groups(session: CombatSession, owner_id: str) -> dict[str, str]:
    """weapon id -> WF adder XMLID, as stated for him."""
    for event in session.event_log:
        if (getattr(event, "kind", None) == "WeaponGroupsStated"
                and event.combatant_id == owner_id):
            return {g.weapon_id: g.wf for g in event.groups}
    return {}


def group_of(session: CombatSession, owner_id: str, weapon_id: str) -> str:
    """The WF group stated for his weapon. Raises `WeaponGroupMissing`."""
    found = stated_groups(session, owner_id).get(weapon_id)
    if found is None:
        raise WeaponGroupMissing(
            f"{owner_id!r}'s money weapon {weapon_id!r} has no stated Weapon "
            "Familiarity group: state it with weapon_groups.state_weapon_groups "
            "as the fight starts")
    return found


def check_weapon_groups(session: CombatSession) -> None:
    """Refuse a MONEY fight, or one that tracks real objects, in which any
    fighter's money weapon or Real Weapon (`weapons.real_attack_sources`)
    has no stated group. Raises
    `WeaponGroupMissing` naming the fighter and the weapon. A no-op in a
    POINTS fight. Reads the WF template when there is a money weapon, so a
    template-less MONEY fight fails here, by name."""
    from kirby_combat.ending import is_money_fight, real_objects_on

    if not is_money_fight(session) and not real_objects_on(session):
        return
    from kirby_combat.weapons import real_attack_sources

    any_weapon = False
    for cid, combatant in session.combatants.items():
        stated = stated_groups(session, cid)
        for weapon in real_attack_sources(session, combatant):
            any_weapon = True
            if weapon.source_id not in stated:
                raise WeaponGroupMissing(
                    f"fighter {cid!r}: money weapon {weapon.name!r} (id "
                    f"{weapon.source_id}) has no stated Weapon Familiarity "
                    "group (6E2 p.198); state it as the fight starts")
    if any_weapon:
        wf_template()


__all__ = ["WeaponGroup", "WeaponGroupMissing", "WeaponGroupWrong",
           "check_weapon_groups", "group_of", "state_weapon_groups",
           "stated_groups", "wf_template", "wf_vocabulary"]
