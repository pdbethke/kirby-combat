"""Whom he perceives this Phase: the one perception door a menu reads.

THE DEFECT (review I4, 2026-12-05; RULING F10, controller). The menu's
perception gate called `perception.perceive` with no roller, so a Fringe PER
roll within 2 m of an Invisible man (6E1 p.242) or a Hidden man's Stealth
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
opponent is a PER roll a character makes once a Phase, what the roll gains him
holds until his next Phase begins (6E2 p.127, paraphrased).

RULINGS (fix round 1), each in the report:

- The roll costs him no time. 6E2 p.127 makes a Nontargeting PER roll a Half
  Phase Action; the Fringe roll (6E1 p.242) and a Hidden man's contest are
  the engine's Targeting-Sense rolls and are made at no cost, as the engine
  made them before (only now on the record). Cost if wrong: a man finds an
  Invisible foe for free.
- It is rolled once for each other man on the board whose perception needs a
  roll at the top of his Phase, and holds until his next Phase begins
  (p.127). A pair that only comes to need one mid-Phase (he moved to within
  2 m of the Invisible man) has no roll this Phase: an unrolled contest is
  not won by the sense that needed it, and his other senses still count
  (`perception.NotRolled`). Cost if wrong: one Phase late finding a man he
  closed on.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Mapping

from kirby_combat.perception import NotRolled, Perception, WouldRoll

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
            # A contest nobody rolled this Phase is lost by the sense that
            # needed it; every other sense still counts (`NotRolled`,
            # re-review N-M2).
            return _perceive_with(self, observer, target, scene, NotRolled())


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

    A PHASE THAT ENDS BEFORE HIS READ ENDS THE WINDOW TOO (final review M1).
    A man Stunned or recovering, held by a Presence Attack, surrendered, lost
    in a Mental Illusion, coming back on the board, or skipped (down, or the
    Phase already spent on an Abort) spends the Phase before `read_the_fight`
    runs, so no `FightRead` marks its start. Every Phase of his ends in
    exactly one `PhaseSpent` (`loop/run._mark_acted`), so a `PhaseSpent` with
    no `FightRead` of his since his previous one is a Phase that began without
    a read: the window closes there. It closes at that Phase's end rather
    than its start; nothing such a Phase does before the spend reads his
    recorded perception dice, so the answer is the same.
    """
    out: dict[str, tuple[tuple[int, ...], ...]] = {}
    read_this_phase = False
    for event in session.event_log:
        kind = getattr(event, "kind", None)
        if getattr(event, "combatant_id", None) != observer_id:
            continue
        if kind == "FightRead":
            out = {}
            read_this_phase = True
        elif kind == "PhaseSpent":
            if not read_this_phase:
                out = {}
            read_this_phase = False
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



def surprise_roll(session: "CombatSession", observer_id: str, attacker_id: str,
                  roller) -> "CombatSession":
    """Roll, with the fight's dice, whether ``observer_id`` perceives
    ``attacker_id`` as the attack comes, if that needs a roll and he has none
    this Phase; record it as `PerceptionRolled` (batch D item 1).

    Surprise (6E2 p.52) turns on whether he perceives the attacker, and 1 m
    from an Invisible man that is a Fringe PER roll (6E1 p.242). Until
    0.44.0 `actions.recording._surprise_for` let `perceive` draw fresh,
    unseeded dice for it, every time it was asked, and wrote none down.

    THE ONE PERCEPTION PATH (fix round 1, review M2): the roll is made with
    his `Sight` --- concealment, Flash and Mind Scan locks --- exactly as
    `roll_perception` makes his own-Phase rolls, so the dice recorded here
    are replayed by `surprised_by` under the same inputs.

    A roll he made at the top of his own Phase holds until his next (6E2
    p.127, `rolled_perception`; the book says so of a Nontargeting PER roll,
    and the engine reads a Fringe roll the same way), so it is not rolled
    again. A Hidden attacker is not rolled for: the Hide he won is on the
    log and is not re-litigated (`recording._surprise_for`). Danger Sense
    always negates Surprise, so nothing is rolled for a man who has it.
    Idempotent: every door that folds an attack on a man calls it before
    the fold (`recording.fold_with_surprise`), and the loop calls it when a
    reactable attack is announced, before the Abort
    (`loop.reactions.react_to_attack`), so the Abort and the attack read one
    answer. ``roller`` None raises when a roll is owed, never otherwise.
    """
    from kirby_combat.perception import NoDice, has_danger_sense
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import PerceptionRolled, make_author_engine

    scene = session.scene
    observer = session.combatants.get(observer_id)
    attacker = session.combatants.get(attacker_id)
    if scene is None or observer is None or attacker is None:
        return session                  # no map or no such man: nothing to perceive
    sight = Sight.for_session(session, observer_id)
    if attacker_id in sight.rolled:
        return session
    if sight.concealment.get(attacker_id, (False, False))[1]:
        return session                  # Hidden: the Hide on the log decides
    if has_danger_sense(observer):
        return session
    reading = Sight(concealment=sight.concealment, flashed_groups=sight.flashed_groups,
                    mind_scan_locks=sight.mind_scan_locks, rolled={})
    if _needs_no_roll(reading, observer, attacker, scene, NoDice):
        return session
    if roller is None:
        raise ValueError(
            f"{observer_id!r} owes a PER roll to perceive {attacker_id!r} "
            "(6E1 p.242) and no roller was given: pass the fight's dice")
    dice = RecordingRoller(roller)
    result = _perceive_with(reading, observer, attacker, scene, dice)
    return apply_event(session, PerceptionRolled(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1,
        timestamp=datetime.now(timezone.utc), author=make_author_engine(),
        combatant_id=observer_id, target_id=attacker_id,
        dice=tuple(dice.rolls),
        perceived_physical=bool(result.targetable_physical),
        perceived_mental=bool(result.targetable_mental),
        detail=_detail_of(result) + ("rolled:as_attacked",),
        turn=int(session.timeline.turn), segment=int(session.timeline.segment),
    ))


def surprised_by(session: "CombatSession", observer, attacker) -> bool:
    """Whether he is Surprised by ``attacker`` (6E2 p.52), read off the log:
    perceiving him by no sense, through his `Sight` (concealment, Flash,
    Mind Scan locks) and the dice `surprise_roll` or `roll_perception`
    recorded, and no Danger Sense. Rolls nothing. A roll nobody made is
    lost by the sense that needed it, and his other senses still count
    (`perception.NotRolled`, the reading `Sight.of` gives)."""
    from kirby_combat.perception import has_danger_sense

    if has_danger_sense(observer):
        return False
    seen = Sight.for_session(session, observer.id).of(observer, attacker, session.scene)
    return not (seen.targetable_physical or seen.targetable_mental)


def surprise_per_dice(session: "CombatSession", observer_id: str, attacker_id: str
                      ) -> list[list[int]] | None:
    """The PER dice his Surprise against ``attacker_id`` reads this Phase,
    for the resolution row (review M1), or None when nothing was rolled."""
    rolled = rolled_perception(session, observer_id).get(attacker_id)
    return [list(d) for d in rolled] if rolled else None
