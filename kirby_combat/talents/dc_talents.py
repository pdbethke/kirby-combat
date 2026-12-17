"""Deadly Blow (6E1 p.113) and Weaponmaster (6E1 p.116) in a fight.

Each level adds +3 Damage Classes to Killing Attacks made with weapons, HKAs
or RKAs as bought. What a purchase was bought for, and which weapons its words
name, is kirby-cost's rule (`kirby_cost.engine.talents`), the one the
builder's Damage Classes limit reads; this module acts on the answer.

WHERE EACH ACTS, and why they differ:

* A Weaponmaster is limited by the weapon. Nothing about the target matters,
  so its DCs are on the attack itself (`with_dc_talents`, called where an
  attack is built): the menu, the odds and the roll all read one number.
* A Deadly Blow is limited by the circumstances the player defined: a kind of
  target, an ambush. That is free text about somebody else, so the attack only
  CARRIES it (`AttackPower.deadly_blows`) and its DCs go on when the attack is
  paired with a man it applies to (`deadly_blow_against`).

WHO SAYS WHOM IT APPLIES TO. The table, on the log (`state_deadly_blow`,
`DeadlyBlowStated`), never a reading of the words. Unlike grips or weapon
groups it may be stated at any point, the latest statement standing: "against
robots" is settled as the fight starts, but "from behind" comes and goes.
Until it is stated nothing is added, and `dc_talent_notes` says so to whoever
runs the fight. ALTERNATIVE CONSIDERED: a GM ruling (`rulings`). Rejected: a
ruling only takes away what cannot happen, and this grants damage.

RULINGS (controller, 2026-12-17; Peter to confirm):
  1. The DCs go on after STR, as a Haymaker's do, and are not cut to double
     the weapon's own DCs: 6E2 p.99 gives that as a GM's guideline for every
     method together, and this engine applies it to STR alone.
  2. A weapon whose Advantage this engine cannot price DCs for (Armor Piercing, Penetrating, Increased STUN
     Multiplier, AVAD) gets none: its
     DCs read another column of 6E2 p.97's table, which this engine does not
     price. A Haymaker and a maneuver with a weapon refuse it for the same
     reason (`haymaker.can_haymaker`, `maneuver_effects.weapon_maneuver_power`).
  3. An Area attack gets no Deadly Blow: one damage roll serves everyone in it
     (6E1 p.319), and the Talent may apply to only some of them.
  4. HKA or RKA is read by how the weapon is used: an HKA bought with Ranged
     counts with the RKAs, as the builder's limit has it.
  5. What the words cannot settle adds nothing and is reported
     (`dc_talent_notes`), as with a Combat Skill Level.
"""
from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from kirby_cost.engine.csl import Reach
from kirby_cost.engine.damage import Dice
from kirby_cost.engine.talents import (
    DCS_PER_LEVEL, DEADLY_BLOW, WEAPONMASTER, BoughtFor, bought_for,
    dc_talent_of, labels_of, weapon_reach, words_of,
)

from kirby_combat.models import AttackPower, DeadlyBlow

if TYPE_CHECKING:
    from kirby_combat.enumeration import LegalAction
    from kirby_combat.session.combat_session import CombatSession


# -- Which Talent covers which weapon ----------------------------------------

def _talents(hero) -> list[tuple[Any, Any]]:
    """``(purchase, which Talent)`` wherever on the build it was bought."""
    from kirby_combat.parts import purchases_in

    return [(p, kind) for p in purchases_in(
                hero, ("skills", "powers", "talents", "perks"))
            if (kind := dc_talent_of(p)) is not None]


def _is_weapon(power, hero) -> bool:
    """Equipment, or a Focus on it, its Compound Power or its framework
    (`kirby_cost.engine.weapons.is_weapon`; 6E2 p.92)."""
    from kirby_cost.engine.weapons import is_weapon
    from kirby_cost.model.modifiers import enclosing_purchases

    from kirby_combat.parts import purchases_in

    carried = {str(p.id) for p in purchases_in(hero, ("equipment",))}
    section = "equipment" if str(getattr(power, "id", "")) in carried else "powers"
    return (is_weapon(power, section=section)
            or any(is_weapon(p, section="powers") for p in enclosing_purchases(power)))


