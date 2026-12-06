"""A lingering attack whose landing finds the cover hit the cover, not him.

6E2 p.43: with Hit Locations, a shot at a man Behind Cover whose Hit
Location roll lands on a covered location hits the cover and does him no
damage. RULING F6 (controller, 2026-12-05, review M2 of batch A): a Constant
(6E1 p.127) or Damage Over Time (6E1 p.329-330) attack whose landing roll
finds the cover therefore starts NO lingering effect, so no dose ever
follows. Each later dose resolves where the attack landed (RULING F2 and
Peter's 2026-12-05 Damage Over Time ruling); it landed on the cover, so the
doses had a location the landing said it never touched (location 14, the
thigh behind the barrel, at full damage, no cover level).

Hand-built: a barrel (cover 2/4: 6E2 p.43's example, a roll of 12 or more
hits the rock) between a shooter and his mark, Hit Locations on, every die
scripted: the to-hit 3d6 are 3, 3, 3 (a 9 hits), the location 3d6 6, 4, 4
(14: behind the barrel) or 3, 3, 3 (9: the shoulder, exposed).
"""
from __future__ import annotations

from dataclasses import replace

import pytest
from shaped import TEMPLATE, armed, payloads, scene_with, session_on, shaped_blast

from kirby_combat.actions.recording import resolve_attack_in_session
from kirby_combat.lingering import active_lingering
from kirby_combat.models import AttackInput, DiceValues
from kirby_combat.power_modifiers import DamageOverTimeSpec
from kirby_combat.scene.scene import Position, Wall
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side

LOCATIONS = replace(TEMPLATE, use_hit_locations=True)

BEHIND_THE_BARREL = [6, 4, 4]     # 14: covered at cover 2 (12 or more)
IN_THE_OPEN = [3, 3, 3]           # 9: the shoulder, exposed


def _power(mode: str):
    if mode == "constant":
        return shaped_blast("a-beam", 2, constant=True)
    return shaped_blast("a-venom", 2, damage_over_time=DamageOverTimeSpec(
        increments=4, interval_segments=1, lockout=False, one_defense=False,
        unbuilt=()))


def _shoot(mode: str, location_dice: list[int]):
    barrel = Wall(
        id="barrel", name="Barrel",
        segment=(Position(3.0, -1.0, 0.0), Position(3.0, 1.0, 0.0)),
        height_m=1.2, blocks_los=False, blocks_movement=True,
        cover_level=2, body=4, def_value=2, climb_difficulty=0)
    power = _power(mode)
    s = session_on(
        scene_with({"a": (0, 0, 0), "b": (6, 0, 0)}, walls=[barrel]),
        armed("a", power, side=Side.named("v"), dex=30, spd=6),
        armed("b", None, side=Side.named("h"), dex=10, stun=400,
              max_stun=400, max_body=200, current_body=200),
        template=LOCATIONS)
    attack = AttackInput(
        attacker=s.combatants["a"], target=s.combatants["b"], power=power,
        distance_m=6.0, aim=None, shots_fired=1,
        dice=DiceValues(to_hit=[3, 3, 3], damage=[3, 3],
                        hit_location=list(location_dice),
                        stun_multiplier=[3]))
    s, result = resolve_attack_in_session(s, attack, LOCATIONS, roller=s.dice_roller)
    return s, result


@pytest.mark.parametrize("mode", ["constant", "damage_over_time"])
def test_a_landing_on_the_cover_starts_no_doses(mode):
    s, result = _shoot(mode, BEHIND_THE_BARREL)
    (row,) = [p for p in payloads(s, target_id="b") if "hit" in p]
    assert row["cover_level"] == 2
    assert row["hit"] is True
    if mode == "constant":
        assert row["location"] is None    # the attack door's own row
    else:
        assert row["found_cover"] is True  # the Damage Over Time door's
    assert result.stun_dealt == 0 and result.body_dealt == 0
    assert active_lingering(s) == []
    assert any("finds the cover" in line for line in result.audit_trail)
    assert divergence(s) == []


@pytest.mark.parametrize("mode", ["constant", "damage_over_time"])
def test_a_landing_in_the_open_still_lingers(mode):
    s, _result = _shoot(mode, IN_THE_OPEN)
    (effect,) = active_lingering(s)
    assert effect.target_id == "b"
    assert divergence(s) == []
