"""STR Minimum: what a money weapon asks of the man holding it (6E2 p.199).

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

#: Every 5 STR (or fraction) short is one step of -1 OCV / -1 DC (6E2 p.199).
_STEP = 5


class StrMinimumUnreadable(ValueError):
    """A purchase carries STR Minimum, but its number cannot be read."""


class StrMinimumInconsistent(ValueError):
    """An Autofire weapon's listed STR Minimum is under Autofire's +5."""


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
    from kirby_combat.weapons import real_attack_sources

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
    source = next((s for s in real_attack_sources(session, owner)
                   if original in s.power_ids), None)
    if source is None:
        return None
    section = "equipment" if source.money else "powers"
    purchase = next((p for p in _walk(getattr(original_hero(owner.hero),
                                              section, None))
                     if str(getattr(p, "id", "")) == original), None)
    return None if purchase is None else (owner_id, source, purchase)


def _grip_of_power(session: CombatSession, attacker_id: str,
                   power: AttackPower) -> str | None:
    """The hand(s) holding the weapon this attack comes from, in HIS hands
    (his own, or a held one by its namespaced id): `wounds.hands_of_power`,
    the one reading of it. `GripsMissing` if the fight never stated it."""
    from kirby_combat.wounds import hands_of_power

    return hands_of_power(session, attacker_id, power.source_id)


def _one_hand_or_both(grip: str | None, purchase: Any) -> str | None:
    """``"one"`` or ``"both"`` for a gripped weapon, None for one in no hand
    (holstered, or out of his hands): no hand is on it, so the hands change
    nothing. A Two-Handed weapon held with one hand cannot be (`grips`
    refuses it): refused here too rather than computed."""
    from kirby_combat.grips import BOTH, HOLSTERED, TWO, GripsWrong, required_hands

    if grip is None or grip == HOLSTERED:
        return None
    if required_hands(purchase) == TWO and grip != BOTH:
        raise GripsWrong(f"{_name(purchase)!r} needs two hands but is held in "
                         f"one ({grip!r}); grips cannot state that")
    return "both" if grip == BOTH else "one"


def _str_adds_damage(power: AttackPower, purchase: Any) -> bool:
    """Where STR adds no damage (a gun, or CANNOTADD) the hands cost OCV, not
    STR Minimum (6E2 p.199); the one definition both terms use."""
    return bool(power.uses_str) and not cannot_add_of(purchase)


def effective_str_minimum(session: CombatSession, *, attacker_id: str,
                          power: AttackPower, purchase: Any, shots: int,
                          braced: bool) -> int:
    """The STR Minimum this man must meet, the listed one adjusted by the
    hands on the weapon (6E2 p.199-200):

    * both hands on a One-Handed weapon: -3 (6E2 p.199);
    * one shot from an Autofire weapon: -5 (6E2 p.199, ruling below);
    * one hand on a One-and-a-Half-Handed weapon that adds STR to damage:
      +2 (6E2 p.199; where STR adds nothing the cost is OCV instead,
      `hands_ocv_delta`);
    * braced, a Ranged weapon: -5 (6E2 p.60, p.199; scope ruling below).

    RULING (controller, 2026-12-03): the -3 for two hands on a One-Handed
    weapon applies to any such weapon, a dagger included. 6E2 p.200 lets the
    GM forbid it for a very small weapon; we do not model that.

    RULING (Peter, 2026-12-03): the listed minimum INCLUDES Autofire's +5
    (kirby-arsenal builds it so), so one shot takes it back off. ``shots`` is
    how many this use fires: 1 for a plain attack, the burst's size for an
    Autofire offer (a burst of one counts as a single shot). A burst keeps
    the listed number. Required, never defaulted (R1).

    6E2 p.60 (with p.199): a Brace lowers a Ranged weapon's STR Minimum by
    5. MONEY-only scope RULING (Peter, 2026-12-03): it is read only here,
    behind `str_minimum_deltas`' MONEY gate. ``braced`` is whether he is braced
    (`actions.brace.braced`); required, never defaulted (R1).
    `str_minimum_deltas` reads it off the fight's log, so a replay gets
    the same answer.

    RULING (controller, 2026-12-04), on 6E2 p.60 and p.199-200: the
    adjusted minimum is never below 0. The pages lower a minimum and say
    nothing of a floor; a minimum is STR he needs, so below 0 it would
    count as STR he has (`str_minimum_deltas` adds ``s - m`` of his STR to
    damage), which no page grants.

    The grip is read only when the purchase carries a STR Minimum or
    One-and-a-Half Required Hands; a fight that never stated it raises
    `GripsMissing` (no default). Later tasks add more terms here.
    """
    from kirby_combat.grips import ONE, ONEANDAHALF, required_hands

    if shots < 1:
        raise ValueError(f"shots must be at least 1, got {shots!r}")
    listed = str_minimum_of(purchase)
    if listed > 0 and power.autofire is not None and shots == 1:
        listed -= _SINGLE_SHOT_AUTOFIRE_STR_MIN_REDUCTION
    required = required_hands(purchase)
    if listed <= 0 and required != ONEANDAHALF:
        return listed
    steadied = (_BRACED_RANGED_STR_MIN_REDUCTION
                if braced and listed > 0 and power.is_ranged else 0)
    hands = _one_hand_or_both(_grip_of_power(session, attacker_id, power),
                              purchase)
    if hands == "both" and required == ONE:
        adjusted = listed - _TWO_HANDS_STR_MIN_REDUCTION - steadied
    elif (hands == "one" and required == ONEANDAHALF
            and _str_adds_damage(power, purchase)):
        adjusted = listed + _ONE_HAND_ON_HALF_STR_MIN_INCREASE - steadied
    else:
        adjusted = listed - steadied
    return max(0, adjusted)


def hands_ocv_delta(session: CombatSession, attacker_id: str,
                    power: AttackPower) -> int:
    """-1 OCV for a One-and-a-Half-Handed weapon used one-handed where STR
    adds no damage (a gun, or CANNOTADD), else 0 (6E2 p.199). MONEY fights'
    money weapons only; the weapon's STR Minimum is unchanged then."""
    from kirby_combat.ending import is_money_fight
    from kirby_combat.grips import ONEANDAHALF, required_hands

    found = money_source_of(session, attacker_id, power)
    if found is None or required_hands(found[2]) != ONEANDAHALF:
        return 0
    purchase = found[2]
    if not is_money_fight(session):
        return 0
    hands = _one_hand_or_both(_grip_of_power(session, attacker_id, power),
                              purchase)
    if hands == "one" and not _str_adds_damage(power, purchase):
        return _HALF_HANDED_ONE_HAND_OCV
    return 0


