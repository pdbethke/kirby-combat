"""Reduced Penetration: the BODY comes in two packets (6E1 p.388).

6E1 p.388: a power bought with Reduced Penetration (-1/4) splits its damage
into two equal halves, and each half's BODY is applied against the target's
defenses on its own. The STUN is figured from the whole roll, with one STUN
Multiplier, and Knockback from the higher of the two BODY rolls. STR (and
any other Damage Classes) added to the attack goes in before the split.

RULING (controller, 2026-12-03), on 6E1 p.388: an odd number of Damage
Classes splits ceil/floor, the larger half first. With Hit Locations each
packet goes through the location's BODY step on its own, and the STUN is the
summed BODY times the location's STUNx (6E2 p.108). It is the power's own
construction, so it applies in any fight.

Hand-built purchases only; no book items.
"""
from __future__ import annotations

from dataclasses import replace

from fixtures.synthetic_hero import synthetic_combatant
from kirby_cost.engine.damage import Dice

from kirby_combat.actions.base import AttackAction
from kirby_combat.models import AttackInput, AttackPower, DiceValues, ToHitResult
from kirby_combat.resolution.damage import compute_damage, knockback_body_rolled
from kirby_combat.resolution.damage_taken import damage_taken
from kirby_combat.resolution.hit_location import LocationEffect
from kirby_combat.resolution.knockback import compute_knockback
from kirby_combat.resolution.reduced_penetration import dice_to_roll, packets_of
from tests.guards import OUT_OF_REACH
from tests.templates import PLAIN


def _claws(dice: int, *, killing: bool = True, half: bool = False,
           plus_one: bool = False, split: bool = True) -> AttackPower:
    """A hand-built natural attack: Peter's own kind of thing, no book item."""
    return AttackPower(
        xmlid="HKA" if killing else "HA", name="Claws", damage_dice=dice,
        half_die=half, plus_one=plus_one,
        damage_type="killing" if killing else "normal", defense_type="pd",
        range_m=0.0, uses_str=False, str_min=0, armor_piercing=0,
        penetrating=0, increased_stun_mult=0, source_id="claws",
        reduced_penetration=split, reduced_by_range=False, weapon_reach_m=0.0, is_ranged=False, line_of_sight=False,
    )


def _target(pd: int, rpd: int):
    return synthetic_combatant(id="t", name="t", pd=pd, rpd=rpd, ed=2,
                               max_stun=60, max_body=20)


def _template():
    """Multiplier rolled (no fixed one), base 1: a raw 5 is 1/2d6 = 3."""
    return replace(PLAIN, killing_stun_mult_base=1, killing_stun_mult_fixed=None)


# 4d6 Killing is 12 DC: two packets of 6 DC, 2d6 each. 2+3 and 4+5.
_FOUR_D6 = DiceValues(damage=[2, 3, 4, 5], stun_multiplier=[5])


def test_two_packets_each_against_rpd():
    """Packets 5 and 9 against rPD 4: 1 + 5 BODY, not 14 - 4 = 10."""
    power = _claws(4)
    damage = compute_damage(power, _FOUR_D6, _template())
    assert damage.packets == (5, 9)
    assert damage.body == 14
    taken = damage_taken(power, _target(pd=4, rpd=4), _FOUR_D6, _template(), distance_m=None)
    assert taken.body == 1 + 5
    # The same roll bought without it: one packet, 14 - 4.
    plain = damage_taken(_claws(4, split=False), _target(pd=4, rpd=4),
                         _FOUR_D6, _template(), distance_m=None)
    assert plain.damage.packets == (14,)
    assert plain.body == 10


def test_stun_from_the_sum():
    """One STUN Multiplier on the summed BODY (14 x 3), defenses once."""
    damage = compute_damage(_claws(4), _FOUR_D6, _template())
    assert damage.stun_multiplier == 3
    assert damage.stun == 14 * 3
    taken = damage_taken(_claws(4), _target(pd=10, rpd=4), _FOUR_D6, _template(), distance_m=None)
    assert taken.stun == 42 - 10


