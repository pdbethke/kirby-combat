"""RULING F14, round 4: ONE fold, and every reader of a combat value uses it.

6E2 p.36-37 (codex p.38-39), paraphrased: every additive modifier (a
maneuver's own OCV among them), then one halving however many sources ask
for it, then the cut to 0. And a DCV is never reduced below 0, whatever
modifiers apply (codex p.39); only an OCV may go negative.

Round 3 put the two attack doors on `cv_modifiers.fold_cv`. These are the
readers that still folded their own way (size-rereview3.md B1-B4, B7): the
Block roll, Rolling With A Punch, the priced Block odds, the Grab's own
Attack Roll and the menu's "OCV X vs DCV Y, needs N-". Each test is a case
where the old number differs, driven offer -> resolved -> folded, with
replay parity. Fighters are OCV 9 / DCV 5 (tests/loop/conftest.py); the
Grab's numbers are 6E2 p.66 (codex p.68): a man in a hold is at 1/2 OCV
against anyone but the man holding him, and both men are at 1/2 DCV.
"""
from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

from conftest import blast, fighter  # tests/loop/conftest.py
from fixtures.terms import terms_stated
from shaped import TEMPLATE, Dice, scene_with

import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
from kirby_combat.actions.reactive.block import Block
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.loop.run import _situation_for
from kirby_combat.models import AttackInput, DiceValues
from kirby_combat.resolution.to_hit import resolve_to_hit
from kirby_combat.session.apply import apply_event
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.session.events import ActionResolved, make_author_engine
from kirby_combat.session.parity import divergence
from kirby_combat.side import Side
from kirby_combat.synthetic import synthetic_combatant

VILLAINS, HEROES = Side.named("villains"), Side.named("heroes")
MARTIAL_BLOCK = ("Martial Block", "Block, Abort", "+2", "+2")


def _fist(c):
    c.attacks[:] = [blast(f"{c.id}-fist", dice=6, range_m=0)]
    return c


def _fight(*, mark_at: float = 1.0, mark=None, attacker=None,
           template=TEMPLATE):
    """``a`` at the origin, ``d`` ``mark_at`` metres off, and ``g`` beside
    ``d``, who can take hold of either of them."""
    scene = scene_with({"a": (0.0, 0.0, 0.0), "d": (mark_at, 0.0, 0.0),
                        "g": (mark_at, 1.0, 0.0)})
    return terms_stated(CombatSession.create(
        id="s", combatants=[attacker or fighter("a", side=VILLAINS, dex=30),
                            mark or fighter("d", side=HEROES),
                            fighter("g", side=VILLAINS)],
        scene=scene, template=template, dice_roller=Dice(face=3),
    ).start())


def _row(session, payload):
    return apply_event(session, ActionResolved(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=datetime.now(UTC),
        author=make_author_engine(), declaration_event_id="",
        result_payload=payload))


def _hold(session, *, grabber: str, held: str):
    """A hold already taken: the row `Grab.is_grabbed` folds."""
    return _row(session, {"type": "grab", "success": True,
                          "attacker_id": grabber, "target_id": held,
                          "attacker_str": 15, "target_str": 15})


def _stunned(session, who):
    return _row(session, {"kind": "attack", "target_id": who,
                          "status_changes": ["Stunned"]})


def _martial_block(c):
    name, effect, ocv, dcv = MARTIAL_BLOCK
    c.hero.martial_arts = [SimpleNamespace(
        xmlid="MANEUVER", effect=effect, ocv=ocv, dcv=dcv, display=name,
        category="Hand To Hand", damage_type=0, id="mv-0", phase="1/2", dc=0,
        add_str=False)]
    return c


def _offer(session, actor, kind, target):
    return next(o for o in _situation_for(session, actor).menu
                if o.kind == kind and o.target_id == target)


# -- DCV is never below 0 (codex p.39) ---------------------------------------

def test_dcv_is_never_below_0_but_ocv_may_be():
    from kirby_combat.cv_modifiers import CombatValue, fold_cv

    assert fold_cv(3, cv=CombatValue.DCV, additions=[-5], factors=[]) == 0
    # a leg wound (-2) on DCV 1 while Stunned (1/2): 0, not -1 "halved worse"
    assert fold_cv(1, cv=CombatValue.DCV, additions=[-2], factors=[0.5]) == 0
    assert fold_cv(2, cv=CombatValue.OCV, additions=[-6], factors=[0.5]) == -6


