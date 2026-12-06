"""Whether a power is ranged is stated, never assumed (re-review M5/N4).

Eleven readers asked `getattr(power, "is_ranged", False)`: a power that
did not say read as No Range, so a Ranged Surface became a Damage Shield on
his own skin (6E1 p.321), a ranged standing zone followed its owner, a burst
power was no burst. Every view these readers get says it (`AttackPower.
is_ranged`, or kirby-cost's `is_ranged`, HD's `range_value != 0`), so a
thing that does not is refused by its missing attribute, not read as touch.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from kirby_combat.actions.area_attack import _no_range
from kirby_combat.autofire_offers import _is_burst_power
from kirby_combat.power_modifiers import AreaShape
from kirby_combat.standing_areas import is_always_on, is_personal_surface

_SURFACE = SimpleNamespace(shape=AreaShape.SURFACE)


@pytest.mark.parametrize("reader,power", [
    (is_personal_surface, SimpleNamespace(area=_SURFACE)),
    (is_always_on, SimpleNamespace(area=_SURFACE, constant=True, persistent=True)),
    (_no_range, SimpleNamespace()),
    (_is_burst_power, SimpleNamespace(autofire=object(), damage_dice=4)),
])
def test_a_power_that_does_not_say_is_refused(reader, power):
    with pytest.raises(AttributeError, match="is_ranged"):
        reader(power)


def test_a_ranged_surface_is_no_damage_shield():
    assert not is_personal_surface(SimpleNamespace(area=_SURFACE, is_ranged=True))
    assert is_personal_surface(SimpleNamespace(area=_SURFACE, is_ranged=False))
