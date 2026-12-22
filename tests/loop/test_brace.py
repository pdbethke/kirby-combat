"""Brace: a Zero Phase steadying of a Ranged attack (6E2 p.60, p.23).

6E2 p.60: a braced shooter gets +2 OCV good only against Range penalties
(up to 0 and no further) and is at 1/2 DCV (DCV table, 6E2 p.37); being
Stunned ends it. 6E2 p.23 prices Brace as a Zero Phase Action, so his Attack
Action follows in the same Phase.

RULING (controller, 2026-12-03): the Brace holds until he moves or is
Stunned (p.60 names Stunned; moving ends it on our reading of p.60 that
bracing means keeping still), so Set and Brace combine as p.60 allows.
6E2 p.60: a Brace lowers a Ranged weapon's STR Minimum by 5 (with p.199);
MONEY-only scope RULING (Peter, 2026-12-03). The range offset and
the 1/2 DCV apply in any fight.

Peter's own fighters (Ravel, Bokor) or hand-built purchases; no book items.
"""
from __future__ import annotations

from dataclasses import replace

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
from kirby_combat.loop import run_guarded_phase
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
from tests.guards import OUT_OF_REACH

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


def _built(id_, powers):
    """A hand-built Heroic man with only ``powers`` (no book items)."""
    from kirby_cost.io.build_json import build_from_json

    from kirby_combat.hero_view import HeroCombatant
    from tests.corpus import require_template

    require_template()
    chars = [{"xmlid": x, "levels": 0} for x in (
        "STR", "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED", "REC",
        "OCV", "DCV")]
    hero = build_from_json({
        "name": id_, "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0, "characteristics": chars,
        "powers": list(powers), "skills": [], "perks": [], "talents": [],
        "martial_arts": [], "disadvantages": [], "equipment": [],
    })
    return replace(HeroCombatant.from_build(hero, id=id_), side=HEROES)


@pytest.mark.parametrize("power", [
    {"id": "990201", "xmlid": "FLASH", "name": "Glare", "levels": 3,
     "option_id": "SIGHTGROUP"},
    {"id": "990202", "xmlid": "ENTANGLE", "name": "Web", "levels": 2},
])
def test_brace_offered_for_any_ranged_attack(power):
    """6E2 p.60 steadies any Ranged attack: a man whose only one is a Flash
    or an Entangle (a build power, not an `AttackPower`) is offered Brace,
    ranged by the cost engine's own range (`actions.adjust.range_m`)."""
    shooter = _built("ravel", [power])
    menu = _situation_for(_session(10, ravel=shooter), "ravel").menu
    assert any(a.kind in ("flash", "entangle") for a in menu)
    assert not any(a.kind == "attack" and a._attack_view.is_ranged for a in menu)
    assert BRACE in [a.kind for a in menu]


@pytest.mark.parametrize("power,kind", [
    ({"id": "990203", "xmlid": "FORCEWALL", "name": "Wall", "levels": 3,
      "pdlevels": 3}, "force_wall"),
    ({"id": "990204", "xmlid": "AID", "name": "Boost", "levels": 3,
      "option_id": "STR", "modifiers": [{"xmlid": "RANGED"}]}, "aid"),
    ({"id": "990205", "xmlid": "HEALING", "name": "Mend", "levels": 3,
      "modifiers": [{"xmlid": "RANGED"}]}, "heal"),
])
def test_no_brace_for_a_ranged_power_that_attacks_nobody(power, kind):
    """RULING (Peter, 2026-12-04), on 6E2 p.60: Brace steadies an ATTACK,
    a power that hurts or hampers a target. Raising a Barrier, or a Ranged
    Aid or Healing, is rolled at range but attacks nobody: no Brace."""
    shooter = _built("ravel", [power])
    kinds = [a.kind for a in _situation_for(_session(10, ravel=shooter), "ravel").menu]
    assert BRACE not in kinds


