"""A weapon's own Reach (6E2 p.201; 6E1 p.284).

A weapon longer than Small reaches further than his arm: Medium +1m, Long
+2m, Extra Long +3m (6E2 p.201), bought as Stretching limited to the weapon
(6E1 p.284). Gear is built the way kirby-arsenal builds it: one Compound
Power (6E1 p.119) holding the attack and a STRETCHING part. These tests buy
that Compound with kirby-cost's builder directly (kirby-combat does not
depend on kirby-arsenal).

RULING (controller, 2026-12-03): the Reach is the weapon's construction, so
it applies in ANY fight. Stretching inside a Compound is the weapon's, not
the man's: his own Reach (`combat_stats().reach_m`, 6E2 p.54) is unchanged.

Every weapon and man here is hand-built; no book item.
"""
from __future__ import annotations
from kirby_cost.engine.damage import Doubling
from kirby_combat.sight import Sight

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
from kirby_combat.actions.reach import (
    RangedAttackHasNoReach,
    attack_reach_m,
)
from kirby_combat.encounter import Encounter
from kirby_combat.hero_view import HeroCombatant, weapon_reach_m
from kirby_combat.loop import run_guarded_phase
from kirby_combat.loop.run import _situation_for
from kirby_combat.session import parity
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.side import Side
from kirby_combat.squads import KEEP_ORDERS
from kirby_combat.template import CombatTemplate
from tests.guards import OUT_OF_REACH

TEMPLATE = CombatTemplate.default_6e_superheroic()

#: How kirby-arsenal limits a weapon's Reach (6E1 p.284): no END, the
#: weapon's Focus, always direct, not noncombat, only to cause damage.
_REACH_MODS = (("REDUCEDEND", "ZERO"), ("FOCUS", "OAF"), ("ALWAYSDIRECT", None),
               ("NONONCOMBAT", None), ("ONLYTOCAUSEDAMAGE", None))


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _pole(name: str, reach: int, *, dice: int):
    """A hand-built pole weapon: a ``dice``d6 HKA and ``reach`` metres of
    Stretching, one Compound Power (6E1 p.119), bought as equipment."""
    from kirby_cost.builder import CompoundPurchase, Kind, Pick, Purchase

    attack = Purchase(Kind.EQUIPMENT, "HKA", dice, name, None, (),
                      (Pick("FOCUS", 0, "OAF"),), "PD")
    stretch = Purchase(Kind.EQUIPMENT, "STRETCHING", reach, f"{name} Reach", None, (),
                       tuple(Pick(x, 0, o) for x, o in _REACH_MODS), None)
    return CompoundPurchase(Kind.EQUIPMENT, name, (attack, stretch))


def _gun(name: str):
    """A hand-built gun: a 1d6 RKA through an Obvious Accessible Focus."""
    from kirby_cost.builder import Kind, Pick, Purchase

    return Purchase(Kind.EQUIPMENT, "RKA", 1, name, None, (),
                    (Pick("FOCUS", 0, "OAF"),), "PD")


def _man(id_, side, *, gear=(), guns=()):
    from kirby_cost.builder import Template, apply, buy, buy_compound, new_build
    from kirby_cost.io.build_json import build_from_json
    from kirby_cost.template.hdt_provider import HDTTemplateProvider

    provider = HDTTemplateProvider()
    template = provider.for_template(Template.HEROIC.value)
    doc = new_build(Template.HEROIC, template_provider=provider, name=id_,
                    base_points=175, disad_points=0, experience=0)
    for compound in gear:
        doc = apply(doc, buy_compound(doc, compound, template=template))
    for gun in guns:
        doc = apply(doc, [buy(doc, gun, template=template)])
    hero = build_from_json(doc)
    return replace(HeroCombatant.from_build(hero, id=id_), side=Side.named(side))


def _named(combatant, name):
    return next(a for a in combatant.attacks if a.name == name)


def _scene(gap_m: float):
    return Scene(
        id="field", name="Field", bounds=SceneBounds(0, 0, 0, 40, 40, 10),
        surfaces=[], walls=[], hazards=[], ambient=AmbientConditions(),
        combatant_positions={"spear": Position(10.0, 10.0, 0.0),
                             "foe": Position(10.0 + gap_m, 10.0, 0.0)},
    )


