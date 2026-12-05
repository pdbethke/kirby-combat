"""A Line Of Sight Aid, Drain or Healing is gated like the shot (6E1 p.346).

RULING F4 (controller, 2026-12-05): a Line Of Sight power reaches whom he
perceives. Batch B (fix round 2, flagged) left `adjustment_offers._in_range`
asking a bare `perceive`, which knows nothing of the fight: an Invisible or
Hidden man, the actor's own Flash. An offer at an ENEMY is gated again by the
menu's perception pass; an offer at a FRIEND is not, so a Flashed medic was
offered a Line Of Sight Aid at a friend 300 m off he could not see.
`enumerate_actions` now hands its concealment map, the actor's Flashed Sense
Groups and the Mind Scan locks to the adjustment and Dispel offers.

RULING (implementer, batch C item 6): the reach is a READ (`perception.
NoDice`, as `actions.reach.reaches_at_range`). Where perceiving a FRIEND
would take a roll (a Fringe PER roll within 2 m of an Invisible friend), the
offer is not made this Phase: nothing later rolls for it. At an ENEMY it is
left to the menu's gate, which does roll.

Hand-built Aid as in test_a_ranged_aid_reaches.py.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from kirby_combat.enumeration import enumerate_actions
from kirby_combat.loop.run import _situation_for
from kirby_combat.session.apply import apply_event
from kirby_combat.session.events import FlashApplied, make_author_engine
from kirby_combat.session.parity import divergence
from tests.loop.test_a_ranged_aid_reaches import _aid, _session


def _aids(session, **kw):
    medic = session.combatants["medic"]
    menu = enumerate_actions(
        medic, [session.combatants["foe"]],
        allies=[session.combatants["brick"]], scene=session.scene,
        has_scene=True, **kw)
    return [a for a in menu if a.kind == "aid" and a.target_id == "brick"]


def _flash(session, who="medic"):
    return apply_event(session, FlashApplied(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=datetime.now(UTC),
        author=make_author_engine(), target_id=who, sense_group="sight", segments=6))


def test_seen_he_is_offered():
    assert _aids(_session(_aid("RANGED", "LOS"), apart_m=300.0))


def test_an_invisible_friend_is_not_offered():
    session = _session(_aid("RANGED", "LOS"), apart_m=300.0)
    assert _aids(session, concealment={"brick": (True, False)}) == []


def test_a_flashed_medic_is_not_offered():
    session = _session(_aid("RANGED", "LOS"), apart_m=300.0)
    assert _aids(session, observer_flashed_groups=frozenset({"sight"})) == []


def test_the_phase_menu_carries_his_flash():
    """The seam: `run_phase`'s menu (`_situation_for`) is the one a seat sees."""
    session = _session(_aid("RANGED", "LOS"), apart_m=300.0)
    seen = [a for a in _situation_for(session, "medic").menu
            if a.kind == "aid" and a.target_id == "brick"]
    assert seen
    flashed = _flash(session)
    assert not [a for a in _situation_for(flashed, "medic").menu
                if a.kind == "aid" and a.target_id == "brick"]
    assert divergence(flashed) == []


def test_a_friend_who_would_take_a_roll_to_find_is_not_offered(monkeypatch):
    """1 m from an Invisible friend, perceiving him is a Fringe PER roll (6E1
    p.340): the menu draws no dice for it, and nothing later rolls for a
    friend's offer, so it is not made this Phase."""
    from kirby_combat import perception

    def no_fresh_dice():
        raise AssertionError("the menu drew fresh dice")

    monkeypatch.setattr(perception.RandomRoller, "fresh", staticmethod(no_fresh_dice))
    session = _session(_aid("RANGED", "LOS"), apart_m=1.0)
    assert _aids(session, concealment={"brick": (True, False)}) == []
