"""Deadly Blow (6E1 p.113) and Weaponmaster (6E1 p.116) add Damage Classes to
a weapon's Killing Attack in a fight.

A Weaponmaster is limited by the WEAPON, so its dice are the weapon's dice
everywhere. A Deadly Blow is limited by the CIRCUMSTANCES, which are free
text: the table states whom it applies to, and nothing is added until it does.
Which weapon each covers is kirby-cost's rule (`kirby_cost.engine.talents`).
"""
from __future__ import annotations

from dataclasses import replace

import pytest
from kirby_dice import RandomRoller

import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
from fixtures.terms import POINTS_LAST_SIDE_STANDING_AUTO, terms_stated
from kirby_cost.engine.damage import Doubling
from kirby_combat.actions import haymaker
from kirby_combat.enumeration import dice_label
from kirby_combat.hero_view import HeroCombatant
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.loop.run import _situation_for
from kirby_combat.scene.scene import AmbientConditions, Position, Scene, SceneBounds
from kirby_combat.serialization import from_dict, to_dict
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.side import Side
from kirby_combat.talents.dc_talents import (
    dc_talent_notes, deadly_blow_against, state_deadly_blow,
)
from kirby_combat.template import CombatTemplate
from tests.guards import OUT_OF_REACH

TEMPLATE = CombatTemplate.default_6e_superheroic()


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _weapon(xmlid, name, dice, *mods, focus=True, kind="POWER"):
    from kirby_cost.builder import Kind, Pick, Purchase

    picks = ((Pick("FOCUS", 0, "OAF"),) if focus else ()) + tuple(mods)
    return Purchase(Kind[kind], xmlid, dice, name, None, (), picks,
                    "ED" if xmlid == "ENERGYBLAST" else "PD")


def _talent(xmlid, name, *, option="VERYLIMITED", said=None, levels=1):
    from kirby_cost.builder import Kind, Purchase

    return Purchase(Kind.TALENT, xmlid, levels, name, option, (), (), said)


def _master(said="only with swords", name="Weaponmaster: HKA", **kw):
    return _talent("WEAPON_MASTER", name, said=said, **kw)


def _blow(name="Deadly Blow: HKA", said="against robots", **kw):
    return _talent("DEADLYBLOW", name, said=said, **kw)


def _man(id_, side, *purchases, maneuvers=()):
    from kirby_cost.builder import Template, apply, buy, new_build
    from kirby_cost.io.build_json import build_from_json
    from kirby_cost.template.hdt_provider import HDTTemplateProvider

    provider = HDTTemplateProvider()
    template = provider.for_template(Template.SUPERHEROIC.value)
    doc = new_build(Template.SUPERHEROIC, template_provider=provider, name=id_,
                    base_points=400, disad_points=0, experience=0)
    for p in purchases:
        doc = apply(doc, [buy(doc, p, template=template)])
    if maneuvers:
        doc = {**doc, "martial_arts": list(maneuvers)}
    return replace(HeroCombatant.from_build(build_from_json(doc), id=id_),
                   side=Side.named(side))


def _dice(combatant, name):
    return dice_label(next(a for a in combatant.attacks if a.name == name))


def _fight(*combatants, at=None):
    scene = None
    if at is not None:
        scene = Scene(id="f", name="F", bounds=SceneBounds(0, 0, 0, 40, 40, 10),
                      surfaces=[], walls=[], hazards=[], ambient=AmbientConditions(),
                      combatant_positions={k: Position(x, 10.0, 0.0) for k, x in at.items()})
    return terms_stated(CombatSession.create(
        id="s", combatants=list(combatants), scene=scene, template=TEMPLATE,
        dice_roller=RandomRoller(seed=1)).start(), POINTS_LAST_SIDE_STANDING_AUTO)


def _blow_id(combatant):
    (one,) = {b.talent_id for a in combatant.attacks for b in a.deadly_blows}
    return one


def _offer(session, actor, kind, target, weapon):
    return next(a for a in _situation_for(session, actor).menu
                if a.kind == kind and a.target_id == target
                and (a.power_name == weapon
                     or getattr(a._wielded, "name", None) == weapon))


