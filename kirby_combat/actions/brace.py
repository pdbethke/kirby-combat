"""Brace: steadying a Ranged attack (6E2 p.60), a Zero Phase Action (6E2 p.23).

WHAT IT DOES (6E2 p.60):
* +2 OCV whose only use is to cancel Range Modifier penalties: it can bring
  the Range Modifier up to 0 and no further (`apply_brace_to_range_modifier`).
  Folded wherever a Range Modifier reaches an Attack Roll: the attack door
  (`actions/recording._fold_session_cvs`, through `attacker_deltas`, which
  the object Attack Roll `actions/object_attack` folds too; RULING F1), the Area aim against a point
  (`actions/area_attack._aim`, which does not take the door), and placing a
  power at a point, i.e. an Image, a Darkness field or a Barrier
  (`loop/resolvers._placement_range_modifier`).
* 1/2 DCV while braced (6E2 p.60; the DCV table, 6E2 p.37): a
  `cv_modifiers` source, so it folds with every other halving the one way.
* A Ranged weapon's STR Minimum is 5 less while braced (6E2 p.60, p.199).
  MONEY-only scope RULING (Peter, 2026-12-03): read only through
  `money_gear.str_minimum_deltas`' existing MONEY gate.

WHEN IT IS OFFERED (`brace_offers`): his menu holds a Ranged attack he can
make without moving (a shot at an object counts, RULING F1), he has not moved this Phase, and he is not already
braced. A Zero Phase Action (6E2 p.23) at the start of his Phase, so his
Attack Action follows in the same Phase (`action_time.KIND_TIMES`).

HOW LONG IT HOLDS. RULING (controller, 2026-12-03): until he moves or is
Stunned. 6E2 p.60 names being Stunned; moving ends it because bracing means
keeping still (our reading of p.60). It holds across Phases, so a Set after
it combines with it as p.60 allows. Cost if wrong: a man keeps a Brace
across Phases.

THE RULE AND THE RECORD. `braced` is the rule, folded off the log alone:
his latest `Braced`, with no `BraceLost` after it, and NO ROW AFTER IT that
moved him (`is_a_move`) or Stunned him (`statuses.stun_lands`, the same SET
edge `_is_stunned` folds). Both legs scan the log after the `Braced`, never
a present-tense state, so a Stun that has since worn off (6E2 p.105) still
ended it. The Brace is therefore gone from the row that ended it on, on
every path, whether or not any `BraceLost` was written. `record_brace_lost`
is the one emitter of the record: at every Phase exit
(`loop/run._phase_result`, beside `record_status_changes`) it writes
`BraceLost(cause)` for each recorded Brace the rule has ended. The record
changes no answer. One emitter rather than one per writer, because a Stun
has two set sources and one (a coordinated strike's pooled STUN,
`coordination`) is a derivation with no write point to hang a row on.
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
#: Why a Brace ended: "stunned" (6E2 p.60); "moved" (RULING, controller,
#: 2026-12-03, on our reading of p.60 that bracing means keeping still).
MOVED, STUNNED = "moved", "stunned"
LOST_CAUSES = (MOVED, STUNNED)

#: 6E2 p.60: +2 OCV, good only against Range Modifier penalties.
_RANGE_OFFSET_BONUS = 2
#: 6E2 p.60: 1/2 DCV while braced (halved as the DCV table does, 6E2 p.37).
_DCV_FACTOR = 0.5


def apply_brace_to_range_modifier(range_modifier: int) -> int:
    """A Range Modifier (≤ 0) with the Brace's +2 against it (6E2 p.60).

    The bonus is good only against Range penalties, so it can bring the
    modifier up to 0 and never above:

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


def is_a_move(evt, combatant_id: str) -> bool:
    """THE ONE DEFINITION of "he moved" for a Brace: a `MovementResolved` of
    his that lands him somewhere (``to_pos`` set). A row with no destination
    records a move that chose none and moved nobody (`MovementResolved`'s
    own docstring), so it is not one. Used by `_ended_by` and the offer's
    "not after moving this Phase"."""
    return (getattr(evt, "kind", None) == "MovementResolved"
            and evt.combatant_id == combatant_id
            and evt.to_pos is not None)


def _ended_by(session: CombatSession, combatant_id: str, since: int) -> str | None:
    """What first ended the Brace recorded at log index ``since``, or None,
    scanning only the rows after it: a move of his ("moved"; RULING,
    controller, 2026-12-03), or a row that Stunned him ("stunned", 6E2
    p.60; the SET edge is `statuses.stun_lands`)."""
    from kirby_combat.statuses import stun_lands

    con = int(session.combatants[combatant_id].combat_stats().con)
    for evt in session.event_log[since + 1:]:
        if is_a_move(evt, combatant_id):
            return MOVED
        if stun_lands(session, combatant_id, evt, con=con):
            return STUNNED
    return None


def braced(session: CombatSession, combatant_id: str) -> bool:
    """Is he braced now (6E2 p.60)? Folded off the log; see the module
    docstring for when it ends."""
    since = _standing_brace(session, combatant_id)
    return since is not None and _ended_by(session, combatant_id, since) is None


# ---------------------------------------------------------------------------
# What it does
# ---------------------------------------------------------------------------

def range_ocv_delta(session: CombatSession, attacker_id: str,
                    range_modifier: int) -> int:
    """The OCV a braced attacker gets back from ``range_modifier`` (6E2
    p.60): 0 when he is not braced or there is nothing to offset."""
    if not braced(session, attacker_id):
        return 0
    return apply_brace_to_range_modifier(range_modifier) - range_modifier


