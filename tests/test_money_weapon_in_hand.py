"""In a money fight, a weapon in a man's hand is his (6E2 p.198).

In a Heroic campaign gear is bought with money: a gun is an object, not
anyone's Power, so whoever holds it fights with it. Points-bought Foci keep
the ruling in `kirby_combat.weapons` (6E1 p.380): useless in another man's
hand. Nothing here changes a POINTS fight.

The held weapon is a namespaced view of its owner's purchase
(`kirby_combat.held_gear`): its ids read ``"<owner>/<id>"``, so two men's
identical pistols (kirby-cost numbers each build's objects from 1) stay two
attacks.

Every character is builder-built (`build_from_json`).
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
from kirby_dice import RandomRoller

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
from kirby_combat.template import CombatTemplate
from tests.guards import OUT_OF_REACH

TEMPLATE = CombatTemplate.default_6e_superheroic()

OAF = {"xmlid": "FOCUS", "option_id": "OAF", "base_cost": -1.0}
_CHARS = [{"xmlid": x, "levels": 0} for x in (
    "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED", "REC", "OCV", "DCV")]

PISTOL = {"id": "990202", "xmlid": "RKA", "name": "Pistol", "levels": 1,
          "modifiers": [OAF]}
KNIFE = {"id": "990203", "xmlid": "HKA", "name": "Knife", "levels": 1,
         "modifiers": [OAF]}


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _man(id_, side, *, strength=10, powers=(), equipment=()):
    from kirby_cost.io.build_json import build_from_json

    hero = build_from_json({
        "name": id_, "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0,
        "characteristics": [{"xmlid": "STR", "levels": strength - 10}] + _CHARS,
        "powers": list(powers), "skills": [], "perks": [], "talents": [],
        "martial_arts": [], "disadvantages": [], "equipment": list(equipment),
    })
    return replace(HeroCombatant.from_build(hero, id=id_), side=Side.named(side))


#: Each test weapon's Weapon Familiarity group, stated in a MONEY fight
#: (`weapon_groups`; a MONEY fight refuses to step without them). Nobody
#: here buys a familiarity, so every shot is -3 OCV (6E2 p.198); the shots
#: these tests take roll 3s, which always hit (6E2 p.35).
GROUPS = {"Pistol": "HANDGUNS", "Knife": "BLADES", "Gun Kit": "RIFLES",
          "Kit": "HANDGUNS", "Derringer": "HANDGUNS", "Rifle": "RIFLES"}


def _fight(terms, *combatants, scene=None):
    session = terms_stated(CombatSession.create(
        id="s", combatants=list(combatants), scene=scene, template=TEMPLATE,
        dice_roller=RandomRoller(seed=1)).start(), terms)
    if terms is MONEY_LAST_SIDE_STANDING_AUTO:
        session = groups_stated(session, GROUPS)
    return session


def _weapon(session, owner_id, name):
    return next(w for w in W.accessible_foci(session.combatants[owner_id])
                if w.name == name)


def _take(session, weapon, holder_id):
    return W.move_weapon(session, weapon, by_id=holder_id, cause=W.TAKEN,
                         holder_id=holder_id, position=None)


def _sources(session, who):
    return {str(a.source_id) for a in session.combatants[who].attacks}


def _attack(combatant, source_id):
    return next(a for a in combatant.attacks if str(a.source_id) == source_id)


class _AlwaysLow(RandomRoller):
    """Every die shows 1: every Attack Roll is a 3 and hits (6E2 p.35)."""

    def roll_dice(self, n, sides):
        return [1] * n


# ---------------------------------------------------------------------------
# Whose attack it is
# ---------------------------------------------------------------------------

def test_money_holder_fights_with_it():
    """6E2 p.198: money gear is an object; in his hand it is his weapon."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", equipment=[PISTOL]), _man("hold", "b"))
    assert "990202" in _sources(session, "own")
    assert not _sources(session, "hold") & {"990202", "own/990202"}

    after = _take(session, _weapon(session, "own", "Pistol"), "hold")
    assert "own/990202" in _sources(after, "hold")
    held = _attack(after.combatants["hold"], "own/990202")
    assert held.name == "Pistol"
    assert not _sources(after, "own") & {"990202", "own/990202"}


