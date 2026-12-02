"""STR Minimum: what a money weapon asks of the man holding it (6E2 p.201).

A weapon bought with money states the STR it was made for. Below that
minimum, the wielder is -1 OCV and -1 DC for every 5 STR (or fraction) he
is short. A melee weapon adds damage only for STR above the minimum (the
Doubling Rule still caps it). A gun never adds STR. The Heroic template's
CANNOTADD adder ("STR Min. Cannot Add/Subtract Damage") means STR adds
nothing at all.

WHEN IT IS READ. Only in a MONEY fight (`ending.is_money_fight`), and only
on a money weapon: a top-level Equipment purchase that makes an attack,
whatever its Focus (`weapons.money_attack_sources`, the one definition
every money rule reads; a held weapon is read as its owner's). A points-bought Focus in Powers gets no STR
Minimum check, and a POINTS fight never calls the parser. That keeps every
POINTS fight what it was (controller ruling R2, 2026-12-02).

THE NUMBER. HD's STRMINIMUM option is only a cost band ("9-13"); the
minimum itself is the option's alias, which HD and kirby-arsenal write as
the exact number (kirby-cost `AliasedPick`). The number is never guessed
from the band. If it is missing or is not a whole number,
`StrMinimumUnreadable` is raised. `check_str_minimums` raises it when the
fight starts (`loop.run.check_fight_ready`), so an unreadable number
never comes up mid-fight (rulings R1, R3).

WHERE IT ACTS. `actions/recording._fold_session_cvs`, the one door every
attack takes, adds the two deltas beside the impaired arm and the climbing
penalty. An Area attack rolls against its point in `area_attack._aim`, which
adds the OCV delta itself; its damage reaches each victim through the door.

ALTERNATIVE CONSIDERED: reading STR Minimum in `hero_view._build_attack_power`
into `AttackPower.str_min`. Rejected (R2): that runs in every fight, POINTS
included, so a POINTS fight would call a parser that can raise. Reading it
off the purchase, here and only in a MONEY fight, keeps it out of the POINTS
path. `AttackPower.str_min` stays 0.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from kirby_combat.models import AttackPower
    from kirby_combat.session.combat_session import CombatSession

#: Every 5 STR (or fraction) short is one step of -1 OCV / -1 DC (6E2 p.201).
_STEP = 5


class StrMinimumUnreadable(ValueError):
    """A purchase carries STR Minimum, but its number cannot be read."""


def _str_minimum_modifier(purchase: Any):
    from kirby_cost.model.modifiers import find_modifier

    return find_modifier(purchase, "STRMINIMUM")


def _name(purchase: Any) -> str:
    for attr in ("name", "alias", "xmlid"):
        value = getattr(purchase, attr, None)
        if value:
            return str(value)
    return "purchase"


def str_minimum_of(purchase: Any) -> int:
    """The STR Minimum this purchase was bought with: the integer in
    STRMINIMUM's option alias. 0 if it has no STR Minimum.

    Raises `StrMinimumUnreadable`, naming the purchase and what it found,
    when the alias is missing, empty or not a whole number. The cost band
    ("9-13") is never used to guess it.
    """
    mod = _str_minimum_modifier(purchase)
    if mod is None:
        return 0
    found = (getattr(mod, "source_option_alias", "") or "").strip()
    try:
        return int(found)
    except ValueError:
        band = getattr(mod, "option_id", None) or "?"
        raise StrMinimumUnreadable(
            f"{_name(purchase)!r} (id {getattr(purchase, 'id', None)}) has STR "
            f"Minimum (band {band}) but its number reads {found!r}; the option "
            f"alias must be the minimum's whole number") from None


def cannot_add_of(purchase: Any) -> bool:
    """True when its STR Minimum bought "STR Min. Cannot Add/Subtract
    Damage" (the Heroic template's CANNOTADD adder)."""
    mod = _str_minimum_modifier(purchase)
    if mod is None:
        return False
    return any((getattr(a, "xmlid", "") or "").upper() == "CANNOTADD"
               for a in (getattr(mod, "assigned_adders", None) or []))