def test_normal_damage_splits_its_body_too():
    """A Normal attack (6E1 p.388): BODY per packet against PD, STUN whole.

    6d6 is 3d6 + 3d6. 6,6,2 is 14 STUN / 5 BODY; 1,1,3 is 5 STUN / 1 BODY.
    Against PD 3: BODY 2 + 0, STUN 19 - 3.
    """
    power = _claws(6, killing=False)
    dice = DiceValues(damage=[6, 6, 2, 1, 1, 3])
    taken = damage_taken(power, _target(pd=3, rpd=0), dice, _template(), distance_m=None)
    assert taken.damage.packets == (5, 1)
    assert taken.damage.stun == 19
    assert taken.stun == 16
    assert taken.body == 2


def test_hit_location_per_packet():
    """Each packet through the location's BODY step; STUN is the summed
    BODY times the location's STUNx, then defenses (6E2 p.108)."""
    vitals = LocationEffect(name="Vitals", stun_x=4.0, normal_stun_x=1.5,
                            body_x=2.0, ocv_mod=-8)
    taken = damage_taken(_claws(4), _target(pd=4, rpd=4), _FOUR_D6, _template(),
                         location=vitals, distance_m=None)
    assert taken.body == (5 - 4) * 2 + (9 - 4) * 2
    assert taken.stun == 14 * 4 - 4
    # A packet that does not get through adds nothing, doubled or not.
    plain = damage_taken(_claws(4), _target(pd=6, rpd=6), _FOUR_D6, _template(),
                         location=vitals, distance_m=None)
    assert plain.body == 0 + (9 - 6) * 2


def test_knockback_from_the_larger_packet():
    """6E1 p.388: Knockback from the higher BODY roll, 9 here and not 14."""
    damage = compute_damage(_claws(4), _FOUR_D6, _template())
    assert knockback_body_rolled(damage) == 9
    plain = compute_damage(_claws(4, split=False), _FOUR_D6, _template())
    assert knockback_body_rolled(plain) == 14

    # At the attack door.
    template = replace(_template(), use_knockback=True)
    hit = ToHitResult(hit=True, roll=10, target_number=11, margin=1,
                      effective_ocv=5, effective_dcv=3, range_penalty=0,
                      hit_location_penalty=0, csl_bonus=0)
    me = _target(pd=2, rpd=0)
    them = _target(pd=4, rpd=4)
    dice = replace(_FOUR_D6, knockback=[1, 1, 1])
    result = AttackAction().resolve(AttackInput(
        attacker=me, target=them, power=_claws(4), distance_m=None, aim=None,
        dice=dice, fixed_to_hit=hit, shots_fired=1), template)
    expected = compute_knockback(body=9, knockback_dice=[1, 1, 1],
                                 kb_resistance_m=0, template=template)
    assert result.knockback is not None
    assert result.knockback.distance_m == expected.distance_m
    whole = compute_knockback(body=14, knockback_dice=[1, 1, 1],
                              kb_resistance_m=0, template=template)
    assert result.knockback.distance_m < whole.distance_m


