"""Which weapons are real objects, and so carry real ammunition.

A weapon is a REAL OBJECT in a fight that asks for it (`FightTerms.
real_objects`) when it is money gear in a money fight (6E2 p.198: bought with
the campaign's money, so it is a real thing) or a points purchase bought Real
Weapon (6E2 p.200). Points powers without Real Weapon are unchanged: nothing
here reads them.
"""
from __future__ import annotations

# `ending` is imported inside the functions: `session.events` imports this
# module for `WeaponCalibre`, and `ending` imports the session package.
from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from kirby_world.scene import Position

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession


def is_real_weapon(purchase: Any) -> bool:
    """True when the purchase, or one enclosing it (a Multipower or Compound
    it sits in), carries the Real Weapon modifier (6E2 p.200)."""
    from kirby_cost.model.modifiers import find_modifier

    return find_modifier(purchase, "REALWEAPON") is not None


def real_object(session: Any, weapon: Any) -> bool:
    """True when ``weapon`` (a `weapons.Weapon`) is a real object in this
    fight: the fight tracks real objects AND it is money gear in a money
    fight, or its purchase is bought Real Weapon. Raises `FightTermsMissing`
    if the fight has no terms (no default)."""
    from kirby_combat.ending import is_money_fight, real_objects_on

    if not real_objects_on(session):
        return False
    if weapon.money and is_money_fight(session):
        return True
    from kirby_combat.grips import purchase_of

    return is_real_weapon(purchase_of(session.combatants[weapon.owner_id],
                                    weapon.weapon_id))


def usable_by_another(session: Any, weapon: Any) -> bool:
    """True when another man holding ``weapon`` can use it: money gear in a
    MONEY fight (6E2 p.198), or a real object (Peter's ruling 2026-12-08:
    a Real Weapon bought with points is an object anyone can pick up). A log
    with no terms predates both: nothing is usable by another man."""
    from kirby_combat.ending import is_money_fight, predates_gear_economy

    if predates_gear_economy(session):
        return False
    if weapon.money and is_money_fight(session):
        return True
    return real_object(session, weapon)





# --- Calibre -----------------------------------------------------------------
#
# A clip fits a gun of its own calibre only (6E1 p.369 gives clips; which
# cartridge a gun takes is a fact about the gun, so it is STATED, never read
# off a name). The statement mirrors `weapon_groups` exactly: once per fighter,
# in the start window (`CalibresStated`), keyed by `MoneyAttackSource.source_id`,
# with no default: a real-object weapon with Charges and no calibre raises
# `CalibreMissing` naming the weapon.
#
# ALTERNATIVE CONSIDERED: deriving the calibre from the weapon's name or from
# an arsenal field. Rejected: HD has no such field, so an imported build could
# never carry it, and a name guess is a silent default (Peter: no defaults).


class CalibreMissing(LookupError):
    """A real-object weapon with Charges whose calibre was never stated."""


class CalibreWrong(ValueError):
    """A calibre statement the fight cannot accept."""


@dataclass(frozen=True)
class Calibre:
    """A cartridge, by name. Two names are two calibres: buck and slug in one
    12-gauge shell are different calibres because they are different loads."""

    name: str

    def __post_init__(self) -> None:
        stripped = self.name.strip() if isinstance(self.name, str) else ""
        if not stripped:
            raise ValueError("a Calibre needs a non-empty name")
        object.__setattr__(self, "name", stripped)


@dataclass(frozen=True)
class WeaponCalibre:
    """One real-object weapon and its calibre. ``weapon_id`` is the
    `weapons.MoneyAttackSource.source_id`, the key `weapon_groups` uses."""

    weapon_id: str
    calibre: Calibre


def _charged_sources(session: CombatSession, combatant_id: str) -> dict[str, Any]:
    """His real-object weapons that have Charges, by source id. A sword (a
    Real Weapon with no Charges) holds no ammunition and is not among them."""
    from kirby_combat.charges import charge_pool
    from kirby_combat.grips import purchase_of
    from kirby_combat.weapons import real_attack_sources

    man = session.combatants[combatant_id]
    return {s.source_id: s for s in real_attack_sources(session, man)
            if charge_pool(purchase_of(man, s.source_id)) is not None}


