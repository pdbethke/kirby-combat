"""A Constant attack lands in one place, and every later dose hurts there.

6E1 p.127: a Constant attack that hits keeps affecting the target in each of
the attacker's Phases with no further Attack Roll; the page says nothing of
where each later application lands. RULING F2 (controller, 2026-12-05),
matching Peter's 2026-12-05 Damage Over Time ruling and R19 (armor judged
once, where it lands): the Hit Location is the landing's, rolled or aimed
(6E2 p.108-109), and no later dose rolls one of its own. Each dose rolled a
fresh 3d6 location, so a beam that landed on the leg could burn the head on
the next Phase while its armor stayed judged at the leg.
"""
from __future__ import annotations

from dataclasses import replace

import pytest
from kirby_dice import RandomRoller
from shaped import TEMPLATE, Picks, armed, encounter_on, payloads, scene_with, shaped_blast

from kirby_combat.lingering import active_lingering, landing_location
from kirby_combat.loop import run_guarded_phase
from kirby_combat.resolution.hit_location import location_for_roll
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side
from tests.guards import OUT_OF_REACH

LOCATIONS = replace(TEMPLATE, use_hit_locations=True)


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
                       armed("a", shaped_blast("a-beam", 2, constant=True),
                             side=Side.named("v"), dex=30, spd=6),
                       armed("b", None, side=Side.named("h"), dex=10, stun=400,
                             max_stun=400, max_body=200, current_body=200),
                       template=LOCATIONS)
    chooser, dice = _attacks_once(), RandomRoller(seed=seed)
    for _ in range(14):
        enc = run_guarded_phase(enc, chooser, roller=dice, on_unresolvable="raise",
                                guards=OUT_OF_REACH, campaign=None).encounter
    return enc.sessions[0]


def test_every_constant_dose_hurts_where_it_landed():
    checked = 0
    for seed in range(1, 40):
        s = _run(seed)
        landing = [p for p in payloads(s, power_source_id="a-beam")
                   if p.get("lingering_mode") is None]
        if not landing or not landing[0]["hit"]:
            continue
        assert landing[0]["aim"] is None
        assert len(landing[0]["hit_location_dice"]) == 3
        doses = payloads(s, lingering_mode="constant")
        assert len(doses) >= 2, seed
        where = location_for_roll(sum(landing[0]["hit_location_dice"]))
        assert landing[0]["location"] == where
        assert {d["location"] for d in doses} == {where}, seed
        # And no dose drew location dice of its own.
        assert all(d["dice_rolled"]["hit_location"]
                   == landing[0]["hit_location_dice"] for d in doses)
        assert divergence(s) == []
        checked += 1
        if checked == 5:
            return
    raise AssertionError(f"only {checked} landings in 39 seeds")


def test_a_constant_recording_without_the_landing_location_is_refused_by_name():
    """A fight recorded before the landing kept its location is refused, not
    read as an unaimed hit with no dice."""
    for seed in range(1, 40):
        s = _run(seed)
        effects = [e for e in active_lingering(s)] or None
        landing = [e for e in s.event_log if e.kind == "ActionResolved"
                   and (e.result_payload or {}).get("power_source_id") == "a-beam"]
        if not landing or not landing[0].result_payload["hit"] or effects is None:
            continue
        old = {k: v for k, v in landing[0].result_payload.items()
               if k not in ("aim", "hit_location_dice")}
        log = [replace(e, result_payload=old) if e is landing[0] else e
               for e in s.event_log]
        with pytest.raises(KeyError, match="carries no hit location"):
            landing_location(replace(s, event_log=log), effects[0])
        return
    raise AssertionError("no Constant landing in 39 seeds")