def _fight(terms, *combatants, scene=None, groups=None):
    session = terms_stated(CombatSession.create(
        id="s", combatants=list(combatants), scene=scene, template=TEMPLATE,
        dice_roller=RandomRoller(seed=1)).start(), terms)
    if groups is not None:
        session = groups_stated(session, groups)
    return session


class _AlwaysLow(RandomRoller):
    """Every die shows 1: every Attack Roll is a 3 and hits (6E2 p.35)."""

    def roll_dice(self, n, sides):
        return [1] * n


# ---------------------------------------------------------------------------
# The view
# ---------------------------------------------------------------------------

def test_spear_reaches_three_metres():
    """6E2 p.54 base 1m plus a Long weapon's +2m (6E2 p.201)."""
    man = _man("spear", "a", gear=[_pole("Pole", 2, dice=1)])
    pole = _named(man, "Pole")
    assert pole.reach_m == 3.0
    (compound,) = man.hero.equipment
    (attack_part,) = [p for p in compound.powers if p.xmlid == "HKA"]
    assert weapon_reach_m(attack_part) == 2.0


def test_weapon_reach_is_zero_without_a_compound_or_stretching():
    """No Compound, or a Compound with no STRETCHING: no weapon Reach."""
    from kirby_cost.builder import CompoundPurchase, Kind, Pick, Purchase

    blades = CompoundPurchase(Kind.EQUIPMENT, "Twin", (
        Purchase(Kind.EQUIPMENT, "HKA", 1, "Left", None, (), (Pick("FOCUS", 0, "OAF"),), "PD"),
        Purchase(Kind.EQUIPMENT, "HKA", 1, "Right", None, (), (Pick("FOCUS", 0, "OAF"),), "PD"),
    ))
    man = _man("spear", "a", gear=[blades])
    (compound,) = man.hero.equipment
    assert [weapon_reach_m(p) for p in compound.powers] == [0.0, 0.0]
    assert weapon_reach_m(compound) == 0.0
    assert {a.reach_m for a in man.attacks} == {1.0}


def test_fist_still_one_metre_beside_the_spear():
    """Stretching inside the Compound is the weapon's (RULING, controller,
    2026-12-03; 6E1 p.284): his own Reach and his bare hands stay 1m."""
    man = _man("spear", "a", gear=[_pole("Pole", 2, dice=1)])
    assert man.combat_stats().reach_m == 1.0
    assert man.str_strike_view().reach_m == 1.0
    assert attack_reach_m(man, man.str_strike_view()) == 1.0
    assert attack_reach_m(man, _named(man, "Pole")) == 3.0


class _Stats:
    """`combat_stats()` as `attack_reach_m` reads it: his own Reach."""

    def __init__(self, reach_m: float):
        self.reach_m = reach_m


class _ReachNow:
    """A man whose own Reach (6E2 p.54) is whatever it is this Phase."""

    def __init__(self, reach_m: float):
        self.reach_m = reach_m

    def combat_stats(self):
        return _Stats(self.reach_m)


def test_weapon_reach_follows_his_own_reach_mid_fight():
    """RULING R22 (controller, 2026-12-04), on 6E2 p.54 and p.201: an
    attack reaches his own Reach NOW plus its weapon's. When his own Reach
    grows mid-fight (more Stretching), the pole reaches that much further;
    the view recorded at the start does not pin it."""
    pole = _named(_man("spear", "a", gear=[_pole("Pole", 2, dice=1)]), "Pole")
    man = _ReachNow(1.0)
    assert attack_reach_m(man, pole) == 3.0
    man.reach_m = 2.0
    assert attack_reach_m(man, pole) == 4.0
    man.reach_m = 1.0
    assert attack_reach_m(man, pole) == 3.0


def test_view_carries_the_weapons_own_metres():
    """`AttackPower.weapon_reach_m` is the weapon's own Reach (6E2 p.201),
    0.0 for a fist and for a ranged attack (RULING R22)."""
    man = _man("spear", "a", gear=[_pole("Pole", 2, dice=1)], guns=[_gun("Gun")])
    assert _named(man, "Pole").weapon_reach_m == 2.0
    assert _named(man, "Gun").weapon_reach_m == 0.0
    assert man.str_strike_view().weapon_reach_m == 0.0


