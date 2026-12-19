"""The readable projection of a session — what a viewer checks itself against.

A consumer that folds this engine's event log for display holds a copy of
what the log means, and a copy nothing checks is the defect this package
has already paid for twice. So the engine publishes the shape, and every
value on it is read through the engine's own door rather than derived a
second time here.

NOTHING HERE IS A RULE. Every field is a read: `classify_health` for the
rung, `is_down` for whether he is still in it, `Side.of` for whose part he
is on, `position_of` for where he stands, the session's own folded
`statuses` for his conditions, `sight.Sight` for what he can see, `next_actor_id`
for whose Phase is next. A second reading of any of them here would be exactly
the drift this view exists to catch.

DELIBERATELY FLAT. It carries no build, no powers and no scene geometry —
a viewer that needs those reads the record. What it does carry is
everything a board draws: where he is, which way he faces, what condition
he is in, and who he can see.

`rewind_to_sequence` is what makes this a playback surface: a session
rewound to sequence N, projected here, is the fight as it stood at N.

AND PERCEPTION IS READ OFF THE LOG, NOT ROLLED. `perceive` rolls for an
Invisible target's Fringe within 2 m (6E1 p.240) and a Hidden one's Stealth
contest. Those rolls are made by the loop at the top of his Phase with the
fight's dice and recorded (`sight.roll_perception`, `PerceptionRolled`), and
this view reads them through the same `sight.Sight` his menu reads. So the
fog a board draws is the menu's answer, two reads of one sequence agree, and
the view takes no roller. It used to take one and roll for itself, apart
from the menu's roll (fix round 2): a player's board could show a man his
character had not found.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from kirby_combat.concealment import is_invisible
from kirby_combat.enumeration import is_down
from kirby_combat.health import classify_health
from kirby_combat.loop.run import next_actor_id as _next_actor_id
from kirby_world.occupancy import position_of
from kirby_combat.side import Side
from kirby_combat.statuses import KNOCKED_OUT, PRONE, STUNNED

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession


@dataclass(frozen=True)
class PositionView:
    """Metres and radians, 0 rad = east — `scene.Position`, flattened.

    A separate type rather than `Position` itself so the published shape
    does not drag `scene` into every consumer's generated types.
    """

    x: float
    y: float
    z: float
    facing: float


@dataclass(frozen=True)
class CombatantStateView:
    """One fighter as the folded log leaves them."""

    id: str
    name: str
    #: `None` is the solo case — every fighter his own part, which is what
    #: a free-for-all is. Not a missing value.
    side: str | None
    current_stun: int
    current_body: int
    current_end: int
    max_stun: int
    max_body: int
    max_end: int
    #: BUILD facts, like `invisible` below — read through `combat_stats()`,
    #: the one door every characteristic goes through, never re-derived.
    #: Krackle's SPD ribbon and DEX ordering are the reason they are here:
    #: both are bought on the sheet and neither is a fold of the log.
    spd: int
    dex: int
    #: `classify_health`'s rung, verbatim.
    health: str
    #: `is_down`, verbatim: has he stopped fighting.
    down: bool
    #: `None` when he is not on the map. NOT the origin — a combatant with
    #: no position is absent from every distance, not adjacent to whoever
    #: stands at (0, 0, 0).
    position: PositionView | None
    #: Read off `CombatSession.statuses` --- the set `apply_event` folds
    #: out of the `StatusEffectsChanged` rows, which is the one door a
    #: condition goes through to reach the log. NOT `statuses_for`: that
    #: is the RULE, and deriving it again here would be a second answer
    #: to a question the record already answers, which is exactly the
    #: drift this view exists to catch.
    prone: bool
    stunned: bool
    ko: bool
    #: Whether the BUILD carries Invisibility at all, per
    #: `concealment.is_invisible` — a standing fact about the character,
    #: which is why it sits beside the conditions rather than inside
    #: anyone's `perceives`.
    #:
    #: NOT a second statement of who can see him. Being unseen is
    #: PAIRWISE and lives in `perceives` alone; a fighter who is Hidden
    #: from one enemy and watched by another has no single answer, so
    #: none is published. Invisibility is different: it is bought on the
    #: sheet, it is true of him rather than of a pair, and a board wants
    #: to draw it.
    invisible: bool
    #: The ids of the other combatants this one can perceive, through
    #: `sight.Sight.of` --- the one door his menu's perception gate reads:
    #: the log's concealment, the build's Invisibility, his Flash, his Mind
    #: Scan locks, the walls, and this Phase's RECORDED perception rolls
    #: (`PerceptionRolled`). Perceived = targetable physically or mentally.
    #: Never contains his own id.
    #:
    #: THIS IS WHERE UNSEEN-NESS LIVES, and it is per observer, which is
    #: the granularity the engine's own Hide contest resolves at: one
    #: enemy may lose a man while another keeps him in view. A contest
    #: nobody has rolled this Phase is not a find by the sense that needed it
    #: (`perception.NotRolled`).
    perceives: list[str]


@dataclass(frozen=True)
class SessionStateView:
    """Where the fight stands: the clock, the status and the men."""

    status: str
    turn: int
    segment: int
    #: THE HIGHEST `sequence` on the log, or 0 for a fight in which
    #: nothing has happened. `SessionStarted` IS stored, at sequence 1, so
    #: a length is the last sequence and not one off it — but a log
    #: holding only that event is a fight that has not started trading
    #: blows, and it answers 0 rather than 1. The GUARD is a length; the
    #: ANSWER is read off the event, never counted from it — a count
    #: would be a second statement of a number the log already carries,
    #: and the arithmetic that looks right is wrong the day an event is
    #: minted without being stored.
    last_sequence: int
    #: Whose Phase is next, or `None` when the fight is decided.
    #: `next_actor_id` is a QUESTION and spends no slot — it used to spend
    #: the slot of anyone it passed over, so asking changed the fight.
    next_actor_id: str | None
    combatants: list[CombatantStateView]


def _combatant_view(session: "CombatSession", combatant) -> CombatantStateView:
    from kirby_combat.sight import Sight

    sight = Sight.for_session(session, str(combatant.id))
    side = Side.of(combatant)
    held = session.statuses[str(combatant.id)]
    at = position_of(session.scene, str(combatant.id))
    return CombatantStateView(
        id=str(combatant.id),
        name=str(combatant.name),
        side=None if side.is_solo else side.id,
        current_stun=int(combatant.current_stun),
        current_body=int(combatant.current_body),
        current_end=int(combatant.current_end),
        max_stun=int(combatant.max_stun),
        max_body=int(combatant.max_body),
        max_end=int(combatant.max_end),
        spd=int(combatant.spd),
        dex=int(combatant.dex),
        health=classify_health(combatant),
        down=is_down(combatant),
        position=None if at is None else PositionView(
            x=float(at.x), y=float(at.y), z=float(at.z),
            facing=float(at.facing),
        ),
        prone=PRONE in held,
        stunned=STUNNED in held,
        ko=KNOCKED_OUT in held,
        invisible=is_invisible(session, combatant),
        perceives=sorted(
            str(other.id) for other in session.combatants.values()
            if str(other.id) != str(combatant.id)
            and _perceived(sight.of(combatant, other, session.scene))
        ),
    )


def _perceived(perception) -> bool:
    return bool(perception.targetable_physical or perception.targetable_mental)


def state_view(session: "CombatSession") -> SessionStateView:
    """The fight as it stands, in the shape a viewer is checked against.

    A pure read: perception comes off the log (`sight.Sight`), so it takes
    no roller (it took one until fix round 2; see the module docstring).
    """
    return SessionStateView(
        status=session.status.value,
        turn=session.timeline.turn,
        segment=session.timeline.segment,
        last_sequence=(
            session.event_log[-1].sequence
            if len(session.event_log) > 1 else 0
        ),
        next_actor_id=_next_actor_id(session),
        combatants=[
            _combatant_view(session, c)
            for c in session.combatants.values()
        ],
    )


__all__ = [
    "CombatantStateView", "PositionView", "SessionStateView", "state_view",
]
