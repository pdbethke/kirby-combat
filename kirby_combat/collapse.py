"""When a structure comes down on somebody.

PeterB, after a thrown wagon flattened Fly's Studio and hurt nobody:
"add the damage when the house collapses on ike".

THE DICE ARE THE BOOK'S. 6E2 p.142: "A character who falls 20m or less
takes 1d6 damage per full 2m fallen", physical Normal Damage. A building
landing on a man is that same fall with the roles swapped --- the mass
comes down the structure's height --- so Fly's Studio at 5m is 2d6 and the
Harwood House at 6m is 3d6.

WHO IT LANDS ON IS OURS. The book covers a character falling, not a
building landing, and says nothing about the footprint of a collapse. A
JUDGEMENT: anyone within two metres of the wall's line when it comes
down, which is roughly the ground a falling structure occupies. Stated as
a number so it can be argued with.

Damage goes through the ordinary attack pipeline, so defenses apply. A
brick standing in the rubble of a shack he has just knocked over shrugs
it off, and should.
"""
from __future__ import annotations

from enum import Enum
from typing import Any

#: 6E2 p.142. One die per FULL 2m --- a five-metre building is two dice,
#: not two and a half.
METRES_PER_DIE = 2.0

#: How far from the line of the wall the rubble reaches. A JUDGEMENT; the
#: book has no opinion about the footprint of a collapse.
COLLAPSE_RADIUS_M = 2.0

#: What a wall with a hole in it still covers. 6E2 p.45's Behind Cover
#: Modifiers price cover level 3 (75% covered) at -4 OCV --- "full cover
#: except head/torso", which is what a man seen through a hole in a wall
#: is. PeterB asked for "a substantial ocv penalty due to the size of the
#: hole"; this takes it from the book's table rather than inventing one.
BREACHED_COVER_LEVEL = 3


def is_structure(construct: Any) -> bool:
    """Whether this is a BUILDING rather than one face of one.

    A footprint is the difference. `polygon_xy` is what lets
    `constructs_containing` tell a man sheltering INSIDE Fly's from a man
    leaning on its outside wall, and a thing you can be inside is a
    structure. A bare segment --- a wall face, a stack of barrels --- is
    not.
    """
    return bool(getattr(construct, "polygon_xy", None))


def _breach(session: Any, wall_id: str):
    """Put a hole in a wall and leave the building standing.

    6E2 p.172's own worked example is the authority for what a wall's
    BODY buys: Chiron chops a 5 PD, 6 BODY wall, takes 5 through, and it
    is "damaged but still standing --- another good blow will cut THROUGH
    it easily". Cutting through a wall is a HOLE. The book is describing a
    breach and never a demolition, and the Objects Table agrees about the
    scale --- a Wooden wall is BODY 3, a Brick wall BODY 3 (6E2 p.173).

    So a holed wall STAYS ON THE BOARD. It stops blocking line of sight,
    which is the genre tactic PeterB named --- shoot a hole, shoot the man
    through it --- and it goes on blocking movement, because a bullet hole
    is not a doorway.
    """
    from dataclasses import replace

    scene = getattr(session, "scene", None)
    if scene is None:
        return session
    walls = list(getattr(scene, "walls", None) or [])
    for i, existing in enumerate(walls):
        if existing.id != wall_id:
            continue
        walls[i] = replace(
            existing, blocks_los=False, blocks_movement=True,
            cover_level=min(existing.cover_level, BREACHED_COVER_LEVEL),
        )
        return replace(session, scene=replace(scene, walls=walls))
    return session


def collapse_damage_dice(height_m: float) -> int:
    """Dice of Normal Damage a structure of this height does as it falls."""
    return int(max(0.0, float(height_m or 0.0)) // METRES_PER_DIE)


def _distance_to_segment(point, a, b) -> float:
    """Metres from a point to a wall's line, in the plane."""
    px, py = point.x, point.y
    ax, ay, bx, by = a.x, a.y, b.x, b.y
    dx, dy = bx - ax, by - ay
    span = dx * dx + dy * dy
    if span <= 1e-9:
        return ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / span))
    nx, ny = ax + t * dx, ay + t * dy
    return ((px - nx) ** 2 + (py - ny) ** 2) ** 0.5


