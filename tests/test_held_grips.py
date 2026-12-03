"""A weapon picked up by anyone goes into his free hands.

RULING (Peter, 2026-11-27; extended to any holder 2026-12-03): a weapon
picked up (6E2 p.25, a Half Phase) goes to the hands it needs --- both for
one bought Two-Handed (Required Hands, 6E2 p.202), else the right if it is
free, else the left. With no free hand there is no pickup.

A held weapon's grip is keyed by the HOLDER and the namespaced id
``"<owner>/<id>"`` (`kirby_combat.held_gear`); its owner's own grip for it is
None while somebody else has it. An Impairing wound to the arm holding it is
-3 OCV with it (6E2 p.113).

Every character is builder-built (`build_from_json`); no licensed names.
"""
from __future__ import annotations

from dataclasses import replace

import pytest
from fixtures.familiarity import groups_stated
from fixtures.terms import (
    MONEY_LAST_SIDE_STANDING_AUTO,
    POINTS_LAST_SIDE_STANDING_AUTO,
    terms_stated,
)
from kirby_dice import RandomRoller

import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
from kirby_combat import weapons as W
from kirby_combat.actions.recording import resolve_attack_in_session
from kirby_combat.grips import (
    BOTH, HOLSTERED, LEFT, RIGHT, Grip, GripsWrong, free_hands, grip_of, state_grips,
)
from kirby_combat.hero_view import HeroCombatant
from kirby_combat.loop.registry import UnresolvableAction, resolve_chosen
from kirby_combat.loop.run import _situation_for
from kirby_combat.models import AttackInput, DiceValues
from kirby_combat.session import parity
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.side import Side
from kirby_combat.template import RAW_HEROIC
from kirby_combat.wounds import ARM_OCV_DELTA, WOUND, arm_ocv_delta

#: Impairing wounds on (6E2 p.113); nothing knocks anyone about.
RULES = replace(RAW_HEROIC, use_impairing_disabling=True, use_knockdown=False,
                use_knockback=False)

OAF = {"xmlid": "FOCUS", "option_id": "OAF", "base_cost": -1.0}
TWO_HANDS = {"xmlid": "REQUIREDHANDS", "option_id": "TWO", "base_cost": -0.5}
_CHARS = [{"xmlid": x, "levels": 0} for x in (
    "STR", "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED", "REC", "OCV", "DCV")]

PISTOL = {"id": "880301", "xmlid": "RKA", "name": "Pistol", "levels": 1,
          "modifiers": [OAF]}
SIDEARM = {"id": "880302", "xmlid": "RKA", "name": "Sidearm", "levels": 1,
           "modifiers": [OAF]}
RIFLE = {"id": "880303", "xmlid": "RKA", "name": "Rifle", "levels": 2,
         "modifiers": [OAF, TWO_HANDS]}
#: Not a Focus: nothing anyone can take, and so no grip to state.
BLAST = {"id": "880304", "xmlid": "RKA", "name": "Blast", "levels": 4}

GROUPS = {"Pistol": "HANDGUNS", "Sidearm": "HANDGUNS", "Rifle": "RIFLES"}


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _man(id_, side, *, powers=(), equipment=()):
    from kirby_cost.io.build_json import build_from_json

    hero = build_from_json({
        "name": id_, "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0, "characteristics": _CHARS,
        "powers": list(powers), "skills": [], "perks": [], "talents": [],
        "martial_arts": [], "disadvantages": [], "equipment": list(equipment),
    })
    return replace(HeroCombatant.from_build(hero, id=id_), side=Side.named(side))


def _fight(terms, *combatants, grips=None):
    session = terms_stated(CombatSession.create(
        id="s", combatants=list(combatants), scene=None, template=RULES,
        dice_roller=RandomRoller(seed=1)).start(), terms)
    if terms is MONEY_LAST_SIDE_STANDING_AUTO:
        session = groups_stated(session, GROUPS)
    for who, stated in (grips or {}).items():
        session = state_grips(session, who, [
            Grip(_weapon(session, who, name).weapon_id, hands)
            for name, hands in stated.items()])
    return session


def _weapon(session, owner_id, name):
    return next(w for w in W.accessible_foci(session.combatants[owner_id])
                if w.name == name)


def _drop(session, owner_id, name):
    return W.move_weapon(session, _weapon(session, owner_id, name), by_id=owner_id,
                         cause=W.DROPPED, holder_id=None, position=None)


def _pickups(session, who):
    return [a for a in _situation_for(session, who).menu if a.kind == "pick_up_weapon"]