def test_points_holder_gains_nothing():
    """6E1 p.380, the module's ruling: a POINTS fight is unchanged."""
    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", equipment=[PISTOL]), _man("hold", "b"))
    before = _sources(session, "hold")
    after = _take(session, _weapon(session, "own", "Pistol"), "hold")
    assert _sources(after, "hold") == before
    assert "990202" not in _sources(after, "own")


def test_points_focus_in_powers_stays_useless_in_money_fight():
    """A Focus bought with points (in Powers) is the owner's Power, money
    fight or not (6E1 p.380 ruling)."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", powers=[PISTOL]), _man("hold", "b"))
    before = _sources(session, "hold")
    after = _take(session, _weapon(session, "own", "Pistol"), "hold")
    assert _sources(after, "hold") == before
    assert "990202" not in _sources(after, "own")


def test_holder_str_augments_a_held_knife():
    """STR adds to an HKA (6E1 p.241) --- the STR of the man swinging it."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", strength=10, equipment=[KNIFE]),
                     _man("hold", "b", strength=20))
    after = _take(session, _weapon(session, "own", "Knife"), "hold")
    held = _attack(after.combatants["hold"], "own/990203")
    his_own = _attack(_man("ref", "b", strength=20, equipment=[KNIFE]), "990203")
    owners = _attack(session.combatants["own"], "990203")

    def dice(a):
        return (a.damage_dice, a.half_die, a.plus_one, a.minus_one)

    assert dice(held) == dice(his_own)
    assert dice(held) != dice(owners)


def test_same_ids_two_attacks():
    """Review Focus 1: two builder-built pistols share their purchase id. The
    holder fights with both, each resolvable, and his own is still his."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", equipment=[PISTOL]),
                     _man("hold", "b", equipment=[PISTOL]))
    after = _take(session, _weapon(session, "own", "Pistol"), "hold")
    assert {"990202", "own/990202"} <= _sources(after, "hold")
    assert [w.weapon_id for w in W.accessible_foci(after.combatants["hold"])] == ["990202"]

    for source in ("990202", "own/990202"):
        offer = next(a for a in _situation_for(after, "hold").menu
                     if a.kind == "attack" and a.target_id == "own"
                     and str(a._attack_view.source_id) == source)
        resolved = resolve_chosen(after, after.combatants["hold"], offer,
                                  template=TEMPLATE, roller=_AlwaysLow(seed=1))
        row = [e for e in resolved.events if e.kind == "ActionResolved"][-1]
        assert str(row.result_payload["power_source_id"]) == source
        assert row.result_payload["hit"] is True


def test_hands_twice_live_and_replayed():
    """Review Focus 2: owner -> holder -> ground -> owner. Each man's sheet
    is right after each move, live and folded back up from the log."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", equipment=[PISTOL]), _man("hold", "b"))
    pistol = _weapon(session, "own", "Pistol")

    def check(s, own_has, hold_has):
        for live_or_replay in (s, parity.rebuilt(s)):
            assert ("990202" in _sources(live_or_replay, "own")) is own_has
            assert ("own/990202" in _sources(live_or_replay, "hold")) is hold_has
            assert "990202" not in _sources(live_or_replay, "hold")
        assert parity.divergence(s) == []

    check(session, True, False)
    session = _take(session, pistol, "hold")
    check(session, False, True)
    session = W.move_weapon(session, pistol, by_id="own", cause=W.DISARMED,
                            holder_id=None, position=None)
    check(session, False, False)
    session = W.move_weapon(session, pistol, by_id="own", cause=W.PICKED_UP,
                            holder_id="own", position=None)
    check(session, True, False)


