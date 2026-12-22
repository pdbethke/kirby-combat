"""A defense-applies-once Damage Over Time dose takes its location's
multipliers.

6E1 p.330: where the victim's defense applies only once, it is ONE pool
spent across the doses. 6E2 p.108-109: with Hit Locations, a Killing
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

import pytest

from shaped import TEMPLATE, Picks, armed, encounter_on, payloads, scene_with, shaped_blast

from kirby_combat.loop import run_guarded_phase
from kirby_combat.power_modifiers import DamageOverTimeSpec
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side
from tests.guards import OUT_OF_REACH

LOCATIONS = replace(TEMPLATE, use_hit_locations=True)


class _ByCount:
    """Every 3d6 shows 1, 1, 1; one- and two-die rolls come from their own
    scripted queues, in order.

    Which draw takes which die (traced, review M5 of batch A): the 3d6 are
    the acting-order tie rolls, the Attack Roll and the landing's Hit
    Location roll. The LANDING (the attack door's `attack_dice`) draws the
    attack's damage dice and a STUN Multiplier die before any dose, though
    a Damage Over Time landing does no damage itself (6E1 p.329: the first
    increment comes one interval later): the first single (1d6 Killing) or
    the first pair (2d6 Normal), then a single. Each DOSE then draws its
    damage dice and a STUN Multiplier die, in that order (unused with Hit
    Locations, whose STUNx replaces it, 6E2 p.108)."""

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


def _doses(power, dice, **his):
    scene = scene_with({"a": (0, 0, 0), "b": (6, 0, 0)})
    enc = encounter_on(scene,
                       armed("a", power, side=Side.named("v"), dex=30),
                       armed("b", None, side=Side.named("h"), dex=10, stun=200,
                             max_stun=200, max_body=50, current_body=50, **his),
                       template=LOCATIONS)
    chooser = _attacks_once()
    for _ in range(6):
        enc = run_guarded_phase(enc, chooser, roller=dice, on_unresolvable="raise",
                                guards=OUT_OF_REACH, campaign=None).encounter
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
                   # landing: damage 1, STUN Mult 1; doses: (1, 1), (3, 1), (2, 1)
                   _ByCount(singles=[1, 1, 1, 1, 3, 1, 2, 1]))
    assert [d["location"] for d in doses] == ["Head"] * 3
    assert [d["stun_dealt"] for d in doses] == [1, 15, 10]
    assert [d["body_dealt"] for d in doses] == [0, 4, 4]
    assert [d["defense_absorbed_stun"] for d in doses] == [4, 0, 0]
    assert [d["defense_absorbed_body"] for d in doses] == [1, 1, 0]


def test_a_normal_dose_in_the_head_multiplies_stun_and_body_after():
    """2d6 Normal, doses of (3,3), (6,6), (2,2): STUN 6, 12, 4 and BODY 2,
    4, 2 (6E2 p.98: a 1 is 0 BODY, a 6 is 2, else 1).

    STUN, pool PD 4: 6 - 4 = 2, then 12, then 4; each x N STUNx 2 after:
    4, 24, 8. BODY, pool PD 4 (a Normal attack's BODY meets the whole
    defense): 2 soaked, then the last 2 of 4 (2 through), then none (2);
    each x2 after: 0, 4, 4.
    """
    doses = _doses(_acid(2, "normal"),
                   # pairs: the landing's damage, then each dose's; singles:
                   # the landing's STUN Multiplier die, then each dose's
                   _ByCount(singles=[1] * 4,
                            pairs=[[2, 2], [3, 3], [6, 6], [2, 2]]))
    assert [d["location"] for d in doses] == ["Head"] * 3
    assert [d["stun_dealt"] for d in doses] == [4, 24, 8]
    assert [d["body_dealt"] for d in doses] == [0, 4, 4]
    assert [d["defense_absorbed_stun"] for d in doses] == [4, 0, 0]
    assert [d["defense_absorbed_body"] for d in doses] == [2, 2, 0]


def test_without_hit_locations_a_dose_has_no_location():
    """The rule is the campaign's (6E2 p.108): with Hit Locations off the
    pool arithmetic is unchanged and the row names no location."""
    scene = scene_with({"a": (0, 0, 0), "b": (6, 0, 0)})
    enc = encounter_on(scene,
                       armed("a", _acid(1, "killing"), side=Side.named("v"), dex=30),
                       armed("b", None, side=Side.named("h"), dex=10))
    # the same dice as the Killing case above
    chooser, dice = _attacks_once(), _ByCount(singles=[1, 1, 1, 1, 3, 1, 2, 1])
    for _ in range(6):
        enc = run_guarded_phase(enc, chooser, roller=dice, on_unresolvable="raise",
                                guards=OUT_OF_REACH, campaign=None).encounter
    doses = payloads(enc.sessions[0], lingering_mode="damage_over_time")
    assert [d["location"] for d in doses] == [None] * 3
    assert [d["body_dealt"] for d in doses] == [0, 2, 2]


class _ToTheArm(_ByCount):
    """`_ByCount`, but the landing's Hit Location 3d6 shows 2, 2, 3: a 7,
    the Arm (STUNx 2, BODYx 1/2; 6E2 p.109). It is the fifth 3d6 drawn (two
    acting-order tie rolls, the fight's read, the Attack Roll, then the
    location), as traced; the asserts on ``location`` catch a shift."""

    def __init__(self, singles, pairs=()):
        super().__init__(singles, pairs)
        self.threes = 0

    def roll_dice(self, count, sides):
        if count == 3:
            self.threes += 1
            return [2, 2, 3] if self.threes == 5 else [1, 1, 1]
        return super().roll_dice(count, sides)


def test_reduced_penetration_into_a_half_body_location_truncates_per_packet():
    """PENDING A RULING FOR PETER: this pins CURRENT behaviour, it does not
    settle the rule (review M6 of batch A; the fight-review finding E).

    2d6 Killing with Reduced Penetration (6E1 p.388: two packets of 1d6,
    each meeting the defenses on its own), defense applied once (6E1
    p.330), landing in the Arm (BODYx 1/2, 6E2 p.109), against PD 4 and no
    resistant PD. Every packet rolls a 1: 1 BODY each. Each packet's BODY
    through the (empty) resistant pool is multiplied by 1/2 and truncated
    ON ITS OWN, as `damage_taken.through_defenses` does at the attack door:
    int(1 x 1/2) + int(1 x 1/2) = 0 BODY a dose. Multiplying the summed
    BODY first would give int(2 x 1/2) = 1. STUN: (1 + 1) BODY x STUNx 2 =
    4 before the pool; PD 4 soaks the first dose's 4, then none: 0, 4, 4.

    Dice: the landing draws its 2d6 (one pair) and a STUN Multiplier die,
    each dose the same; every one shows 1."""
    acid = replace(_acid(2, "killing"), reduced_penetration=True)
    scene = scene_with({"a": (0, 0, 0), "b": (6, 0, 0)})
    enc = encounter_on(scene,
                       armed("a", acid, side=Side.named("v"), dex=30),
                       armed("b", None, side=Side.named("h"), dex=10, stun=200,
                             max_stun=200, max_body=50, current_body=50, rpd=0),
                       template=LOCATIONS)
    chooser = _attacks_once()
    dice = _ToTheArm(singles=[1] * 4, pairs=[[1, 1]] * 4)
    for _ in range(6):
        enc = run_guarded_phase(enc, chooser, roller=dice, on_unresolvable="raise",
                                guards=OUT_OF_REACH, campaign=None).encounter
    s = enc.sessions[0]
    assert divergence(s) == []
    doses = payloads(s, lingering_mode="damage_over_time")
    assert [d["location"] for d in doses] == ["Arm"] * 3
    assert [d["body_dealt"] for d in doses] == [0, 0, 0]
    assert [d["stun_dealt"] for d in doses] == [0, 4, 4]
    assert [d["defense_absorbed_body"] for d in doses] == [0, 0, 0]


@pytest.mark.parametrize("levels, stun", [(1, [2, 18, 12]), (-1, [0, 12, 8])])
def test_a_bought_stun_multiplier_changes_the_locations(levels, stun):
    """6E1 p.242: the Head's STUNx 5 is 6 with a level of Increased STUN
    Multiplier and 4 with one of Decreased, on every dose."""
    acid = replace(_acid(1, "killing"), increased_stun_mult=levels)
    doses = _doses(acid, _ByCount(singles=[1, 1, 1, 1, 3, 1, 2, 1]))
    assert [d["stun_dealt"] for d in doses] == stun


def test_damage_negation_comes_off_each_dose_before_it_is_rolled():
    """6E1 p.183: Negation 3 takes 1d6 (3 DC) off 2d6 Killing, at the +½ this
    Damage Over Time is worth (6E2 p.101): row 9 to row 6, 1d6+1."""
    from kirby_combat.models import DefenseItem

    shell = DefenseItem(name="Shell", damage_negation=3, damage_class="physical",
                        dr_resistant=True, on_sheet=False)
    doses = _doses(_acid(2, "killing"),
                   _ByCount(singles=[1, 1, 1, 3, 1, 2, 1], pairs=[[1, 1]]),
                   defenses=[shell])
    # doses of 1d6+1: 2, 4 and 3 BODY, against an rPD pool of 2
    assert [d["body_dealt"] for d in doses] == [0, 8, 6]