def test_the_fold_must_be_told_which_value_it_folds():
    import pytest

    from kirby_combat.cv_modifiers import fold_cv

    with pytest.raises(TypeError):
        fold_cv(3, additions=[], factors=[])            # no default
    with pytest.raises(TypeError, match="CombatValue"):
        fold_cv(3, cv="dcv", additions=[], factors=[])


def test_a_dcv_3_man_under_minus_5_is_hit_on_ocv_plus_11():
    """The attacker's target number against DCV 0 is OCV + 11 (codex p.39).
    It was 9 + 11 + 2 = 22: a DCV of -2 gave every attacker +2."""
    target = synthetic_combatant(
        id="d", name="d", ocv=9, dcv=3, omcv=5, dmcv=5, spd=4, dex=20, ego=15,
        str_=15, con=18, pre=15, rec=6, pd=4, ed=4, rpd=2, red=2, md=3,
        power_defense=0, flash_defense=0, max_stun=40, max_body=12,
        max_end=40, current_stun=40, current_body=12, current_end=40,
        side=HEROES, attacks=[])
    attacker = fighter("a", side=VILLAINS)
    roll = resolve_to_hit(AttackInput(
        attacker=attacker, target=target, power=attacker.attacks[0],
        distance_m=None, aim=None, dice=DiceValues(to_hit=[3, 3, 3]),
        dcv_modifier=-5, shots_fired=1), TEMPLATE)
    assert roll.effective_dcv == 0
    assert roll.target_number == 9 + 11


def test_a_dcv_1_man_with_a_leg_wound_while_stunned_is_dcv_0():
    target = synthetic_combatant(
        id="d", name="d", ocv=9, dcv=1, omcv=5, dmcv=5, spd=4, dex=20, ego=15,
        str_=15, con=18, pre=15, rec=6, pd=4, ed=4, rpd=2, red=2, md=3,
        power_defense=0, flash_defense=0, max_stun=40, max_body=12,
        max_end=40, current_stun=40, current_body=12, current_end=40,
        side=HEROES, attacks=[])
    attacker = fighter("a", side=VILLAINS)
    roll = resolve_to_hit(AttackInput(
        attacker=attacker, target=target, power=attacker.attacks[0],
        distance_m=None, aim=None, dice=DiceValues(to_hit=[3, 3, 3]),
        dcv_modifier=-2, dcv_factors=(0.5,), shots_fired=1), TEMPLATE)
    assert roll.effective_dcv == 0
    assert roll.target_number == 9 + 11


# -- B1: the Block roll -------------------------------------------------------

def _block_against_the_punch(session):
    s, _ = Block.declare(session, "d")
    punch = _offer(s, "a", "attack", "d")
    return resolve_chosen(s, s.combatants["a"], punch, template=TEMPLATE,
                          roller=Dice(face=1))


def test_a_held_martial_blocker_folds_his_maneuver_before_the_halving():
    """d is held by g and Blocks a's punch with a Martial Block (+2 OCV,
    6E2 p.93). (9 + 2) / 2 = 6 (rounded his way): the maneuver is an
    addition, the Grab's 1/2 OCV against anyone but his grabber the one
    halving. It was 9 + 2 = 11: no Grab read at all."""
    session = _hold(_fight(mark=_martial_block(fighter("d", side=HEROES)),
                           attacker=_fist(fighter("a", side=VILLAINS, dex=30))),
                    grabber="g", held="d")
    out = _block_against_the_punch(session)
    blocks = [e.result_payload for e in out.session.event_log
              if getattr(e, "result_payload", {}).get("kind") == "block"]
    assert [b["blocker_ocv"] for b in blocks] == [6]
    assert divergence(out.session) == []


# -- B2: Rolling With A Punch -------------------------------------------------

def test_a_held_man_rolling_with_a_punch_folds_the_minus_2_before_the_halving():
    """6E2 p.90's -2 OCV is an addition: (9 - 2) / 2 = 4 (rounded his way).
    It was 9 - 2 = 7, with no Grab read."""
    from kirby_combat.actions.reactive.roll_with_punch import declare_ready

    session = declare_ready(
        _hold(_fight(attacker=_fist(fighter("a", side=VILLAINS, dex=30))),
              grabber="g", held="d"), "d", "a")
    punch = _offer(session, "a", "attack", "d")
    out = resolve_chosen(session, session.combatants["a"], punch,
                         template=TEMPLATE, roller=Dice(face=1))
    rolled = [e.result_payload for e in out.session.event_log
              if getattr(e, "result_payload", {}).get("kind") == "roll_with_punch"]
    assert [r["defender_ocv"] for r in rolled] == [4]
    assert divergence(out.session) == []


