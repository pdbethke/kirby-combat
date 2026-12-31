"""movement_reach: per-mode traversal legality + landing + fall (movement spec §2)."""
import pytest

from kirby_combat.scene import (
    Scene, SceneBounds, Surface, Wall, Position, AmbientConditions,
)
from kirby_combat.scene.movement_legality import movement_reach, MovementOutcome


# Scene layout:
#   ground surface z=0 over the whole 0..20 x 0..20 floor
#   rooftop surface z=6 over x in [10,20], y in [0,20]
#   wall at x=8 (base z=0, height 8 -> top z=8) spanning the full y, between
#   the ground start (x=2) and the rooftop region (x>=10).
def _arena() -> Scene:
    return Scene(
        id="arena", name="Urban Rooftop",
        bounds=SceneBounds(0, 0, 0, 20, 20, 20),
        surfaces=[
            Surface(id="ground", name="Ground",
                    polygon_xy=[(0, 0), (20, 0), (20, 20), (0, 20)],
                    elevation_m=0.0, surface_type="ground",
                    cover_level=0, is_supporting=True),
            Surface(id="roof", name="Roof",
                    polygon_xy=[(10, 0), (20, 0), (20, 20), (10, 20)],
                    elevation_m=6.0, surface_type="rooftop",
                    cover_level=0, is_supporting=True),
        ],
        walls=[
            Wall(id="w1", name="Wall",
                 segment=(Position(8, 0, 0), Position(8, 20, 0)),
                 height_m=8.0, blocks_los=True, blocks_movement=True),
        ],
        hazards=[],
        ambient=AmbientConditions(),
        combatant_positions={},
    )


A_GROUND = Position(2, 10, 0)               # ground, before the wall
B_GROUND_ACROSS_WALL = Position(15, 10, 0)  # ground, beyond the wall (same z)
ROOF_POINT_z6 = Position(15, 10, 6)         # on the rooftop surface, z == elevation
BEYOND_ROOF_EDGE = Position(5, 10, 6)       # z=6 but off the roof polygon -> unsupported
MIDAIR_z6 = Position(5, 10, 6)              # z=6 over ground -> not supported
# NOTE: BEYOND_ROOF_EDGE and MIDAIR_z6 are intentionally the same point — they
# describe the same unsupported coordinate but are named for the test's perspective
# (leap-off-ledge vs. teleport-to-midair).


def test_running_blocked_by_wall():
    scene = _arena()
    out = movement_reach("running", A_GROUND, B_GROUND_ACROSS_WALL,
                         distance_m=12, scene=scene)
    # stopped at/short of the wall — never reaches the across-wall target
    assert out.reachable is False
    assert out.landing != B_GROUND_ACROSS_WALL
    # landing is at/before the wall (x <= 8)
    assert out.landing.x <= 8.0 + 1e-6


def test_leap_clears_wall_and_reaches_rooftop():
    scene = _arena()
    out = movement_reach("leaping", A_GROUND, ROOF_POINT_z6,
                         distance_m=20, scene=scene)
    assert out.reachable is True
    assert out.landing.z == 6.0
    assert out.fall is None


def test_leap_overshoot_off_ledge_falls():
    scene = _arena()
    out = movement_reach("leaping", ROOF_POINT_z6, BEYOND_ROOF_EDGE,
                         distance_m=20, scene=scene)
    assert out.fall is not None
    assert out.fall.fall_distance_m > 0


def test_teleport_to_unsupported_point_not_reachable():
    scene = _arena()
    out = movement_reach("teleportation", A_GROUND, MIDAIR_z6,
                         distance_m=30, scene=scene)
    assert out.reachable is False


def test_teleport_to_rooftop_ok():
    scene = _arena()
    out = movement_reach("teleportation", A_GROUND, ROOF_POINT_z6,
                         distance_m=30, scene=scene)
    assert out.reachable is True
    assert out.landing.z == 6.0