def _bought_for_this(talent, attack: AttackPower) -> bool:
    return bought_for(talent) is (BoughtFor.RKA if attack.is_ranged else BoughtFor.HKA)


def _covers(talent, attack: AttackPower, power) -> bool:
    return (_bought_for_this(talent, attack)
            and weapon_reach(talent, labels_of(power)) is Reach.YES)


def _can_take_dcs(attack: AttackPower, power) -> bool:
    """Ruling 2: whether a Damage Class is a number for this attack. The
    Increased STUN Multiplier is read off the purchase: the attack's own
    field for it is never filled from a build."""
    from kirby_cost.model.modifiers import has_modifier

    from kirby_combat.actions.haymaker import can_haymaker

    return can_haymaker(attack) and not has_modifier(power, "INCREASEDSTUNMULTIPLIER")


def with_dc_talents(attack: AttackPower, power, hero) -> AttackPower:
    """``attack``, built from ``power`` on ``hero``, with every Weaponmaster
    that covers it on its dice and every Deadly Blow that covers it noted."""
    if hero is None or attack.damage_type != "killing" or not _can_take_dcs(attack, power):
        return attack
    talents = _talents(hero)
    if not talents or not _is_weapon(power, hero):
        return attack
    from kirby_combat.resolution.damage_taken import pushed_power

    covering = [(t, kind) for t, kind in talents if _covers(t, attack, power)]
    blows = tuple(DeadlyBlow(talent_id=str(t.id), name=_title(t, kind), against=words_of(t),
                             dcs=DCS_PER_LEVEL * int(t.levels))
                  for t, kind in covering if kind is DEADLY_BLOW)
    dcs = sum(DCS_PER_LEVEL * int(t.levels) for t, kind in covering if kind is WEAPONMASTER)
    if dcs:
        # `unaugmented` keeps the weapon's own dice, which a Drain (6E1
        # p.195) is measured against.
        own = attack.unaugmented or Dice(
            full=attack.damage_dice, half=attack.half_die,
            plus_one=attack.plus_one, minus_one=attack.minus_one)
        attack = replace(pushed_power(attack, dcs), unaugmented=own)
    return replace(attack, deadly_blows=blows) if blows else attack


def _title(talent, kind) -> str:
    return (talent.name or "").strip() or kind.called


# -- Whom a Deadly Blow applies to -------------------------------------------

def _known_blows(combatant) -> set[str]:
    """Every Deadly Blow of his by id: those his attacks carry (all a fighter
    read back from a record has), and those on the build, for one that covers
    nothing in his hand yet."""
    known = {b.talent_id for a in combatant.attacks for b in a.deadly_blows}
    if combatant.snapshot is None:
        known |= {str(t.id) for t, kind in _talents(combatant.hero) if kind is DEADLY_BLOW}
    return known


def state_deadly_blow(session: CombatSession, combatant_id: str, talent_id: str, *,
                      against: Sequence[str]) -> CombatSession:
    """Put on the log whom his Deadly Blow applies to now: combatant ids, or
    none of them. Replaces any earlier statement about the same Talent."""
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import DeadlyBlowStated, make_author_engine

    if combatant_id not in session.combatants:
        raise KeyError(f"Deadly Blow for {combatant_id!r}: no such combatant")
    owned = _known_blows(session.combatants[combatant_id])
    if talent_id not in owned:
        raise ValueError(f"{combatant_id!r} has no Deadly Blow {talent_id!r}; "
                         f"his are {sorted(owned)}")
    return apply_event(session, DeadlyBlowStated(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1,
        timestamp=datetime.now(UTC), author=make_author_engine(),
        combatant_id=combatant_id, talent_id=talent_id, against=tuple(against),
    ))


def check_statement(session: CombatSession, event) -> None:
    """What `apply_event` refuses, live or replayed."""
    for cid in (event.combatant_id, *event.against):
        if cid not in session.combatants:
            raise KeyError(f"DeadlyBlowStated for {event.combatant_id!r}: "
                           f"no combatant {cid!r}")
    if event.combatant_id in event.against:
        raise ValueError(f"DeadlyBlowStated for {event.combatant_id!r}: it names himself")