@pytest.mark.parametrize("kind", ["force_wall", "aid", "heal"])
def test_a_ranged_offer_that_threatens_nobody_is_no_steady_shot(kind):
    """The rule itself, on an offer the cost engine gives a range: a kind
    `defences` files as no threat to a man is not steadied (RULING, Peter,
    2026-12-04, 6E2 p.60). A Flash so ranged is."""
    from types import SimpleNamespace

    from kirby_combat.actions.brace import _a_steady_shot
    from kirby_combat.enumeration import LegalAction

    view = SimpleNamespace(range="Yes", range_value=30, is_ranged=True)

    def offer(k):
        return LegalAction(action_id=k, kind=k, target_id="bokor",
                           power_xmlid=None, power_name=None, summary="",
                           _attack_view=view)

    assert _a_steady_shot(offer(kind), session=None, actor_id="ravel") is False
    assert _a_steady_shot(offer("flash"), session=None, actor_id="ravel") is True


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
    # At the attack door: 20m is -4 (6E2 p.38); braced it is -2.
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
    his next Phase, so a Set after it combines with it (6E2 p.60)."""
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


class _ShootsOnly(_BracesThenShoots):
    """Never braces: the unbraced control."""

    def choose(self, situation):
        if getattr(situation, "out_of_turn", None) is not None:
            return situation.menu[0].action_id
        return next(a.action_id for a in situation.menu if a.kind == "attack")


def _fired_ocv(result) -> int:
    """The effective OCV recorded on the attack this Phase made."""
    (ocv,) = [e.result_payload["effective_ocv"] for e in result.events
              if e.kind == "ActionResolved"
              and (e.result_payload or {}).get("effective_ocv") is not None]
    return ocv


def test_brace_offered_resolved_folded_and_replayed():
    chooser = _BracesThenShoots()
    first = run_guarded_phase(_encounter(_session(20)), chooser,
                              roller=RandomRoller(seed=3), on_unresolvable="raise",
                              guards=OUT_OF_REACH, campaign=None)
    assert first.actor_id == "ravel" and first.kind == BRACE
    assert [e.kind for e in first.events if e.kind == "Braced"] == ["Braced"]
    assert not [e for e in first.events if e.kind == "PhaseSpent"], (
        "a Zero Phase Action leaves the Phase his (6E2 p.23)")
    assert braced(first.session, "ravel")
    assert divergence(first.session) == []

    second = run_guarded_phase(first.encounter, chooser, roller=RandomRoller(seed=4),
                               on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)
    assert second.actor_id == "ravel" and second.kind == "attack"
    assert BRACE not in chooser.menus[-1][1]
    # Folded: the shot he actually fired carried the braced Range Modifier
    # (-4 -> -2 at 20m, 6E2 p.38), against the same shot fired unbraced.
    control = run_guarded_phase(_encounter(_session(20)), _ShootsOnly(),
                                roller=RandomRoller(seed=4), on_unresolvable="raise",
                                guards=OUT_OF_REACH, campaign=None)
    assert control.actor_id == "ravel" and control.kind == "attack"
    assert _fired_ocv(second) - _fired_ocv(control) == 2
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
    first = run_guarded_phase(_encounter(_session(20)), chooser,
                              roller=RandomRoller(seed=3), on_unresolvable="raise",
                              guards=OUT_OF_REACH, campaign=None)
    second = run_guarded_phase(first.encounter, chooser, roller=RandomRoller(seed=4),
                               on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)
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


# ---------------------------------------------------------------------------
# A Stun ends it for good, record or no record (6E2 p.60, p.105)
# ---------------------------------------------------------------------------

class _BracesOnceThenDodges(_BracesThenShoots):
    def __init__(self):
        super().__init__()
        self.braced_once = False

    def choose(self, situation):
        if getattr(situation, "out_of_turn", None) is not None:
            return situation.menu[0].action_id
        if situation.actor.id == "ravel" and not self.braced_once:
            self.braced_once = True
            return BRACE
        return next(a.action_id for a in situation.menu if a.kind == "dodge")


def test_a_stun_ends_the_brace_past_his_recovery_in_the_loop():
    from kirby_combat.statuses import stunned_or_recovering_for

    chooser = _BracesOnceThenDodges()
    r = run_guarded_phase(_encounter(_session(20)), chooser, roller=RandomRoller(seed=3),
                          on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)
    assert r.kind == BRACE and braced(r.session, "ravel")
    enc = Encounter(id="e", turn=r.encounter.turn, segment=r.encounter.segment,
                    sessions=[_stun(r.session)])
    seen_recovered = False
    for _ in range(8):                      # past Segment 3 (recovery) and 6
        r = run_guarded_phase(enc, chooser, roller=RandomRoller(seed=5),
                              on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)
        enc = r.encounter
        seen_recovered |= not stunned_or_recovering_for(r.session, "ravel")
        assert not braced(r.session, "ravel")
    assert seen_recovered, "the test must reach past his recovery (6E2 p.105)"
    assert _lost(r.session) == [("ravel", "stunned")]
    assert divergence(r.session) == []


def test_a_stun_ends_the_brace_with_no_brace_lost_row():
    """The rule needs no record: a Stun applied straight to the log, then
    worn off, still ended the Brace, and no `BraceLost` was ever written."""
    from datetime import timedelta

    from kirby_combat.session.events import SegmentAdvanced
    from kirby_combat.statuses import stunned_or_recovering_for

    session = _stun(_brace(_session(20)))
    segment = session.timeline.segment
    turn = session.timeline.turn
    for _ in range(6):                      # through his recovery Phase and on
        nxt = segment % 12 + 1
        turn = turn + 1 if nxt == 1 else turn
        session = apply_event(session, SegmentAdvanced(
            id=f"seg-{len(session.event_log)}", session_id=session.id,
            sequence=len(session.event_log) + 1,
            timestamp=session.event_log[-1].timestamp + timedelta(seconds=1),
            author=make_author_engine(), from_segment=segment,
            to_segment=nxt, to_turn=turn))
        segment = nxt
    assert not stunned_or_recovering_for(session, "ravel"), (
        "he has recovered: a present-tense check would call him braced again")
    assert _lost(session) == []
    assert not braced(session, "ravel")
    assert effective_dcv_for(session, "ravel") == int(
        session.combatants["ravel"].combat_stats().dcv)


def test_no_brace_when_every_ranged_offer_moves_him():
    """A Brace before a move-and-shoot is spent by the move (RULING,
    controller, 2026-12-03), so it is not offered for one."""
    from kirby_combat.actions.brace import brace_offers

    session = _session(20)
    menu = _situation_for(session, "ravel").menu
    ranged = [a for a in menu if a._attack_view is not None and a._attack_view.is_ranged]
    assert ranged
    moving = [replace(a, kind="move_strike") for a in ranged]
    assert brace_offers(session, session.combatants["ravel"], moving) == []
    assert brace_offers(session, session.combatants["ravel"], ranged) != []


@pytest.mark.parametrize("mods,offered", [
    ((), True),                            # Standard Range: +2 vs the Range Modifier
    (("LOS",), False),                     # 6E1 p.344: no Range Modifier to cancel
    (("NORANGEMODIFIER",), False),
])
def test_no_brace_for_an_attack_with_no_range_modifier(mods, offered):
    """RULING F8 (controller, 2026-12-05): Brace's +2 cancels only the Range
    Modifier (6E2 p.60); an attack that takes none steadies nothing, and
    he would pay 1/2 DCV for it. (Unless a STR Minimum bites: the MONEY
    case, `money_gear.str_minimum_deltas`; a power has none.)"""
    shooter = _built("ravel", [{"id": "990206", "xmlid": "ENERGYBLAST",
                                "name": "Zap", "levels": 6, "input": "ED",
                                "modifiers": [{"xmlid": m} for m in mods]}])
    kinds = [a.kind for a in _situation_for(_session(10, ravel=shooter), "ravel").menu]
    assert (BRACE in kinds) is offered


@pytest.mark.parametrize("deltas,steady", [((0, 0), False), ((-1, -1), True)])
def test_a_str_minimum_makes_a_no_range_modifier_attack_worth_bracing(
        monkeypatch, deltas, steady):
    """RULING F8's exception: when a STR Minimum bites on the attack now
    (MONEY gear he is short of STR for), the Brace's -5 STR Minimum (6E2
    p.60, p.199) is its gain, so it is offered though there is no Range
    Modifier to cancel."""
    from shaped import shaped_blast

    import kirby_combat.money_gear as money_gear
    from kirby_combat.actions.brace import _a_steady_shot
    from kirby_combat.enumeration import LegalAction

    monkeypatch.setattr(money_gear, "str_minimum_deltas",
                        lambda session, actor_id, power, *, shots: deltas)
    gun = replace(shaped_blast("gun", 2), range_m=0.0, line_of_sight=True,
                  no_range_modifier=True, is_ranged=True)
    offer = LegalAction(action_id="attack:gun", kind="attack", target_id="bokor",
                        power_xmlid="RKA", power_name="gun", summary="",
                        _attack_view=gun)
    assert _a_steady_shot(offer, session=None, actor_id="ravel") is steady


@pytest.mark.parametrize("kind,action_id,shots", [
    ("attack", "attack:gun", 1),
    ("autofire", "autofire:bokor:gun:5", 5),
    ("autofire_spray", "autofire_spray:line:gun:3", 3),
])
def test_the_str_minimum_is_asked_for_the_offers_own_shots(monkeypatch, kind,
                                                           action_id, shots):
    """Re-review M4 gap. The listed STR Minimum includes Autofire's +5 and a
    single shot takes it back off (6E2 p.199; Peter's ruling 2026-12-03), so
    a man able to fire one shot can be short for the burst. F8's exception
    asked `shots=1` for every offer; it asks the offer's own shot count, as
    the attack door does (`attack.shots_fired`)."""
    from shaped import shaped_blast

    import kirby_combat.money_gear as money_gear
    from kirby_combat.actions.brace import _a_steady_shot
    from kirby_combat.enumeration import LegalAction

    asked: list[int] = []

    def deltas(session, actor_id, power, *, shots):
        asked.append(shots)
        return (0, 0) if shots == 1 else (-1, -1)

    monkeypatch.setattr(money_gear, "str_minimum_deltas", deltas)
    gun = replace(shaped_blast("gun", 2), range_m=0.0, line_of_sight=True,
                  no_range_modifier=True, is_ranged=True)
    offer = LegalAction(action_id=action_id, kind=kind, target_id="bokor",
                        power_xmlid="RKA", power_name="gun", summary="",
                        _attack_view=gun)
    assert _a_steady_shot(offer, session=None, actor_id="ravel") is (shots > 1)
    assert asked == [shots]
