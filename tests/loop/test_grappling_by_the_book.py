"""Grappling by the book (fix round 5; size-rereview4.md I-B, M3, N1, N2).

Every rule here is 6E2's, read in the codex (page_start, as this file's
neighbours cite it):

* firing into melee is a RANGED attack's penalty (6E2 p.43): a punch or a
  Grab at a man in a hold pays no Behind Cover penalty;
* a man attempting a Grab is at -2 DCV (6E2 p.56's table); if he misses he
  stays there until his next Phase, and if he takes hold the hold's 1/2 DCV
  REPLACES the -2 rather than adding to it (6E2 p.66's worked example);
* a Grabbed man, by default, uses no Combat or Martial Maneuver other than
  Strike (6E2 p.66);
* a Block works against Grabs (6E2 p.57).

Fighters are OCV 9 / DCV 5 (tests/loop/conftest.py). Each is driven offer ->
resolved -> folded, with replay parity.
"""
from __future__ import annotations

from dataclasses import replace

from conftest import fighter  # tests/loop/conftest.py
from shaped import TEMPLATE, Dice
from test_one_fold_every_reader import (  # tests/loop/
    HEROES, VILLAINS, _fight, _fist, _hold, _offer,
)
from test_reactions_and_concealment import Script  # tests/loop/

import pytest

import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
from kirby_combat.actions.grab import Grab
from kirby_combat.actions.reactive.block import Block
from kirby_combat.encounter import Encounter
from kirby_combat.loop import run_guarded_phase
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.loop.run import _situation_for
from kirby_combat.session.parity import divergence
from tests.guards import OUT_OF_REACH

MELEE = replace(TEMPLATE, use_firing_into_melee=True)


def _grab_row(session):
    return next(e.result_payload for e in reversed(session.event_log)
                if getattr(e, "result_payload", {}).get("type") == "grab")


def _attack_row(session, target):
    return next(e.result_payload for e in reversed(session.event_log)
                if getattr(e, "result_payload", {}).get("target_id") == target
                and "hit" in e.result_payload)


def _resolve(session, actor, offer, template, face):
    return resolve_chosen(session, session.combatants[actor], offer,
                          template=template, roller=Dice(face=face))


# -- firing into melee is a Ranged attack's (6E2 p.43) ----------------------

def _into_a_hold(*, armed_with):
    """g holds d; a, beside d, with firing into melee ON."""
    a = armed_with(fighter("a", side=VILLAINS, dex=30))
    return _hold(_fight(attacker=a, template=MELEE), grabber="g", held="d")


def test_a_punch_at_a_man_in_a_hold_pays_no_firing_into_melee():
    """OCV 9 (was 7: the Ranged rule's -2 charged to a fist)."""
    session = _into_a_hold(armed_with=_fist)
    out = _resolve(session, "a", _offer(session, "a", "attack", "d"), MELEE, 3)
    assert _attack_row(out.session, "d")["effective_ocv"] == 9
    assert divergence(out.session) == []


def test_a_grab_at_a_man_in_a_hold_pays_no_firing_into_melee():
    """9 - 1 = 8 (was 6)."""
    session = _into_a_hold(armed_with=_fist)
    out = _resolve(session, "a", _offer(session, "a", "grab", "d"), MELEE, 3)
    assert _grab_row(out.session)["effective_ocv"] == 8
    assert divergence(out.session) == []


def test_the_menu_shows_a_punch_into_a_hold_without_the_penalty():
    """d is held: 1/2 DCV, 3. OCV 9 vs DCV 3, needs 17- (was OCV 7, 15-)."""
    session = _into_a_hold(armed_with=_fist)
    offer = _offer(session, "a", "attack", "d")
    assert "OCV 9 vs DCV 3 — needs 17- on 3d6" in offer.summary


def test_a_punch_that_misses_into_a_hold_strikes_no_one_else():
    """The stray half of the same Ranged rule (6E2 p.43): an 18 misses d by
    1, inside the -2 band, but a fist does not stray onto g."""
    session = _into_a_hold(armed_with=_fist)
    out = _resolve(session, "a", _offer(session, "a", "attack", "d"), MELEE, 6)
    assert not [e for e in out.session.event_log
                if getattr(e, "result_payload", {}).get("target_id") == "g"
                and "hit" in e.result_payload]
    assert divergence(out.session) == []


def test_a_shot_into_a_hold_still_pays_it():
    """The Ranged case the rule is for: 9 - 2 = 7."""
    session = _into_a_hold(armed_with=lambda c: c)
    out = _resolve(session, "a", _offer(session, "a", "attack", "d"), MELEE, 3)
    assert _attack_row(out.session, "d")["effective_ocv"] == 7


# -- the grabber's -2 DCV (6E2 p.56, p.66) ---------------------------------

def test_a_missed_grab_leaves_him_at_minus_2_dcv():
    """a misses his Grab (an 18) and stays at DCV 5 - 2 = 3 until his next
    Phase: d's punch at him reads 3 (was 5)."""
    session = _fight(mark=_fist(fighter("d", side=HEROES)))
    missed = _resolve(session, "a", _offer(session, "a", "grab", "d"), TEMPLATE, 6)
    assert _grab_row(missed.session)["success"] is False
    s = missed.session
    out = _resolve(s, "d", _offer(s, "d", "attack", "a"), TEMPLATE, 3)
    assert _attack_row(out.session, "a")["target_dcv"] == 3
    assert divergence(out.session) == []


