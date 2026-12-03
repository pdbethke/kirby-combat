"""Armor covers what it covers (6E1 p.394, 6E2 p.110), MONEY fights.

Partial armor is bought as Requires A Roll (6E1 p.394): with Hit Locations
off, the roll is made against every attack, and a failed roll means the
armor gives no defense against that attack. With Hit Locations on, the
location decides it instead (sectional defenses, 6E2 p.110).

RULING (Peter, 2026-12-03): coverage is STATED at fight start, per fighter,
by location name (`ArmorCoverageStated`); kirby-arsenal's armor covers
Chest, Stomach and Vitals. RULING (controller, 2026-12-03): a placed shot's
location counts the same as a rolled one (6E2 p.111). MONEY fights only:
a POINTS fight's Requires A Roll defense is read as it always was.

Every character is builder-built (`build_from_json`); the gear is hand-built
here, no book item.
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
from kirby_combat.scene.scene import (
    AmbientConditions,
    Position,
    Scene,
    SceneBounds,
)
from kirby_dice import FakeRoller

import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
from kirby_combat import weapons as W
from kirby_combat.encounter import Encounter
from kirby_combat.hero_view import HeroCombatant
from kirby_combat.loop import run_phase
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.loop.run import _situation_for
from kirby_combat.session import parity
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.side import Side
from kirby_combat.squads import KEEP_ORDERS
from kirby_combat.template import RAW_HEROIC, CombatTemplate

#: Hit Locations on (6E2 p.110) and off.
HEROIC = RAW_HEROIC
SUPERHEROIC = CombatTemplate.default_6e_superheroic()

OAF = {"xmlid": "FOCUS", "option_id": "OAF", "base_cost": -1.0}
OIF = {"xmlid": "FOCUS", "option_id": "OIF", "base_cost": -0.5}
#: Requires A Roll, 10- (6E1 p.394): the option IS the number.
ROLL_10 = {"xmlid": "REQUIRESASKILLROLL", "option_id": "10", "base_cost": -0.75}
_CHARS = [{"xmlid": x, "levels": 0} for x in (
    "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED", "REC", "OCV", "DCV")]

#: A 1d6 RKA: its one damage die is what the dice below set.
PISTOL = {"id": "880201", "xmlid": "RKA", "name": "Pistol", "levels": 1,
          "modifiers": [OAF]}
#: rPD 6 / rED 6 on the chest and belly, Requires A Roll 10-.
VEST = {"id": "880301", "xmlid": "FORCEFIELD", "name": "Test Vest", "levels": 12,
        "pd_levels": 6, "ed_levels": 6, "affects_primary": False,
        "affects_total": True, "modifiers": [OIF, ROLL_10]}
#: The vest bought on a Skill roll instead: not a number this engine reads.
SKILL_VEST = {**VEST, "modifiers": [OIF, {**ROLL_10, "option_id": "SKILL",
                                          "base_cost": -0.5}]}
#: A shield: rPD 6, carried in a hand (OAF), no roll.
SHIELD = {"id": "880302", "xmlid": "FORCEFIELD", "name": "Test Shield",
          "levels": 12, "pd_levels": 6, "ed_levels": 6,
          "affects_primary": False, "affects_total": True, "modifiers": [OAF]}

TORSO = ("Chest", "Stomach", "Vitals")
GROUPS = {"Pistol": "HANDGUNS"}


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _man(id_, side, *, equipment=()):
    from kirby_cost.io.build_json import build_from_json

    hero = build_from_json({
        "name": id_, "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0,
        "characteristics": [{"xmlid": "STR", "levels": 0}] + _CHARS,
        "powers": [], "skills": [], "perks": [], "talents": [],
        "martial_arts": [], "disadvantages": [], "equipment": list(equipment),
    })
    return replace(HeroCombatant.from_build(hero, id=id_), side=Side.named(side))


def _scene():
    return Scene(
        id="room", name="Room", bounds=SceneBounds(0, 0, 0, 40, 40, 10),
        surfaces=[], walls=[], hazards=[], ambient=AmbientConditions(),
        combatant_positions={"gun": Position(10.0, 10.0, 0.0),
                             "vest": Position(14.0, 10.0, 0.0)},
    )


def _fight(terms, template, *, vest_equipment=(VEST,), stated=True):
    from kirby_combat.armor_coverage import ArmorCoverage, state_armor_coverage

    session = terms_stated(CombatSession.create(
        id="s", combatants=[_man("gun", "a", equipment=[PISTOL]),
                            _man("vest", "b", equipment=list(vest_equipment))],
        scene=_scene(), template=template,
        dice_roller=FakeRoller([])).start(), terms)
    if terms is MONEY_LAST_SIDE_STANDING_AUTO:
        session = groups_stated(session, GROUPS)
        if stated and template.use_hit_locations:
            session = state_armor_coverage(
                session, "vest", (ArmorCoverage("880301", TORSO),))
    return session


def _shot(session):
    return next(a for a in _situation_for(session, "gun").menu
                if a.kind == "attack" and a.target_id == "vest"
                and str(a._attack_view.source_id) == "880201")


def _fire(session, template, dice):
    """Offered and resolved: the menu's pistol shot, with ``dice`` in the
    order the door draws them."""
    return resolve_chosen(session, session.combatants["gun"], _shot(session),
                          template=template, roller=FakeRoller(dice)).session


def _row(session):
    rows = [e.result_payload for e in session.event_log
            if e.kind == "ActionResolved" and "hit" in (e.result_payload or {})]
    assert rows, "no attack row on the log"
    return rows[-1]


#: The to-hit 3 (6E2 p.37: always hits), a 6 on the damage die, the Hit
#: Location 3d6, and the STUN Multiplier d6 (`loop.resolvers._attack_dice`);
#: then the armor's 3d6, if it rolls; then the Knockback 2d6 (6E2 p.116),
#: drawn when the BODY rolled could move him, here 12 so he stays put.
def _dice(location, *, armor=()):
    return [[1, 1, 1], [6], list(location), [1], *([list(a) for a in armor]),
            [6, 6]]


CHEST = (3, 3, 4)   # 10, 6E2 p.110
HEAD = (1, 1, 1)    # 3


# ---------------------------------------------------------------------------
# Hit Locations on: the location decides it (6E2 p.110)
# ---------------------------------------------------------------------------

def test_vest_stops_a_chest_hit_not_a_head_hit():
    """6 BODY into the Chest meets rPD 6 and stops; into the Head the vest
    is not there, and the 6 doubles to 12 (BODYx 2, 6E2 p.110)."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO, HEROIC)
    chest = _row(_fire(session, HEROIC, _dice(CHEST)))
    head = _row(_fire(session, HEROIC, _dice(HEAD)))

    assert (chest["location"], chest["body_dealt"]) == ("Chest", 0)
    assert (head["location"], head["body_dealt"]) == ("Head", 12)
    assert head["armor"] == [{"source_id": "880301", "name": "Test Vest",
                              "location": "Head", "roll": None,
                              "needed": None, "counts": False}]
    assert chest["armor"][0]["counts"] is True


