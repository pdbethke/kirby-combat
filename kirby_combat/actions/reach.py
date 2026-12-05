"""The reach rule — may this hand-to-hand attack happen at all?

6E2 p56 defines Hand-To-Hand Combat as combat between characters close
enough to be within one another's Reach, and sets a character's base Reach
at one metre. 6E2 p36 states the same boundary from the other
side: combat between characters who are not within Reach is Ranged Combat
instead. 6E2 p40's Range Modifier table gives the reach band its own row,
distinct from the next band up.

This module applies that rule to a distance. It does NOT decide what a
character's Reach is — that is `hero_view._base_reach_m` (1m base plus 1m per
level of Stretching), and it is passed in. An ATTACK can reach further than
he does when its weapon is long (6E2 p.203; `hero_view.weapon_reach_m`,
carried on the view as `AttackPower.weapon_reach_m`): `attack_reach_m` reads
one melee attack's (his Reach now plus its weapon's).

Why a verdict rather than a bool: a gate that returns False and nothing else
cannot explain itself, and an unexplained no-op is exactly how the missing
version of this rule stayed hidden — a martial throw resolved between two
combatants six metres apart vertically, and no log line said why the close had
failed. `shortfall_m` gives the caller "1.4m short of reach" to write down.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

#: Tolerance for float noise in computed landing positions. A target at
#: reach_m is in reach; one a fraction of a micrometre beyond it still is.
_EPS_M: float = 1e-9


class RangedAttackHasNoReach(ValueError):
    """A ranged attack was asked how far it reaches: it has a range (6E2
    p.36), not a Reach (6E2 p.56). RULING R22 (controller, 2026-12-04)."""


@dataclass(frozen=True)
class ReachVerdict:
    """Whether a HTH attack may resolve, and by how much it misses if not."""

    in_reach: bool
    distance_m: float
    reach_m: float
    shortfall_m: float


def within_reach(distance_m: float, reach_m: float) -> ReachVerdict:
    """Apply 6E2 p56 to a measured distance.

    `distance_m` is the attacker-to-target distance at the moment the attack
    would resolve — AFTER any close, never the distance the action was chosen
    at. `reach_m` is the attacker's effective reach.
    """
    d = float(distance_m)
    r = float(reach_m)
    ok = d <= r + _EPS_M
    return ReachVerdict(
        in_reach=ok,
        distance_m=d,
        reach_m=r,
        shortfall_m=0.0 if ok else d - r,
    )


def attack_reach_m(combatant, attack) -> float:
    """How far THIS melee attack of ``combatant``'s reaches, in metres.

    His own Reach as it stands now (`combat_stats().reach_m`: 6E2 p.56's 1m
    plus his Stretching) plus the weapon's own (6E2 p.203, bought as
    Stretching on the weapon, 6E1 p.286), which the view carries in
    ``weapon_reach_m``. RULING R22 (controller, 2026-12-04): the sum, read
    fresh, so a pole stays 2m longer than his arm when his own Reach
    changes mid-fight, and no view can stand in his own Reach for the
    weapon's.

    Reach is the Hand-To-Hand boundary (6E2 p.56); a ranged attack is
    governed by its range instead (6E2 p.36), so asking one's Reach raises
    `RangedAttackHasNoReach`. ``attack`` is required; his bare hands are
    `combat_stats().reach_m`.
    """
    if attack is None:
        raise ValueError("attack_reach_m needs the attack; his bare hands "
                         "reach combat_stats().reach_m")
    if attack.is_ranged:
        raise RangedAttackHasNoReach(
            f"{attack.name!r} is a ranged attack ({attack.range_m:g}m): it has "
            "a range (6E2 p.36), not a Reach (6E2 p.56). Ask only of a melee "
            "attack.")
    own = float(combatant.combat_stats().reach_m)
    return own + float(attack.weapon_reach_m)


def maneuver_reach_m(combatant, wielded) -> float:
    """How far a maneuver of ``combatant``'s reaches, in metres: the ONE
    reading the offer gates it at and its resolution rolls it at.

    Barehanded (``wielded`` None), his own Reach now (6E2 p.56). Made with a
    weapon (6E2 p.94, p.101: the maneuver's DCs go on the weapon's dice), the
    weapon's attack reaches: his Reach plus the weapon's own (6E2 p.203,
    6E1 p.286), which is `attack_reach_m` of that weapon. The power
    `maneuver_effects.weapon_maneuver_power` builds carries the weapon's
    ``weapon_reach_m``, so `attack_reach_m` of it gives this same figure.
    """
    if wielded is None:
        return float(combatant.combat_stats().reach_m)
    return attack_reach_m(combatant, wielded)



def ranged_reach_m(attack) -> float:
    """How far a RANGED attack reaches, in metres: its maximum Range (6E1
    p.131, `AttackPower.range_m`), or without limit for a Line Of Sight
    attack (6E1 p.346; `math.inf`), which `reaches_at_range` gates by
    perception instead. 0.0 for a melee attack, whose reach is
    `attack_reach_m`. The one reading of "how far can this hurt anybody"
    for every reader that ranks attacks by reach (tactics, roles)."""
    if not attack.is_ranged:
        return 0.0
    if attack.line_of_sight:
        return math.inf
    return float(attack.range_m)


def reaches_at_range(session, attacker, target, attack, *,
                     distance_m: float) -> bool:
    """Whether a RANGED attack of ``attacker``'s reaches ``target`` in
    ``session``.

    Standard Range (6E1 p.131): ``distance_m`` within its metres; line of
    fire is the caller's (an Indirect power needs none). Line Of Sight (6E1
    p.346): any distance at which he perceives the man (RULING F4,
    controller 2026-12-05), mentally for a mental power (6E1 p.104-105) and
    with Targeting senses and sight otherwise. The perception is the
    engine's one door, `concealment.perception_of`: the man's Invisibility
    and Hide, the attacker's Flash, the stat-block grounding and the Mind
    Scan locks (a lock carries a mental power to a mind he cannot see, 6E1
    p.266; never a physical one). The one reading for every reader of
    ranged reach: the threat picture, the Entangle offers, the tactics. A
    melee attack is not asked (`attack_reach_m`); asking raises.

    RULING (fix round 2): THIS IS A READ AND NEVER ROLLS --- it is asked by
    pictures and offer builders, not by a resolution, and dice drawn here
    would be fresh and unrecorded, which a replay cannot reproduce. Where
    perceiving him would take a roll (a Fringe PER roll within 2 m of an
    Invisible man, 6E1 p.242; a Hidden man's Stealth contest, 6E2 p.13),
    this read says an LOS power does NOT reach him. The roll itself is made
    once, at the top of the perceiver's own Phase, with the Phase's dice
    (`sight.roll_perception`), and the menu's gate replays it through
    `sight.Sight`; this door does not see that roll. So it is the right read
    for an ENEMY's reach (his dice are not leaked into my picture), and a
    reader asking about the actor's OWN perception reads `sight.Sight`
    instead (the menu, the page's sightings, the Mental Paralysis offer).
    Cost if wrong: within 2 m of an Invisible man, or against a Hidden one,
    a reader of this door is told an LOS power does not reach him that the
    menu, replaying a roll that found him, offers.
    """
    if not attack.is_ranged:
        raise ValueError(
            f"{attack.name!r} is a melee attack: its reach is "
            "attack_reach_m (6E2 p.56), not a range")
    if attack.line_of_sight:
        from kirby_combat.concealment import perception_of
        from kirby_combat.odds import is_mental
        from kirby_combat.perception import NoDice, WouldRoll

        try:
            seen = perception_of(session, attacker, target, roller=NoDice())
        except WouldRoll:
            return False
        return (seen.targetable_mental if is_mental(attack)
                else seen.targetable_physical)
    return float(distance_m) <= float(attack.range_m) + _EPS_M
