"""Whom he perceives this Phase: the one perception door a menu reads.

THE DEFECT (review I4, 2026-12-05; RULING F10, controller). The menu's
perception gate called `perception.perceive` with no roller, so a Fringe PER
roll within 2 m of an Invisible man (6E1 p.340) or a Hidden man's Stealth
contest (6E2 p.9 and p.127; Western Hero p.29) drew fresh, secrets-seeded
dice: the same fight gave different menus from the same seed, and the roll
that decided "he can shoot him" was on no row. A bare ``except Exception``
around the call turned any fault into "he sees him".

THE CHOICE (F10 offered two). The roll is made by the LOOP, with the Phase's
seeded roller, at the top of his Phase, and recorded as `PerceptionRolled`
(`roll_perception`), next to the Tactics roll that is made there the same way
(`fight_reading.read_the_fight`). The menu stays a pure read: `Sight.of`
REPLAYS the recorded dice through `perceive`, so the gate, the page and the
adjustment offers all get the one answer the log holds, and a menu built
sixty times is built the same sixty times.

Why not roll at resolution (F10's other option): 6E2 p.9/p.127 make a man
who cannot perceive his target attack at 0 OCV at range (1/2 OCV in HTH),
which is a CV the menu shows and a seat weighs before he chooses; and the
engine's standing rule (anti-metagaming, 2026-06-13) is that a man is not
OFFERED a shot at someone he cannot perceive. Rolling after he chose would
offer him the Invisible man first and tell him afterwards whether he was
there. The book's timing agrees with rolling first: perceiving an Invisible
opponent is a PER roll a character makes once a Phase, "the benefits of
making this roll last until the beginning of the character's next Phase"
(6E2 p.127, paraphrased).

RULINGS (fix round 1), each in the report:

- The roll costs him no time. 6E2 p.127 makes a Nontargeting PER roll a Half
  Phase Action; the Fringe roll (6E1 p.340) and a Hidden man's contest are
  the engine's Targeting-Sense rolls and are made at no cost, as the engine
  made them before (only now on the record). Cost if wrong: a man finds an
  Invisible foe for free.
- It is rolled once for each other man on the board whose perception needs a
  roll at the top of his Phase, and holds until his next Phase begins
  (p.127). A pair that only comes to need one mid-Phase (he moved to within
  2 m of the Invisible man) has no roll this Phase: an unrolled contest is
  not won (`UNROLLED`). Cost if wrong: one Phase late finding a man he
  closed on.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Mapping

from kirby_combat.perception import Perception, WouldRoll

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession


class RecordingRoller:
    """The Phase's roller, writing down every roll it makes."""

    def __init__(self, roller):
        self.roller = roller
        self.rolls: list[tuple[int, ...]] = []

    def roll_dice(self, count, sides):
        rolled = tuple(int(v) for v in self.roller.roll_dice(count, sides))
        self.rolls.append(rolled)
        return list(rolled)


class ReplayRoller:
    """Hands back recorded rolls in order. Asked for one it does not hold, or
    for a different number of dice, it refuses (`WouldRoll`): the answer
    needs a roll the log does not have."""

    def __init__(self, rolls):
        self.rolls = [tuple(r) for r in rolls]

    def roll_dice(self, count, sides):
        if not self.rolls or len(self.rolls[0]) != int(count):
            raise WouldRoll()
        return list(self.rolls.pop(0))

    def roll(self, *args, **kwargs):
        raise WouldRoll()


def unrolled(mind_scan_locked: bool) -> Perception:
    """A contest nobody rolled is not won: he does not perceive the man. A
    Mind Scan lock needs no dice (6E1 p.265, "a two-way circuit")."""
    return Perception(targetable_physical=False, targetable_mental=mind_scan_locked,
                      kind="unrolled")


@dataclass(frozen=True)
class Sight:
    """What one observer perceives with this Phase, gathered from the fight.

    ``concealment``: ``{id: (invisible, hidden)}`` (`concealment.concealment_for`);
    ``flashed_groups``: his Flashed Sense Groups (`Flash.is_flashed`);
    ``mind_scan_locks``: the minds his Mind Scan holds
    (`mental.continuing.mind_scan_locks`); ``rolled``: this Phase's recorded
    perception dice per target (`rolled_perception`). Every field is required:
    `Sight.for_session` reads them off a fight, and a test with nothing
    concealed says so with `Sight.unobstructed`.
    """

    concealment: Mapping[str, tuple[bool, bool]]
    flashed_groups: frozenset
    mind_scan_locks: frozenset
    rolled: Mapping[str, tuple[tuple[int, ...], ...]]

    @classmethod
    def unobstructed(cls) -> "Sight":
        """Nobody concealed, nothing Flashed, no locks, nothing rolled."""
        return cls(concealment={}, flashed_groups=frozenset(),
                   mind_scan_locks=frozenset(), rolled={})

    @classmethod
    def for_session(cls, session: "CombatSession", observer_id: str) -> "Sight":
        from kirby_combat.actions.flash import Flash
        from kirby_combat.concealment import concealment_for
        from kirby_combat.mental.continuing import mind_scan_locks

        _, flashed = Flash.is_flashed(session, observer_id)
        return cls(concealment=concealment_for(session, observer_id=observer_id),
                   flashed_groups=frozenset(flashed),
                   mind_scan_locks=frozenset(mind_scan_locks(session, observer_id)),
                   rolled=rolled_perception(session, observer_id))

    def of(self, observer, target, scene) -> Perception:
        """His `Perception` of ``target``: the engine's `perceive`, with the
        stat-block grounding (`as_sensing_observer`, 6E2 p.9's normal human)
        and this Phase's recorded dice. Rolls nothing."""
        try:
            return _perceive_with(self, observer, target, scene,
                                  ReplayRoller(self.rolled.get(target.id, ())))
        except WouldRoll:
            return unrolled(target.id in self.mind_scan_locks)


