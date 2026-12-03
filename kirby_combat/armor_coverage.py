"""Armor covers what it covers (6E1 p.394, 6E2 p.110), MONEY fights.

Partial armor is bought with the Requires A Roll Limitation (6E1 p.394).
With Hit Locations off, its roll is made against every attack that hits
him, and if it fails the armor gives no defense against that attack. With
Hit Locations on, defenses work by location instead (sectional defenses,
6E2 p.110): the armor counts against a hit on a location it covers and not
otherwise.

RULINGS:
  * RULING (Peter, 2026-12-03), on 6E2 p.110: coverage is STATED at the
    start of the fight, per fighter, by location name, the names of the Hit
    Location table (`tables.HIT_LOCATION_ROLL`). kirby-arsenal's armor
    covers Chest, Stomach and Vitals. A MONEY fight that uses Hit Locations
    for a fighter refuses to step until each of his rolled money defenses
    has its coverage stated (`check_armor_coverage`, in
    `loop.run.check_fight_ready`), the stance `weapon_groups` takes.
  * RULING (controller, 2026-12-03), on 6E2 p.111: a placed shot's location
    counts the same as a rolled one.
  * MONEY fights only (controller ruling R2, 2026-12-02, the money-gear
    stance). A POINTS fight's Requires A Roll defense is read as it always
    was, as a whole defense, and no roll is drawn (a known limit).

WHICH DEFENSES. A money defense that needs this: a purchase in his Equipment
(money gear, `weapons.Weapon.money`) that is a defense power
(`hero_view._DEFENSE_XMLIDS`: Resistant Protection and the rest) and carries
REQUIRESASKILLROLL. Its number is the modifier's option, which HD and
kirby-arsenal write as the roll itself ("10" is 10-); an option that is not
a number (HD's Skill, Characteristic, PER and Attack roll options) is not
built and raises `ArmorRollUnreadable`, at fight start.

WHO STATES IT. The owner, once, in the start window (`ArmorCoverageStated`,
beside `GripsStated` and `WeaponGroupsStated`). A held money defense (a
shield in another man's hand, `held_gear`) keeps its owner's statement:
what it covers is a fact about the object.

WHERE IT ACTS. `actions/recording.resolve_attack_in_session`, the door every
attack that does damage takes: once the pure resolver says the attack hit
and where (`AttackResult.location`), `armor_on_hit` asks `covered` for each
rolled money defense he has on, drawing its 3d6 from the fight's roller when
Hit Locations are off (`DiceValues.armor`, one total per defense, in
source-id order, so a replay reads the same dice off the row). A defense
that does not count is switched off for that one hit, the way a Dispel
switches a power off (`actions.dispel.HeroWithPowersOff`), and the pure
resolver is asked again with the same dice (the Roll With the Punch
pattern).

ALTERNATIVE CONSIDERED: passing the location into `compute_defense` and
leaving the item out there (the plan's sketch). Rejected: `compute_defense`
holds no session and a `DefenseItem` carries no source id, and Resistant
Protection reaches the defense totals TWICE, through `combat_stats` (its
rPD/rED, `hero_view.defence_terms`) and through `defense_view`'s items. A
filter on the items alone would leave the vest's rPD in the totals. The
per-hit sheet without the vest is read by every reader of his defenses,
consistently.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from kirby_combat.tables import HIT_LOCATION_ROLL

if TYPE_CHECKING:
    from kirby_combat.models import AttackInput, AttackResult
    from kirby_combat.session.combat_session import CombatSession

#: The location names a statement may use: the Hit Location table's (6E2
#: p.110). A grouped shot (HeadShot, BodyShot...) names no one location.
LOCATIONS = frozenset(HIT_LOCATION_ROLL.values())

#: Requires A Roll is rolled on 3d6, at or under its number (6E1 p.394).
_ROLL_DICE = 3


class ArmorCoverageMissing(LookupError):
    """A rolled money defense in a fight using Hit Locations for him, with
    no stated coverage."""


class ArmorCoverageWrong(ValueError):
    """A statement the fight cannot accept."""


class ArmorRollUnreadable(ValueError):
    """A Requires A Roll whose option is not a roll number."""


@dataclass(frozen=True)
class ArmorCoverage:
    """One money defense and the Hit Locations it covers. ``source_id`` is
    the defense purchase's id in its owner's build."""

    source_id: str
    locations: tuple[str, ...]


@dataclass(frozen=True)
class RolledDefense:
    """A money defense with Requires A Roll, as one man has it on now.

    ``source_id`` is the purchase's id as HE reads it: his own, or
    ``"<owner>/<id>"`` for one in his hand (`held_gear.held_id`)."""

    source_id: str
    name: str
    #: The roll it needs, 3d6 at or under (6E1 p.394).
    needed: int


# ---------------------------------------------------------------------------
# Reading the build
# ---------------------------------------------------------------------------

def _name(purchase: Any) -> str:
    for attr in ("name", "alias", "xmlid"):
        value = getattr(purchase, attr, None)
        if value:
            return str(value)
    return str(getattr(purchase, "id", "defense"))


def roll_needed(purchase: Any) -> int:
    """The roll ``purchase``'s Requires A Roll asks for: its option's
    number ("10" is 10-, 6E1 p.394). Raises `ArmorRollUnreadable` naming
    the purchase and what it found when the option is not a number (HD's
    Skill/Characteristic/PER/Attack roll options are not built here), and
    `LookupError` when it has no Requires A Roll."""
    from kirby_cost.model.modifiers import find_modifier

    mod = find_modifier(purchase, "REQUIRESASKILLROLL")
    if mod is None:
        raise LookupError(f"{_name(purchase)!r} has no Requires A Roll")
    option = getattr(mod, "_selected_option", None)
    found = getattr(option, "xmlid", None) or getattr(mod, "option_id", None)
    text = str(found).strip() if found is not None else ""
    if not text.isdigit():
        raise ArmorRollUnreadable(
            f"{_name(purchase)!r} (id {getattr(purchase, 'id', None)}): its "
            f"Requires A Roll option is {found!r}, not a roll number; only a "
            "numbered roll (8- to 14-) is read (6E1 p.394)")
    return int(text)


def _source_order(source_id: str) -> tuple:
    """Source-id order: kirby-cost's numeric ids by number, then any
    namespaced id of a held purchase by its text."""
    return (not source_id.isdigit(), int(source_id) if source_id.isdigit() else 0,
            source_id)


def _rolled_in(purchases: Iterable[Any], *, in_hero_id: bool) -> list[Any]:
    from kirby_cost.model.modifiers import find_modifier

    from kirby_combat.hero_view import _DEFENSE_XMLIDS
    from kirby_combat.identity import in_play
    from kirby_combat.money_gear import _walk

    out = []
    for p in _walk(purchases):
        if getattr(p, "id", None) in (None, ""):
            continue
        if not in_play(p, in_hero_id=in_hero_id):
            continue
        if ((getattr(p, "xmlid", None) or "").upper() in _DEFENSE_XMLIDS
                and find_modifier(p, "REQUIRESASKILLROLL") is not None):
            out.append(p)
    return sorted(out, key=lambda p: _source_order(str(p.id)))


def owned_purchases(combatant: Any) -> list[Any]:
    """His own money defenses with Requires A Roll, off his build as bought
    (`dispel.original_hero`), in source-id order. Empty for a combatant with
    no build (a MONEY fight refuses a snapshot-rebuilt one,
    `money_gear.check_builds_present`)."""
    from kirby_combat.actions.dispel import original_hero

    if getattr(combatant, "snapshot", None) is not None:
        return []
    state, hero = getattr(combatant, "state", None), getattr(combatant, "hero", None)
    if state is None or hero is None:
        return []
    return _rolled_in(getattr(original_hero(hero), "equipment", None),
                      in_hero_id=state.in_hero_id)


def _worn_purchases(combatant: Any) -> list[Any]:
    if getattr(combatant, "snapshot", None) is not None:
        return []
    state, hero = getattr(combatant, "state", None), getattr(combatant, "hero", None)
    if state is None or hero is None:
        return []
    return _rolled_in(getattr(hero, "equipment", None), in_hero_id=state.in_hero_id)


def worn(combatant: Any) -> list[RolledDefense]:
    """The rolled money defenses he has on NOW: his own still with him (not
    Disarmed off him), and other men's in his hand (`held_gear`), in
    source-id order. Reads each roll (`ArmorRollUnreadable`); ask it only
    in a MONEY fight."""
    return [RolledDefense(source_id=str(p.id), name=_name(p), needed=roll_needed(p))
            for p in _worn_purchases(combatant)]


# ---------------------------------------------------------------------------
# The statement
# ---------------------------------------------------------------------------

def stated_coverage(session: CombatSession, owner_id: str) -> dict[str, tuple[str, ...]]:
    """defense id -> the locations it covers, as stated for its owner."""
    for event in session.event_log:
        if (getattr(event, "kind", None) == "ArmorCoverageStated"
                and event.combatant_id == owner_id):
            return {c.source_id: tuple(c.locations) for c in event.coverage}
    return {}


def check_statement(session: CombatSession, combatant_id: str,
                    coverage: Iterable[ArmorCoverage]) -> None:
    """Refuse a statement the fight cannot accept, by name
    (`ArmorCoverageWrong`): one in a POINTS fight; one for a fighter the
    fight does not use Hit Locations for (his armor rolls instead, 6E1
    p.394); a defense that is not one of his rolled money defenses; a
    location the Hit Location table does not name (6E2 p.110), or none; one
    defense stated twice; and a statement leaving any of his rolled money
    defenses out (it is made once, so a partial one could never be
    completed)."""
    from kirby_combat.ending import is_money_fight
    from kirby_combat.resolution.hit_location import uses_hit_locations

    if not is_money_fight(session):
        raise ArmorCoverageWrong(
            f"ArmorCoverageStated for {combatant_id!r} in a POINTS fight: "
            "coverage is stated only for money armor, in a MONEY fight")
    combatant = session.combatants[combatant_id]
    if not uses_hit_locations(session.template, combatant):
        raise ArmorCoverageWrong(
            f"ArmorCoverageStated for {combatant_id!r}: this fight does not use "
            "Hit Locations for him, so his armor rolls against each attack "
            "instead (6E1 p.394)")
    mine = {str(p.id): p for p in owned_purchases(combatant)}
    seen: set[str] = set()
    for item in coverage:
        if item.source_id not in mine:
            raise ArmorCoverageWrong(
                f"{combatant_id!r} has no money defense with Requires A Roll "
                f"{item.source_id!r}")
        if not item.locations:
            raise ArmorCoverageWrong(
                f"{combatant_id!r}'s {_name(mine[item.source_id])!r} covers no "
                "location")
        unknown = [loc for loc in item.locations if loc not in LOCATIONS]
        if unknown:
            raise ArmorCoverageWrong(
                f"{combatant_id!r}'s {_name(mine[item.source_id])!r}: {unknown!r} "
                f"is not a Hit Location (6E2 p.110); one of {sorted(LOCATIONS)}")
        if item.source_id in seen:
            raise ArmorCoverageWrong(
                f"{combatant_id!r}'s {_name(mine[item.source_id])!r} is stated twice")
        seen.add(item.source_id)
    missing = [p for sid, p in mine.items() if sid not in seen]
    if missing:
        named = ", ".join(f"{_name(p)!r} (id {p.id})" for p in missing)
        raise ArmorCoverageWrong(
            f"{combatant_id!r}'s statement leaves out {named}: state every "
            "rolled money defense's coverage at once (6E2 p.110)")


def state_armor_coverage(session: CombatSession, combatant_id: str,
                         coverage: tuple[ArmorCoverage, ...]) -> CombatSession:
    """Put one fighter's armor coverage on the log (`ArmorCoverageStated`),
    as the fight starts."""
    import uuid
    from datetime import UTC, datetime

    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import ArmorCoverageStated, make_author_engine

    return apply_event(session, ArmorCoverageStated(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=datetime.now(UTC),
        author=make_author_engine(), combatant_id=combatant_id,
        coverage=tuple(coverage)))


def check_armor_coverage(session: CombatSession) -> None:
    """Refuse a MONEY fight that cannot read its armor, before it steps:
    a rolled money defense whose roll cannot be read (`ArmorRollUnreadable`),
    or, for a fighter the fight uses Hit Locations for
    (`hit_location.uses_hit_locations`), one with no stated coverage
    (`ArmorCoverageMissing`, naming the fighter and the armor). A no-op in a
    POINTS fight."""
    from kirby_combat.ending import is_money_fight
    from kirby_combat.resolution.hit_location import uses_hit_locations

    if not is_money_fight(session):
        return
    for cid, combatant in session.combatants.items():
        owned = owned_purchases(combatant)
        if not owned:
            continue
        for p in owned:
            try:
                roll_needed(p)
            except ArmorRollUnreadable as err:
                raise ArmorRollUnreadable(f"fighter {cid!r}: {err}") from None
        if not uses_hit_locations(session.template, combatant):
            continue
        stated = stated_coverage(session, cid)
        for p in owned:
            if str(p.id) not in stated:
                raise ArmorCoverageMissing(
                    f"fighter {cid!r}: money armor {_name(p)!r} (id {p.id}) has "
                    "Requires A Roll and no stated coverage; this fight uses Hit "
                    "Locations for him, so state which locations it covers as "
                    "the fight starts (6E2 p.110)")


# ---------------------------------------------------------------------------
# At the hit
# ---------------------------------------------------------------------------

def _owner_and_id(session: CombatSession, defender_id: str,
                  source_id: str) -> tuple[str, str]:
    from kirby_combat.held_gear import owner_of_held_id

    held = owner_of_held_id(source_id, reader_id=defender_id,
                            combatant_ids=session.combatants)
    return held if held is not None else (defender_id, source_id)


def covered(session: CombatSession, defender_id: str, defense_source_id: str, *,
            location: str | None, roll: int | None) -> bool:
    """Does this money defense count against this hit?

    Pass exactly one. ``location`` (Hit Locations on, 6E2 p.110): whether
    its owner's statement covers it; `ArmorCoverageMissing` without one.
    ``roll`` (Hit Locations off, 6E1 p.394): the 3d6 total, made if at or
    under the number its Requires A Roll asks for. ``defense_source_id`` is
    the id as the defender reads it (`RolledDefense.source_id`)."""
    if (location is None) == (roll is None):
        raise ValueError(
            "covered needs exactly one of location (Hit Locations on, 6E2 "
            "p.110) or roll (Hit Locations off, 6E1 p.394)")
    owner_id, original = _owner_and_id(session, defender_id, defense_source_id)
    if location is not None:
        if location not in LOCATIONS:
            raise ValueError(
                f"{location!r} is not one Hit Location (6E2 p.110); a grouped "
                "shot is not judged against armor coverage")
        stated = stated_coverage(session, owner_id)
        if original not in stated:
            raise ArmorCoverageMissing(
                f"{owner_id!r}'s money armor {original!r} has no stated coverage "
                "(6E2 p.110); state it with armor_coverage.state_armor_coverage "
                "as the fight starts")
        return location in stated[original]
    owner = session.combatants[owner_id]
    purchase = next((p for p in owned_purchases(owner) if str(p.id) == original),
                    None)
    if purchase is None:
        raise KeyError(f"{owner_id!r} has no money defense with Requires A Roll "
                       f"{original!r}")
    return int(roll) <= roll_needed(purchase)


def _without(target: Any, dropped: frozenset[str]) -> Any:
    """``target`` for this one hit, with the ``dropped`` defenses off (his
    own by id, a held one by its namespaced id), through the fold a Dispel
    uses, so his defense totals and his defense items both leave it out."""
    from kirby_combat.actions.dispel import HeroWithPowersOff
    from kirby_combat.actions.dispel import _without as off_of

    hero = target.hero
    if isinstance(hero, HeroWithPowersOff):
        base, off, held = hero.original, hero.off, hero.held
    else:
        base, off, held = hero, frozenset(), ()
    return replace(target, hero=HeroWithPowersOff(
        base, off | dropped, tuple(off_of(list(held), dropped))))


def armor_on_hit(session: CombatSession, attack: AttackInput, template: Any,
                 result: AttackResult, *, roller: Any) -> tuple[AttackInput, list[dict]]:
    """``(attack as struck, what each rolled money defense did)``.

    Unchanged, with no rows, unless the attack hit a man who has a rolled
    money defense on (`worn`) in a MONEY fight. Otherwise each defense
    either counts or is off for this hit: by the hit's location with Hit
    Locations on (6E2 p.110; a placed shot's location counts the same,
    RULING controller 2026-12-03), by a 3d6 roll drawn from ``roller`` per
    defense, in source-id order, with them off (6E1 p.394). The totals go
    on ``attack.dice.armor``. A hit the cover took (6E2 p.45) touched no
    armor, and nothing is rolled for it.
    """
    from kirby_combat.ending import is_money_fight
    from kirby_combat.resolution.hit_location import (
        exposed_through_cover,
        uses_hit_locations,
    )

    if not result.hit:
        return attack, []
    target = attack.target
    # The economy is asked only when he has such a defense on, so every
    # other hit reads the fight as before (`money_gear`'s stance); a fight
    # with no terms raises `FightTermsMissing` there (no default). The rolls
    # are read only in a MONEY fight: a POINTS fight never meets
    # `ArmorRollUnreadable`.
    if not _worn_purchases(target) or not is_money_fight(session):
        return attack, []
    on = worn(target)
    rows: list[dict] = []
    totals: list[int] = []
    if uses_hit_locations(template, target):
        location = result.location
        if location is None:
            rolled = sum(attack.dice.hit_location or ())
            if attack.aim is None and rolled and not exposed_through_cover(
                    rolled, cover_level=attack.target_cover_level):
                return attack, []      # into the cover, 6E2 p.45
            raise ValueError(
                f"a hit on {target.id!r} under Hit Locations landed on no "
                "location, so his armor's coverage cannot be judged (6E2 p.110)")
        for d in on:
            rows.append({"source_id": d.source_id, "name": d.name,
                         "location": location, "roll": None, "needed": None,
                         "counts": covered(session, str(target.id), d.source_id,
                                           location=location, roll=None)})
    else:
        for d in on:
            total = sum(roller.roll_dice(_ROLL_DICE, 6))
            totals.append(total)
            rows.append({"source_id": d.source_id, "name": d.name,
                         "location": None, "roll": total, "needed": d.needed,
                         "counts": covered(session, str(target.id), d.source_id,
                                           location=None, roll=total)})
    dropped = frozenset(r["source_id"] for r in rows if not r["counts"])
    struck = replace(attack, dice=replace(attack.dice, armor=totals))
    if dropped:
        struck = replace(struck, target=_without(target, dropped))
    return struck, rows


__all__ = [
    "LOCATIONS", "ArmorCoverage", "ArmorCoverageMissing", "ArmorCoverageWrong",
    "ArmorRollUnreadable", "RolledDefense", "armor_on_hit", "check_armor_coverage",
    "check_statement", "covered", "owned_purchases", "roll_needed",
    "state_armor_coverage", "stated_coverage", "worn",
]
