"""Brace: steadying a Ranged attack (6E2 p.62), a Zero Phase Action (6E2 p.25).

WHAT IT DOES (6E2 p.62):
* +2 OCV that only offsets the Range Modifier: it never makes the Range
  Modifier positive (`apply_brace_to_range_modifier`). Folded at the attack
  door (`actions/recording._fold_session_cvs`) and at the Area aim
  (`loop/resolvers._placement_range_modifier`), the two places a Range
  Modifier reaches an Attack Roll.
* 1/2 DCV while braced (6E2 p.62; the DCV table, 6E2 p.39): a
  `cv_modifiers` source, so it folds with every other halving the one way.
* RULING (Peter, 2026-12-03): a Ranged money weapon's STR Minimum is 5 less
  while braced (6E2 p.62, p.201). MONEY fights only, through
  `money_gear.str_minimum_deltas`' existing gate.

WHEN IT IS OFFERED (`brace_offers`): he has a Ranged attack on his menu,
has not moved this Phase, and is not already braced. A Zero Phase Action
(6E2 p.25) at the start of his Phase, so his Attack Action follows in the
same Phase (`action_time.KIND_TIMES`).

HOW LONG IT HOLDS. RULING (controller, 2026-12-03): until he moves or is
Stunned. 6E2 p.62 names being Stunned; moving ends it because he stands
still to Brace. It holds across Phases, so a Set after it combines with it
as p.62 allows. Cost if wrong: a man keeps a Brace across Phases.

THE RULE AND THE RECORD. `braced` is the rule, folded off the log: his
latest `Braced`, with no `BraceLost`, no `MovementResolved` of his after
it, and him not Stunned (`statuses.stunned_or_recovering_for`). So the
Brace is gone the instant he moves or is Stunned, on every path, before any
row says so. `record_brace_lost` is the one emitter of the record: at every
Phase exit (`loop/run._phase_result`, beside `record_status_changes`) it
writes `BraceLost(cause)` for each recorded Brace the rule has ended. One
emitter rather than one per writer, because a Stun has two set sources and
one of them (a coordinated strike's pooled STUN, `coordination`) is a
derivation with no write point to hang the row on. The same rule-versus-
record shape as `status_emission`.
"""
from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from kirby_combat.session.combat_session import CombatSession
from kirby_combat.session.events import (
    Braced,
    BraceLost,
    make_author_combatant,
    make_author_engine,
)

if TYPE_CHECKING:
    from kirby_combat.enumeration import LegalAction

#: The offer's kind.
BRACE = "brace"
#: Why a Brace ended: "stunned" (6E2 p.62); "moved" (RULING, controller,
#: 2026-12-03: he stands still to Brace).
MOVED, STUNNED = "moved", "stunned"
LOST_CAUSES = (MOVED, STUNNED)

#: 6E2 p.62: +2 OCV that only offsets the Range Modifier.
_RANGE_OFFSET_BONUS = 2
#: 6E2 p.62: 1/2 DCV while braced (halved as the DCV table does, 6E2 p.39).
_DCV_FACTOR = 0.5


def apply_brace_to_range_modifier(range_modifier: int) -> int:
    """A Range Modifier (≤ 0) with the Brace's +2 against it (6E2 p.62).

    The bonus only offsets the Range Modifier, so it can bring it to 0 and
    never above:

        -3 → -1,  -1 → 0,  0 → 0
    """
    return min(0, range_modifier + _RANGE_OFFSET_BONUS)


# ---------------------------------------------------------------------------
# The rule: is he braced now
# ---------------------------------------------------------------------------

def _standing_brace(session: CombatSession, combatant_id: str) -> int | None:
    """The log index of his latest `Braced` that no `BraceLost` has ended,
    or None. The RECORD's answer; `braced` adds the rule's."""
    log = session.event_log
    for index in range(len(log) - 1, -1, -1):
        evt = log[index]
        kind = getattr(evt, "kind", None)
        if kind not in ("Braced", "BraceLost"):
            continue
        if getattr(evt, "combatant_id", None) != combatant_id:
            continue
        return index if kind == "Braced" else None
    return None


