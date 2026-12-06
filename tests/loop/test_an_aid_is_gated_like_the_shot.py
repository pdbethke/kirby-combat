"""A ranged Aid, Drain or Healing reaches only a man he perceives.

RULING F4 (controller, 2026-12-05): a Line Of Sight power reaches whom he
perceives (6E1 p.344). RULING F11 (controller, 2026-12-05): a Standard Range
power aimed at a FRIEND needs him perceived like any target (6E2 p.7: a
character aims with a Targeting Sense); before, it was gated by metres alone.

Both read the one door the menu's perception gate reads, `sight.Sight.of`
(fix round 1, review M5): the concealment map, his Flashed Sense Groups, his
Mind Scan locks and this Phase's recorded perception dice. `run_phase`'s menu
gets it from `Sight.for_session`; here it is handed in. A friend 1 m off who
is Invisible is found or not by the Fringe PER roll the loop made and recorded
(`sight.roll_perception`, RULING F10), and unrolled he is not found.

Hand-built Aid as in test_a_ranged_aid_reaches.py.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest

from kirby_combat.enumeration import enumerate_actions
from kirby_combat.loop.run import _situation_for
from kirby_combat.session.apply import apply_event
from kirby_combat.session.events import FlashApplied, make_author_engine
from kirby_combat.session.parity import divergence
from kirby_combat.sight import Sight
from tests.loop.test_a_ranged_aid_reaches import _aid, _session


def _sight(*, concealment=None, flashed=frozenset(), rolled=None):
    return Sight(concealment=dict(concealment or {}), flashed_groups=frozenset(flashed),
                 mind_scan_locks=frozenset(), rolled=dict(rolled or {}))


def _aids(session, sight):
    medic = session.combatants["medic"]
    menu = enumerate_actions(
        medic, [session.combatants["foe"]],
        allies=[session.combatants["brick"]], scene=session.scene,
        has_scene=True, sight=sight)
    return [a for a in menu if a.kind == "aid" and a.target_id == "brick"]


def _flash(session, who="medic"):
    return apply_event(session, FlashApplied(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=datetime.now(UTC),
        author=make_author_engine(), target_id=who, sense_group="sight", segments=6))


@pytest.mark.parametrize("mods,apart_m", [(("RANGED", "LOS"), 300.0), (("RANGED",), 20.0)])
def test_seen_he_is_offered(mods, apart_m):
    assert _aids(_session(_aid(*mods), apart_m=apart_m), Sight.unobstructed())


@pytest.mark.parametrize("mods,apart_m", [(("RANGED", "LOS"), 300.0), (("RANGED",), 20.0)])
def test_an_invisible_friend_is_not_offered(mods, apart_m):
    session = _session(_aid(*mods), apart_m=apart_m)
    assert _aids(session, _sight(concealment={"brick": (True, False)})) == []


@pytest.mark.parametrize("mods,apart_m", [(("RANGED", "LOS"), 300.0), (("RANGED",), 20.0)])
def test_a_flashed_medic_is_not_offered(mods, apart_m):
    session = _session(_aid(*mods), apart_m=apart_m)
    assert _aids(session, _sight(flashed={"sight"})) == []


def test_a_standard_range_aid_behind_a_wall_is_not_offered():
    """F11: within range, but a wall between them blocks his sight."""
    assert _aids(_session(_aid("RANGED"), apart_m=20.0, wall=True),
                 Sight.unobstructed()) == []


def test_a_touch_aid_is_not_gated_by_sight():
    """6E2 p.7: HTH at a man he cannot perceive is penalised, not refused."""
    session = _session(_aid(), apart_m=1.0)
    assert _aids(session, _sight(concealment={"brick": (True, False)}))


@pytest.mark.parametrize("mods", [("RANGED", "LOS"), ("RANGED",)])
def test_the_phase_menu_carries_his_flash(mods):
    """The seam: `run_phase`'s menu (`_situation_for`) is the one a seat sees."""
    session = _session(_aid(*mods), apart_m=20.0)
    seen = [a for a in _situation_for(session, "medic").menu
            if a.kind == "aid" and a.target_id == "brick"]
    assert seen
    flashed = _flash(session)
    assert not [a for a in _situation_for(flashed, "medic").menu
                if a.kind == "aid" and a.target_id == "brick"]
    assert divergence(flashed) == []


@pytest.mark.parametrize("rolled,offered", [(None, False), (((3, 3, 3),), True),
                                            (((6, 6, 6),), False)])
def test_an_invisible_friend_at_1_m_is_found_by_the_recorded_roll(rolled, offered):
    """1 m from an Invisible friend, perceiving him is a Fringe PER roll (6E1
    p.240). The menu draws no dice: it replays the roll the loop recorded, and
    with none recorded he is not found."""
    session = _session(_aid("RANGED", "LOS"), apart_m=1.0)
    sight = _sight(concealment={"brick": (True, False)},
                   rolled={"brick": rolled} if rolled else None)
    assert bool(_aids(session, sight)) is offered
