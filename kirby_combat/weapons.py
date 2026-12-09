"""Weapons, and every other thing a man holds that can be taken off him.

THE ENGINE TRACKED NO WEAPONS, so a Disarm rolled to hit and took nothing
away (6E2 p.60's whole consequence was missing) and Takeaway could not be
offered at all. This module is where a held thing lives now: in its owner's
hand, in somebody else's, or on the ground at a point on the map.

WHAT COUNTS. 6E1 p.377: an Accessible Focus is easily taken from him and can be
struck by a Grab or another non-ranged attack; most weapons, shields and wands
are examples. An Inaccessible Focus cannot be Grabbed or attacked to take it
from him while he is fighting. So the thing that can be taken
is a purchase bought with HD's FOCUS modifier at OAF or IAF --- a gun, a club,
a shield, a ray-gun Multipower --- whether it sits in his powers or his
equipment, and it is the PURCHASE that is taken, with everything under it: a
Multipower bought OAF is one blaster, and every slot goes with it. A slot that
carries its own Accessible Focus inside a framework that does not is its own
object. RULING: two separate purchases each bought OAF are two objects, since
a build records no "these are the same gun".

WHERE IT IS. The log says, through one event kind, ``WeaponMoved``, which
carries where the thing ended up --- a holder, or a point on the ground ---
never a delta, so a replay folds the same place (the durations pattern,
`session/effects.py`). Nothing moved is in its owner's hand.

WHAT BEING WITHOUT IT DOES. A weapon out of its owner's hand is OFF for him,
for every reader: `apply_event` folds the out-of-hand set into his build the
way a Dispel's is (`actions/dispel.py`, `HeroWithPowersOff`), so his attacks,
defences and movement are read without it and nothing else needs telling.

RULING, labelled: in a POINTS fight, and for a Focus bought with points in
any fight, a weapon in somebody else's hand is useless to him. 6E1 p.380 lets
a player make a Focus usable by its owner alone or by anyone, at the same
cost, and HD records no choice; a points-bought Focus is its owner's Power.
So the man holding it denies it to its owner and fights with it no better
than without it.

IN A MONEY FIGHT a money weapon (one bought in the build's Equipment,
``Weapon.money``) is an object, not anyone's Power (6E2 p.198), so it works
for whoever holds it: `held_gear.held_purchases` puts it on the holder's
sheet under namespaced ids, at his STR. The fight's terms say which economy
it is (`ending.gear_economy`). Ownership does not move: it is still its
owner's to take back.

Either way its owner gets it back by taking it back (Disarm or Takeaway
against the holder) or picking it up off the ground.

NOT MODELLED: a Knocked Out man letting go (he generally lets go of the Focus,
6E1 p.377: usually, the GM's call); breaking a Focus by attacking it; Fast
Draw's Zero Phase pick-up (6E2 p.60); a weapon flying into or through a wall
(it lands on the line of the blow, inside the map's bounds).
"""
from __future__ import annotations
from kirby_combat.parts import parts_of

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Iterable

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession

#: 6E1 p.377: the Foci that can be taken away in combat.
ACCESSIBLE_FOCI = frozenset({"OAF", "IAF"})

#: What moved a weapon --- the ``cause`` a ``WeaponMoved`` records.
DISARMED = "disarm"            # 6E2 p.60: knocked flying
TAKEN = "takeaway"             # 6E2 p.67 / 6E1 p.377: wrenched away
PICKED_UP = "pick_up"          # 6E2 p.23, p.60: recovered off the ground
DROPPED = "drop"               # let fall by its owner: a Zero Phase Action (ruling, `holster`)
CAUSES = frozenset({DISARMED, TAKEN, PICKED_UP, DROPPED})


