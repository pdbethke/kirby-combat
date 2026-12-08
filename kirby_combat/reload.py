"""Change Clips: the reload a power bought with Clips allows (6E1 p.369).

THE RULES. 6E1 p.369: the Charges come in several smaller clips, and changing
clips takes a Full Phase unless a Fast Draw roll succeeds (6E1 p.76). 6E1 p.76:
with a weapon whose Charges have Clips, most firearms among them, a successful
Fast Draw roll also changes clips as a Half Phase Action.

A POWER WITH PLAIN CHARGES HAS ONE CLIP and no reload in the fight: the
Equipment Guide (p.57) says each gun has one clip of ammunition unless stated
otherwise, and Charges come back with the day, or with a box of
shells from the gun store (EG p.68), not between Phases.

The common case is a hero with Charges and Clips --- "2 clips of 12 Charges"
--- who until this ran his first clip dry and then had no attack at all.

NOT BUILT: Increased Reloading Time (6E1 p.369's table: 2 Full Phases, a
Turn, a Minute ...). That reload spans Phases during which he does nothing
else, which this loop cannot yet hold a man to, so such a power is
offered no reload rather than a wrong one.

The Fast Draw reload is rolled; a made roll takes a Half Phase and a missed
one the Full Phase (the clip is changed either way: "unless he succeeds"
names the time, not the reload). Its time is read off the row it writes
(`action_time.rolled_time`).

A REAL-OBJECT GUN LOADS A CHOSEN CLIP (realistic ammunition, spec rulings 7
and 8). In a fight with clips issued (`ammunition.clip_guns`) a real-object
gun in his hand is offered one reload PER clip he carries whose calibre is
the gun's (ruling 4), whatever clips it was bought with: Every arsenal gun
and most HD guns are bought as ONE clip, and a man who picks rounds off a
dead enemy must be able to load them (ruling 7). Loading puts in at most
what the gun holds; the rest stays a carried clip (ruling 8), and the load
taken out stays with him with its rounds (`ammunition._load`). The time is
the same: a Full Phase, a Half on a made Fast Draw roll (6E1 p.369, p.76).
Every other power is offered the reload above, unchanged.

ALTERNATIVE CONSIDERED: one offer per gun that loads the fullest fitting
clip. Rejected: which clip goes in is the chooser's decision (a part-spent
clip saved for later, a big clip kept whole), and the spec asks for the
clip to be stated on the offer so a chooser can plan.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from kirby_combat.loop.registry import ResolvedAction, UnresolvableAction, _events_since, resolves

RELOAD, FAST_RELOAD = "reload", "fast_reload"
KINDS = frozenset({RELOAD, FAST_RELOAD})


def _charged_powers(actor: Any) -> list:
    from kirby_combat.identity import build_in_play

    build = build_in_play(actor)
    return [*(getattr(build, "powers", None) or []), *(getattr(build, "equipment", None) or [])]


def reload_offers(session, actor: Any) -> list:
    """A fresh clip for each pool he has fired from and has clips left for;
    for a real-object gun in his hand, a load of each fitting clip he
    carries (`_clip_offers`)."""
    from kirby_combat.charges import charge_carrier, charge_pool, clips_changed, clips_on, increased_reload, spent_charges
    from kirby_combat.enumeration import LegalAction
    from kirby_combat.holster import has_fast_draw

    spent = spent_charges(session, actor.id)
    fast = has_fast_draw(actor)
    out: list = _clip_offers(session, actor, fast)
    # A clip gun's pools, as he sees them: reloaded by the clip path only.
    seen: set[str] = set(_clip_gun_pools(session, actor.id))
    for power in _charged_powers(actor):
        pool = charge_pool(power)
        if pool is None or pool[0] in seen:
            continue
        seen.add(pool[0])
        owner = charge_carrier(power)      # whose Charges modifier: clips, reload
        clips = clips_on(owner)
        if clips <= 1 or increased_reload(owner) is not None:
            continue
        if clips_changed(session, actor.id, pool[0]) >= clips - 1:
            continue                       # no clips left to put in
        if spent.get(pool[0], 0) <= 0:
            continue                       # this clip is still full
        # Named for the supply: the power itself (a List item's own), else
        # the framework or Compound whose supply it is.
        supply = power if pool[0] == str(getattr(power, "id", "")) else owner
        name = getattr(supply, "name", None) or getattr(supply, "alias", "") or pool[0]
        left = pool[1] - spent.get(pool[0], 0)
        kind = FAST_RELOAD if fast else RELOAD
        out.append(LegalAction(
            action_id=f"{kind}:{pool[0]}", kind=kind, target_id=None,
            power_xmlid=None, power_name=name,
            summary=(f"Change Clips on your {name} ({left} of {pool[1]} left, "
                     f"{clips - 1 - clips_changed(session, actor.id, pool[0])} spare): "
                     + ("a Fast Draw roll makes it a Half Phase, a miss the Full Phase (6E1 p.76)"
                        if fast else "a Full Phase (6E1 p.369)"))))
    return out


def _clip_gun_pools(session, actor_id: str) -> dict[str, tuple[str, str]]:
    """``pool id as he sees it -> (owner id, weapon id)`` for every clip gun
    (`ammunition.clip_guns`): his own by its pool id, another man's by its
    `held_gear.held_id` (`charges._Supplies.as_seen_by`)."""
    from kirby_combat.ammunition import clip_guns
    from kirby_combat.charges import _Supplies

    supplies = _Supplies(session)
    return {_Supplies.as_seen_by(actor_id, supplies.of(owner, weapon)): (owner, weapon)
            for owner, weapon in clip_guns(session)}


def _in_his_hand(session, actor_id: str, owner_id: str, weapon_id: str) -> bool:
    """True when the gun is in ``actor_id``'s hand: where it is
    (`weapons.locations`; a gun never moved is in its owner's) and, for his
    own with a stated grip, not holstered. A clip gun's object is keyed by
    its source id (`ammunition._one_object`); one that is no Accessible
    Focus has no grip and is always on him."""
    from kirby_combat.grips import HOLSTERED, grip_of, stated_grips
    from kirby_combat.weapons import InHand, locations

    if locations(session).get((owner_id, weapon_id), InHand(owner_id)) != InHand(actor_id):
        return False
    if owner_id == actor_id and weapon_id in stated_grips(session, actor_id):
        return grip_of(session, actor_id, weapon_id) not in (None, HOLSTERED)
    return True


def _clip_offers(session, actor: Any, fast: bool) -> list:
    """For each real-object gun in his hand, one reload per clip he carries
    of its calibre that would leave more rounds in it than now (CALL: a
    load of fewer, or of an empty clip, is no reload). ``action_id`` is
    ``kind:weapon:clip``, the weapon as he sees it (`_clip_gun_pools`).
    Increased Reloading Time is not built, as for every power (module doc)."""
    from kirby_combat.ammunition import Carried, calibre_of, clip_guns, clips, rounds_left
    from kirby_combat.charges import charge_carrier, increased_reload
    from kirby_combat.enumeration import LegalAction
    from kirby_combat.grips import purchase_of
    from kirby_combat.held_gear import held_id

    guns = clip_guns(session)
    if not guns:
        return []
    carried = [c for c, p in clips(session).values() if p == Carried(actor.id)]
    kind = FAST_RELOAD if fast else RELOAD
    out: list = []
    for (owner, weapon), holds in guns.items():
        if not carried or not _in_his_hand(session, actor.id, owner, weapon):
            continue
        purchase = purchase_of(session.combatants[owner], weapon)
        if increased_reload(charge_carrier(purchase)) is not None:
            continue
        calibre = calibre_of(session, owner, weapon)
        now = rounds_left(session, owner, weapon)
        key = weapon if owner == actor.id else held_id(owner, weapon)
        name = getattr(purchase, "name", None) or getattr(purchase, "alias", "") or weapon
        whose = f"your {name}" if owner == actor.id else f"the {name} in your hand"
        for clip in carried:
            put = min(clip.rounds, holds)
            if clip.calibre != calibre or put <= now:
                continue
            load = (f"loads {put} of {clip.rounds}; {clip.rounds - put} stay with you"
                    if clip.rounds > put else f"loads all {put}")
            out.append(LegalAction(
                action_id=f"{kind}:{key}:{clip.clip_id}", kind=kind, target_id=None,
                power_xmlid=None, power_name=name,
                summary=(f"Load {whose} ({now} of {holds} in it) with a "
                         f"{calibre.name} clip of {clip.rounds} rounds: {load}, "
                         "the load taken out stays with you; "
                         + ("a Fast Draw roll makes it a Half Phase, a miss the Full Phase (6E1 p.76)"
                            if fast else "a Full Phase (6E1 p.369)"))))
    return out


@resolves(RELOAD, FAST_RELOAD)
def _resolve_reload(session, actor, action, *, template, roller) -> ResolvedAction:
    from kirby_combat.holster import FAST_DRAW_SKILL
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import ClipChanged, make_author_combatant
    from kirby_combat.wounds import _made

    if not any(o.action_id == action.action_id for o in reload_offers(session, actor)):
        raise UnresolvableAction(action.kind, action.action_id)
    # ``kind:pool`` for a power's own clips; ``kind:weapon:clip`` for a
    # clip gun, whose pool (as he sees it) the weapon names.
    _, pool_id, *chosen = action.action_id.split(":", 2)
    clip_id = chosen[0] if chosen else ""
    if clip_id:
        pool_id = _clip_pool_of(session, actor.id, pool_id)
    took, roll, needed = "full", 0, 0
    if action.kind == FAST_RELOAD:
        needed = int(actor.skill_roll_value(FAST_DRAW_SKILL))
        roll = sum(roller.roll_dice(3, 6))
        took = "half" if _made(roll, needed) else "full"
    after = apply_event(session, ClipChanged(
        id=str(uuid.uuid4()), session_id=session.id, sequence=len(session.event_log) + 1,
        timestamp=datetime.now(timezone.utc), author=make_author_combatant(actor.id),
        combatant_id=actor.id, pool_id=pool_id, took=took, fast_draw_roll=roll,
        needed=needed, clip_id=clip_id))
    payload = {"pool_id": pool_id, "took": took, "fast_draw_roll": roll, "needed": needed}
    if clip_id:
        payload["clip_id"] = clip_id
    return ResolvedAction(session=after, kind=action.kind, action_id=action.action_id,
                          result=payload, events=_events_since(session, after))


def _clip_pool_of(session, actor_id: str, weapon_key: str) -> str:
    """The pool, as he sees it, of the clip gun ``weapon_key`` names (its
    source id, or its `held_gear.held_id` in another man's hand)."""
    from kirby_combat.held_gear import held_id

    for pool, (owner, weapon) in _clip_gun_pools(session, actor_id).items():
        if weapon_key == (weapon if owner == actor_id else held_id(owner, weapon)):
            return pool
    raise KeyError(f"{weapon_key!r} is no clip gun {actor_id!r} can reach")