def _ended_by(session: CombatSession, combatant_id: str, since: int) -> str | None:
    """What has ended the Brace recorded at log index ``since``, or None:
    a move of his after it ("moved"; RULING, controller, 2026-12-03), or
    being Stunned ("stunned", 6E2 p.62)."""
    from kirby_combat.statuses import stunned_or_recovering_for

    for evt in session.event_log[since + 1:]:
        if (getattr(evt, "kind", None) == "MovementResolved"
                and getattr(evt, "combatant_id", None) == combatant_id
                and getattr(evt, "to_pos", None) is not None):
            return MOVED
    if stunned_or_recovering_for(session, combatant_id):
        return STUNNED
    return None


def braced(session: CombatSession, combatant_id: str) -> bool:
    """Is he braced now (6E2 p.62)? Folded off the log; see the module
    docstring for when it ends."""
    since = _standing_brace(session, combatant_id)
    return since is not None and _ended_by(session, combatant_id, since) is None


# ---------------------------------------------------------------------------
# What it does
# ---------------------------------------------------------------------------

def range_ocv_delta(session: CombatSession, attacker_id: str,
                    range_modifier: int) -> int:
    """The OCV a braced attacker gets back from ``range_modifier`` (6E2
    p.62): 0 when he is not braced or there is nothing to offset."""
    if not braced(session, attacker_id):
        return 0
    return apply_brace_to_range_modifier(range_modifier) - range_modifier


def brace_cv_modifiers(session: CombatSession, combatant_id: str) -> dict[str, float]:
    """1/2 DCV while braced (6E2 p.62; DCV table 6E2 p.39). A
    `cv_modifiers._CV_MODIFIER_SOURCES` entry, in any fight."""
    return {"dcv_factor": _DCV_FACTOR} if braced(session, combatant_id) else {}


# ---------------------------------------------------------------------------
# The offer
# ---------------------------------------------------------------------------

def _moved_this_phase(session: CombatSession, combatant_id: str) -> bool:
    from kirby_combat.pre_attacks.in_the_phase import _in_this_phase

    return any(getattr(e, "kind", None) == "MovementResolved"
               and getattr(e, "combatant_id", None) == combatant_id
               for e in _in_this_phase(session, combatant_id))


def brace_offers(session: CombatSession, actor: Any,
                 menu: Iterable[LegalAction]) -> list[LegalAction]:
    """One Brace offer (6E2 p.62), when the menu holds a Ranged attack he
    could steady, he has not moved this Phase (he stands still to Brace),
    and he is not already braced. Read off the menu, as `half_move_offers`
    is, so a gun he cannot fire now (empty, withheld) is not one he braces
    for."""
    from kirby_combat.enumeration import LegalAction

    if not any(getattr(getattr(a, "_attack_view", None), "is_ranged", False)
               for a in menu):
        return []
    if braced(session, actor.id) or _moved_this_phase(session, actor.id):
        return []
    return [LegalAction(
        action_id=BRACE, kind=BRACE, target_id=None,
        power_xmlid=None, power_name=None,
        summary=("BRACE: a Zero Phase Action, then fire (6E2 p.25). +2 OCV "
                 "against the Range Modifier only, 1/2 DCV, until you move "
                 "or are Stunned (6E2 p.62)"),
    )]


# ---------------------------------------------------------------------------
# The events
# ---------------------------------------------------------------------------

def record_brace_lost(session: CombatSession) -> CombatSession:
    """THE ONE EMITTER of `BraceLost`: for each recorded Brace the rule has
    ended (a move, or a Stun), one row naming why. A second call over the
    same session writes nothing."""
    from kirby_combat.session.apply import apply_event

    for combatant_id in sorted(session.combatants):
        since = _standing_brace(session, combatant_id)
        if since is None:
            continue
        cause = _ended_by(session, combatant_id, since)
        if cause is None:
            continue
        session = apply_event(session, BraceLost(
            id=str(uuid.uuid4()), session_id=session.id,
            sequence=len(session.event_log) + 1,
            timestamp=datetime.now(UTC), author=make_author_engine(),
            combatant_id=combatant_id, cause=cause,
        ))
    return session


class Brace:
    """Brace (6E2 p.62). See the module docstring."""

    name: str = BRACE

    @staticmethod
    def declare(session: CombatSession,
                combatant_id: str) -> tuple[CombatSession, Braced]:
        """He Braces: one `Braced` row."""
        from kirby_combat.session.apply import apply_event

        evt = Braced(
            id=str(uuid.uuid4()), session_id=session.id,
            sequence=len(session.event_log) + 1,
            timestamp=datetime.now(UTC),
            author=make_author_combatant(combatant_id),
            combatant_id=combatant_id,
        )
        return apply_event(session, evt), evt