def test_multipower_of_guns_taken_whole():
    """Review Focus 5: a Multipower bought OAF is one object (6E1 p.377); in
    Equipment it is money gear, taken whole, every slot an attack for the
    holder, under the framework's namespaced id."""
    mp = {"id": "MP", "xmlid": "MULTIPOWER", "name": "Gun Kit", "base_cost": 30.0,
          "modifiers": [OAF]}
    s1 = {"id": "S1", "xmlid": "RKA", "name": "Rifle", "levels": 2, "parent": "MP"}
    s2 = {"id": "S2", "xmlid": "RKA", "name": "Pistol", "levels": 1, "parent": "MP"}
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", equipment=[mp, s1, s2]), _man("hold", "b"))
    # build_from_json numbers a framework and its slots afresh; read them back.
    slots = {a.name: str(a.source_id) for a in session.combatants["own"].attacks}
    (kit,) = W.money_weapons(session.combatants["own"])
    assert kit.money is True
    assert kit.power_ids == frozenset({kit.weapon_id, slots["Rifle"], slots["Pistol"]})

    after = _take(session, kit, "hold")
    namespaced = {f"own/{slots['Rifle']}", f"own/{slots['Pistol']}"}
    assert namespaced <= _sources(after, "hold")
    held = [a for a in after.combatants["hold"].attacks if str(a.source_id) in namespaced]
    assert {a.framework_id for a in held} == {f"own/{kit.weapon_id}"}
    assert not _sources(after, "own") & set(slots.values())


def test_a_slot_with_its_own_focus_under_an_equipment_framework_is_money():
    """Carried from Task 5: a slot with its own Accessible Focus inside an
    Equipment framework that has none is its own object, and money gear."""
    mp = {"id": "MP", "xmlid": "MULTIPOWER", "name": "Kit", "base_cost": 30.0}
    s1 = {"id": "S1", "xmlid": "RKA", "name": "Derringer", "levels": 1,
          "parent": "MP", "modifiers": [OAF]}
    man = _man("own", "a", equipment=[mp, s1])
    (derringer,) = W.accessible_foci(man)
    assert (derringer.name, derringer.money) == ("Derringer", True)


# ---------------------------------------------------------------------------
# The seam: offered, resolved, folded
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


def test_offered_resolved_folded():
    """`run_phase` offers the holder the held pistol, resolves the shot
    through its namespaced id, and folds the ActionResolved."""
    scene = Scene(
        id="room", name="Room", bounds=SceneBounds(0, 0, 0, 40, 40, 10),
        surfaces=[], walls=[], hazards=[], ambient=AmbientConditions(),
        combatant_positions={"own": Position(10.0, 10.0, 0.0),
                             "hold": Position(14.0, 10.0, 0.0)},
    )
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", equipment=[PISTOL]), _man("hold", "b"),
                     scene=scene)
    session = _take(session, _weapon(session, "own", "Pistol"), "hold")
    chooser = _Script("hold", lambda a: (
        a.kind == "attack" and a.target_id == "own"
        and str(a._attack_view.source_id) == "own/990202"))
    encounter = Encounter(id="e", turn=session.timeline.turn,
                          segment=session.timeline.segment, sessions=[session])
    for _ in range(12):
        if chooser.played:
            break
        encounter = run_guarded_phase(encounter, chooser, roller=_AlwaysLow(seed=1),
                                      on_unresolvable="raise",
                                      guards=OUT_OF_REACH, campaign=None).encounter
    assert chooser.played, "the holder was never offered the held pistol"
    after = encounter.sessions[0]
    declared = {e.id for e in after.event_log
                if e.kind == "ActionDeclared" and e.combatant_id == "hold"}
    rows = [e.result_payload for e in after.event_log
            if e.kind == "ActionResolved" and e.declaration_event_id in declared]
    assert rows and rows[-1]["power_source_id"] == "own/990202"
    assert rows[-1]["target_id"] == "own"
    assert parity.divergence(after) == []