SWORD = ("HKA", "Sword", 1)      # 1d6 (3 DC); STR 10 adds 2: 1½d6K


# -- Weaponmaster ------------------------------------------------------------

def test_weaponmaster_adds_three_dcs_a_level_to_the_weapon_it_names():
    plain = _man("m", "a", _weapon(*SWORD))
    assert _dice(plain, "Sword") == "1½d6K"
    assert _dice(_man("m", "a", _weapon(*SWORD), _master()), "Sword") == "2½d6K"
    assert _dice(_man("m", "a", _weapon(*SWORD), _master(levels=2)), "Sword") == "3½d6K"


def test_weaponmaster_adds_on_top_of_str_not_to_the_doubling_cap():
    """STR adds no more than the weapon's OWN DCs (6E2 p.99): 1d6 takes two
    from STR 10 whatever the Talent adds."""
    man = _man("m", "a", _weapon(*SWORD), _master(levels=3))
    attack = next(a for a in man.attacks if a.name == "Sword")
    assert dice_label(attack) == "4½d6K"
    assert attack.unaugmented.full == 1


@pytest.mark.parametrize("purchases, name, dice", [
    ((_master(),), "Axe", "1½d6K"),                       # not a weapon it names
    ((_master(name="Weaponmaster"),), "Sword", "1½d6K"),  # HKA or RKA unsaid
    ((_master(name="Weaponmaster: RKA"),), "Sword", "1½d6K"),
])
def test_weaponmaster_leaves_every_other_weapon_alone(purchases, name, dice):
    assert _dice(_man("m", "a", _weapon("HKA", name, 1), *purchases), name) == dice


def test_a_bare_hka_is_not_a_weapon():
    """6E2 p.92: claws are not held."""
    man = _man("m", "a", _weapon("HKA", "Sword", 1, focus=False), _master())
    assert _dice(man, "Sword") == "1½d6K"


def test_a_weapon_in_equipment_is_one_without_a_focus():
    man = _man("m", "a", _weapon("HKA", "Sword", 1, focus=False, kind="EQUIPMENT"), _master())
    assert _dice(man, "Sword") == "2½d6K"


def test_the_widest_ranged_weaponmaster():
    man = _man("m", "a", _weapon("RKA", "Pistol", 2), _weapon(*SWORD),
               _master(said=None, name="Weaponmaster", option="ANYRANGED"))
    assert (_dice(man, "Pistol"), _dice(man, "Sword")) == ("3d6K", "1½d6K")


@pytest.mark.parametrize("advantage, dice", [
    (("ARMORPIERCING", 1, None), "2d6-1K"),             # +¼
    (("INCREASEDSTUNMULTIPLIER", 1, None), "2d6-1K"),   # +¼
    (("PENETRATING", 1, None), "1½d6K"),                # +½
    (("AUTOFIRE", 0, "FIVE"), "1½d6K"),                 # +½
    (("DOUBLEKB", 0, None), "1½d6K"),                   # +½
    (("REDUCEDEND", 0, "ZERO"), "2d6K"),                # no effect on damage
])
def test_an_advantaged_weapon_goes_down_its_own_column(advantage, dice):
    """6E1 p.113 sends a weapon with Advantages to 6E2 p.99-101: a row of the
    Advantage's column for each DC. 1d6, three rows on."""
    from kirby_cost.builder import Pick

    master = _master("only with guns", name="Weaponmaster: RKA")
    man = _man("m", "a", _weapon("RKA", "Gun", 1, Pick(*advantage)), master)
    assert _dice(man, "Gun") == dice
    assert dc_talent_notes(_fight(man, _man("foe", "b")), "m") == []


def test_two_talents_on_an_advantaged_weapon_are_worth_their_sum():
    """1d6 at +½ is 4 DC; with 3 and 3 it is 10, 2d6+1 (6E2 p.101)."""
    from kirby_cost.builder import Pick

    man = _man("m", "a", _weapon("RKA", "Gun", 1, Pick("PENETRATING", 1, None)),
               _master("only with guns", name="Weaponmaster: RKA"), _blow(name="Deadly Blow: RKA"))
    s = state_deadly_blow(_two_foes(man), "m", _blow_id(man), against=("robot",))
    view = _offer(s, "m", "attack", "robot", "Gun")._attack_view
    assert dice_label(view) == "2d6+1K"
    assert dice_label(deadly_blow_against(s, "m", view, "man", as_of=None)) == "1½d6K"


