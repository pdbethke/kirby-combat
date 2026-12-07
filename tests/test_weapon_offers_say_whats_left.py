"""The draw, drop and pick-up offers say how much ammunition the weapon has.

THE DEFECT (O.K. Corral, qwen4 seat, seed 1, 2026-12-07). Doc Holliday let his
empty shotgun fall to draw his Colt, then took the same empty shotgun back up
in the same Phase, giving as his reason that "my holstered revolver may be
empty" --- twice. The engine counts every Charge (`charges.spent_charges`) and
takes an empty gun's attacks off the menu, but not one of the offers a chooser
reads said what was left: "Draw your Colt", "Let your Shotgun fall", "Pick up
your Shotgun". Computed, correct, delivered nowhere.

THE RULES the wording states: Charges are uses (6E1 p.332); a power whose
Charges have no Clips holds one clip and cannot reload in the fight, and a
spare clip is changed in a Full Phase (6E1 p.369). A power nothing limits
says nothing: unlimited is not "full".
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest

from tests.conftest_grips import OAF, TWO_HANDS, gun, gunman, session_of, weapon_id
from kirby_combat.actions.martial_offers import pick_up_offers
from kirby_combat.grips import BOTH, HOLSTERED, Grip, state_grips
from kirby_combat.holster import DRAW, DROP, hand_offers
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.session.apply import apply_event
from kirby_combat.session.events import ChargeSpent, make_author_engine
from kirby_combat.template import RAW_HEROIC
from kirby_combat.weapons import weapons_in_play
from kirby_dice import FakeRoller

import kirby_combat.loop  # noqa: F401  (registers the resolvers)

SIX = {"xmlid": "CHARGES", "option_id": "SIX", "base_cost": -0.75}
TWO = {"xmlid": "CHARGES", "option_id": "TWO", "base_cost": -1.5}
TWO_IN_TWO_CLIPS = {**TWO, "adders": [{"xmlid": "CLIPS", "levels": 1, "base_cost": 0.0,
                                       "selected": True}]}


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _doc(shotgun_charges, colt_charges=SIX):
    shotgun = {**gun("sg", "Shotgun"), "modifiers": [OAF, TWO_HANDS, shotgun_charges]}
    colt = {**gun("colt", "Colt"), "modifiers": [OAF, colt_charges]}
    doc = gunman("doc", shotgun, colt)
    session = session_of(doc, template=RAW_HEROIC)
    return state_grips(session, "doc", [Grip(weapon_id(doc, "Shotgun"), BOTH),
                                        Grip(weapon_id(doc, "Colt"), HOLSTERED)])


def _fire(session, name, times):
    pool = str(next(p for p in session.combatants["doc"].hero.powers if p.name == name).id)
    for _ in range(times):
        session = apply_event(session, ChargeSpent(
            id=str(uuid.uuid4()), session_id=session.id, sequence=len(session.event_log) + 1,
            timestamp=datetime.now(timezone.utc), author=make_author_engine(),
            combatant_id="doc", power_source_id=pool))
    return session


def _hand(session, kind, name):
    return next(o for o in hand_offers(session, session.combatants["doc"])
                if o.kind == kind and o.power_name == name)


def _drop_shotgun(session):
    return resolve_chosen(session, session.combatants["doc"], _hand(session, DROP, "Shotgun"),
                          template=RAW_HEROIC, roller=FakeRoller([])).session


def _pick_up(session, name):
    offers = pick_up_offers(session.combatants["doc"], scene=None,
                            weapons=weapons_in_play(session), reach_m=2.0, half_move_m=0.0)
    return next(o for o in offers if o.power_name == name)


def test_the_draw_says_the_colt_is_loaded():
    session = _drop_shotgun(_fire(_doc(TWO), "Shotgun", 2))
    assert "6 of 6 Charges left" in _hand(session, DRAW, "Colt").summary


def test_the_drop_says_the_shotgun_is_empty_with_no_spare_clips():
    session = _fire(_doc(TWO), "Shotgun", 2)
    summary = _hand(session, DROP, "Shotgun").summary
    assert "empty, no spare clips" in summary
    assert "cannot be reloaded" not in summary


def test_the_pick_up_says_the_shotgun_is_empty_with_no_spare_clips():
    """Doc's own case: the empty shotgun at his feet. It says only what he
    carries, never that the gun is done for: he may yet find rounds that fit,
    lying around or on a dead enemy (Peter, 2026-12-07)."""
    session = _drop_shotgun(_fire(_doc(TWO), "Shotgun", 2))
    summary = _pick_up(session, "Shotgun").summary
    assert "empty, no spare clips" in summary
    assert "cannot be reloaded" not in summary


def test_a_part_spent_gun_says_how_many_are_left():
    session = _fire(_doc(TWO), "Shotgun", 1)
    assert "1 of 2 Charges left" in _hand(session, DROP, "Shotgun").summary


def test_an_empty_gun_with_a_spare_clip_says_so():
    session = _fire(_doc(TWO_IN_TWO_CLIPS), "Shotgun", 2)
    summary = _hand(session, DROP, "Shotgun").summary
    assert "empty" in summary and "1 spare clip" in summary
    assert "cannot be reloaded" not in summary


def test_a_gun_nothing_limits_says_nothing_about_ammunition():
    """Unlimited is not "full": no Charges, no count."""
    shotgun = gun("sg", "Shotgun", two_handed=True)
    doc = gunman("doc", shotgun, gun("colt", "Colt"))
    session = state_grips(session_of(doc, template=RAW_HEROIC), "doc",
                          [Grip(weapon_id(doc, "Shotgun"), BOTH),
                           Grip(weapon_id(doc, "Colt"), HOLSTERED)])
    summary = _hand(session, DROP, "Shotgun").summary
    assert "Charges" not in summary and "empty" not in summary