@dataclass(frozen=True)
class Weapon:
    """One Accessible Focus a combatant owns."""

    owner_id: str
    #: The focus purchase's own object id --- an identity, never a name.
    weapon_id: str
    name: str
    #: HD's FOCUS option: "OAF" or "IAF".
    focus: str
    #: This purchase's id and every purchase under it (a Multipower's slots).
    power_ids: frozenset[str]
    #: True when it was found in the build's Equipment section, False in its
    #: Powers. RULING (spec 2026-12-02 money gear): Equipment is money gear,
    #: Powers is points gear. Derived from the build, so it is stable and part
    #: of equality; nothing in a POINTS fight reads it.
    money: bool
    #: The hands it takes: 2 when bought Two-Handed (Required Hands, 6E2
    #: p.200; `grips.hands_needed`), else 1. Read off the build, like
    #: ``money``; what a pickup needs free (`grips.hand_to_take`).
    hands: int


@dataclass(frozen=True)
class OnGround:
    """Lying where it landed; ``position`` is None in a fight with no map."""

    position: Any


@dataclass(frozen=True)
class InHand:
    holder_id: str


# ---------------------------------------------------------------------------
# What a man owns
# ---------------------------------------------------------------------------

def _focus_of(purchase) -> str | None:
    """The purchase's OWN Accessible Focus option, or None.

    ``inherited=False``: a slot of an OAF Multipower is part of the pool's
    object, not an object of its own.
    """
    from kirby_cost.model.modifiers import find_modifier

    from kirby_combat.power_modifiers import _option

    try:
        focus = find_modifier(purchase, "FOCUS", inherited=False)
    except (AttributeError, TypeError):      # a stub with no modifier tree
        return None
    if focus is None:
        return None
    option = _option(focus)
    return option if option in ACCESSIBLE_FOCI else None


def _children(purchase) -> list:
    return parts_of(purchase)


def _ids_under(purchase) -> frozenset[str]:
    ids: set[str] = set()
    stack = [purchase]
    seen: set[int] = set()
    while stack:
        p = stack.pop()
        if id(p) in seen:
            continue
        seen.add(id(p))
        pid = getattr(p, "id", None)
        if pid not in (None, ""):
            ids.add(str(pid))
        stack.extend(_children(p))
    return frozenset(ids)


def _label(purchase) -> str:
    for attr in ("name", "alias", "display", "xmlid"):
        value = getattr(purchase, attr, None)
        if value:
            return str(value)
    return str(getattr(purchase, "id", "weapon"))


def accessible_foci(combatant) -> list[Weapon]:
    """Every Accessible Focus he OWNS, held or not.

    Read off his build as bought (``dispel.original_hero``), in the identity
    he is in (6E1 p.386: what he bought Only In Hero ID is not with him out
    of it). A combatant rebuilt from a snapshot has no build to read and owns
    nothing takeable, the stance `actions/dispel.py` takes for the same
    reason; a flat stat block has no build either.
    """
    from kirby_combat.actions.dispel import original_hero
    from kirby_combat.grips import hands_needed
    from kirby_combat.identity import in_play

    if getattr(combatant, "snapshot", None) is not None:
        return []
    state = getattr(combatant, "state", None)
    hero = getattr(combatant, "hero", None)
    if state is None or hero is None:
        return []
    build = original_hero(hero)
    owner = str(combatant.id)
    out: list[Weapon] = []
    seen: set[int] = set()

    def walk(purchases: Iterable[Any], money: bool) -> None:
        for p in purchases or []:
            # A slot is reachable both under its framework and in the
            # build's own list; it is one object.
            if id(p) in seen:
                continue
            seen.add(id(p))
            if not in_play(p, in_hero_id=state.in_hero_id):
                continue
            focus = _focus_of(p)
            if focus is not None and getattr(p, "id", None) not in (None, ""):
                out.append(Weapon(
                    owner_id=owner, weapon_id=str(p.id), name=_label(p),
                    focus=focus, power_ids=_ids_under(p), money=money,
                    hands=hands_needed(p),
                ))
                continue          # the whole purchase goes as one object
            walk(_children(p), money)

    walk(getattr(build, "powers", None), False)
    walk(getattr(build, "equipment", None), True)
    return out


