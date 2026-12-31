"""A flier who is Stunned or out does not stay up.

6E2 p.106: a Stunned man stops where he is, and one who was flying begins to
fall. Only Knockback, a throw and a missed climb ever dropped anybody, so a
flier knocked out at 20m hung there for the rest of the fight.

RULINGS, labelled
* The whole fall is taken at once, as every other fall here is
  (`impact.fall`), and not Segment by Segment.
* A man held by somebody who is still conscious does not fall: his holder has
  him. A man on a wall is `climbing_state`'s, and one past the edge of the map,
  where nothing is drawn to land on, is `off_board`'s.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession


def _held_up(session, combatant_id: str) -> bool:
    from kirby_combat.actions.grab import Grab
    from kirby_combat.enumeration import is_down

    holder = Grab.is_grabbed(session, combatant_id)[1]
    return holder in session.combatants and not is_down(session.combatants[holder])


def drop_the_helpless(session: "CombatSession", *, template, roller) -> "CombatSession":
    """Everybody in the air who is Stunned or down falls, once."""
    from kirby_combat.climbing_state import on_the_wall
    from kirby_combat.enumeration import is_down
    from kirby_combat.impact import fall, is_airborne
    from kirby_combat.actions.movement.knockback_movement import _beyond
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import ActionResolved, make_author_engine
    from kirby_combat.statuses import FELL, STUNNED, statuses_for
    from kirby_world.falling import resolve_fall
    from kirby_world.occupancy import position_of

    scene = session.scene
    if scene is None or scene.ambient.gravity_scale <= 0.0:
        return session
    for combatant_id in list(session.combatants):
        if not is_airborne(session, combatant_id):
            continue
        if not (is_down(session.combatants[combatant_id])
                or STUNNED in statuses_for(session, combatant_id)):
            continue
        if (_beyond(scene.bounds, position_of(session.scene, combatant_id))
                or _held_up(session, combatant_id)
                or on_the_wall(session, combatant_id) is not None):
            continue
        here = position_of(session.scene, combatant_id)
        landing = resolve_fall(combatant_id=combatant_id, from_pos=here, scene=scene,
                               gravity_scale=scene.ambient.gravity_scale)
        if landing.fall_distance_m <= 0.0:
            continue        # on the bottom of a map with no ground drawn
        session, landed = fall(session, combatant_id, here, roller=roller,
                               template=template, caused_by=None, landing=landing)
        session = apply_event(session, ActionResolved(
            id=str(uuid.uuid4()), session_id=session.id,
            sequence=len(session.event_log) + 1,
            timestamp=datetime.now(timezone.utc), author=make_author_engine(),
            declaration_event_id="",
            result_payload={
                "kind": "fell_from_the_air", "target_id": combatant_id,
                "fall": landed, FELL: [combatant_id],
                "stun_dealt": landed["stun_dealt"], "body_dealt": landed["body_dealt"],
                "status_changes": ["Stunned"] if landed["stunned"] else [],
            },
        ))
    return session
