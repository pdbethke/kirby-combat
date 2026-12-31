"""A charge is worth the velocity its run-up buys, by any mode he has.

6E2 p.25: 5m of velocity for each metre moved, up to his Combat Movement; a
dive adds what gravity gives. 6E2 p.70: any movement but Teleportation. Both
charges read Running alone and always hit at its full rate.
"""
from __future__ import annotations

import dataclasses

import pytest
from shaped import TEMPLATE, Dice, armed, encounter_on, payloads, scene_with

from kirby_combat.actions.charge import CannotCharge, plan_charge
from kirby_combat.enumeration import LegalAction
from kirby_combat.loop.registry import UnresolvableAction, resolve_chosen
from kirby_combat.loop.run import _situation_for
from kirby_combat.models import MovementCapability
from kirby_combat.side import Side
from kirby_combat.synthetic import _SyntheticCombatant
from kirby_world.scene import Position, Wall

V, H = Side.named("v"), Side.named("h")


@dataclasses.dataclass
class _Mover(_SyntheticCombatant):
    modes: tuple = ()

    def movement_view(self):
        return [MovementCapability(mode=m, combat_m=float(d), noncombat_m=2.0 * d,
                                   end_cost=1, vertical_m=float(d), active_cost=float(d))
                for m, d in self.modes]


def mover(modes, *, id="a", side=V, **stats):
    base = armed(id, None, side=side, dex=30, str_=20, **stats)
    return _Mover(**{f.name: getattr(base, f.name) for f in dataclasses.fields(base)},
                  modes=tuple(modes.items()))


def fight(modes, *, a=(0, 0, 0), b=(10, 0, 0), walls=None, **b_stats):
    scene = scene_with({"a": a, "b": b}, walls=walls)
    scene = dataclasses.replace(scene, bounds=dataclasses.replace(scene.bounds, max_z=100.0))
    return encounter_on(scene, mover(modes),
                        armed("b", None, side=H, dex=10, **b_stats)).sessions[0]


def plan(session, mode, reach=1.0):
    a = session.combatants["a"]
    return plan_charge(session.scene, a, "b", mode=mode, reach_m=reach,
                       combat_m=max(c.combat_m for c in a.movement_view() if c.mode == mode))


def offers(session, kind):
    return {a.action_id: a for a in _situation_for(session, "a").menu if a.kind == kind}


def charge(session, kind, mode, dice):
    offer = LegalAction(action_id=f"{kind}:{mode}:b", kind=kind, target_id="b", mode=mode,
                        power_xmlid=kind.upper(), power_name=kind, summary="")
    return resolve_chosen(session, session.combatants["a"], offer, template=TEMPLATE,
                          roller=dice).session


def test_the_book_four_metres_of_run_up_is_twenty_of_velocity():
    """6E1 p.156: 40m of Flight, a target 4m away: 20m of velocity."""
    assert plan(fight({"flight": 40}, b=(4, 0, 0)), "flight").velocity_m == pytest.approx(20)


def test_the_book_a_dive_of_forty_metres():
    """6E2 p.25: 40m of Flight straight down is 80m of velocity: +13d6."""
    from kirby_combat.actions.velocity_maneuvers import damage_dice

    p = plan(fight({"flight": 40}, a=(0, 0, 80), b=(0, 0, 0)), "flight", reach=0.0)
    assert p.velocity_m == pytest.approx(80)
    assert damage_dice(strength=0, velocity_mps=p.velocity_m, through=True)[0] == 13


def test_velocity_stops_at_his_combat_movement():
    assert plan(fight({"flight": 30}, b=(20, 0, 0)), "flight").velocity_m == pytest.approx(30)


@pytest.mark.parametrize("kind", ["move_by", "move_through"])
def test_a_flier_charges_at_his_flight(kind):
    session = fight({"running": 12, "flight": 60}, b=(40, 0, 0))
    by_flight = offers(session, kind)[f"{kind}:flight:b"]
    assert by_flight.mode == "flight"
    assert f"{kind}:b" not in offers(session, kind)          # 12m does not get there


