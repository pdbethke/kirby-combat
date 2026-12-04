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
    covers Chest, Stomach and Vitals.
  * RULING R18 (controller, 2026-12-03): coverage is a fact about the
    OBJECT. A MONEY fight refuses to step (`check_armor_coverage`, in
    `loop.run.check_fight_ready`) until coverage is stated for every rolled
    money defense the fight could judge by location: each one whose owner
    the fight uses Hit Locations for, and, when it uses them for ANYONE,
    each one that can change hands (an Accessible Focus,
    `weapons.money_weapons`), since its next holder may be on them.
  * RULING (controller, 2026-12-03), on 6E2 p.111: a placed shot's location
    counts the same as a rolled one.
  * RULING R19 (controller, 2026-12-03), on 6E1 p.394 and p.331-332:
    coverage is judged ONCE, at the hit that lands a Constant or Damage Over
    Time attack, and every later dose of that attack keeps that answer: the
    attack landed on one spot, and a dose is not a new use. No dice are
    drawn at a dose.
  * RULING R20 (controller, 2026-12-03), confirming the reading of R19: a
    rolled defense he did not have on when a lingering attack landed does
    not count against that attack's later doses.
  * MONEY fights only (controller ruling R2, 2026-12-02, the money-gear
    stance). A POINTS fight's Requires A Roll defense is read as it always
    was, as a whole defense, and no roll is drawn (a known limit).

