"""A defense-applies-once Damage Over Time dose takes its location's
multipliers.

6E1 p.332: where the victim's defense applies only once, it is ONE pool
spent across the doses. 6E2 p.110-111: with Hit Locations, a Killing
attack's STUN is its BODY times the location's STUNx BEFORE defenses (no
STUN Multiplier roll); a Normal attack's STUN is multiplied by N STUNx AFTER
defenses; BODY is multiplied by BODYx after defenses, for both. The
one-defense dose never read the location at all. RULING F3 (controller,
2026-12-05): apply the landing location's multipliers in that order, the
pool standing for the defenses.

Every number below is worked by hand. The landing and its location: each
3d6 roll shows 1, 1, 1 (the Attack Roll of 3 hits; the location roll of 3
is the Head, STUNx 5, N STUNx 2, BODYx 2). The fixture's defenses: PD 4,
of it resistant 2.
"""
from __future__ import annotations

from dataclasses import replace

from shaped import TEMPLATE, Picks, armed, encounter_on, payloads, scene_with, shaped_blast

from kirby_combat.loop import run_phase
from kirby_combat.power_modifiers import DamageOverTimeSpec
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side

LOCATIONS = replace(TEMPLATE, use_hit_locations=True)


class _ByCount:
    """Every 3d6 shows 1, 1, 1; one- and two-die rolls come from their own
    scripted queues, in order."""

    def __init__(self, singles, pairs=()):
        self.singles = list(singles)
        self.pairs = [list(p) for p in pairs]

    def roll_dice(self, count, sides):
        if count == 3:
            return [1, 1, 1]
        if count == 1:
            return [self.singles.pop(0)]
        if count == 2:
            return self.pairs.pop(0)
        raise AssertionError(f"unscripted {count}d{sides}")


def _attacks_once():
    fired = []

    def want(action, situation):
        if situation.actor.id == "a" and action.kind == "attack" and not fired:
            fired.append(action.action_id)
            return True
        return False
    return Picks(want)


def _doses(power, dice):
    scene = scene_with({"a": (0, 0, 0), "b": (6, 0, 0)})
    enc = encounter_on(scene,
                       armed("a", power, side=Side.named("v"), dex=30),
                       armed("b", None, side=Side.named("h"), dex=10, stun=200,
                             max_stun=200, max_body=50, current_body=50),
                       template=LOCATIONS)
    chooser = _attacks_once()
    for _ in range(6):
        enc = run_phase(enc, chooser, roller=dice, on_unresolvable="raise").encounter
    s = enc.sessions[0]
    assert divergence(s) == []
    doses = payloads(s, lingering_mode="damage_over_time")
    assert len(doses) == 3
    return doses


def _acid(dice, damage_type):
    return replace(
        shaped_blast("a-acid", dice, damage_over_time=DamageOverTimeSpec(
            increments=3, interval_segments=1, lockout=False, one_defense=True,
            unbuilt=())),
        damage_type=damage_type, defense_type="pd")


def test_a_killing_dose_in_the_head_multiplies_stun_before_and_body_after():
    """1d6 Killing, doses of 1, 3 and 2 BODY (each with an unused STUN
    Multiplier die: the location's STUNx replaces it).

    STUN, before the pool: BODY x5 = 5, 15, 10. Pool PD 4: the first dose
    spends it all (5 - 4 = 1 through); the rest meet none: 15, 10.
    BODY, pool rPD 2: 1 soaked (0 through), then the last 1 of 3 (2
    through), then none (2 through); each x2 after: 0, 4, 4.
    """
    doses = _doses(_acid(1, "killing"),
                   _ByCount(singles=[1, 1, 1, 1, 3, 1, 2, 1]))
    assert [d["location"] for d in doses] == ["Head"] * 3
    assert [d["stun_dealt"] for d in doses] == [1, 15, 10]
    assert [d["body_dealt"] for d in doses] == [0, 4, 4]
    assert [d["defense_absorbed_stun"] for d in doses] == [4, 0, 0]
    assert [d["defense_absorbed_body"] for d in doses] == [1, 1, 0]


def test_a_normal_dose_in_the_head_multiplies_stun_and_body_after():
    """2d6 Normal, doses of (3,3), (6,6), (2,2): STUN 6, 12, 4 and BODY 2,
    4, 2 (6E2 p.99: a 1 is 0 BODY, a 6 is 2, else 1).

    STUN, pool PD 4: 6 - 4 = 2, then 12, then 4; each x N STUNx 2 after:
    4, 24, 8. BODY, pool PD 4 (a Normal attack's BODY meets the whole
    defense): 2 soaked, then the last 2 of 4 (2 through), then none (2);
    each x2 after: 0, 4, 4.
    """
    doses = _doses(_acid(2, "normal"),
                   _ByCount(singles=[1] * 8,
                            pairs=[[2, 2], [3, 3], [6, 6], [2, 2]]))
    assert [d["location"] for d in doses] == ["Head"] * 3
    assert [d["stun_dealt"] for d in doses] == [4, 24, 8]
    assert [d["body_dealt"] for d in doses] == [0, 4, 4]
    assert [d["defense_absorbed_stun"] for d in doses] == [4, 0, 0]
    assert [d["defense_absorbed_body"] for d in doses] == [2, 2, 0]


def test_without_hit_locations_a_dose_has_no_location():
    """The rule is the campaign's (6E2 p.110): with Hit Locations off the
    pool arithmetic is unchanged and the row names no location."""
    scene = scene_with({"a": (0, 0, 0), "b": (6, 0, 0)})
    enc = encounter_on(scene,
                       armed("a", _acid(1, "killing"), side=Side.named("v"), dex=30),
                       armed("b", None, side=Side.named("h"), dex=10))
    chooser, dice = _attacks_once(), _ByCount(singles=[1, 1, 1, 1, 3, 1, 2, 1])
    for _ in range(6):
        enc = run_phase(enc, chooser, roller=dice, on_unresolvable="raise").encounter
    doses = payloads(enc.sessions[0], lingering_mode="damage_over_time")
    assert [d["location"] for d in doses] == [None] * 3
    assert [d["body_dealt"] for d in doses] == [0, 2, 2]