def test_a_ranged_attack_has_no_reach():
    """Reach is the Hand-To-Hand boundary (6E2 p.54); a ranged attack is
    governed by its range (6E2 p.34), so asking its Reach is refused by
    name rather than answered with his own (RULING R22)."""
    man = _man("shooter", "a", guns=[_gun("Gun")])
    gun = _named(man, "Gun")
    assert gun.is_ranged
    with pytest.raises(RangedAttackHasNoReach, match="Gun"):
        attack_reach_m(man, gun)


def test_a_view_built_without_the_build_is_refused():
    """A melee attack's Reach needs his build (6E2 p.54): one built without
    it raises instead of carrying a silent 0.0 (RULING R22)."""
    from kirby_combat.hero_view import MeleeViewNeedsTheBuild, _build_attack_power

    man = _man("spear", "a", gear=[_pole("Pole", 2, dice=1)])
    (compound,) = man.hero.equipment
    (attack_part,) = [p for p in compound.powers if p.xmlid == "HKA"]
    with pytest.raises(MeleeViewNeedsTheBuild, match="Pole"):
        _build_attack_power(attack_part, str_for_augmentation=10, hero=None)


def test_a_rebuilt_combatant_keeps_the_weapons_metres():
    """The snapshot round-trips `weapon_reach_m` (RULING R22)."""
    from kirby_combat.serialization.from_dict import from_dict
    from kirby_combat.serialization.to_dict import to_dict

    pole = _named(_man("spear", "a", gear=[_pole("Pole", 2, dice=1)]), "Pole")
    data = to_dict(pole)
    assert data["weapon_reach_m"] == 2.0
    assert from_dict(data) == pole
    del data["weapon_reach_m"]
    from kirby_combat.serialization.from_dict import FightPredates043
    with pytest.raises(FightPredates043, match="weapon_reach_m"):
        from_dict(data)


# ---------------------------------------------------------------------------
# The offer
# ---------------------------------------------------------------------------

def _direct_attacks(session, who):
    return {a._attack_view.name for a in _situation_for(session, who).menu
            if a.kind == "attack" and a.target_id == "foe"}


def _str_strikes(session, who):
    return [a for a in _situation_for(session, who).menu
            if a.kind == "strike" and a.target_id == "foe"]


def test_spear_offered_at_three_not_four():
    """An HTH attack is offered where THAT attack reaches (6E2 p.54, p.201):
    the pole at 3m, not at 4m; his fist not at 3m. Any fight (RULING,
    controller, 2026-12-03): a POINTS fight is the case here."""
    def session_at(gap):
        return _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                      _man("spear", "a", gear=[_pole("Pole", 2, dice=1)]),
                      _man("foe", "b"), scene=_scene(gap))

    at_three = session_at(3.0)
    assert _direct_attacks(at_three, "spear") == {"Pole"}
    assert _str_strikes(at_three, "spear") == []
    assert _direct_attacks(session_at(4.0), "spear") == set()
    # A step closer and his hands reach too.
    assert _str_strikes(session_at(1.0), "spear")


def _offered(session, who, kind):
    return {a._attack_view.name for a in _situation_for(session, who).menu
            if a.kind == kind and a.target_id == "foe"}


@pytest.mark.parametrize("kind", ["push", "spread"])
def test_push_and_spread_offered_at_the_weapons_reach(kind):
    """A Push (6E2 p.133) and a Spread (6E2 p.50) of a melee attack are
    offered where THAT attack reaches (6E2 p.54 plus its weapon's, p.201):
    the pole's at 3m, not at 4m. A 3d6 pole, so a Spread has dice to give."""
    def session_at(gap):
        return _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                      _man("spear", "a", gear=[_pole("Pole", 2, dice=3)]),
                      _man("foe", "b"), scene=_scene(gap))

    assert "Pole" in _offered(session_at(3.0), "spear", kind)
    assert "Pole" not in _offered(session_at(4.0), "spear", kind)