def _pick_up(session, who, owner_id, name):
    weapon = _weapon(session, owner_id, name)
    (offer,) = [a for a in _pickups(session, who) if a._weapon == weapon]
    return resolve_chosen(session, session.combatants[who], offer,
                          template=RULES, roller=RandomRoller(seed=1)).session


class _AlwaysLow(RandomRoller):
    """Every die shows 1: every Attack Roll is a 3 and hits (6E2 p.37)."""

    def roll_dice(self, n, sides):
        return [1] * n


# ---------------------------------------------------------------------------
# Into which hand
# ---------------------------------------------------------------------------

def test_holder_picks_up_into_his_right_hand():
    """Offered, resolved through the pickup resolver, and folded: the
    held pistol is in his right hand, keyed by its namespaced id; its owner
    has no grip on it while B holds it."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("A", "a", equipment=[PISTOL]), _man("B", "b"),
                     grips={"A": {"Pistol": RIGHT}})
    session = _pick_up(_drop(session, "A", "Pistol"), "B", "A", "Pistol")

    assert grip_of(session, "B", "A/880301") == RIGHT
    assert free_hands(session, "B") == frozenset({LEFT})
    assert grip_of(session, "A", "880301") is None


def test_with_his_right_hand_full_it_goes_to_the_left():
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("A", "a", equipment=[PISTOL]),
                     _man("B", "b", equipment=[SIDEARM]),
                     grips={"A": {"Pistol": RIGHT}, "B": {"Sidearm": RIGHT}})
    session = _pick_up(_drop(session, "A", "Pistol"), "B", "A", "Pistol")

    assert grip_of(session, "B", "A/880301") == LEFT
    assert free_hands(session, "B") == frozenset()


def test_two_handed_needs_both_free():
    """6E2 p.202: a Two-Handed weapon needs both hands. B holds his own
    pistol right-handed: A's rifle is not offered, A's pistol is."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("A", "a", equipment=[PISTOL, RIFLE]),
                     _man("B", "b", equipment=[SIDEARM]),
                     grips={"A": {"Pistol": RIGHT, "Rifle": HOLSTERED},
                            "B": {"Sidearm": RIGHT}})
    session = _drop(_drop(session, "A", "Rifle"), "A", "Pistol")

    offered = {a._weapon.name for a in _pickups(session, "B")}
    assert offered == {"Pistol"}


def test_a_two_handed_weapon_goes_into_both_hands():
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("A", "a", equipment=[RIFLE]), _man("B", "b"),
                     grips={"A": {"Rifle": BOTH}})
    session = _pick_up(_drop(session, "A", "Rifle"), "B", "A", "Rifle")

    assert grip_of(session, "B", "A/880303") == BOTH
    assert free_hands(session, "B") == frozenset()


def test_with_no_free_hand_there_is_no_pickup():
    """Hands full: nothing on the ground is offered, and a pickup played
    anyway is refused by the resolver, not put in a third hand."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("A", "a", equipment=[PISTOL]),
                     _man("B", "b", equipment=[RIFLE]),
                     grips={"A": {"Pistol": RIGHT}, "B": {"Rifle": BOTH}})
    session = _drop(session, "A", "Pistol")
    assert _pickups(session, "B") == []

    # The offer as it would have been made with a hand free.
    empty = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                   _man("A", "a", equipment=[PISTOL]), _man("C", "b"),
                   grips={"A": {"Pistol": RIGHT}})
    (offer,) = _pickups(_drop(empty, "A", "Pistol"), "C")
    with pytest.raises(UnresolvableAction):
        resolve_chosen(session, session.combatants["B"], offer,
                       template=RULES, roller=RandomRoller(seed=1))


def test_dropped_from_the_holder_his_grip_ends():
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("A", "a", equipment=[PISTOL]), _man("B", "b"),
                     grips={"A": {"Pistol": RIGHT}})
    session = _pick_up(_drop(session, "A", "Pistol"), "B", "A", "Pistol")
    session = W.move_weapon(session, _weapon(session, "A", "Pistol"), by_id="B",
                            cause=W.DROPPED, holder_id=None, position=None)

    assert grip_of(session, "B", "A/880301") is None
    assert free_hands(session, "B") == frozenset({RIGHT, LEFT})
    assert grip_of(session, "A", "880301") is None


def test_a_held_id_naming_no_weapon_is_refused():
    """No silent answer: "A/<id>" for a weapon A does not have is refused;
    A's real weapon, not in B's hands, has no grip of B's."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("A", "a", equipment=[PISTOL]), _man("B", "b"),
                     grips={"A": {"Pistol": RIGHT}})
    assert grip_of(session, "B", "A/880301") is None
    with pytest.raises(GripsWrong, match="A/999"):
        grip_of(session, "B", "A/999")


