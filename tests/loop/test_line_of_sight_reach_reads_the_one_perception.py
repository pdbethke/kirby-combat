"""A Line Of Sight power reaches whom he perceives, read through the engine's
one perception door (fix round 2, N1).

6E1 p.346: a Line Of Sight power has no metres; it reaches whom he can
perceive (RULING F4, controller 2026-12-05). Fix round 1 asked a bare
`perception.perceive`, which knows nothing of the fight: not that the man
switched his Invisibility on (6E2 p.20), not a Hide, not a Flash, not a Mind
Scan lock (6E1 p.263-265). `concealment.perception_of` is the read that
carries all of them, the same inputs the menu's gate is handed.

A read of reach is a READ: it never rolls. Where perceiving him would take a
roll (a Fringe PER roll within 2 m of an Invisible man, a Hidden man's
Stealth contest), nothing is decided yet and he is not reached.

Peter's Ravel and Bokor as written; a hand-built mentalist for the lock.
"""
from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from shaped import TEMPLATE, encounter_on, scene_with

from kirby_combat.actions.reach import reaches_at_range
from kirby_combat.concealment import is_invisible
from kirby_combat.hero_view import HeroCombatant
from kirby_combat.loop.chooser import PhaseSituation
from kirby_combat.session.apply import apply_event
from kirby_combat.session.events import ActionResolved, make_author_combatant
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side
from kirby_combat.switched_powers import Switched
from kirby_combat.threat_picture import threat_picture
from tests.corpus import require_authored
from tests.test_desolidification import _ravel, _take

CAMOFLAGE = "1669688064786"      # Ravel's Invisibility slot, 35 points


def _ravel_and_bokor(apart_m: float, *, invisible: bool):
    ravel = _ravel(**{CAMOFLAGE: 35})
    bokor = replace(HeroCombatant.from_build(require_authored("Bokor"), id="bokor"),
                    side=Side.named("bokor"))
    s = encounter_on(scene_with({"ravel": (0, 0, 0), "bokor": (apart_m, 0, 0)}),
                     ravel, bokor).sessions[0]
    if invisible:
        s = _take(s, TEMPLATE, "ravel", Switched.INVISIBLE.terms.on_kind)
        assert is_invisible(s, s.combatants["ravel"])
    return s


def _powder(s):
    los = [a for a in s.combatants["bokor"].attacks if a.line_of_sight]
    if not los:
        pytest.fail("Bokor's build holds no Line Of Sight attack")
    return los[0]


def _used(s, who, name):
    return apply_event(s, ActionResolved(
        id=str(uuid.uuid4()), session_id=s.id, sequence=len(s.event_log) + 1,
        timestamp=datetime.now(UTC), author=make_author_combatant(who),
        declaration_event_id="",
        result_payload={"kind": "attack", "hit": False, "power_name": name,
                        "target_id": "ravel", "stun_dealt": 0, "body_dealt": 0,
                        "status_changes": []}))


def _picture(s, me):
    actor = s.combatants[me]
    return threat_picture(PhaseSituation(
        actor=actor, menu=[],
        enemies=[c for c in s.combatants.values() if c.side != actor.side],
        allies=[], distances_m={}, session=s))


@pytest.mark.parametrize("invisible,reaches", [(False, True), (True, False)])
def test_bokors_powder_does_not_reach_an_invisible_ravel(invisible, reaches):
    s = _ravel_and_bokor(10.0, invisible=invisible)
    powder = _powder(s)
    assert reaches_at_range(s, s.combatants["bokor"], s.combatants["ravel"],
                            powder, distance_m=10.0) is reaches


@pytest.mark.parametrize("invisible,reaches", [(False, True), (True, False)])
def test_ravels_picture_agrees(invisible, reaches):
    s = _ravel_and_bokor(10.0, invisible=invisible)
    s = _used(s, "bokor", _powder(s).name)
    pic = _picture(s, "ravel")
    line = next(ln for ln in pic.lines if ln.power_name == _powder(s).name)
    assert line.can_reach_me is reaches
    assert pic.enemies_who_can_reach_me == int(reaches)
    assert divergence(s) == []


def test_a_read_of_reach_never_rolls(monkeypatch):
    """1 m from an Invisible man, perceiving him is a Fringe PER roll (6E1
    p.242 / 6E2 p.13): a read does not make it, so he is not reached yet."""
    from kirby_combat import perception

    def no_fresh_dice():
        raise AssertionError("a read of reach drew fresh dice")

    monkeypatch.setattr(perception.RandomRoller, "fresh", staticmethod(no_fresh_dice))
    s = _ravel_and_bokor(1.0, invisible=True)
    log = len(s.event_log)
    assert reaches_at_range(s, s.combatants["bokor"], s.combatants["ravel"],
                            _powder(s), distance_m=1.0) is False
    assert len(s.event_log) == log


def _mentalist_behind_the_wall(locked: bool):
    from tests.loop.test_mental_combat_bites import _behind_the_wall, _lock

    psi, _mark, s, _scene = _behind_the_wall()
    if locked:
        s = _lock(s, psi)
    # As `hero_view` writes a Mental Blast off its build (6E1 p.104-105:
    # Mental Powers are Line Of Sight, against Mental Defense).
    blast = replace(psi.attacks[0], is_ranged=True, line_of_sight=True,
                    range_m=0.0, no_range_modifier=True,
                    damage_type="mental", defense_type="mental")
    return s, blast


