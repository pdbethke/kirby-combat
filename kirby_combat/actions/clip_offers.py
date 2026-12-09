"""Taking, handing, picking up and unloading clips: how ammunition travels
between men and the floor (realistic ammunition, spec "The four moves";
Peter's rulings 5-7, 2026-12-08).

THE MOVES. Only in a fight with clips issued (`ammunition.clips_issued`):

* ``take_clips`` --- every clip carried by a man within reach who is DEAD or
  KNOCKED_OUT (`statuses`) goes to the taker (ruling 5).
* ``hand_clip`` --- one clip he carries goes to an ally (same side) within
  reach who is up and has a hand free to take it (ruling 6).
* ``pick_up_clip`` --- a clip on the ground, within reach or a Half Move then
  reach, exactly as ``pick_up_weapon`` (`martial_offers.ground_reach`,
  `loop.resolvers.reach_the_spot`). Offered by `enumeration`, which holds no
  session, off `weapons.WeaponsInPlay.ground_clips`.
* ``unload`` --- the clip loaded in a gun in his hand, on the ground within
  reach, or in a downed man's hand or holster within reach, comes out and
  he carries it (ruling 7). The gun is then empty (`ammunition.loaded_clip`
  None) until a reload puts a clip in it.

TIME. Each is a Half Phase (`action_time.KIND_TIMES`). Picking up is 6E2
p.60's (a Half Phase to pick up a Disarmed weapon). The other three are a
Call for Peter to check: handling an object, read as picking one up;
receiving a handed clip costs the receiver nothing.

HANDS. Each needs one free hand (`grips.hand_to_take(free, 1)`), as a weapon
pickup does; a handed clip also needs one free on the man receiving it
(spec: "taking, receiving and picking up need one free hand"). CALL.

WHAT MAY MOVE. Any clip may be taken, handed or picked up whatever it fits
(spec, CALL: a man may carry rounds for a gun he hopes to find); each offer
says what it fits among HIS guns (`ammunition.fits`). CALL (mine, flagged in
review): a move that would carry no rounds --- a downed man whose clips are
all empty, an empty clip handed or picked up, an empty gun unloaded --- is
not offered; it changes nothing a fight can use, and an offer nobody should
take is noise on the menu.

REACH. Measured from where he stands, with no Half Move, except for the
pick-up (the spec table gives the Half Move to the pick-up alone). With no
map (no scene, or no position for him or the other) everything is in reach,
as for ``pick_up_weapon``.

ONE EVENT. Every move writes one `ClipsMoved` (who, the clips, where they
ended up as a place object, and the move); `ammunition.clips` folds it and
refuses, as it is applied, a row whose clips are not where its move says.

ALTERNATIVE CONSIDERED: four event kinds (``ClipsTaken``, ``ClipHanded``,
``ClipPickedUp``, ``ClipUnloaded``, the spec's first list). Rejected for one
row with the move named on it: the fold is one rule (clips go to ``to``),
the four differ only in where they may come from, and that is one table
(`ammunition._move`) rather than four branches.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from kirby_combat.ammunition import CLIP_MOVES, HAND_CLIP, hand_clip_id, hand_clip_parts, PICK_UP_CLIP, TAKE_CLIPS, UNLOAD
from kirby_combat.loop.registry import ResolvedAction, UnresolvableAction, _events_since, resolves

KINDS = frozenset(CLIP_MOVES)


# -- what is where, as he sees it ----------------------------------------------

def _downed(session, combatant_id: str) -> bool:
    from kirby_combat.statuses import DEAD, KNOCKED_OUT, statuses_for

    return bool(statuses_for(session, combatant_id) & {DEAD, KNOCKED_OUT})


def _has_a_free_hand(session, combatant_id: str) -> bool:
    from kirby_combat.grips import free_hands, hand_to_take

    return hand_to_take(free_hands(session, combatant_id), 1) is not None


def _position(session, combatant_id: str):
    scene = session.scene
    if scene is None:
        return None
    return (scene.combatant_positions or {}).get(combatant_id)


def _in_reach(session, actor, spot) -> bool:
    """Is ``spot`` within his reach where he stands? With no map to measure
    (no spot, or no position for him) it is, as for ``pick_up_weapon``."""
    from kirby_combat import within_reach
    from kirby_combat.enumeration import _xyz_dist

    here = _position(session, actor.id)
    if spot is None or here is None:
        return True
    return within_reach(_xyz_dist(here, spot), float(actor.combat_stats().reach_m)).in_reach


def _name(session, combatant_id: str) -> str:
    """As every offer names a man (`enumeration._friendly`)."""
    from kirby_combat.enumeration import _friendly

    return _friendly(session.combatants[combatant_id])


def _rounds(clips: list) -> str:
    """"12 gauge, 2 and 2; .45 Colt, 6": calibre, then each clip's rounds."""
    by: dict[Any, list[int]] = {}
    for clip in clips:
        by.setdefault(clip.calibre, []).append(clip.rounds)
    return "; ".join(f"{c.name}, {' and '.join(map(str, r))}" for c, r in by.items())


