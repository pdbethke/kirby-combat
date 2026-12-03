"""Brace: a Zero Phase steadying of a Ranged attack (6E2 p.62, p.25).

6E2 p.62: a braced shooter gets +2 OCV that only offsets the Range Modifier
(it never makes it positive) and is at 1/2 DCV (DCV table, 6E2 p.39); being
Stunned ends it. 6E2 p.25 prices Brace as a Zero Phase Action, so his Attack
Action follows in the same Phase.

RULING (controller, 2026-12-03): the Brace holds until he moves or is
Stunned (p.62 names Stunned; moving ends it because he stands still to
Brace), so Set and Brace combine as p.62 allows.
RULING (Peter, 2026-12-03): a Brace lowers a Ranged money weapon's STR
Minimum by 5 (6E2 p.62, p.201), in a MONEY fight only. The range offset and
the 1/2 DCV apply in any fight.

Peter's own fighters (Ravel, Bokor) or hand-built purchases; no book items.
"""
from __future__ import annotations

import pytest
from conftest import LOOP_TERMS, fighter  # tests/loop/conftest.py
from kirby_combat.scene.scene import AmbientConditions, Position, Scene, SceneBounds
from kirby_dice import RandomRoller

import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
from kirby_combat.actions.brace import (
    BRACE,
    Brace,
    apply_brace_to_range_modifier,
    braced,
    record_brace_lost,
)
from kirby_combat.actions.recording import _fold_session_cvs
from kirby_combat.cv_modifiers import apply_cv_factor, effective_dcv_for
from kirby_combat.encounter import Encounter
from kirby_combat.ending import state_terms
from kirby_combat.loop import run_phase
from kirby_combat.loop.run import _situation_for
from kirby_combat.models import AttackInput, DiceValues
from kirby_combat.session.apply import apply_event
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.session.events import (
    ActionResolved,
    MovementResolved,
    make_author_engine,
)
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side
from kirby_combat.squads import KEEP_ORDERS
from kirby_combat.template import CombatTemplate

HEROES, VILLAINS = Side.named("heroes"), Side.named("villains")


def _session(apart_m: float, *, ravel=None, terms=LOOP_TERMS) -> CombatSession:
    ravel = ravel or fighter("ravel", side=HEROES, dex=30)
    bokor = fighter("bokor", side=VILLAINS, dex=10)
    scene = Scene(
        id="lot", name="Lot", bounds=SceneBounds(0, 0, 0, 100, 100, 10),
        surfaces=[], walls=[], hazards=[], ambient=AmbientConditions(),
        combatant_positions={"ravel": Position(5.0, 5.0, 0.0),
                             "bokor": Position(5.0 + apart_m, 5.0, 0.0)},
    )
    return state_terms(CombatSession.create(
        id="s", combatants=[ravel, bokor], scene=scene,
        template=CombatTemplate.default_6e_superheroic(),
        dice_roller=RandomRoller(seed=7)).start(), terms)


def _encounter(session) -> Encounter:
    return Encounter(id="e", turn=session.timeline.turn,
                     segment=session.timeline.segment, sessions=[session])


def _kinds(session, who="ravel"):
    return [a.kind for a in _situation_for(session, who).menu]


def _brace(session, who="ravel"):
    return Brace.declare(session, who)[0]


def _shot(session, *, who="ravel", at="bokor", distance_m):
    power = next(a for a in session.combatants[who].attacks if a.is_ranged)
    return AttackInput(attacker=session.combatants[who], target=session.combatants[at],
                       power=power, distance_m=distance_m, aim=None,
                       dice=DiceValues(), shots_fired=1)


def _move(session, who="ravel"):
    return apply_event(session, MovementResolved(
        id=f"mv-{len(session.event_log)}", session_id=session.id,
        sequence=len(session.event_log) + 1,
        timestamp=session.event_log[-1].timestamp, author=make_author_engine(),
        combatant_id=who, from_pos={"x": 5.0, "y": 5.0, "z": 0.0, "facing": 0.0},
        to_pos={"x": 6.0, "y": 5.0, "z": 0.0, "facing": 0.0}, move_type="run"))


def _stun(session, who="ravel"):
    return apply_event(session, ActionResolved(
        id=f"stun-{len(session.event_log)}", session_id=session.id,
        sequence=len(session.event_log) + 1,
        timestamp=session.event_log[-1].timestamp, author=make_author_engine(),
        declaration_event_id="",
        result_payload={"kind": "attack", "target_id": who,
                        "status_changes": ["Stunned"]}))


def _lost(session):
    return [(e.combatant_id, e.cause) for e in session.event_log
            if e.kind == "BraceLost"]


# ---------------------------------------------------------------------------
# The offer
# ---------------------------------------------------------------------------

