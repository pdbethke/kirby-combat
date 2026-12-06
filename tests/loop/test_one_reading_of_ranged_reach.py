"""One reading decides whether an attack reaches at range (fix round 1, I1-I3).

6E1 p.129: a Standard Range attack reaches 10m a base point (`range_m`).
6E1 p.344: a Line Of Sight attack has no metres; it reaches whom he can
perceive (RULING F4, controller 2026-12-05), with mental perception for a
mental power (6E1 p.148-149, Mental Powers are LOS). Item 8 made an LOS
attack's ``range_m`` 0.0 and every reader that gated on ``range_m > 0``
read it as reaching nobody (threat picture, Entangle offers) or as melee
(the tactics). `actions.reach.reaches_at_range` and `ranged_reach_m` are
the one reading.

Hand-built Blasts on synthetic fighters, a scene with and without a wall.
"""
from __future__ import annotations

import math
from dataclasses import replace

import pytest

from kirby_combat.actions.reach import ranged_reach_m, reaches_at_range


def _view(**kw):
    from shaped import shaped_blast

    return replace(shaped_blast("zap", 8, range_m=400.0), **kw)


def _scene(apart_m: float, *, wall: bool):
    from kirby_combat.scene.scene import (
        AmbientConditions, Position, Scene, SceneBounds, Surface, Wall,
    )

    far = apart_m + 10.0
    walls = [Wall(id="w", name="brick", height_m=4.0, blocks_los=True,
                  blocks_movement=True,
                  segment=(Position(apart_m / 2, -5.0, 0.0),
                           Position(apart_m / 2, 5.0, 0.0)),
                  cover_level=4, body=10, def_value=6,
                  climb_difficulty=0)] if wall else []
    return Scene(
        id="lane", name="lane",
        bounds=SceneBounds(-10.0, -10.0, 0.0, far, 10.0, 10.0),
        surfaces=[Surface(id="g", name="g",
                          polygon_xy=[(-10, -10), (far, -10), (far, 10), (-10, 10)],
                          elevation_m=0.0, surface_type="ground", cover_level=0)],
        walls=walls, hazards=[], ambient=AmbientConditions(light_level=4),
        combatant_positions={"a": Position(0.0, 0.0, 0.0),
                             "b": Position(apart_m, 0.0, 0.0)})


def _pair(scene):
    """``a`` and ``b`` in a session on ``scene``: `reaches_at_range` reads
    the fight (concealment, Flash, locks), not a bare scene."""
    from conftest import fighter
    from shaped import session_on

    s = session_on(scene, fighter("a"), fighter("b"))
    return s, s.combatants["a"], s.combatants["b"]


def test_standard_range_reaches_its_metres_and_no_further():
    s, a, b = _pair(_scene(401.0, wall=False))
    view = _view()
    assert reaches_at_range(s, a, b, view, distance_m=400.0)
    assert not reaches_at_range(s, a, b, view, distance_m=401.0)
    assert ranged_reach_m(view) == 400.0


@pytest.mark.parametrize("wall,reaches", [(False, True), (True, False)])
def test_line_of_sight_reaches_whom_he_perceives(wall, reaches):
    s, a, b = _pair(_scene(900.0, wall=wall))
    view = _view(range_m=0.0, line_of_sight=True, no_range_modifier=True)
    assert reaches_at_range(s, a, b, view, distance_m=900.0) is reaches
    assert ranged_reach_m(view) == math.inf


def test_a_melee_attack_is_not_asked():
    from kirby_combat.actions.reach import RangedAttackHasNoReach  # noqa: F401
    s, a, b = _pair(_scene(1.0, wall=False))
    melee = _view(range_m=0.0, is_ranged=False)
    with pytest.raises(ValueError, match="melee"):
        reaches_at_range(s, a, b, melee, distance_m=1.0)
    assert ranged_reach_m(melee) == 0.0