def money_weapons(combatant) -> list[Weapon]:
    """His Accessible Foci that are money gear (bought as Equipment): what
    can change hands in a MONEY fight, and so the only money gear whose
    Charges travel (`held_gear`, `charges`). Not the set the money RULES
    read; that is `money_attack_sources`."""
    return [w for w in accessible_foci(combatant) if w.money]


@dataclass(frozen=True)
class MoneyAttackSource:
    """One purchase in his Equipment that makes at least one attack: a
    weapon in the sense 6E2 p.198-199 (Weapon Familiarity, STR Minimum)
    read. A framework is one source with its slots under it."""

    owner_id: str
    #: The top-level Equipment purchase's id. A takeable weapon's
    #: `Weapon.weapon_id` is the same id when its Focus is on this purchase.
    source_id: str
    name: str
    #: This purchase's id and every purchase under it.
    power_ids: frozenset[str]
    #: True when it is money gear (Equipment), False for a points-bought
    #: Real Weapon (`real_attack_sources`): whose owner takes no Weapon
    #: Familiarity penalty with it (Peter's ruling 2026-12-08).
    money: bool


def money_attack_sources(combatant) -> list[MoneyAttackSource]:
    """His top-level Equipment purchases that make an attack: THE money
    weapons, for every money rule (final review F1, 2026-12-02).

    Top-level: a framework's slots belong to their framework (kirby-cost
    also lists them in the section; they are counted once, under it).
    Makes an attack: the purchase or a part under it has an attack xmlid,
    the same test `HeroCombatant._attacks_from_build` builds attacks with.
    Read off his build as bought (``dispel.original_hero``), in the
    identity he is in, as `accessible_foci` reads it; a snapshot-rebuilt
    combatant has no build and so none (a MONEY fight refuses him,
    `money_gear.check_builds_present`).

    Whatever its Focus, or none: 6E2 p.198 asks about a weapon, not about
    whether it can be taken. Binoculars or armor bought in Equipment make
    no attack and are not here. What can change HANDS is the narrower
    `money_weapons` (Accessible Foci only).

    ALTERNATIVE CONSIDERED: one definition for both (Accessible Foci in
    Equipment). Rejected: an OIF gun then had no Weapon Familiarity, while
    OAF binoculars were refused for lacking a group.
    """
    return _attack_sources(combatant, "equipment", money=True,
                           keep=lambda purchase: True)


def real_attack_sources(session: "CombatSession", combatant) -> list[MoneyAttackSource]:
    """His weapons the Weapon Familiarity rules read (6E2 p.198) in THIS
    fight: his money weapons in a MONEY fight (`money_attack_sources`, as
    always), plus every points purchase bought Real Weapon (6E2 p.200) when
    the fight tracks real objects (Peter's ruling 2026-12-08: another man
    may use it, so it needs a group like any gear).

    A log with no terms predates both and reads as a POINTS fight with no
    real objects (`ending.predates_gear_economy`): nothing. A Real Weapon
    anywhere in or under a top-level purchase makes that purchase a source.
    """
    from kirby_combat.ending import is_money_fight, predates_gear_economy, real_objects_on

    if predates_gear_economy(session):
        return []
    out: list[MoneyAttackSource] = []
    if is_money_fight(session):
        out.extend(money_attack_sources(combatant))
    if real_objects_on(session):
        out.extend(w.source for w in real_weapon_sources(combatant))
    return out


@dataclass(frozen=True)
class RealWeaponSource:
    """One points-bought Real Weapon and whether it holds ammunition."""

    source: MoneyAttackSource
    #: It has Charges (`charges.charge_pool`): a clip goes in it. A blade has none.
    charged: bool


def _has_charges(man, source_id: str) -> bool:
    """Whether his top-level purchase ``source_id`` has a Charges supply: the
    one test for `RealWeaponSource.charged` and `ammunition._charged_sources`."""
    from kirby_combat.charges import charge_pool
    from kirby_combat.grips import purchase_of

    return charge_pool(purchase_of(man, source_id)) is not None