def test_one_defined_for_normal_damage_weapons():
    """6E1 p.113: for Normal Damage weapons instead of Killing ones."""
    man = _man("m", "a", _weapon("ENERGYBLAST", "Sling", 4), _weapon(*SWORD),
               _blow(name="Deadly Blow: Normal Damage"))
    s = state_deadly_blow(_two_foes(man), "m", _blow_id(man), against=("robot",))
    sling = _offer(s, "m", "attack", "robot", "Sling")
    assert dice_label(sling._attack_view).startswith("7d6") and _rolled(s, sling) == 7
    assert _dice(man, "Sword") == dice_label(_offer(s, "m", "attack", "robot", "Sword")._attack_view)


def test_a_psychic_gun_is_no_normal_damage_weapon():
    from kirby_cost.builder import Kind, Pick, Purchase

    gun = Purchase(Kind.POWER, "EGOATTACK", 4, "Mind Gun", None, (),
                   (Pick("FOCUS", 0, "OAF"),), "Human")
    man = _man("m", "a", gun, _blow(name="Deadly Blow: Normal Damage"))
    assert next(a for a in man.attacks if a.name == "Mind Gun").deadly_blows == ()


def test_a_thrown_hka_is_still_an_hka():
    """6E1 p.113: HKAs or RKAs, the Power the weapon is built with."""
    from kirby_cost.builder import Pick

    knife = _weapon("HKA", "Knife", 1, Pick("RANGED", 0, None))
    said = "only with knives and Knife"
    plain, hka, rka = (_dice(_man("m", "a", knife, *t), "Knife") for t in (
        (), (_master(said, name="Weaponmaster: HKA"),), (_master(said, name="Weaponmaster: RKA"),)))
    assert rka == plain != hka


def test_the_blow_struck_rolls_the_dice_shown():
    man = _man("m", "a", _weapon(*SWORD), _master())
    session = _fight(man, _man("foe", "b"))
    offer = _offer(session, "m", "attack", "foe", "Sword")
    assert "2½d6K" in offer.summary
    assert _rolled(session, offer) == 3         # two whole dice and the half


class _Ones(RandomRoller):
    def roll_dice(self, n, sides):
        return [1] * n


def _rolled(session, offer):
    """How many damage dice the resolved attack's row records."""
    out = resolve_chosen(session, session.combatants[_owner(session, offer)], offer,
                         template=TEMPLATE, roller=_Ones(seed=1))
    row = next(e.result_payload for e in out.events if e.kind == "ActionResolved"
               and "dice_rolled" in e.result_payload)
    return len(row["dice_rolled"]["damage"])


def _owner(session, offer):
    return next(c for c in session.combatants if c != offer.target_id)


# -- Deadly Blow -------------------------------------------------------------

def _killer(*extra, **kw):
    return _man("m", "a", _weapon(*SWORD), _blow(**kw), *extra)


def _two_foes(killer, **kw):
    return _fight(killer, _man("robot", "b"), _man("man", "b"), **kw)


def test_nothing_is_added_until_the_table_says_whom_it_applies_to():
    killer = _killer()
    session = _two_foes(killer)
    assert _dice(killer, "Sword") == "1½d6K"
    assert "1½d6K" in _offer(session, "m", "attack", "robot", "Sword").summary
    (note,) = dc_talent_notes(session, "m")
    assert "against robots" in note and "has not said" in note


def test_it_adds_three_dcs_against_the_stated_man_only():
    killer = _killer()
    session = state_deadly_blow(_two_foes(killer), "m", _blow_id(killer), against=("robot",))
    robot = _offer(session, "m", "attack", "robot", "Sword")
    man = _offer(session, "m", "attack", "man", "Sword")
    assert "2½d6K" in robot.summary and "1½d6K" not in robot.summary
    assert "Deadly Blow +3 DC" in robot.summary and "2½d6K" in robot.judged_summary
    assert "1½d6K" in man.summary and "Deadly Blow" not in man.summary
    assert dc_talent_notes(session, "m") == []
    assert _rolled(session, robot) == 3