def test_a_wall_is_struck_at_the_weapons_reach():
    """A melee attack on a construct needs it inside THAT attack's reach
    (6E2 p.54, p.201): the pole strikes a wall 3m off, not one 4m off."""
    from kirby_combat.enumeration import enumerate_actions
    from kirby_combat.scene import Construct

    man = _man("spear", "a", gear=[_pole("Pole", 2, dice=3)])
    foe = _man("foe", "b")

    def wall_struck(gap):
        wall = Construct(
            obj_id="w1", kind="wall", blocks_los=True, def_value=2, body=8,
            segment=(Position(10.0 + gap, 0.0, 0.0),
                     Position(10.0 + gap, 20.0, 0.0)))
        scene = _scene(10.0)
        menu = enumerate_actions(man, [foe], has_scene=True, constructs=[wall],
                                 scene=scene, distances={"foe": 10.0}, sight=Sight.unobstructed())
        return [a._attack_view.name for a in menu if a.kind == "attack_construct"]

    assert wall_struck(3.0) == ["Pole"]
    assert wall_struck(4.0) == []


def test_the_wall_gate_asks_the_attack_whether_it_is_ranged():
    """The wall gate and `attack_reach_m` read one field, `is_ranged`
    (6E2 p.34 a range, 6E2 p.54 a Reach): a ranged attack whose view has no
    range figure is not taken for a melee one and asked its Reach (which
    raises); it is offered at the wall, ranged attacks being gated by line
    of sight, not distance."""
    from kirby_combat.enumeration import enumerate_actions
    from kirby_combat.scene import Construct

    gun = replace(_named(_man("shooter", "a", guns=[_gun("Gun")]), "Gun"),
                  range_m=None, damage_dice=6)
    assert gun.is_ranged
    man = _man("spear", "a")
    foe = _man("foe", "b")
    wall = Construct(
        obj_id="w1", kind="wall", blocks_los=True, def_value=2, body=8,
        segment=(Position(30.0, 0.0, 0.0), Position(30.0, 20.0, 0.0)))
    menu = enumerate_actions(man, [foe], has_scene=True, constructs=[wall],
                             scene=_scene(10.0), distances={"foe": 10.0},
                             extra_attacks=[gun], sight=Sight.unobstructed())
    assert "w1" in {a.target_id for a in menu if a.kind == "attack_construct"}


def test_close_and_strike_closes_each_attack_to_its_own_reach():
    """The move-and-strike lands each attack at its own Reach: the pole
    stops 3m short of him, the fist 1m (6E2 p.54, p.201)."""
    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                     _man("spear", "a", gear=[_pole("Pole", 2, dice=1)]),
                     _man("foe", "b"), scene=_scene(6.0))
    landings = {}
    for a in _situation_for(session, "spear").menu:
        if a.kind == "move_strike" and a.target_id == "foe" and a.mode == "running":
            landings[a._attack_view.name] = round(16.0 - a.reposition_dest[0], 6)
    assert landings["Pole"] == 3.0
    (fist,) = [n for n in landings if n != "Pole"]
    assert landings[fist] == 1.0


def test_threat_picture_sees_the_spear_reach():
    """`can_reach_me` reads the weapon's Reach (6E2 p.201): a man with a
    pole 3m off can reach me; with bare hands he cannot."""
    from kirby_combat.threat_picture import _can_reach

    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                     _man("spear", "a", gear=[_pole("Pole", 2, dice=1)]),
                     _man("foe", "b"), scene=_scene(3.0))
    spear = session.combatants["spear"]
    from kirby_combat.brief_detail import Sighting

    seen = Sighting(enemy_id="foe", physical=True, mental=True, through_lock=False)
    assert _can_reach(session, spear, _named(spear, "Pole"), "foe", {},
                      his_sighting=seen) is True
    assert _can_reach(session, spear, None, "foe", {}, his_sighting=seen) is False


# ---------------------------------------------------------------------------
# In another man's hand (Review Focus 1)
# ---------------------------------------------------------------------------

GROUPS = {"Pole": "POLEARMS"}


