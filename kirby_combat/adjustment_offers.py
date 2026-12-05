"""The menu's Aid, Drain, Healing and Dispel offers.

Moved out of `enumerate_actions` so the rule each offer follows sits beside
the resolution in `actions/adjust.py` and `actions/dispel.py` rather than
being re-derived in a 4,000-line function.

WHAT CHANGED (2026-10-26):

- Aid and Healing were offered with ``target_id=None`` "so the driver picks
  the most-needed ally at resolve time", and the engine resolver then used
  the ACTOR. Every Aid and every Healing in every fight went on the man
  using it. They are offered on the actor and on each ally now, by name.
- An Adjustment Power whose INPUT names nothing this engine can adjust (a
  special-effect group such as "Fire Powers", or a ratio split it cannot
  read) is NOT OFFERED: an offer the resolver would have to guess at is
  the shape this engine has removed everywhere else.
- Aid and Healing are No Range (6E1 p.169; Healing p.233): an ally across the map
  is not offered. Drain's range is "10m x Base Points" (p.197), Dispel's
  the same (p.195); both come from the cost engine.
- Healing is offered only on someone who has lost something it restores:
  "A character can only use Healing to restore Characteristics or Powers
  that have been lost or reduced" (6E1 p.234).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from kirby_combat.actions.adjust import (
    CHOICE_SUFFIX, healing_targets, is_ranged, line_of_sight,
    power_action_suffix, range_m,
)
from kirby_combat.adjustments import (
    characteristic_choice, characteristic_targets, effect_dice, power_targets_on,
)

_EPS_M = 1e-6



def _powers(actor, xmlid: str) -> list:
    """What he owns in the identity he is in (6E1 p.388; `identity.py`), each
    framework slot at its split (6E1 p.404-406, "Drain STR 6d6 ... assigns
    40 ... can only use 4d6", p.405): a slot holding nothing is not offered
    (`HeroCombatant.powers_at_split`)."""
    return actor.powers_at_split({xmlid})


#: The Time Chart's steps, in Segments (6E2 p.18: a Segment is a second),
#: largest first, for saying how far apart a Damage Over Time's increments are.
_TIME_WORDS = ((604800, "Week"), (86400, "Day"), (3600, "Hour"),
               (60, "Minute"), (12, "Turn"), (1, "Segment"))


def _interval_text(segments: int) -> str:
    for size, word in _TIME_WORDS:
        if segments >= size and segments % size == 0:
            n = segments // size
            return f"{n} {word}{'s' if n != 1 else ''}"
    return f"{segments} Segments"


def over_time_text(power) -> str:
    """What a Damage Over Time does, for the offer's line (6E1 p.331-332).

    Without it a page offered Blight's Acute Disease as "1d6 Character
    Points" --- one roll --- beside a 4d6 Killing Attack, and he rightly
    never took it: the six increments that make it a disease were invisible,
    and his week-apart Chronic Disease read the same. Empty for a power with
    no Damage Over Time.
    """
    from kirby_combat.power_modifiers import damage_over_time_of

    dot = damage_over_time_of(power)
    if dot is None or dot.unbuilt:
        return ""
    every = _interval_text(int(dot.interval_segments))
    text = (f". DAMAGE OVER TIME: nothing on the hit; then {dot.increments} "
            f"increments of {_dice_text(power)}, one every {every}, the first "
            f"{every} after it lands (6E1 p331)")
    text += ("; his Power Defense counts once across them all" if dot.one_defense
             else "; his Power Defense against each")
    if dot.lockout:
        text += "; Lock Out: no second use on him until it has run (6E1 p332)"
    return text


def _dice_text(power) -> str:
    full, half, pips = effect_dice(power)
    text = f"{full}{'½' if half else ''}d6"
    return text + (f"{pips:+d}" if pips else "")


def _distance(scene, a, b) -> float | None:
    if scene is None:
        return None
    from kirby_world.geometry import distance_3d
    from kirby_world.occupancy import position_of

    here, there = position_of(scene, a.id), position_of(scene, b.id)
    if here is None or there is None:
        return None
    return distance_3d(here, there)


@dataclass(frozen=True)
class Sight:
    """What the actor can perceive this Phase, as `enumerate_actions` was
    handed it: the concealment map (``{id: (invisible, hidden)}``) and his
    Flashed Sense Groups. A Line Of Sight power reaches whom he perceives
    (RULING F4), so its reach reads these as the menu's gate does."""

    concealment: dict
    flashed_groups: frozenset


def _in_range(actor, other, power, scene, distances, *, sight: Sight,
              friend: bool) -> bool:
    """Whether ``power`` reaches ``other`` from where ``actor`` stands.

    Unknown distance (a fight with no map) is not gated, the same reading
    `enumerate_actions` gives every other offer. Yourself is always in reach.
    """
    if other.id == actor.id:
        return True
    d = (distances or {}).get(other.id)
    if d is None:
        d = _distance(scene, actor, other)
    if d is None:
        return True
    if line_of_sight(power):
        # RULING F4 (controller, 2026-12-05; 6E1 p.346): any distance at
        # which he can see the man, by the engine's own perception, not by
        # metres --- with what the fight conceals and his own Flash (batch C
        # item 6): a bare `perceive` offered a Line Of Sight Aid at an
        # Invisible friend, or by a Flashed medic, and only an ENEMY offer
        # is gated again by the menu's perception pass.
        from kirby_combat.perception import NoDice, WouldRoll, perceive
        from kirby_combat.sense_penalties import as_sensing_observer

        invisible, hidden = sight.concealment.get(other.id, (False, False))
        try:
            return perceive(
                as_sensing_observer(actor), other, scene,
                target_invisible=bool(invisible), target_hidden=bool(hidden),
                observer_flashed_groups=sight.flashed_groups, roller=NoDice(),
            ).targetable_physical
        except WouldRoll:
            # A READ never rolls. RULING (implementer, batch C item 6): an
            # enemy is left to the menu's gate, which rolls; a friend has no
            # later roll, so he is not reached this Phase.
            return not friend
    if is_ranged(power):
        return d <= range_m(power) + _EPS_M
    return d <= float(actor.combat_stats().reach_m) + _EPS_M


def _has_lost(target, chars) -> bool:
    """Has he lost something this Healing restores: damage, or a Drain
    (6E1 p.234, "lost in any manner, such as ... Drains")? A live net Drain
    is on his ``state.drains`` (`adjustments.project_onto`)."""
    from kirby_combat.adjustments import _stat_attr

    for c in chars:
        vital = {"STUN": "stun", "BODY": "body", "END": "end"}.get(c.xmlid)
        if vital is not None:
            maximum = int(getattr(target.combat_stats(), f"max_{vital}"))
            if int(getattr(target.state, f"current_{vital}")) < maximum:
                return True
        if int((getattr(target.state, "drains", None) or {}).get(_stat_attr(c.xmlid), 0)) > 0:
            return True
    return False


def adjustment_offers(
    actor, *, enemies: list, allies: list, scene: Any,
    distances: dict[str, float] | None,
    limitation_label: Callable[[Any, Any], str],
    sight: Sight,
) -> list:
    """Every Aid, Drain and Healing offer this actor has."""
    from kirby_combat.enumeration import LegalAction, _friendly, _power_action_id, is_down

    out: list = []
    standing_allies = [a for a in allies if not is_down(a) and a.id != actor.id]
    friends = [actor, *standing_allies]

    def _offer(kind, target, power, summary, suffix=None, choice=None):
        action_id = _power_action_id(kind, target.id, power)
        if suffix:
            action_id = f"{action_id}:{suffix}"
        name = getattr(power, "name", None) or power.xmlid.title()
        out.append(LegalAction(
            action_id=action_id, kind=kind, target_id=target.id,
            power_xmlid=power.xmlid, power_name=name,
            summary=(f"{name}: {summary}{over_time_text(power)}"
                     + limitation_label(actor, power)),
            _attack_view=power, choice=choice,
        ))

    def _choosing(kind, target, power, verb, who, tail) -> bool:
        """A Variable Effect power (6E1 p.144-145): ONE offer that carries
        the choice, the seat names the characteristics. True when offered."""
        choice = characteristic_choice(power)
        if choice is None:
            return False
        example = choice.answer(choice.domain[:choice.count])
        _offer(kind, target, power,
               f"{verb} {who}'s {choice.count} Characteristic"
               f"{'s' if choice.count > 1 else ''} OF YOUR CHOICE, each at full "
               f"effect ({_dice_text(power)} Character Points{tail}; Variable "
               f"Effect, 6E1 p144). Answer with this id plus the "
               f"characteristics, e.g. <id>{example}; choose from "
               f"{', '.join(choice.domain)}",
               suffix=CHOICE_SUFFIX, choice=choice)
        return True

    for ap in _powers(actor, "AID"):
        chars = characteristic_targets(ap)
        for friend in friends:
            if not _in_range(actor, friend, ap, scene, distances, sight=sight, friend=True):
                continue
            who = "yourself" if friend.id == actor.id else _friendly(friend)
            if chars is None and _choosing(
                    "aid", friend, ap, "AID", who,
                    "; half effect on a defence; fades 5 points a Turn"):
                continue
            if chars is not None:
                named = ", ".join(c.xmlid for c in chars)
                _offer("aid", friend, ap,
                       f"AID {who}'s {named} ({_dice_text(ap)} Character Points; "
                       f"half effect on a defence; fades 5 points a Turn, "
                       f"6E1 p169)")
                continue
            for target in power_targets_on(ap, friend):
                _offer("aid", friend, ap,
                       f"AID {who}'s {ap.input} ({_dice_text(ap)} Character "
                       f"Points of extra dice; fades 5 a Turn, 6E1 p169)",
                       suffix=power_action_suffix(target))

    for ap in _powers(actor, "HEALING"):
        chars = healing_targets(ap)
        if chars is None:
            continue
        for friend in [actor, *[a for a in allies if a.id != actor.id]]:
            if not _has_lost(friend, chars):
                continue
            if not _in_range(actor, friend, ap, scene, distances, sight=sight, friend=True):
                continue
            who = "yourself" if friend.id == actor.id else _friendly(friend)
            named = " and ".join(c.xmlid for c in chars)
            _offer("heal", friend, ap,
                   f"HEAL {who}'s {named} ({_dice_text(ap)}; up to his full "
                   f"value, does not fade; stops Bleeding, 6E1 p234)")

    for ap in _powers(actor, "DRAIN"):
        chars = characteristic_targets(ap)
        for enemy in enemies:
            if is_down(enemy) or not _in_range(actor, enemy, ap, scene, distances, sight=sight, friend=False):
                continue
            if chars is None and _choosing(
                    "drain", enemy, ap, "DRAIN", _friendly(enemy),
                    " less his Power Defense, on an Attack Roll; half effect on "
                    "a defence; returns 5 a Turn"):
                continue
            if chars is not None:
                named = ", ".join(c.xmlid for c in chars)
                _offer("drain", enemy, ap,
                       f"DRAIN {_friendly(enemy)}'s {named} ({_dice_text(ap)} "
                       f"Character Points less his Power Defense, on an Attack "
                       f"Roll; half effect on a defence; returns 5 a Turn, "
                       f"6E1 p197)")
                continue
            for target in power_targets_on(ap, enemy):
                _offer("drain", enemy, ap,
                       f"DRAIN {_friendly(enemy)}'s {ap.input} "
                       f"({_dice_text(ap)} Character Points of its dice, on an "
                       f"Attack Roll; returns 5 a Turn, 6E1 p197)",
                       suffix=power_action_suffix(target))
    return out


def dispel_offers(
    actor, *, enemies: list, scene: Any, distances: dict[str, float] | None,
    limitation_label: Callable[[Any, Any], str],
    sight: Sight,
) -> list:
    """One Dispel offer per enemy power the Dispel is bought against.

    The power is named on the offer (6E1 p.195: "the character must declare
    what power or ability he's trying to Dispel"); the old offer said "one
    of his defenses" and let the resolver pick the biggest.
    """
    from kirby_combat.actions.dispel import dispellable_on, resistance
    from kirby_combat.enumeration import LegalAction, _friendly, _power_action_id, is_down

    out: list = []
    for ap in _powers(actor, "DISPEL"):
        for enemy in enemies:
            if is_down(enemy) or not _in_range(actor, enemy, ap, scene, distances, sight=sight, friend=False):
                continue
            for power in dispellable_on(ap, enemy):
                name = getattr(power, "name", None) or power.xmlid.title()
                out.append(LegalAction(
                    action_id=f"{_power_action_id('dispel', enemy.id, ap)}:power={power.id}",
                    kind="dispel", target_id=enemy.id, power_xmlid=ap.xmlid,
                    power_name=getattr(ap, "name", None) or "Dispel",
                    summary=(
                        f"DISPEL {_friendly(enemy)}'s {name} ({_dice_text(ap)} "
                        f"less his Power Defense must beat its {resistance(power)} "
                        f"Active Points, on an Attack Roll; off until he turns "
                        f"it back on at his next Phase, 6E1 p195)"
                    ) + limitation_label(actor, ap),
                    _attack_view=ap,
                ))
    return out
