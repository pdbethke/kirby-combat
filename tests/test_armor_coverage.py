"""Armor covers what it covers (6E1 p.392, 6E2 p.110), MONEY fights.

Partial armor is bought as Requires A Roll (6E1 p.392): with Hit Locations
off, the roll is made against every attack, and a failed roll means the
armor gives no defense against that attack. With Hit Locations on, the
location decides it instead (sectional defenses, 6E2 p.110).

RULING (Peter, 2026-12-03): coverage is STATED at fight start, per fighter,
by location name (`ArmorCoverageStated`); kirby-arsenal's armor covers
Chest, Stomach and Vitals. RULING (controller, 2026-12-03): a placed shot's
location counts the same as a rolled one (6E2 p.109). MONEY fights only:
a POINTS fight's Requires A Roll defense is read as it always was.

Every character is builder-built (`build_from_json`); the gear is hand-built
here, no book item.
"""
from __future__ import annotations

from dataclasses import dataclass, fields, replace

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
from kirby_combat.loop import run_guarded_phase
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.loop.run import _situation_for
from kirby_combat.session import parity
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.side import Side
from kirby_combat.squads import KEEP_ORDERS
from kirby_combat.template import RAW_HEROIC, CombatTemplate
from tests.guards import OUT_OF_REACH

#: Hit Locations on (6E2 p.108) and off.
HEROIC = RAW_HEROIC
SUPERHEROIC = CombatTemplate.default_6e_superheroic()

OAF = {"xmlid": "FOCUS", "option_id": "OAF", "base_cost": -1.0}
OIF = {"xmlid": "FOCUS", "option_id": "OIF", "base_cost": -0.5}
#: Requires A Roll, 10- (6E1 p.392): the option IS the number.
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
GROUPS = {"Pistol": "HANDGUNS", "Acid": "HANDGUNS"}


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


#: The to-hit 3 (6E2 p.35: always hits), a 6 on the damage die, the Hit
#: Location 3d6, and the STUN Multiplier d6 (`attack_dice.attack_dice`);
#: then the armor's 3d6, if it rolls; then the Knockback 2d6 (6E2 p.114),
#: drawn when the BODY rolled could move him, here 12 so he stays put.
def _dice(location, *, armor=()):
    return [[1, 1, 1], [6], list(location), [1], *([list(a) for a in armor]),
            [6, 6]]


CHEST = (3, 3, 4)   # 10, 6E2 p.109
HEAD = (1, 1, 1)    # 3


# ---------------------------------------------------------------------------
# Hit Locations on: the location decides it (6E2 p.110)
# ---------------------------------------------------------------------------

def test_vest_stops_a_chest_hit_not_a_head_hit():
    """6 BODY into the Chest meets rPD 6 and stops; into the Head the vest
    is not there, and the 6 doubles to 12 (BODYx 2, 6E2 p.108)."""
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
    """A placed shot (6E2 p.109) at the Head finds no vest, whatever the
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
# Hit Locations off: the roll is made against every attack (6E1 p.392)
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
    """The roll is made against an attack that HIT (6E1 p.392); a miss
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
        check_armor_coverage(session, template=session.template)
    encounter = Encounter(id="e", turn=session.timeline.turn,
                          segment=session.timeline.segment, sessions=[session])
    with pytest.raises(ArmorCoverageMissing, match="Test Vest"):
        run_guarded_phase(encounter, _Script("gun", lambda a: True), roller=FakeRoller([]),
                          on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)

    check_armor_coverage(_fight(MONEY_LAST_SIDE_STANDING_AUTO, SUPERHEROIC), template=SUPERHEROIC)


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
    with pytest.raises(ArmorCoverageWrong, match="no money defense"):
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
    check_armor_coverage(session, template=session.template)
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
    check_armor_coverage(skill, template=skill.template)
    assert _row(_fire(skill, SUPERHEROIC, _dice(CHEST)))["body_dealt"] == 0


