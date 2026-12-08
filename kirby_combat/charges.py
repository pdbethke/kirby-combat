"""Ammunition --- how many uses a Charged power has, and how many are gone.

`HeroCombatState.used_charges` has existed a long time: declared,
documented as "Power xmlid -> number of charges spent in this combat",
and serialized in BOTH directions. Nothing ever wrote it and nothing ever
read it, so nobody in any fight this engine has run has ever had to
reload. PeterB found it with one question: "are you recording ammo?"

The counts were in the builds the whole time. HSEG's Colt Peacemaker is
`<MODIFIER XMLID="CHARGES" OPTIONID="SIX">`, the Winchester '73 has
sixteen, and Doc Holliday's coach gun has ONE --- which he has been firing
four times a fight.

6E1 p.332: each slot of a Charges power is that many uses a day. Charges are uses.

WHOSE SUPPLY A USE COMES OUT OF is decided by what the Charges are bought
on (`charge_pool`; Peter's ruling 2026-12-02):

- A Power Framework's (Multipower reserve, VPP pool, Elemental Control):
  ONE supply for every slot (6E1 p.401, p.407; p.371 on a Multipower's
  overall Charges; Hero Designer's manual p.25 makes Charges the exception
  to its "the item's own modifier wins" rule).
- A List's: EACH item's own. A List is HD's grouping of powers that share
  common modifiers (HD manual p.25), and a common modifier applies to each
  item. Powers meant to share fuel buy an Endurance Reserve (6E1 p.371).
  Before 0.42.0 a List's Charges were one shared supply here.
- A Compound Power's: the whole power's. It is one power, so its parts draw
  on the Compound's supply. Before 0.42.0 a part never ran dry.

Where a use is COUNTED (`_pools_of`) is read off the build as bought, at
any depth, so it is the key `has_charges_left` checks for every power, and
a slot out of play (Dispelled, or out of the identity it was bought for)
keeps its past uses on its reserve.

COUNTED BY THE POWER'S OWN ID, never its xmlid. Doc carries a Shotgun and
a Colt Peacemaker and BOTH are RKA, so counting by type would empty one
gun by firing the other. That is the same "identity is an id" rule
`_power_action_id` already refuses to bend --- matching on xmlid + name is
what once made 630 corpus objects share a token.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

#: HD writes the count as a WORD in OPTIONID ("SIX") and as a numeral in
#: the rendered alias. The numeral is read first because it needs no table
#: and covers counts this map has never heard of; the words are the
#: fallback for a build whose alias did not survive.
_WORDS = {
    "ZERO": 0, "ONE": 1, "TWO": 2, "THREE": 3, "FOUR": 4, "FIVE": 5,
    "SIX": 6, "SEVEN": 7, "EIGHT": 8, "NINE": 9, "TEN": 10, "TWELVE": 12,
    "SIXTEEN": 16, "TWENTY": 20, "THIRTYTWO": 32, "SIXTYFOUR": 64,
    "ONEHUNDRED": 100, "TWOHUNDRED": 200, "TWOFIFTY": 250,
}


def charges_on(power: Any) -> int | None:
    """How many uses this power has, or None when it is not limited.

    NONE IS NOT ZERO. "Unlimited" and "empty" must never be the same
    answer --- confusing them would silently switch off every innate power
    in the corpus.
    """
    for mod in (getattr(power, "assigned_modifiers", None) or []):
        if (getattr(mod, "xmlid", "") or "").upper() != "CHARGES":
            continue
        numeral = re.search(r"\d+", str(getattr(mod, "alias_for_vector", "") or ""))
        if numeral:
            return int(numeral.group(0))
        word = (getattr(mod, "option_id", "") or "").upper().replace(" ", "")
        if word in _WORDS:
            return _WORDS[word]
        return None
    return None


def _supply(power: Any) -> tuple[str, int, Any] | None:
    """``(pool id, capacity, the purchase carrying the Charges)``, or None
    when nothing limits ``power``. Its own Charges first; else the nearest
    enclosing purchase that carries Charges (`enclosing_purchases`: a
    Compound's ``main_power``, a slot's ``parent``, any depth), keyed by
    what that purchase is (module doc)."""
    from kirby_cost.model.modifiers import enclosing_purchases

    own = charges_on(power)
    if own is not None:
        return str(getattr(power, "id", "")), own, power
    item = power
    for enclosing in enclosing_purchases(power):
        count = charges_on(enclosing)
        if count is not None:
            if _shares_its_charges(enclosing):
                return str(getattr(enclosing, "id", "")), count, enclosing
            # A List's Charges are each item's own (HD manual p.25); the
            # item is the purchase directly inside the List on this walk.
            return str(getattr(item, "id", "")), count, enclosing
        item = enclosing
    return None


def _shares_its_charges(container: Any) -> bool:
    """True for a Power Framework or a Compound Power (one supply for what
    is inside), False for a List (each item its own). Anything else holding
    purchases is a kind this rule has not been decided for, and raises."""
    from kirby_cost.io.framework_access import framework_kind
    from kirby_cost.objects.list import List
    from kirby_cost.objects.powers.compound_power import CompoundPower

    if framework_kind(container) is not None or isinstance(container, CompoundPower):
        return True
    if isinstance(container, List):
        return False
    raise TypeError(
        f"Charges on a {type(container).__name__} "
        f"{getattr(container, 'xmlid', '?')!r} enclosing a purchase: not a "
        "Power Framework, List or Compound Power, so whether its slots share "
        "one supply is undecided (charges._shares_its_charges)")


def charge_pool(power: Any) -> tuple[str, int] | None:
    """``(pool id, how many uses it holds)`` for a build power, or None when
    nothing limits it (module doc: a framework's or Compound's supply is
    shared, a List's is each item's). NONE IS NOT ZERO, as for
    `charges_on`."""
    supply = _supply(power)
    return None if supply is None else (supply[0], supply[1])


def charge_carrier(power: Any) -> Any:
    """The purchase whose Charges modifier limits ``power`` (itself, or the
    framework, List or Compound around it), or None. Its clips and reload
    time are read off that modifier (6E1 p.369)."""
    supply = _supply(power)
    return None if supply is None else supply[2]


def has_charges_left(source: Any, spent: dict[str, int] | None) -> bool:
    """Is there a use left in this build power, given ``spent`` (the
    `spent_charges` count)? A power nothing limits never runs dry, and a
    power with no build behind it (``source`` None) is not limited."""
    if source is None:
        return True
    pool = charge_pool(source)
    if pool is None:
        return True                      # innate: never runs dry
    key, capacity = pool                 # a framework's slots share one
    return (spent or {}).get(key, 0) < capacity


def _pools_of(combatant: Any) -> dict[str, str]:
    """`power id -> pool id` for every purchase on his build AS BOUGHT, at
    any depth, that draws on a pool other than its own id: a charged
    framework's slots, a Compound's parts, an item inside a charged
    Compound inside a List. Which pool a use counts against is structure,
    so it is read off the build itself (`dispel.original_hero`), never his
    build in play: a slot Dispelled or out of his identity keeps its past
    uses on its reserve, and a money weapon's fired while in his hand still
    count against its reserve after it has left. It agrees with
    `charge_pool` for every power (one rule, `_supply`)."""
    from kirby_combat.actions.dispel import original_hero
    from kirby_combat.parts import parts_of

    hero = getattr(combatant, "hero", None) if combatant is not None else None
    if hero is None:
        return {}
    build = original_hero(hero)
    stack = [*(getattr(build, "powers", None) or []),
             *(getattr(build, "equipment", None) or [])]
    out: dict[str, str] = {}
    seen: set[int] = set()
    while stack:
        power = stack.pop()
        if id(power) in seen:
            continue
        seen.add(id(power))
        stack.extend(parts_of(power))
        pid = str(getattr(power, "id", ""))
        pool = charge_pool(power)
        if pool is not None and pool[0] != pid:
            out[pid] = pool[0]
    return out


def _counts_money(session: Any) -> bool:
    """Whether Charges are counted the MONEY way: in a MONEY fight, where a
    money weapon's Charges travel with it. A log with no terms at all
    predates money gear and is counted as the POINTS fight it was
    (`ending.predates_gear_economy`), so nothing here ever raises for a
    missing economy and a POINTS count is the count it always was."""
    from kirby_combat.ending import is_money_fight, predates_gear_economy

    return not predates_gear_economy(session) and is_money_fight(session)


class _Supplies:
    """Who a use is counted against: ``(owner id, pool id)``.

    A MONEY WEAPON'S CHARGES ARE THE WEAPON'S. In a money fight a gun is an
    object (6E2 p.198, `held_gear`), so a shot from it comes out of the
    gun, whoever fires it: its owner's shots and every holder's draw on one
    supply, keyed by the owner and the pool's own id (`charge_pool`, read
    through the same `_pools_of` a POINTS fight uses). A holder fires it
    under its `held_gear.held_id`, which this reads back to the owner's
    key. Used in a MONEY fight only (`_counts_money`); a POINTS fight
    counts each man's own uses (`_spent_charges_points`).
    """

    def __init__(self, session: Any):
        self.combatants = getattr(session, "combatants", None) or {}
        self._pools: dict[str, dict[str, str]] = {}

    def pools(self, owner_id: str) -> dict[str, str]:
        if owner_id not in self._pools:
            owner = self.combatants.get(owner_id)
            self._pools[owner_id] = _pools_of(owner)
        return self._pools[owner_id]

    def of(self, user_id: str, key: str) -> tuple[str, str]:
        from kirby_combat.held_gear import owner_of_held_id

        held = owner_of_held_id(key, reader_id=user_id,
                                combatant_ids=self.combatants)
        owner, raw = held if held is not None else (user_id, key)
        return owner, self.pools(owner).get(raw, raw)

    @staticmethod
    def as_seen_by(reader_id: str, supply: tuple[str, str]) -> str:
        from kirby_combat.held_gear import held_id

        owner, pool = supply
        return pool if owner == reader_id else held_id(owner, pool)


def _uses(session: Any) -> dict[tuple[str, str], int]:
    """`(owner id, pool id) -> uses gone`, for every supply in the fight.

    Folded from the log rather than tracked, like everything else in this
    engine that a caller would otherwise have to keep in step by hand.
    Attribution needs both halves the resolvers emit: `ActionDeclared`
    carries who, `ActionResolved` carries what.
    """
    supplies = _Supplies(session)
    out: dict[tuple[str, str], int] = {}
    declared_by: dict[str, str] = {}
    for event in list(getattr(session, "event_log", None) or []):
        kind = getattr(event, "kind", "")
        if kind == "ChargeSpent":
            # Keeping a Charged Constant power up (`upkeep`, 6E1 p.401).
            supply = supplies.of(str(getattr(event, "combatant_id", "")),
                                 str(getattr(event, "power_source_id", "") or ""))
            out[supply] = out.get(supply, 0) + 1
            continue
        if kind == "ClipChanged":
            # A FRESH CLIP (6E1 p.369, `reload`): uses restart from here.
            # One naming a clip is a clip gun's, folded by `ammunition.clips`.
            if getattr(event, "clip_id", ""):
                continue
            out[supplies.of(str(getattr(event, "combatant_id", "")),
                            str(getattr(event, "pool_id", "")))] = 0
            continue
        if kind == "ActionDeclared":
            declared_by[getattr(event, "id", "")] = str(getattr(event, "combatant_id", ""))
        elif kind == "ActionResolved":
            user = declared_by.get(getattr(event, "declaration_event_id", ""))
            if user is None:
                continue
            payload = getattr(event, "result_payload", None) or {}
            source = payload.get("power_source_id")
            if source:
                # 6E1 p.327: an Autofire burst must spend a Charge for every
                # shot, and its use row says how many it fired
                # (`actions/autofire_attack.py`). Every other use is one.
                shots = payload.get("shots_fired")
                used = 1 if shots is None else int(shots)
                supply = supplies.of(user, str(source))
                out[supply] = out.get(supply, 0) + used
    return out


def spent_charges(session: Any, combatant_id: str) -> dict[str, int]:
    """`pool id -> how many Charges are gone from it`, keyed as this
    combatant's own views key it: the pool `charge_pool` names (a power's
    own id, a List item's own id, or its framework's or Compound's).

    In a MONEY fight a money weapon's supply is the weapon's, not the
    firer's (`_Supplies`): what its owner and every other holder fired is
    gone for him too, and a held one is keyed by its `held_gear.held_id`.
    In a POINTS fight (or a log with no terms) it is his own uses
    (`_spent_charges_points`).

    A CLIP GUN (`ammunition.clip_guns`: a real-object weapon in a fight with
    `ClipsIssued`) is counted off the clip loaded in it instead
    (`_with_clips`); every other power keeps the count above.
    """
    from kirby_combat.ammunition import clip_guns

    counted = _spent_charges_by_economy(session, combatant_id)
    guns = clip_guns(session)
    return _with_clips(session, combatant_id, counted, guns) if guns else counted


def _spent_charges_by_economy(session: Any, combatant_id: str) -> dict[str, int]:
    """`spent_charges` before clips: the MONEY count or the POINTS count."""
    if not _counts_money(session):
        return _spent_charges_points(session, combatant_id)
    combatant = (getattr(session, "combatants", None) or {}).get(combatant_id)
    in_hand = _held_pools(combatant)
    out: dict[str, int] = {}
    for supply, used in _uses(session).items():
        key = _Supplies.as_seen_by(combatant_id, supply)
        if supply[0] == combatant_id or key in in_hand:
            out[key] = used
    return out


def _with_clips(session: Any, combatant_id: str, counted: dict[str, int],
                guns: dict[tuple[str, str], int]) -> dict[str, int]:
    """``counted`` with each clip gun's entry read off its loaded clip.

    `spent_charges` stays the one dict every reader takes (the menu's
    `has_charges_left`, the Autofire cap, upkeep, Self-Destruct, reload), so
    a clip gun's entry is stated in its terms: one clip's Charges less the
    rounds in the clip loaded now. ``capacity - entry`` is then exactly the
    rounds left (`ammunition.rounds_left`, the one count of rounds; one
    clip's Charges as `ammunition.clip_guns` reads them), and
    `has_charges_left` is ``rounds left > 0``. Keyed as he sees the gun: its
    pool id when it is his, its `held_gear.held_id` when another man's is in
    his hand (`weapons.locations`). A gun of another man's not in his hand
    is not his to read.

    ALTERNATIVE CONSIDERED: giving `has_charges_left` the session and a
    clip branch of its own. Rejected: five callers take the dict, and each
    would need the same branch; one translation here cannot drift from them.
    """
    out = dict(counted)
    for key, capacity, rounds in _clip_guns_seen(session, combatant_id, guns):
        out.pop(key, None)            # the use count is not the clip's
        if rounds is not None:
            out[key] = capacity - rounds
    return out


def _clip_guns_seen(session: Any, combatant_id: str,
                    guns: dict[tuple[str, str], int]) -> list[tuple[str, int, int | None]]:
    """``(key as he sees it, one clip's Charges, rounds loaded)`` for every
    clip gun; rounds None for another man's gun not in his hand (not his
    to read). Keyed as `_with_clips` keys it."""
    from kirby_combat.ammunition import InGun, clips
    from kirby_combat.held_gear import held_id
    from kirby_combat.weapons import InHand, locations

    where = locations(session)
    loaded = {p: c.rounds for c, p in clips(session).values() if isinstance(p, InGun)}
    supplies = _Supplies(session)
    out: list[tuple[str, int, int | None]] = []
    for (owner_id, weapon_id), capacity in guns.items():
        _, pool = supplies.of(owner_id, weapon_id)
        key = pool if owner_id == combatant_id else held_id(owner_id, pool)
        holder = where.get((owner_id, weapon_id), InHand(owner_id))
        seen = owner_id == combatant_id or holder == InHand(combatant_id)
        # `ammunition.rounds_left`, read off the one fold for every gun.
        out.append((key, capacity,
                    loaded.get(InGun(owner_id, weapon_id), 0) if seen else None))
    return out


def clip_rounds(session: Any, combatant_id: str) -> dict[str, int]:
    """``pool id as he sees it -> rounds in the clip loaded`` for each clip
    gun he can fire (his own, or another man's in his hand), keyed as
    `spent_charges` keys it. Empty in a fight with no clips issued. What
    caps a sequence of shots from one gun (a Multiple Attack, 6E2 p.73;
    each shot spends a round, 6E1 p.332)."""
    from kirby_combat.ammunition import clip_guns

    guns = clip_guns(session)
    return {key: rounds for key, _, rounds in _clip_guns_seen(session, combatant_id, guns)
            if rounds is not None} if guns else {}


def _spent_charges_points(session: Any, combatant_id: str) -> dict[str, int]:
    """`pool id -> how many Charges this combatant has used from it`, the
    POINTS count: his own uses, each counted under the pool `_pools_of`
    reads off his build as bought (the key `has_charges_left` checks).

    Folded from the log rather than tracked, like everything else in this
    engine that a caller would otherwise have to keep in step by hand.
    Attribution needs both halves the resolvers emit: `ActionDeclared`
    carries who, `ActionResolved` carries what.
    """
    out: dict[str, int] = {}
    mine: set[str] = set()
    pools = _pools_of((getattr(session, "combatants", None) or {}).get(combatant_id))
    for event in list(getattr(session, "event_log", None) or []):
        kind = getattr(event, "kind", "")
        if kind == "ChargeSpent":
            # Keeping a Charged Constant power up (`upkeep`, 6E1 p.401).
            if getattr(event, "combatant_id", "") == combatant_id:
                source = str(getattr(event, "power_source_id", "") or "")
                key = pools.get(source, source)
                out[key] = out.get(key, 0) + 1
            continue
        if kind == "ClipChanged":
            # A FRESH CLIP (6E1 p.369, `reload`): uses restart from here.
            # One naming a clip is a clip gun's (`ammunition.clips`).
            if (getattr(event, "combatant_id", "") == combatant_id
                    and not getattr(event, "clip_id", "")):
                out[str(getattr(event, "pool_id", ""))] = 0
            continue
        if kind == "ActionDeclared":
            if getattr(event, "combatant_id", "") == combatant_id:
                mine.add(getattr(event, "id", ""))
        elif kind == "ActionResolved":
            if getattr(event, "declaration_event_id", "") not in mine:
                continue
            payload = getattr(event, "result_payload", None) or {}
            source = payload.get("power_source_id")
            if source:
                # 6E1 p.327: an Autofire burst must spend a Charge for every
                # shot, and its use row says how many it fired
                # (`actions/autofire_attack.py`). Every other use is one.
                shots = payload.get("shots_fired")
                used = 1 if shots is None else int(shots)
                key = pools.get(str(source), str(source))
                out[key] = out.get(key, 0) + used
    return out


def _held_pools(combatant: Any) -> frozenset[str]:
    """The pool ids, as he sees them, of the other men's money weapons in
    his hand now (`dispel.HeroWithPowersOff.held`): the only supplies not
    his own that he can draw on."""
    from kirby_combat.parts import parts_of

    stack = list(getattr(getattr(combatant, "hero", None), "held", None) or [])
    out: set[str] = set()
    seen: set[int] = set()
    while stack:
        power = stack.pop()
        if id(power) in seen:
            continue
        seen.add(id(power))
        pool = charge_pool(power)
        if pool is not None:
            out.add(pool[0])
        stack.extend(parts_of(power))
    return frozenset(out)


# ---------------------------------------------------------------------------
# Clips (6E1 p.369)
# ---------------------------------------------------------------------------

def _charges_modifier(power: Any):
    for mod in (getattr(power, "assigned_modifiers", None) or []):
        if (getattr(mod, "xmlid", "") or "").upper() == "CHARGES":
            return mod
    return None


def _adder(mod: Any, xmlid: str):
    for adder in (getattr(mod, "assigned_adders", None) or []):
        if (getattr(adder, "xmlid", "") or "").upper() == xmlid:
            return adder
    return None


def clips_on(power: Any) -> int:
    """How many clips its Charges come in. 6E1 p.369: Charges usually come in one clip; HD's ``CLIPS`` adder at level L is
    "x[LVL] Clips" with LVLPOWER 2, i.e. 2^L clips. The Charges option is
    the count in ONE clip. A power with no Charges has no clips (0)."""
    mod = _charges_modifier(power)
    if mod is None:
        return 0
    clips = _adder(mod, "CLIPS")
    if clips is None:
        return 1
    return 2 ** int(getattr(clips, "levels", 0) or 0)


def increased_reload(power: Any) -> str | None:
    """HD's ``INCREASEDRELOAD`` option (6E1 p.369's Increased Reloading Time
    table: EXTRAPHASE = 2 Full Phases, TURN, MINUTE ...), or None for the
    ordinary Full Phase."""
    mod = _charges_modifier(power)
    adder = _adder(mod, "INCREASEDRELOAD") if mod is not None else None
    if adder is None:
        return None
    opt = getattr(getattr(adder, "_selected_option", None), "xmlid", None) \
        or getattr(adder, "option_id", None)
    return str(opt or "").upper() or None


def clips_changed(session: Any, combatant_id: str, pool_id: str) -> int:
    """How many fresh clips have gone into that pool this fight. In a MONEY
    fight counted against its supply (`_Supplies`): a money weapon's clips
    are part of the weapon, whoever changed them. In a POINTS fight, the
    clips he put in himself, as before money gear."""
    # A row naming a clip is a clip gun's reload (`ammunition.clips`), not a
    # clip bought with the power.
    log = [e for e in getattr(session, "event_log", None) or []
           if not getattr(e, "clip_id", "")]
    if not _counts_money(session):
        return sum(1 for e in log
                   if getattr(e, "kind", "") == "ClipChanged"
                   and getattr(e, "combatant_id", "") == combatant_id
                   and str(getattr(e, "pool_id", "")) == pool_id)
    supplies = _Supplies(session)
    supply = supplies.of(combatant_id, pool_id)
    return sum(1 for e in log
               if getattr(e, "kind", "") == "ClipChanged"
               and supplies.of(str(getattr(e, "combatant_id", "")),
                               str(getattr(e, "pool_id", ""))) == supply)


# ---------------------------------------------------------------------------
# What is left, said where a chooser reads it
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Ammunition:
    """What is left in one weapon: its Charges now, what a clip holds, and
    the spare clips not yet changed (6E1 p.332, p.369).

    THE DEFECT IT CLOSES. The count was exact and folded from the log, and
    no offer a chooser reads stated it: Doc Holliday dropped his empty
    shotgun to draw his Colt, then took the same shotgun back up, reasoning
    that his revolver "may be empty" (O.K. Corral, 2026-12-07). The draw,
    drop and pick-up offers now carry `describe()`.
    """

    left: int
    capacity: int
    spare_clips: int

    def describe(self) -> str:
        spare = (f"{self.spare_clips} spare clip"
                 + ("" if self.spare_clips == 1 else "s"))
        if self.left > 0:
            out = f"{self.left} of {self.capacity} Charges left"
            return out + (f", {spare}" if self.spare_clips else "")
        if self.spare_clips:
            return f"empty; {spare}, a Full Phase to change (6E1 p.369)"
        # What he CARRIES, never that the gun is done for: rounds that fit
        # may be lying around or on a dead enemy (Peter, 2026-12-07).
        return "empty, no spare clips"


def ammunition_of(session: Any, owner_id: str, purchase: Any) -> Ammunition | None:
    """What is left in ``purchase``, a weapon ``owner_id`` bought, or None
    when nothing limits it. NONE IS NOT FULL: an unlimited weapon has no
    count to state. Counted against the owner's supply (`spent_charges`,
    `clips_changed`), the key `has_charges_left` checks."""
    pool = charge_pool(purchase)
    if pool is None:
        return None
    clip_gun = _clip_gun_of(session, owner_id, purchase)
    if clip_gun is not None:
        return _clip_ammunition(session, owner_id, clip_gun, pool[1])
    key, capacity = pool
    used = spent_charges(session, owner_id).get(key, 0)
    clips = clips_on(charge_carrier(purchase))
    spare = max(0, clips - 1 - clips_changed(session, owner_id, key))
    return Ammunition(left=max(0, capacity - used), capacity=capacity, spare_clips=spare)


def _clip_gun_of(session: Any, owner_id: str, purchase: Any) -> str | None:
    """The weapon id when ``purchase`` is (or is a slot of) one of
    ``owner_id``'s clip guns (`ammunition.clip_guns`), else None."""
    from kirby_combat.ammunition import clip_guns

    guns = [w for o, w in clip_guns(session) if o == owner_id]
    if not guns:
        return None
    pool = charge_pool(purchase)[0]
    supplies = _Supplies(session)
    return next((w for w in guns if supplies.of(owner_id, w)[1] == pool), None)


def _clip_ammunition(session: Any, owner_id: str, weapon_id: str,
                     one_clip: int) -> Ammunition:
    """What is left in a clip gun: the rounds in the clip loaded in it, that
    clip's capacity (``one_clip``, its Charges, when none is loaded), and
    the clips of its calibre on the person of whoever holds it (6E1 p.369;
    none when it lies on the ground)."""
    from kirby_combat.ammunition import calibre_of, loaded_clip, spare_clips
    from kirby_combat.weapons import InHand, locations

    loaded = loaded_clip(session, owner_id, weapon_id)
    holder = locations(session).get((owner_id, weapon_id), InHand(owner_id))
    spare = (spare_clips(session, holder.holder_id, calibre_of(session, owner_id, weapon_id))
             if isinstance(holder, InHand) else 0)
    return Ammunition(left=0 if loaded is None else loaded.rounds,
                      capacity=one_clip if loaded is None else loaded.capacity,
                      spare_clips=spare)