# -- B3: the priced Block odds -------------------------------------------------

def test_the_block_odds_price_the_roll_the_block_makes():
    """The held Martial Blocker's roll is 11 + 6 - 9 = 8 or less: 56 in 216.
    The odds read the sheet (11 + 11 - 9 = 13-, 181 in 216)."""
    from kirby_combat.odds import block_chance

    session = _hold(_fight(mark=_martial_block(fighter("d", side=HEROES))),
                    grabber="g", held="d")
    chance = block_chance(session.combatants["d"], session.combatants["a"],
                          session=session)
    assert abs(chance - 56 / 216) < 1e-9


# -- B4: the Grab's own Attack Roll -----------------------------------------

def _grab_row(session):
    return next(e.result_payload for e in reversed(session.event_log)
                if getattr(e, "result_payload", {}).get("type") == "grab")


def test_a_grab_at_a_stunned_man_reads_his_half_dcv():
    """6E2 p.106: Stunned is 1/2 DCV, 5 -> 3. The Grab rolled against the
    sheet's 5."""
    session = _stunned(_fight(), "d")
    out = resolve_chosen(session, session.combatants["a"],
                         _offer(session, "a", "grab", "d"),
                         template=TEMPLATE, roller=Dice(face=3))
    row = _grab_row(out.session)
    assert (row["effective_ocv"], row["effective_dcv"]) == (8, 3)
    assert divergence(out.session) == []


def test_a_held_man_grabbing_a_third_folds_the_minus_1_before_the_halving():
    """a is held by g; his Grab at d would be (9 - 1) / 2 = 4 OCV (6E2 p.66)
    against d's full 5 -- the fold the Grab's door makes (it was 9 - 1 = 8).
    By default a Grabbed man may not Grab at all (RULING F16, codex p.68):
    it is neither offered nor resolvable, so the fold is asked directly."""
    from kirby_combat.actions.grab import GRAB_OCV_MODIFIER
    from kirby_combat.actions.recording import _fold_session_cvs
    from kirby_combat.enumeration import LegalAction
    from kirby_combat.loop.registry import RefusedWhileHeld
    from kirby_combat.loop.resolvers import person_attack_input
    from kirby_combat.sense_penalties import HTH

    session = _hold(_fight(), grabber="g", held="a")
    a, d = session.combatants["a"], session.combatants["d"]
    attack = person_attack_input(session, a, d, a.str_strike_view(),
                                 template=TEMPLATE, dice=DiceValues(to_hit=[3, 3, 3]),
                                 ocv_modifier=GRAB_OCV_MODIFIER)
    roll = resolve_to_hit(_fold_session_cvs(session, attack, HTH), TEMPLATE)
    assert (roll.effective_ocv, roll.effective_dcv) == (4, 5)
    assert not [o for o in _situation_for(session, "a").menu if o.kind == "grab"]
    import pytest

    with pytest.raises(RefusedWhileHeld):
        resolve_chosen(session, a, LegalAction(
            action_id="grab:d", kind="grab", target_id="d", power_xmlid="GRAB",
            power_name="Grab", summary="a Grab"), template=TEMPLATE,
            roller=Dice(face=3))
    assert divergence(session) == []


# -- B7: the menu's to-hit text ---------------------------------------------

_SHOWN = re.compile(r"OCV (-?\d+) vs DCV (-?\d+) — needs (-?\d+)- on 3d6")


def test_the_menu_shows_the_number_the_roll_uses():
    """a, held by g, blasts d 4m off: 1/2 OCV against anyone but g, so OCV 5
    vs DCV 5, needs 11-. The menu printed the sheet: OCV 9, needs 15-."""
    session = _hold(_fight(mark_at=4.0), grabber="g", held="a")
    offer = next(o for o in _situation_for(session, "a").menu
                 if o.kind == "attack" and o.target_id == "d")
    shown = _SHOWN.search(offer.summary)
    assert shown, offer.summary
    ocv, dcv, needs = map(int, shown.groups())
    out = resolve_chosen(session, session.combatants["a"], offer,
                         template=TEMPLATE, roller=Dice(face=3))
    row = next(e.result_payload for e in reversed(out.session.event_log)
               if getattr(e, "result_payload", {}).get("target_id") == "d"
               and "hit" in e.result_payload)
    assert (ocv, dcv) == (row["effective_ocv"], row["target_dcv"]) == (5, 5)
    assert needs == row["effective_ocv"] + 11 - row["target_dcv"] == 11
    assert f"OCV {ocv} vs his DCV" in offer.judged_summary
    assert divergence(out.session) == []