def test_a_later_statement_replaces_the_earlier_one():
    """A circumstance (from behind, off guard) can start or stop being true."""
    killer = _killer()
    s = state_deadly_blow(_two_foes(killer), "m", _blow_id(killer), against=("robot",))
    s = state_deadly_blow(s, "m", _blow_id(killer), against=("man",))
    assert "1½d6K" in _offer(s, "m", "attack", "robot", "Sword").summary
    assert "2½d6K" in _offer(s, "m", "attack", "man", "Sword").summary
    s = state_deadly_blow(s, "m", _blow_id(killer), against=())
    assert "1½d6K" in _offer(s, "m", "attack", "man", "Sword").summary
    assert dc_talent_notes(s, "m") == []


@pytest.mark.parametrize("who, talent, against, error", [
    ("nobody", None, ("robot",), KeyError),
    ("m", "999", ("robot",), ValueError),
    ("m", None, ("ghost",), KeyError),
    ("m", None, ("m",), ValueError),
])
def test_a_wrong_statement_is_refused(who, talent, against, error):
    killer = _killer()
    with pytest.raises(error):
        state_deadly_blow(_two_foes(killer), who, talent or _blow_id(killer), against=against)


def test_weaponmaster_and_deadly_blow_stack():
    killer = _killer(_master())
    s = state_deadly_blow(_two_foes(killer), "m", _blow_id(killer), against=("robot",))
    assert "3½d6K" in _offer(s, "m", "attack", "robot", "Sword").summary
    assert "2½d6K" in _offer(s, "m", "attack", "man", "Sword").summary


def test_a_haymaker_states_and_lands_with_both():
    killer = _killer()
    s = state_deadly_blow(_two_foes(killer), "m", _blow_id(killer), against=("robot",))
    offer = _offer(s, "m", "haymaker", "robot", "Sword")
    # 5 DC + 3 = 8 (2½d6); + 4 = 12 (4d6).
    assert "2½d6K" in offer.summary and "4d6K" in offer.summary
    assert "1½d6K" not in offer.summary and "3d6K" not in offer.summary
    assert dice_label(haymaker.with_bonus(offer._attack_view, doubling=Doubling.STRENGTH)) == "4d6K"


MARTIAL_STRIKE = {
    "id": "mv-strike", "xmlid": "MANEUVER", "base_cost": 4.0, "alias": "Martial Strike",
    "maneuver": True, "category": "Hand To Hand", "display": "Martial Strike",
    "ocv": "+0", "dcv": "+2", "dc": 2, "phase": "1/2", "effect": "[NORMALDC] Strike",
    "add_str": True, "maneuver_active_cost": 0, "damage_type": 0, "max_str": 0,
    "str_multiplier": 1, "use_weapon": True,
}


def test_a_martial_strike_with_the_sword_carries_it():
    killer = _man("m", "a", _weapon(*SWORD), _blow(), maneuvers=(MARTIAL_STRIKE,))
    s = state_deadly_blow(_two_foes(killer), "m", _blow_id(killer), against=("robot",))
    assert "HKA 3d6+1" in _offer(s, "m", "maneuver", "robot", "Sword").summary   # 5 + 3 + 2
    assert "HKA 2d6+1" in _offer(s, "m", "maneuver", "man", "Sword").summary


def test_aiming_it_at_another_man_takes_it_off_again():
    """A stray shot strikes whoever it strikes (6E2 p.43), on his own terms."""
    killer = _killer()
    s = state_deadly_blow(_two_foes(killer), "m", _blow_id(killer), against=("robot",))
    view = _offer(s, "m", "attack", "robot", "Sword")._attack_view
    again = deadly_blow_against(s, "m", view, "robot", as_of=None)
    other = deadly_blow_against(s, "m", view, "man", as_of=None)
    assert (dice_label(again), dice_label(other)) == ("2½d6K", "1½d6K")