def check_statement(session: CombatSession, combatant_id: str,
                    calibres: Iterable[WeaponCalibre]) -> None:
    """Refuse a statement the fight cannot accept: one in a fight that tracks
    no real objects, a weapon that is not his real-object weapon with Charges,
    one weapon stated twice, or one that leaves any of them out. Raises
    `CalibreWrong`."""
    from kirby_combat.ending import real_objects_on

    if not real_objects_on(session):
        raise CalibreWrong(
            f"CalibresStated for {combatant_id!r} in a fight that tracks no "
            "real objects: calibres are stated only where real objects are")
    mine = _charged_sources(session, combatant_id)
    seen: set[str] = set()
    for item in calibres:
        if item.weapon_id not in mine:
            raise CalibreWrong(
                f"{combatant_id!r} has no real-object weapon with Charges "
                f"{item.weapon_id!r}")
        if item.weapon_id in seen:
            raise CalibreWrong(
                f"{combatant_id!r}'s {item.weapon_id!r} is stated twice")
        seen.add(item.weapon_id)
    missing = [s for sid, s in mine.items() if sid not in seen]
    if missing:
        named = ", ".join(f"{s.name!r} (id {s.source_id})" for s in missing)
        raise CalibreWrong(
            f"{combatant_id!r}'s statement leaves out {named}: state every "
            "real-object weapon with Charges at once")


def state_calibres(session: CombatSession, combatant_id: str,
                   calibres: tuple[WeaponCalibre, ...]) -> CombatSession:
    """Put one fighter's calibres on the log (`CalibresStated`), as the fight
    starts."""
    import uuid
    from datetime import UTC, datetime

    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import CalibresStated, make_author_engine

    return apply_event(session, CalibresStated(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=datetime.now(UTC),
        author=make_author_engine(), combatant_id=combatant_id,
        calibres=tuple(calibres)))


def stated_calibres(session: CombatSession, owner_id: str) -> dict[str, Calibre]:
    """weapon id -> Calibre, as stated for him."""
    for event in session.event_log:
        if (getattr(event, "kind", None) == "CalibresStated"
                and event.combatant_id == owner_id):
            return {c.weapon_id: c.calibre for c in event.calibres}
    return {}


def calibre_of(session: CombatSession, owner_id: str, weapon_id: str) -> Calibre:
    """The calibre stated for his weapon. Raises `CalibreMissing`."""
    found = stated_calibres(session, owner_id).get(weapon_id)
    if found is None:
        raise CalibreMissing(
            f"{owner_id!r}'s real-object weapon {weapon_id!r} has no stated "
            "calibre: state it with ammunition.state_calibres as the fight starts")
    return found


def fight_calibres(session: CombatSession) -> frozenset[Calibre]:
    """Every calibre stated by anyone in the fight."""
    return frozenset(c.calibre for e in session.event_log
                     if getattr(e, "kind", None) == "CalibresStated"
                     for c in e.calibres)


def check_calibres(session: CombatSession) -> None:
    """Refuse a fight that tracks real objects in which any fighter's
    real-object weapon with Charges has no stated calibre. Raises
    `CalibreMissing` naming the fighter and the weapon. A no-op otherwise."""
    from kirby_combat.ending import real_objects_on

    if not real_objects_on(session):
        return
    for cid in session.combatants:
        stated = stated_calibres(session, cid)
        for sid, source in _charged_sources(session, cid).items():
            if sid not in stated:
                raise CalibreMissing(
                    f"fighter {cid!r}: real-object weapon {source.name!r} (id "
                    f"{sid}) has no stated calibre; state it with "
                    "ammunition.state_calibres as the fight starts")


# --- Clips -------------------------------------------------------------------
#
# A clip is a thing: it has a calibre, a count and a place (6E1 p.369). Where
# it is comes from the log, as `weapons.locations` folds `WeaponMoved`: the
# fold is `clips(session)`, and later events (fire, reload, move) extend it.
# `ClipsIssued` gives every real-object weapon with Charges its clips as the
# fight starts; `ClipsCarried` / `ClipsPlaced` are stated by the caller.
#
# ALTERNATIVE CONSIDERED: a count per weapon (`charges.spent_charges`).
# Rejected for real-object guns: two men's identical pistols share one
# purchase id, so a count keyed by purchase would be shared, and a clip must
# be able to leave one gun and enter another. Clip ids are uuid4 strings
# written into the event, so a replay reads the same ids.


