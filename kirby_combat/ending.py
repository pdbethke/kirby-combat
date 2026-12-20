"""The end of a fight: its terms, and the one event that ends it.

Two-databases spec §6a; plan ``kirby/docs/superpowers/plans/2026-11-24-fight-end.md``.

ONE WAY OUT. A fight ends only when ``SessionEnded`` is in its log: typed
(`Ending`), naming the winning side's id (or none), and authored by whoever
confirmed it --- the engine for an auto-stop, the GM otherwise. Replay shows
it; a campaign carries a fight's consequences back on it and on nothing else.
Before this module ``SessionEnded`` existed and nothing emitted it, so no
fight's log recorded its end and every consumer re-asked the roster.

THE TERMS ARE IN THE LOG, NOT IN EACH CALL. ``FightTermsStated`` is stated
once as the fight starts, exactly like ``RulingsStated``
(`kirby_combat.rulings.state_rulings`), and ``run_phase`` reads it from the
session. A per-call ``until=`` was a second statement of the fight's rules
that a networked consumer, stepping one Phase per request, could change
between calls, and that a replay could never know. A fight with no terms
refuses to step: there is no default (Peter's no-defaults rule).

HOW THE END IS CONFIRMED IS ITS OWN CHOICE (Peter, 2026-11-24: "we can ask
the gm if thats the end", "or auto-stop", "allow a choice"). ``AUTO_STOP``:
the stop condition is final. ``ASK``: when it holds, the engine proposes the
end (``EndProposed``) and holds the fight still until the GM answers
(`answer_end`); a "no" (``EndDeclined``) carries on, and the same verdict is
not asked again. The GM can end any fight at any time (`call_fight`).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from typing import TYPE_CHECKING

from kirby_cost.builder import GearEconomy
from kirby_cost.engine.damage import Doubling

from kirby_combat.roster import LastSideStanding, Roster, StopCondition, Verdict
from kirby_combat.side import Side

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession
    from kirby_combat.session.events import EndProposed, SessionEnded


class StopKind(str, Enum):
    """Which condition decides the fight. Named, so the log can carry it."""

    #: Over when at most one side still has someone up (6E2 p.106-107 for "up").
    LAST_SIDE_STANDING = "last_side_standing"
    #: Over the moment anyone has lost STUN. A scenario condition the GM
    #: chooses, not a book rule.
    FIRST_BLOOD = "first_blood"
    #: Nothing decides it: only the GM ends it (a scripted scene).
    GM_ONLY = "gm_only"


class EndMode(str, Enum):
    """Who confirms the end once the stop condition holds."""

    ASK = "ask"
    AUTO_STOP = "auto_stop"


class Ending(str, Enum):
    """How a fight ended."""

    DECIDED = "decided"
    CALLED = "called"
    STALEMATE = "stalemate"
    TURN_LIMIT = "turn_limit"


@dataclass(frozen=True)
class FightTerms:
    """The fight's stop condition, how its end is confirmed, and the economy
    its gear was bought in, whether its ammunition is tracked, and the GM's
    ruling on doubling. All five required: none has a default.

    ``gear`` is kirby-cost's `GearEconomy` (POINTS: gear costs character
    points; MONEY: gear costs the campaign's money). Reused, not redefined,
    so the fight and the build engine cannot disagree on the two names.

    ``real_objects`` says the fight treats real weapons as real objects (a
    money weapon, or a points power bought Real Weapon, 6E2 p.200): their
    ammunition is counted and they must be picked up and handled. False is a
    fight that never asked (`ammunition.real_object`).

    ``doubling`` is the GM's ruling on 6E2 p.99's guideline that a character
    cannot more than double the Damage Classes of his base attack "unless he
    rules otherwise": kirby-cost's `Doubling`, nothing limited, his STR
    alone, or everything he adds (`damage_classes`)."""

    stop: StopKind
    end_mode: EndMode
    gear: GearEconomy
    real_objects: bool
    doubling: Doubling


class FightTermsMissing(Exception):
    """The fight was never given its terms, so nothing can say when it ends."""


class FirstBlood:
    """Over once anyone has lost STUN.

    The winner is the one side nobody on which is hurt, when there is
    exactly one; otherwise the fight is over with no winner. (The example
    this was promoted from, ``examples/the_battle_of_four_armies.py``,
    named the HURT man's side as the winner.)
    """

    def decide(self, roster: Roster) -> Verdict:
        hurt = {Side.of(c) for c in roster.combatants
                if c.state.current_stun < c.combat_stats().max_stun}
        if not hurt:
            return Verdict(over=False)
        unhurt = roster.sides - hurt
        return Verdict(over=True,
                       winner=next(iter(unhurt)) if len(unhurt) == 1 else None)


class GmOnly:
    """Never over on its own."""

    def decide(self, roster: Roster) -> Verdict:
        return Verdict(over=False)


_CONDITIONS: dict[StopKind, StopCondition] = {
    StopKind.LAST_SIDE_STANDING: LastSideStanding(),
    StopKind.FIRST_BLOOD: FirstBlood(),
    StopKind.GM_ONLY: GmOnly(),
}


def condition_for(stop: StopKind) -> StopCondition:
    return _CONDITIONS[StopKind(stop)]


# ---- reading the log -----------------------------------------------------

def gear_of(value: object, *, where: str) -> GearEconomy:
    """``value`` (a stored ``gear``) as a `GearEconomy`, or a refusal that
    says what is wrong and what to pass. No default for a missing value."""
    try:
        return GearEconomy(value)
    except ValueError:
        allowed = ", ".join(repr(g.value) for g in GearEconomy)
        raise ValueError(
            f"{where}: gear is missing or invalid ({value!r}); state the "
            f"economy the fight's gear was bought in, one of {allowed}"
        ) from None


def real_objects_of(value: object, *, where: str) -> bool:
    """``value`` (a stored ``real_objects``) as a bool, or a refusal that
    says what to pass. No default for a missing value: ``None`` (the field
    unset, as ``gear``'s ``""`` is) is refused like any other non-bool.

    A FORMAT-2 row (terms stated before ``real_objects`` existed, when no
    fight tracked real objects) is upgraded to False by
    `session.event_formats`, a HISTORICAL FACT written into the row, as
    format 1 gains ``gear="points"``; it is never read in here."""
    if isinstance(value, bool):
        return value
    raise ValueError(
        f"{where}: real_objects must be True or False, not {value!r}; state "
        "whether the fight tracks real weapons as real objects")


def doubling_of(value: object, *, where: str) -> Doubling:
    """``value`` (a stored ``doubling``) as a `Doubling`, or a refusal that
    says what to pass. No default for a missing value.

    A FORMAT-3 row (terms stated before the ruling existed, when the engine
    limited his STR alone) is upgraded to "strength" by
    `session.event_formats`, a HISTORICAL FACT written into the row."""
    try:
        return Doubling(value)
    except ValueError:
        allowed = ", ".join(repr(d.value) for d in Doubling)
        raise ValueError(
            f"{where}: doubling is missing or invalid ({value!r}); state the "
            "GM's ruling on what may no more than double an attack's base "
            f"Damage Classes (6E2 p.99), one of {allowed}") from None


def terms_of(session: "CombatSession") -> FightTerms:
    """The fight's terms, from its log. Raises `FightTermsMissing` if none."""
    for event in session.event_log:
        if getattr(event, "kind", None) == "FightTermsStated":
            return FightTerms(stop=StopKind(event.stop),
                              end_mode=EndMode(event.end_mode),
                              gear=gear_of(event.gear,
                                         where="FightTermsStated"),
                              real_objects=real_objects_of(
                                  event.real_objects,
                                  where="FightTermsStated"),
                              doubling=doubling_of(event.doubling,
                                                   where="FightTermsStated"))
    raise FightTermsMissing(
        f"session {session.id!r} has no FightTermsStated: state its terms "
        "(kirby_combat.ending.state_terms) as the fight starts")


def doubling_ruling(session: "CombatSession") -> Doubling:
    """The GM's ruling on doubling (6E2 p.99), from the fight's log. Raises
    `FightTermsMissing` if the fight has no terms (no default)."""
    return terms_of(session).doubling


def gear_economy(session: "CombatSession") -> GearEconomy:
    """The economy the fight's gear was bought in, from its log. Raises
    `FightTermsMissing` if the fight has no terms (no default)."""
    return terms_of(session).gear


def is_money_fight(session: "CombatSession") -> bool:
    """True when the fight's gear was bought with money (`gear_economy`).
    Raises `FightTermsMissing` if the fight has no terms (no default). The
    one predicate every money rule asks (`money_gear`, `weapon_groups`)."""
    return gear_economy(session) is GearEconomy.MONEY


def real_objects_on(session: "CombatSession") -> bool:
    """True when the fight tracks real weapons as real objects. Terms stated
    before FORMAT 3 read as False (a historical fact the upgrade writes,
    `session.event_formats`).
    Raises `FightTermsMissing` if the fight has no terms (no default)."""
    return terms_of(session).real_objects


def predates_gear_economy(session: "CombatSession") -> bool:
    """True when the log carries no `FightTermsStated` at all.

    A HISTORICAL FACT, not a default (2026-12-02, money-gear final review):
    money gear arrived in 0.40, with the economy stated in the terms, so a
    log with no terms was written before it, when every fight's gear was
    bought with points. The same reasoning upgrades a format-1 terms row to
    points (`session.event_formats`). Only the folds that replay such logs
    read it (`held_gear.held_purchases`, `charges.spent_charges`); a live
    fight cannot get there, because `loop.run.check_fight_ready` refuses a
    fight with no terms.
    """
    return not any(getattr(e, "kind", None) == "FightTermsStated"
                   for e in (getattr(session, "event_log", None) or []))


def ended(session: "CombatSession") -> "SessionEnded | None":
    """The event that ended the fight, or None while it goes on."""
    for event in reversed(session.event_log):
        if getattr(event, "kind", None) == "SessionEnded":
            return event
    return None


def open_proposal(session: "CombatSession") -> "EndProposed | None":
    """The proposal awaiting the GM's answer, if any."""
    for event in reversed(session.event_log):
        kind = getattr(event, "kind", None)
        if kind in ("EndDeclined", "SessionEnded"):
            return None
        if kind == "EndProposed":
            return event
    return None


def declined_verdicts(session: "CombatSession") -> set[tuple[str, str | None]]:
    """(ending, winner) pairs the GM has said no to. Not asked again."""
    return {(e.ending, e.winner) for e in session.event_log
            if getattr(e, "kind", None) == "EndDeclined"}


# ---- writing the log -----------------------------------------------------

def _append(session: "CombatSession", event_cls, *, author, **fields):
    from kirby_combat.session.apply import apply_event
    return apply_event(session, event_cls(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1,
        timestamp=datetime.now(UTC), author=author, **fields,
    ))


def state_terms(session: "CombatSession", terms: FightTerms) -> "CombatSession":
    """Put the fight's terms on the log. Once, before the fight moves."""
    from kirby_combat.session.events import FightTermsStated, make_author_engine
    return _append(session, FightTermsStated, author=make_author_engine(),
                   stop=StopKind(terms.stop).value,
                   end_mode=EndMode(terms.end_mode).value,
                   gear=GearEconomy(terms.gear).value,
                   real_objects=real_objects_of(terms.real_objects,
                                                where="state_terms"),
                   doubling=doubling_of(terms.doubling, where="state_terms").value)


def end_fight(session: "CombatSession", ending: Ending, winner: str | None,
              *, author, reason: str | None) -> "CombatSession":
    """Append ``SessionEnded``. Refused if the fight has already ended.
    ``reason`` is a called fight's (`call_fight` states it), None for an
    end nobody called; stated by every caller, never assumed."""
    from kirby_combat.session.events import SessionEnded
    return _append(session, SessionEnded, author=author,
                   ending=Ending(ending).value, winner=winner, reason=reason)


def propose_end(session: "CombatSession", ending: Ending,
                winner: str | None) -> "CombatSession":
    from kirby_combat.session.events import EndProposed, make_author_engine
    return _append(session, EndProposed, author=make_author_engine(),
                   ending=Ending(ending).value, winner=winner)


def conclude(session: "CombatSession", ending: Ending,
             verdict_winner: str | None) -> "CombatSession":
    """The stop condition (or a guard) says the fight is over: end it or ask,
    as its terms say. Returns the session unchanged when the GM has already
    declined this exact verdict, or a question is already open."""
    from kirby_combat.session.events import make_author_engine
    if ended(session) is not None or open_proposal(session) is not None:
        return session
    if terms_of(session).end_mode is EndMode.AUTO_STOP:
        return end_fight(session, ending, verdict_winner,
                         author=make_author_engine(), reason=None)
    if (Ending(ending).value, verdict_winner) in declined_verdicts(session):
        return session
    return propose_end(session, ending, verdict_winner)


def answer_end(session: "CombatSession", *, accept: bool,
               gm_id: str) -> "CombatSession":
    """The GM's answer to the open proposal. Yes ends the fight as the GM;
    no records ``EndDeclined`` and the fight carries on."""
    from kirby_combat.session.events import EndDeclined, make_author_gm
    if ended(session) is not None:
        raise ValueError(f"session {session.id!r} has already ended")
    proposal = open_proposal(session)
    if proposal is None:
        raise ValueError(
            f"session {session.id!r}: no end has been proposed, so there is "
            "nothing to answer (the GM ends a fight with call_fight)")
    author = make_author_gm(gm_id)
    if accept:
        return end_fight(session, Ending(proposal.ending), proposal.winner,
                         author=author, reason=None)
    return _append(session, EndDeclined, author=author,
                   ending=proposal.ending, winner=proposal.winner)


def call_fight(session: "CombatSession", *, gm_id: str, reason: str) -> "CombatSession":
    """The GM ends the fight now, whatever its terms (a surrender, the
    police arrive). Closes any open proposal.

    ``reason`` is required and carried on ``SessionEnded``: a called fight's
    record says why it was called, which no stop condition can (plan 3
    Task 13, ruling N3). A blank one is refused."""
    from kirby_combat.session.events import make_author_gm
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError(f"session {session.id!r}: calling a fight needs the GM's reason, "
                         f"not {reason!r}")
    return end_fight(session, Ending.CALLED, None, author=make_author_gm(gm_id),
                     reason=reason)


def verdict_of(session: "CombatSession") -> Verdict:
    """What the fight's own stop condition says right now."""
    return Roster(session).decide(condition_for(terms_of(session).stop))


__all__ = [
    # `FightTerms.gear` and `.doubling`'s own types, kirby-cost's, re-exported
    # so a consumer that may not import kirby-cost names the same class
    "Doubling", "GearEconomy",
    "Ending", "EndMode", "FightTerms", "FightTermsMissing", "FirstBlood",
    "GmOnly", "StopKind", "answer_end", "call_fight", "conclude",
    "condition_for", "declined_verdicts", "end_fight", "ended",
    "gear_economy", "gear_of", "is_money_fight", "open_proposal",
    "predates_gear_economy", "propose_end", "real_objects_of",
    "real_objects_on", "state_terms",
    "terms_of", "verdict_of",
]