def _walk(purchases):
    """Each purchase and every part under it, once."""
    from kirby_combat.parts import parts_of

    stack, seen = list(purchases or []), set()
    while stack:
        p = stack.pop()
        if id(p) in seen:
            continue
        seen.add(id(p))
        yield p
        stack.extend(parts_of(p))


def money_source_of(session: CombatSession, attacker_id: str,
                    power: AttackPower):
    """``(owner id, MoneyAttackSource, purchase)`` for the money weapon this
    attack was built from, or None when it is not money gear.

    The weapon is one of its OWNER's `weapons.money_attack_sources` (the
    one definition every money rule reads, final review F1): his own, or
    one in his hand under its namespaced id (`held_gear.owner_of_held_id`).
    ``purchase`` is the owner's own purchase the attack was built from,
    read off his build as bought, where its STR Minimum is read (a slot
    inherits its framework's through kirby-cost's `find_modifier`).
    """
    from kirby_combat.actions.dispel import original_hero
    from kirby_combat.held_gear import owner_of_held_id
    from kirby_combat.weapons import money_attack_sources

    source_id = getattr(power, "source_id", None)
    if source_id in (None, "") or attacker_id not in session.combatants:
        return None
    key = str(source_id)
    held = owner_of_held_id(key, reader_id=attacker_id,
                            combatant_ids=session.combatants)
    owner_id, original = held if held is not None else (attacker_id, key)
    owner = session.combatants.get(owner_id)
    if owner is None:
        return None
    source = next((s for s in money_attack_sources(owner)
                   if original in s.power_ids), None)
    if source is None:
        return None
    purchase = next((p for p in _walk(getattr(original_hero(owner.hero),
                                              "equipment", None))
                     if str(getattr(p, "id", "")) == original), None)
    return None if purchase is None else (owner_id, source, purchase)


def str_minimum_deltas(session: CombatSession, attacker_id: str,
                       power: AttackPower) -> tuple[int, int]:
    """``(ocv_delta, dc_delta)`` for this attack's STR Minimum (6E2 p.201).

    ``(0, 0)`` unless the fight is MONEY and the attack comes from money gear
    with a STR Minimum. With STR ``s`` and minimum ``m``:

    * ``short = ceil(max(0, m - s) / 5)``: -short OCV, -short DC;
    * a weapon that adds STR (``uses_str``) adds only ``s - m`` of it (none
      with CANNOTADD). The DC delta takes away what ``hero_view`` added
      beyond that, re-adding from the pre-STR dice so the Doubling Rule is
      `kirby_cost.engine.damage`'s, not a second copy;
    * a gun never adds STR, so only ``short`` applies.
    """
    from kirby_combat.ending import is_money_fight

    found = money_source_of(session, attacker_id, power)
    purchase = None if found is None else found[2]
    # The fight's economy is asked only for money gear that carries a STR
    # Minimum, so every other attack reads the fight exactly as before (the
    # stance `held_gear.held_purchases` takes); for such gear, a fight with
    # no terms raises `FightTermsMissing` (no default).
    if (purchase is None or _str_minimum_modifier(purchase) is None
            or not is_money_fight(session)):
        return 0, 0
    combatant = session.combatants[attacker_id]
    minimum = str_minimum_of(purchase)
    if minimum <= 0:
        return 0, 0
    strength = int(combatant.combat_stats().str_)
    short = math.ceil(max(0, minimum - strength) / _STEP)
    dc = -short
    if power.uses_str:
        from kirby_cost.engine.damage import Dice, augment_with_str, damage_classes

        kind = power.damage_type
        base = power.unaugmented
        if base is None:        # hero_view added no STR: these are the dice
            base = Dice(full=power.damage_dice, half=power.half_die,
                        plus_one=power.plus_one, minus_one=power.minus_one)
        counts = 0 if cannot_add_of(purchase) else max(0, strength - minimum)
        added = max(0, strength)          # what hero_view added (none at <= 0)
        dc += (damage_classes(augment_with_str(base, kind, counts), kind)
               - damage_classes(augment_with_str(base, kind, added), kind))
    return -short, dc


#: 6E2 p.200: a weapon he has no Weapon Familiarity with is -3 OCV.
UNFAMILIAR_OCV = -3


