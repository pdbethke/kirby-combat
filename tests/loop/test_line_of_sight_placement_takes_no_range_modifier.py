"""A Line Of Sight area is placed with no Range Modifier (fix round 1, M3).

6E1 p.344: a Line Of Sight power is not subject to the Range Modifier.
`loop.resolvers._placement_range_modifier` (Darkness, Images, Barrier
placement) excused only No Range Modifier, so an LOS Darkness placed 30m
off took 6E2 p.38's -4. Hand-built Darkness on a synthetic man.
"""
from __future__ import annotations

import pytest
from conftest import fighter                             # tests/loop/conftest.py
from shaped import encounter_on, scene_with

from kirby_combat.loop.resolvers import _placement_range_modifier
from tests.corpus import require_template

_CHARS = ("STR", "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED",
          "REC", "OCV", "DCV")


def _darkness(*mods: str):
    from kirby_cost.io.build_json import build_from_json

    require_template()
    return build_from_json({
        "name": "t", "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0,
        "characteristics": [{"xmlid": x, "levels": 0} for x in _CHARS],
        "powers": [{"id": "991201", "xmlid": "DARKNESS", "name": "Gloom",
                    "levels": 2, "option_id": "SIGHTGROUP",
                    "modifiers": [{"xmlid": m} for m in mods]}],
        "skills": [], "perks": [], "talents": [], "martial_arts": [],
        "disadvantages": [], "equipment": []}).powers[0]


@pytest.mark.parametrize("mods,modifier", [((), -4), (("LOS",), 0)])
def test_line_of_sight_placement_takes_no_range_modifier(mods, modifier):
    power = _darkness(*mods)
    session = encounter_on(scene_with({"a": (0, 0, 0)}), fighter("a")).sessions[0]
    assert _placement_range_modifier(session, session.combatants["a"],
                                     (30.0, 0.0, 0.0), power) == modifier