def test_an_unreadable_roll_refuses_a_money_fight():
    """Requires A Roll's number is its option (6E1 p.392); a Skill-roll
    option is not a number, and a MONEY fight refuses at the start rather
    than guess."""
    from kirby_combat.armor_coverage import ArmorRollUnreadable, check_armor_coverage

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO, SUPERHEROIC,
                     vest_equipment=(SKILL_VEST,))
    with pytest.raises(ArmorRollUnreadable, match=r"'vest'.*Test Vest.*SKILL"):
        check_armor_coverage(session, template=session.template)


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
        encounter = run_guarded_phase(encounter, chooser, roller=roller,
                                      on_unresolvable="raise",
                                      guards=OUT_OF_REACH, campaign=None).encounter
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
    """0.42.0: a money shield is an object (6E2 p.198). It is among what a
    Disarm, a Take or a pickup can move, and in another man's hand it
    protects him, not its owner. (The Disarm itself is played end to end in
    `test_a_held_rolled_shield_is_judged_by_its_owners_statement`.)"""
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


# ---------------------------------------------------------------------------
# Fix round 1
# ---------------------------------------------------------------------------

#: A rolled shield: rPD 6 in a hand (OAF), Requires A Roll 10-. It can
#: change hands, so its coverage is stated whenever the fight uses Hit
#: Locations for anyone (RULING R18).
ROLLED_SHIELD = {**SHIELD, "modifiers": [OAF, ROLL_10]}
#: The owner's own pistol, so he can shoot the man who took his shield.
OWN_PISTOL = {**PISTOL, "id": "880204"}


@dataclass
class _Npc(HeroCombatant):
    """A man the template auto-rolls Hit Locations for (6E2 p.108;
    `uses_hit_locations`'s NPC half), which `HeroCombatant` does not yet
    carry."""

    @property
    def is_npc(self) -> bool:
        return True


class _Low:
    """Every die shows 1."""

    def roll_dice(self, n, sides):
        return [1] * n


def _held_shield_fight(*, stated):
    from kirby_combat.armor_coverage import ArmorCoverage, state_armor_coverage

    template = replace(SUPERHEROIC, auto_roll_hit_location_npc=True)
    npc = _man("gun", "a", equipment=[PISTOL])
    npc = _Npc(**{f.name: getattr(npc, f.name) for f in fields(npc)})
    scene = replace(_scene(), combatant_positions={
        "gun": Position(10.0, 10.0, 0.0), "vest": Position(11.0, 10.0, 0.0)})
    session = terms_stated(CombatSession.create(
        id="s", combatants=[npc, _man("vest", "b",
                                      equipment=[ROLLED_SHIELD, OWN_PISTOL])],
        scene=scene, template=template, dice_roller=FakeRoller([])).start(),
        MONEY_LAST_SIDE_STANDING_AUTO)
    session = groups_stated(session, GROUPS)
    if stated:
        session = state_armor_coverage(
            session, "vest", (ArmorCoverage("880302", ("Hand", "Arm")),))
    return session, template


def test_a_held_rolled_shield_is_judged_by_its_owners_statement():
    """RULING R18 (controller, 2026-12-03): coverage is a fact about the
    object. The shield's owner is off Hit Locations, the man who may take it
    is on them, so its coverage must be stated at the start. Disarmed off
    its owner and picked up (6E2 p.60), it is judged on its new holder by
    its owner's statement: a Hand hit is covered, a Chest hit is not."""
    from kirby_combat.armor_coverage import (
        ArmorCoverageMissing,
        check_armor_coverage,
        needing_coverage,
    )

    bare, template = _held_shield_fight(stated=False)
    assert [(c, str(p.id)) for c, p in needing_coverage(bare, template)] == [
        ("vest", "880302")]
    with pytest.raises(ArmorCoverageMissing, match=r"'vest'.*Test Shield"):
        check_armor_coverage(bare, template=template)

    session, template = _held_shield_fight(stated=True)
    check_armor_coverage(session, template=template)
    disarm = next(a for a in _situation_for(session, "gun").menu
                  if a.kind == "disarm" and a._weapon.weapon_id == "880302")
    session = resolve_chosen(session, session.combatants["gun"], disarm,
                             template=template, roller=_Low()).session
    pick = next(a for a in _situation_for(session, "gun").menu
                if a.kind == "pick_up_weapon" and a._weapon.weapon_id == "880302")
    session = resolve_chosen(session, session.combatants["gun"], pick,
                             template=template, roller=_Low()).session
    assert "vest/880302" in {str(getattr(p, "id", "")) for p in
                             session.combatants["gun"].hero.equipment}

    def shot(location):
        offer = next(a for a in _situation_for(session, "vest").menu
                     if a.kind == "attack" and a.target_id == "gun"
                     and str(a._attack_view.source_id) == "880204")
        after = resolve_chosen(session, session.combatants["vest"], offer,
                               template=template,
                               roller=FakeRoller(_dice(location))).session
        return _row(after)

    hand, chest = shot((1, 2, 3)), shot(CHEST)     # 6: Hand; 10: Chest
    assert hand["armor"] == [{"source_id": "vest/880302", "name": "Test Shield",
                              "location": "Hand", "roll": None, "needed": None,
                              "counts": True}]
    assert chest["armor"][0]["counts"] is False
    assert chest["body_dealt"] == 6


