"""A Ranged Aid reaches; a plain one is touch (6E1 p.169, p.233, p.132).

Aid (6E1 p.169) and Healing (6E1 p.233) are No Range powers; bought with the
Ranged Advantage (6E1 p.132, p.344) they work at Standard Range. HD's
``range`` field says only whether a power is ranged BY DEFAULT and stays
"No" on a Ranged Aid; kirby-cost's `is_ranged` and `range_value` (0.13.1)
carry the Advantage. The menu decided reach by ``range == "yes"``, so a
Ranged Aid was offered only at touch.

RULING F4 (controller, 2026-12-05): a Line Of Sight power (6E1 p.346: no
Range limit, no Range Modifier, it needs actual line of sight; kirby-cost's
``range_value`` -1) reaches any distance at which he can see the target,
gated by perception and line of sight as other such powers are, not by
metres.

Aid is no attack, so Brace stays out of it (RULING, Peter 2026-12-04).

Hand-built Aid STR 2d6 (12 Active Points): plain, Ranged (range 120m, 10m x
the 12 base points, 6E1 p.131), or Ranged + Line Of Sight.
"""
from __future__ import annotations
from kirby_combat.sight import Sight

import pytest
from conftest import fighter                             # tests/loop/conftest.py
from fixtures.terms import terms_stated
from kirby_dice import FakeRoller, RandomRoller

from kirby_combat.enumeration import enumerate_actions
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.scene.scene import (
    AmbientConditions, Position, Scene, SceneBounds, Surface, Wall,
)
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side
from kirby_combat.template import CombatTemplate
from tests.corpus import require_template

TEMPLATE = CombatTemplate.default_6e_superheroic()
HEROES, VILLAINS = Side.named("heroes"), Side.named("villains")
_CHARS = ("STR", "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED",
          "REC", "OCV", "DCV")


def _aid(*mods: str):
    from kirby_cost.io.build_json import build_from_json

    require_template()
    hero = build_from_json({
        "name": "t", "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0,
        "characteristics": [{"xmlid": x, "levels": 0} for x in _CHARS],
        "powers": [{"id": "991001", "xmlid": "AID", "name": "Boost",
                    "levels": 2, "input": "STR",
                    "modifiers": [{"xmlid": m} for m in mods]}],
        "skills": [], "perks": [], "talents": [], "martial_arts": [],
        "disadvantages": [], "equipment": []})
    return hero.powers[0]


def _session(power, *, apart_m: float, wall: bool = False):
    medic = fighter("medic", side=HEROES)
    medic.hero.powers.append(power)
    walls = [Wall(id="w", name="brick", height_m=4.0, blocks_los=True,
                  blocks_movement=True,
                  segment=(Position(apart_m / 2, -5.0, 0.0),
                           Position(apart_m / 2, 5.0, 0.0)),
                  cover_level=4, body=10, def_value=6,
                  climb_difficulty=0)] if wall else []
    far = apart_m + 10.0
    scene = Scene(
        id="lane", name="lane",
        bounds=SceneBounds(-10.0, -10.0, 0.0, far, 10.0, 10.0),
        surfaces=[Surface(id="g", name="g",
                          polygon_xy=[(-10, -10), (far, -10), (far, 10), (-10, 10)],
                          elevation_m=0.0, surface_type="ground", cover_level=0)],
        walls=walls, hazards=[], ambient=AmbientConditions(light_level=4),
        combatant_positions={"medic": Position(0.0, 0.0, 0.0),
                             "brick": Position(apart_m, 0.0, 0.0),
                             "foe": Position(0.0, 8.0, 0.0)})
    return terms_stated(CombatSession.create(
        id="s", scene=scene, template=TEMPLATE, dice_roller=RandomRoller(seed=3),
        combatants=[medic, fighter("brick", side=HEROES),
                    fighter("foe", side=VILLAINS)]).start())


def _aids_on_brick(session):
    medic = session.combatants["medic"]
    menu = enumerate_actions(
        medic, [session.combatants["foe"]],
        allies=[session.combatants["brick"]], scene=session.scene,
        has_scene=True, sight=Sight.unobstructed())
    return [a for a in menu if a.kind == "aid" and a.target_id == "brick"]


def test_a_plain_aid_is_not_offered_at_ten_metres():
    assert _aids_on_brick(_session(_aid(), apart_m=10.0)) == []


def test_a_ranged_aid_is_offered_at_ten_metres_and_resolves():
    session = _session(_aid("RANGED"), apart_m=10.0)
    (offer,) = _aids_on_brick(session)
    out = resolve_chosen(session, session.combatants["medic"], offer,
                         template=TEMPLATE, roller=FakeRoller([[4, 4]]))
    assert out.result["hit"] is True
    assert out.session.combatants["brick"].combat_stats().str_ == 15 + 8
    assert divergence(out.session) == []


def test_a_ranged_aid_is_not_offered_past_its_range():
    """Standard Range: 10m x the 12 base points, 120m (6E1 p.131)."""
    assert _aids_on_brick(_session(_aid("RANGED"), apart_m=125.0)) == []


@pytest.mark.parametrize("wall,offered", [(False, True), (True, False)])
def test_a_line_of_sight_aid_reaches_what_he_can_see(wall, offered):
    """RULING F4: 300m, far past any Standard Range, offered while he sees
    the man; a wall between them that blocks sight takes it away."""
    session = _session(_aid("RANGED", "LOS"), apart_m=300.0, wall=wall)
    assert bool(_aids_on_brick(session)) is offered
