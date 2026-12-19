"""Did a step move the fight? The stalemate guard's one predicate.

It was private to `run.py` (`_something_happened`). kirby-api's two fight
loops wanted the stalemate guard and could not have it without copying the
predicate, which would have been a second opinion on what counts as
progress, held outside the engine. It is public here so there is one: the
guard in `run_encounter` asks it, and so may any caller that steps a fight
itself.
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
    for event in after.event_log[len(before.event_log):]:
        kind = getattr(event, "kind", "")
        if kind in PROGRESS_EVENTS:
            return True
        fields = PROGRESS_IF_NONZERO.get(kind)
        if fields and any(int(getattr(event, f, 0) or 0) for f in fields):
            return True
    return False


__all__ = ["PROGRESS_EVENTS", "PROGRESS_IF_NONZERO", "something_happened"]
