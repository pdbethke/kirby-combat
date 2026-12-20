"""`something_happened`: the stalemate guard's predicate, made public.

kirby-api's `/run` and the random fight could not have the stalemate guard
because this predicate was private (`run._something_happened`), and copying
it would have been a second opinion on what counts as progress. It is now
the one public predicate in `loop/progress.py`, and the guard in
`run_encounter` asks it. The guard's own tests (`test_stalemate_guard.py`)
are unchanged and pass through it.

Progress is something happening TO SOMEBODY, read off the events a step
added: damage, movement, a status landing, a Presence effect. An action
resolving is not progress (Setting your aim resolves cleanly), and a
vitals row whose numbers are all zero is not either (a free Post-Segment 12
Recovery of nothing).
"""
from __future__ import annotations

from types import SimpleNamespace

import kirby_combat.loop.run as run_module
from kirby_combat.loop import progress
from kirby_combat.loop.progress import something_happened


def _log(*kinds_and_fields):
    return [SimpleNamespace(kind=k, **f) for k, f in kinds_and_fields]


def _step(before, *added):
    return SimpleNamespace(event_log=before), SimpleNamespace(event_log=before + list(added))


def test_the_private_predicate_is_gone_not_kept_beside_the_public_one():
    assert not hasattr(run_module, "_something_happened")
    assert not hasattr(run_module, "_PROGRESS_EVENTS")
    # The guard reads the quiet Phases off the log (plan 3 Task 13), through the one module.
    assert run_module.quiet_phases is progress.quiet_phases


def test_a_step_that_added_nothing_is_not_progress():
    before, after = _step(_log(("MovementResolved", {})))
    assert something_happened(before, after) is False


def test_only_the_events_the_step_added_count():
    """A movement earlier in the log is not this step's progress."""
    earlier = _log(("MovementResolved", {}))
    before, after = _step(earlier, *_log(("ActionResolved", {}), ("PhaseSpent", {})))
    assert something_happened(before, after) is False


def test_movement_a_status_or_a_presence_effect_is_progress():
    for kind in ("MovementResolved", "StatusChanged", "PresenceApplied", "EntangleApplied"):
        before, after = _step([], *_log((kind, {})))
        assert something_happened(before, after) is True, kind


def test_a_vitals_row_counts_only_when_a_number_moved():
    before, after = _step([], *_log(("VitalsChanged", {"stun": 0, "body": 0, "end": 0})))
    assert something_happened(before, after) is False
    before, after = _step([], *_log(("VitalsChanged", {"stun": -7, "body": 0, "end": 0})))
    assert something_happened(before, after) is True


def test_a_recovery_of_nothing_is_not_progress():
    before, after = _step([], *_log(("RecoveryTaken", {"stun_recovered": 0, "end_recovered": 0})))
    assert something_happened(before, after) is False
    before, after = _step([], *_log(("RecoveryTaken", {"stun_recovered": 6, "end_recovered": 0})))
    assert something_happened(before, after) is True


def test_the_vocabulary_lives_in_one_module():
    assert "MovementResolved" in progress.PROGRESS_EVENTS
    assert "ActionResolved" not in progress.PROGRESS_EVENTS
    assert progress.PROGRESS_IF_NONZERO["VitalsChanged"] == ("stun", "body", "end")