def test_flight_reaches_elevation_in_range():
    scene = _arena()
    # Over the 8m wall: 8 up (16m used), 13 across, 2 down (1m): 30.
    out = movement_reach("flight", A_GROUND, ROOF_POINT_z6,
                         distance_m=30, scene=scene)
    assert out.reachable is True
    assert out.fall is None


def test_flight_blocked_by_ceiling():
    scene = _arena()
    above_ceiling = Position(15, 10, 21)   # bounds.max_z is 20
    out = movement_reach("flight", A_GROUND, above_ceiling,
                         distance_m=50, scene=scene)
    assert out.reachable is False


def test_running_off_ledge_falls():
    # Run on the rooftop and step off its edge (x < 10) at z=6 -> unsupported -> fall.
    scene = _arena()
    start = Position(12, 10, 6)
    off_edge = Position(8.5, 10, 6)         # x<10: off the roof, before the wall
    out = movement_reach("running", start, off_edge, distance_m=12, scene=scene)
    assert out.fall is not None
    assert out.fall.fall_distance_m > 0


def test_running_different_elevation_unreachable():
    scene = _arena()
    out = movement_reach("running", A_GROUND, ROOF_POINT_z6,
                         distance_m=30, scene=scene)
    assert out.reachable is False


def test_swimming_only_in_water():
    scene = _arena()
    out = movement_reach("swimming", A_GROUND, B_GROUND_ACROSS_WALL,
                         distance_m=30, scene=scene)
    assert out.reachable is False


def test_swimming_in_water_surface():
    scene = Scene(
        id="pool", name="Pool",
        bounds=SceneBounds(0, 0, -5, 20, 20, 20),
        surfaces=[
            Surface(id="water", name="Water",
                    polygon_xy=[(0, 0), (20, 0), (20, 20), (0, 20)],
                    elevation_m=0.0, surface_type="water",
                    cover_level=0, is_supporting=False),
        ],
        walls=[], hazards=[],
        ambient=AmbientConditions(),
        combatant_positions={},
    )
    a = Position(2, 2, 0)
    b = Position(10, 10, 0)
    out = movement_reach("swimming", a, b, distance_m=30, scene=scene)
    assert out.reachable is True
    assert out.landing == b


def test_tunneling_ground_gate():
    scene = _arena()
    out = movement_reach("tunneling", A_GROUND, B_GROUND_ACROSS_WALL,
                         distance_m=30, scene=scene)
    assert out.reachable is True


def test_unknown_mode():
    scene = _arena()
    out = movement_reach("teyhwopdjf", A_GROUND, B_GROUND_ACROSS_WALL,
                         distance_m=30, scene=scene)
    assert isinstance(out, MovementOutcome)
    assert out.reachable is False
    assert out.landing == A_GROUND


# ---------------------------------------------------------------------------
# M5 coverage: uncovered branches
# ---------------------------------------------------------------------------

def test_running_wall_beyond_reach_clamps_short():
    """Wall exists on the path but is farther than distance_m.

    The runner stops at the run limit (distance_m from start), not at the
    wall.  reachable is False (target is beyond the wall, regardless).
    """
    scene = _arena()
    # A_GROUND is (2,10,0); wall is at x=8 (6m away); target is at x=15.
    # With distance_m=4 the runner can only cover 4m — stopping at x=6, short
    # of the wall at x=8.  The wall is beyond the reach limit.
    out = movement_reach("running", A_GROUND, B_GROUND_ACROSS_WALL,
                         distance_m=4, scene=scene)
    assert out.reachable is False
    # Clamped to 4m from start (x=2) → landing at x≈6 (the wall is at x=8,
    # so we never hit it this phase).
    assert out.landing.x == pytest.approx(6.0, abs=1e-6)