def rolled_perception(session: "CombatSession", observer_id: str
                      ) -> dict[str, tuple[tuple[int, ...], ...]]:
    """The perception dice he rolled at the top of his CURRENT Phase, per
    target, held until his next Phase begins (6E2 p.127).

    The window starts at the top of the Phase the roll was made in, marked by
    his `FightRead` (`fight_reading.read_the_fight`, rolled there every Phase
    he is up for, just before `roll_perception`), and runs until his next
    `FightRead`. NOT his `PhaseSpent` (re-review NEW-1, fix round 2): a Hold
    and a Haymaker spend the Phase, and their later menus (the Held Action
    used out of turn, the Haymaker landing) must still see the man he found.
    A log with no `FightRead` of his (a hand-built session) counts every roll.
    """
    out: dict[str, tuple[tuple[int, ...], ...]] = {}
    for event in session.event_log:
        kind = getattr(event, "kind", None)
        if getattr(event, "combatant_id", None) != observer_id:
            continue
        if kind == "FightRead":
            out = {}
        elif kind == "PerceptionRolled":
            out[event.target_id] = tuple(tuple(r) for r in event.dice)
    return out


def roll_perception(session: "CombatSession", actor_id: str, roller
                    ) -> "CombatSession":
    """Roll, with the Phase's dice, every perception of his that needs a roll
    and has none this Phase; record each as `PerceptionRolled`."""
    from kirby_combat.enumeration import is_down
    from kirby_combat.perception import NoDice
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import PerceptionRolled, make_author_engine

    if roller is None:
        raise ValueError("a perception roll needs the Phase's dice")
    actor = session.combatants[actor_id]
    if is_down(actor):
        return session
    sight = Sight.for_session(session, actor_id)
    for other_id in sorted(session.combatants):
        other = session.combatants[other_id]
        if other_id == actor_id or is_down(other) or other_id in sight.rolled:
            continue
        reading = Sight(concealment=sight.concealment,
                        flashed_groups=sight.flashed_groups,
                        mind_scan_locks=sight.mind_scan_locks, rolled={})
        if _needs_no_roll(reading, actor, other, session.scene, NoDice):
            continue
        dice = RecordingRoller(roller)
        result = _perceive_with(reading, actor, other, session.scene, dice)
        session = apply_event(session, PerceptionRolled(
            id=str(uuid.uuid4()), session_id=session.id,
            sequence=len(session.event_log) + 1,
            timestamp=datetime.now(timezone.utc), author=make_author_engine(),
            combatant_id=actor_id, target_id=other_id,
            dice=tuple(dice.rolls),
            perceived_physical=bool(result.targetable_physical),
            perceived_mental=bool(result.targetable_mental),
            detail=_detail_of(result),
            turn=int(session.timeline.turn), segment=int(session.timeline.segment),
        ))
    return session


def _perceive_with(sight: Sight, observer, target, scene, roller) -> Perception:
    from kirby_combat.perception import perceive
    from kirby_combat.sense_penalties import as_sensing_observer

    invisible, hidden = sight.concealment.get(target.id, (False, False))
    return perceive(as_sensing_observer(observer), target, scene,
                    target_invisible=bool(invisible), target_hidden=bool(hidden),
                    observer_flashed_groups=sight.flashed_groups,
                    mind_scan_locked=target.id in sight.mind_scan_locks,
                    roller=roller)


def _needs_no_roll(sight: Sight, observer, target, scene, no_dice) -> bool:
    try:
        _perceive_with(sight, observer, target, scene, no_dice())
    except WouldRoll:
        return False
    return True


def _detail_of(result: Perception) -> tuple[str, ...]:
    """What the roll was for, as ``"key:value"`` labels (the log's shape for
    small records, as `NerveRolled.modifiers`)."""
    out: list[str] = [f"kind:{result.kind}"]
    for key, value in sorted((result.detail or {}).items()):
        if isinstance(value, dict):
            out.extend(f"{key}.{k}:{v}" for k, v in sorted(value.items()))
        else:
            out.append(f"{key}:{value}")
    return tuple(out)

