"""Grab — Attack Roll at -1 OCV / -2 DCV; grabbed status tracked via event log scan.

Per 6E2 p67 §USING GRAB and the maneuver table on p62:
    - Performing a Grab requires a successful Attack Roll at -1 OCV.
      The grabber is also at -2 DCV while holding the grabbed character.
    - The STR-vs-STR contest is for the ESCAPE attempt, not the initial grab.
    - Half-phase action.
    - Successful grab tags the victim as "grabbed by attacker_id".
    - Escape: on the victim's phase, opposed STR — escaper wins iff
      escaper_str > grabber_str (grabber wins ties).

This module tracks grab state by scanning ActionResolved events whose
result_payload has type in {"grab", "grab_escape"}.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from kirby_combat.session.combat_session import CombatSession
from kirby_combat.session.events import (
    ActionDeclared, ActionResolved, make_author_combatant,
)


#: The row type that ends a hold from the GRABBER's side (a Throw lets go of
#: the man it throws). `Grab.is_grabbed` folds it beside `grab_escape`.
RELEASED = "grab_release"


#: What is left of the escaper's Phase after each `Grab.escape_outcome`
#: (6E2 p.126): keeps his whole Phase to act; is loose, but does nothing more that
#: Phase; and held, his Phase gone.
GRAB_ESCAPE_REGAINED = {"free_acting": "full", "free_spent": "none", "held": "none"}


@dataclass
class GrabResult:
    success: bool
    attacker_id: str
    target_id: str
    attacker_str: int
    target_str: int
    # To-hit details for the initial Grab Attack Roll (per 6E2 p67).
    # Only meaningful when supplied by declare_and_resolve callers; defaults
    # exist for back-compat with code that doesn't yet pass roll info.
    effective_ocv: int = 0
    effective_dcv: int = 0
    attack_roll: int = 0
    hit: bool = False


def _body_of(roller, dice: int) -> int:
    """Normal Damage BODY from `dice` d6 (6E2 p.66 counts BODY, not pips).

    Delegates the per-die rule to the resolver's own
    `_body_for_normal_die` rather than restating 1/2-5/6 here, so a
    struggle and an attack cannot come to disagree about what a die is
    worth.
    """
    from kirby_combat.resolution.damage import _body_for_normal_die

    if dice <= 0:
        return 0
    return sum(_body_for_normal_die(v) for v in roller.roll_dice(dice, 6))


#: 6E2 p.66 (the maneuver table, p.62): a Grab is an Attack Roll at -1 OCV.
#: An ADDITION, folded before any halving (RULING F14).
GRAB_OCV_MODIFIER = -1
#: The same table: the man attempting a Grab is at -2 DCV. If he misses he
#: stays there until his next Phase; if he takes hold, the hold's 1/2 DCV
#: REPLACES it (6E2 codex p.68's worked example: DCV 8 -> 6 on a miss, 4 on
#: a hit, not 3).
GRAB_DCV_MODIFIER = -2


class Grab:
    name: str = "grab"

    # ------------------------------------------------------------------ declare
    @staticmethod
    def declare_and_resolve(
        session: CombatSession,
        *,
        attacker_id: str,
        target_id: str,
        attacker_str: int,
        target_str: int,
        effective_ocv: int,
        effective_dcv: int,
        attack_roll: int,
        blocked: bool,
    ) -> tuple[CombatSession, GrabResult]:
        """Apply a grab attempt. Emits ActionDeclared + ActionResolved events.

        Per 6E2 p.66-67 (and the maneuver table on p.62), Grab requires a
        successful Attack Roll at -1 OCV.

        Args:
            effective_ocv / effective_dcv: the two CVs AS THE ROLL USES THEM,
                already folded -- the maneuver's -1 OCV with every other
                addition, the fight's conditions and any Grab already in
                progress, halved once (RULING F14). The loop's resolver gets
                them from the attack door's own fold (`resolvers._resolve_grab`).
                This used to take the sheet's OCV and DCV and subtract the
                -1 here, after any halving, and with no condition at all: a
                Stunned man was grabbed at his full DCV (size-rereview3.md B4).
            attack_roll: Sum of the attacker's 3d6 to-hit roll.
            blocked: the target's standing Block stopped it (6E2 codex p.59:
                a Block works against Grabs). A blocked Grab takes no hold
                whatever the roll; required, since only the caller rolled
                the Block.
            attacker_str / target_str: STR values stored on the result for
                later escape resolution. They do NOT determine grab success.

        Returns (new_session, result). The grab succeeds iff
        (effective_OCV + 11 - attack_roll) >= effective_DCV.
        """
        from kirby_combat.actions.martial_arts import MANEUVER_DCV_DELTA
        from kirby_combat.session.apply import apply_event

        margin = (effective_ocv + 11 - attack_roll) - effective_dcv
        hit = (not blocked) and margin >= 0
        success = hit  # Grab succeeds on a successful Attack Roll.

        result = GrabResult(
            success=success,
            attacker_id=attacker_id, target_id=target_id,
            attacker_str=attacker_str, target_str=target_str,
            effective_ocv=effective_ocv,
            effective_dcv=effective_dcv,
            attack_roll=attack_roll,
            hit=hit,
        )

        now = datetime.now(timezone.utc)
        declared = ActionDeclared(
            id=str(uuid.uuid4()),
            session_id=session.id,
            sequence=len(session.event_log) + 1,
            timestamp=now,
            author=make_author_combatant(attacker_id),
            combatant_id=attacker_id,
            action_type="grab",
            targets=[target_id],
            parameters={
                "attacker_str": attacker_str,
                "target_str": target_str,
                "effective_ocv": effective_ocv,
                "effective_dcv": effective_dcv,
                "attack_roll": attack_roll,
            },
        )
        s = apply_event(session, declared)

        resolved = ActionResolved(
            id=str(uuid.uuid4()),
            session_id=session.id,
            sequence=len(s.event_log) + 1,
            timestamp=now,
            author=make_author_combatant(attacker_id),
            declaration_event_id=declared.id,
            result_payload={
                "type": "grab",
                "success": success,
                "attacker_id": attacker_id,
                "target_id": target_id,
                "attacker_str": attacker_str,
                "target_str": target_str,
                "effective_ocv": effective_ocv,
                "effective_dcv": effective_dcv,
                "attack_roll": attack_roll,
                "hit": hit,
                "blocked": bool(blocked),
                # THE GRABBER'S -2 DCV (6E2 codex p.58, p.68): on a miss it
                # stands until his next Phase, folded at every attack on him
                # by `martial_arts.maneuver_dcv_delta`; on a hold the hold's
                # 1/2 DCV (`grappling.grab_cv`) replaces it, so 0 here.
                MANEUVER_DCV_DELTA: 0 if success else GRAB_DCV_MODIFIER,
            },
        )
        s = apply_event(s, resolved)
        return s, result

    # ------------------------------------------------------------------ escape
    #: Breaking out hurts nobody. 6E2 p.66 and Western Hero p.104 both
    #: say so in the same words: neither man takes any damage. Named so a reader
    #: does not have to infer it from the absence of a damage field.
    escape_deals_damage = False

    @staticmethod
    def escape_dice(str_value: int) -> int:
        """Dice in a break-out contest: 6E2 p.66, "1d6 for each 5 STR"."""
        return max(0, int(str_value) // 5)

    @staticmethod
    def escape_outcome(*, escaper_body: int, grabber_body: int) -> str:
        """Who wins the struggle, and what it cost.

        THREE STATES, not two. Western Hero p.104: a victim who rolls more BODY
        than the grabber is free but does nothing else that Phase; one who
        rolls double is free at no time cost and keeps his whole Phase.

        6E2 p.66 gives ties to the grabber: on a higher grabber total or a tie,
        the victim stays held.

        Returns "held" | "free_spent" | "free_acting".
        """
        if escaper_body <= grabber_body:
            return "held"
        # `>=` and not `>`: a grabber who rolls nothing at all has been
        # beaten outright, and `0 >= 2*0` must read as a clean break
        # rather than a narrow one.
        if escaper_body >= 2 * grabber_body:
            return "free_acting"
        return "free_spent"

    @staticmethod
    def escape(
        session: CombatSession,
        *,
        escaper_id: str,
        escaper_str: int,
        grabber_str: int,
        roller,
    ) -> tuple[CombatSession, GrabResult]:
        """Attempt to escape a grab. Emits action_type="grab_escape" events.

        Raises ValueError if escaper isn't currently grabbed. Both roll 1d6
        per 5 STR and count BODY; the escaper wins on more, the grabber on a
        tie (6E2 p.66). ``roller`` is the fight's dice, required.
        """
        from kirby_combat.session.apply import apply_event

        is_g, grabber_id = Grab.is_grabbed(session, escaper_id)
        if not is_g:
            raise ValueError(f"{escaper_id} is not grabbed; cannot escape")

        # A CONTEST, NOT A COMPARISON. This read `escaper_str >
        # grabber_str`, so a STR 20 man always escaped a STR 10 man and a
        # STR 10 man never escaped a STR 11 one. 6E2 p.66: both roll 1d6
        # per 5 STR and count BODY, which is why a weaker man can get
        # lucky -- the whole reason the book rolls.
        #
        # The fight's dice, required (fix round 1, review I2): with none
        # this fell back to comparing STR, the very reading the contest
        # replaced, and now it refuses by name.
        from kirby_combat.fight_dice import owed

        dice = owed(roller, "the Grab escape roll (6E2 p.66)")
        escaper_body = _body_of(dice, Grab.escape_dice(escaper_str))
        grabber_body = _body_of(dice, Grab.escape_dice(grabber_str))
        outcome = Grab.escape_outcome(
            escaper_body=escaper_body, grabber_body=grabber_body)
        success = outcome != "held"
        result = GrabResult(
            success=success,
            attacker_id=grabber_id or "",
            target_id=escaper_id,
            attacker_str=grabber_str,
            target_str=escaper_str,
        )

        now = datetime.now(timezone.utc)
        declared = ActionDeclared(
            id=str(uuid.uuid4()),
            session_id=session.id,
            sequence=len(session.event_log) + 1,
            timestamp=now,
            author=make_author_combatant(escaper_id),
            combatant_id=escaper_id,
            action_type="grab_escape",
            targets=[grabber_id or ""],
            parameters={"escaper_str": escaper_str, "grabber_str": grabber_str},
        )
        s = apply_event(session, declared)

        resolved = ActionResolved(
            id=str(uuid.uuid4()),
            session_id=session.id,
            sequence=len(s.event_log) + 1,
            timestamp=now,
            author=make_author_combatant(escaper_id),
            declaration_event_id=declared.id,
            result_payload={
                "type": "grab_escape",
                "success": success,
                "escaper_id": escaper_id,
                "grabber_id": grabber_id,
                "escaper_str": escaper_str,
                "grabber_str": grabber_str,
                # The three-way result, so the time it took (6E2 p.126) is
                # read off the record (`action_time.breakout_time`).
                "outcome": outcome,
            },
        )
        s = apply_event(s, resolved)
        return s, result

    # ------------------------------------------------------------------ is_grabbed
    @staticmethod
    def is_grabbed(
        session: CombatSession, combatant_id: str,
    ) -> tuple[bool, Optional[str]]:
        """Scan the event log for the most recent grab/escape pair affecting
        this combatant. Returns (True, grabber_id) if currently grabbed,
        (False, None) otherwise.
        """
        grabber: Optional[str] = None
        for evt in session.event_log:
            if evt.kind != "ActionResolved":
                continue
            payload = getattr(evt, "result_payload", None) or {}
            ptype = payload.get("type")
            if (
                ptype == "grab"
                and payload.get("target_id") == combatant_id
                and payload.get("success") is True
            ):
                grabber = payload.get("attacker_id")
            elif (
                ptype == "grab_escape"
                and payload.get("escaper_id") == combatant_id
                and payload.get("success") is True
            ):
                grabber = None
            elif ptype == RELEASED and payload.get("target_id") == combatant_id:
                # The grabber let go of him -- a Throw ends the hold, hit or
                # miss (6E2 p.84; `resolvers._throw_grabbed`).
                grabber = None
        return (grabber is not None, grabber)

    # ------------------------------------------------------------------ holding
    #: The grab row's key for a STR bonus that only helps hold on.
    HOLDING_STR_BONUS = "holding_str_bonus"

    @staticmethod
    def holding_str_bonus(session: CombatSession, combatant_id: str) -> int:
        """Extra STR the grab holding this combatant brings to his escape.

        6E2 p.94, Martial Grab: he gets extra STR that only helps him keep
        hold; it adds nothing to the damage of a squeeze or a throw. So it
        reaches the break-out contest and nothing else. 0 for a plain Grab, and
        for a man nobody is holding.

        Read off the SAME row `is_grabbed` folds, so the two can never
        disagree about which grab is current.
        """
        bonus = 0
        for evt in session.event_log:
            if evt.kind != "ActionResolved":
                continue
            payload = getattr(evt, "result_payload", None) or {}
            ptype = payload.get("type")
            if (ptype == "grab" and payload.get("target_id") == combatant_id
                    and payload.get("success") is True):
                bonus = int(payload.get(Grab.HOLDING_STR_BONUS) or 0)
            elif (ptype == "grab_escape"
                  and payload.get("escaper_id") == combatant_id
                  and payload.get("success") is True):
                bonus = 0
            elif ptype == RELEASED and payload.get("target_id") == combatant_id:
                bonus = 0
        return bonus
