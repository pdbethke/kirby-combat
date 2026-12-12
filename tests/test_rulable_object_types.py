"""The object types a GM may rule on (plan 2b-1 Task 9, R9).

A power ruling names a build object by HD's own ID. Which objects a GM is offered is the engine's
word, beside `Ruling`, so the codex that lists them and the service that validates a ruling read one
set: the purchased powers (a framework slot among them), a Compound Power's parts and carried gear.
"""
from __future__ import annotations

from kirby_combat.rulings import RULABLE_OBJECT_TYPES


def test_the_rulable_object_types_are_powers_their_parts_and_gear():
    assert RULABLE_OBJECT_TYPES == frozenset({"power", "sub_power", "equipment"})


def test_the_rulable_object_types_are_immutable():
    assert isinstance(RULABLE_OBJECT_TYPES, frozenset)