def test_placed_head_shot_bypasses_the_vest():
    """A placed shot (6E2 p.111) at the Head finds no vest, whatever the
    location dice show. RULING (controller, 2026-12-03)."""
    from kirby_combat.actions.recording import resolve_attack_in_session
    from kirby_combat.models import AttackInput, DiceValues

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO, HEROIC)
    gun, vest = session.combatants["gun"], session.combatants["vest"]
    power = next(a for a in gun.attacks if str(a.source_id) == "880201")
    attack = AttackInput(
        attacker=gun, target=vest, power=power, distance_m=4.0, aim="Head",
        dice=DiceValues(to_hit=[1, 1, 1], damage=[6], hit_location=list(CHEST),
                        stun_multiplier=[1]),
        shots_fired=1)
    after, result = resolve_attack_in_session(session, attack, HEROIC,
                                              roller=FakeRoller([[6, 6]]))
    assert (result.location, result.body_dealt) == ("Head", 12)
    assert _row(after)["armor"][0]["counts"] is False


# ---------------------------------------------------------------------------
# Hit Locations off: the roll is made against every attack (6E1 p.394)
# ---------------------------------------------------------------------------

def test_no_hit_locations_rolls_ten_or_less_each_attack():
    """10 on 3d6 makes 10-: the vest's rPD 6 stops the 6 BODY. 11 misses it,
    and all 6 go through. One 3d6 per attack, its total on the row's dice."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO, SUPERHEROIC)
    made = _row(_fire(session, SUPERHEROIC, _dice(CHEST, armor=[(3, 3, 4)])))
    missed = _row(_fire(session, SUPERHEROIC, _dice(CHEST, armor=[(4, 4, 3)])))

    assert made["dice_rolled"]["armor"] == [10]
    assert missed["dice_rolled"]["armor"] == [11]
    assert made["body_dealt"] == 0
    assert missed["body_dealt"] == 6
    assert missed["armor"] == [{"source_id": "880301", "name": "Test Vest",
                                "location": None, "roll": 11, "needed": 10,
                                "counts": False}]


def test_no_roll_is_drawn_on_a_miss():
    """The roll is made against an attack that HIT (6E1 p.394); a miss
    draws no die for it."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO, SUPERHEROIC)
    missed = _row(_fire(session, SUPERHEROIC,
                        [[6, 6, 6], [6], list(CHEST), [1]]))  # 18 misses
    assert missed["hit"] is False
    assert missed["dice_rolled"]["armor"] == []


