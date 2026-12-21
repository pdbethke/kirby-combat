"""`run_encounter` takes no default (final review I-3, plan 3).

Its sibling door `run_guarded_phase` takes the guards, ``on_unresolvable``
and ``campaign`` with no default, so a fight stepped one Phase at a time
states them. The driver declared ``max_turns=20, stalemate_after=40,
on_unresolvable="raise", expected_sides=None, campaign=None``, so a caller
that forgot a guard silently got a 20-Turn fight: the two doors to the one
driver disagreed on whether the guards are stated. Every parameter is now
the caller's to state.
"""
from __future__ import annotations

import inspect

from kirby_combat.loop.run import run_encounter


def test_no_parameter_of_run_encounter_has_a_default():
    defaulted = [name for name, p in inspect.signature(run_encounter).parameters.items()
                 if p.default is not inspect.Parameter.empty]
    assert defaulted == []