@pytest.mark.parametrize("locked", [False, True])
def test_a_mind_scan_lock_carries_a_mental_power_through_the_wall(locked):
    """6E1 p.266: through a lock he may use all his Mental Powers on the mind."""
    s, blast = _mentalist_behind_the_wall(locked)
    assert blast.xmlid == "MENTALBLAST"
    assert reaches_at_range(s, s.combatants["psi"], s.combatants["mark"], blast,
                            distance_m=20.0) is locked
    assert divergence(s) == []


def test_a_lock_carries_no_physical_power():
    s, blast = _mentalist_behind_the_wall(True)
    physical = replace(blast, xmlid="BLAST", name="Zap",
                       damage_type="normal", defense_type="ed")
    assert reaches_at_range(s, s.combatants["psi"], s.combatants["mark"], physical,
                            distance_m=20.0) is False


def test_his_picture_uses_no_sense_of_the_enemys_he_has_not_seen(monkeypatch):
    """SEEN, NOT OWNED: 'can reach me' through a wall would tell Ravel that
    Bokor carries a sense that pierces it, which he has never been shown. His
    picture asks the map's line of sight as well (as for a Standard Range
    power); a Mind Scan lock on him is the one exception, being two-way."""
    from kirby_combat.scene.scene import Position, Wall

    from kirby_combat import concealment
    from kirby_combat.perception import Perception

    s = _ravel_and_bokor(10.0, invisible=False)
    s = _used(s, "bokor", _powder(s).name)
    wall = Wall(id="w", name="brick", height_m=6.0, blocks_los=True,
                blocks_movement=True,
                segment=(Position(5.0, -20.0, 0.0), Position(5.0, 20.0, 0.0)),
                cover_level=4, body=10, def_value=6, climb_difficulty=0)
    s = replace(s, scene=replace(s.scene, walls=[wall]))
    real = concealment.perception_of

    def bokor_senses_through_walls(session, observer, target, *, roller):
        if observer.id == "bokor":      # an unseen sense, as if he owned one
            return Perception(targetable_physical=True, targetable_mental=True)
        return real(session, observer, target, roller=roller)

    monkeypatch.setattr(concealment, "perception_of", bokor_senses_through_walls)
    # Ravel must perceive Bokor for the line to be listed at all; the wall
    # blinds him too, so his sightings are stubbed to "seen".
    import sys
    monkeypatch.setattr(
        sys.modules["kirby_combat.threat_picture"], "sightings",
        lambda situation: {e.id: _Seen() for e in situation.enemies})
    assert reaches_at_range(s, s.combatants["bokor"], s.combatants["ravel"],
                            _powder(s), distance_m=10.0)
    pic = _picture(s, "ravel")
    assert pic.lines and not any(ln.can_reach_me for ln in pic.lines)


class _Seen:
    perceived = True
    physical = True


def test_his_own_line_of_sight_reach_reads_the_menus_answer(monkeypatch):
    """Re-review 2, M-a. Finding a Hidden man is a Stealth contest (6E2
    p.13) the loop rolls with the Phase's dice and records (`sight.
    roll_perception`); the menu and the page replay it (`brief_detail.
    sightings`). His own Line Of Sight reach in
    the picture read the no-dice perception instead, which cannot decide a
    contest, and dropped a man the menu offers him a shot at."""
    from shaped import armed, encounter_on, scene_with

    from kirby_combat.enumeration import LegalAction

    los = replace(_powder_like(), range_m=0.0, line_of_sight=True,
                  no_range_modifier=True, is_ranged=True)
    s = encounter_on(scene_with({"me": (0, 0, 0), "her": (20, 0, 0)}),
                     armed("me", los, side=Side.named("heroes"), dex=30),
                     armed("her", None, side=Side.named("villains"), dex=5)
                     ).sessions[0]
    s = apply_event(s, ActionResolved(
        id=str(uuid.uuid4()), session_id=s.id, sequence=len(s.event_log) + 1,
        timestamp=datetime.now(UTC), author=make_author_combatant("her"),
        declaration_event_id="",
        result_payload={"kind": "hide", "hit": False, "unseen_by": ["me"],
                        "status_changes": []}))
    cls = type(s.combatants["her"])
    real = cls.skill_roll_value
    monkeypatch.setattr(cls, "skill_roll_value", lambda self, x: (
        13 if (self.id, x) == ("her", "STEALTH") else real(self, x)))
    # The contest is rolled by the loop at the top of his Phase and recorded
    # (RULING F10, fix round 1): PER 9 against Stealth 18, he finds her.
    from kirby_dice import FakeRoller

    from kirby_combat.sight import roll_perception

    s = roll_perception(s, "me", FakeRoller([[3, 3, 3], [6, 6, 6]]))
    shot = LegalAction(action_id="attack:her:zap", kind="attack", target_id="her",
                       power_xmlid=los.xmlid, power_name=los.name, summary="",
                       _attack_view=los)
    actor = s.combatants["me"]
    pic = threat_picture(PhaseSituation(
        actor=actor, menu=[shot], enemies=[s.combatants["her"]], allies=[],
        distances_m={}, session=s))
    assert pic.i_can_reach == frozenset({"her"})


def _powder_like():
    from conftest import blast

    return blast("zap", 4)
