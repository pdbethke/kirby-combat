"""A fight states its gear economy as one of its terms (money-gear plan, Task 4).

Under POINTS a character's gear is bought with character points; under MONEY
it is bought with the campaign's money (`kirby_cost.builder.GearEconomy`). The
fight says which, once, in `FightTermsStated`, so a replay knows without being
told and a later reader (`gear_economy`) never guesses. No default: terms
without a gear economy are a TypeError, and a value that is not one of the
enum's is refused.
"""
from __future__ import annotations

from dataclasses import replace

import pytest
from kirby_cost.builder import GearEconomy

from conftest import encounter_of, fighter
from fixtures.terms import (
    MONEY_LAST_SIDE_STANDING_AUTO, POINTS_LAST_SIDE_STANDING_AUTO,
)
from kirby_combat.ending import (
    EndMode, FightTerms, FightTermsMissing, StopKind, gear_economy,
    state_terms, terms_of,
)
from kirby_combat.serialization import from_dict, to_dict
from kirby_combat.session.apply import apply_event
from kirby_combat.session.events import FightTermsStated, make_author_engine
from kirby_combat.session.parity import divergence, rebuilt
from kirby_combat.side import Side
from kirby_cost.engine.damage import Doubling

X, Y = Side.named("x"), Side.named("y")


def _bare(*, terms):
    enc = encounter_of(fighter("a", side=X), fighter("b", side=Y), terms=terms)
    return enc.sessions[0]


def _without_terms(session):
    return replace(session, event_log=[
        e for e in session.event_log if e.kind != "FightTermsStated"])


@pytest.mark.parametrize("terms,economy", [
    (POINTS_LAST_SIDE_STANDING_AUTO, GearEconomy.POINTS),
    (MONEY_LAST_SIDE_STANDING_AUTO, GearEconomy.MONEY),
])
def test_terms_round_trip_the_gear_economy(terms, economy):
    session = _bare(terms=terms)
    assert terms_of(session) == terms
    assert terms_of(session).gear is economy
    assert gear_economy(session) is economy


def test_the_log_carries_the_enum_value_as_a_string():
    session = _bare(terms=MONEY_LAST_SIDE_STANDING_AUTO)
    stated = next(e for e in session.event_log if e.kind == "FightTermsStated")
    assert stated.gear == "money"


def test_terms_without_a_gear_economy_are_a_type_error():
    with pytest.raises(TypeError):
        FightTerms(stop=StopKind.LAST_SIDE_STANDING,  # type: ignore[call-arg]
                   end_mode=EndMode.AUTO_STOP, doubling=Doubling.STRENGTH)


def test_a_fight_with_no_terms_has_no_gear_economy():
    with pytest.raises(FightTermsMissing):
        gear_economy(_without_terms(_bare(terms=POINTS_LAST_SIDE_STANDING_AUTO)))


@pytest.mark.parametrize("bad", ["", "gold", "POINTS", None])
def test_a_gear_economy_that_is_not_a_value_is_refused(bad):
    session = _without_terms(_bare(terms=POINTS_LAST_SIDE_STANDING_AUTO))
    event = FightTermsStated(
        id="t", session_id=session.id, sequence=len(session.event_log) + 1,
        timestamp=session.event_log[-1].timestamp, author=make_author_engine(),
        stop="last_side_standing", end_mode="auto_stop", gear=bad)
    with pytest.raises(ValueError):
        apply_event(session, event)


def test_a_replay_of_a_money_fight_reads_money():
    live = _bare(terms=MONEY_LAST_SIDE_STANDING_AUTO)
    assert divergence(live) == []
    assert gear_economy(rebuilt(live)) is GearEconomy.MONEY


def _stored_row(session, *, fmt):
    """The stored (serialized) FightTermsStated row, as written at ``fmt``
    (before money gear there was no ``gear`` key)."""
    event = next(e for e in session.event_log if e.kind == "FightTermsStated")
    row = to_dict(event)
    del row["gear"]
    row["__format__"] = fmt
    return row


def test_a_format_1_row_is_a_points_fight_and_its_log_replays():
    session = _bare(terms=POINTS_LAST_SIDE_STANDING_AUTO)
    old = from_dict(_stored_row(session, fmt=1))
    assert old.gear == "points"
    stored = replace(session, event_log=[
        old if e.kind == "FightTermsStated" else e for e in session.event_log])
    assert gear_economy(stored) is GearEconomy.POINTS
    assert gear_economy(rebuilt(stored)) is GearEconomy.POINTS


def test_an_unstamped_pre_stamping_row_is_also_a_points_fight():
    row = _stored_row(_bare(terms=POINTS_LAST_SIDE_STANDING_AUTO), fmt=1)
    del row["__format__"]
    assert from_dict(row).gear == "points"


def test_a_format_2_row_without_gear_is_refused_naming_the_field():
    session = _bare(terms=POINTS_LAST_SIDE_STANDING_AUTO)
    row = _stored_row(session, fmt=FightTermsStated.FORMAT)
    event = from_dict(row)
    with pytest.raises(ValueError, match=r"gear is missing or invalid.*points"):
        apply_event(_without_terms(session), event)