def test_a_location_the_campaign_leaves_out_still_finds_the_armor():
    """`allowed_hit_locations` takes a location's multipliers out of play
    (`hit_location.effect_for`); the shot still landed on that body part,
    so the vest's coverage is judged by the roll (6E2 p.110)."""
    template = replace(HEROIC, allowed_hit_locations=("Head",))
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO, template)
    row = _row(_fire(session, template, _dice(CHEST)))
    assert row["location"] is None                 # no multipliers for it
    assert row["armor"][0]["location"] == "Chest"
    assert row["armor"][0]["counts"] is True
    assert row["body_dealt"] == 0


def test_a_grouped_shot_at_rolled_armor_is_refused_before_it_is_rolled():
    """A Head Shot (6E2 p.109) names no one location. Refused at the door,
    before the resolver, not after the hit; the sub-roll is not built."""
    from kirby_combat.actions.recording import resolve_attack_in_session
    from kirby_combat.armor_coverage import GroupedShotAgainstArmor
    from kirby_combat.models import AttackInput, DiceValues

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO, HEROIC)
    gun, vest = session.combatants["gun"], session.combatants["vest"]
    power = next(a for a in gun.attacks if str(a.source_id) == "880201")
    attack = AttackInput(
        attacker=gun, target=vest, power=power, distance_m=4.0, aim="HeadShot",
        dice=DiceValues(to_hit=[6, 6, 6], damage=[6], hit_location=list(CHEST),
                        stun_multiplier=[1]),
        shots_fired=1)
    with pytest.raises(GroupedShotAgainstArmor, match="HeadShot"):
        resolve_attack_in_session(session, attack, HEROIC, roller=FakeRoller([]))


def test_two_rolled_defenses_roll_in_source_id_order():
    """One 3d6 total per rolled money defense, in source-id order, whatever
    order the build lists them in (`DiceValues.armor`)."""
    bracer = {**VEST, "id": "880299", "name": "Test Bracer"}
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO, SUPERHEROIC,
                     vest_equipment=(VEST, bracer))
    row = _row(_fire(session, SUPERHEROIC,
                     _dice(CHEST, armor=[(3, 3, 4), (4, 4, 3)])))
    assert row["dice_rolled"]["armor"] == [10, 11]
    assert [(r["source_id"], r["roll"], r["counts"]) for r in row["armor"]] == [
        ("880299", 10, True), ("880301", 11, False)]


#: A Killing 1d6 acid, three doses a Segment apart, whose target's defense
#: is spent across them (6E1 p.329-330: his defense applies once against the whole attack).
ACID = {"id": "880203", "xmlid": "RKA", "name": "Acid", "levels": 1,
        "modifiers": [OAF, {"xmlid": "DAMAGEOVERTIME", "option_id": "",
                            "base_cost": 1.0,
                            "adders": [{"xmlid": "INCREMENTS", "option_id": "3"},
                                       {"xmlid": "TIMEBETWEEN", "option_id": "SEGMENT"}],
                            "modifiers": [{"xmlid": "ONEDEFENSE"}]}]}


class _Sixes:
    """Every die shows 6."""

    def roll_dice(self, n, sides):
        return [6] * n


