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


class ClipsNotIssued(LookupError):
    """A fight that tracks real objects, with a real-object weapon with
    Charges, whose clips were never issued (`issue_clips`)."""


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
    Real Weapon with no Charges) holds no ammunition and is not among them.
    A weapon whose Charges are not one supply for the whole object raises
    `ClipWrong` (`_one_supply`)."""
    from kirby_combat.weapons import _has_charges, real_attack_sources

    man = session.combatants[combatant_id]
    found = {}
    for source in real_attack_sources(session, man):
        _one_supply(man, source)
        if _has_charges(man, source.source_id):
            found[source.source_id] = source
    return found


def _one_supply(man: Any, source: Any) -> None:
    """Refuse a real-object weapon whose Charges are not ONE supply for the
    whole object: a clip is loaded in the weapon (`InGun` keyed by the
    source id) and every shot from any part of it must come out of that
    clip. That holds when nothing under it has Charges (a sword), or when
    every part draws on the top-level purchase's supply (`charges.
    charge_pool`: Charges on the gun itself, or on a Multipower reserve or
    a Compound, 6E1 p.371). It does not hold for Charges bought on each
    Multipower slot (the top has none, so no clip would be issued and the
    slots would count the old way) or for Charges on a List (each item's
    own supply, HD manual p.25), and a part with its own Charges under a
    charged reserve is a second supply too. Which part's Charges a clip is
    is undecided, so it is refused rather than guessed. Raises `ClipWrong`
    naming the weapon and what to change.

    ClipWrong rather than CalibreWrong: nothing is wrong with any calibre
    statement; the weapon cannot hold a clip, the family `_one_object`
    refuses for a weapon that is several objects."""
    from kirby_combat.charges import charge_pool
    from kirby_combat.grips import purchase_of

    top = charge_pool(purchase_of(man, source.source_id))
    top_id = None if top is None else top[0]
    apart = []
    for pid in sorted(source.power_ids):
        pool = charge_pool(purchase_of(man, pid))
        if pool is not None and pool[0] != top_id:
            apart.append(pid)
    if apart:
        raise ClipWrong(
            f"{man.id!r}'s real-object weapon {source.name!r} (id "
            f"{source.source_id}) does not draw its Charges from one supply: "
            f"{', '.join(apart)} count{'s' if len(apart) == 1 else ''} against "
            f"{'their' if len(apart) > 1 else 'its'} own, so no one clip can "
            "be loaded in it. Buy the Charges once, on the weapon (or on the "
            "Multipower reserve), or leave Real Weapon off it")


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


def check_clips_issued(session: CombatSession) -> None:
    """Refuse a fight that tracks real objects, in which some fighter has a
    real-object weapon with Charges, whose clips were never issued
    (`issue_clips`). Without them no gun is a clip gun (`clip_guns` is
    empty), every real-object gun would count its Charges the old way, and
    carried and placed clips would fit nothing. Raises `ClipsNotIssued`
    naming the weapon. A no-op in a fight that tracks no real objects."""
    from kirby_combat.ending import real_objects_on

    if not real_objects_on(session) or clips_issued(session):
        return
    for cid in session.combatants:
        for sid, source in _charged_sources(session, cid).items():
            raise ClipsNotIssued(
                f"fighter {cid!r}: real-object weapon {source.name!r} (id "
                f"{sid}) has no clips issued; after ammunition.state_calibres, "
                "run ammunition.issue_clips as the fight starts")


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
        if ":" in self.clip_id:
            raise ClipWrong(f"clip {self.clip_id!r}: a clip id may not hold ':' "
                            "(offers join ids with ':', `actions.clip_offers`); "
                            "name it without one")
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

    A `ClipChanged` naming a clip is a reload (`reload`, `_load`): the chosen
    clip goes in, the old load comes out. One without a clip is the
    per-supply reload of a power that is not a clip gun, and is not read;
    one without a clip on a clip gun raises `ClipWrong`.

    A `ClipsMoved` (`actions.clip_offers`) puts its clips where it says,
    from where its move says they were (`_move`).
    """
    return _fold(session, session.event_log)


def _fold(session: Any, events: Any) -> dict[str, tuple[Clip, InGun | Carried | ClipOnGround]]:
    """`clips` over ``events``: the session's log, or that log and a row
    about to be applied (`check_clip_use`). The session gives the men and
    their stated calibres, which come before any row this checks."""
    found: dict[str, tuple[Clip, InGun | Carried | ClipOnGround]] = {}
    guns: dict[tuple[str, str], str] | None = None
    supplies = None
    declared_by: dict[str, str] = {}
    for event in events:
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
        elif kind == "ClipChanged":
            if getattr(event, "clip_id", ""):
                _load(session, supplies, found, guns or {}, event)
            elif guns and supplies.of(str(event.combatant_id),
                                      str(event.pool_id)) in guns:
                raise ClipWrong(
                    f"ClipChanged (sequence {event.sequence}) reloads "
                    f"{event.pool_id!r}, a clip gun, without naming a clip: "
                    "a clip gun is loaded with a carried clip that fits "
                    "(`reload.reload_offers`)")
        elif kind == "ClipsMoved":
            _move(found, event)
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


def _load(session: Any, supplies: Any, found: dict,
          guns: dict[tuple[str, str], str], event: Any) -> None:
    """A reload with a chosen clip (`ClipChanged` with a ``clip_id``; spec
    rulings 7 and 8, 6E1 p.369).

    The clip must be one the reloader carries, of the gun's stated calibre
    (ruling 4). The load in the gun, if any, comes out and stays with him
    with its rounds (spec CALL: a clip with 3 left is still 3 rounds). The
    chosen clip goes in with at most what the gun holds, the capacity its
    clips were issued at (`clip_guns`); a remainder stays with him as a
    clip of its own, ``"<clip id>/rest"``, of the chosen clip's calibre and
    capacity (ruling 8). The load in the gun is gun-sized: its capacity is
    the smaller of the clip's and the gun's, as an issued load is.

    A row that breaks any of this raises `ClipWrong` naming its sequence:
    the offer never makes one (`reload.reload_offers`).
    """
    where = f"ClipChanged (sequence {event.sequence})"
    reloader = str(event.combatant_id)
    if supplies is None:
        raise ClipWrong(f"{where} loads clip {event.clip_id!r} in a fight with "
                        "no clips issued")
    supply = supplies.of(reloader, str(event.pool_id))
    gun = guns.get(supply)
    if gun is None:
        raise ClipWrong(f"{where}: {event.pool_id!r} as {reloader!r} sees it is "
                        "not a clip gun")
    owner = supply[0]
    entry = found.get(event.clip_id)
    if entry is None:
        raise ClipWrong(f"{where}: there is no clip {event.clip_id!r} in the fight")
    clip, place = entry
    if place != Carried(reloader):
        raise ClipWrong(f"{where}: {reloader!r} does not carry clip "
                        f"{event.clip_id!r} (it is {place})")
    fits = calibre_of(session, owner, gun)
    if clip.calibre != fits:
        raise ClipWrong(f"{where}: clip {event.clip_id!r} is {clip.calibre.name!r}; "
                        f"the calibre of {owner!r}'s {gun!r} is {fits.name!r}")
    target = InGun(owner, gun)
    old = next((cid for cid, (_, p) in found.items() if p == target), None)
    if old is not None:
        found[old] = (found[old][0], Carried(reloader))
    holds = _gun_capacity(session, owner, gun)
    put = min(clip.rounds, holds)
    found[clip.clip_id] = (replace(clip, rounds=put, capacity=min(clip.capacity, holds)),
                           target)
    if clip.rounds > put:
        rest = _rest_id(found, clip.clip_id)
        found[rest] = (Clip(rest, clip.calibre, clip.rounds - put, clip.capacity),
                       Carried(reloader))


# The four moves (`actions.clip_offers`; spec "The four moves"). Each names
# where its clips come from; `ClipsMoved.to` says where they go.
TAKE_CLIPS, HAND_CLIP, PICK_UP_CLIP, UNLOAD = "take_clips", "hand_clip", "pick_up_clip", "unload"
CLIP_MOVES = (TAKE_CLIPS, HAND_CLIP, PICK_UP_CLIP, UNLOAD)


def hand_clip_id(clip_id: str, recipient_id: str) -> str:
    """The action id of a `hand_clip` offer: ``hand_clip:<clip>:<recipient>``.
    The one place it is built (`actions.clip_offers`); `hand_clip_parts` reads it."""
    return f"{HAND_CLIP}:{clip_id}:{recipient_id}"


def hand_clip_parts(action_id: str) -> tuple[str, str]:
    """``(clip id, recipient id)`` of a `hand_clip` action id. The recipient
    is the last field (a clip id may not hold one, as `Clip` refuses ':')."""
    head, rest = action_id.split(":", 1)
    if head != HAND_CLIP:
        raise ValueError(f"{action_id!r} is not a {HAND_CLIP} action id")
    clip_id, recipient = rest.rsplit(":", 1)
    return clip_id, recipient


def _move(found: dict, event: Any) -> None:
    """Clips moved by one man (`ClipsMoved`). Each clip must be in the fight
    and where the move says it comes from, and go where the move says:

    * ``take_clips``: every clip carried by one OTHER man, to the mover;
    * ``hand_clip``: one clip the mover carries, to another man;
    * ``pick_up_clip``: one clip on the ground, to the mover;
    * ``unload``: one clip loaded in a gun, to the mover.

    Who may make the move (downed, ally, reach, hands) is the offer's to
    decide (`clip_offers`); the fold holds the row to the places. A row
    that breaks this raises `ClipWrong` naming its sequence."""
    where = f"ClipsMoved (sequence {event.sequence})"
    mover = str(event.combatant_id)
    kind, to, ids = event.move, event.to, tuple(event.clip_ids)
    if kind not in CLIP_MOVES:
        raise ClipWrong(f"{where}: move {kind!r} is not one of {CLIP_MOVES}")
    if not ids or len(set(ids)) != len(ids):
        raise ClipWrong(f"{where}: names no clip, or one clip twice ({ids})")
    missing = [cid for cid in ids if cid not in found]
    if missing:
        raise ClipWrong(f"{where}: there is no clip {missing[0]!r} in the fight")
    froms = [found[cid][1] for cid in ids]
    if kind == TAKE_CLIPS:
        owners = {p.holder_id for p in froms if isinstance(p, Carried)}
        ok = (to == Carried(mover) and len(owners) == 1 and mover not in owners
              and all(isinstance(p, Carried) for p in froms))
    else:
        came = {HAND_CLIP: Carried, PICK_UP_CLIP: ClipOnGround, UNLOAD: InGun}[kind]
        goes = (isinstance(to, Carried) and to.holder_id != mover
                if kind == HAND_CLIP else to == Carried(mover))
        ok = (len(ids) == 1 and isinstance(froms[0], came) and goes
              and (kind != HAND_CLIP or froms[0] == Carried(mover)))
    if not ok:
        raise ClipWrong(f"{where}: {kind} by {mover!r} cannot move "
                        f"{', '.join(map(repr, ids))} from {froms} to {to}")
    for cid in ids:
        found[cid] = (found[cid][0], to)


def _guns_held(session: Any, holder_id: str) -> tuple[tuple[str, str], ...]:
    """``(owner id, weapon id)`` of each clip gun on ``holder_id``: in his
    hand or his holster (`weapons.locations`; a gun never moved is its
    owner's), his own or one he picked up."""
    from kirby_combat.weapons import InHand, locations

    where = locations(session)
    return tuple((owner, weapon) for owner, weapon in clip_guns(session)
                 if where.get((owner, weapon), InHand(owner)) == InHand(holder_id))


def guns_on(session: Any, holder_id: str) -> tuple[tuple[str, Calibre], ...]:
    """``(name, calibre)`` of each clip gun on ``holder_id`` (`_guns_held`).
    What a clip offer says a clip fits."""
    return tuple((gun_name(session, owner, weapon), calibre_of(session, owner, weapon))
                 for owner, weapon in _guns_held(session, holder_id))


def gun_is_dry(session: Any, holder_id: str, calibre: Calibre) -> bool:
    """Whether ``holder_id`` has a clip gun of ``calibre`` with no rounds in
    it: no clip loaded, or a loaded clip with none left (`rounds_left`).
    What a man handing him a clip asks first. False when he has no such gun
    (a clip that fits nothing of his is no help)."""
    return any(calibre_of(session, owner, weapon) == calibre
               and rounds_left(session, owner, weapon) == 0
               for owner, weapon in _guns_held(session, holder_id))


def _held_ammunition(session: Any, holder_id: str):
    """``(in his hand?, what is left in it)`` for each ammunition-limited
    weapon ``holder_id`` carries, in hand or holster (`charges.ammunition_of`:
    one count for clip guns and Charges weapons, 6E1 p.332, p.369). A weapon
    nothing limits has no count and is left out; one lying on the ground is
    not his."""
    from kirby_combat.charges import ammunition_of
    from kirby_combat.grips import holstered_weapon_ids, purchase_of
    from kirby_combat.weapons import InHand, accessible_foci, locations

    where = locations(session)
    holstered = holstered_weapon_ids(session, holder_id)
    for owner in session.combatants.values():
        for w in accessible_foci(owner):
            if where.get((w.owner_id, w.weapon_id), InHand(w.owner_id)) != InHand(holder_id):
                continue
            left = ammunition_of(session, w.owner_id, purchase_of(owner, w.weapon_id))
            if left is not None:
                yield w.weapon_id not in holstered, left


def holds_an_empty_gun(session: Any, holder_id: str) -> bool:
    """Whether ``holder_id`` carries a gun, in hand or holster, with no shots
    left in it: a clip gun whose clip is out or spent, or a Charges weapon
    whose Charges are used. THE QUESTION `rearm` asks first: having no attack
    on the menu is not being out of ammunition (a flinching man, 6E2 p.108, a
    man held, a man with nobody to shoot has none either)."""
    return any(left.left == 0 for _, left in _held_ammunition(session, holder_id))


def holds_a_loaded_gun_in_hand(session: Any, holder_id: str) -> bool:
    """Whether a gun in ``holder_id``'s hands (not its holster) has shots
    left. A man with one needs no other gun drawn (6E1 p.76)."""
    return any(in_hand and left.left > 0
               for in_hand, left in _held_ammunition(session, holder_id))


def gun_name(session: Any, owner_id: str, weapon_id: str) -> str:
    """What an offer calls a clip gun: its purchase's name (HD's NAME),
    else its alias, else its id (an unnamed purchase has nothing else)."""
    from kirby_combat.grips import purchase_of

    purchase = purchase_of(session.combatants[owner_id], weapon_id)
    return getattr(purchase, "name", None) or getattr(purchase, "alias", "") or weapon_id


def fits(guns: Iterable[tuple[str, Calibre]], calibre: Calibre, whose: str) -> str:
    """"fits your Colt" (or "your Colt and Shotgun"), or "fits none of your
    guns": what a clip of ``calibre`` is to a man with ``guns`` (`guns_on`),
    ``whose`` being "your" or "his". Any clip may be moved whatever it fits
    (spec, CALL); the offer says."""
    names = [name for name, c in guns if c == calibre]
    return (f"fits {whose} {' and '.join(names)}" if names
            else f"fits none of {whose} guns")


def offer_fits_a_gun(session: Any, holder_id: str, offer: Any) -> bool:
    """Whether the clip move ``offer`` (a `take_clips`, `pick_up_clip` or
    `unload` on his menu) would hand ``holder_id`` a clip with rounds in it
    of a calibre one of his own guns (`guns_on`) takes. Any clip may be moved
    whatever it fits (spec, CALL), so the menu offers them all; this is what
    a doctrine that scavenges asks first (Peter: ammunition is scavenged "if
    the calibre fits"). A `take_clips` yields every clip the downed man
    carries: one that fits is enough. Any other kind yields none."""
    mine = {calibre for _, calibre in guns_on(session, holder_id)}
    if offer.kind == TAKE_CLIPS:
        yielded = [c for c, place in clips(session).values()
                   if place == Carried(offer.target_id)]
    elif offer.kind == PICK_UP_CLIP:
        found = clips(session).get(offer.action_id.removeprefix(f"{PICK_UP_CLIP}:"))
        yielded = [found[0]] if found else []
    elif offer.kind == UNLOAD:
        owner, weapon = offer.action_id.removeprefix(f"{UNLOAD}:").rsplit(":", 1)
        if (owner, weapon) in _guns_held(session, holder_id):
            return False        # rounds already his, in a gun he holds: nothing gained
        load = loaded_clip(session, owner, weapon)
        yielded = [load] if load else []
    else:
        return False
    return any(c.rounds and c.calibre in mine for c in yielded)


def _gun_capacity(session: Any, owner_id: str, weapon_id: str) -> int:
    """What the gun holds: the capacity its clip was issued at."""
    return clip_guns(session)[(owner_id, weapon_id)]


def _rest_id(found: dict, clip_id: str) -> str:
    """``"<clip id>/rest"``; numbered on in the rare case that id is taken
    already (a clip that left a remainder once and is split again). Read
    off the fold, so a replay names it the same."""
    rest, n = f"{clip_id}/rest", 2
    while rest in found:
        rest, n = f"{clip_id}/rest{n}", n + 1
    return rest


def check_clip_use(session: Any, event: Any) -> None:
    """Refuse, as it is applied, a row the clip fold cannot accept: a shot
    (`ChargeSpent`, `ActionResolved`) past the rounds loaded in a clip gun,
    a reload (`ClipChanged` with a clip) of a clip he does not carry or
    that does not fit, or a move (`ClipsMoved`) of a clip from where it is
    not (`_fire`, `_load`, `_move`). So a replay refuses what the live
    fight would. Raises `ClipWrong` naming the row's sequence.

    A fight with no clips issued (every fight that does not track real
    objects) folds nothing here; only the start window is read to know it.
    The fold itself still raises on read (`clips`), as a backstop.
    """
    if not clips_issued(session):
        if getattr(event, "kind", None) == "ClipChanged" and getattr(event, "clip_id", ""):
            raise ClipWrong(f"ClipChanged (sequence {event.sequence}) loads clip "
                            f"{event.clip_id!r} in a fight with no clips issued")
        if getattr(event, "kind", None) == "ClipsMoved":
            raise ClipWrong(f"ClipsMoved (sequence {event.sequence}) in a fight "
                            "with no clips issued")
        return
    _fold(session, [*session.event_log, event])


def clips_issued(session: Any) -> bool:
    """True when the log's start window holds a `ClipsIssued`."""
    from kirby_combat.session.apply import _START_WINDOW

    for event in session.event_log:
        kind = getattr(event, "kind", None)
        if kind == "ClipsIssued":
            return True
        if kind not in _START_WINDOW:
            return False
    return False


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
        for sid, source in _charged_sources(session, cid).items():
            _one_object(man, source)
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


def _one_object(man: Any, source: Any) -> None:
    """Refuse a clip gun that is not ONE object: a source whose Accessible
    Focus is on the purchases under it (a Multipower whose slots are each
    bought OAF) is several things a man can drop or take apart, sharing one
    clip. Which of them holds the clip is undecided, so it is refused
    rather than guessed. Raises `ClipWrong` naming it.

    What this guarantees: a clip gun is either one Accessible Focus whose
    `weapons.Weapon.weapon_id` IS the source id (the Focus is on the
    top-level purchase), or not takeable at all. So where the gun is
    (`weapons.locations`, keyed by the Focus's id) is read by the source id
    (`charges._with_clips`, `reload`), and a gun never moved is in its
    owner's hand."""
    from kirby_combat.weapons import accessible_foci

    foci = {w.weapon_id for w in accessible_foci(man)}
    below = sorted(foci & (source.power_ids - {source.source_id}))
    if source.source_id not in foci and below:
        raise ClipWrong(
            f"{man.id!r}'s real-object weapon {source.name!r} (id "
            f"{source.source_id}) has its Accessible Focus on the purchases "
            f"under it ({', '.join(below)}), so it is {len(below)} objects "
            "sharing one clip; which of them holds the clip is undecided")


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
                clips: tuple[Clip, ...]) -> CombatSession:
    """State clips on ``combatant_id``'s person, as the fight starts."""
    from kirby_combat.session.events import ClipsCarried

    return _write_clip_event(session, ClipsCarried, combatant_id=combatant_id,
                             clips=tuple(clips))


def place_clips(session: CombatSession, clips: tuple[Clip, ...],
                position: Position | None) -> CombatSession:
    """State clips lying at ``position`` as the fight starts."""
    from kirby_combat.session.events import ClipsPlaced

    return _write_clip_event(session, ClipsPlaced, clips=tuple(clips),
                             position=position)


__all__ = [
    "CLIP_MOVES",
    "Calibre",
    "CalibreMissing",
    "CalibreWrong",
    "Carried",
    "Clip",
    "ClipOnGround",
    "ClipWrong",
    "ClipsNotIssued",
    "InGun",
    "PlacedClip",
    "WeaponCalibre",
    "calibre_of",
    "carry_clips",
    "check_calibres",
    "check_clip_event",
    "check_clip_use",
    "check_clips_issued",
    "check_statement",
    "clip_guns",
    "clips",
    "clips_issued",
    "fight_calibres",
    "fits",
    "gun_is_dry",
    "gun_name",
    "guns_on",
    "holds_a_loaded_gun_in_hand",
    "holds_an_empty_gun",
    "is_real_weapon",
    "issue_clips",
    "loaded_clip",
    "place_clips",
    "real_object",
    "rounds_left",
    "spare_clips",
    "state_calibres",
    "stated_calibres",
    "usable_by_another",
]