def familiarity_ocv_delta(session: CombatSession, attacker_id: str,
                          power: AttackPower) -> int:
    """-3 when a MONEY fight's money weapon is fired by a man with no Weapon
    Familiarity covering its stated group (6E2 p.200), else 0.

    The weapon is one of its owner's `weapons.money_attack_sources`, whatever
    its Focus. Its group is its OWNER's statement (`weapon_groups.group_of`,
    `WeaponGroupMissing` if there is none); the familiarity is the FIRER's,
    read off his build as bought (`dispel.original_hero`) through kirby-cost's
    `weapon_familiarities`, which counts a group's kinds and the four free
    kinds (6E1 p.96). Ruling 2 (Peter, 2026-12-02): the owner is checked too.
    """
    from kirby_combat.ending import is_money_fight

    found = money_source_of(session, attacker_id, power)
    # As in `str_minimum_deltas`: the economy is asked only for money gear.
    if found is None or not is_money_fight(session):
        return 0
    from kirby_cost.engine.familiarity import weapon_familiarities

    from kirby_combat.actions.dispel import original_hero
    from kirby_combat.weapon_groups import group_of, wf_template

    owner_id, source, _purchase = found
    group = group_of(session, owner_id, source.source_id)
    attacker = session.combatants[attacker_id]
    familiar = weapon_familiarities(original_hero(attacker.hero), wf_template())
    return 0 if group in familiar else UNFAMILIAR_OCV


def check_str_minimums(session: CombatSession) -> None:
    """Refuse a MONEY fight in which any fighter's money weapon has a STR
    Minimum whose number cannot be read. Raises `StrMinimumUnreadable`
    naming the fighter and the weapon. A no-op in a POINTS fight.

    Every purchase under each of his `weapons.money_attack_sources` is
    read, including a framework's slots: the same set `str_minimum_deltas`
    would read mid-fight. Equipment that makes no attack (binoculars,
    armor) is not a weapon and is not read. Read off the build as bought
    (`dispel.original_hero`), so a held weapon is read once, as its owner's.
    """
    from kirby_combat.ending import is_money_fight

    if not is_money_fight(session):
        return
    from kirby_combat.actions.dispel import original_hero
    from kirby_combat.weapons import money_attack_sources

    for cid, combatant in session.combatants.items():
        hero = getattr(combatant, "hero", None)
        if hero is None:
            continue
        ids = {i for s in money_attack_sources(combatant) for i in s.power_ids}
        for purchase in _walk(getattr(original_hero(hero), "equipment", None)):
            if str(getattr(purchase, "id", "")) not in ids:
                continue
            try:
                str_minimum_of(purchase)
            except StrMinimumUnreadable as err:
                raise StrMinimumUnreadable(f"fighter {cid!r}: {err}") from None


class MoneyRulesNeedTheBuild(RuntimeError):
    """A MONEY fight with a combatant rebuilt from a snapshot."""


def check_builds_present(session: CombatSession) -> None:
    """Refuse a MONEY fight in which any combatant was rebuilt from a
    snapshot (``combatant.snapshot is not None``). Raises
    `MoneyRulesNeedTheBuild` naming him. A no-op in a POINTS fight.

    A snapshot carries his stats, not his build, so no money rule could
    read him: he would have no money weapons, no STR Minimum and no Weapon
    Familiarity, and his money weapons could not change hands. Refusing
    is the rule; carrying on without them would be a different fight
    (final review F4, 2026-12-02).
    """
    from kirby_combat.ending import is_money_fight

    if not is_money_fight(session):
        return
    for cid, combatant in session.combatants.items():
        if getattr(combatant, "snapshot", None) is not None:
            raise MoneyRulesNeedTheBuild(
                f"fighter {cid!r} was restored from a snapshot, which has no "
                "build: a MONEY fight's rules read every fighter's build. "
                "Rebuild him from his build to fight for money")


__all__ = [
    "UNFAMILIAR_OCV",
    "MoneyRulesNeedTheBuild",
    "StrMinimumUnreadable",
    "cannot_add_of",
    "check_builds_present",
    "check_str_minimums",
    "familiarity_ocv_delta",
    "money_source_of",
    "str_minimum_deltas",
    "str_minimum_of",
]
