"""Which Weapon Familiarity group each money weapon belongs to.

6E2 p.200: in a Heroic campaign a character using a weapon he has no Weapon
Familiarity with is -3 OCV with it. 6E1 p.96 sorts weapons into groups
(Small Arms) and kinds (Handguns); a familiarity with a group covers every
kind in it, and four kinds are free to everyone. kirby-cost reads what a
build is familiar with (`kirby_cost.engine.familiarity`); this module says
what each WEAPON is.

RULINGS (Peter, 2026-12-02):
  1. The group is STATED at the start of the fight, per fighter, for each of
     his money weapons, as HD's WF adder XMLID (``HANDGUNS``, ``RIFLES``,
     ``SHOTGUNS``, ``BLADES``...). It is never guessed from the weapon's name
     or its power. A MONEY fight in which any money weapon has no stated
     group refuses to step (`check_weapon_groups`, beside `terms_of` in
     `loop/run.py`), the stance `grips` and `money_gear.check_str_minimums`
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
    """One money weapon (its purchase id) and its WF adder XMLID."""

    weapon_id: str
    wf: str


def wf_template() -> Any:
    """The template's WEAPON_FAMILIARITY skill, read the way `hero_view`
    reads a template. Without a configured template kirby-cost raises
    `FileNotFoundError` naming ``KIRBY_COST_HDT``; a template without the
    skill raises here. Neither ever quietly skips the -3."""
    from kirby_cost.template.hdt_provider import HDTTemplateProvider

    found = HDTTemplateProvider().get_template_data("WEAPON_FAMILIARITY")
    if found is None:
        raise LookupError("the configured template defines no WEAPON_FAMILIARITY "
                          "skill; a money fight cannot read Weapon Familiarity")
    return found


def _is_money_fight(session: CombatSession) -> bool:
    from kirby_cost.builder import GearEconomy

    from kirby_combat.ending import gear_economy

    return gear_economy(session) is GearEconomy.MONEY


def check_statement(session: CombatSession, combatant_id: str,
                    groups: Iterable[WeaponGroup]) -> None:
    """Refuse a statement the fight cannot accept: one in a POINTS fight, a
    weapon that is not one of his money weapons, a group HD does not define,
    or one weapon stated twice. Raises `WeaponGroupWrong`."""
    from kirby_cost.engine.familiarity import wf_xmlids

    from kirby_combat.weapons import money_weapons

    if not _is_money_fight(session):
        raise WeaponGroupWrong(
            f"WeaponGroupsStated for {combatant_id!r} in a POINTS fight: "
            "groups are stated only for money gear, in a MONEY fight")
    mine = {w.weapon_id for w in money_weapons(session.combatants[combatant_id])}
    known = wf_xmlids(wf_template())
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
    """Refuse a MONEY fight in which any fighter's money weapon has no stated
    group. Raises `WeaponGroupMissing` naming the fighter and the weapon. A
    no-op in a POINTS fight. Reads the WF template when there is a money
    weapon, so a template-less MONEY fight fails here, by name."""
    if not _is_money_fight(session):
        return
    from kirby_combat.weapons import money_weapons

    any_weapon = False
    for cid, combatant in session.combatants.items():
        stated = stated_groups(session, cid)
        for weapon in money_weapons(combatant):
            any_weapon = True
            if weapon.weapon_id not in stated:
                raise WeaponGroupMissing(
                    f"fighter {cid!r}: money weapon {weapon.name!r} (id "
                    f"{weapon.weapon_id}) has no stated Weapon Familiarity "
                    "group (6E2 p.200); state it as the fight starts")
    if any_weapon:
        wf_template()


__all__ = ["WeaponGroup", "WeaponGroupMissing", "WeaponGroupWrong",
           "check_weapon_groups", "group_of", "state_weapon_groups",
           "stated_groups", "wf_template"]