def test_an_autofire_spray_gives_each_man_his_own():
    from kirby_cost.builder import Pick

    gun = _weapon("RKA", "Gun", 2, Pick("AUTOFIRE", 0, "FIVE"))
    killer = _man("m", "a", gun, _blow(name="Deadly Blow: RKA"))
    s = _two_foes(killer, at={"m": 1.0, "robot": 11.0, "man": 12.0})
    s = state_deadly_blow(s, "m", _blow_id(killer), against=("robot",))
    spray = next(a for a in _situation_for(s, "m").menu if a.kind == "autofire_spray")
    out = resolve_chosen(s, s.combatants["m"], spray, template=TEMPLATE, roller=_Ones(seed=1))
    rolled = {e.result_payload["target_id"]: len(e.result_payload["dice_rolled"]["damage"])
              for e in out.events if e.kind == "ActionResolved"
              and e.result_payload.get("dice_rolled", {}).get("damage")}
    assert rolled == {"robot": 3, "man": 2}


class _Hits(RandomRoller):
    """Every Attack Roll a 3; everything else as it falls."""

    def roll_dice(self, n, sides):
        return [1, 1, 1] if n == 3 else super().roll_dice(n, sides)


def _bomber(*mods):
    from kirby_cost.builder import Pick

    bomb = _weapon("RKA", "Bomb", 4, Pick("AOE", 4, "RADIUS"), *mods)
    man = _man("m", "a", bomb, _blow(name="Deadly Blow: RKA", levels=3))
    s = _two_foes(man, at={"m": 1.0, "robot": 11.0, "man": 12.0})
    return state_deadly_blow(s, "m", _blow_id(man), against=("robot",))


def _doses(events):
    return {e.result_payload["target_id"]: e.result_payload["dice_rolled"]["damage"]
            for e in events if e.kind == "ActionResolved"
            and (e.result_payload.get("dice_rolled") or {}).get("damage")}


def test_in_an_area_it_adds_to_the_men_it_applies_to():
    """Nothing on 6E1 p.113 leaves an Area out. Its damage is rolled once
    (6E1 p.319): the robot takes that roll and the dice the Talent adds."""
    s = _bomber()
    bomb = _offer(s, "m", "attack", "robot", "Bomb")
    assert "4d6K" in bomb.summary
    assert "Deadly Blow +9 DC against robot" in bomb.summary and "against man" not in bomb.summary
    out = resolve_chosen(s, s.combatants["m"], bomb, template=TEMPLATE, roller=_Hits(seed=5))
    rolled = _doses(out.events)
    assert len(rolled["man"]) == 4 < len(rolled["robot"])
    assert rolled["robot"][:4] == rolled["man"]


def test_a_burning_zone_goes_on_taking_it():
    """Constant (6E1 p.127): each later dose is a new roll, one for all."""
    from kirby_combat.standing_areas import Dose, _roll, active_standing_areas, dose
    from kirby_cost.builder import Pick

    s = _bomber(Pick("CONTINUOUS", 0, None))
    bomb = _offer(s, "m", "attack", "robot", "Bomb")
    s = resolve_chosen(s, s.combatants["m"], bomb, template=TEMPLATE, roller=_Hits(seed=5)).session
    (zone,) = active_standing_areas(s)
    before, roller = len(s.event_log), _Hits(seed=6)
    view = next(a for a in s.combatants["m"].attacks if a.name == "Bomb")
    dice = _roll(s, zone, view, ["robot", "man"], roller)
    for victim in ("robot", "man"):
        s = dose(s, zone, view, victim, dice=dice, distance_m=0.0, why=Dose.PHASE,
                 template=TEMPLATE, roller=roller)
    rolled = _doses(s.event_log[before:])
    assert len(rolled["man"]) == 4 < len(rolled["robot"])
    assert rolled["robot"][:4] == rolled["man"]


# -- The record --------------------------------------------------------------

def test_a_saved_fight_reads_back_with_both():
    killer = _killer(_master())
    s = state_deadly_blow(_two_foes(killer), "m", _blow_id(killer), against=("robot",))
    back = from_dict(to_dict(s))
    assert to_dict(back) == to_dict(s)
    offer = _offer(back, "m", "attack", "robot", "Sword")
    assert "3½d6K" in offer.summary
    assert offer._attack_view.deadly_blows == _offer(
        s, "m", "attack", "robot", "Sword")._attack_view.deadly_blows


# -- The other ways he can strike --------------------------------------------

