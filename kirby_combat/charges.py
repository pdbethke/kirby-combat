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

6E1 p.334: "Each slot of a Charges power lets the character use the power
the defined number of times per day." Charges are uses.

A FRAMEWORK'S CHARGES ARE ONE SUPPLY. 6E1 p.409: "the Multipower as a
whole has as many Charges as are bought for the reserve; each slot does not
have that many Charges --- all the slots, taken together, have that many
Charges" (and p.403: such slots "do not cost END"). So uses are counted by
POOL (`charge_pool`): a power's own id when it carries the Charges, its
framework's when the reserve does. The slots of a charged Multipower had no
Charges at all here and fired without limit (42 slots in the local library).

COUNTED BY THE POWER'S OWN ID, never its xmlid. Doc carries a Shotgun and
a Colt Peacemaker and BOTH are RKA, so counting by type would empty one
gun by firing the other. That is the same "identity is an id" rule
`_power_action_id` already refuses to bend --- matching on xmlid + name is
what once made 630 corpus objects share a token.
"""
from __future__ import annotations

import re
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


def charge_pool(power: Any) -> tuple[str, int] | None:
    """``(pool id, how many uses it holds)`` for a build power, or None when
    nothing limits it: its own Charges, else its framework reserve's (6E1
    p.403, p.409). NONE IS NOT ZERO, as for `charges_on`."""
    own = charges_on(power)
    if own is not None:
        return str(getattr(power, "id", "")), own
    parent = getattr(power, "parent", None)
    if parent is not None:
        shared = charges_on(parent)
        if shared is not None:
            return str(getattr(parent, "id", "")), shared
    return None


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
    """`power id -> pool id` for every purchase on his build AS BOUGHT that
    draws on a pool other than its own: the slots of a charged framework.

    The build as bought (`dispel.original_hero`), at any depth, not the
    build in play: which pool a slot draws on is structure, and a use
    fired while the slot was in his hand still counts against its reserve
    after the weapon has left it.
    """
    from kirby_combat.actions.dispel import original_hero
    from kirby_combat.parts import parts_of

    out: dict[str, str] = {}
    hero = getattr(combatant, "hero", None) if combatant is not None else None
    if hero is None:
        return out
    build = original_hero(hero)
    stack = [*(getattr(build, "powers", None) or []),
             *(getattr(build, "equipment", None) or [])]
    seen: set[int] = set()
    while stack:
        power = stack.pop()
        if id(power) in seen:
            continue
        seen.add(id(power))
        pool = charge_pool(power)
        if pool is not None and pool[0] != str(getattr(power, "id", "")):
            out[str(getattr(power, "id", ""))] = pool[0]
        stack.extend(parts_of(power))
    return out


class _Supplies:
    """Who a use is counted against: ``(owner id, pool id)``.

    A MONEY WEAPON'S CHARGES ARE THE WEAPON'S. In a money fight a gun is an
    object (6E2 p.200, `held_gear`), so a shot from it comes out of the
    gun, whoever fires it: its owner's shots and every holder's draw on one
    supply, keyed by the owner and the pool's own id (the reserve's when
    the reserve carries the Charges, 6E1 p.409). A holder fires it under
    its `held_gear.held_id`, which this reads back to the owner's key.
    Only a held money weapon is ever fired under a held id, so in a POINTS
    fight every supply is the firer's own, as before.
    """

    def __init__(self, session: Any):
        self.combatants = getattr(session, "combatants", None) or {}
        self._pools: dict[str, dict[str, str]] = {}

    def pools(self, owner_id: str) -> dict[str, str]:
        if owner_id not in self._pools:
            self._pools[owner_id] = _pools_of(self.combatants.get(owner_id))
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
            # Keeping a Charged Constant power up (`upkeep`, 6E1 p.403).
            supply = supplies.of(str(getattr(event, "combatant_id", "")),
                                 str(getattr(event, "power_source_id", "") or ""))
            out[supply] = out.get(supply, 0) + 1
            continue
        if kind == "ClipChanged":
            # A FRESH CLIP (6E1 p.371, `reload`): uses restart from here.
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
                # 6E1 p.329: an Autofire burst "must ... use up Charges ...
                # for each shot", and its use row says how many it fired
                # (`actions/autofire_attack.py`). Every other use is one.
                shots = payload.get("shots_fired")
                used = 1 if shots is None else int(shots)
                supply = supplies.of(user, str(source))
                out[supply] = out.get(supply, 0) + used
    return out


def spent_charges(session: Any, combatant_id: str) -> dict[str, int]:
    """`pool id -> how many Charges are gone from it`, keyed as this
    combatant's own views key it: a power's own id, or its framework's when
    the reserve carries the Charges (`charge_pool`); a held money weapon's
    under its `held_gear.held_id`. A supply is the weapon's, not the
    firer's (`_Supplies`): in a money fight what its owner and every other
    holder fired is gone for him too.
    """
    combatant = (getattr(session, "combatants", None) or {}).get(combatant_id)
    in_hand = _held_pools(combatant)
    out: dict[str, int] = {}
    for supply, used in _uses(session).items():
        key = _Supplies.as_seen_by(combatant_id, supply)
        if supply[0] == combatant_id or key in in_hand:
            out[key] = used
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
# Clips (6E1 p.371)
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
    """How many clips its Charges come in. 6E1 p.371: "Charges are normally
    purchased in a single 'clip'"; HD's ``CLIPS`` adder at level L is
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
    """HD's ``INCREASEDRELOAD`` option (6E1 p.371's Increased Reloading Time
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
    """How many fresh clips have gone into that pool this fight. Counted
    against its supply (`_Supplies`): a money weapon's clips are part of
    the weapon, whoever changed them."""
    supplies = _Supplies(session)
    supply = supplies.of(combatant_id, pool_id)
    return sum(1 for e in (getattr(session, "event_log", None) or [])
               if getattr(e, "kind", "") == "ClipChanged"
               and supplies.of(str(getattr(e, "combatant_id", "")),
                               str(getattr(e, "pool_id", ""))) == supply)