def str_minimum_deltas(session: CombatSession, attacker_id: str,
                       power: AttackPower, *, shots: int) -> tuple[int, int]:
    """``(ocv_delta, dc_delta)`` for this attack's STR Minimum (6E2 p.199).

    ``(0, 0)`` unless the fight is MONEY and the attack comes from money gear
    with a STR Minimum. With STR ``s`` and minimum ``m``:

    * ``short = ceil(max(0, m - s) / 5)``: -short OCV, -short DC;
    * a weapon that adds STR (``uses_str``) adds only ``s - m`` of it (none
      with CANNOTADD). The DC delta takes away what ``hero_view`` added
      beyond that, re-adding from the pre-STR dice so the Doubling Rule is
      `kirby_cost.engine.damage`'s, not a second copy;
    * a gun never adds STR, so only ``short`` applies.

    ``shots`` is how many this use fires (`effective_str_minimum`). Whether
    he is braced (6E2 p.60) is read off the log (`actions.brace.braced`),
    so the -5 for a braced Ranged weapon reaches every caller the same way.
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
    if str_minimum_of(purchase) <= 0:
        return 0, 0
    from kirby_combat.actions.brace import braced

    minimum = effective_str_minimum(session, attacker_id=attacker_id,
                                    power=power, purchase=purchase,
                                    shots=shots,
                                    braced=braced(session, attacker_id))
    strength = int(combatant.combat_stats().str_)
    short = math.ceil(max(0, minimum - strength) / _STEP)
    dc = -short
    if power.uses_str:
        from kirby_cost.engine.damage import Dice, add_strength, damage_class_row

        from kirby_combat.damage_classes import advantage_of

        kind, worth = power.damage_type, advantage_of(power)
        base = power.unaugmented
        if base is None:        # hero_view added no STR: these are the dice
            base = Dice(full=power.damage_dice, half=power.half_die,
                        plus_one=power.plus_one, minus_one=power.minus_one)
        counts = 0 if cannot_add_of(purchase) else max(0, strength - minimum)
        added = max(0, strength)          # what hero_view added (none at <= 0)

        def dcs_with(used: int) -> int:
            dice, row = add_strength(base, kind, used, advantage=worth)
            return (row if row is not None
                    else damage_class_row(dice, kind, advantage=worth))

        dc += dcs_with(counts) - dcs_with(added)
    return -short, dc


#: 6E2 p.199: Autofire adds 5 to a STR Minimum; a single shot does not owe
#: it, and a listed Autofire minimum under it is refused (`check_str_minimums`).
_SINGLE_SHOT_AUTOFIRE_STR_MIN_REDUCTION = 5
#: 6E2 p.60 (with p.199): braced, a Ranged weapon's STR Minimum is 5 less.
#: MONEY-only scope RULING (Peter, 2026-12-03).
_BRACED_RANGED_STR_MIN_REDUCTION = 5
#: 6E2 p.199: two hands on a One-Handed weapon lower its STR Minimum by 3.
_TWO_HANDS_STR_MIN_REDUCTION = 3
#: 6E2 p.199: one hand on a One-and-a-Half-Handed weapon raises it by 2.
_ONE_HAND_ON_HALF_STR_MIN_INCREASE = 2
#: 6E2 p.199: a One-and-a-Half-Handed gun used one-handed is -1 OCV.
_HALF_HANDED_ONE_HAND_OCV = -1

#: 6E2 p.198: a weapon he has no Weapon Familiarity with is -3 OCV.
UNFAMILIAR_OCV = -3


def familiarity_ocv_delta(session: CombatSession, attacker_id: str,
                          power: AttackPower) -> int:
    """-3 when a money weapon in a MONEY fight, or a Real Weapon in a fight
    that tracks real objects (`weapons.real_attack_sources`), is fired by a
    man with no Weapon Familiarity covering its stated group (6E2 p.198),
    else 0.

    The weapon is one of its owner's `weapons.money_attack_sources`, whatever
    its Focus. Its group is its OWNER's statement (`weapon_groups.group_of`,
    `WeaponGroupMissing` if there is none); the familiarity is the FIRER's,
    read off his build as bought (`dispel.original_hero`) through kirby-cost's
    `weapon_familiarities`, which counts a group's kinds and the four free
    kinds (6E1 p.94). Ruling 2 (Peter, 2026-12-02): for MONEY gear the owner
    is checked too. CALL (Peter, 2026-12-08): the owner of a Real Weapon
    bought with points takes no penalty with it (the skill is in his
    Focus's price); anyone else holding it does.
    """
    from kirby_combat.ending import is_money_fight

    found = money_source_of(session, attacker_id, power)
    # `money_source_of` finds only what this fight reads: money gear in a
    # MONEY fight, or a Real Weapon in a fight that tracks real objects.
    if found is None:
        return 0
    from kirby_cost.engine.familiarity import weapon_familiarities

    from kirby_combat.actions.dispel import original_hero
    from kirby_combat.weapon_groups import group_of, wf_template

    owner_id, source, _purchase = found
    if not source.money and owner_id == attacker_id:
        return 0            # CALL (Peter, 2026-12-08): his own points Focus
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
                listed = str_minimum_of(purchase)
            except StrMinimumUnreadable as err:
                raise StrMinimumUnreadable(f"fighter {cid!r}: {err}") from None
            # RULING (Peter, 2026-12-03), 6E2 p.199: an Autofire weapon's
            # listed minimum includes the +5, so one under 5 is inconsistent
            # data (a single shot would ask a negative STR). Refused here,
            # not computed mid-fight.
            from kirby_cost.model.modifiers import find_modifier

            if (0 < listed < _SINGLE_SHOT_AUTOFIRE_STR_MIN_REDUCTION
                    and find_modifier(purchase, "AUTOFIRE") is not None):
                raise StrMinimumInconsistent(
                    f"fighter {cid!r}: {_name(purchase)!r} (id "
                    f"{getattr(purchase, 'id', None)}) has Autofire and a STR "
                    f"Minimum of {listed}, under the 5 Autofire adds; the "
                    "listed minimum must include it (6E2 p.199)")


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
    "StrMinimumInconsistent",
    "StrMinimumUnreadable",
    "cannot_add_of",
    "effective_str_minimum",
    "hands_ocv_delta",
    "check_builds_present",
    "check_str_minimums",
    "familiarity_ocv_delta",
    "money_source_of",
    "str_minimum_deltas",
    "str_minimum_of",
]