def caught_under(session: Any, construct: Any) -> list[str]:
    """Ids of everyone standing where this structure is about to land.

    TWO QUESTIONS, BOTH TRUE, and until interiors existed this could only
    ask the second.

    INSIDE. A man sheltering in the middle of Fly's Studio is under the
    roof, however far he is from any wall of it. `constructs_containing`
    has always been able to answer that --- polygon plus elevation range,
    the same machinery hazard zones use --- and no BUILDING was ever a
    volume for it to answer about.

    BESIDE. A man leaning on the outside is caught by the edge of the
    collapse. That is what this did, and it stays.

    A construct with no footprint --- every scene authored before
    interiors --- has no inside, so proximity answers alone and nothing
    that worked before changes.
    """
    scene = getattr(session, "scene", None)
    if scene is None:
        return []
    positions = (getattr(scene, "combatant_positions", None) or {})

    out: list[str] = []
    segment = getattr(construct, "segment", None)
    for cid, pos in positions.items():
        if _inside(pos, construct):
            out.append(cid)
        elif segment is not None:
            a, b = segment
            if _distance_to_segment(pos, a, b) <= COLLAPSE_RADIUS_M:
                out.append(cid)
    return out


def _inside(pos: Any, construct: Any) -> bool:
    """Is this position within the structure's footprint?

    Delegated to `constructs_containing` rather than re-deriving the
    point-in-polygon test: there must be ONE answer to "is he in there",
    and hazard zones have been asking it correctly for a long time.
    """
    if getattr(construct, "polygon_xy", None) is None:
        return False
    from kirby_world.construct import constructs_containing

    return bool(constructs_containing(pos, [construct]))


def bring_it_down(session: Any, construct: Any, *, roller, template,
                  caused_by: str | None):
    """What happens when something's BODY runs out.

    THREE THINGS, AND THIS USED TO KNOW ONE. Every destroyed construct
    came here, left the board, and dropped its full height in dice on
    everyone nearby --- so a wall face and a building were the same
    object, and putting a hole through the west wall of the Harwood House
    levelled the Harwood House. Four pistol shots. PeterB: "you cannot
    actually shoot down an entire saloon."

        a barrel      SMASHES  --- gone, nothing falls on anybody
        a wall face   BREACHES --- a hole; see `_breach`
        a building    COLLAPSES --- below, unchanged

    A face is one that names the structure it belongs to (`Wall.part_of`),
    because nothing else in the data could tell a boarding-house wall from
    a stack of whiskey barrels.

    Drop a destroyed structure on whoever is standing under it.

    Returns ``(session, [{"combatant_id", "stun", "body"}, ...])`` --- the
    caller records it, because a collapse is part of the action that
    caused it and not an event of its own.

    NO ROLL TO HIT. A building does not miss. Defenses still apply, which
    is the half that matters: a brick standing in the rubble of a shack he
    has just knocked over shrugs it off.
    """
    from kirby_combat.actions.recording import _apply_damage
    from kirby_combat.models import AttackPower, DiceValues
    from kirby_combat.resolution.damage import compute_damage, stun_for_body_taken

    # A FACE OF A BUILDING IS NOT THE BUILDING.
    if getattr(construct, "part_of", None) and not is_structure(construct):
        return _record_down(session, construct, Outcome.BREACHED, caused_by), []

    dice = collapse_damage_dice(getattr(construct, "height_m", 0.0))
    if dice <= 0:
        # DESTROYED IS DESTROYED, even when it is too low to hurt anybody.
        # This returned here BEFORE taking the thing off the board, so a
        # smashed stack of whiskey barrels (1.2m, no dice) stayed in the
        # scene and went on granting cover and turning movement back for
        # the rest of the fight -- the same defect `_off_the_board` was
        # written to fix, surviving in the one branch that skipped it.
        return _record_down(session, construct, Outcome.SMASHED, caused_by), []

    rubble = AttackPower(
        xmlid="COLLAPSE", name="falling structure", damage_dice=dice,
        half_die=False, plus_one=False, damage_type="normal",
        defense_type="pd", range_m=0.0, uses_str=False, str_min=0,
        armor_piercing=0, penetrating=0, increased_stun_mult=0,
        source_id=f"collapse:{getattr(construct, 'obj_id', '?')}", reduced_penetration=False, reduced_by_range=False, weapon_reach_m=0.0, is_ranged=False, line_of_sight=False,
    )
    caught = []
    for cid in caught_under(session, construct):
        victim = session.combatants.get(cid)
        if victim is None:
            continue
        dmg = compute_damage(rubble, DiceValues(damage=roller.roll_dice(dice, 6)),
                             template)
        stats = victim.combat_stats()
        # Normal Damage against ordinary PD. Resistant defenses count too ---
        # they are defenses, and 6E2 p.105 has them stopping Normal Damage
        # as well as Killing.
        defense = int(getattr(stats, "pd", 0) or 0)
        stun = max(0, int(dmg.stun) - defense)
        body = max(0, int(dmg.body) - defense)
        stun = stun_for_body_taken(stun, body)    # 6E2 p.105
        if stun or body:
            session = _apply_damage(session, cid, stun=stun, body=body,
                                    caused_by=caused_by)
        caught.append({"combatant_id": cid, "stun": stun, "body": body})

    # AND IT STOPS BEING IN THE WAY. `constructs_in` drops rubble from the
    # things you can hit, but `cover.py`, `perception.py` and
    # `movement_legality.py` all read `scene.walls` directly and nothing
    # hydrates that --- so a flattened house went on granting cover,
    # blocking line of sight and turning men's movement back. It came down
    # on three men in the O.K. Corral and they were still hiding behind
    # it.
    #
    # Taking it off the board is part of bringing it down, which is why
    # this lives here rather than in either caller.
    return _record_down(session, construct, Outcome.COLLAPSED, caused_by), caught


