"""A menu names each choice once: a man with no attack ready closes with his bare hands ONE time.

With no attack to use, enumeration makes his bare STR strike his attack. The close-and-strike block then
added the bare strike again, so one menu held the same `move_strike` id twice. A seat never noticed; a
person's page, which keys its buttons by id, stopped working (Ravel at the opening of a fight with nothing
but Flight in his Multipower, 2026-12-28).
"""
from __future__ import annotations

from collections import Counter

from conftest import fighter                        # tests/loop/conftest.py
from kirby_combat.enumeration import enumerate_actions
from kirby_combat.loop.run import board_facts
from kirby_combat.scene.scene import AmbientConditions, Position, Scene, SceneBounds, Surface
from kirby_combat.side import Side
from kirby_combat.sight import Sight


def _menu(*, armed: bool):
    scene = Scene(
        id="lot", name="lot", bounds=SceneBounds(-2.0, -2.0, 0.0, 40.0, 20.0, 14.0),
        surfaces=[Surface(id="g", name="g", polygon_xy=[(-2, -2), (40, -2), (40, 20), (-2, 20)],
                          elevation_m=0.0, surface_type="ground", cover_level=0)],
        walls=[], hazards=[], ambient=AmbientConditions(light_level=4),
        combatant_positions={"tom": Position(0.0, 0.0, 0.0), "virgil": Position(5.0, 0.0, 0.0)},
    )
    tom = fighter("tom", side=Side.named("cow"), armed=armed)
    virgil = fighter("virgil", side=Side.named("law"))
    distances, _ = board_facts(scene, tom, [virgil])
    return enumerate_actions(tom, [virgil], has_scene=True, scene=scene, distances=distances,
                             movement=list(tom.movement_view()), sight=Sight.unobstructed())


def _twice(menu):
    return [aid for aid, n in Counter(a.action_id for a in menu).items() if n > 1]


def test_a_man_with_no_attack_closes_with_his_bare_hands_once():
    menu = _menu(armed=False)
    assert [a.kind for a in menu].count("move_strike") == 1
    assert _twice(menu) == []


def test_a_man_with_an_attack_is_offered_nothing_twice():
    assert _twice(_menu(armed=True)) == []