def _fitting(guns, clips: list, whose: str) -> str:
    """What the clips fit among ``whose`` ``guns``: one phrase for one
    calibre, else one per calibre."""
    from kirby_combat.ammunition import fits

    calibres = list(dict.fromkeys(c.calibre for c in clips))
    if len(calibres) == 1:
        return fits(guns, calibres[0], whose)
    return "; ".join(f"the {c.name} {fits(guns, c, whose)}" for c in calibres)


# -- the offers -----------------------------------------------------------------

def clip_offers(session, actor: Any) -> list:
    """``take_clips``, ``hand_clip`` and ``unload`` for ``actor`` (the
    loop adds them to the menu beside `reload.reload_offers`; ``pick_up_clip``
    is `enumeration`'s, `pick_up_clip_offers`). Empty in a fight with no clips
    issued, or with both his hands full."""
    from kirby_combat.ammunition import clips_issued, guns_on

    if not clips_issued(session) or not _has_a_free_hand(session, actor.id):
        return []
    guns = guns_on(session, actor.id)
    return [*_take_offers(session, actor, guns), *_hand_offers(session, actor),
            *_unload_offers(session, actor, guns)]


def _take_offers(session, actor, guns) -> list:
    from kirby_combat.ammunition import Carried, clips
    from kirby_combat.enumeration import LegalAction

    held = clips(session)
    out: list = []
    for other in session.combatants:
        if other == actor.id or not _downed(session, other):
            continue
        his = [c for c, p in held.values() if p == Carried(other)]
        if not any(c.rounds for c in his):
            continue
        if not _in_reach(session, actor, _position(session, other)):
            continue
        n = len(his)
        out.append(LegalAction(
            action_id=f"{TAKE_CLIPS}:{other}", kind=TAKE_CLIPS, target_id=other,
            power_xmlid=None, power_name=None,
            summary=(f"Take {_name(session, other)}'s {n} clip{'s' if n != 1 else ''} "
                     f"({_rounds(his)}) --- {_fitting(guns, his, 'your')}; a Half Phase")))
    return out


def _hand_offers(session, actor) -> list:
    from kirby_combat.ammunition import Carried, clips, guns_on
    from kirby_combat.enumeration import LegalAction

    mine = [c for c, p in clips(session).values() if p == Carried(actor.id) and c.rounds]
    if not mine:
        return []
    out: list = []
    for other, man in session.combatants.items():
        if (other == actor.id or man.side != actor.side or _downed(session, other)
                or not _has_a_free_hand(session, other)
                or not _in_reach(session, actor, _position(session, other))):
            continue
        theirs = guns_on(session, other)
        for clip in mine:
            out.append(LegalAction(
                action_id=hand_clip_id(clip.clip_id, other), kind=HAND_CLIP,
                target_id=other, power_xmlid=None, power_name=None,
                summary=(f"Hand {_name(session, other)} a {clip.calibre.name} clip of "
                         f"{clip.rounds} rounds --- {_fitting(theirs, [clip], 'his')}; "
                         "a Half Phase")))
    return out


def _unload_offers(session, actor, guns) -> list:
    """Every gun he can take the load out of: in his hand (`reload._in_his_hand`),
    on the ground within reach, or in a downed man's hand or holster within
    reach (Review Focus 2: a holstered gun is still on him)."""
    from kirby_combat.ammunition import clip_guns, gun_name, loaded_clip
    from kirby_combat.enumeration import LegalAction
    from kirby_combat.reload import _in_his_hand
    from kirby_combat.weapons import InHand, OnGround, locations

    where = locations(session)
    out: list = []
    for owner, weapon in clip_guns(session):
        load = loaded_clip(session, owner, weapon)
        if load is None or not load.rounds:
            continue
        place = where.get((owner, weapon), InHand(owner))
        name = gun_name(session, owner, weapon)
        if _in_his_hand(session, actor.id, owner, weapon):
            whose = f"your {name}" if owner == actor.id else f"the {name} in your hand"
        elif isinstance(place, OnGround) and _in_reach(session, actor, place.position):
            whose = f"the {name} on the ground"
        elif (isinstance(place, InHand) and place.holder_id != actor.id
              and _downed(session, place.holder_id)
              and _in_reach(session, actor, _position(session, place.holder_id))):
            whose = f"{_name(session, place.holder_id)}'s {name}"
        else:
            continue
        out.append(LegalAction(
            action_id=f"{UNLOAD}:{owner}:{weapon}", kind=UNLOAD, target_id=None,
            power_xmlid=None, power_name=name,
            summary=(f"Take the load out of {whose}: a {load.calibre.name} clip of "
                     f"{load.rounds} rounds --- {_fitting(guns, [load], 'your')}; a Half Phase")))
    return out