# ---------------------------------------------------------------------------
# A wounded arm spoils what is in it (6E2 p.113)
# ---------------------------------------------------------------------------

def test_held_weapon_wound_spoils_it():
    """B fires A's pistol from his right hand, so he stands right side on
    (the facing ruling, `wounds`); an Impairing wound to that arm is -3 OCV
    with the held pistol."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("A", "a", equipment=[PISTOL]), _man("B", "b"),
                     _man("C", "a", powers=[BLAST]),
                     grips={"A": {"Pistol": RIGHT}})
    session = _pick_up(_drop(session, "A", "Pistol"), "B", "A", "Pistol")
    held = next(a for a in session.combatants["B"].attacks
                if str(a.source_id) == "A/880301")

    shot = next(a for a in _situation_for(session, "B").menu
                if a.kind == "attack" and a.target_id == "A"
                and str(a._attack_view.source_id) == "A/880301")
    session = resolve_chosen(session, session.combatants["B"], shot,
                             template=RULES, roller=_AlwaysLow(seed=1)).session
    assert arm_ocv_delta(session, "B", held) == 0, "no wound yet"

    # 4d6 at 12 BODY, x1/2 for the Arm: 6 against B's 10 BODY.
    c = session.combatants["C"]
    session, _ = resolve_attack_in_session(session, AttackInput(
        attacker=c, target=session.combatants["B"], power=c.attacks[0],
        distance_m=2, aim="Arm",
        dice=DiceValues(to_hit=[1, 1, 1], damage=[3, 3, 3, 3], stun_multiplier=[1]), shots_fired=1),
        RULES, roller=_AlwaysLow(seed=1))
    wound = session.event_log[-1].result_payload[WOUND]
    assert (wound["severity"], wound["side"], wound["took_effect"]) == (
        "impaired", RIGHT, True)

    assert arm_ocv_delta(session, "B", held) == ARM_OCV_DELTA == -3


# ---------------------------------------------------------------------------
# Replay
# ---------------------------------------------------------------------------

def test_replay_same_grips():
    """Folded back up from the log, every grip is the same, and the
    session has parity."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("A", "a", equipment=[PISTOL, RIFLE]),
                     _man("B", "b", equipment=[SIDEARM]),
                     grips={"A": {"Pistol": RIGHT, "Rifle": HOLSTERED},
                            "B": {"Sidearm": RIGHT}})
    session = _drop(_drop(session, "A", "Rifle"), "A", "Pistol")
    session = _pick_up(session, "B", "A", "Pistol")

    replay = parity.rebuilt(session)
    for who, key in (("B", "A/880301"), ("B", _weapon(session, "B", "Sidearm").weapon_id),
                     ("A", "880301")):
        assert grip_of(replay, who, key) == grip_of(session, who, key)
    assert grip_of(replay, "B", "A/880301") == LEFT
    for who in ("A", "B"):
        assert free_hands(replay, who) == free_hands(session, who)
    assert parity.divergence(session) == []


# ---------------------------------------------------------------------------
# In a POINTS fight the held weapon is useless (6E1 p.382), but in his hand
# ---------------------------------------------------------------------------

def test_points_fight_a_held_focus_fills_his_hand():
    """A points-bought Focus in another man's hand gives him nothing to
    fight with (6E1 p.382, `weapons`' ruling) --- but it is in his hand, so
    that hand is full, and with both full nothing more is offered."""
    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                     _man("A", "a", powers=[PISTOL, SIDEARM]),
                     _man("B", "b", powers=[RIFLE]),
                     grips={"A": {"Pistol": RIGHT, "Sidearm": LEFT}})
    before = {str(a.source_id) for a in session.combatants["B"].attacks}
    session = _drop(_drop(session, "A", "Pistol"), "A", "Sidearm")
    # B's rifle is stated in both hands only if he states it; he does not,
    # so his hands are his own business and both are free for a pickup.
    session = _pick_up(session, "B", "A", "Pistol")
    assert grip_of(session, "B", "A/880301") == RIGHT
    session = _pick_up(session, "B", "A", "Sidearm")
    assert grip_of(session, "B", "A/880302") == LEFT
    assert free_hands(session, "B") == frozenset()
    assert {str(a.source_id) for a in session.combatants["B"].attacks} == before
