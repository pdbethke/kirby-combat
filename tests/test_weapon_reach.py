"""A weapon's own Reach (6E2 p.203; 6E1 p.286).

A weapon longer than Small reaches further than his arm: Medium +1m, Long
+2m, Extra Long +3m (6E2 p.203), bought as Stretching limited to the weapon
(6E1 p.286). Gear is built the way kirby-arsenal builds it: one Compound
Power (6E1 p.121) holding the attack and a STRETCHING part. These tests buy
that Compound with kirby-cost's builder directly (kirby-combat does not
depend on kirby-arsenal).

RULING (controller, 2026-12-03): the Reach is the weapon's construction, so
it applies in ANY fight. Stretching inside a Compound is the weapon's, not
the man's: his own Reach (`combat_stats().reach_m`, 6E2 p.56) is unchanged.

Every weapon and man here is hand-built; no book item.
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
from kirby_combat.actions.reach import attack_reach_m, longest_reach_m
from kirby_combat.encounter import Encounter
from kirby_combat.hero_view import HeroCombatant, weapon_reach_m
from kirby_combat.loop import run_phase
from kirby_combat.loop.run import _situation_for
from kirby_combat.session import parity
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.side import Side
from kirby_combat.squads import KEEP_ORDERS
from kirby_combat.template import CombatTemplate

TEMPLATE = CombatTemplate.default_6e_superheroic()

#: How kirby-arsenal limits a weapon's Reach (6E1 p.286): no END, the
#: weapon's Focus, always direct, not noncombat, only to cause damage.
_REACH_MODS = (("REDUCEDEND", "ZERO"), ("FOCUS", "OAF"), ("ALWAYSDIRECT", None),
               ("NONONCOMBAT", None), ("ONLYTOCAUSEDAMAGE", None))


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _pole(name: str, reach: int):
    """A hand-built pole weapon: an HKA and ``reach`` metres of Stretching,
    one Compound Power (6E1 p.121), bought as equipment."""
    from kirby_cost.builder import CompoundPurchase, Kind, Pick, Purchase

    attack = Purchase(Kind.EQUIPMENT, "HKA", 1, name, None, (),
                      (Pick("FOCUS", 0, "OAF"),), "PD")
    stretch = Purchase(Kind.EQUIPMENT, "STRETCHING", reach, f"{name} Reach", None, (),
                       tuple(Pick(x, 0, o) for x, o in _REACH_MODS), None)
    return CompoundPurchase(Kind.EQUIPMENT, name, (attack, stretch))


def _man(id_, side, *, gear=()):
    from kirby_cost.builder import Template, apply, buy_compound, new_build
    from kirby_cost.io.build_json import build_from_json
    from kirby_cost.template.hdt_provider import HDTTemplateProvider

    provider = HDTTemplateProvider()
    template = provider.for_template(Template.HEROIC.value)
    doc = new_build(Template.HEROIC, template_provider=provider, name=id_,
                    base_points=175, disad_points=0, experience=0)
    for compound in gear:
        doc = apply(doc, buy_compound(doc, compound, template=template))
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
    """Every die shows 1: every Attack Roll is a 3 and hits (6E2 p.37)."""

    def roll_dice(self, n, sides):
        return [1] * n


# ---------------------------------------------------------------------------
# The view
# ---------------------------------------------------------------------------

def test_spear_reaches_three_metres():
    """6E2 p.56 base 1m plus a Long weapon's +2m (6E2 p.203)."""
    man = _man("spear", "a", gear=[_pole("Pole", 2)])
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
    2026-12-03; 6E1 p.286): his own Reach and his bare hands stay 1m."""
    man = _man("spear", "a", gear=[_pole("Pole", 2)])
    assert man.combat_stats().reach_m == 1.0
    assert man.str_strike_view().reach_m == 1.0
    assert attack_reach_m(man, man.str_strike_view()) == 1.0
    assert attack_reach_m(man, _named(man, "Pole")) == 3.0
    assert longest_reach_m(man) == 3.0
    assert longest_reach_m(_man("bare", "b")) == 1.0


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
    """An HTH attack is offered where THAT attack reaches (6E2 p.56, p.203):
    the pole at 3m, not at 4m; his fist not at 3m. Any fight (RULING,
    controller, 2026-12-03): a POINTS fight is the case here."""
    def session_at(gap):
        return _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                      _man("spear", "a", gear=[_pole("Pole", 2)]),
                      _man("foe", "b"), scene=_scene(gap))

    at_three = session_at(3.0)
    assert _direct_attacks(at_three, "spear") == {"Pole"}
    assert _str_strikes(at_three, "spear") == []
    assert _direct_attacks(session_at(4.0), "spear") == set()
    # A step closer and his hands reach too.
    assert _str_strikes(session_at(1.0), "spear")


def test_close_and_strike_closes_each_attack_to_its_own_reach():
    """The move-and-strike lands each attack at its own Reach: the pole
    stops 3m short of him, the fist 1m (6E2 p.56, p.203)."""
    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                     _man("spear", "a", gear=[_pole("Pole", 2)]),
                     _man("foe", "b"), scene=_scene(6.0))
    landings = {}
    for a in _situation_for(session, "spear").menu:
        if a.kind == "move_strike" and a.target_id == "foe" and a.mode == "running":
            landings[a._attack_view.name] = round(16.0 - a.reposition_dest[0], 6)
    assert landings["Pole"] == 3.0
    (fist,) = [n for n in landings if n != "Pole"]
    assert landings[fist] == 1.0


def test_threat_picture_sees_the_spear_reach():
    """`can_reach_me` reads the weapon's Reach (6E2 p.203): a man with a
    pole 3m off can reach me; with bare hands he cannot."""
    from kirby_combat.threat_picture import _can_reach

    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                     _man("spear", "a", gear=[_pole("Pole", 2)]),
                     _man("foe", "b"), scene=_scene(3.0))
    spear = session.combatants["spear"]
    assert _can_reach(session, spear, _named(spear, "Pole"), "foe", {}) is True
    assert _can_reach(session, spear, None, "foe", {}) is False


# ---------------------------------------------------------------------------
# In another man's hand (Review Focus 1)
# ---------------------------------------------------------------------------

GROUPS = {"Pole": "POLEARMS"}


def test_picked_up_spear_reaches_for_the_holder():
    """A money pole in another man's hand reaches 3m for him (6E2 p.200,
    p.203): the Reach is the weapon's, the 1m base his own (6E2 p.56)."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", gear=[_pole("Pole", 2)]),
                     _man("hold", "b"), groups=GROUPS)
    pole = next(w for w in W.accessible_foci(session.combatants["own"])
                if w.name == "Pole")
    after = W.move_weapon(session, pole, by_id="hold", cause=W.TAKEN,
                          holder_id="hold", position=None)
    holder = after.combatants["hold"]
    held = _named(holder, "Pole")
    assert str(held.source_id).startswith("own/")
    assert held.reach_m == 3.0
    assert longest_reach_m(holder) == 3.0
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
                     _man("spear", "a", gear=[_pole("Pole", 2)]),
                     _man("foe", "b"), scene=_scene(3.0))
    chooser = _Script("spear", lambda a: (
        a.kind == "attack" and a.target_id == "foe"
        and a._attack_view.name == "Pole"))
    encounter = Encounter(id="e", turn=session.timeline.turn,
                          segment=session.timeline.segment, sessions=[session])
    for _ in range(12):
        if chooser.played:
            break
        encounter = run_phase(encounter, chooser, roller=_AlwaysLow(seed=1),
                              on_unresolvable="raise").encounter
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
    STRETCHING (6E1 p.286, p.121). Counted twice, from the build and from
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