def _acid_fight(armor_roll, monkeypatch):
    """The acid lands (its armor 3d6 ``armor_roll``), then the fight runs
    until all three doses are in, with any fresh armor judgement refused:
    a dose draws nothing for the armor (RULING R19)."""
    from kirby_combat import armor_coverage
    session = terms_stated(CombatSession.create(
        id="s", combatants=[_man("gun", "a", equipment=[ACID]),
                            _man("vest", "b", equipment=[VEST])],
        scene=_scene(), template=SUPERHEROIC,
        dice_roller=FakeRoller([])).start(), MONEY_LAST_SIDE_STANDING_AUTO)
    session = groups_stated(session, GROUPS)
    offer = next(a for a in _situation_for(session, "gun").menu
                 if a.kind == "attack" and a.target_id == "vest"
                 and str(a._attack_view.source_id) == "880203")
    session = resolve_chosen(
        session, session.combatants["gun"], offer, template=SUPERHEROIC,
        roller=FakeRoller([[1, 1, 1], [6], list(CHEST), [1], list(armor_roll)]),
    ).session
    later = _Sixes()

    def no_judging(*args, **kwargs):
        raise AssertionError("a dose judged the armor afresh")

    monkeypatch.setattr(armor_coverage, "judge", no_judging)
    encounter = Encounter(id="e", turn=session.timeline.turn,
                          segment=session.timeline.segment, sessions=[session])
    for _ in range(24):
        doses = [e for e in encounter.sessions[0].event_log
                 if e.kind == "ActionResolved"
                 and (e.result_payload or {}).get("lingering_id")]
        if len(doses) == 3:
            break
        encounter = run_guarded_phase(encounter, _Script("nobody", lambda a: False),
                                      roller=later, on_unresolvable="raise",
                                      guards=OUT_OF_REACH, campaign=None).encounter
    monkeypatch.undo()
    return encounter.sessions[0]


def _doses(session):
    return [e.result_payload for e in session.event_log
            if e.kind == "ActionResolved"
            and (e.result_payload or {}).get("lingering_id")]


def test_a_dose_keeps_the_armor_judged_where_it_landed(monkeypatch):
    """RULING R19 (controller, 2026-12-03): the vest is judged once, where
    the acid landed (6E1 p.392), and every dose keeps that answer with no
    roll of its own. Made (10): the vest's defense is the one pool the doses
    spend (6E1 p.330, `_absorbed_so_far`). Missed (11): the vest is no part
    of that pool at any dose. Replay folds the same."""
    made = _acid_fight((3, 3, 4), monkeypatch)
    missed = _acid_fight((4, 4, 3), monkeypatch)

    landing = next(e.result_payload for e in missed.event_log
                   if e.kind == "ActionResolved"
                   and (e.result_payload or {}).get("damage_over_time"))
    assert landing["armor"][0]["roll"] == 11
    assert landing["armor"][0]["counts"] is False
    assert len(_doses(missed)) == 3
    assert all(d["armor"] == landing["armor"] for d in _doses(missed))
    assert sum(d["defense_absorbed_body"] for d in _doses(missed)) == 0
    assert [d["body_dealt"] for d in _doses(missed)] == [6, 6, 6]

    made_doses = _doses(made)
    made_landing = next(e.result_payload for e in made.event_log
                        if e.kind == "ActionResolved"
                        and (e.result_payload or {}).get("damage_over_time"))
    assert made_landing["armor"][0]["roll"] == 10
    assert made_landing["armor"][0]["counts"] is True
    assert all(d["armor"] == made_landing["armor"] for d in made_doses)
    # The pool is his resistant defense with the vest on, spent once across
    # the doses and never refilled (6E1 p.330). The vest's own share is
    # pinned apart from it: with it on less with it off (`as_struck`).
    from kirby_combat.armor_coverage import as_struck
    from kirby_combat.resolution.defense import compute_defense

    acid = next(x for x in made.combatants["gun"].attacks
                if str(x.source_id) == "880203")
    vest = made.combatants["vest"]
    without = as_struck(vest, [{"source_id": "880301", "counts": False}])
    pool_with = compute_defense(vest, acid).resistant_defense
    pool_without = compute_defense(without, acid).resistant_defense
    assert pool_without == 0
    assert pool_with - pool_without == 6        # the vest's rPD 6
    absorbed = [d["defense_absorbed_body"] for d in made_doses]
    assert absorbed[0] == 6 and sum(absorbed) == pool_without + 6
    assert parity.divergence(missed) == []
    assert parity.divergence(made) == []


