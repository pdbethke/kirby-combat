"""A snapshot recorded before 0.43.0 is refused by name, not upgraded.

Peter, 2026-12-03 ("you can nuke the old fights"): an AttackPower row with no
``reduced_penetration`` predates Reduced Penetration's split (6E1 p.390) and
the fight must be re-recorded. Same precedent as a framework slot recorded
without its ``steps`` (`serialization.from_dict._snapshot_from_dict`). No
key-absence fallback.
"""
from __future__ import annotations

import pytest

from kirby_combat.serialization import from_dict, to_dict
from kirby_combat.serialization.from_dict import FightPredates043
from tests.loop.conftest import fighter, session_of


def _without_the_key(node, key="reduced_penetration"):
    if isinstance(node, list):
        return [_without_the_key(x, key) for x in node]
    if isinstance(node, dict):
        out = {k: _without_the_key(v, key) for k, v in node.items()}
        if out.get("__type__") == "AttackPower":
            out.pop(key)
        return out
    return node


def test_a_current_snapshot_round_trips():
    session = session_of(fighter("a"), fighter("b"))
    restored = from_dict(to_dict(session))
    assert [a.reduced_penetration for a in restored.combatants["a"].attacks] == [False]


def test_an_attack_recorded_before_0_43_is_refused_by_name():
    old = _without_the_key(to_dict(session_of(fighter("a"), fighter("b"))))
    with pytest.raises(FightPredates043,
                       match="predates kirby-combat 0.43.0.*Re-record"):
        from_dict(old)


def test_an_attack_recorded_without_reduced_by_range_is_refused_by_name():
    """Reduced By Range (6E1 p.390) is read off the build too; a row without
    it is as old as one without Reduced Penetration, and says which is missing."""
    old = _without_the_key(to_dict(session_of(fighter("a"), fighter("b"))),
                           "reduced_by_range")
    with pytest.raises(FightPredates043,
                       match="without `reduced_by_range`.*Re-record"):
        from_dict(old)


def test_an_attack_recorded_before_0_44_is_refused_by_name():
    """0.44.0: the attack states `line_of_sight` (6E1 p.346, batch B item 8);
    a row without it held Active Points as its range and is refused."""
    from kirby_combat.serialization.from_dict import FightPredates044

    old = _without_the_key(to_dict(session_of(fighter("a"), fighter("b"))),
                           "line_of_sight")
    with pytest.raises(FightPredates044,
                       match="without `line_of_sight`.*predates kirby-combat 0.44.0"):
        from_dict(old)
