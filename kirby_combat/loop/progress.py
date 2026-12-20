"""Did a step move the fight? The stalemate guard's one predicate.

It was private to `run.py` (`_something_happened`), so a caller stepping a
fight itself could only have the stalemate guard by copying it: a second
opinion on what counts as progress, held outside the engine. It is public
here so there is one: the guard in `run_encounter` asks it, and so may any
caller that steps a fight itself.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession


#: Events that mean something happened TO SOMEBODY, whatever the numbers
#: on them. Deliberately not `ActionResolved`: aiming, holding and
#: shuffling a Multipower all resolve cleanly and change nothing anybody
#: would notice.
PROGRESS_EVENTS = frozenset({
    "MovementResolved", "StatusChanged", "StatusEffectsChanged",
    "PresenceApplied", "EntangleApplied", "FlashApplied",
    "AdjustmentApplied", "ConstructDamaged",
    "LingeringAttackApplied", "EnvironmentalTriggered",
    "StandingAreaEstablished",
})

#: Events that mean something happened only when their numbers are not
#: zero: kind -> the fields that have to move. A man at full STUN takes a
#: free Post-Segment 12 Recovery of nothing every Turn (6E2 p.129), and
#: counting that as progress is what let a fight of two men aiming at each
#: other for forty Turns look busy: the wrap reset the stalemate counter
#: every twelve Segments. It only became visible when `run_phase` took
#: over the advance and those rows started arriving inside a Phase.
PROGRESS_IF_NONZERO = {
    "VitalsChanged": ("stun", "body", "end"),
    "RecoveryTaken": ("stun_recovered", "end_recovered"),
    "BleedingSuffered": ("body_lost", "stun_lost"),
}


def something_happened(before: CombatSession, after: CombatSession) -> bool:
    """Did the step from ``before`` to ``after`` move the fight at all?

    Reads the events the step ADDED (``after``'s log past ``before``'s
    length) rather than comparing state, because a Phase that hurt somebody
    and healed them back still happened.

    Damage is read off its own typed row (`VitalsChanged`), not out of
    `ActionResolved.result_payload`, so this asks the event that says a
    vital moved rather than parsing the one that says what was rolled.
    """
    return any(_moves(event) for event in after.event_log[len(before.event_log):])


def quiet_phases(session: CombatSession) -> int:
    """How many Phases have ended, at the tail of the fight's log, with nothing happening to
    anybody: the stalemate guard's count, read off the RECORD.

    A Phase is the log's run of events up to and including its ``PhaseSpent`` (a Phase of two
    Half Phase steps is one Phase: 6E2 p.18). Walking back from the end, each such run with no
    event `something_happened` would count is one quiet Phase; the first that moved somebody
    stops the count. Events after the last ``PhaseSpent`` (a Phase still going, the clock) that
    moved somebody make the count nought.

    WHY THE LOG, NOT A COUNTER (plan 3 Task 13, ruling N2). `run_encounter` used to keep the
    count in memory, so it began at nought in every call, and a fight a service drives a few
    Phases per call never stalemated however long it went nowhere. Read off the log, a fight
    run in many calls stalemates on the same Phase as the same fight run in one.
    """
    count = 0
    in_phase = False
    for event in reversed(session.event_log):
        if getattr(event, "kind", "") == "PhaseSpent":
            if in_phase:
                count += 1
            in_phase = True
        elif _moves(event):
            return count
    return count + int(in_phase)


def _moves(event) -> bool:
    """Does this one event mean something happened to somebody?"""
    kind = getattr(event, "kind", "")
    if kind in PROGRESS_EVENTS:
        return True
    fields = PROGRESS_IF_NONZERO.get(kind)
    return bool(fields and any(int(getattr(event, f, 0) or 0) for f in fields))


__all__ = ["PROGRESS_EVENTS", "PROGRESS_IF_NONZERO", "quiet_phases", "something_happened"]