# ---------------------------------------------------------------------------
# The statement
# ---------------------------------------------------------------------------

def test_missing_statement_refuses_to_start():
    """With Hit Locations on and no statement, the fight refuses to step,
    naming the fighter and his armor. With them off nothing is stated: the
    armor rolls instead."""
    from kirby_combat.armor_coverage import ArmorCoverageMissing, check_armor_coverage

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO, HEROIC, stated=False)
    with pytest.raises(ArmorCoverageMissing, match=r"'vest'.*Test Vest"):
        check_armor_coverage(session)
    encounter = Encounter(id="e", turn=session.timeline.turn,
                          segment=session.timeline.segment, sessions=[session])
    with pytest.raises(ArmorCoverageMissing, match="Test Vest"):
        run_phase(encounter, _Script("gun", lambda a: True), roller=FakeRoller([]),
                  on_unresolvable="raise")

    check_armor_coverage(_fight(MONEY_LAST_SIDE_STANDING_AUTO, SUPERHEROIC))


def test_a_statement_the_fight_cannot_accept_is_refused():
    """An unknown location name, a partial statement, a piece of armor he
    does not wear with a roll, and any statement in a POINTS fight."""
    from kirby_combat.armor_coverage import (
        ArmorCoverage,
        ArmorCoverageWrong,
        state_armor_coverage,
    )

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO, HEROIC, stated=False,
                     vest_equipment=(VEST, {**VEST, "id": "880303",
                                            "name": "Test Helmet"}))
    with pytest.raises(ArmorCoverageWrong, match="Torso"):
        state_armor_coverage(session, "vest", (
            ArmorCoverage("880301", ("Torso",)),
            ArmorCoverage("880303", ("Head",))))
    with pytest.raises(ArmorCoverageWrong, match="Test Helmet"):
        state_armor_coverage(session, "vest", (ArmorCoverage("880301", TORSO),))
    with pytest.raises(ArmorCoverageWrong, match="880201"):
        state_armor_coverage(session, "gun", (ArmorCoverage("880201", TORSO),))
    points = _fight(POINTS_LAST_SIDE_STANDING_AUTO, HEROIC)
    with pytest.raises(ArmorCoverageWrong, match="POINTS"):
        state_armor_coverage(points, "vest", (ArmorCoverage("880301", TORSO),))


# ---------------------------------------------------------------------------
# POINTS fights are read as before
# ---------------------------------------------------------------------------

def test_points_fight_unchanged():
    """A POINTS fight's Requires A Roll defense is read as it always was:
    no statement asked for, no roll drawn, the vest counts at the Head."""
    from kirby_combat.armor_coverage import check_armor_coverage

    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO, HEROIC)
    check_armor_coverage(session)
    head = _row(_fire(session, HEROIC, _dice(HEAD)))
    assert head["location"] == "Head"
    assert head["armor"] == []
    assert head["body_dealt"] == 0

    off = _fight(POINTS_LAST_SIDE_STANDING_AUTO, SUPERHEROIC)
    row = _row(_fire(off, SUPERHEROIC, _dice(CHEST)))
    assert row["dice_rolled"]["armor"] == []
    assert row["body_dealt"] == 0

    # A roll this module cannot read is never read in a POINTS fight.
    skill = _fight(POINTS_LAST_SIDE_STANDING_AUTO, SUPERHEROIC,
                   vest_equipment=(SKILL_VEST,))
    check_armor_coverage(skill)
    assert _row(_fire(skill, SUPERHEROIC, _dice(CHEST)))["body_dealt"] == 0