def _stated(session: CombatSession, combatant_id: str, *,
            as_of: int | None) -> dict[str, tuple[str, ...]]:
    """His Deadly Blows the table has spoken about: id -> whom it applies to,
    as stated by log sequence ``as_of``, or now (None)."""
    return {e.talent_id: tuple(e.against) for e in session.event_log
            if getattr(e, "kind", None) == "DeadlyBlowStated"
            and e.combatant_id == combatant_id
            and (as_of is None or e.sequence <= as_of)}


def deadly_blow_against(session: CombatSession, attacker_id: str, attack: AttackPower,
                        target_id: str, *, as_of: int | None) -> AttackPower:
    """``attack`` as it strikes ``target_id``: with the DCs of every Deadly
    Blow stated to apply to him, and without those put on for somebody else,
    so an attack already aimed can be aimed again (a stray shot, 6E2 p.43).

    ``as_of`` None is now; a dose of a lingering attack passes the log
    sequence its blow landed at, since it is that blow still working."""
    if not attack.deadly_blows:
        return attack
    from kirby_combat.resolution.damage_taken import pushed_power, trimmed_power

    stated = _stated(session, attacker_id, as_of=as_of)
    dcs = (0 if attack.area is not None else sum(
        b.dcs for b in attack.deadly_blows if target_id in stated.get(b.talent_id, ())))
    if dcs == attack.deadly_blow_dcs:
        return attack
    if attack.deadly_blow_dcs:
        attack = trimmed_power(attack, attack.deadly_blow_dcs)
    if dcs:
        attack = pushed_power(attack, dcs)
    return replace(attack, deadly_blow_dcs=dcs)


# -- The menu ----------------------------------------------------------------

#: Offers that name a man but strike something else: the Entangle on him.
_NOT_AT_THE_MAN = frozenset({"attack_entangle"})


def _restated(text: str | None, swaps: dict[str, str], note: str) -> str | None:
    """``text`` with each old dice label replaced, all in one pass (one
    label's new dice can be another's old), and the reason added."""
    if text is None:
        return None
    if swaps:
        old = "|".join(re.escape(k) for k in sorted(swaps, key=len, reverse=True))
        text = re.sub(rf"(?<![\w½])(?:{old})(?!\w)", lambda m: swaps[m.group()], text)
    return f"{text} [{note}]"


def _swaps(offer: LegalAction, view: AttackPower, aimed: AttackPower) -> dict[str, str]:
    """Every dice label the offer prints that the aimed attack changes."""
    from kirby_combat.actions import haymaker
    from kirby_combat.enumeration import dice_label
    from kirby_combat.resolution.damage_taken import pushed_power

    if offer.kind == "spread":      # prints whole dice alone: "3d6 → 1d6"
        return {f"{power.damage_dice - less}d6": f"{now.damage_dice - less}d6"
                for power, now in ((view, aimed),) for less in (0, 2)}
    if offer._wielded is not None:
        return {_maneuver_label(offer, view): _maneuver_label(offer, aimed)}
    swaps = {dice_label(view): dice_label(aimed)}
    raised = {"haymaker": haymaker.with_bonus,
              "push": lambda power: pushed_power(power, 1)}.get(offer.kind)
    if raised is not None:
        swaps[dice_label(raised(view))] = dice_label(raised(aimed))
    return swaps


def _several(session: CombatSession, actor_id: str, offer: LegalAction) -> LegalAction:
    """An offer at several men, saying which of them takes how much more."""
    view = offer._attack_view
    if not isinstance(view, AttackPower):
        return offer
    notes = [f"Deadly Blow +{dcs} DC against {session.combatants[t].name}"
             for t in offer.target_ids if t in session.combatants
             and (dcs := deadly_blow_against(session, actor_id, view, t, as_of=None).deadly_blow_dcs)]
    if not notes:
        return offer
    note = "; ".join(notes)
    return replace(offer, summary=_restated(offer.summary, {}, note),
                   judged_summary=_restated(offer.judged_summary, {}, note))


def _maneuver_label(offer: LegalAction, weapon: AttackPower) -> str:
    from kirby_combat.actions.maneuver_effects import (
        decode_maneuver, describe_weapon_form, weapon_maneuver_power,
    )

    mv = offer._maneuver_view
    return describe_weapon_form(
        weapon_maneuver_power(weapon, mv, decode_maneuver(mv), velocity_mps=0.0))


