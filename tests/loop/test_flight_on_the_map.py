"""What a flier's move writes down and costs, and what happens to him in the
air when he is Stunned or out."""
from __future__ import annotations

from dataclasses import replace

import pytest
from shaped import TEMPLATE, Dice, Picks, armed, encounter_on, scene_with
from test_charges_by_any_movement import H, V, fight, mover

from kirby_combat.loop import run_guarded_phase
from kirby_combat.loop.run import _situation_for
from kirby_combat.placement import move_toward
from kirby_combat.session.parity import divergence
from kirby_combat.statuses import PRONE, statuses_for
from kirby_combat.vitals import record_vitals_change
from kirby_world.scene import Position, Wall
from tests.guards import OUT_OF_REACH


def _wall(height):
    return Wall(id="w", name="w", segment=(Position(5, -40, 0), Position(5, 40, 0)),
                height_m=height, blocks_los=True, blocks_movement=True, cover_level=4, body=6)


def _moves(session, who):
    return [e for e in session.event_log
            if e.kind == "MovementResolved" and e.combatant_id == who]


def test_a_flight_over_a_wall_is_logged_leg_by_leg():
    session = fight({"flight": 40}, walls=[_wall(3.0)])
    after, out = move_toward(session, "a", Position(9, 0, 0), mode="flight",
                             distance_m=40, template=TEMPLATE, roller=Dice())
    assert out.reachable
    path = [(e.to_pos["x"], e.to_pos["z"]) for e in _moves(after, "a")]
    assert path == [(0, 3), (9, 3), (9, 0)]
    assert divergence(after) == []


def test_a_climb_costs_the_end_of_the_metres_it_uses():
    """20m of Flight at 1 END per 10 Active Points (synthetic: 1 END a full
    move): 10m straight up is the whole move, 10m level is half of it."""
    from kirby_combat import endurance

    paid = []
    real = endurance.movement_end

    def spy(cost, *, used_m, combat_m):
        paid.append(used_m)
        return real(cost, used_m=used_m, combat_m=combat_m)

    endurance.movement_end = spy
    try:
        for to in (Position(0, 0, 10), Position(0, 10, 0)):
            move_toward(fight({"flight": 20}), "a", to, mode="flight", distance_m=20,
                        template=TEMPLATE, roller=Dice())
    finally:
        endurance.movement_end = real
    assert paid == pytest.approx([20, 10])


def test_a_flier_behind_a_tall_building_is_still_offered_a_move():
    menu = _situation_for(fight({"flight": 8}, walls=[_wall(12.0)]), "a").menu
    assert "move:flight:b" in {a.action_id for a in menu}


def _aloft(z=20.0, gravity=1.0):
    scene = scene_with({"a": (0, 0, z), "b": (10, 0, 0), "c": (-10, 0, 0)})
    scene = replace(scene, ambient=replace(scene.ambient, gravity_scale=gravity))
    return encounter_on(scene, mover({"flight": 20}), armed("b", None, side=H, dex=10),
                        armed("c", None, side=V, dex=20))    # the fight goes on without a


def _pass_a_phase(enc):
    """Steps until somebody has had a Phase, and the fight after it."""
    for _ in range(4):
        out = run_guarded_phase(enc, Picks(lambda a, _s: a.kind == "hold"),
                                roller=Dice(face=3), on_unresolvable="raise",
                                guards=OUT_OF_REACH, campaign=None)
        if out.kind == "hold":
            return out.session
    raise AssertionError("nobody had a Phase")


def test_a_flier_knocked_out_falls():
    enc = _aloft()
    enc.sessions[0], _ = record_vitals_change(enc.sessions[0], "a", stun=-60,
                                              reason="test", caused_by="b")
    after = _pass_a_phase(enc)
    assert after.scene.combatant_positions["a"].z == 0
    assert after.combatants["a"].state.current_body < 12      # 10d6 (6E2 p.140)
    assert PRONE in statuses_for(after, "a")
    assert [e.move_type for e in _moves(after, "a")] == ["fall"]
    assert divergence(after) == []


def test_a_flier_who_is_well_stays_up():
    assert _pass_a_phase(_aloft()).scene.combatant_positions["a"].z == 20


def test_nobody_falls_where_there_is_no_gravity():
    enc = _aloft(gravity=0.0)
    enc.sessions[0], _ = record_vitals_change(enc.sessions[0], "a", stun=-60,
                                              reason="test", caused_by="b")
    assert _pass_a_phase(enc).scene.combatant_positions["a"].z == 20


def test_a_man_past_the_edge_of_the_map_is_left_to_the_edge_rule():
    """Past the edge nothing is drawn to land on (`off_board.py`)."""
    from kirby_combat.out_of_the_air import drop_the_helpless

    session = _aloft().sessions[0]
    session.scene.combatant_positions["a"] = Position(200, 0, 3)
    session, _ = record_vitals_change(session, "a", stun=-60, reason="test", caused_by="b")
    assert drop_the_helpless(session, template=TEMPLATE, roller=Dice()) is session