class ClipWrong(ValueError):
    """A clip statement the fight cannot accept."""


@dataclass(frozen=True)
class Clip:
    """One clip: its id, calibre, rounds now and capacity."""

    clip_id: str
    calibre: Calibre
    rounds: int
    capacity: int

    def __post_init__(self) -> None:
        if not isinstance(self.calibre, Calibre):
            raise ClipWrong(f"clip {self.clip_id!r}: calibre must be a Calibre")
        if self.capacity < 1:
            raise ClipWrong(f"clip {self.clip_id!r}: capacity {self.capacity} "
                            "must be at least 1")
        if not 0 <= self.rounds <= self.capacity:
            raise ClipWrong(f"clip {self.clip_id!r}: rounds {self.rounds} must "
                            f"be 0..{self.capacity}")


@dataclass(frozen=True)
class InGun:
    """Loaded in ``owner_id``'s weapon ``weapon_id`` (a `MoneyAttackSource.source_id`)."""

    owner_id: str
    weapon_id: str


@dataclass(frozen=True)
class Carried:
    """On ``holder_id``'s person, not in a gun."""

    holder_id: str


@dataclass(frozen=True)
class ClipOnGround:
    """Lying at ``position`` (None in a fight with no map)."""

    position: Position | None


@dataclass(frozen=True)
class PlacedClip:
    """A clip and where it is: what `ClipsIssued` carries."""

    clip: Clip
    place: InGun | Carried | ClipOnGround


def clips(session: Any) -> dict[str, tuple[Clip, InGun | Carried | ClipOnGround]]:
    """clip id -> (clip, place), folded from the log.

    A use of a clip gun (`clip_guns`) comes out of the clip loaded in it
    (6E1 p.332, p.369): a `ChargeSpent` is one round, an `ActionResolved`
    naming the power is one, or ``shots_fired`` for an Autofire burst (6E1
    p.327). Who fired and with what is read exactly as `charges._uses` reads
    it (`charges._Supplies`), so a holder firing another man's gun under its
    `held_gear.held_id` spends from that gun's clip. This is the ONLY count
    of rounds: `rounds_left`, `charges.spent_charges` and
    `charges.ammunition_of` all read it.
    """
    found: dict[str, tuple[Clip, InGun | Carried | ClipOnGround]] = {}
    guns: dict[tuple[str, str], str] | None = None
    supplies = None
    declared_by: dict[str, str] = {}
    for event in session.event_log:
        kind = getattr(event, "kind", None)
        if kind == "ClipsIssued":
            for item in event.clips:
                found[item.clip.clip_id] = (item.clip, item.place)
            from kirby_combat.charges import _Supplies
            supplies = _Supplies(session)
            guns = _gun_pools(supplies, event)
        elif kind == "ClipsCarried":
            for clip in event.clips:
                found[clip.clip_id] = (clip, Carried(event.combatant_id))
        elif kind == "ClipsPlaced":
            for clip in event.clips:
                found[clip.clip_id] = (clip, ClipOnGround(event.position))
        elif not guns:
            continue                 # no clip guns: nothing below applies
        elif kind == "ChargeSpent":
            _fire(supplies, found, guns, str(event.combatant_id),
                  str(event.power_source_id or ""), 1, event)
        elif kind == "ActionDeclared":
            declared_by[event.id] = str(event.combatant_id)
        elif kind == "ActionResolved":
            user = declared_by.get(getattr(event, "declaration_event_id", ""))
            payload = getattr(event, "result_payload", None) or {}
            source = payload.get("power_source_id")
            if user is None or not source:
                continue
            shots = payload.get("shots_fired")
            _fire(supplies, found, guns, user, str(source),
                  1 if shots is None else int(shots), event)
    return found