WHICH DEFENSES. A money defense that needs this: a purchase in his Equipment
(money gear, `weapons.Weapon.money`) that is a defense power
(`hero_view._DEFENSE_XMLIDS`: Resistant Protection and the rest) and carries
REQUIRESASKILLROLL. Its number is the modifier's option, which HD and
kirby-arsenal write as the roll itself ("10" is 10-); an option that is not
a number (HD's Skill, Characteristic, PER and Attack roll options) is not
built and raises `ArmorRollUnreadable`, at fight start. Sectional armor
bought with an Activation Roll instead (6E2 p.112-113) is not recognised.

WHO STATES IT. The owner, once, in the start window (`ArmorCoverageStated`,
beside `GripsStated` and `WeaponGroupsStated`), naming every rolled money
defense of his. A held one (a shield in another man's hand, `held_gear`)
keeps its owner's statement.

WHERE IT ACTS. `actions/recording.resolve_attack_in_session`, the door every
attack that does damage takes. Before the attack is resolved,
`check_aim` refuses a grouped shot at a man in rolled armor (it names no one
location). Once the pure resolver says it hit, `armor_on_hit` judges each
rolled money defense he has on: by the location of the hit (the aim, or the
rolled Hit Location, whether or not the campaign's `allowed_hit_locations`
keeps that location's multipliers in play), or by a 3d6 drawn from the
fight's roller with Hit Locations off (`DiceValues.armor`, one total per
defense, in source-id order, so a replay reads the same dice off the row).
A defense that does not count is switched off for that one hit, the way a
Dispel switches a power off (`actions.dispel.HeroWithPowersOff`), and the
pure resolver is asked again with the same dice (the Roll With the Punch
pattern). A Damage Over Time use is judged where it lands
(`lingering.resolve_damage_over_time_use`); its doses, and a Constant
attack's, read that judgement back (`landing_rows`).

KNOWN LIMIT. R18's mixed case (an owner judged by roll, a holder judged by
location) needs an NPC the template auto-rolls Hit Locations for, and
`HeroCombatant.is_npc` is not yet carried (always False), so with built
characters every fighter shares one mode until it is. The rule is in place
for when it is.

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
#: p.111). A grouped shot (HeadShot, BodyShot...) names no one location.
LOCATIONS = frozenset(HIT_LOCATION_ROLL.values())

#: Requires A Roll is rolled on 3d6, at or under its number (6E1 p.394).
_ROLL_DICE = 3


class ArmorCoverageMissing(LookupError):
    """A rolled money defense the fight could judge by location, with no
    stated coverage."""


class ArmorCoverageWrong(ValueError):
    """A statement the fight cannot accept."""


class ArmorRollUnreadable(ValueError):
    """A Requires A Roll whose option is not a roll number."""


class GroupedShotAgainstArmor(ValueError):
    """A grouped shot (6E2 p.111) at a man in rolled money armor: it names
    no one location, so coverage cannot be judged."""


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
    """What the build calls it. Every HD purchase has an xmlid; one with
    none of the three is not a purchase this module can name, and raises."""
    for attr in ("name", "alias", "xmlid"):
        value = getattr(purchase, attr, None)
        if value:
            return str(value)
    raise ValueError(f"purchase id {getattr(purchase, 'id', None)!r} has no "
                     "name, alias or xmlid")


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


def _equipment(combatant: Any, *, as_bought: bool) -> list[Any]:
    """His rolled money defenses: off the build as bought
    (`dispel.original_hero`), or as he has it on now (his own less what
    left his hand, plus what he holds of other men's). Empty for a combatant
    with no build: a flat stat block, or one rebuilt from a snapshot (a
    MONEY fight refuses him, `money_gear.check_builds_present`)."""
    from kirby_combat.actions.dispel import original_hero

    if getattr(combatant, "snapshot", None) is not None:
        return []
    state, hero = getattr(combatant, "state", None), getattr(combatant, "hero", None)
    if state is None or hero is None:
        return []
    build = original_hero(hero) if as_bought else hero
    return _rolled_in(getattr(build, "equipment", None), in_hero_id=state.in_hero_id)


def owned_purchases(combatant: Any) -> list[Any]:
    """His own money defenses with Requires A Roll, as bought, in source-id
    order."""
    return _equipment(combatant, as_bought=True)


def worn(combatant: Any) -> list[RolledDefense]:
    """The rolled money defenses he has on NOW: his own still with him (not
    Disarmed off him), and other men's in his hand (`held_gear`), in
    source-id order. Reads each roll (`ArmorRollUnreadable`); ask it only
    in a MONEY fight."""
    return [RolledDefense(source_id=str(p.id), name=_name(p), needed=roll_needed(p))
            for p in _equipment(combatant, as_bought=False)]


def _movable_ids(combatant: Any) -> frozenset[str]:
    """Ids of every purchase under his money Accessible Foci: what a Disarm,
    a Take or a pickup can move (`weapons.money_weapons`)."""
    from kirby_combat.weapons import money_weapons

    return frozenset(i for w in money_weapons(combatant) for i in w.power_ids)


def needing_coverage(session: CombatSession, template: Any) -> list[tuple[str, Any]]:
    """``(owner id, purchase)`` for every rolled money defense the fight could
    judge by location under ``template`` (RULING R18): one whose owner the
    fight uses Hit Locations for, and, when it uses them for anyone, one
    that can change hands."""
    from kirby_combat.resolution.hit_location import uses_hit_locations

    on = {cid: uses_hit_locations(template, c) for cid, c in session.combatants.items()}
    anyone = any(on.values())
    out = []
    for cid, combatant in session.combatants.items():
        owned = owned_purchases(combatant)
        if not owned:
            continue
        movable = _movable_ids(combatant) if anyone else frozenset()
        out.extend((cid, p) for p in owned
                   if on[cid] or str(p.id) in movable)
    return out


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
    (`ArmorCoverageWrong`): one in a POINTS fight; one by a man with no
    rolled money defense; a defense that is not one of his; a location the
    Hit Location table does not name (6E2 p.111), or none; one defense
    stated twice; and a statement leaving any of his rolled money defenses
    out (it is made once, so a partial one could never be completed).

    It does not ask the template. Whether the fight NEEDS it is asked when
    the fight steps, of the template the loop resolves
    (`check_armor_coverage`); a statement for a fighter whose own armor ends
    up rolling is kept on the log and read only if that armor reaches a
    man judged by location (RULING R18)."""
    from kirby_combat.ending import is_money_fight

    if not is_money_fight(session):
        raise ArmorCoverageWrong(
            f"ArmorCoverageStated for {combatant_id!r} in a POINTS fight: "
            "coverage is stated only for money armor, in a MONEY fight")
    mine = {str(p.id): p for p in owned_purchases(session.combatants[combatant_id])}
    if not mine:
        raise ArmorCoverageWrong(
            f"ArmorCoverageStated for {combatant_id!r}: he has no money defense "
            "with Requires A Roll")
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
                f"is not a Hit Location (6E2 p.111); one of {sorted(LOCATIONS)}")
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


def check_armor_coverage(session: CombatSession, *, template: Any) -> None:
    """Refuse a MONEY fight that cannot read its armor, before it steps,
    under ``template``, the one the loop resolves for the fight (required:
    the door judges by the same one). A rolled money defense whose roll
    cannot be read raises `ArmorRollUnreadable`; one the fight could judge by
    location (`needing_coverage`, RULING R18) with no stated coverage raises
    `ArmorCoverageMissing`, naming the fighter and the armor. A no-op in a
    POINTS fight."""
    from kirby_combat.ending import is_money_fight

    if not is_money_fight(session):
        return
    for cid, combatant in session.combatants.items():
        for p in owned_purchases(combatant):
            try:
                roll_needed(p)
            except ArmorRollUnreadable as err:
                raise ArmorRollUnreadable(f"fighter {cid!r}: {err}") from None
    for cid, p in needing_coverage(session, template):
        if str(p.id) not in stated_coverage(session, cid):
            raise ArmorCoverageMissing(
                f"fighter {cid!r}: money armor {_name(p)!r} (id {p.id}) has "
                "Requires A Roll and no stated coverage; this fight judges it "
                "by Hit Location (his own, or, for armor that can change "
                "hands, anyone's), so state which locations it covers as the "
                "fight starts (6E2 p.110)")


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
            raise GroupedShotAgainstArmor(
                f"{location!r} is not one Hit Location (6E2 p.111)")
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


def _judged_here(session: CombatSession, target: Any) -> bool:
    """Does this man's armor get judged at all? Only when he has a rolled
    money defense on, in a MONEY fight. The economy is asked only then, so
    every other hit reads the fight as before (`money_gear`'s stance); a
    fight with no terms raises `FightTermsMissing` there (no default), and a
    POINTS fight never reads a roll."""
    from kirby_combat.ending import is_money_fight

    return bool(_equipment(target, as_bought=False)) and is_money_fight(session)


def check_aim(session: CombatSession, attack: AttackInput, template: Any) -> None:
    """Refuse, before the attack is rolled, a grouped shot (6E2 p.111: Head
    Shot, Body Shot and the rest) at a man in rolled money armor with Hit
    Locations on: it names no one location, so his armor's coverage cannot
    be judged. Raises `GroupedShotAgainstArmor`. The book's sub-roll for a
    grouped shot (6E2 p.111-112) is the future fix; nothing in the loop
    offers aimed shots today."""
    from kirby_combat.resolution.hit_location import uses_hit_locations

    aim = attack.aim
    if (aim is None or aim in LOCATIONS
            or not uses_hit_locations(template, attack.target)
            or not _judged_here(session, attack.target)):
        return
    raise GroupedShotAgainstArmor(
        f"a {aim!r} at {attack.target.id!r}, who wears rolled money armor: a "
        "grouped shot names no one location, so its coverage cannot be judged "
        "(6E2 p.110-112; the grouped shot's sub-roll is not built)")


def _location_of(attack: AttackInput) -> str | None:
    """The body part this hit landed on, for coverage: the aim (6E2 p.111, a
    placed shot counts as a rolled one), else the Hit Location roll (6E2
    p.110), whether or not the campaign keeps that location's multipliers
    in play (`allowed_hit_locations`); None when the cover took it (6E2
    p.45). Raises when a hit under Hit Locations carries no location roll."""
    from kirby_combat.resolution.hit_location import (
        exposed_through_cover,
        location_for_roll,
    )

    if attack.aim is not None:
        return attack.aim
    rolled = sum(attack.dice.hit_location or ())
    if not rolled:
        raise ValueError(
            f"a hit on {attack.target.id!r} under Hit Locations carries no Hit "
            "Location roll, so his armor's coverage cannot be judged (6E2 p.110)")
    if not exposed_through_cover(rolled, cover_level=attack.target_cover_level):
        return None
    return location_for_roll(rolled)


def judge(session: CombatSession, attack: AttackInput, template: Any, *,
          roller: Any) -> tuple[list[int], list[dict]]:
    """``(3d6 totals drawn, one row per rolled money defense he has on)``
    for a hit that lands now. By location with Hit Locations on (no dice);
    by a 3d6 per defense, drawn from ``roller`` in source-id order, with
    them off (6E1 p.394). Nothing for a hit the cover took. Ask only when
    `_judged_here`."""
    from kirby_combat.resolution.hit_location import uses_hit_locations

    target = attack.target
    on = worn(target)
    rows: list[dict] = []
    totals: list[int] = []
    if uses_hit_locations(template, target):
        location = _location_of(attack)
        if location is None:
            return [], []      # into the cover, 6E2 p.45: it touched no armor
        for d in on:
            rows.append({"source_id": d.source_id, "name": d.name,
                         "location": location, "roll": None, "needed": None,
                         "counts": covered(session, str(target.id), d.source_id,
                                           location=location, roll=None)})
        return totals, rows
    for d in on:
        total = sum(roller.roll_dice(_ROLL_DICE, 6))
        totals.append(total)
        rows.append({"source_id": d.source_id, "name": d.name,
                     "location": None, "roll": total, "needed": d.needed,
                     "counts": covered(session, str(target.id), d.source_id,
                                       location=None, roll=total)})
    return totals, rows


def landing_rows(session: CombatSession, lingering_id: str) -> list[dict] | None:
    """The armor judgement made where a Constant or Damage Over Time attack
    landed (RULING R19), read back off that hit's row: the last
    `ActionResolved` before its `LingeringAttackApplied` on the same target
    from the same power. None when ``lingering_id`` names no lingering
    attack (an Area's victim, say); `KeyError` when the landing row carries
    no judgement."""
    from kirby_combat.lingering import lingering_effects

    effect = next((e for e in lingering_effects(session) if e.id == lingering_id),
                  None)
    if effect is None:
        return None
    before = [e for e in session.event_log if e.sequence < effect.applied_seq]
    for event in reversed(before):
        if getattr(event, "kind", None) != "ActionResolved":
            continue
        payload = event.result_payload or {}
        if (payload.get("target_id") == effect.target_id
                and str(payload.get("power_source_id")) == effect.power_source_id):
            if "armor" not in payload:
                raise KeyError(
                    f"the row that landed lingering attack {lingering_id!r} "
                    "carries no armor judgement")
            return list(payload["armor"])
    raise KeyError(f"no row landed lingering attack {lingering_id!r}")


#: Why a dose's row says a defense does not count when the landing never
#: judged it (RULING R20).
NOT_WORN_AT_LANDING = "not worn where the attack landed (RULING R19, R20)"


def _kept_from_landing(target: Any, landed: list[dict]) -> list[dict]:
    """This dose's rows: the landing's answer for each rolled defense he has
    on now (RULING R19). One he did not have on where it landed does not
    count (RULING R20, controller 2026-12-03): its row carries the landing's
    location (with Hit Locations on; None when it was judged by roll or
    nothing was judged) and ``reason`` `NOT_WORN_AT_LANDING`."""
    by_id = {r["source_id"]: r for r in landed}
    where = next((r["location"] for r in landed if r["location"] is not None), None)
    out = []
    for d in _equipment(target, as_bought=False):
        sid = str(d.id)
        out.append(dict(by_id[sid]) if sid in by_id else {
            "source_id": sid, "name": _name(d), "location": where, "roll": None,
            "needed": None, "counts": False, "reason": NOT_WORN_AT_LANDING})
    return out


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


def as_struck(target: Any, rows: list[dict]) -> Any:
    """``target`` with every defense whose row does not count switched off."""
    dropped = frozenset(r["source_id"] for r in rows if not r["counts"])
    return _without(target, dropped) if dropped else target


def dose_target(session: CombatSession, lingering_id: str, target: Any
                ) -> tuple[Any, list[dict]]:
    """``(target as a dose of this lingering attack meets him, its rows)``:
    the landing's judgement, no dice (RULING R19). Unchanged, with no rows,
    when his armor is not judged (`_judged_here`)."""
    if not _judged_here(session, target):
        return target, []
    landed = landing_rows(session, lingering_id)
    if landed is None:
        raise KeyError(f"{lingering_id!r} names no lingering attack")
    rows = _kept_from_landing(target, landed)
    return as_struck(target, rows), rows


def armor_on_hit(session: CombatSession, attack: AttackInput, template: Any,
                 result: AttackResult, *, roller: Any,
                 paid_use_event_id: str | None) -> tuple[AttackInput, list[dict]]:
    """``(attack as struck, what each rolled money defense did)``.

    Unchanged, with no rows, unless the attack hit a man whose armor is
    judged (`_judged_here`). A dose of a lingering attack
    (``paid_use_event_id`` naming one) keeps the judgement made where it
    landed (`landing_rows`, RULING R19) and draws nothing; any other hit is
    judged now (`judge`), its totals on ``attack.dice.armor``.
    """
    if not result.hit or not _judged_here(session, attack.target):
        return attack, []
    landed = (landing_rows(session, paid_use_event_id)
              if paid_use_event_id is not None else None)
    if landed is not None:
        totals: list[int] = []
        rows = _kept_from_landing(attack.target, landed)
    else:
        totals, rows = judge(session, attack, template, roller=roller)
    struck = replace(attack, dice=replace(attack.dice, armor=totals))
    return replace(struck, target=as_struck(attack.target, rows)), rows


__all__ = [
    "LOCATIONS", "ArmorCoverage", "ArmorCoverageMissing", "ArmorCoverageWrong",
    "ArmorRollUnreadable", "GroupedShotAgainstArmor", "RolledDefense",
    "armor_on_hit", "as_struck", "check_aim", "check_armor_coverage",
    "check_statement", "covered", "dose_target", "judge", "landing_rows",
    "needing_coverage", "owned_purchases", "roll_needed",
    "state_armor_coverage", "stated_coverage", "worn",
]
