"""A Damage Over Time attack lands in one place, and every dose hurts there.

The book says no more than that the attack hits once and then keeps
working (6E1 p.329-330: one Attack Roll, then the increments). RULING
(Peter, 2026-12-05), in line with R19 (armor judged once, where it lands):
the Hit Location is the landing's, rolled or aimed (6E2 p.108-109), and no
dose rolls one of its own. Every dose rolled a fresh 3d6 location, so a
dart in the leg could burn the head on the next increment, while the armor
went on being judged at the leg.
"""
from __future__ import annotations

from dataclasses import replace

from kirby_dice import RandomRoller
from shaped import TEMPLATE, Picks, armed, encounter_on, payloads, scene_with, shaped_blast

from kirby_combat.loop import run_guarded_phase
from kirby_combat.power_modifiers import DamageOverTimeSpec
from kirby_combat.resolution.hit_location import location_for_roll
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side
from tests.guards import OUT_OF_REACH

LOCATIONS = replace(TEMPLATE, use_hit_locations=True)


def _venom():
    return shaped_blast("a-venom", 2, damage_over_time=DamageOverTimeSpec(
        increments=4, interval_segments=1, lockout=False, one_defense=False,
        unbuilt=()))


def _attacks_once():
    fired = []

    def want(action, situation):
        if situation.actor.id == "a" and action.kind == "attack" and not fired:
            fired.append(action.action_id)
            return True
        return False
    return Picks(want)


def _run(seed):
    scene = scene_with({"a": (0, 0, 0), "b": (6, 0, 0)})
    enc = encounter_on(scene,
                       armed("a", _venom(), side=Side.named("v"), dex=30),
                       armed("b", None, side=Side.named("h"), dex=10, stun=200),
                       template=LOCATIONS)
    chooser, dice = _attacks_once(), RandomRoller(seed=seed)
    for _ in range(12):
        enc = run_guarded_phase(enc, chooser, roller=dice, on_unresolvable="raise",
                                guards=OUT_OF_REACH, campaign=None).encounter
    return enc.sessions[0]


def test_every_dose_hurts_where_it_landed():
    checked = 0
    for seed in range(1, 40):
        s = _run(seed)
        landing = payloads(s, damage_over_time=True)
        if not landing or not landing[0]["hit"]:
            continue
        doses = payloads(s, lingering_mode="damage_over_time")
        assert len(doses) == 4
        where = location_for_roll(sum(landing[0]["hit_location_dice"]))
        assert {d["location"] for d in doses} == {where}, seed
        assert divergence(s) == []
        checked += 1
        if checked == 5:
            return
    raise AssertionError(f"only {checked} landings in 39 seeds")