def test_an_unreadable_roll_refuses_a_money_fight():
    """Requires A Roll's number is its option (6E1 p.394); a Skill-roll
    option is not a number, and a MONEY fight refuses at the start rather
    than guess."""
    from kirby_combat.armor_coverage import ArmorRollUnreadable, check_armor_coverage

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO, SUPERHEROIC,
                     vest_equipment=(SKILL_VEST,))
    with pytest.raises(ArmorRollUnreadable, match=r"'vest'.*Test Vest.*SKILL"):
        check_armor_coverage(session)


# ---------------------------------------------------------------------------
# The seam: offered, resolved, folded, replayed
# ---------------------------------------------------------------------------

class _Script:
    """Plays one pick for one actor; everybody else Dodges or Recovers."""

    def __init__(self, actor_id, want):
        self.actor_id, self.want = actor_id, want
        self.played: list[str] = []

    def give_orders(self, page):
        return KEEP_ORDERS

    def choose(self, situation):
        if getattr(situation, "out_of_turn", None):
            return situation.menu[0].action_id
        if situation.actor.id == self.actor_id and not self.played:
            offer = next((a for a in situation.menu if self.want(a)), None)
            assert offer is not None, [a.action_id for a in situation.menu]
            self.played.append(offer.action_id)
            return offer.action_id
        rest = [a for a in situation.menu if a.kind in ("dodge", "recover")]
        return (rest or situation.menu)[0].action_id


class _Scripted:
    """Serves ``script`` in order to the rolls of its sizes; any other roll
    (an initiative tie's d6) is all 1s."""

    def __init__(self, script):
        self.script = [list(s) for s in script]

    def roll_dice(self, n, sides):
        if self.script and len(self.script[0]) == n:
            return self.script.pop(0)
        return [1] * n


def test_replay_folds_same_coverage_dice():
    """`run_phase` offers the shot, resolves it with the armor roll drawn
    from the fight's roller, records the roll on the row, and the fight
    rebuilt from its log is the fight that ran (Review Focus 5)."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO, SUPERHEROIC)
    chooser = _Script("gun", lambda a: (
        a.kind == "attack" and a.target_id == "vest"
        and str(a._attack_view.source_id) == "880201"))
    encounter = Encounter(id="e", turn=session.timeline.turn,
                          segment=session.timeline.segment, sessions=[session])
    for _ in range(12):
        if chooser.played:
            break
        roller = _Scripted(_dice(CHEST, armor=[(4, 4, 3)]))
        encounter = run_phase(encounter, chooser, roller=roller,
                              on_unresolvable="raise").encounter
    assert chooser.played, "the pistol shot was never offered"
    after = encounter.sessions[0]
    row = _row(after)
    assert row["dice_rolled"]["armor"] == [11]
    assert row["armor"][0]["counts"] is False
    assert row["body_dealt"] == 6
    assert parity.divergence(after) == []
    replayed = parity.rebuilt(after)
    assert _row(replayed) == row
    assert (replayed.combatants["vest"].state.current_body
            == after.combatants["vest"].state.current_body)


# ---------------------------------------------------------------------------
# Held armor (the 0.42.0 CHANGELOG line)
# ---------------------------------------------------------------------------

def test_held_money_shield_protects_its_holder():
    """0.42.0: a money shield is an object (6E2 p.200). In another man's
    hand it protects him, not its owner; a Disarm is offered against it."""
    from kirby_combat.resolution.defense import compute_defense

    session = terms_stated(CombatSession.create(
        id="s", combatants=[_man("gun", "a", equipment=[PISTOL]),
                            _man("vest", "b", equipment=[SHIELD])],
        scene=_scene(), template=SUPERHEROIC,
        dice_roller=FakeRoller([])).start(), MONEY_LAST_SIDE_STANDING_AUTO)
    session = groups_stated(session, GROUPS)
    pistol = next(a for a in session.combatants["gun"].attacks
                  if str(a.source_id) == "880201")
    shield = next(w for w in W.accessible_foci(session.combatants["vest"])
                  if w.name == "Test Shield")

    def rpd(s, who):
        return compute_defense(s.combatants[who], pistol).resistant_defense

    before = {who: rpd(session, who) for who in ("gun", "vest")}
    # It can change hands: a money Accessible Focus, which is what a Disarm,
    # a Take and a pickup move (`weapons.money_weapons`).
    assert shield in W.money_weapons(session.combatants["vest"])
    assert shield in W.weapons_in_play(session).held_by("vest")  # Disarm reads this
    after = W.move_weapon(session, shield, by_id="gun", cause=W.TAKEN,
                          holder_id="gun", position=None)
    assert rpd(after, "gun") > before["gun"]
    assert rpd(after, "vest") < before["vest"]