def _gun_pools(supplies: Any, issued: Any) -> dict[tuple[str, str], str]:
    """``(owner id, pool id) -> weapon id`` for every gun ``issued`` (a
    `ClipsIssued`) put a clip in: the supply a use is counted against
    (`charges._Supplies.of`) mapped back to the gun it comes out of. The
    gun's own supply is read by the same rule as the shot's, so the two
    always meet."""
    return {supplies.of(item.place.owner_id, item.place.weapon_id): item.place.weapon_id
            for item in issued.clips if isinstance(item.place, InGun)}


def _fire(supplies: Any, found: dict, guns: dict[tuple[str, str], str],
          user_id: str, power_id: str, rounds: int, event: Any) -> None:
    """Take ``rounds`` out of the clip loaded in the gun ``power_id`` fired
    from, when it is a clip gun; a use of anything else is not a round.
    A shot from a gun with too few rounds loaded raises `ClipWrong`: the
    menu never offers it (`charges.has_charges_left`), so a log that holds
    one is a defect, never something to count around."""
    supply = supplies.of(user_id, power_id)
    gun = guns.get(supply)
    if gun is None:
        return
    place = InGun(supply[0], gun)
    loaded = next((cid for cid, (_, p) in found.items() if p == place), None)
    if loaded is None or found[loaded][0].rounds < rounds:
        have = 0 if loaded is None else found[loaded][0].rounds
        raise ClipWrong(
            f"{event.kind} (sequence {event.sequence}) fires {rounds} from "
            f"{place.owner_id!r}'s {gun!r}, which has {have} loaded: an "
            "empty gun is not offered (`charges.has_charges_left`)")
    clip, _ = found[loaded]
    found[loaded] = (replace(clip, rounds=clip.rounds - rounds), place)


def check_clip_event(session: Any, event: Any) -> None:
    """Refuse a clip statement the fight cannot accept: one outside the start
    window, in a fight that tracks no real objects, a second issue, a clip id
    already in the fight (or twice in the statement), a carrier not in the
    fight, or a calibre no weapon in the fight takes. Raises `ClipWrong`
    (`CalibreWrong` for the calibre, `KeyError` for the carrier)."""
    from kirby_combat.ending import real_objects_on
    from kirby_combat.session.apply import _START_WINDOW

    kind = event.kind
    late = next((e for e in session.event_log
                 if getattr(e, "kind", None) not in _START_WINDOW), None)
    if late is not None:
        raise ValueError(
            f"{kind} after a {late.kind} row (sequence {late.sequence}): clips "
            "must be stated as the fight starts")
    if not real_objects_on(session):
        raise ClipWrong(f"{kind} in a fight that tracks no real objects")
    if kind == "ClipsIssued":
        if any(getattr(e, "kind", None) == "ClipsIssued" for e in session.event_log):
            raise ClipWrong("ClipsIssued: clips are already issued")
        stated = [i.clip for i in event.clips]
    else:
        stated = list(event.clips)
    if kind == "ClipsCarried" and event.combatant_id not in session.combatants:
        raise KeyError(f"ClipsCarried for {event.combatant_id!r}: no such combatant")
    known = set(clips(session))
    calibres = fight_calibres(session)
    for clip in stated:
        if clip.clip_id in known:
            raise ClipWrong(f"clip id {clip.clip_id!r} is already in the fight")
        known.add(clip.clip_id)
        if kind != "ClipsIssued" and clip.calibre not in calibres:
            named = ", ".join(sorted(c.name for c in calibres)) or "none"
            raise CalibreWrong(
                f"clip {clip.clip_id!r} is {clip.calibre.name!r}, a calibre no "
                f"weapon in the fight takes (stated: {named})")


def _write_clip_event(session: CombatSession, cls: type, **fields: Any) -> CombatSession:
    import uuid
    from datetime import UTC, datetime

    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import make_author_engine

    return apply_event(session, cls(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=datetime.now(UTC),
        author=make_author_engine(), **fields))