def test_odd_dc_split():
    """RULING (controller, 2026-12-03): ceil/floor, larger half first."""
    # 2d6+1 Killing is 7 DC: 4 (1d6+1) then 3 (1d6).
    seven = packets_of(_claws(2, plus_one=True), 2)
    assert seven == (Dice(1, False, True, False), Dice(1, False, False, False))
    # 1d6+1 Killing is 4 DC: 1/2d6 and 1/2d6, so it rolls TWO dice, not one.
    four = packets_of(_claws(1, plus_one=True), 1)
    assert four == (Dice(0, True, False, False), Dice(0, True, False, False))
    assert dice_to_roll(_claws(1, plus_one=True), 1) == 2
    assert dice_to_roll(_claws(1, plus_one=True, split=False), 1) == 1
    # 1 1/2d6 Killing is 5 DC: 1d6 then 1/2d6.
    assert packets_of(_claws(1, half=True), 1) == (
        Dice(1, False, False, False), Dice(0, True, False, False))
    # Normal: whole dice ceil/floor; the 1/2d6 (not a DC, 6E2 p.99) goes
    # with the first, larger packet (RULING R15, controller 2026-12-03).
    assert packets_of(_claws(7, killing=False), 7) == (
        Dice(4, False, False, False), Dice(3, False, False, False))
    assert packets_of(_claws(7, killing=False, half=True), 7) == (
        Dice(4, True, False, False), Dice(3, False, False, False))
    assert packets_of(_claws(6, killing=False, half=True), 6) == (
        Dice(3, True, False, False), Dice(3, False, False, False))
    # Not bought with it: one packet, the attack's own dice.
    assert packets_of(_claws(2, plus_one=True, split=False), 2) == (
        Dice(2, False, True, False),)

    # The odd split resolved: 1d6+1 then 1d6, the pip on the first.
    damage = compute_damage(_claws(2, plus_one=True),
                            DiceValues(damage=[3, 4], stun_multiplier=[1]), _template())
    assert damage.packets == (4, 4)
    # A half die rolled inside a packet is that packet's own (6E2 p.98).
    damage = compute_damage(_claws(1, plus_one=True),
                            DiceValues(damage=[6, 1], stun_multiplier=[1]), _template())
    assert damage.packets == (3, 1)


def test_a_roll_short_of_both_halves_raises():
    """No silent reading: the roll must cover both packets."""
    import pytest

    with pytest.raises(ValueError, match="Reduced Penetration"):
        compute_damage(_claws(1, plus_one=True),
                       DiceValues(damage=[6], stun_multiplier=[1]), _template())


# ---------------------------------------------------------------------------
# The seam: offered, resolved, folded, replayed
# ---------------------------------------------------------------------------

def test_offered_resolved_folded_and_replayed():
    from kirby_dice import RandomRoller

    import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
    from kirby_combat.loop import run_guarded_phase
    from kirby_combat.loop.run import _situation_for
    from kirby_combat.serialization import from_dict, to_dict
    from kirby_combat.session.parity import divergence
    from kirby_combat.side import Side
    from kirby_combat.squads import KEEP_ORDERS
    from tests.loop.conftest import encounter_of, fighter

    # A 4d6 Killing ranged attack with Reduced Penetration, against a man
    # with rPD 2 (the loop fighter's): each packet loses 2, not the whole 2.
    rp = replace(_claws(4), xmlid="RKA", name="Spines", range_m=30.0,
                 is_ranged=True, source_id="spines")
    shooter = synthetic_combatant(
        id="ravel", name="ravel", ocv=9, dcv=5, spd=4, dex=30,
        pd=4, ed=4, rpd=2, red=2, max_stun=40, max_body=12, max_end=40,
        side=Side.named("heroes"), attacks=[rp])
    victim = fighter("bokor", side=Side.named("villains"), dex=10, stun=60)

    class _Shoots:
        def give_orders(self, page):
            return KEEP_ORDERS

        def choose(self, situation):
            if getattr(situation, "out_of_turn", None) is not None:
                return situation.menu[0].action_id
            return next(a.action_id for a in situation.menu
                        if a.kind == "attack" and a.target_id == "bokor")

    for seed in range(1, 40):
        encounter = encounter_of(shooter, victim, seed=seed)
        session = encounter.sessions[0]
        # Offered: the attack on the menu is the power with the split.
        offer = next(a for a in _situation_for(session, "ravel").menu
                     if a.kind == "attack")
        assert offer._attack_view.reduced_penetration is True
        step = run_guarded_phase(encounter, _Shoots(), roller=RandomRoller(seed=seed),
                                 on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)
        assert step.actor_id == "ravel" and step.kind == "attack"
        (row,) = [e for e in step.events if e.kind == "ActionResolved"
                  and (e.result_payload or {}).get("target_id") == "bokor"]
        payload = row.result_payload
        if payload["hit"]:
            break
    else:
        raise AssertionError("no seed hit in 39 tries")

    # Resolved: the roll covered both packets, recorded first then second.
    rolled = payload["dice_rolled"]["damage"]
    assert len(rolled) == dice_to_roll(rp, 4) == 4
    packets = (rolled[0] + rolled[1], rolled[2] + rolled[3])
    assert payload["body_packets"] == list(packets)
    rpd = 2
    assert payload["body_dealt"] == sum(max(0, p - rpd) for p in packets)
    # Folded: his BODY on the session is what the packets put through.
    after = step.session.combatants["bokor"]
    assert after.state.current_body == 12 - payload["body_dealt"]
    assert divergence(step.session) == []
    # Replayed from the wire: the rows round-trip and say the same thing.
    rows = [from_dict(to_dict(e)) for e in step.session.event_log]
    assert [r.kind for r in rows] == [e.kind for e in step.session.event_log]
    (again,) = [r for r in rows if r.kind == "ActionResolved"
                and (r.result_payload or {}).get("target_id") == "bokor"]
    assert again.result_payload["body_packets"] == list(packets)