def with_deadly_blows(session: CombatSession, actor_id: str,
                      menu: Iterable[LegalAction]) -> list[LegalAction]:
    """Each offer at one man made with the dice that strike HIM, and saying
    them. An offer at several men (a spray) keeps the plain attack: each shot
    is aimed as it is fired (`deadly_blow_against`)."""
    out = []
    for offer in menu:
        if offer.target_ids:
            out.append(_several(session, actor_id, offer))
            continue
        wielded = offer._wielded is not None
        view = offer._wielded if wielded else offer._attack_view
        if (not isinstance(view, AttackPower) or offer.target_id not in session.combatants
                or offer.kind in _NOT_AT_THE_MAN):
            out.append(offer)
            continue
        aimed = deadly_blow_against(session, actor_id, view, offer.target_id, as_of=None)
        if aimed is view:
            out.append(offer)
            continue
        swaps = _swaps(offer, view, aimed)
        note = f"Deadly Blow +{aimed.deadly_blow_dcs} DC"
        out.append(replace(
            offer, **{"_wielded" if wielded else "_attack_view": aimed},
            summary=_restated(offer.summary, swaps, note),
            judged_summary=_restated(offer.judged_summary, swaps, note)))
    return out


# -- What is not counted, and why --------------------------------------------

def dc_talent_notes(session: CombatSession, combatant_id: str) -> list[str]:
    """Each of his two Talents that adds nothing as things stand, and why,
    for whoever runs the fight. A fighter read back from a record has only
    his attacks, so only his unstated Deadly Blows can be named."""
    combatant = session.combatants[combatant_id]
    stated = _stated(session, combatant_id, as_of=None)
    if combatant.snapshot is not None:
        blows = {b.talent_id: b for a in combatant.attacks for b in a.deadly_blows}
        return [_unstated(b.name, b.against) for i, b in sorted(blows.items())
                if i not in stated]
    from kirby_combat.enumeration import source_power_of

    hero = combatant._build()
    talents = _talents(hero)
    if not talents:
        return []
    armed = [(a, p) for a in combatant.attacks if a.damage_type == "killing"
             and (p := source_power_of(combatant, a)) is not None and _is_weapon(p, hero)]
    notes = []
    for talent, kind in talents:
        title, words = _title(talent, kind), words_of(talent)
        wanted = bought_for(talent)
        if wanted is BoughtFor.NORMAL_DAMAGE:
            notes.append(f"{title} reads as bought for Normal Damage weapons ({kind.page}); "
                         "which ones is in its words, so it adds nothing here")
            continue
        if wanted is BoughtFor.UNSAID:
            notes.append(f"{title} does not say whether it is bought for HKAs or RKAs "
                         f"({kind.page}), so it adds nothing")
            continue
        covered = [(a, p) for a, p in armed if _covers(talent, a, p)]
        if not covered:
            notes.append(f"{title} ({words or 'undefined'}) names no {wanted.name} weapon "
                         f"he has in hand ({kind.page}), so it adds nothing")
            continue
        refused = sorted({a.name for a, p in covered if not _can_take_dcs(a, p)})
        if refused:
            notes.append(f"{title} adds nothing to {', '.join(refused)}: the Damage Classes "
                         "of an attack with such an Advantage are not priced (6E2 p.97)")
        if kind is not DEADLY_BLOW:
            continue
        open_to_it = [a for a, _ in covered if a.name not in refused]
        areas = sorted({a.name for a in open_to_it if a.area is not None})
        if areas:
            notes.append(f"{title} adds nothing to {', '.join(areas)}: one damage roll serves "
                         "everyone in an Area (6E1 p.319)")
        if str(talent.id) not in stated and len(areas) < len({a.name for a in open_to_it}):
            notes.append(_unstated(title, words))
    return notes


def _unstated(title: str, words: str) -> str:
    return (f"{title} ({words or 'undefined'}): the table has not said whom it applies to "
            f"({DEADLY_BLOW.page}), so it adds nothing")


__all__ = ["dc_talent_notes", "deadly_blow_against", "state_deadly_blow",
           "with_dc_talents", "with_deadly_blows"]