def test_brace_offered_with_a_ranged_attack_only():
    assert BRACE in _kinds(_session(20))
    # A man whose only attack is his fists has nothing to steady.
    brawler = fighter("ravel", side=HEROES, dex=30, armed=False)
    kinds = _kinds(_session(1, ravel=brawler))
    assert "attack" in kinds or "strike" in kinds, "he can still punch"
    assert BRACE not in kinds
    # Not once he is braced, and not in a Phase he has moved in.
    assert BRACE not in _kinds(_brace(_session(20)))
    assert BRACE not in _kinds(_move(_session(20)))


def test_brace_is_a_zero_phase_action():
    from kirby_combat.action_time import ActionTime, time_of

    offer = next(a for a in _situation_for(_session(20), "ravel").menu
                 if a.kind == BRACE)
    assert time_of(offer) is ActionTime.ZERO


# ---------------------------------------------------------------------------
# What it does
# ---------------------------------------------------------------------------

def test_brace_offsets_range_only():
    assert apply_brace_to_range_modifier(-3) == -1
    assert apply_brace_to_range_modifier(0) == 0
    # At the attack door: 20m is -4 (6E2 p.40); braced it is -2.
    far = _session(20)
    plain = _fold_session_cvs(far, _shot(far, distance_m=20)).ocv_modifier
    steady = _fold_session_cvs(_brace(far), _shot(_brace(far), distance_m=20)).ocv_modifier
    assert steady - plain == 2
    # 4m has no Range Modifier: nothing to offset, and no bonus beyond it.
    near = _session(4)
    plain = _fold_session_cvs(near, _shot(near, distance_m=4)).ocv_modifier
    steady = _fold_session_cvs(_brace(near), _shot(_brace(near), distance_m=4)).ocv_modifier
    assert steady == plain


def test_braced_is_half_dcv():
    session = _session(20)
    base = int(session.combatants["ravel"].combat_stats().dcv)
    assert effective_dcv_for(session, "ravel") == base
    assert effective_dcv_for(_brace(session), "ravel") == apply_cv_factor(base, 0.5)


def test_moving_or_being_stunned_ends_the_brace():
    moved = _move(_brace(_session(20)))
    assert not braced(moved, "ravel")
    moved = record_brace_lost(moved)
    assert _lost(moved) == [("ravel", "moved")]
    assert _lost(record_brace_lost(moved)) == [("ravel", "moved")], "written once"

    stunned = _stun(_brace(_session(20)))
    assert not braced(stunned, "ravel")
    assert effective_dcv_for(stunned, "ravel") == apply_cv_factor(
        int(stunned.combatants["ravel"].combat_stats().dcv), 0.5), (
        "Stunned and braced must not halve twice: the Brace is gone")
    assert _lost(record_brace_lost(stunned)) == [("ravel", "stunned")]


def test_the_brace_holds_across_phases_until_it_ends():
    """RULING (controller, 2026-12-03): it holds past his attack and into
    his next Phase, so a Set after it combines with it (6E2 p.62)."""
    from kirby_combat.actions.set_action import Set

    session = Set.declare(_brace(_session(20)), "ravel", target_id="bokor")[0]
    assert braced(session, "ravel")
    assert Set.ocv_bonus(session, "ravel", target_id="bokor") == 1


# ---------------------------------------------------------------------------
# The seam: offered, resolved, folded, replayed
# ---------------------------------------------------------------------------

class _BracesThenShoots:
    def __init__(self):
        self.menus = []

    def give_orders(self, page):
        return KEEP_ORDERS

    def choose(self, situation):
        if getattr(situation, "out_of_turn", None) is not None:
            return situation.menu[0].action_id
        kinds = [a.kind for a in situation.menu]
        self.menus.append((situation.actor.id, kinds))
        for kind in (BRACE, "attack", "dodge"):
            for a in situation.menu:
                if a.kind == kind:
                    return a.action_id
        return situation.menu[0].action_id


def test_brace_offered_resolved_folded_and_replayed():
    chooser = _BracesThenShoots()
    first = run_phase(_encounter(_session(20)), chooser,
                      roller=RandomRoller(seed=3), on_unresolvable="raise")
    assert first.actor_id == "ravel" and first.kind == BRACE
    assert [e.kind for e in first.events if e.kind == "Braced"] == ["Braced"]
    assert not [e for e in first.events if e.kind == "PhaseSpent"], (
        "a Zero Phase Action leaves the Phase his (6E2 p.25)")
    assert braced(first.session, "ravel")
    assert divergence(first.session) == []

    second = run_phase(first.encounter, chooser, roller=RandomRoller(seed=4),
                       on_unresolvable="raise")
    assert second.actor_id == "ravel" and second.kind == "attack"
    assert BRACE not in chooser.menus[-1][1]
    # Folded: the shot he took carried the braced Range Modifier (-4 -> -2).
    plain = _session(20)
    assert (_fold_session_cvs(first.session, _shot(first.session, distance_m=20)).ocv_modifier
            - _fold_session_cvs(plain, _shot(plain, distance_m=20)).ocv_modifier) == 2
    assert braced(second.session, "ravel"), "it holds past his attack"
    assert divergence(second.session) == []

    # Replayed from the wire: the rows round-trip and say the same thing.
    from kirby_combat.serialization import from_dict, to_dict

    rows = [from_dict(to_dict(e)) for e in second.session.event_log]
    assert [r.kind for r in rows] == [e.kind for e in second.session.event_log]