def test_picked_up_spear_reaches_for_the_holder():
    """A money pole in another man's hand reaches 3m for him (6E2 p.198,
    p.201): the Reach is the weapon's, the 1m base his own (6E2 p.54)."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", gear=[_pole("Pole", 2, dice=1)]),
                     _man("hold", "b"), groups=GROUPS)
    pole = next(w for w in W.accessible_foci(session.combatants["own"])
                if w.name == "Pole")
    after = W.move_weapon(session, pole, by_id="hold", cause=W.TAKEN,
                          holder_id="hold", position=None)
    holder = after.combatants["hold"]
    held = _named(holder, "Pole")
    assert str(held.source_id).startswith("own/")
    assert held.reach_m == 3.0
    assert attack_reach_m(holder, held) == 3.0
    assert holder.combat_stats().reach_m == 1.0
    replayed = parity.rebuilt(after).combatants["hold"]
    assert _named(replayed, "Pole").reach_m == 3.0
    assert parity.divergence(after) == []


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


def test_offered_resolved_folded_and_replayed():
    """`run_phase` offers the pole at 3m, resolves the blow there (the
    resolver's reach gate is the same `within_reach`), folds the damage onto
    him, and a replay from the log agrees."""
    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                     _man("spear", "a", gear=[_pole("Pole", 2, dice=1)]),
                     _man("foe", "b"), scene=_scene(3.0))
    chooser = _Script("spear", lambda a: (
        a.kind == "attack" and a.target_id == "foe"
        and a._attack_view.name == "Pole"))
    encounter = Encounter(id="e", turn=session.timeline.turn,
                          segment=session.timeline.segment, sessions=[session])
    for _ in range(12):
        if chooser.played:
            break
        encounter = run_guarded_phase(encounter, chooser, roller=_AlwaysLow(seed=1),
                                      on_unresolvable="raise",
                                      guards=OUT_OF_REACH, campaign=None).encounter
    assert chooser.played, "the pole was never offered at 3m"
    after = encounter.sessions[0]
    declared = {e.id for e in after.event_log
                if e.kind == "ActionDeclared" and e.combatant_id == "spear"}
    rows = [e.result_payload for e in after.event_log
            if e.kind == "ActionResolved" and e.declaration_event_id in declared]
    assert rows and rows[-1]["target_id"] == "foe"
    assert rows[-1]["hit"] is True
    foe = after.combatants["foe"]
    assert foe.current_stun < foe.max_stun
    assert parity.divergence(after) == []


# ---------------------------------------------------------------------------
# The corpus
# ---------------------------------------------------------------------------

def test_corpus_compounds_with_stretching_counted():
    """How many corpus characters' attacks gain Reach from a Compound's
    STRETCHING (6E1 p.284, p.119). Counted twice, from the build and from
    the view, and the two must agree. Skips without KIRBY_COMBAT_BUILDS."""
    from kirby_combat.hero_view import _ATTACK_XMLIDS
    from kirby_combat.parts import parts_of
    from tests.corpus import AUTHORED, require_authored

    def armed_with_reach(items) -> bool:
        for p in items or []:
            kids = parts_of(p)
            if (p.xmlid or "").upper() == "COMPOUNDPOWER":
                xs = {(k.xmlid or "").upper() for k in kids}
                if "STRETCHING" in xs and xs & _ATTACK_XMLIDS:
                    return True
            if armed_with_reach(kids):
                return True
        return False

    by_build, by_view = set(), set()
    for name in AUTHORED:
        hero = require_authored(name)
        if (armed_with_reach(hero.powers)
                or armed_with_reach(getattr(hero, "equipment", None))):
            by_build.add(name)
        man = HeroCombatant.from_build(hero, id=name)
        own = man.combat_stats().reach_m
        if any(not a.is_ranged and a.reach_m > own for a in man.attacks):
            by_view.add(name)
    print(f"\ncorpus characters gaining weapon Reach: {len(by_view)} "
          f"of {len(AUTHORED)} ({sorted(by_view)})")
    assert by_view <= by_build


# ---------------------------------------------------------------------------
# A maneuver made with the weapon (6E2 p.92, p.99) reaches as the weapon does
# ---------------------------------------------------------------------------

def _martial_strike():
    """A +2 DC Martial Strike HD marks "used with a weapon" (6E2 p.92,
    p.99), stated as `tests/loop/test_maneuvers_with_weapons.py` states it."""
    return {
        "id": "mv-strike", "xmlid": "MANEUVER", "base_cost": 4.0,
        "alias": "Martial Strike", "maneuver": True, "category": "Hand To Hand",
        "display": "Martial Strike", "ocv": "+0", "dcv": "+2", "dc": 2,
        "phase": "1/2", "effect": "[NORMALDC] Strike", "add_str": True,
        "maneuver_active_cost": 0, "damage_type": 0, "max_str": 0,
        "str_multiplier": 1, "use_weapon": True,
    }


def _artist(id_, side, *, gear=()):
    """`_man` who also knows a Martial Strike and has a Weapon Element
    (6E2 p.92), so he can make it barehanded or with his weapon."""
    from kirby_cost.builder import Template, apply, buy_compound, new_build
    from kirby_cost.io.build_json import build_from_json
    from kirby_cost.template.hdt_provider import HDTTemplateProvider

    provider = HDTTemplateProvider()
    template = provider.for_template(Template.HEROIC.value)
    doc = new_build(Template.HEROIC, template_provider=provider, name=id_,
                    base_points=175, disad_points=0, experience=0)
    for compound in gear:
        doc = apply(doc, buy_compound(doc, compound, template=template))
    doc["martial_arts"] = [_martial_strike(),
                           {"id": "we", "xmlid": "WEAPON_ELEMENT", "base_cost": 1.0}]
    hero = build_from_json(doc)
    return replace(HeroCombatant.from_build(hero, id=id_), side=Side.named(side))


def _strike_forms(session, who):
    """The weapons a Martial Strike vs foe is offered with (None: barehanded)."""
    return {(a._wielded.name if a._wielded is not None else None)
            for a in _situation_for(session, who).menu
            if a.kind == "maneuver" and a.power_name == "Martial Strike"
            and a.target_id == "foe"}


def test_pole_maneuver_offered_at_three_not_four():
    """A maneuver made with the pole (6E2 p.99) is offered where the pole
    reaches (6E2 p.54 plus its +2m, 6E2 p.201; 6E1 p.284): at 3m, not at
    4m. Barehanded, the same maneuver needs him within his own 1m."""
    def session_at(gap):
        return _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                      _artist("spear", "a", gear=[_pole("Pole", 2, dice=1)]),
                      _man("foe", "b"), scene=_scene(gap))

    assert _strike_forms(session_at(3.0), "spear") == {"Pole"}
    assert _strike_forms(session_at(4.0), "spear") == set()
    assert _strike_forms(session_at(1.0), "spear") == {None, "Pole"}


def test_a_barehanded_maneuver_is_unchanged():
    """POINTS fight, no weapon: the maneuver is offered at his own Reach
    (6E2 p.54), 1m, as before, and not at 2m."""
    def session_at(gap):
        return _fight(POINTS_LAST_SIDE_STANDING_AUTO, _artist("spear", "a"),
                      _man("foe", "b"), scene=_scene(gap))

    assert _strike_forms(session_at(1.0), "spear") == {None}
    assert _strike_forms(session_at(2.0), "spear") == set()


def test_offer_and_resolution_share_one_maneuver_reach():
    """The reach the offer gates a weapon maneuver at is the reach of the
    power its resolution rolls (`maneuver_effects.weapon_maneuver_power`):
    both are `actions.reach.maneuver_reach_m`, built on `attack_reach_m`."""
    from kirby_combat.actions.maneuver_effects import (
        decode_maneuver,
        weapon_maneuver_power,
    )
    from kirby_combat.actions.reach import maneuver_reach_m

    man = _artist("spear", "a", gear=[_pole("Pole", 2, dice=1)])
    pole = _named(man, "Pole")
    (mv,) = [m for m in man.maneuver_view() if m.name == "Martial Strike"]
    power = weapon_maneuver_power(pole, mv, decode_maneuver(mv), velocity_mps=0.0,
                                  doubling=Doubling.STRENGTH)
    assert maneuver_reach_m(man, pole) == 3.0
    assert attack_reach_m(man, power) == maneuver_reach_m(man, pole)
    assert maneuver_reach_m(man, None) == 1.0


def test_pole_maneuver_offered_resolved_folded_and_replayed():
    """`run_phase` offers the Martial Strike with the pole at 3m, resolves
    the blow there, folds it onto him, and a replay agrees."""
    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                     _artist("spear", "a", gear=[_pole("Pole", 2, dice=1)]),
                     _man("foe", "b"), scene=_scene(3.0))
    chooser = _Script("spear", lambda a: (
        a.kind == "maneuver" and a.target_id == "foe"
        and a._wielded is not None and a._wielded.name == "Pole"))
    encounter = Encounter(id="e", turn=session.timeline.turn,
                          segment=session.timeline.segment, sessions=[session])
    for _ in range(12):
        if chooser.played:
            break
        encounter = run_guarded_phase(encounter, chooser, roller=_AlwaysLow(seed=1),
                                      on_unresolvable="raise",
                                      guards=OUT_OF_REACH, campaign=None).encounter
    assert chooser.played, "the pole maneuver was never offered at 3m"
    after = encounter.sessions[0]
    declared = {e.id for e in after.event_log
                if e.kind == "ActionDeclared" and e.combatant_id == "spear"}
    rows = [e.result_payload for e in after.event_log
            if e.kind == "ActionResolved" and e.declaration_event_id in declared]
    assert rows and rows[-1]["target_id"] == "foe"
    assert rows[-1]["hit"] is True
    assert rows[-1]["wielded_name"] == "Pole"
    foe = after.combatants["foe"]
    assert foe.current_stun < foe.max_stun
    assert parity.divergence(after) == []


def _flying_tackle():
    """A hand-built FMove maneuver (a Full Move ending in the blow, 6E2 p.70,
    p.99) that stops where it hits, marked usable with a weapon (6E2 p.92),
    in the build-doc shape `_martial_strike` uses."""
    return {
        "id": "mv-tackle", "xmlid": "MANEUVER", "base_cost": 4.0,
        "alias": "Flying Tackle", "maneuver": True, "category": "Hand To Hand",
        "display": "Flying Tackle", "ocv": "+0", "dcv": "-1", "dc": 0,
        "phase": "1/2", "effect": "[NORMALDC] +v/10 Strike; You Fall, Target Falls; FMove",
        "add_str": True, "maneuver_active_cost": 0, "damage_type": 0,
        "max_str": 0, "str_multiplier": 1, "use_weapon": True,
    }


def _charger(id_, side, *, gear):
    """`_artist` whose one maneuver is the Flying Tackle above."""
    from kirby_cost.builder import Template, apply, buy_compound, new_build
    from kirby_cost.io.build_json import build_from_json
    from kirby_cost.template.hdt_provider import HDTTemplateProvider

    provider = HDTTemplateProvider()
    template = provider.for_template(Template.HEROIC.value)
    doc = new_build(Template.HEROIC, template_provider=provider, name=id_,
                    base_points=175, disad_points=0, experience=0)
    for compound in gear:
        doc = apply(doc, buy_compound(doc, compound, template=template))
    doc["martial_arts"] = [_flying_tackle(),
                           {"id": "we", "xmlid": "WEAPON_ELEMENT", "base_cost": 1.0}]
    hero = build_from_json(doc)
    return replace(HeroCombatant.from_build(hero, id=id_), side=Side.named(side))


def test_pole_fmove_charge_stops_where_the_pole_reaches():
    """An FMove made with the pole is offered at the pole's reach and its
    charge ends there: 3m from him (6E2 p.54 plus the Long pole's +2m, 6E2
    p.201; 6E1 p.284), not 1m as barehanded. 8m apart, so the charge runs 5m
    with the pole; the tackle stops where it hits (6E2 p.71)."""
    from kirby_world.occupancy import position_of

    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                     _charger("spear", "a", gear=[_pole("Pole", 2, dice=1)]),
                     _man("foe", "b"), scene=_scene(8.0))
    forms = {(a._wielded.name if a._wielded is not None else None)
             for a in _situation_for(session, "spear").menu
             if a.kind == "maneuver" and a.power_name == "Flying Tackle"
             and a.target_id == "foe"}
    assert forms == {None, "Pole"}
    chooser = _Script("spear", lambda a: (
        a.kind == "maneuver" and a.power_name == "Flying Tackle"
        and a.target_id == "foe" and a._wielded is not None
        and a._wielded.name == "Pole"))
    encounter = Encounter(id="e", turn=session.timeline.turn,
                          segment=session.timeline.segment, sessions=[session])
    for _ in range(12):
        if chooser.played:
            break
        encounter = run_guarded_phase(encounter, chooser, roller=_AlwaysLow(seed=1),
                                      on_unresolvable="raise",
                                      guards=OUT_OF_REACH, campaign=None).encounter
    assert chooser.played
    after = encounter.sessions[0]
    rows = [e.result_payload for e in after.event_log
            if e.kind == "ActionResolved"
            and (e.result_payload or {}).get("wielded_name") == "Pole"]
    assert rows and rows[-1]["hit"] is True
    here = position_of(after.scene, "spear")
    there = position_of(after.scene, "foe")
    assert abs(there.x - here.x) == pytest.approx(3.0)
    assert parity.divergence(after) == []