def issue_clips(session: CombatSession) -> CombatSession:
    """Give every real-object weapon with Charges its clips, as the fight
    starts, after calibres are stated: one clip in the gun at the capacity of
    one clip, and ``clips_on - 1`` spares carried, all full (6E1 p.369). One
    `ClipsIssued` for the whole fight; none when the fight tracks no real
    objects or there is nothing to issue."""
    import uuid

    from kirby_combat.charges import charge_pool, clips_on
    from kirby_combat.ending import real_objects_on
    from kirby_combat.grips import purchase_of
    from kirby_combat.session.events import ClipsIssued

    if not real_objects_on(session):
        return session
    issued: list[PlacedClip] = []
    for cid, man in session.combatants.items():
        for sid in _charged_sources(session, cid):
            purchase = purchase_of(man, sid)
            capacity = charge_pool(purchase)[1]
            calibre = calibre_of(session, cid, sid)
            issued.append(PlacedClip(
                Clip(str(uuid.uuid4()), calibre, capacity, capacity), InGun(cid, sid)))
            for _ in range(clips_on(purchase) - 1):
                issued.append(PlacedClip(
                    Clip(str(uuid.uuid4()), calibre, capacity, capacity), Carried(cid)))
    if not issued:
        return session
    return _write_clip_event(session, ClipsIssued, clips=tuple(issued))


def clip_guns(session: Any) -> dict[tuple[str, str], int]:
    """``(owner id, weapon id) -> one clip's Charges`` for every gun
    `ClipsIssued` loaded: the weapons whose uses are rounds out of a clip.
    The count is the capacity of the clip it was issued (`issue_clips`: the
    gun's Charges, 6E1 p.369), read off the log so a rebuilt session with
    no build behind it reads the same. Empty in a fight with no clips
    issued, where every power counts as it always has."""
    return {(item.place.owner_id, item.place.weapon_id): item.clip.capacity
            for e in session.event_log
            if getattr(e, "kind", None) == "ClipsIssued"
            for item in e.clips if isinstance(item.place, InGun)}


def loaded_clip(session: Any, owner_id: str, weapon_id: str) -> Clip | None:
    """The clip in ``owner_id``'s gun ``weapon_id`` now, or None when it has
    none loaded."""
    place = InGun(owner_id, weapon_id)
    return next((c for c, p in clips(session).values() if p == place), None)


def rounds_left(session: Any, owner_id: str, weapon_id: str) -> int:
    """Rounds in the clip loaded in his gun: 0 when none is loaded (an
    unloaded gun has nothing to fire)."""
    clip = loaded_clip(session, owner_id, weapon_id)
    return 0 if clip is None else clip.rounds


def spare_clips(session: Any, holder_id: str, calibre: Calibre) -> int:
    """Clips on ``holder_id``'s person (`Carried`) of ``calibre``: what he
    can put in a gun of that calibre (6E1 p.369). Full or not, a clip that
    fits is a spare; one of another calibre is not."""
    return sum(1 for c, p in clips(session).values()
               if p == Carried(holder_id) and c.calibre == calibre)


def carry_clips(session: CombatSession, combatant_id: str,
                clips: tuple[Clip, ...]) -> CombatSession:  # noqa: F811 (shadows the fold, by name)
    """State clips on ``combatant_id``'s person, as the fight starts."""
    from kirby_combat.session.events import ClipsCarried

    return _write_clip_event(session, ClipsCarried, combatant_id=combatant_id,
                             clips=tuple(clips))


def place_clips(session: CombatSession, clips: tuple[Clip, ...],
                position: Position | None) -> CombatSession:  # noqa: F811
    """State clips lying at ``position`` as the fight starts."""
    from kirby_combat.session.events import ClipsPlaced

    return _write_clip_event(session, ClipsPlaced, clips=tuple(clips),
                             position=position)


__all__ = ["Calibre", "CalibreMissing", "CalibreWrong", "Carried", "Clip",
           "ClipOnGround", "ClipWrong", "InGun", "PlacedClip", "WeaponCalibre",
           "calibre_of", "carry_clips", "check_calibres", "check_clip_event",
           "check_statement", "clip_guns", "clips", "fight_calibres",
           "is_real_weapon", "issue_clips", "loaded_clip", "place_clips",
           "real_object", "rounds_left", "spare_clips", "state_calibres",
           "stated_calibres", "usable_by_another"]