# ---------------------------------------------------------------------------
# A money weapon's Charges are the weapon's (6E2 p.198; 6E1 p.332, p.407)
# ---------------------------------------------------------------------------

CHARGES_SIX = {"xmlid": "CHARGES", "option_id": "SIX"}
SIXGUN = {**PISTOL, "modifiers": [OAF, CHARGES_SIX]}


def _offered(session, who, source):
    return [a for a in _situation_for(session, who).menu
            if a.kind == "attack" and str(a._attack_view.source_id) == source]


def _shoot(session, who, source, times=1):
    for _ in range(times):
        (offer, *_rest) = [a for a in _offered(session, who, source)
                           if a.target_id != who]
        session = resolve_chosen(session, session.combatants[who], offer,
                                 template=TEMPLATE,
                                 roller=_AlwaysLow(seed=1)).session
    return session


def _left(session, who, source, capacity=6):
    from kirby_combat.charges import spent_charges

    return capacity - spent_charges(session, who).get(source, 0)


def _drop_and_pick_up(session, owner, holder, weapon):
    session = W.move_weapon(session, weapon, by_id=owner, cause=W.DROPPED,
                            holder_id=None, position=None)
    return W.move_weapon(session, weapon, by_id=holder, cause=W.PICKED_UP,
                         holder_id=holder, position=None)


def test_the_shots_left_travel_with_the_gun():
    """Owner fires 2 of 6 and drops it; the man who picks it up has 4, and
    is not offered it once they are gone; its owner takes it back with what
    he left --- live and on replay."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", equipment=[SIXGUN]), _man("hold", "b"))
    gun = _weapon(session, "own", "Pistol")
    session = _shoot(session, "own", "990202", times=2)
    assert _left(session, "own", "990202") == 4

    session = _drop_and_pick_up(session, "own", "hold", gun)
    assert _left(session, "hold", "own/990202") == 4
    session = _shoot(session, "hold", "own/990202", times=4)
    assert _left(session, "hold", "own/990202") == 0
    assert _offered(session, "hold", "own/990202") == []

    session = _take(session, gun, "own")
    assert _left(session, "own", "990202") == 0
    assert _offered(session, "own", "990202") == []
    replay = parity.rebuilt(session)
    assert _left(replay, "own", "990202") == 0
    assert parity.divergence(session) == []


def test_the_owner_gets_back_what_the_holder_left():
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", equipment=[SIXGUN]), _man("hold", "b"))
    gun = _weapon(session, "own", "Pistol")
    session = _shoot(session, "own", "990202", times=1)
    session = _take(session, gun, "hold")
    session = _shoot(session, "hold", "own/990202", times=2)
    session = _take(session, gun, "own")
    assert _left(session, "own", "990202") == 3
    assert len(_offered(session, "own", "990202")) >= 1


def test_a_charged_multipower_taken_whole_is_one_supply():
    """6E1 p.407: the reserve's Charges are one supply for every slot ---
    and in a money fight that supply is the weapon's, whoever fires it."""
    mp = {"id": "MP", "xmlid": "MULTIPOWER", "name": "Gun Kit", "base_cost": 30.0,
          "modifiers": [OAF, {"xmlid": "CHARGES", "option_id": "FOUR"}]}
    s1 = {"id": "S1", "xmlid": "RKA", "name": "Rifle", "levels": 2, "parent": "MP"}
    s2 = {"id": "S2", "xmlid": "RKA", "name": "Pistol", "levels": 1, "parent": "MP"}
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", equipment=[mp, s1, s2]), _man("hold", "b"))
    slots = {a.name: str(a.source_id) for a in session.combatants["own"].attacks}
    (kit,) = W.money_weapons(session.combatants["own"])
    session = _shoot(session, "own", slots["Rifle"])
    session = _take(session, kit, "hold")
    assert _left(session, "hold", f"own/{kit.weapon_id}", capacity=4) == 3
    session = _shoot(session, "hold", f"own/{slots['Pistol']}")
    assert _left(session, "hold", f"own/{kit.weapon_id}", capacity=4) == 2
    session = _take(session, kit, "own")
    assert _left(session, "own", kit.weapon_id, capacity=4) == 2
    assert parity.divergence(session) == []