def real_weapon_sources(combatant) -> tuple[RealWeaponSource, ...]:
    """His Real Weapons (6E2 p.200) read off his build, with no fight: every
    top-level points purchase with a Real Weapon in or under it, as
    `real_attack_sources` lists them when the fight tracks real objects. A
    framework is one source, under the framework's id."""
    from kirby_combat.ammunition import is_real_weapon

    sources = _attack_sources(
        combatant, "powers", money=False,
        keep=lambda p: any(is_real_weapon(x) for x in [p, *_parts_below(p)]))
    return tuple(RealWeaponSource(s, _has_charges(combatant, s.source_id))
                 for s in sources)


def _attack_sources(combatant, section: str, *, money: bool,
                    keep) -> list[MoneyAttackSource]:
    """The top-level purchases of one build section that make an attack and
    pass ``keep`` (see `money_attack_sources`)."""
    from kirby_combat.actions.dispel import original_hero
    from kirby_combat.hero_view import _ATTACK_XMLIDS
    from kirby_combat.identity import in_play

    if getattr(combatant, "snapshot", None) is not None:
        return []
    state = getattr(combatant, "state", None)
    hero = getattr(combatant, "hero", None)
    if state is None or hero is None:
        return []
    purchases = list(getattr(original_hero(hero), section, None) or [])
    inside = {id(part) for p in purchases for part in _parts_below(p)}

    def makes_an_attack(purchase) -> bool:
        stack, seen = [purchase], set()
        while stack:
            p = stack.pop()
            if id(p) in seen:
                continue
            seen.add(id(p))
            if not in_play(p, in_hero_id=state.in_hero_id):
                continue
            if (getattr(p, "xmlid", None) or "").upper() in _ATTACK_XMLIDS:
                return True
            stack.extend(_children(p))
        return False

    owner = str(combatant.id)
    return [MoneyAttackSource(owner_id=owner, source_id=str(p.id), name=_label(p),
                              power_ids=_ids_under(p), money=money)
            for p in purchases
            if id(p) not in inside and makes_an_attack(p) and keep(p)]


def _parts_below(purchase) -> list:
    """Every purchase under ``purchase``, at any depth (not itself)."""
    out, stack, seen = [], list(_children(purchase)), set()
    while stack:
        p = stack.pop()
        if id(p) in seen:
            continue
        seen.add(id(p))
        out.append(p)
        stack.extend(_children(p))
    return out


# ---------------------------------------------------------------------------
# Where everything is, folded from the log
# ---------------------------------------------------------------------------

def locations(session: "CombatSession") -> dict[tuple[str, str], InHand | OnGround]:
    """(owner, weapon) -> where it is, for every weapon the log has moved.

    A weapon absent from the map is where it started: in its owner's hand.
    """
    from kirby_world.scene import Position

    out: dict[tuple[str, str], InHand | OnGround] = {}
    for evt in session.event_log:
        if getattr(evt, "kind", None) != "WeaponMoved":
            continue
        key = (evt.owner_id, evt.weapon_id)
        if evt.holder_id:
            out[key] = InHand(evt.holder_id)
        else:
            out[key] = OnGround(
                Position(evt.x, evt.y, evt.z) if evt.on_map else None)
    return out


def out_of_hand_ids(session: "CombatSession", combatant_id: str) -> frozenset[str]:
    """The power ids of his own weapons that are not in his hand now.

    What `dispel.fold_dispel` leaves out of his build.
    """
    combatant = session.combatants.get(combatant_id)
    if combatant is None:
        return frozenset()
    where = locations(session)
    off: set[str] = set()
    # IN ITS HOLSTER is out of his hand too (`grips.HOLSTERED`): stated so,
    # or put there, and off his sheet until he draws it.
    from kirby_combat.grips import holstered_weapon_ids

    holstered = holstered_weapon_ids(session, combatant_id)
    for w in accessible_foci(combatant):
        place = where.get((w.owner_id, w.weapon_id))
        if (place is not None and place != InHand(combatant_id)) or w.weapon_id in holstered:
            off |= w.power_ids
    return frozenset(off)