class Outcome(str, Enum):
    """What bringing a thing down did to the board (`bring_it_down`)."""

    #: Gone, and nothing fell on anybody (a barrel; anything too low to hurt).
    SMASHED = "smashed"
    #: A hole in a wall face: stops blocking sight, still blocks movement.
    BREACHED = "breached"
    #: A structure came down, on whoever was under it, and is gone.
    COLLAPSED = "collapsed"


def _record_down(session: Any, construct: Any, outcome: Outcome,
                 caused_by: str | None):
    """Put ``StructureBroughtDown`` on the log; `apply_event` changes the
    board (`fold_brought_down`). The board used to be changed here, in
    place, with no row a replay could fold: smashed crates stood back up
    in every replay (found by the parity sweep, 2026-11-24)."""
    import uuid
    from datetime import UTC, datetime

    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import (
        StructureBroughtDown, make_author_combatant, make_author_engine,
    )

    obj_id = (getattr(construct, "obj_id", None)
              or getattr(construct, "id", None))
    if getattr(session, "scene", None) is None or obj_id is None:
        return session
    return apply_event(session, StructureBroughtDown(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=datetime.now(UTC),
        author=(make_author_combatant(caused_by) if caused_by
                else make_author_engine()),
        construct_id=obj_id, outcome=Outcome(outcome).value,
    ))


def fold_brought_down(session: Any, event: Any):
    """`apply_event`'s fold for ``StructureBroughtDown``: the board after."""
    if Outcome(event.outcome) is Outcome.BREACHED:
        return _breach(session, event.construct_id)
    return _off_the_board(session, event.construct_id)


def _off_the_board(session: Any, obj_id: str):
    """Remove a collapsed structure from the scene it was part of.

    By id: `_record_down` reads EITHER NAME off what it was handed
    (resolvers hand the projected `Construct`, ``obj_id``; a caller holding
    the authored `Wall` has ``id``), because reading only one of them once
    silently left the other on the board."""
    from dataclasses import replace

    scene = getattr(session, "scene", None)
    if scene is None:
        return session
    # A FURNISHING IS ITS FOOTPRINT AND ITS FACES. `constructs_in` lists a
    # wagon under its own id, but what blocks movement and gives cover is
    # its projected edges (`Furnishing.as_walls`, ``part_of`` the wagon),
    # and the Scene re-projects any furnishing still listed. Removing only
    # the id left a smashed wagon standing for the rest of the fight.
    furnishings = [f for f in (getattr(scene, "furnishings", None) or [])
                   if f.id != obj_id]
    gone_furnishing = len(furnishings) != len(getattr(scene, "furnishings", None) or [])
    walls = [w for w in (getattr(scene, "walls", None) or []) if w.id != obj_id
             and not (gone_furnishing and getattr(w, "part_of", None) == obj_id)]
    constructs = [c for c in (getattr(scene, "constructs", None) or [])
                  if getattr(c, "obj_id", None) != obj_id]
    if (len(walls) == len(getattr(scene, "walls", None) or [])
            and len(constructs) == len(getattr(scene, "constructs", None) or [])
            and not gone_furnishing):
        return session
    return replace(session, scene=replace(scene, walls=walls, constructs=constructs,
                                          furnishings=furnishings))