def test_leap_wall_too_tall_blocks():
    """A wall whose top exceeds the vertical cap is not cleared by the leap.

    Arena wall: base z=0, height=8m → top z=8.  Leaping from z=0 with
    distance_m=6 → vertical_cap=3m.  Wall top (8m) - from_pos.z (0) = 8 > 3
    → wall_clears=False → reachable=False.
    """
    scene = _arena()
    # A_GROUND→ROOF_POINT_z6 crosses the wall at x=8.
    # With distance_m=6: vertical_cap=3 but wall needs 8m clearance.
    out = movement_reach("leaping", A_GROUND, ROOF_POINT_z6,
                         distance_m=6, scene=scene)
    assert out.reachable is False


def test_flight_ceiling_clamp():
    """Flight to a point above bounds.max_z is not reachable; landing is
    clamped to the ceiling (max_z=20 in the arena)."""
    scene = _arena()
    above_ceiling = Position(5, 10, 25)    # above bounds.max_z=20
    out = movement_reach("flight", A_GROUND, above_ceiling,
                         distance_m=50, scene=scene)
    assert out.reachable is False
    # The clamped landing must not exceed the scene ceiling.
    assert out.landing.z <= scene.bounds.max_z + 1e-6


def test_tunneling_different_elevation_not_reachable():
    """Tunneling to a point at a different z is not reachable (v1 same-elevation gate)."""
    scene = _arena()
    # ROOF_POINT_z6 is at z=6; A_GROUND is at z=0 — different elevations.
    out = movement_reach("tunneling", A_GROUND, ROOF_POINT_z6,
                         distance_m=30, scene=scene)
    assert out.reachable is False


def test_movement_reach_combatant_id_threads_to_fall():
    """combatant_id is passed through to FallingResult.combatant_id."""
    scene = _arena()
    # Run on the rooftop and step off — this triggers a fall.
    start = Position(12, 10, 6)
    off_edge = Position(8.5, 10, 6)
    out = movement_reach("running", start, off_edge, distance_m=12,
                         scene=scene, combatant_id="hero_1")
    assert out.fall is not None
    assert out.fall.combatant_id == "hero_1"


# ── walkable wall-top strip: standing on it must not trap movement ──────
#
# URBAN_ROOFTOP's stone wall, verbatim (supported-vantages spec §1),
# widened with walkable_width_m so its top is a standable strip. A path
# that traverses the strip (not exactly collinear with the wall segment)
# still crosses the wall's own xy line, so _first_blocking_wall_xy must not
# treat exactly-at-the-top (target_z == wall_top_z) as blocked, or a
# character standing on the strip could never move along it.

def _rooftop_walkable_wall_scene() -> Scene:
    return Scene(
        id="s", name="urban_rooftop",
        bounds=SceneBounds(-25.0, -25.0, -5.0, 25.0, 25.0, 15.0),
        surfaces=[
            Surface("g", "ground",
                    [(-25.0, -25.0), (25.0, -25.0), (25.0, 25.0), (-25.0, 25.0)],
                    0.0, "ground"),
        ],
        walls=[
            Wall(id="stone", name="stone_wall",
                 segment=(Position(-16.0, -5.0, 0.0), Position(-2.0, -5.0, 0.0)),
                 height_m=8.0, walkable_width_m=1.0),
        ],
        hazards=[], ambient=AmbientConditions(),
    )


def test_running_along_a_walkable_wall_top_is_not_blocked_by_its_own_wall():
    scene = _rooftop_walkable_wall_scene()
    out = movement_reach(
        "running", Position(-9.0, -4.8, 8.0), Position(-4.0, -5.2, 8.0),
        distance_m=10.0, scene=scene,
    )
    assert out.reachable is True


def test_knockback_below_the_wall_top_is_still_stopped_by_it():
    """Regression pin for the shared wall_height_blocks: an elevation
    strictly below the wall top must still be blocked."""
    from kirby_combat.scene.geometry import wall_height_blocks
    scene = _rooftop_walkable_wall_scene()
    wall = scene.walls[0]
    assert wall_height_blocks(7.9, wall) is True
    assert wall_height_blocks(8.0, wall) is False


