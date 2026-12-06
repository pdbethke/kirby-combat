"""A Flashed man's page sees whom his menu sees (6E1 p.226-228, 6E2 p.7).

Found in batch B (fix round 2, not fixed there): `brief_detail.sightings`
asked `perception.perceive` with the concealment map and the Mind Scan
locks but no `observer_flashed_groups`, so a man Flashed in the Sight Group
read every enemy on his page and in his threat picture as seen, while the
menu's gate (handed his Flash by `run_phase`) offered him no shot at them.
`sightings` now reads `concealment.perception_of`, the engine's one door,
which carries his Flash with the rest.

Hand-built fighters (Peter's own kind of thing).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

from conftest import LOOP_TERMS, fighter  # tests/loop/conftest.py
from kirby_dice import RandomRoller

from kirby_combat.brief_detail import perception_lines, sightings
from kirby_combat.ending import state_terms
from kirby_combat.loop.run import _situation_for
from kirby_combat.scene.scene import AmbientConditions, Position, Scene, SceneBounds
from kirby_combat.session.apply import apply_event
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.session.events import FlashApplied, make_author_engine
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side
from kirby_combat.template import CombatTemplate
from kirby_combat.threat_picture import threat_picture


def _session(*, flashed: bool):
    ravel = fighter("ravel", side=Side.named("heroes"))
    bokor = fighter("bokor", side=Side.named("villains"))
    scene = Scene(
        id="lot", name="Lot", bounds=SceneBounds(0, 0, 0, 100, 100, 10),
        surfaces=[], walls=[], hazards=[], ambient=AmbientConditions(),
        combatant_positions={"ravel": Position(5.0, 5.0, 0.0),
                             "bokor": Position(25.0, 5.0, 0.0)})
    s = state_terms(CombatSession.create(
        id="s", combatants=[ravel, bokor], scene=scene,
        template=CombatTemplate.default_6e_superheroic(),
        dice_roller=RandomRoller(seed=7)).start(), LOOP_TERMS)
    if flashed:
        s = apply_event(s, FlashApplied(
            id=str(uuid.uuid4()), session_id=s.id, sequence=len(s.event_log) + 1,
            timestamp=datetime.now(UTC), author=make_author_engine(),
            target_id="ravel", sense_group="sight", segments=6))
    return s


def test_the_page_and_the_menu_agree_he_cannot_see_him():
    s = _session(flashed=True)
    situation = _situation_for(s, "ravel")
    # The menu's gate: no shot at a man he cannot see (blast offers dropped).
    assert not [a for a in situation.menu
                if a.target_id == "bokor" and a.kind == "attack"]
    seen = sightings(situation)["bokor"]
    assert seen.physical is False, "the page still saw him through the Flash"
    assert any("cannot perceive" in line for line in perception_lines(
        situation, sightings(situation)))
    assert "bokor" not in threat_picture(situation).i_can_reach
    assert divergence(s) == []


def test_unflashed_he_sees_him():
    situation = _situation_for(_session(flashed=False), "ravel")
    assert sightings(situation)["bokor"].physical is True
    assert [a for a in situation.menu if a.target_id == "bokor" and a.kind == "attack"]
    assert "bokor" in threat_picture(situation).i_can_reach
