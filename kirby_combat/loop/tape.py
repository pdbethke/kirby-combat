"""The answer tape: how a Phase paused on a question runs again exactly.

The engine asks a defender whether he Aborts AFTER the attacker has chosen
and BEFORE anything is rolled (6E2 p.22), and a Holder whether he uses his
Held Action before the Phase begins (6E2 p.20). When the seat asked cannot
answer now (a player whose standing orders do not cover the question), the
seat raises and `run_phase` returns nothing: nothing of the Phase is
written. When the answer comes, the Phase is run AGAIN from the same fight.

RUN AGAIN, NOT CONTINUED. `run_phase` is a pure function of the fight, the
dice and the answers its seats give, so the second run is the first run if
those three are the same:

* THE FIGHT is the same: nothing was written, so the consumer rebuilds it
  from the same record.
* THE DICE are the same: the consumer re-makes the step's roller from the
  seed the first run drew from.
* THE ANSWERS are the same because they are REPLAYED, not re-asked. Every
  answer the first run was given before the question is on the tape, and the
  replay hands each one back without asking its seat, so a model seat is not
  asked again and could not choose differently if it wanted to. The new
  answer goes on the end.

A SEAT DRAWS NO DICE. Seats roll nothing (kirby-ai 0.13.0: the engine rolls
the read of the fight, `FightRead`), so skipping a seat on replay moves no
roll after it, and the tape holds answers only. If a seat ever rolls again,
it must roll dice of its own, never the Phase's.

A REPLAY THAT DOES NOT MATCH IS A DEFECT, NEVER A RE-ASK. Each taped answer
names the combatant it was for and the question (his own Phase, an Abort, a
Held Action). If the engine asks something else at that point,
`TapeDiverged` is raised: falling back to the live seat there would be
choosing again, which is what the tape exists to prevent.

NO RULE IS HERE. Nothing reads a menu: `run_phase` validates every replayed
answer against the menu it offers, as it validates every live one. Lifted
from kirby-api's `kirby/combat/tape.py` (plan 3, Task 2); the consumer keeps
only the storing of the tape.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from kirby_combat.loop.chooser import OutOfTurnReason

if TYPE_CHECKING:
    from kirby_combat.loop.chooser import PhaseSituation


@dataclass(frozen=True)
class TapedAnswer:
    """One answer and the question it answered.

    ``reason`` is None for a man's own Phase, else the engine's
    `OutOfTurnReason` (an Abort, a Held Action). An object, not its string:
    a consumer that stores the word maps it back to the enum when it reads
    the tape, and a bare string is refused here.
    """

    combatant_id: str
    reason: OutOfTurnReason | None
    action_id: str

    def __post_init__(self) -> None:
        if self.reason is not None and not isinstance(self.reason, OutOfTurnReason):
            raise TypeError(
                f"TapedAnswer.reason is an OutOfTurnReason or None (his own "
                f"Phase), not {self.reason!r}")


class TapeDiverged(RuntimeError):
    """The engine asked something other than what the tape recorded.

    Not recoverable: the replay was meant to be the Phase that paused, and
    it is not. A seat asked now would be choosing again."""


def question_of(situation: PhaseSituation) -> tuple[str, OutOfTurnReason | None]:
    """Who ``situation`` asks, and which question: ``(combatant id, reason)``,
    the reason None for his own Phase. The key a taped answer is matched on."""
    oot = situation.out_of_turn
    return str(situation.actor.id), (oot.reason if oot is not None else None)


def _said(reason: OutOfTurnReason | None) -> str:
    return reason.value if reason is not None else "own Phase"


class AnswerTape:
    """Wraps a fight's seat: records every answer, or replays a tape first.

    ``replay`` is consumed in order (a copy: the caller's sequence is left as
    it was); once it is spent, ``inner`` answers. ``answers`` is every answer
    of this run, replayed or live: the tape a further pause is stored with.
    ``asking`` is the situation of the question being answered right now, so
    a seat that raises leaves behind what it was asked. `situation_of` is
    each man's own latest question: a Phase asks other men too (a Holder, an
    Abort out of turn), so the latest is not always the Phase actor's.

    Every other attribute (a squad leader's ``give_orders``, a seat's own
    seams) is the inner seat's.
    """

    def __init__(self, inner: Any, replay: Sequence[TapedAnswer]) -> None:
        self.inner = inner
        self._replay: list[TapedAnswer] = list(replay)
        self.answers: list[TapedAnswer] = []
        self.asking: PhaseSituation | None = None
        self._by_actor: dict[str, PhaseSituation] = {}

    def choose(self, situation: PhaseSituation) -> str:
        self.asking = situation
        combatant_id, reason = question_of(situation)
        self._by_actor[combatant_id] = situation
        if self._replay:
            taped = self._replay.pop(0)
            if (taped.combatant_id, taped.reason) != (combatant_id, reason):
                raise TapeDiverged(
                    f"the tape answers {taped.combatant_id!r} ({_said(taped.reason)}) "
                    f"here; the engine asked {combatant_id!r} ({_said(reason)})")
            self.answers.append(taped)
            return taped.action_id
        action_id = self.inner.choose(situation)
        self.answers.append(TapedAnswer(
            combatant_id=combatant_id, reason=reason, action_id=action_id))
        return action_id

    @property
    def unplayed(self) -> int:
        """Taped answers the run never reached. Non-zero after a run is a
        divergence too: the Phase ended before the question it paused on."""
        return len(self._replay)

    def situation_of(self, combatant_id: str) -> PhaseSituation | None:
        """The latest situation ``combatant_id`` was asked about in this run,
        or None if he was asked nothing."""
        return self._by_actor.get(str(combatant_id))

    def __getattr__(self, item: str) -> Any:
        # Only reached for names this object does not have: the seat's own.
        if item.startswith("_") or item in {"inner", "answers", "asking"}:
            raise AttributeError(item)
        return getattr(self.inner, item)


__all__ = ["AnswerTape", "TapeDiverged", "TapedAnswer", "question_of"]
