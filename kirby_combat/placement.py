"""Committing a move — the step that writes a landing back to the Scene.

THE GAP THIS CLOSES. The engine could decide a move completely and then
forget it. `kirby_world.movement_legality.movement_reach` is a full pure
resolver: it takes a mode, a start, a destination and a movement capacity,
and returns where the mover actually ends up, clamped by walls, supporting
surfaces and reach, with any resulting fall. `move_toward` charges the END
(`endurance.pay_for_movement`) and emits the `MovementResolved`; the old
`MovementAction`, which did that with no destination, is deleted (0.26.0).

And nothing wrote the position down. Measured 2026-09-06:

* `MovementResolved` carries `from_pos` and `to_pos` fields, and
  `MovementAction.resolve` constructs one with **both hardcoded to None**.
* `scene.combatant_positions` is read all over the engine --- enumeration's
  range gate, line of sight, cover, Images placement --- and written
  NOWHERE outside a test fixture.

So a fight on a map was frozen: every combatant enumerated, attacked and
was attacked from the position they started in, forever. Nothing raised,
because a stationary fight is a perfectly valid fight.

WHY THIS IS ITS OWN MODULE. Deciding where someone can go is a rule and
lives in `movement_legality`. Recording that they went there is a rule too
--- the ledger of a fight includes where people are standing --- but it is a
different one, and putting it inside `movement_reach` would make a pure
"could I get there?" query mutate the world as a side effect.

AND IT NO LONGER WRITES (0.18.5). This module used to update
`scene.combatant_positions` in place and then emit a `MovementResolved`
that `apply_event` did nothing with --- mutate-then-log, the exact shape
Task A7 removed from the vitals. The consequence was the same: a session
rebuilt from its rows put every fighter at his starting placement for
ever, measured on a recorded fight as all fourteen checkpoints reporting
Wyatt at (3.1, 3.7) although he moved at sequence 7.

So `commit_move` now emits the row and the FOLD writes the Scene
(`session/apply.py::_fold_position`). One writer, and the live path and
the replayed path go through it in that same one place.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from kirby_world.movement_legality import MovementOutcome
from kirby_world.occupancy import blocked_by_furnishing, position_of  # noqa: F401  (re-exported)
from kirby_world.scene import Position

from kirby_combat.reach import movement_reach

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession


def commit_move(
    session: "CombatSession",
    combatant_id: str,
    outcome: MovementOutcome,
) -> "CombatSession":
    """Write an already-decided landing onto the Scene.

    Takes a ``MovementOutcome`` rather than a destination, so the decision
    and the recording stay separate: this function never judges whether a
    move was legal, and `movement_reach` never moves anybody.

    An unreachable outcome still lands the mover at ``outcome.landing`` ---
    which `movement_reach` sets to the furthest point actually reached (or
    to the start, for a refusal). A partial move is a real move.

    WRITES NOTHING ITSELF. It records the move; `apply_event` applies it.
    See this module's docstring for the defect that split them.
    """
    scene = session.scene
    if scene is None:
        return session
    positions = getattr(scene, "combatant_positions", None)
    if positions is None:
        return session
    # LEG BY LEG. A flight over a wall turns, and one row from end to end would
    # tell a replay he went through it (and a zone he flew over, that he did not).
    at = positions.get(combatant_id)
    for point in (*outcome.via, outcome.landing):
        session = _record_move(session, combatant_id, at, point, outcome)
        at = point
    return session


def _record_move(session, combatant_id, start, landing, outcome):
    """Put the move in the log, so a replay can draw it.

    `MovementResolved` is defined, exported, in the event union, handled by
    `apply_event` and round-trip tested --- and the LOOP had never emitted
    one. Two paths move people and only the other logged:
    `MovementAction.resolve` builds the event, while every loop resolver
    (`move_to_cover`, `disengage`, each `reposition`) came through here and
    said nothing.

    Measured on a recording of the O.K. Corral made for the Krackle
    replay: 22 actions, 8 of them movement, and ZERO MovementResolved.
    Watching it back, nobody moved --- the renderer had no way to know they
    had. `MovementAction.resolve`'s own comment already points here: "A
    caller that has a destination goes through `scene/placement.py`, which
    decides the landing and writes it onto the Scene."

    A ZERO-LENGTH MOVE IS NOT A MOVE. `movement_reach` lands a refusal back
    at the start, and a log full of those is noise a replay would animate
    as a twitch. FACING COUNTS as part of that comparison: a man who
    turns on the spot has moved, as far as anything drawing him is
    concerned.
    """
    import uuid
    from datetime import datetime, timezone

    if start is not None and (start.x, start.y, start.z, start.facing) == (
            landing.x, landing.y, landing.z, landing.facing):
        return session

    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import (
        MovementResolved, make_author_combatant,
    )

    return apply_event(session, MovementResolved(
        id=str(uuid.uuid4()),
        session_id=session.id,
        sequence=len(session.event_log) + 1,
        timestamp=datetime.now(timezone.utc),
        author=make_author_combatant(combatant_id),
        combatant_id=combatant_id,
        from_pos=({"x": start.x, "y": start.y, "z": start.z,
                   "facing": start.facing}
                  if start is not None else None),
        to_pos={"x": landing.x, "y": landing.y, "z": landing.z,
                "facing": landing.facing},
        velocity_mps=float(getattr(outcome, "distance_m", 0.0) or 0.0),
        move_type=getattr(outcome, "mode", None) or "move",
    ))


#: RULING (Peter, 2026-10-31): no move ends within this of another
#: combatant. 6E2 p.54: Reach is "1 meter around himself", and HTH is
#: between characters within Reach of each other --- men in contact,
#: grappling included, stand up to a metre apart, not on one point. 6E2
#: p.29's Teleport safety system puts a man in the nearest space to the target
#: point he fits into; a move here does the same, without the
#: damage, because he sees where he is going. See
#: tests/loop/test_no_two_men_in_one_place.py.
PERSONAL_SPACE_M = 1.0

#: How finely a crowded landing is walked back along the path.
_STEP_M = 0.05


def _crowded(session, combatant_id: str, point: Position) -> bool:
    from kirby_world.geometry import distance_3d

    for other, pos in (session.scene.combatant_positions or {}).items():
        if other != combatant_id and pos is not None and \
                distance_3d(point, pos) < PERSONAL_SPACE_M - 1e-9:
            return True
    return False


def _short_of_the_crowd(session, combatant_id: str, start: Position,
                        landing: Position) -> Position:
    """The point nearest ``landing`` on the start->landing line that no
    other combatant stands within `PERSONAL_SPACE_M` of; ``start`` if
    there is none (he does not move into anybody)."""
    import math

    if not _crowded(session, combatant_id, landing):
        return landing
    dx, dy, dz = landing.x - start.x, landing.y - start.y, landing.z - start.z
    length = math.sqrt(dx * dx + dy * dy + dz * dz)
    steps = int(length / _STEP_M)
    for i in range(1, steps + 1):
        f = 1.0 - i * _STEP_M / length
        p = Position(start.x + dx * f, start.y + dy * f, start.z + dz * f,
                     getattr(landing, "facing", 0.0))
        if not _crowded(session, combatant_id, p):
            return _exactly_at_space(session, combatant_id, start, p, landing)
    return start


def _exactly_at_space(session, combatant_id, start, free, crowded):
    """Bisect between a free and a crowded point on the path, so the man
    stops at the space's edge rather than a step short of it."""
    lo, hi = free, crowded
    for _ in range(40):
        mid = Position((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, (lo.z + hi.z) / 2,
                       getattr(crowded, "facing", 0.0))
        if _crowded(session, combatant_id, mid):
            hi = mid
        else:
            lo = mid
    return lo


def landing_of(
    session: "CombatSession",
    combatant_id: str,
    destination: Position,
    *,
    mode: str,
    distance_m: float,
) -> MovementOutcome | None:
    """Where a move toward ``destination`` would leave him, written nowhere.

    The deciding half of `move_toward`, so a reader asking where a move ends
    (`squads.order_fit`) gets the answer the move itself will act on. None
    when the question cannot be asked: no Scene, or he is not on it.
    """
    scene = session.scene
    start = position_of(scene, combatant_id)
    if scene is None or start is None:
        return None

    outcome = movement_reach(
        mode=mode, from_pos=start, to_pos=destination,
        distance_m=distance_m, scene=scene,
        combatant_id=combatant_id, session=session,
    )
    # NOT ONTO ANYBODY (`PERSONAL_SPACE_M`). A landing inside another
    # man's space is moved back along the path to its edge, and the move
    # is asked again to there, so walls, ground and falls are judged for
    # where he really stops.
    last_turn = outcome.via[-1] if outcome.via else start
    clear = _short_of_the_crowd(session, combatant_id, last_turn, outcome.landing)
    if clear is not outcome.landing:
        outcome = movement_reach(
            mode=mode, from_pos=start, to_pos=clear,
            distance_m=distance_m, scene=scene,
            combatant_id=combatant_id, session=session,
        )
    return outcome


def move_toward(
    session: "CombatSession",
    combatant_id: str,
    destination: Position,
    *,
    mode: str,
    distance_m: float,
    template, roller,
) -> tuple["CombatSession", MovementOutcome | None]:
    """Decide a move, commit it, and charge for it, in that order.

    The convenience the loop's resolvers want: ask `landing_of` where the
    mover ends up, then write it down. Returns ``(session, None)`` when
    the question cannot be asked at all --- no Scene, or the mover is not on
    it --- rather than inventing a start point.

    AND HE PAYS FOR IT (6E1 p.156). Every move a fighter chooses comes
    through here, and none of them cost END: the engine charged a Push's
    extra and nothing else. The metres the move used, to the landing
    `movement_reach` gave (double for a climb in Flight, 6E2 p.25; a fall
    after it is gravity's, not his), are
    charged at his mode's share of a full move, where ``template`` counts
    END (`endurance.pay_for_movement`).
    """
    outcome = landing_of(session, combatant_id, destination,
                         mode=mode, distance_m=distance_m)
    if outcome is None:
        return session, None
    from kirby_combat.endurance import pay_for_movement

    session = commit_move(session, combatant_id, outcome)
    session = pay_for_movement(
        session, combatant_id, mode=mode,
        used_m=outcome.metres_used, template=template, roller=roller
    )
    return session, outcome