def test_points_fight_shots_stay_the_firers():
    """POINTS: the holder gains nothing, so there is nothing to draw on, and
    the owner's count is his own as before."""
    from kirby_combat.charges import spent_charges

    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", equipment=[SIXGUN]), _man("hold", "b"))
    gun = _weapon(session, "own", "Pistol")
    session = _shoot(session, "own", "990202", times=2)
    session = _drop_and_pick_up(session, "own", "hold", gun)
    assert spent_charges(session, "hold") == {}
    assert _offered(session, "hold", "own/990202") == []
    assert spent_charges(session, "own") == {"990202": 2}


# ---------------------------------------------------------------------------
# Final review: termless logs, Clips, held framework shapes (F3b, F5, F6)
# ---------------------------------------------------------------------------

def test_a_termless_log_moves_a_money_weapon_as_points():
    """F3b: a log with no FightTermsStated at all predates money gear
    (0.40), so its gear was bought with points: the holder gains nothing
    and nothing asks for the terms it never stated."""
    session = CombatSession.create(
        id="s", combatants=[_man("own", "a", equipment=[PISTOL]), _man("hold", "b")],
        scene=None, template=TEMPLATE, dice_roller=RandomRoller(seed=1)).start()
    after = _take(session, _weapon(session, "own", "Pistol"), "hold")
    assert "own/990202" not in _sources(after, "hold")
    assert "990202" not in _sources(after, "own")
    assert parity.divergence(after) == []


SIX_IN_TWO_CLIPS = {"xmlid": "CHARGES", "option_id": "SIX",
                    "adders": [{"xmlid": "CLIPS", "levels": 1, "selected": True}]}


def test_the_clips_travel_with_the_gun():
    """F5: a money weapon's Clips are part of the weapon (6E1 p.369). The
    holder changes a clip; its owner takes it back with the fresh clip in
    and no spare left."""
    from kirby_combat.charges import clips_changed, clips_on
    from kirby_combat.reload import RELOAD, reload_offers

    gun = {**PISTOL, "modifiers": [OAF, SIX_IN_TWO_CLIPS]}
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", equipment=[gun]), _man("hold", "b"))
    assert clips_on(session.combatants["own"].hero.equipment[0]) == 2
    pistol = _weapon(session, "own", "Pistol")
    session = _shoot(session, "own", "990202", times=2)
    session = _take(session, pistol, "hold")
    session = _shoot(session, "hold", "own/990202")
    assert _left(session, "hold", "own/990202") == 3
    (offer,) = [o for o in reload_offers(session, session.combatants["hold"])
                if o.kind == RELOAD]
    session = resolve_chosen(session, session.combatants["hold"], offer,
                             template=TEMPLATE, roller=_AlwaysLow(seed=1)).session
    assert _left(session, "hold", "own/990202") == 6
    assert clips_changed(session, "hold", "own/990202") == 1

    session = _take(session, pistol, "own")
    assert clips_changed(session, "own", "990202") == 1
    assert _left(session, "own", "990202") == 6
    session = _shoot(session, "own", "990202")
    assert reload_offers(session, session.combatants["own"]) == [], "no spare clip"
    assert parity.divergence(session) == []