def test_a_grab_that_takes_hold_is_half_dcv_not_half_of_minus_2():
    """He hits: the hold's 1/2 DCV replaces the -2 (6E2 p.66: DCV 8 -> 4,
    not 3). 5 -> 3 here, not (5 - 2) / 2 = 2."""
    session = _fight(mark=_fist(fighter("d", side=HEROES)))
    took = _resolve(session, "a", _offer(session, "a", "grab", "d"), TEMPLATE, 3)
    assert _grab_row(took.session)["success"] is True
    s = took.session
    out = _resolve(s, "d", _offer(s, "d", "attack", "a"), TEMPLATE, 3)
    assert _attack_row(out.session, "a")["target_dcv"] == 3
    assert divergence(out.session) == []


def test_the_grab_offer_says_what_the_grab_costs_him():
    offer = _offer(_fight(), "a", "grab", "d")
    assert "until released" not in offer.summary
    assert "-2 DCV" in offer.summary and "next Phase" in offer.summary
    assert "1/2 DCV" in offer.summary


# -- a held man uses Strike, no other maneuver (6E2 p.66) -------------------

def test_a_held_man_is_offered_no_maneuver_but_strike():
    session = _hold(_fight(attacker=_fist(fighter("a", side=VILLAINS, dex=30))),
                    grabber="g", held="a")
    kinds = {o.kind for o in _situation_for(session, "a").menu
             if o.target_id == "d"}
    assert "attack" in kinds
    assert not kinds & {"grab", "trip", "disarm", "haymaker", "move_by",
                        "move_through", "sweep", "multiple_attack",
                        "rapid_fire"}


# -- a Block works against a Grab (6E2 p.57) -------------------------------

def test_a_standing_block_stops_a_grab():
    session, _ = Block.declare(_fight(), "d")
    out = _resolve(session, "a", _offer(session, "a", "grab", "d"), TEMPLATE, 1)
    blocks = [e.result_payload for e in out.session.event_log
              if getattr(e, "result_payload", {}).get("kind") == "block"]
    assert [b["success"] for b in blocks] == [True]
    row = _grab_row(out.session)
    assert row["success"] is False and row["blocked"] is True
    assert Grab.is_grabbed(out.session, "d") == (False, None)
    assert divergence(out.session) == []


def test_he_may_abort_to_block_a_grab():
    session = _fight()
    chooser = Script(own={"a": ("grab", "d")}, react={"d": "block"})
    result = run_guarded_phase(Encounter(id="e", turn=1, segment=12, sessions=[session]),
                               chooser, roller=Dice(face=1), on_unresolvable="raise",
                               guards=OUT_OF_REACH, campaign=None)
    aborts = [(e.combatant_id, e.to_action) for e in result.events
              if e.kind == "AbortDeclared"]
    assert aborts == [("d", "block")]
    assert _grab_row(result.encounter.sessions[0])["blocked"] is True
    assert divergence(result.encounter.sessions[0]) == []


# -- F16: a held man uses NO Combat Maneuver but Strike (6E2 p.66, p.56) ---
# -- F17: and cannot move (6E2 p.63) --------------------------------------

def _free_and_held(*, mark_at):
    """a free, and the same a held by g; both menus, whole."""
    a = _fist(fighter("a", side=VILLAINS, dex=30)) if mark_at <= 1.0 else None
    free = _fight(mark_at=mark_at, attacker=a)
    held = _hold(free, grabber="g", held="a")
    return ({o.kind for o in _situation_for(free, "a").menu},
            {o.kind for o in _situation_for(held, "a").menu})


@pytest.mark.parametrize("kind,mark_at", [
    ("dodge", 4.0), ("block", 1.0), ("set", 4.0), ("brace", 4.0),
    ("move", 4.0), ("half_move", 4.0), ("disengage", 4.0),
])
def test_a_held_man_is_not_offered(kind, mark_at):
    """F16: Dodge, Block, Set and Brace are Combat Maneuvers (6E2 p.56's
    table), and by default he uses none but Strike (6E2 p.66). F17: he
    cannot use any form of movement (6E2 p.63). Each is offered to the
    same man free, so its absence is the hold's doing."""
    free, held = _free_and_held(mark_at=mark_at)
    assert kind in free
    assert kind not in held
    assert "escape_str" in held and "attack" in held


def test_a_held_man_cannot_walk_away():
    """F17 seam: the 12m Disengage he was offered free is refused once he is
    held (it put him 12m off while still in the hold)."""
    from kirby_combat.loop.registry import UnresolvableAction

    free = _fight(mark_at=4.0)
    walk = next(o for o in _situation_for(free, "a").menu
                if o.kind == "disengage")
    held = _hold(free, grabber="g", held="a")
    with pytest.raises(UnresolvableAction):
        resolve_chosen(held, held.combatants["a"], walk, template=TEMPLATE,
                       roller=Dice(face=3))
    assert Grab.is_grabbed(held, "a") == (True, "g")
    assert divergence(held) == []


def test_a_held_man_aborts_to_nothing():
    """F16 out of turn: Dodge, Block and Roll With A Punch are maneuvers too,
    so a held man has nothing to Abort to; free, he had all three."""
    from kirby_combat.loop.reactions import reaction_menu

    free = _fight(mark=_fist(fighter("d", side=HEROES)))
    punch = _offer(free, "d", "attack", "a")
    assert {o.kind for o in reaction_menu(free, free.combatants["d"], punch, "a")
            } >= {"dodge", "block", "roll_with_punch"}
    held = _hold(free, grabber="g", held="a")
    assert reaction_menu(held, held.combatants["d"], punch, "a") == []