#: A Killing 1d6 kept on him (Constant, HD's CONTINUOUS, 6E1 p.127, p.334).
BLASTER = {"id": "880205", "xmlid": "RKA", "name": "Blaster", "levels": 1,
           "modifiers": [OAF, {"xmlid": "CONTINUOUS", "option_id": "",
                               "base_cost": 0.5}]}


def _constant_fight(armor_roll, monkeypatch):
    """The Blaster lands through the menu (its armor 3d6 ``armor_roll``),
    then the fight runs to the attacker's next Phase, where he keeps it on
    the vest (a dose through the attack door, `lingering._dose`), with any
    fresh armor judgement refused."""
    from kirby_combat import armor_coverage

    session = terms_stated(CombatSession.create(
        id="s", combatants=[_man("gun", "a", equipment=[BLASTER]),
                            _man("vest", "b", equipment=[VEST])],
        scene=_scene(), template=SUPERHEROIC,
        dice_roller=FakeRoller([])).start(), MONEY_LAST_SIDE_STANDING_AUTO)
    session = groups_stated(session, {"Blaster": "HANDGUNS"})
    offer = next(a for a in _situation_for(session, "gun").menu
                 if a.kind == "attack" and a.target_id == "vest"
                 and str(a._attack_view.source_id) == "880205")
    session = resolve_chosen(
        session, session.combatants["gun"], offer, template=SUPERHEROIC,
        roller=FakeRoller(_dice(CHEST, armor=[armor_roll])),
    ).session

    def no_judging(*args, **kwargs):
        raise AssertionError("a dose judged the armor afresh")

    monkeypatch.setattr(armor_coverage, "judge", no_judging)
    encounter = Encounter(id="e", turn=session.timeline.turn,
                          segment=session.timeline.segment, sessions=[session])
    for _ in range(24):
        if _doses(encounter.sessions[0]):
            break
        encounter = run_guarded_phase(encounter, _Script("nobody", lambda a: False),
                                      roller=_Sixes(), on_unresolvable="raise",
                                      guards=OUT_OF_REACH, campaign=None).encounter
    monkeypatch.undo()
    return encounter.sessions[0]


@pytest.mark.parametrize("roll, counts, body", [
    ((3, 3, 4), True, 0),       # 10: made, the vest stops the 6 BODY
    ((4, 4, 3), False, 6),      # 11: missed, all 6 go through
])
def test_a_constant_dose_through_the_door_keeps_the_landing_judgement(
        roll, counts, body, monkeypatch):
    """RULING R19 (controller, 2026-12-03), the door's dose path
    (`armor_on_hit` -> `landing_rows` -> `_kept_from_landing`): a Constant
    attack's later dose keeps the armor answer made where it landed (6E1
    p.392; a dose is not a new use, 6E1 p.127) and draws no armor dice."""
    session = _constant_fight(roll, monkeypatch)
    landing = next(e.result_payload for e in session.event_log
                   if e.kind == "ActionResolved"
                   and str((e.result_payload or {}).get("power_source_id")) == "880205")
    assert landing["armor"][0]["roll"] == sum(roll)
    assert landing["armor"][0]["counts"] is counts
    (dose, *_) = _doses(session)
    assert dose["lingering_mode"] == "constant"
    assert dose["armor"] == landing["armor"]
    assert dose["dice_rolled"]["armor"] == []
    assert dose["body_dealt"] == body
    assert parity.divergence(session) == []


def test_a_defense_put_on_after_the_landing_says_why_it_does_not_count():
    """RULING R20 (controller, 2026-12-03): a rolled defense not worn where
    a lingering attack landed does not count against its doses; its row
    carries the landing's location and the reason."""
    from kirby_combat.armor_coverage import NOT_WORN_AT_LANDING, _kept_from_landing

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO, HEROIC)
    rows = _kept_from_landing(session.combatants["vest"], [
        {"source_id": "880999", "name": "Gone", "location": "Head", "roll": None,
         "needed": None, "counts": True}])
    assert rows == [{"source_id": "880301", "name": "Test Vest",
                     "location": "Head", "roll": None, "needed": None,
                     "counts": False, "reason": NOT_WORN_AT_LANDING}]