@dataclass(frozen=True)
class WeaponsInPlay:
    """Who is holding what, and what is lying on the ground.

    Assembled by the loop (enumeration holds no session) the way
    ``slot_allocation`` and ``spent_charges`` are.
    """

    #: holder id -> every Accessible Focus in his hands: his own that he has
    #: kept, and anybody else's he has taken.
    held: dict[str, tuple[Weapon, ...]]
    on_ground: tuple[tuple[Weapon, Any], ...]
    #: combatant id -> the hands nothing is in (`grips.free_hands`), for
    #: every combatant: what a pickup needs (the pickup ruling, `grips`).
    free_hands: dict[str, frozenset[str]]
    #: (owner id, weapon id) -> what is left in it (`charges.Ammunition`),
    #: None for a weapon nothing limits. Every Accessible Focus in the fight,
    #: so an offer can say what it is worth (the pick-up offer).
    ammunition: dict[tuple[str, str], Any]
    #: (owner id, weapon id) of each Accessible Focus another man can use
    #: (`ammunition.usable_by_another`): what a pick-up offer may call
    #: useless to him or not.
    usable_by_another: frozenset[tuple[str, str]]
    #: Each clip lying on the ground with rounds in it, and where (None in
    #: a fight with no map): what ``pick_up_clip`` offers (`clip_offers`).
    #: Empty in a fight with no clips issued.
    ground_clips: tuple[tuple[Any, Any], ...]
    #: combatant id -> ``(name, calibre)`` of each clip gun on him
    #: (`ammunition.guns_on`), for every combatant: what an offer says a
    #: clip fits.
    clip_guns_on: dict[str, tuple[tuple[str, Any], ...]]
    #: combatant id -> ``pool id as he sees it -> rounds loaded`` for each
    #: clip gun he can fire (`charges.clip_rounds`), for every combatant:
    #: what caps a Multiple Attack's shots from it. Empty with no clips.
    clip_rounds: dict[str, dict[str, int]]

    def held_by(self, combatant_id: str) -> tuple[Weapon, ...]:
        return self.held.get(combatant_id, ())

    def free_hands_of(self, combatant_id: str) -> frozenset[str]:
        if combatant_id not in self.free_hands:
            raise KeyError(f"{combatant_id!r} is not in this fight: no hands to count")
        return self.free_hands[combatant_id]


def weapons_in_play(session: "CombatSession") -> WeaponsInPlay:
    from kirby_combat.ammunition import ClipOnGround, clips, clips_issued, guns_on, usable_by_another
    from kirby_combat.charges import ammunition_of, clip_rounds
    from kirby_combat.grips import purchase_of, free_hands

    where = locations(session)
    ammunition: dict[tuple[str, str], Any] = {}
    held: dict[str, list[Weapon]] = {}
    ground: list[tuple[Weapon, Any]] = []
    usable: set[tuple[str, str]] = set()
    for combatant in session.combatants.values():
        for w in accessible_foci(combatant):
            if usable_by_another(session, w):
                usable.add((w.owner_id, w.weapon_id))
            ammunition[(w.owner_id, w.weapon_id)] = ammunition_of(
                session, w.owner_id, purchase_of(combatant, w.weapon_id))
            place = where.get((w.owner_id, w.weapon_id), InHand(w.owner_id))
            if isinstance(place, InHand):
                held.setdefault(place.holder_id, []).append(w)
            else:
                ground.append((w, place.position))
    issued = clips_issued(session)
    ground_clips = tuple((c, p.position) for c, p in clips(session).values()
                         if isinstance(p, ClipOnGround) and c.rounds > 0) if issued else ()
    return WeaponsInPlay(
        held={k: tuple(v) for k, v in held.items()}, on_ground=tuple(ground),
        free_hands={str(cid): free_hands(session, str(cid))
                    for cid in session.combatants},
        ammunition=ammunition, usable_by_another=frozenset(usable),
        ground_clips=ground_clips,
        clip_guns_on={str(cid): guns_on(session, str(cid)) if issued else ()
                      for cid in session.combatants},
        clip_rounds={str(cid): clip_rounds(session, str(cid)) if issued else {}
                     for cid in session.combatants})