def brace_cv_modifiers(session: CombatSession, combatant_id: str) -> dict[str, float]:
    """1/2 DCV while braced (6E2 p.60; DCV table 6E2 p.37). A
    `cv_modifiers._CV_MODIFIER_SOURCES` entry, in any fight."""
    return {"dcv_factor": _DCV_FACTOR} if braced(session, combatant_id) else {}


# ---------------------------------------------------------------------------
# The offer
# ---------------------------------------------------------------------------

#: The single shot at an object (RULING F1; `_a_steady_shot`).
_AT_AN_OBJECT = "attack_construct"

#: Offers that move him as part of the attack (a Half Move and a strike, a
#: velocity attack at the end of a move). A Brace before one is spent by the
#: move it carries (RULING, controller, 2026-12-03), so it does not count as
#: a shot he could steady.
_MOVES_WITH_THE_ATTACK = frozenset({
    "move_strike", "reposition_strike", "move_by", "move_through",
})


def _moved_this_phase(session: CombatSession, combatant_id: str) -> bool:
    """Has he moved this Phase (`is_a_move`, the one definition)?"""
    from kirby_combat.pre_attacks.in_the_phase import _in_this_phase

    return any(is_a_move(e, combatant_id)
               for e in _in_this_phase(session, combatant_id))


def _a_steady_shot(action: LegalAction, *, session: CombatSession,
                   actor_id: str) -> bool:
    """A Ranged ATTACK he can make standing still (6E2 p.60).

    RULING (Peter, 2026-12-04), on 6E2 p.60: Brace steadies an attack, a
    power that hurts or hampers a target (a Blast, a Killing attack, a
    Flash, an Entangle, a Drain), and nothing else: not raising a Barrier,
    not a Ranged Aid or Healing, though each is rolled at range. Whether an
    offer attacks a man is the engine's existing kind taxonomy,
    `defences.threatens_a_man` (a kind filed in neither set raises there,
    so a new kind cannot slip through either way).

    Ranged: an `AttackPower` view states `is_ranged`; a Flash, Entangle or
    Adjustment Power offer carries the build's own power, ranged when the
    cost engine gives it a range (`actions.adjust.range_m` > 0, the reading
    the Adjustment offers already make; mental powers, range LOS, are not).
    An offer with no view is no attack at all, and one that moves him
    spends the Brace (`_MOVES_WITH_THE_ATTACK`).

    RULING F8 (controller, 2026-12-05): an attack that takes no Range
    Modifier (Line Of Sight, 6E1 p.344, or bought No Range Modifier) has
    nothing for the +2 to cancel, so it steadies nothing and he would pay
    1/2 DCV for it, UNLESS a STR Minimum bites on it now
    (`money_gear.str_minimum_deltas` not (0, 0): MONEY gear he is short of
    STR for), when the Brace's -5 STR Minimum (6E2 p.60, p.199) is its gain.
    Asked for the offer's own shots: an Autofire offer's burst, else one.
    """
    from kirby_combat.actions.adjust import range_m
    from kirby_combat.defences import threatens_a_man
    from kirby_combat.models import AttackPower

    view = action._attack_view
    if view is None or action.kind in _MOVES_WITH_THE_ATTACK:
        return False
    # RULING F1 (controller, 2026-12-05): a shot at an object is an Attack
    # Action at range too (6E2 p.60), and it now makes an Attack Roll with
    # the Range Modifier on it (6E2 p.170, `actions/object_attack`), so a
    # Brace steadies it. `attack_construct` is filed with the offers that
    # threaten no man (`defences.NON_THREAT_KINDS`), which is true and is
    # not the question here.
    if not (threatens_a_man(action.kind) or action.kind == _AT_AN_OBJECT):
        return False
    if isinstance(view, AttackPower):
        if not view.is_ranged:
            return False
        if view.no_range_modifier or view.line_of_sight:
            from kirby_combat.loop.autofire_resolvers import (
                AUTOFIRE, AUTOFIRE_SPRAY, offered_shots,
            )
            from kirby_combat.money_gear import str_minimum_deltas

            # The offer's own shots, as the attack door asks them
            # (`attack.shots_fired`): a burst keeps Autofire's +5 STR
            # Minimum that one shot takes off (6E2 p.199).
            shots = (offered_shots(action)
                     if action.kind in (AUTOFIRE, AUTOFIRE_SPRAY) else 1)
            return str_minimum_deltas(session, actor_id, view,
                                      shots=shots) != (0, 0)
        return True
    from kirby_combat.actions.adjust import line_of_sight

    # A Flash, Entangle or Drain bought Line Of Sight has no metres
    # (`range_m` 0) and no Range Modifier: nothing to steady (F8).
    return range_m(view) > 0 and not line_of_sight(view)


def brace_offers(session: CombatSession, actor: Any,
                 menu: Iterable[LegalAction]) -> list[LegalAction]:
    """One Brace offer (6E2 p.60), when the menu holds a Ranged attack he
    can make without moving, he has not moved this Phase, and he is not
    already braced. Read off the menu, as `half_move_offers` is, so a gun he
    cannot fire now (empty, withheld) is not one he braces for."""
    from kirby_combat.enumeration import LegalAction

    if not any(_a_steady_shot(a, session=session, actor_id=actor.id)
               for a in menu):
        return []
    if braced(session, actor.id) or _moved_this_phase(session, actor.id):
        return []
    return [LegalAction(
        action_id=BRACE, kind=BRACE, target_id=None,
        power_xmlid=None, power_name=None,
        summary=("BRACE: a Zero Phase Action, then fire (6E2 p.23). +2 OCV "
                 "that can cancel Range penalties down to 0, 1/2 DCV, until "
                 "you move or are Stunned (6E2 p.60)"),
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
    """Brace (6E2 p.60). See the module docstring."""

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