def pick_up_clip_offers(actor, *, scene, weapons, reach_m: float, half_move_m: float) -> list:
    """One offer per clip on the ground (with rounds in it) he can reach
    this Phase, in reach or a Half Move then reach, exactly as
    ``pick_up_weapon`` (`martial_offers.ground_reach`; 6E2 p.60). Needs one
    free hand. Called by `enumeration` beside `martial_offers.pick_up_offers`,
    off `weapons.WeaponsInPlay` (enumeration holds no session)."""
    from kirby_combat.actions.martial_offers import ground_reach
    from kirby_combat.ammunition import fits
    from kirby_combat.enumeration import LegalAction
    from kirby_combat.grips import hand_to_take

    if weapons is None or not weapons.ground_clips:
        return []
    if hand_to_take(weapons.free_hands_of(actor.id), 1) is None:
        return []
    positions = (getattr(scene, "combatant_positions", None) or {}) if scene is not None else {}
    here = positions.get(actor.id)
    guns = weapons.clip_guns_on[actor.id]
    out: list = []
    for clip, spot in weapons.ground_clips:
        reached = ground_reach(actor, here=here, spot=spot, scene=scene,
                               reach_m=reach_m, half_move_m=half_move_m)
        if reached is None:
            continue
        out.append(LegalAction(
            action_id=f"{PICK_UP_CLIP}:{clip.clip_id}", kind=PICK_UP_CLIP, target_id=None,
            power_xmlid=None, power_name=None, reposition_dest=reached.dest,
            summary=(f"{'Move to and pick' if reached.dest else 'Pick'} up a "
                     f"{clip.calibre.name} clip of {clip.rounds} rounds (6E2 p.60) --- "
                     f"{fits(guns, clip.calibre, 'your')}")))
    return out


# -- the resolvers ----------------------------------------------------------------

def _moved(session, actor, action, clip_ids: tuple[str, ...], to):
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import ClipsMoved, make_author_combatant

    return apply_event(session, ClipsMoved(
        id=str(uuid.uuid4()), session_id=session.id, sequence=len(session.event_log) + 1,
        timestamp=datetime.now(timezone.utc), author=make_author_combatant(actor.id),
        combatant_id=actor.id, clip_ids=clip_ids, to=to, move=action.kind))


def _result(start, after, action, clip_ids) -> ResolvedAction:
    return ResolvedAction(session=after, kind=action.kind, action_id=action.action_id,
                          result={"move": action.kind, "clip_ids": list(clip_ids)},
                          events=_events_since(start, after))


@resolves(TAKE_CLIPS, HAND_CLIP, UNLOAD)
def _resolve_clip_move(session, actor, action, *, template, roller) -> ResolvedAction:
    """Take, hand or unload: the offer must still be on his menu
    (`clip_offers`), then one `ClipsMoved`. Each a Half Phase
    (`action_time`; a call for Peter to check)."""
    from kirby_combat.ammunition import Carried, clips, loaded_clip

    if not any(o.action_id == action.action_id for o in clip_offers(session, actor)):
        raise UnresolvableAction(action.kind, action.action_id)
    _, rest = action.action_id.split(":", 1)
    if action.kind == TAKE_CLIPS:
        ids = tuple(cid for cid, (_, p) in clips(session).items() if p == Carried(rest))
        to = Carried(actor.id)
    elif action.kind == HAND_CLIP:
        clip_id, other = hand_clip_parts(action.action_id)
        ids, to = (clip_id,), Carried(other)
    else:
        owner, weapon = rest.split(":", 1)
        ids, to = (loaded_clip(session, owner, weapon).clip_id,), Carried(actor.id)
    return _result(session, _moved(session, actor, action, ids, to), action, ids)


@resolves(PICK_UP_CLIP)
def _resolve_pick_up_clip(session, actor, action, *, template, roller) -> ResolvedAction:
    """Pick a clip up off the ground (6E2 p.60: a Half Phase), after the
    Half Move the offer named, as ``pick_up_weapon`` (`resolvers.reach_the_spot`).
    The clip must still be on the ground and a hand free."""
    from kirby_combat.ammunition import Carried, ClipOnGround, clips
    from kirby_combat.loop.resolvers import reach_the_spot

    clip_id = action.action_id.split(":", 1)[1]
    entry = clips(session).get(clip_id)
    if entry is None or not isinstance(entry[1], ClipOnGround):
        raise UnresolvableAction(action.kind, action.action_id)
    if not _has_a_free_hand(session, actor.id):
        raise UnresolvableAction(action.kind, action.action_id)
    start = session
    session = reach_the_spot(session, actor, action, entry[1].position,
                             template=template, roller=roller)
    after = _moved(session, actor, action, (clip_id,), Carried(actor.id))
    return _result(start, after, action, (clip_id,))


__all__ = ["KINDS", "clip_offers", "pick_up_clip_offers"]