def test_running_keeps_its_offer_id():
    assert offers(fight({"running": 12}), "move_through")["move_through:b"].mode == "running"


def test_the_offer_quotes_the_dice_the_blow_rolls():
    """STR 20 -> 4d6, and 4m of run-up -> 20m -> 3d6 more."""
    session = fight({"flight": 40}, b=(4, 0, 0))
    offer = offers(session, "move_through")["move_through:flight:b"]
    assert "7d6" in offer.summary and "20m" in offer.summary
    after = charge(session, "move_through", "flight",
                   Dice(face=3, queue=[[3, 3, 3], [6] * 7]))
    row = payloads(after, maneuver="move_through")[0]
    assert row["velocity_mps"] == pytest.approx(20) and row["mode"] == "flight"


def test_the_ocv_penalty_is_his_own_velocity():
    row = payloads(charge(fight({"flight": 40}, b=(4, 0, 0)), "move_through", "flight",
                          Dice(face=3)), maneuver="move_through")[0]
    slow = payloads(charge(fight({"flight": 40}, b=(20, 0, 0)), "move_through", "flight",
                           Dice(face=3)), maneuver="move_through")[0]
    assert row["velocity_mps"] == 20 and slow["velocity_mps"] == 40
    assert slow["effective_ocv"] == row["effective_ocv"] - 2


def test_he_must_be_able_to_move_two_metres():
    """6E2 p.70."""
    session = fight({"running": 1}, b=(1, 0, 0))
    assert not offers(session, "move_by") and not offers(session, "move_through")
    with pytest.raises(CannotCharge):
        plan(session, "running")


def test_a_charge_from_a_metre_away_has_next_to_no_velocity():
    assert plan(fight({"flight": 40}, b=(1, 0, 0)), "flight").velocity_m == pytest.approx(5)


def test_nobody_charges_by_teleportation():
    session = fight({"teleportation": 40})
    assert not offers(session, "move_by") and not offers(session, "move_through")


def test_a_charge_goes_in_a_straight_line_not_over_a_wall():
    wall = Wall(id="w", name="w", segment=(Position(5, -20, 0), Position(5, 20, 0)),
                height_m=3.0, blocks_los=False, blocks_movement=True, cover_level=4, body=6)
    session = fight({"flight": 60}, walls=[wall])
    assert not offers(session, "move_through")
    with pytest.raises(CannotCharge):
        plan(session, "flight")


def test_a_charge_that_names_no_movement_is_refused():
    offer = LegalAction(action_id="move_by:b", kind="move_by", target_id="b",
                        power_xmlid="MOVE_BY", power_name="move_by", summary="")
    session = fight({"running": 12})
    with pytest.raises(UnresolvableAction):
        resolve_chosen(session, session.combatants["a"], offer, template=TEMPLATE,
                       roller=Dice())


def test_a_flying_move_by_carries_on_past_him():
    after = charge(fight({"flight": 40}, a=(0, 0, 5), b=(10, 0, 5)), "move_by", "flight",
                   Dice(face=3))
    here = after.scene.combatant_positions["a"]
    assert here.x == pytest.approx(40) and here.z == pytest.approx(5)


def test_the_follow_through_stops_at_the_edge_of_the_map():
    after = charge(fight({"flight": 60}, a=(60, 0, 5), b=(70, 0, 5)), "move_by", "flight",
                   Dice(face=3))
    assert after.scene.combatant_positions["a"].x == pytest.approx(80, abs=0.1)


def test_the_follow_through_stops_at_a_wall_and_does_not_climb_it():
    wall = Wall(id="w", name="w", segment=(Position(20, -20, 0), Position(20, 20, 0)),
                height_m=8.0, blocks_los=True, blocks_movement=True, cover_level=4, body=6)
    after = charge(fight({"flight": 60}, a=(0, 0, 5), b=(10, 0, 5), walls=[wall]),
                   "move_by", "flight", Dice(face=3))
    here = after.scene.combatant_positions["a"]
    assert here.x == pytest.approx(20, abs=0.1) and here.z == pytest.approx(5)
