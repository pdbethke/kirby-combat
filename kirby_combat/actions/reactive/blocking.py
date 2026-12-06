"""A standing Block meeting the blow it was raised against (6E2 p.57-58).

THE BLOCK USED TO STOP NOTHING. `Block.resolve` rolled the contest and
`resolve_block_in_session` wrote it down, and the attack path never asked:
a man could Block, win, and take the punch anyway. The `block` resolver rolled
its contest in the blocker's own Phase against the attacker's BARE OCV, with no
attack in the air at all, so the roll was against nothing and stopped nothing.

6E2 p.57 puts the roll where the attack is: a Block is declared before the
attacker rolls, and is an Attack Roll against the attacker's OCV (not DCV) as
his attack modifies it. So a Block is DECLARED (on his Phase, or by Aborting to
it, `loop/reactions.py`) as an `AbortDeclared(to_action="block")`, and it is
ROLLED here, from the attack door, when a hand-to-hand blow arrives:

* a successful Block stops the attack: no damage, no Knockdown, no Knockback
  (6E2 p.57) --- the door records the attack as stopped.
* a missed Block does not mean the attack hits him; the attacker must still
  make his own Attack Roll --- the door carries on.
* 6E2 p.58: a man who has Blocked may Block further attacks on him, from the
  same man or others, until his next Phase, each at a cumulative -2; once he
  misses a Block he can Block nothing further.
* 6E2 p.57: a Block works against Ranged attacks only if the GM allows it ---
  only hand-to-hand attacks are Blocked here.
* 6E2 p.58: as a rule he cannot Block an attack he cannot perceive --- the
  engine's one perception predicate decides.

The CV bonuses of a Block "are general ones" (6E2 p.57): `block_dcv_bonus`
is folded onto every attack at the door, the way `Dodge.dcv_bonus` is. A
bought Martial Block supplies both numbers (`actions/reactive/martial.py`).

NOT MODELLED: 6E2 p.58's optional -1 to -3 for an unarmed Block against a
weapon, shields and Off-Hand Defense (each a GM option the engine has no
campaign switch for), and Blocking for someone else at -2.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from kirby_combat.actions.reactive.block import BlockResult
from kirby_combat.actions.reactive.martial import block_maneuver

if TYPE_CHECKING:
    from kirby_combat.models import AttackInput
    from kirby_combat.session.combat_session import CombatSession
    from kirby_combat.template import CombatTemplate

#: 6E2 p.58: each further Block is at a further -2.
ADDITIONAL_BLOCK_PENALTY = -2

#: The ``to_action`` an Abort or a declared Block records.
BLOCK = "block"


def standing_block_id(session: "CombatSession", combatant_id: str) -> str | None:
    """The id of the `AbortDeclared` his current Block stands on, or None.

    The window on the timeline says whether a Block is standing (it closes
    when his next Phase is spent, 6E2 p.22, until the Phase after his next
    one); the declaration's id is what each roll against it is recorded
    under, so the cumulative penalty can be counted off the log.
    """
    window = session.timeline.aborts.get(combatant_id)
    if window is None or window.to_action != BLOCK:
        return None
    for event in reversed(session.event_log):
        if (getattr(event, "kind", "") == "AbortDeclared"
                and event.combatant_id == combatant_id):
            return event.id
    raise ValueError(
        f"{combatant_id!r} has a Block window on the timeline and no "
        "AbortDeclared in the log that opened it"
    )


def blocks_rolled(session: "CombatSession", declaration_id: str) -> list[dict[str, Any]]:
    """Every Block roll made against one declaration, oldest first."""
    out: list[dict[str, Any]] = []
    for event in session.event_log:
        payload = getattr(event, "result_payload", None)
        if (isinstance(payload, dict) and payload.get("kind") == BLOCK
                and getattr(event, "declaration_event_id", None) == declaration_id):
            out.append(payload)
    return out


def block_dcv_bonus(session: "CombatSession", combatant_id: str) -> int:
    """The DCV his standing Block gives against every attack (6E2 p.57).

    +0 for the plain maneuver; a Martial Block's DCV column (+2 on 6E2
    p.91's table) when he bought one.
    """
    if standing_block_id(session, combatant_id) is None:
        return 0
    return block_maneuver(session.combatants[combatant_id]).dcv


def block_ocv(session: "CombatSession", blocker_id: str, attacker_id: str, *,
              blocks_before: int) -> int:
    """The OCV his Block is rolled at against ``attacker_id`` (6E2 p.57):
    his own OCV with his Block maneuver's OCV (a Martial Block's +2, 6E2
    p.91) and 6E2 p.58's -2 for each Block he has already rolled, folded
    WITH the fight's conditions and the Grab, in the book's order (RULING
    F14, `cv_modifiers.folded_ocv`): the maneuver is an addition, so it
    comes before the one halving.

    ``blocks_before`` has no default: the first Block and the third are
    different rolls, and only the caller knows which this is. The roll
    (`try_block`) and its price (`odds.block_chance`) both read this.
    """
    from kirby_combat.cv_modifiers import folded_ocv
    from kirby_combat.sense_penalties import HTH

    return folded_ocv(
        session, blocker_id, against=attacker_id, combat_type=HTH,
        additions=[block_maneuver(session.combatants[blocker_id]).ocv,
                   ADDITIONAL_BLOCK_PENALTY * int(blocks_before)])


def try_block(
    session: "CombatSession", attack: "AttackInput", template: "CombatTemplate",
    *, combat_type: str, roller,
) -> tuple["CombatSession", BlockResult | None]:
    """Roll the target's standing Block against this attack, if it can apply.

    Returns the session with the roll recorded (an ``ActionResolved`` of
    kind ``"block"`` under his declaration, plus 6E2 p.58's
    ``BlockPriorityGained`` on a success) and the result --- or the session
    untouched and ``None`` when no Block applies to this attack.

    ``attack`` must be the attack AS IT WILL BE ROLLED --- every per-fight
    condition already folded on --- because the Block is rolled against
    the attacker's OCV as his attack modifies it.
    """
    from kirby_combat.actions.recording import resolve_block_in_session
    from kirby_combat.enumeration import is_down
    from kirby_combat.resolution.to_hit import resolve_to_hit
    from kirby_combat.sense_penalties import HTH, cannot_perceive

    blocker_id = getattr(attack.target, "id", None)
    attacker_id = getattr(attack.attacker, "id", None)
    if blocker_id not in session.combatants or attacker_id not in session.combatants:
        return session, None
    declaration_id = standing_block_id(session, blocker_id)
    if declaration_id is None:
        return session, None
    if combat_type != HTH:
        return session, None                  # 6E2 p.57: HTH attacks only
    blocker = session.combatants[blocker_id]
    if is_down(blocker):
        return session, None
    if cannot_perceive(session, blocker, session.combatants[attacker_id]):
        return session, None                  # 6E2 p.58
    earlier = blocks_rolled(session, declaration_id)
    if any(not p.get("success") for p in earlier):
        return session, None                  # 6E2 p.58: one miss ends it

    attacker_ocv = int(resolve_to_hit(attack, template).effective_ocv)
    blocker_ocv = block_ocv(session, blocker_id, attacker_id,
                            blocks_before=len(earlier))
    session, result, _priority = resolve_block_in_session(
        session,
        blocker_id=blocker_id, attacker_id=attacker_id,
        blocker_ocv=int(blocker_ocv), blocker_dice=roller.roll_dice(3, 6),
        attacker_ocv=attacker_ocv,
        declaration_event_id=declaration_id,
    )
    if result.success:
        session = _block_riders(session, blocker, session.combatants[attacker_id],
                                declaration_id=declaration_id)
    return session, result


def _block_riders(session, blocker, attacker, *, declaration_id: str):
    """A Grappling Block takes hold of the man it stopped; a Defensive Throw
    puts him down (`reactive.martial._block_riders`). One row, the one
    `Grab.is_grabbed` and `statuses._is_prone` already fold."""
    import uuid
    from datetime import datetime, timezone

    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import ActionResolved, make_author_combatant
    from kirby_combat.statuses import FELL

    used = block_maneuver(blocker)
    if not (used.grabs or used.throws):
        return session
    payload: dict[str, Any] = {
        "kind": "block_rider", "maneuver": used.name,
        "target_id": attacker.id, FELL: [attacker.id] if used.throws else [],
    }
    if used.grabs:
        payload.update({
            "type": "grab", "success": True, "attacker_id": blocker.id,
            "attacker_str": int(blocker.combat_stats().str_),
            "target_str": int(attacker.combat_stats().str_),
        })
    return apply_event(session, ActionResolved(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1,
        timestamp=datetime.now(timezone.utc),
        author=make_author_combatant(blocker.id),
        declaration_event_id=declaration_id, result_payload=payload,
    ))


def block_follow_ups(session: "CombatSession", combatant_id: str) -> frozenset[str]:
    """The attackers whose blows he has Blocked since he last acted.

    What a "Must Follow Block" maneuver (Counterstrike) may answer: HD's
    element for a maneuver usable only in the Phase after a successful Block
    of that attacker. 6E2 p.57-58 is the Block and the reward it already
    carries (the blocker goes first in the next Phase both men act in); the
    HERO System Martial Arts element turns it into a blow.

    Folded from the log: a successful Block roll (`kind="block"`, this module's
    row) adds its attacker; any Phase of his spent since --- acted, Stunned,
    down --- closes the window, except the one an Abort gave up (6E2 p.22,
    `PhaseSpent(reason="aborted")`), which he never had.
    """
    pending: set[str] = set()
    for event in session.event_log:
        kind = getattr(event, "kind", "")
        if kind == "ActionResolved":
            p = getattr(event, "result_payload", None) or {}
            if (p.get("kind") == BLOCK and p.get("success")
                    and p.get("blocker_id") == combatant_id and p.get("attacker_id")):
                pending.add(p["attacker_id"])
        elif (kind == "PhaseSpent" and event.combatant_id == combatant_id
              and event.reason != "aborted"):
            pending.clear()
    return frozenset(pending)
