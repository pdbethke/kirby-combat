"""A Move Through's recoil under Knockdown (6E2 p.70, p.112; review I2).

6E2 p.70: the attacker takes half the damage he did if the blow did
Knockdown or Knockback, the full damage if it did neither. The recoil read
Knockback alone and gave half whenever the template had Knockback off, so
under the Heroic templates (Knockdown, RULING F5) a Move Through that knocked
nobody down cost half.

RULING (fix round 1): "did Knockdown" is the man going down. An Impairing
hit he keeps his feet against (a made DEX Roll) knocked nobody down.

The scene of test_move_by_and_move_through_land.py under RAW_HEROIC: b PD 4,
12 BODY, DEX 10 (an 11- roll). The dice: to-hit 9, the damage, a Hit
Location 3d6 of 9 (Shoulder, BODYx1), the STUN Multiplier die nothing reads,
then the Knockdown DEX Roll.
"""
from __future__ import annotations

from dataclasses import replace

from shaped import Dice, armed, encounter_on, payloads, scene_with  # tests/loop/shaped.py
from kirby_combat.enumeration import LegalAction
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side
from kirby_combat.template import RAW_HEROIC
from kirby_combat.wounds import KNOCKDOWN

RULES = replace(RAW_HEROIC, manage_endurance=False, manage_endurance_npc=False)


def _fight(str_):
    scene = scene_with({"a": (0, 0, 0), "b": (10, 0, 0)})
    return encounter_on(scene,
                        armed("a", None, side=Side.named("v"), dex=30, str_=str_),
                        armed("b", None, side=Side.named("h"), dex=10),
                        template=RULES).sessions[0]


def _through(session, dice):
    offer = LegalAction(action_id="move_through:b", kind="move_through", target_id="b",
                        power_xmlid="MOVE_THROUGH", power_name="move_through", summary="",
                        mode="running")
    return resolve_chosen(session, session.combatants["a"], offer, template=RULES,
                          roller=dice).session


def test_an_impairing_blow_he_keeps_his_feet_against_costs_it_all():
    """STR 20, 12 m: 6d6 of 6s = 36 STUN, 12 BODY. Shoulder x1, PD 4: 8
    BODY, over half his 12, Impairing; DEX Roll 9 against 11-: he stands. Full
    recoil (6E2 p.70): the 36 / 12 rolled."""
    s = _through(_fight(20), Dice(face=3, queue=[[3, 3, 3], [6] * 6, [3, 3, 3], [3], [3, 3, 3]]))
    hit = payloads(s, maneuver="move_through")[0]
    assert hit[KNOCKDOWN]["severity"] == "impaired" and hit[KNOCKDOWN]["fell"] is False
    recoil = payloads(s, kind="maneuver_recoil")[0]
    assert (recoil["stun_rolled"], recoil["body_rolled"]) == (36, 12)
    assert divergence(s) == []


def test_a_blow_that_knocks_him_down_costs_half():
    """Same blow, DEX Roll 15: he falls. Half recoil, 18 / 6."""
    s = _through(_fight(20), Dice(face=3, queue=[[3, 3, 3], [6] * 6, [3, 3, 3], [3], [5, 5, 5]]))
    hit = payloads(s, maneuver="move_through")[0]
    assert hit[KNOCKDOWN]["fell"] is True
    recoil = payloads(s, kind="maneuver_recoil")[0]
    assert (recoil["stun_rolled"], recoil["body_rolled"]) == (18, 6)
    assert divergence(s) == []
