"""A Full Move toward a man is offered only when it gets closer to him.

The gate was `reachable or closer >= _SAME_SPACE_M`. `reachable` is true
when he is already as close as a move can bring him, so a man standing next
to his enemy was offered a Full Move (the whole Phase, no attack, 6E2 p.26)
that covered no ground. Doctrine took it, and at the O.K. Corral a man with
bought Running stood beside the Earps and "moved toward" Virgil 190 times in
one fight, landing where he stood every time (2026-11-30). Progress is the
whole point of the offer (the comment above the gate already says
"PROGRESS, NOT ARRIVAL"), so progress is now the gate.
"""
from __future__ import annotations
from kirby_combat.sight import Sight

from conftest import fighter                        # tests/loop/conftest.py
from kirby_combat.scene.scene import (
    AmbientConditions, Position, Scene, SceneBounds, Surface,
)
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.side import Side
from kirby_combat.template import CombatTemplate
from kirby_dice import RandomRoller


def _moves_toward_virgil(apart_m: float):
    from kirby_combat.enumeration import enumerate_actions

    scene = Scene(
        id="lot", name="lot",
        bounds=SceneBounds(-2.0, -2.0, 0.0, 40.0, 20.0, 14.0),
        surfaces=[Surface(id="g", name="g",
                          polygon_xy=[(-2, -2), (40, -2), (40, 20), (-2, 20)],
                          elevation_m=0.0, surface_type="ground", cover_level=0)],
        walls=[], hazards=[], ambient=AmbientConditions(light_level=4),
        combatant_positions={"tom": Position(0.0, 0.0, 0.0),
                             "virgil": Position(apart_m, 0.0, 0.0)},
    )
    session = CombatSession.create(
        id="s", scene=scene, template=CombatTemplate.default_6e_superheroic(),
        dice_roller=RandomRoller(seed=3),
        combatants=[fighter("tom", side=Side.named("cow")),
                    fighter("virgil", side=Side.named("law"))],
    ).start()
    from kirby_combat.loop.run import board_facts

    tom, virgil = session.combatants["tom"], session.combatants["virgil"]
    distances, _ = board_facts(session.scene, tom, [virgil])
    # As the fight loop calls it (`loop/run.py`): WITH his movement, so the
    # positioned block is the one under test, not the map-less fallback.
    menu = enumerate_actions(tom, [virgil], has_scene=True, scene=session.scene,
                             distances=distances, movement=list(tom.movement_view()), sight=Sight.unobstructed())
    return [m for m in menu if m.kind == "move" and m.target_id == "virgil"]


def test_across_the_lot_he_may_move_toward_him():
    assert _moves_toward_virgil(20.0)


def test_beside_him_there_is_no_move_toward_him():
    assert _moves_toward_virgil(1.0) == []