def find_weapon(session: "CombatSession", owner_id: str, weapon_id: str) -> Weapon | None:
    owner = session.combatants.get(owner_id)
    if owner is None:
        return None
    return next((w for w in accessible_foci(owner) if w.weapon_id == weapon_id), None)


def holder_of(session: "CombatSession", weapon: Weapon) -> str | None:
    """Who has it in hand, or None when it is on the ground --- or when its
    owner owns no such thing (a hand-built offer is not taken on trust)."""
    if find_weapon(session, weapon.owner_id, weapon.weapon_id) != weapon:
        return None
    place = locations(session).get((weapon.owner_id, weapon.weapon_id),
                                   InHand(weapon.owner_id))
    return place.holder_id if isinstance(place, InHand) else None


def on_ground(session: "CombatSession", weapon: Weapon) -> bool:
    """Is it lying on the ground (and does its owner own it)?"""
    if find_weapon(session, weapon.owner_id, weapon.weapon_id) != weapon:
        return False
    return isinstance(locations(session).get((weapon.owner_id, weapon.weapon_id)),
                      OnGround)


def ground_position(session: "CombatSession", weapon: Weapon):
    place = locations(session).get((weapon.owner_id, weapon.weapon_id))
    if not isinstance(place, OnGround):
        raise ValueError(f"{weapon.name!r} is not on the ground")
    return place.position


# ---------------------------------------------------------------------------
# Moving one
# ---------------------------------------------------------------------------

def move_weapon(
    session: "CombatSession", weapon: Weapon, *, by_id: str, cause: str,
    holder_id: str | None, position,
) -> "CombatSession":
    """Record where ``weapon`` is now: in ``holder_id``'s hand, or on the
    ground at ``position`` (None in a fight with no map)."""
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import WeaponMoved, make_author_combatant

    if cause not in CAUSES:
        raise ValueError(f"unknown weapon move cause {cause!r}; one of {sorted(CAUSES)}")
    if holder_id is not None and position is not None:
        raise ValueError("a weapon is in a hand or on the ground, not both")
    on_map = holder_id is None and position is not None
    return apply_event(session, WeaponMoved(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1,
        timestamp=datetime.now(timezone.utc),
        author=make_author_combatant(by_id),
        owner_id=weapon.owner_id, weapon_id=weapon.weapon_id,
        weapon_name=weapon.name, holder_id=holder_id or "",
        on_map=on_map,
        x=float(position.x) if on_map else 0.0,
        y=float(position.y) if on_map else 0.0,
        z=float(position.z) if on_map else 0.0,
        cause=cause, by_id=by_id,
    ))


# ---------------------------------------------------------------------------
# The two contests
# ---------------------------------------------------------------------------

