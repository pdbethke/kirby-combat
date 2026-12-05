"""A friend's Entangle can be shot off him though he cannot be seen
(fix round 3, re-review R2-1; 6E1 p.218, p.242; RULING F9).

The freeing shot is at the ENTANGLE, which is targeted on its own at DCV 0
(6E1 p.218). An Invisible man caught in an Entangle is given away by it
(6E1 p.242), and RULING F9 (controller, 2026-12-05) reads a Hidden man's
Entangle the same way: it is in plain view. Fix round 2 asked whether the
shooter perceived the MAN, through his concealment, so a friend with his
Invisibility on was never offered the shot that frees him.

Seam: offered -> resolved -> folded -> replay parity, for an Invisible
friend (Peter's Ravel, Active Camoflage switched on) and a Hidden one, with
a Standard Range Blast and a Line Of Sight one.
"""
from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from conftest import blast
from shaped import TEMPLATE, Dice, armed, encounter_on, scene_with

from kirby_combat.actions.entangle import Entangle, Transparency
from kirby_combat.concealment import hidden_from, is_invisible
from kirby_combat.hero_view import HeroCombatant
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.loop.run import _situation_for
from kirby_combat.session.apply import apply_event
from kirby_combat.session.events import ActionResolved, make_author_combatant
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side
from kirby_combat.switched_powers import Switched
from tests.corpus import require_authored
from tests.test_desolidification import _ravel, _take

CAMOFLAGE = "1669688064786"      # Ravel's Invisibility slot, 35 points
FRIENDS = Side.named("ravel")


def _zap(los: bool):
    zap = replace(blast("a-eb", 4), range_m=0.0 if los else 30.0,
                  is_ranged=True, line_of_sight=los, no_range_modifier=los)
    return zap


def _held(s, who):
    s, _ = Entangle.apply(s, attacker_id="bokor", target_id=who, entangle_body=2,
                          entangle_pd=2, entangle_ed=2,
                          transparency=Transparency.NONE, both_take_damage=False)
    return s


def _bokor():
    return replace(HeroCombatant.from_build(require_authored("Bokor"), id="bokor"),
                   side=Side.named("bokor"))


def _invisible_friend(los: bool):
    s = encounter_on(scene_with({"a": (0, 0, 0), "ravel": (10, 0, 0),
                                 "bokor": (40, 0, 0)}),
                     armed("a", _zap(los), side=FRIENDS, dex=30),
                     _ravel(**{CAMOFLAGE: 35}), _bokor()).sessions[0]
    s = _take(s, TEMPLATE, "ravel", Switched.INVISIBLE.terms.on_kind)
    assert is_invisible(s, s.combatants["ravel"])
    return _held(s, "ravel"), "ravel"


def _hidden_friend(los: bool, monkeypatch):
    s = encounter_on(scene_with({"a": (0, 0, 0), "c": (10, 0, 0),
                                 "bokor": (40, 0, 0)}),
                     armed("a", _zap(los), side=FRIENDS, dex=30),
                     armed("c", None, side=FRIENDS, dex=5), _bokor()).sessions[0]
    s = apply_event(s, ActionResolved(
        id=str(uuid.uuid4()), session_id=s.id, sequence=len(s.event_log) + 1,
        timestamp=datetime.now(UTC), author=make_author_combatant("c"),
        declaration_event_id="",
        result_payload={"kind": "hide", "hit": False, "unseen_by": ["a"],
                        "status_changes": []}))
    # Stealth 13- (a man without it cannot Hide: `perceive`).
    cls = type(s.combatants["c"])
    real = cls.skill_roll_value
    monkeypatch.setattr(cls, "skill_roll_value", lambda self, x: (
        13 if (self.id, x) == ("c", "STEALTH") else real(self, x)))
    assert "c" in hidden_from(s, "a")
    return _held(s, "c"), "c"


@pytest.mark.parametrize("los", [False, True], ids=["standard", "line_of_sight"])
@pytest.mark.parametrize("concealed", ["invisible", "hidden"])
def test_his_entangle_is_shot_off_him(concealed, los, monkeypatch):
    s, friend = (_invisible_friend(los) if concealed == "invisible"
                 else _hidden_friend(los, monkeypatch))
    offers = [a for a in _situation_for(s, "a").menu
              if a.kind == "attack_entangle" and a.target_id == friend]
    assert offers, f"no shot at the Entangle on the {concealed} friend"
    out = resolve_chosen(s, s.combatants["a"], offers[0], template=TEMPLATE,
                         roller=Dice(face=5)).session
    assert Entangle.held(out, friend, mental_paralysis=False) is None
    assert divergence(out) == []


def test_a_wall_still_hides_his_entangle():
    """Only HIS concealment stops counting: a wall between still blinds."""
    from kirby_combat.scene.scene import Position, Wall

    s, _friend = _invisible_friend(los=False)
    wall = Wall(id="w", name="brick", height_m=6.0, blocks_los=True,
                blocks_movement=True,
                segment=(Position(5.0, -20.0, 0.0), Position(5.0, 20.0, 0.0)),
                cover_level=4, body=10, def_value=6, climb_difficulty=0)
    s = replace(s, scene=replace(s.scene, walls=[wall]))
    assert not [a for a in _situation_for(s, "a").menu if a.kind == "attack_entangle"]