def _climb_scene(diff=2):
    from kirby_combat.scene.scene import (
        AmbientConditions, Position, Scene, SceneBounds, Surface, Wall,
    )
    wall = Wall(
        id="w", name="stone wall",
        segment=(Position(-16.0, -5.0, 0.0), Position(-2.0, -5.0, 0.0)),
        height_m=8.0, walkable_width_m=1.0, climb_difficulty=diff,
    )
    ground = Surface("g", "ground",
                     [(-25.0, -25.0), (25.0, -25.0), (25.0, 25.0), (-25.0, 25.0)],
                     0.0, "ground")
    return Scene("s", "t", SceneBounds(-25.0, -25.0, -5.0, 25.0, 25.0, 15.0),
                 [ground], [wall], [], AmbientConditions())


def test_climb_two_metres_up_a_climbable_face():
    from kirby_combat.scene.scene import Position
    from kirby_combat.scene.movement_legality import movement_reach
    sc = _climb_scene()
    out = movement_reach("climbing", Position(-9.0, -5.0, 0.0),
                         Position(-9.0, -5.0, 2.0), 2.0, sc)
    assert out.reachable is True
    assert out.landing.z == 2.0
    assert out.fall is None, (
        "a climber mid-face must NOT fall from geometry — the climbing status "
        "governs that, and falling here would drop everyone on metre one"
    )


def test_climb_to_the_top_is_legal():
    """The top is where the walkable strip is; reaching it is the point."""
    from kirby_combat.scene.scene import Position
    from kirby_combat.scene.movement_legality import movement_reach
    sc = _climb_scene()
    out = movement_reach("climbing", Position(-9.0, -5.0, 6.0),
                         Position(-9.0, -5.0, 8.0), 2.0, sc)
    assert out.reachable is True


def test_climb_refused_on_an_unclimbable_face():
    from kirby_combat.scene.scene import Position
    from kirby_combat.scene.movement_legality import movement_reach
    sc = _climb_scene(diff=None)
    out = movement_reach("climbing", Position(-9.0, -5.0, 0.0),
                         Position(-9.0, -5.0, 2.0), 2.0, sc)
    assert out.reachable is False


def test_climb_refused_away_from_any_face():
    from kirby_combat.scene.scene import Position
    from kirby_combat.scene.movement_legality import movement_reach
    sc = _climb_scene()
    out = movement_reach("climbing", Position(5.0, 5.0, 0.0),
                         Position(5.0, 5.0, 2.0), 2.0, sc)
    assert out.reachable is False


def test_climb_refused_beyond_the_rate():
    from kirby_combat.scene.scene import Position
    from kirby_combat.scene.movement_legality import movement_reach
    sc = _climb_scene()
    out = movement_reach("climbing", Position(-9.0, -5.0, 0.0),
                         Position(-9.0, -5.0, 6.0), 2.0, sc)
    assert out.reachable is False


def test_climb_refused_above_the_wall_top():
    from kirby_combat.scene.scene import Position
    from kirby_combat.scene.movement_legality import movement_reach
    sc = _climb_scene()
    out = movement_reach("climbing", Position(-9.0, -5.0, 8.0),
                         Position(-9.0, -5.0, 10.0), 2.0, sc)
    assert out.reachable is False


# ── CRITICAL 1: a lateral move through the wall's own plane is not a climb ──
# (whole-branch review, 2026-07-29). _climbing must behave like every other
# grounded mode and refuse to walk a body through a climbable wall.

def test_climb_refused_straight_through_the_wall_at_ground_level():
    """(-9,-6,0) -> (-9,-4,0): a 2m lateral move straight across the wall's
    own y=-5 line, both endpoints incidentally within CLIMB_FACE_REACH_M.
    This is not climbing along a face — it's walking through stone."""
    from kirby_combat.scene.scene import Position
    from kirby_combat.scene.movement_legality import movement_reach
    sc = _climb_scene()
    out = movement_reach("climbing", Position(-9.0, -6.0, 0.0),
                         Position(-9.0, -4.0, 0.0), 2.0, sc)
    assert out.reachable is False, (
        "climbing must not be a 2m hole through a climbable wall"
    )