def test_a_push_states_both_dice_and_rolls_them():
    killer = _killer()
    s = state_deadly_blow(_two_foes(killer), "m", _blow_id(killer), against=("robot",))
    push = _offer(s, "m", "push", "robot", "Sword")
    assert "(3d6K instead of 2½d6K)" in push.summary            # 5 + 3, then + 1
    assert _rolled(s, push) == 3


def test_an_offer_at_several_men_says_who_takes_it():
    killer = _man("m", "a", _weapon("RKA", "Bow", 1), _blow(name="Deadly Blow: RKA"))
    s = _two_foes(killer, at={"m": 1.0, "robot": 8.0, "man": 10.0})
    s = state_deadly_blow(s, "m", _blow_id(killer), against=("robot",))
    volley = next(a for a in _situation_for(s, "m").menu if a.kind == "multiple_attack")
    assert "[Deadly Blow +3 DC against robot]" in volley.summary
    assert "against robot, man" not in volley.summary


def test_a_sweep_gives_each_man_his_own():
    killer = _killer()
    s = _two_foes(killer, at={"m": 5.0, "robot": 4.2, "man": 5.8})
    s = state_deadly_blow(s, "m", _blow_id(killer), against=("robot",))
    sweep = next(a for a in _situation_for(s, "m").menu
                 if a.kind == "sweep" and a.power_name == "Sword")
    out = resolve_chosen(s, s.combatants["m"], sweep, template=TEMPLATE, roller=_Ones(seed=1))
    rolled = {e.result_payload["target_id"]: e.result_payload["dice_rolled"]["damage"]
              for e in out.events if e.kind == "ActionResolved"
              and (e.result_payload.get("dice_rolled") or {}).get("damage")}
    assert {k: len(v) for k, v in rolled.items()} == {"robot": 3, "man": 2}


def test_the_str_minimum_takes_the_same_dcs_off_either_way():
    """What a money weapon's STR Minimum takes back is STR (6E2 p.199), so a
    Weaponmaster neither hides it nor is eaten by it."""
    from kirby_combat.money_gear import str_minimum_deltas
    from tests.test_str_minimum import (
        MONEY_LAST_SIDE_STANDING_AUTO, _attack, _fight as money_fight, _knife,
        _man as heroic,
    )
    from kirby_cost.engine.damage import damage_classes
    from kirby_combat.resolution.reduced_penetration import attack_dice

    talent = {"id": "880900", "xmlid": "WEAPON_MASTER", "levels": 1,
              "name": "Weaponmaster: HKA", "option_id": "VERYLIMITED",
              "option_alias": "only with the Knife"}
    plain, master = (heroic("m", "a", strength=25, equipment=[_knife(2, "10")], powers=p)
                     for p in ((), (talent,)))
    seen = []
    for man in (plain, master):
        s = money_fight(MONEY_LAST_SIDE_STANDING_AUTO, man, heroic("o", "b"))
        knife = _attack(s, "m", "Knife")
        seen.append((damage_classes(attack_dice(knife, knife.damage_dice), "killing"),
                     str_minimum_deltas(s, "m", knife, shots=1)))
    assert seen == [(11, (0, -2)), (14, (0, -2))]


# -- What the page says ------------------------------------------------------

def test_the_page_says_which_talents_add_nothing():
    from kirby_combat.brief import Brief

    killer = _killer(_master(said="only with axes"))
    page = str(Brief(_situation_for(_two_foes(killer), "m")))
    assert "Your Talents that add nothing now:" in page
    assert "the table has not said whom it applies to" in page
    assert "only with axes" in page
    plain = str(Brief(_situation_for(_two_foes(_man("m", "a", _weapon(*SWORD))), "m")))
    assert "Your Talents" not in plain


@pytest.mark.parametrize("name, part", [
    ("Deadly Blow", "does not say whether it is bought for HKAs or RKAs"),
    ("Deadly Blow: RKA", "names no RKA weapon"),
])
def test_what_the_words_leave_open_is_reported(name, part):
    (note,) = dc_talent_notes(_two_foes(_killer(name=name)), "m")
    assert part in note