def test_a_move_in_the_loop_writes_brace_lost():
    """The loop writes `BraceLost` at the end of the Phase that ended it."""
    class _BracesThenMoves(_BracesThenShoots):
        def choose(self, situation):
            if getattr(situation, "out_of_turn", None) is not None:
                return situation.menu[0].action_id
            for kind in (BRACE, "half_move", "move", "dodge"):
                for a in situation.menu:
                    if a.kind == kind:
                        return a.action_id
            return situation.menu[0].action_id

    chooser = _BracesThenMoves()
    first = run_phase(_encounter(_session(20)), chooser,
                      roller=RandomRoller(seed=3), on_unresolvable="raise")
    second = run_phase(first.encounter, chooser, roller=RandomRoller(seed=4),
                       on_unresolvable="raise")
    assert second.actor_id == "ravel" and second.kind in ("half_move", "move")
    assert [(e.combatant_id, e.cause) for e in second.events
            if e.kind == "BraceLost"] == [("ravel", "moved")]
    assert not braced(second.session, "ravel")
    assert divergence(second.session) == []


# ---------------------------------------------------------------------------
# STR Minimum: a MONEY fight's Ranged money weapon only
# ---------------------------------------------------------------------------

@pytest.fixture
def _money():
    from tests.corpus import require_template
    require_template()


def _str_fixtures():
    import test_str_minimum as T
    return T


def test_brace_lowers_a_ranged_money_weapons_minimum_by_five(_money):
    from fixtures.terms import MONEY_LAST_SIDE_STANDING_AUTO as MONEY

    from kirby_combat.money_gear import (
        effective_str_minimum,
        money_source_of,
        str_minimum_deltas,
    )

    T = _str_fixtures()
    session = T._fight(MONEY, T._man("m", "a", strength=10, equipment=[T._pistol("12")]),
                       T._man("o", "b"))
    pistol = T._attack(session, "m", "Pistol")
    purchase = money_source_of(session, "m", pistol)[2]
    assert effective_str_minimum(session, attacker_id="m", power=pistol,
                                 purchase=purchase, shots=1, braced=False) == 12
    assert effective_str_minimum(session, attacker_id="m", power=pistol,
                                 purchase=purchase, shots=1, braced=True) == 7
    assert str_minimum_deltas(session, "m", pistol, shots=1) == (-1, -1)
    steady = _brace(session, "m")
    assert str_minimum_deltas(steady, "m", pistol, shots=1) == (0, 0)
    # A hand-to-hand weapon is not steadied by a Brace: its minimum stands.
    blade = T._fight(MONEY, T._man("m", "a", strength=10, equipment=[T._knife(2, "15")]),
                     T._man("o", "b"))
    knife = T._attack(blade, "m", "Knife")
    knife_purchase = money_source_of(blade, "m", knife)[2]
    assert effective_str_minimum(blade, attacker_id="m", power=knife,
                                 purchase=knife_purchase, shots=1, braced=True) == 15


def test_points_fight_brace_has_no_str_effect(_money):
    from fixtures.terms import POINTS_LAST_SIDE_STANDING_AUTO as POINTS

    from kirby_combat.money_gear import str_minimum_deltas

    T = _str_fixtures()
    session = T._fight(POINTS, T._man("m", "a", strength=5, equipment=[T._pistol("12")]),
                       T._man("o", "b"))
    pistol = T._attack(session, "m", "Pistol")
    steady = _brace(session, "m")
    assert str_minimum_deltas(steady, "m", pistol, shots=1) == (0, 0)
    # The range offset and the 1/2 DCV still apply in a POINTS fight.
    def ocv(s):
        return _fold_session_cvs(s, AttackInput(
            attacker=s.combatants["m"], target=s.combatants["o"], power=pistol,
            distance_m=20, aim=None, dice=DiceValues(), shots_fired=1)).ocv_modifier
    assert ocv(steady) - ocv(session) == 2
    base = int(session.combatants["m"].combat_stats().dcv)
    assert effective_dcv_for(steady, "m") == apply_cv_factor(base, 0.5)
