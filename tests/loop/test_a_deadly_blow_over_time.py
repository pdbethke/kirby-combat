"""Each dose of a Damage Over Time weapon strikes the man it landed on, so a
Deadly Blow stated against him is in every one (6E1 p.113, p.329)."""
from __future__ import annotations

from dataclasses import replace

import pytest

from shaped import Dice, armed, encounter_on, payloads, scene_with, shaped_blast, Picks

from kirby_combat.loop import run_guarded_phase
from kirby_combat.models import DeadlyBlow
from kirby_combat.power_modifiers import DamageOverTimeSpec
from kirby_combat.side import Side
from kirby_combat.talents.dc_talents import state_deadly_blow
from tests.guards import OUT_OF_REACH


@pytest.mark.parametrize("one_defense", [False, True])
@pytest.mark.parametrize("against, later, dice", [
    (("b",), ("b",), 2), ((), (), 1),
    # A dose is the blow that landed: what the table says afterwards (he has
    # turned round) neither takes it off nor puts it on.
    (("b",), (), 2), ((), ("b",), 1)])
def test_every_dose_carries_what_the_blow_landed_with(one_defense, against, later, dice):
    knife = replace(
        shaped_blast("a-knife", 1, damage_over_time=DamageOverTimeSpec(
            increments=3, interval_segments=1, lockout=False, one_defense=one_defense,
            unbuilt=())),
        damage_type="killing", defense_type="pd",
        deadly_blows=(DeadlyBlow("t1", "Deadly Blow: RKA", "against robots", 3),))
    enc = encounter_on(scene_with({"a": (0, 0, 0), "b": (6, 0, 0)}),
                       armed("a", knife, side=Side.named("v"), dex=30),
                       armed("b", None, side=Side.named("h"), dex=10, stun=200,
                             max_stun=200, max_body=90, current_body=90))
    enc = replace(enc, sessions=[
        state_deadly_blow(enc.sessions[0], "a", "t1", against=against)])
    struck, turned = [], []

    def once(action, situation):
        if situation.actor.id == "a" and action.kind == "attack" and not struck:
            struck.append(action)
            return True
        return False

    chooser, roller = Picks(once), Dice(1)
    for _ in range(6):
        enc = run_guarded_phase(enc, chooser, roller=roller, on_unresolvable="raise",
                                guards=OUT_OF_REACH, campaign=None).encounter
        if struck and not turned:
            turned.append(enc)
            enc = replace(enc, sessions=[
                state_deadly_blow(enc.sessions[0], "a", "t1", against=later)])
    doses = payloads(enc.sessions[0], lingering_mode="damage_over_time")
    assert len(doses) == 3
    # Every die shows 1 and his resistant PD is 2, so count the dice by the
    # rolls asked for: each dose rolls its own.
    assert roller.calls.count(dice) >= 3
    if dice == 1:
        assert 2 not in roller.calls