def test_a_focused_slot_taken_alone_from_an_unfocused_framework():
    """F6a: a slot with its own Accessible Focus under an Equipment framework
    with none goes alone. The holder fires it under its namespaced id, his
    menu builds, and its WF group is the one its owner stated for the
    framework he bought it in (`weapons.money_attack_sources`)."""
    from kirby_combat.money_gear import familiarity_ocv_delta

    mp = {"id": "MP", "xmlid": "MULTIPOWER", "name": "Kit", "base_cost": 30.0}
    s1 = {"id": "S1", "xmlid": "RKA", "name": "Derringer", "levels": 1,
          "parent": "MP", "modifiers": [OAF]}
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", equipment=[mp, s1]), _man("hold", "b"))
    (derringer,) = W.money_weapons(session.combatants["own"])
    (kit,) = W.money_attack_sources(session.combatants["own"])
    assert kit.name == "Kit" and derringer.weapon_id in kit.power_ids

    after = _take(session, derringer, "hold")
    held = f"own/{derringer.weapon_id}"
    assert held in _sources(after, "hold")
    assert derringer.weapon_id not in _sources(after, "own")
    assert _offered(after, "hold", held)
    shot = _attack(after.combatants["hold"], held)
    assert familiarity_ocv_delta(after, "hold", shot) == -3
    shot_after = _shoot(after, "hold", held)
    assert parity.divergence(shot_after) == []


def test_a_held_money_multipower_answers_to_its_owner():
    """F6b: the holder fires a slot of a held money Multipower as
    ``own/<slot>``; its -3 reads the group its OWNER stated for the
    framework, and its Charges come off the owner's one supply."""
    from fixtures.familiarity import wf_kind

    from kirby_combat.money_gear import familiarity_ocv_delta

    mp = {"id": "MP", "xmlid": "MULTIPOWER", "name": "Gun Kit", "base_cost": 30.0,
          "modifiers": [OAF, {"xmlid": "CHARGES", "option_id": "FOUR"}]}
    s1 = {"id": "S1", "xmlid": "RKA", "name": "Rifle", "levels": 2, "parent": "MP"}
    s2 = {"id": "S2", "xmlid": "RKA", "name": "Pistol", "levels": 1, "parent": "MP"}

    def holding(holder_skills):
        from kirby_cost.io.build_json import build_from_json

        hero = build_from_json({
            "name": "hold", "template": "builtIn.Heroic6E.hdt", "base_points": 175,
            "disad_points": 50, "experience": 0,
            "characteristics": [{"xmlid": "STR", "levels": 0}] + _CHARS,
            "powers": [], "skills": list(holder_skills), "perks": [],
            "talents": [], "martial_arts": [], "disadvantages": [], "equipment": [],
        })
        holder = replace(HeroCombatant.from_build(hero, id="hold"),
                         side=Side.named("b"))
        session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                         _man("own", "a", equipment=[mp, s1, s2]), holder)
        (kit,) = W.money_weapons(session.combatants["own"])
        return _take(session, kit, "hold"), kit

    session, kit = holding(())
    slots = {a.name: str(a.source_id) for a in session.combatants["hold"].attacks}
    assert set(slots.values()) == {f"own/{i}" for i in kit.power_ids - {kit.weapon_id}}
    pistol = _attack(session.combatants["hold"], slots["Pistol"])
    assert familiarity_ocv_delta(session, "hold", pistol) == -3   # RIFLES, unfamiliar
    familiar, _ = holding(wf_kind("SMALLARMS", "RIFLES"))
    (its_pistol,) = [a for a in familiar.combatants["hold"].attacks
                     if a.name == "Pistol"]
    assert familiarity_ocv_delta(familiar, "hold", its_pistol) == 0

    session = _shoot(session, "hold", slots["Pistol"])
    assert _left(session, "hold", f"own/{kit.weapon_id}", capacity=4) == 3
    session = _take(session, kit, "own")
    assert _left(session, "own", kit.weapon_id, capacity=4) == 3
    assert parity.divergence(session) == []