def test_a_fight_run_and_replayed_agrees():
    from kirby_combat.encounter import Encounter
    from kirby_combat.loop import run_guarded_phase
    from kirby_combat.session import parity
    from tests.test_weapon_reach import _Script

    killer = _killer(_master())
    s = state_deadly_blow(_two_foes(killer), "m", _blow_id(killer), against=("robot",))
    enc = Encounter(id="e", turn=s.timeline.turn, segment=s.timeline.segment, sessions=[s])
    chooser = _Script("m", lambda a: a.kind == "attack" and a.target_id == "robot"
                      and a.power_name == "Sword")
    for _ in range(12):
        if chooser.played:
            break
        enc = run_guarded_phase(enc, chooser, roller=_Ones(seed=1), on_unresolvable="raise",
                                guards=OUT_OF_REACH, campaign=None).encounter
    after = enc.sessions[0]
    rows = [e.result_payload for e in after.event_log if e.kind == "ActionResolved"
            and e.result_payload.get("target_id") == "robot"
            and (e.result_payload.get("dice_rolled") or {}).get("damage")]
    assert [len(r["dice_rolled"]["damage"]) for r in rows] == [4]       # 3½d6
    assert parity.divergence(after) == []


# -- Found in review ---------------------------------------------------------

def test_a_spread_states_the_dice_it_rolls():
    killer = _man("m", "a", _weapon("RKA", "Gun", 3), _blow(name="Deadly Blow: RKA"))
    s = state_deadly_blow(_two_foes(killer), "m", _blow_id(killer), against=("robot",))
    spread = _offer(s, "m", "spread", "robot", "Gun")
    assert "(4d6K → 3d6+1K)" in spread.summary
    assert _rolled(s, spread) == 3


def test_a_weapon_built_as_a_compound_goes_by_the_compounds_name():
    """A sword with parts is one Compound Power (6E1 p.119), in a framework's
    slot or out of one."""
    from kirby_cost.io.build_json import build_from_json

    focus = {"xmlid": "FOCUS", "levels": 0, "option_id": "OAF"}
    hero = build_from_json({
        "name": "m", "template": "builtIn.Superheroic6E.hdt", "base_points": 400,
        "disad_points": 0, "experience": 0, "characteristics": [], "skills": [],
        "perks": [], "martial_arts": [], "disadvantages": [], "equipment": [],
        "talents": [{"id": "90", "xmlid": "WEAPON_MASTER", "levels": 1,
                     "name": "Weaponmaster: HKA", "option_id": "VERYLIMITED",
                     "option_alias": "only with swords"}],
        "powers": [{"id": "10", "xmlid": "COMPOUNDPOWER", "name": "Sword",
                    "modifiers": [focus], "sub_powers": [
                        {"id": "11", "xmlid": "HKA", "name": "Blade", "levels": 1},
                        {"id": "12", "xmlid": "STRETCHING", "name": "Length", "levels": 1}]}],
    })
    man = replace(HeroCombatant.from_build(hero, id="m"), side=Side.named("a"))
    assert _dice(man, "Blade") == "2d6K"        # 1d6 + 3 DC; the build states no STR
    assert dc_talent_notes(_fight(man, _man("foe", "b")), "m") == []


def test_a_fault_reading_a_talent_is_not_a_missing_weapon(monkeypatch):
    """`_try_attack` reads a ValueError as "not an attack"."""
    import kirby_combat.talents.dc_talents as dc

    man = _man("m", "a", _weapon(*SWORD), _master())

    def broken(_talent, **_weapon):
        raise ValueError("broken")

    monkeypatch.setattr(dc, "damage_reach", broken)
    with pytest.raises(ValueError, match="broken"):
        man.attacks


def test_a_weapon_drained_to_nothing_is_off_talent_or_no():
    """6E1 p.195. The Talent's dice are not the weapon's."""
    man = _man("m", "a", _weapon("RKA", "Pistol", 2),
               _master(said=None, name="Weaponmaster", option="ANYRANGED"))
    (gun,) = [a for a in man.attacks if a.name == "Pistol"]
    for drained, left in ((1, ["2d6K"]), (2, [])):
        now = replace(man, state=replace(man.state, adjusted_dice={str(gun.source_id): -drained}))
        assert [dice_label(a) for a in now.attacks if a.name == "Pistol"] == left