def test_climb_refused_straight_through_the_wall_face_to_face_at_height():
    """(-9,-5.6,4) -> (-9,-4.4,4): same defect, mid-face height."""
    from kirby_combat.scene.scene import Position
    from kirby_combat.scene.movement_legality import movement_reach
    sc = _climb_scene()
    out = movement_reach("climbing", Position(-9.0, -5.6, 4.0),
                         Position(-9.0, -4.4, 4.0), 2.0, sc)
    assert out.reachable is False


def test_running_still_refused_through_the_same_wall_for_comparison():
    """Sanity: running was never broken; pins the comparison the finding
    draws between climbing and every other grounded mode."""
    from kirby_combat.scene.scene import Position
    from kirby_combat.scene.movement_legality import movement_reach
    sc = _climb_scene()
    out = movement_reach("running", Position(-9.0, -6.0, 0.0),
                         Position(-9.0, -4.0, 0.0), 12.0, sc)
    assert out.reachable is False


def test_climb_still_legal_starting_on_the_face():
    """Control: a real climb (from_pos also on the face) must still work
    after the fix — this must not become a regression."""
    from kirby_combat.scene.scene import Position
    from kirby_combat.scene.movement_legality import movement_reach
    sc = _climb_scene()
    out = movement_reach("climbing", Position(-9.0, -5.0, 2.0),
                         Position(-9.0, -5.0, 4.0), 2.0, sc)
    assert out.reachable is True


def test_climb_refused_when_from_pos_is_not_on_any_face():
    """A destination that happens to sit on the face is not enough — the
    mover must already be on the face too (finding CRITICAL 1)."""
    from kirby_combat.scene.scene import Position
    from kirby_combat.scene.movement_legality import movement_reach
    sc = _climb_scene()
    out = movement_reach("climbing", Position(-9.0, -10.0, 0.0),
                         Position(-9.0, -5.0, 0.0), 6.0, sc)
    assert out.reachable is False


# ---- NOTELEPORT barriers (6E1 p173): teleport may not pass them ----

def _arena_with_noteleport_wall(levels: int = 1) -> Scene:
    from kirby_combat.scene.construct import Construct
    scene = _arena()
    scene.constructs = [Construct(
        obj_id="ntw", kind="force_wall",
        segment=(Position(8, 0, 0), Position(8, 20, 0)), height_m=8.0,
        blocks_los=True, blocks_movement=True, permeability="impermeable",
        no_teleport_levels=levels,
    )]
    return scene


def test_teleport_normally_ignores_walls():
    out = movement_reach("teleportation", A_GROUND, B_GROUND_ACROSS_WALL, 20.0, _arena())
    assert out.reachable is True


def test_teleport_blocked_crossing_noteleport_barrier():
    scene = _arena_with_noteleport_wall(1)
    out = movement_reach("teleportation", A_GROUND, B_GROUND_ACROSS_WALL, 20.0, scene)
    assert out.reachable is False and out.landing == A_GROUND


def test_teleport_armor_piercing_cancels_noteleport():
    scene = _arena_with_noteleport_wall(1)
    out = movement_reach("teleportation", A_GROUND, B_GROUND_ACROSS_WALL, 20.0, scene,
                         teleport_ap_levels=1)
    assert out.reachable is True
    # but two levels of NOTELEPORT outbid one AP (6E1 p173: levels stack)
    scene2 = _arena_with_noteleport_wall(2)
    out2 = movement_reach("teleportation", A_GROUND, B_GROUND_ACROSS_WALL, 20.0, scene2,
                          teleport_ap_levels=1)
    assert out2.reachable is False


def test_teleport_not_crossing_barrier_unaffected():
    scene = _arena_with_noteleport_wall(3)
    # short hop on the near side of the wall — path never crosses it
    out = movement_reach("teleportation", A_GROUND, Position(5, 10, 0), 20.0, scene)
    assert out.reachable is True
