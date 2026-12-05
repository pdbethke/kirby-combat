"""A fault in the cost engine's framework reading is not "no slot" (re-review N3).

`kirby_cost.io.framework_access.framework_kind` answers None for a parent
that is no framework; that is the only "not a slot" case, and it raises
nothing (isinstance tests). `hero_view._slot_identity` and
`HeroCombatant._slot_standing` caught `Exception` around it and read any
fault as "not a slot", so a cost-engine defect silently took a slot's rules
(the split, Lockout, the slot's END) off its power.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

import kirby_cost.io.framework_access as framework_access
from kirby_combat.hero_view import _slot_identity


class _Fault(RuntimeError):
    pass


def _boom(_parent):
    raise _Fault("framework_kind broke")


def test_a_power_outside_any_framework_is_no_slot():
    identity = _slot_identity(SimpleNamespace(parent=SimpleNamespace(xmlid="COMPOUNDPOWER")))
    assert identity["slot_id"] == ""


def test_a_fault_reading_the_framework_raises(monkeypatch):
    monkeypatch.setattr(framework_access, "framework_kind", _boom)
    with pytest.raises(_Fault):
        _slot_identity(SimpleNamespace(parent=SimpleNamespace(xmlid="MULTIPOWER")))


def test_a_fault_reading_the_framework_raises_for_the_standing_too(monkeypatch):
    from kirby_combat.hero_view import HeroCombatant

    monkeypatch.setattr(framework_access, "framework_kind", _boom)
    with pytest.raises(_Fault):
        HeroCombatant._slot_standing(SimpleNamespace(),
                                     SimpleNamespace(parent=SimpleNamespace()))