def test_a_split_that_needs_more_dice_draws_them():
    """1d6+1 Killing with Reduced Penetration is 1/2d6 + 1/2d6: the resolver
    draws two dice, not the one the unsplit attack rolls, and records both."""
    from kirby_dice import RandomRoller

    import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
    from kirby_combat.loop import run_guarded_phase
    from kirby_combat.session.parity import divergence
    from kirby_combat.side import Side
    from kirby_combat.squads import KEEP_ORDERS
    from tests.loop.conftest import encounter_of, fighter

    rp = replace(_claws(1, plus_one=True), xmlid="RKA", name="Quills",
                 range_m=30.0, is_ranged=True, source_id="quills")
    shooter = synthetic_combatant(
        id="ravel", name="ravel", ocv=9, dcv=5, spd=4, dex=30,
        pd=4, ed=4, rpd=2, red=2, max_stun=40, max_body=12, max_end=40,
        side=Side.named("heroes"), attacks=[rp])
    victim = fighter("bokor", side=Side.named("villains"), dex=10, stun=60)

    class _Shoots:
        def give_orders(self, page):
            return KEEP_ORDERS

        def choose(self, situation):
            if getattr(situation, "out_of_turn", None) is not None:
                return situation.menu[0].action_id
            return next(a.action_id for a in situation.menu if a.kind == "attack")

    for seed in range(1, 40):
        step = run_guarded_phase(encounter_of(shooter, victim, seed=seed), _Shoots(),
                                 roller=RandomRoller(seed=seed), on_unresolvable="raise",
                                 guards=OUT_OF_REACH, campaign=None)
        (row,) = [e for e in step.events if e.kind == "ActionResolved"
                  and (e.result_payload or {}).get("target_id") == "bokor"]
        if row.result_payload["hit"]:
            break
    else:
        raise AssertionError("no seed hit in 39 tries")
    rolled = row.result_payload["dice_rolled"]["damage"]
    assert len(rolled) == 2
    halves = tuple((v + 1) // 2 for v in rolled)       # 1/2d6 each (6E2 p.98)
    assert tuple(row.result_payload["body_packets"]) == halves
    assert divergence(step.session) == []


def test_odds_price_the_split_as_the_door_does():
    """`odds.average_through` enumerates both packets apart: brute force over
    every face of a 1 1/2d6 Killing attack (1d6 then 1/2d6) agrees."""
    import itertools

    from kirby_combat.odds import average_through

    power = _claws(1, half=True)
    target = _target(pd=3, rpd=3)
    template = _template()
    stun = body = 0.0
    for a, b, m in itertools.product(range(1, 7), repeat=3):
        taken = damage_taken(power, target, DiceValues(damage=[a, b],
                                                       stun_multiplier=[m]), template, distance_m=None)
        stun += taken.stun / 216
        body += taken.body / 216
    priced = average_through(power, target, template, distance_m=None)
    assert abs(priced.body - body) < 1e-9
    assert abs(priced.stun - stun) < 1e-9
    # And it is not the unsplit price: 1d6 and 1/2d6 each against 3 rPD.
    whole = average_through(_claws(1, half=True, split=False), target, template, distance_m=None)
    assert priced.body < whole.body


def test_a_half_die_bite_is_two_pips_and_rolls_nothing():
    """1/2d6 Killing is 2 DC: +1 and +1 (6E1 p.388, ceil/floor RULING). A
    split attack is rolled as its own packets (`whole_dice_rolled`), so it
    draws no damage die and does 1 BODY per packet."""
    from kirby_dice import RandomRoller

    import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
    from kirby_combat.loop import run_guarded_phase
    from kirby_combat.resolution.reduced_penetration import whole_dice_rolled
    from kirby_combat.session.parity import divergence
    from kirby_combat.side import Side
    from kirby_combat.squads import KEEP_ORDERS
    from tests.loop.conftest import encounter_of, fighter

    bite = replace(_claws(0, half=True), xmlid="RKA", name="Nip",
                   range_m=30.0, is_ranged=True, source_id="nip")
    assert packets_of(bite, 0) == (Dice(0, False, True, False),
                                   Dice(0, False, True, False))
    assert whole_dice_rolled(bite) == 0
    assert whole_dice_rolled(_claws(0, half=True, split=False)) == 0, (
        "no one-die floor: unsplit 1/2d6 draws only its half die")
    shooter = synthetic_combatant(
        id="ravel", name="ravel", ocv=9, dcv=5, spd=4, dex=30,
        pd=4, ed=4, rpd=2, red=2, max_stun=40, max_body=12, max_end=40,
        side=Side.named("heroes"), attacks=[bite])
    victim = fighter("bokor", side=Side.named("villains"), dex=10, stun=60)

    class _Shoots:
        def give_orders(self, page):
            return KEEP_ORDERS

        def choose(self, situation):
            if getattr(situation, "out_of_turn", None) is not None:
                return situation.menu[0].action_id
            return next(a.action_id for a in situation.menu if a.kind == "attack")

    for seed in range(1, 40):
        step = run_guarded_phase(encounter_of(shooter, victim, seed=seed), _Shoots(),
                                 roller=RandomRoller(seed=seed), on_unresolvable="raise",
                                 guards=OUT_OF_REACH, campaign=None)
        (row,) = [e for e in step.events if e.kind == "ActionResolved"
                  and (e.result_payload or {}).get("target_id") == "bokor"]
        if row.result_payload["hit"]:
            break
    else:
        raise AssertionError("no seed hit in 39 tries")
    assert row.result_payload["dice_rolled"]["damage"] == []
    assert row.result_payload["body_packets"] == [1, 1]
    assert divergence(step.session) == []


def test_odds_price_a_pip_only_split_as_the_door_resolves_it():
    """0d6+1 Killing with Reduced Penetration is +1 and nothing (6E1 p.388):
    the door draws no die and does 1 BODY. `odds` priced it at zero."""
    from kirby_combat.odds import average_through

    power = _claws(0, plus_one=True)
    target = _target(pd=0, rpd=0)
    template = _template()
    door = damage_taken(power, target, DiceValues(damage=[], stun_multiplier=[1]),
                        template, distance_m=None)
    assert door.body == 1
    priced = average_through(power, target, template, distance_m=None)
    assert abs(priced.body - 1.0) < 1e-9
    # One multiplier roll averaged: 1/2d6 faces 1,1,2,2,3,3 -> mean 2.
    assert abs(priced.stun - 2.0) < 1e-9


def test_str_goes_in_before_the_split_on_a_real_build():
    """A built 1d6 HKA with Reduced Penetration, STR 25: STR adds 3 DC (the
    doubling cap, 6E2 p.99) to make 2d6, THEN it halves into 1d6 + 1d6
    (6E1 p.388). Halving first would give 1/2d6 and +1, then STR."""
    from kirby_cost.io.build_json import build_from_json

    from kirby_combat.hero_view import HeroCombatant
    from tests.corpus import require_template

    require_template()
    chars = [{"xmlid": "STR", "levels": 15}] + [
        {"xmlid": x, "levels": 0} for x in (
            "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED", "REC",
            "OCV", "DCV")]
    hero = build_from_json({
        "name": "Tusk", "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0, "characteristics": chars,
        "powers": [{"id": "990101", "xmlid": "HKA", "name": "Tusks", "levels": 1,
                    "modifiers": [{"xmlid": "REDUCEDPENETRATION"}]}],
        "skills": [], "perks": [], "talents": [], "martial_arts": [],
        "disadvantages": [], "equipment": [],
    })
    tusks = next(a for a in HeroCombatant.from_build(hero, id="t").attacks
                 if a.name == "Tusks")
    assert tusks.reduced_penetration is True
    assert (tusks.damage_dice, tusks.half_die, tusks.plus_one) == (2, False, False)
    assert packets_of(tusks, tusks.damage_dice) == (
        Dice(1, False, False, False), Dice(1, False, False, False))
    damage = compute_damage(tusks, DiceValues(damage=[4, 5], stun_multiplier=[1]),
                            _template())
    assert damage.packets == (4, 5)


def test_a_pushed_dc_goes_in_before_the_split():
    """A Push's added Damage Class goes in BEFORE the halving (6E1 p.388;
    RULING R13, controller 2026-12-03: the power carries the pushed count).
    2d6 Killing pushed is 2d6+1 (7 DC: a Killing die is 3 DC, 6E2 p.97),
    split 4 and 3, that is 1d6+1 then 1d6, two dice drawn."""
    from kirby_dice import RandomRoller

    import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
    from kirby_combat.loop import run_guarded_phase
    from kirby_combat.session.parity import divergence
    from kirby_combat.side import Side
    from kirby_combat.squads import KEEP_ORDERS
    from tests.loop.conftest import encounter_of, fighter

    spines = replace(_claws(2), xmlid="RKA", name="Spines", range_m=30.0,
                     is_ranged=True, source_id="spines")
    shooter = synthetic_combatant(
        id="ravel", name="ravel", ocv=12, dcv=5, spd=4, dex=30,
        pd=4, ed=4, rpd=2, red=2, max_stun=40, max_body=12, max_end=60,
        side=Side.named("heroes"), attacks=[spines])
    victim = fighter("bokor", side=Side.named("villains"), dex=10, stun=60)

    class _Pushes:
        def give_orders(self, page):
            return KEEP_ORDERS

        def choose(self, situation):
            if getattr(situation, "out_of_turn", None) is not None:
                return situation.menu[0].action_id
            return next(a.action_id for a in situation.menu if a.kind == "push")

    for seed in range(1, 60):
        step = run_guarded_phase(encounter_of(shooter, victim, seed=seed), _Pushes(),
                                 roller=RandomRoller(seed=seed), on_unresolvable="raise",
                                 guards=OUT_OF_REACH, campaign=None)
        (row,) = [e for e in step.events if e.kind == "ActionResolved"
                  and (e.result_payload or {}).get("target_id") == "bokor"]
        if row.result_payload["hit"]:
            break
    else:
        raise AssertionError("no push hit in 59 seeds")
    a, b = row.result_payload["dice_rolled"]["damage"]
    assert row.result_payload["body_packets"] == [a + 1, b]
    assert divergence(step.session) == []