def str_body(roller, strength: int) -> tuple[int, list[int]]:
    """1d6 per 5 STR, counted as Normal Damage BODY (6E2 p.60, p.64)."""
    from kirby_combat.resolution.damage import _body_for_normal_die

    dice = max(0, int(strength) // 5)
    faces = list(roller.roll_dice(dice, 6)) if dice else []
    return sum(_body_for_normal_die(v) for v in faces), faces


def disarm_contest(roller, *, attacker_str: int, defender_str: int) -> dict:
    """6E2 p.60: each rolls 1d6 per 5 STR and counts Normal Damage BODY, and a higher attacker total or a tie means the Disarm works."""
    a, a_faces = str_body(roller, attacker_str)
    d, d_faces = str_body(roller, defender_str)
    return {"attacker_str": int(attacker_str), "defender_str": int(defender_str),
            "attacker_body": a, "defender_body": d,
            "attacker_dice": a_faces, "defender_dice": d_faces,
            "won": a >= d}


def wrench_contest(roller, *, attacker_str: int, defender_str: int) -> dict:
    """Wrenching a Grabbed Focus away. 6E2 p.67 sends a Grab of a weapon to
    "normal Grab rules"; 6E1 p.377 states them for a Focus: it is knocked loose
    if the attack rolls more BODY than the defender's STR roll does. MORE: a
    tie leaves it where it is, which is
    also the Grab's own tie rule (6E2 p.64, the holder keeps his hold)."""
    a, a_faces = str_body(roller, attacker_str)
    d, d_faces = str_body(roller, defender_str)
    return {"attacker_str": int(attacker_str), "defender_str": int(defender_str),
            "attacker_body": a, "defender_body": d,
            "attacker_dice": a_faces, "defender_dice": d_faces,
            "won": a > d}


def disarm_landing(session: "CombatSession", attacker_id: str, target_id: str,
                   metres: float):
    """Where a Disarmed weapon lands: 6E2 p.60, flies 1d6+1 meters the way the blow went (the attacker picks, within reach).

    RULING: the attacker's choice is straight on along the line of the blow,
    from him through the man he disarmed --- away from them both and the one
    direction a chooser never has to be asked for. It stops at the map's
    bounds. None in a fight with no map.
    """
    import math

    from kirby_world.occupancy import position_of
    from kirby_world.scene import Position

    scene = getattr(session, "scene", None)
    if scene is None:
        return None
    here = position_of(scene, attacker_id)
    there = position_of(scene, target_id)
    if here is None or there is None:
        return None
    dx, dy = there.x - here.x, there.y - here.y
    length = math.hypot(dx, dy)
    ux, uy = (dx / length, dy / length) if length else (1.0, 0.0)
    x, y = there.x + ux * metres, there.y + uy * metres
    b = scene.bounds
    x = min(max(x, float(b.min_x)), float(b.max_x))
    y = min(max(y, float(b.min_y)), float(b.max_y))
    return Position(x, y, there.z)


def knock_away(session: "CombatSession", weapon: Weapon, *, attacker_id: str,
               target_id: str, roller) -> tuple["CombatSession", dict]:
    """The Disarm's consequence: the weapon flies 1d6+1m (6E2 p.60)."""
    metres = float(sum(roller.roll_dice(1, 6)) + 1)
    landing = disarm_landing(session, attacker_id, target_id, metres)
    session = move_weapon(session, weapon, by_id=attacker_id, cause=DISARMED,
                          holder_id=None, position=landing)
    return session, {
        "weapon_owner_id": weapon.owner_id, "weapon_id": weapon.weapon_id,
        "weapon_name": weapon.name, "flew_m": metres,
        "landing": ([landing.x, landing.y, landing.z]
                    if landing is not None else None),
    }


__all__ = [
    "ACCESSIBLE_FOCI", "DISARMED", "TAKEN", "PICKED_UP",
    "Weapon", "OnGround", "InHand", "WeaponsInPlay",
    "MoneyAttackSource", "accessible_foci", "money_attack_sources", "real_attack_sources", "RealWeaponSource", "real_weapon_sources", "money_weapons", "locations", "out_of_hand_ids", "weapons_in_play",
    "find_weapon", "holder_of", "on_ground", "ground_position", "move_weapon",
    "disarm_contest", "wrench_contest", "disarm_landing", "knock_away",
    "str_body",
]


def attacks_in_sight(combatant) -> list:
    """His attacks that come out of a weapon anyone can see: an Obvious
    Accessible Focus (6E1 Focus: Obvious is readily apparent, Inobvious is
    not). What another man can know he is armed with --- the page's
    "carries" line (`judgement.weapons_in_sight`) and every tactic that
    asks whether an ENEMY is armed read this, so the doctrine never names a
    derringer the page says nobody can see.
    """
    seen: set[str] = set()
    for w in accessible_foci(combatant):
        if w.focus == "OAF":
            seen |= w.power_ids
    return [a for a in (getattr(combatant, "attacks", None) or [])
            if str(getattr(a, "source_id", "")) in seen]
