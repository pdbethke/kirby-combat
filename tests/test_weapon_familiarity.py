"""Weapon Familiarity in a money fight: groups are stated, and a man with no
familiarity is -3 OCV with the weapon (6E2 p.198; the groups, 6E1 p.94).

Rulings (Peter, 2026-12-02):
  1. Each money weapon's WF group is STATED at the start of the fight, per
     fighter, as HD's WF adder XMLID (HANDGUNS, RIFLES, BLADES...). A MONEY
     fight with a money weapon whose group was never stated refuses to step.
  2. WF applies to everyone firing a money weapon, its owner included.

Nothing changes in a POINTS fight. Every character is builder-built on the
Heroic template; a Weapon Familiarity is bought through kirby-cost's builder.
"""
from __future__ import annotations

from dataclasses import replace

import pytest
from fixtures.familiarity import wf_group, wf_kind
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
from kirby_combat.actions.recording import _fold_session_cvs
from kirby_combat.encounter import Encounter
from kirby_combat.hero_view import HeroCombatant
from kirby_combat.loop import run_guarded_phase
from kirby_combat.models import AttackInput, DiceValues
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

PISTOL = {"id": "770401", "xmlid": "RKA", "name": "Pistol", "levels": 1,
          "modifiers": [OAF]}
RIFLE = {"id": "770402", "xmlid": "RKA", "name": "Rifle", "levels": 2,
         "modifiers": [OAF]}
CLUB = {"id": "770403", "xmlid": "HKA", "name": "Club", "levels": 1,
        "modifiers": [OAF]}


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _man(id_, side, *, skills=(), powers=(), equipment=()):
    from kirby_cost.io.build_json import build_from_json

    hero = build_from_json({
        "name": id_, "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0,
        "characteristics": [{"xmlid": "STR", "levels": 0}] + _CHARS,
        "powers": list(powers), "skills": list(skills), "perks": [],
        "talents": [], "martial_arts": [], "disadvantages": [],
        "equipment": list(equipment),
    })
    return replace(HeroCombatant.from_build(hero, id=id_), side=Side.named(side))


def _scene(*ids):
    return Scene(
        id="room", name="Room", bounds=SceneBounds(0, 0, 0, 40, 40, 10),
        surfaces=[], walls=[], hazards=[], ambient=AmbientConditions(),
        combatant_positions={c: Position(10.0 + 4 * i, 10.0, 0.0)
                             for i, c in enumerate(ids)},
    )


def _fight(terms, *combatants, groups=None):
    """A started fight under ``terms``, with ``groups`` (id -> {weapon name:
    wf}) stated for each fighter named in it."""
    from kirby_combat.weapon_groups import WeaponGroup, state_weapon_groups

    session = terms_stated(CombatSession.create(
        id="s", combatants=list(combatants),
        scene=_scene(*(c.id for c in combatants)), template=TEMPLATE,
        dice_roller=RandomRoller(seed=1)).start(), terms)
    for cid, named in (groups or {}).items():
        foci = {w.name: w.source_id
                for w in W.money_attack_sources(session.combatants[cid])}
        session = state_weapon_groups(
            session, cid, tuple(WeaponGroup(foci[n], wf) for n, wf in named.items()))
    return session


def _attack(session, who, source_id):
    return next(a for a in session.combatants[who].attacks
                if str(a.source_id) == source_id)


def _delta(session, who, source_id):
    from kirby_combat.money_gear import familiarity_ocv_delta
    return familiarity_ocv_delta(session, who, _attack(session, who, source_id))


def _weapon(session, owner_id, name):
    return next(w for w in W.accessible_foci(session.combatants[owner_id])
                if w.name == name)


# ---------------------------------------------------------------------------
# -3 OCV without familiarity (6E2 p.198)
# ---------------------------------------------------------------------------

def test_no_wf_is_minus_three():
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[PISTOL]), _man("o", "b"),
                     groups={"m": {"Pistol": "HANDGUNS"}})
    assert _delta(session, "m", "770401") == -3


def test_a_group_covers_its_kinds():
    """6E1 p.94: WF Small Arms covers a HANDGUNS pistol."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", skills=wf_group("SMALLARMS"), equipment=[PISTOL]),
                     _man("o", "b"), groups={"m": {"Pistol": "HANDGUNS"}})
    assert _delta(session, "m", "770401") == 0


def test_a_free_kind_needs_no_familiarity():
    """6E1 p.94: Clubs are free to every character."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[CLUB]), _man("o", "b"),
                     groups={"m": {"Club": "CLUBS"}})
    assert _delta(session, "m", "770403") == 0


def test_a_held_rifle_reads_the_holders_familiarity():
    """Ruling 2: the holder's familiarity, against the group the OWNER stated.
    WF Handguns does not cover a RIFLES rifle; the owner's WF Rifles does."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("own", "a", skills=wf_kind("SMALLARMS", "RIFLES"),
                          equipment=[RIFLE]),
                     _man("hold", "b", skills=wf_kind("SMALLARMS", "HANDGUNS")),
                     groups={"own": {"Rifle": "RIFLES"}})
    assert _delta(session, "own", "770402") == 0
    after = W.move_weapon(session, _weapon(session, "own", "Rifle"), by_id="hold",
                          cause=W.TAKEN, holder_id="hold", position=None)
    assert _delta(after, "hold", "own/770402") == -3


def test_the_owner_is_checked_too():
    """Ruling 2: owning the gun is no familiarity with it."""
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", skills=wf_kind("SMALLARMS", "HANDGUNS"),
                          equipment=[RIFLE]),
                     _man("o", "b"), groups={"m": {"Rifle": "RIFLES"}})
    assert _delta(session, "m", "770402") == -3


def test_a_points_focus_in_powers_is_not_checked():
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", powers=[PISTOL]), _man("o", "b"))
    assert _delta(session, "m", "770401") == 0


def test_the_door_folds_it():
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[PISTOL]), _man("o", "b"),
                     groups={"m": {"Pistol": "HANDGUNS"}})
    power = _attack(session, "m", "770401")

    def fold(p):
        attack = AttackInput(attacker=session.combatants["m"],
                             target=session.combatants["o"], power=p,
                             distance_m=2, aim=None, dice=DiceValues(), shots_fired=1)
        return _fold_session_cvs(session, attack).ocv_modifier

    assert fold(power) - fold(replace(power, source_id=None)) == -3


def test_an_area_weapon_rolls_against_its_point_with_it():
    from kirby_combat.actions.area_attack import _aim

    bomb = {"id": "770420", "xmlid": "RKA", "name": "Bomb", "levels": 1,
            "modifiers": [OAF, {"xmlid": "AOE", "option_id": "RADIUS", "levels": 2}]}

    def aimed_ocv(terms, groups):
        session = _fight(terms, _man("m", "a", equipment=[bomb]), _man("o", "b"),
                         groups=groups)
        power = _attack(session, "m", "770420")
        attack = AttackInput(attacker=session.combatants["m"],
                             target=session.combatants["o"], power=power,
                             distance_m=4, aim=None, dice=DiceValues(), shots_fired=1)
        return _aim(session, attack, None).roll_input.ocv_modifier

    assert aimed_ocv(MONEY_LAST_SIDE_STANDING_AUTO, {"m": {"Bomb": "THROWNGRENADES"}}) \
        - aimed_ocv(POINTS_LAST_SIDE_STANDING_AUTO, None) == -3


# ---------------------------------------------------------------------------
# A POINTS fight is unchanged
# ---------------------------------------------------------------------------

def test_points_fight_is_zero_and_needs_no_groups():
    from kirby_combat.weapon_groups import check_weapon_groups

    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[PISTOL]), _man("o", "b"))
    assert _delta(session, "m", "770401") == 0
    check_weapon_groups(session)          # a no-op


def test_points_fight_refuses_the_statement():
    from kirby_combat.weapon_groups import WeaponGroupWrong

    with pytest.raises(WeaponGroupWrong, match="POINTS|points"):
        _fight(POINTS_LAST_SIDE_STANDING_AUTO,
               _man("m", "a", equipment=[PISTOL]), _man("o", "b"),
               groups={"m": {"Pistol": "HANDGUNS"}})


# ---------------------------------------------------------------------------
# What a statement may say
# ---------------------------------------------------------------------------

def test_a_second_statement_is_refused():
    from kirby_combat.weapon_groups import (
        WeaponGroup,
        WeaponGroupWrong,
        state_weapon_groups,
    )

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[PISTOL]), _man("o", "b"),
                     groups={"m": {"Pistol": "HANDGUNS"}})
    with pytest.raises(WeaponGroupWrong, match="already"):
        state_weapon_groups(session, "m", (WeaponGroup("770401", "RIFLES"),))


def test_a_weapon_that_is_not_his_money_weapon_is_refused():
    from kirby_combat.weapon_groups import (
        WeaponGroup,
        WeaponGroupWrong,
        state_weapon_groups,
    )

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", powers=[PISTOL]), _man("o", "b"))
    with pytest.raises(WeaponGroupWrong, match="770401"):
        state_weapon_groups(session, "m", (WeaponGroup("770401", "HANDGUNS"),))


def test_a_group_hd_does_not_define_is_refused():
    from kirby_combat.weapon_groups import (
        WeaponGroup,
        WeaponGroupWrong,
        state_weapon_groups,
    )

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[PISTOL]), _man("o", "b"))
    with pytest.raises(WeaponGroupWrong, match="PISTOLS"):
        state_weapon_groups(session, "m", (WeaponGroup("770401", "PISTOLS"),))


def test_a_statement_after_the_fight_moves_is_refused():
    from kirby_combat.weapon_groups import WeaponGroup, state_weapon_groups

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[PISTOL]), _man("o", "b"),
                     groups={"o": {}})
    session = W.move_weapon(session, _weapon(session, "m", "Pistol"), by_id="o",
                            cause=W.TAKEN, holder_id="o", position=None)
    with pytest.raises(ValueError, match="start"):
        state_weapon_groups(session, "m", (WeaponGroup("770401", "HANDGUNS"),))


def test_the_statement_round_trips():
    from kirby_combat.serialization.from_dict import from_dict
    from kirby_combat.serialization.to_dict import to_dict

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[PISTOL]), _man("o", "b"),
                     groups={"m": {"Pistol": "HANDGUNS"}})
    row = next(e for e in session.event_log if e.kind == "WeaponGroupsStated")
    assert from_dict(to_dict(row)) == row


# ---------------------------------------------------------------------------
# Ruling 1: a missing group refuses the fight before it steps
# ---------------------------------------------------------------------------

def _encounter(session):
    return Encounter(id="e", turn=session.timeline.turn,
                     segment=session.timeline.segment, sessions=[session])


class _First:
    def give_orders(self, page):
        return KEEP_ORDERS

    def choose(self, situation):
        return situation.menu[0].action_id


def test_a_missing_group_refuses_run_phase():
    from kirby_combat.weapon_groups import WeaponGroupMissing, check_weapon_groups

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[PISTOL]), _man("o", "b"))
    with pytest.raises(WeaponGroupMissing, match="'m'.*Pistol|Pistol.*'m'"):
        check_weapon_groups(session)
    with pytest.raises(WeaponGroupMissing, match="Pistol"):
        run_guarded_phase(_encounter(session), _First(), roller=RandomRoller(seed=1),
                          guards=OUT_OF_REACH, on_unresolvable="raise", campaign=None)


def test_run_encounter_refuses_too():
    from kirby_combat.loop.run import nothing_after_phase, run_encounter
    from kirby_combat.weapon_groups import WeaponGroupMissing

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[PISTOL]), _man("o", "b"))
    with pytest.raises(WeaponGroupMissing, match="Pistol"):
        run_encounter(_encounter(session), _First(), roller=RandomRoller(seed=1),
                      max_turns=1, after_phase=nothing_after_phase,
                      stalemate_after=40, on_unresolvable="raise",
                      expected_sides=None, campaign=None)


def test_group_of_raises_when_unstated():
    from kirby_combat.weapon_groups import WeaponGroupMissing, group_of

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[PISTOL]), _man("o", "b"))
    with pytest.raises(WeaponGroupMissing, match="770401"):
        group_of(session, "m", "770401")


# ---------------------------------------------------------------------------
# The seam: offered, resolved with -3 in the recorded OCV, folded, replayed
# ---------------------------------------------------------------------------

class _AlwaysLow(RandomRoller):
    """Every die shows 1: every Attack Roll is a 3 and hits (6E2 p.35)."""

    def roll_dice(self, n, sides):
        return [1] * n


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


def _shot_ocv(skills):
    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", skills=skills, equipment=[PISTOL]),
                     _man("o", "b"), groups={"m": {"Pistol": "HANDGUNS"}})
    chooser = _Script("m", lambda a: (
        a.kind == "attack" and a.target_id == "o"
        and str(a._attack_view.source_id) == "770401"))
    encounter = _encounter(session)
    for _ in range(12):
        if chooser.played:
            break
        encounter = run_guarded_phase(encounter, chooser, roller=_AlwaysLow(seed=1),
                                      on_unresolvable="raise",
                                      guards=OUT_OF_REACH, campaign=None).encounter
    assert chooser.played, "the pistol was never offered"
    after = encounter.sessions[0]
    declared = {e.id for e in after.event_log
                if e.kind == "ActionDeclared" and e.combatant_id == "m"}
    rows = [e.result_payload for e in after.event_log
            if e.kind == "ActionResolved" and e.declaration_event_id in declared]
    assert rows and str(rows[-1]["power_source_id"]) == "770401"
    assert parity.divergence(after) == []
    return rows[-1]["effective_ocv"]


def test_offered_resolved_folded_with_minus_three():
    unfamiliar = _shot_ocv(())
    familiar = _shot_ocv(wf_kind("SMALLARMS", "HANDGUNS"))
    assert unfamiliar - familiar == -3


def test_a_grips_row_round_trips_too():
    """`Grip` was missing from `from_dict`'s registry beside `WeaponGroup`."""
    from kirby_combat.grips import Grip, state_grips
    from kirby_combat.serialization.from_dict import from_dict
    from kirby_combat.serialization.to_dict import to_dict

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[PISTOL]), _man("o", "b"))
    session = state_grips(session, "m", (Grip("770401", "right"),))
    row = next(e for e in session.event_log if e.kind == "GripsStated")
    assert from_dict(to_dict(row)) == row


# ---------------------------------------------------------------------------
# One definition of a money weapon for the rules (final review F1, F2, F4)
# ---------------------------------------------------------------------------

OIF = {"xmlid": "FOCUS", "option_id": "OIF", "base_cost": -0.5}
#: Bought in Equipment, Accessible, but no attack: needs no WF group.
BINOCULARS = {"id": "770409", "xmlid": "TELESCOPIC", "name": "Binoculars",
              "levels": 4, "modifiers": [OAF]}
#: Bought in Equipment, Inaccessible (6E1 p.377): not takeable, still a gun.
MOUNTED = {"id": "770410", "xmlid": "RKA", "name": "Mounted Gun", "levels": 1,
           "modifiers": [OIF]}


def test_binoculars_need_no_group_and_the_fight_runs():
    """F1: only Equipment that makes an attack needs a WF group (6E2 p.198
    is about using a weapon); binoculars are money gear, not a weapon."""
    from kirby_combat.loop.run import check_fight_ready

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[PISTOL, BINOCULARS]), _man("o", "b"),
                     groups={"m": {"Pistol": "HANDGUNS"}})
    assert [s.name for s in W.money_attack_sources(session.combatants["m"])] == ["Pistol"]
    check_fight_ready(session, template=session.template)
    run_guarded_phase(_encounter(session), _First(), roller=RandomRoller(seed=1),
                      guards=OUT_OF_REACH, on_unresolvable="raise", campaign=None)


def test_a_group_for_binoculars_is_refused():
    from kirby_combat.weapon_groups import (
        WeaponGroup,
        WeaponGroupWrong,
        state_weapon_groups,
    )

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[BINOCULARS]), _man("o", "b"))
    with pytest.raises(WeaponGroupWrong, match="770409"):
        state_weapon_groups(session, "m", (WeaponGroup("770409", "HANDGUNS"),))


def test_an_inaccessible_money_gun_needs_a_group():
    """F1: 6E2 p.198 is not limited to Accessible Foci. An OIF gun bought
    in Equipment needs its group stated, and its owner is -3 without WF."""
    from kirby_combat.weapon_groups import WeaponGroupMissing, check_weapon_groups

    bare = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                  _man("m", "a", equipment=[MOUNTED]), _man("o", "b"))
    with pytest.raises(WeaponGroupMissing, match="Mounted Gun"):
        check_weapon_groups(bare)
    stated = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                    _man("m", "a", equipment=[MOUNTED]), _man("o", "b"),
                    groups={"m": {"Mounted Gun": "HANDGUNS"}})
    check_weapon_groups(stated)
    assert _delta(stated, "m", "770410") == -3
    familiar = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                      _man("m", "a", skills=wf_group("SMALLARMS"), equipment=[MOUNTED]),
                      _man("o", "b"), groups={"m": {"Mounted Gun": "HANDGUNS"}})
    assert _delta(familiar, "m", "770410") == 0


def test_an_inaccessible_money_gun_does_not_change_hands():
    """Transfer stays Accessible Foci only: what cannot be taken is not
    takeable, though its rules apply."""
    man = _man("m", "a", equipment=[MOUNTED])
    assert W.money_weapons(man) == []
    assert [s.name for s in W.money_attack_sources(man)] == ["Mounted Gun"]


def test_a_partial_statement_is_refused():
    """F2: a statement covers every money weapon he has, or none is taken
    (a partial one could never be completed: a second is refused)."""
    from kirby_combat.weapon_groups import (
        WeaponGroup,
        WeaponGroupWrong,
        state_weapon_groups,
    )

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[PISTOL, RIFLE, CLUB]), _man("o", "b"))
    with pytest.raises(WeaponGroupWrong, match="Rifle.*Club|Club.*Rifle"):
        state_weapon_groups(session, "m", (WeaponGroup("770401", "HANDGUNS"),))


def test_an_empty_statement_is_refused():
    from kirby_combat.weapon_groups import WeaponGroupWrong, state_weapon_groups

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[PISTOL]), _man("o", "b"))
    with pytest.raises(WeaponGroupWrong, match="Pistol"):
        state_weapon_groups(session, "m", ())


def test_a_snapshot_rebuilt_fighter_refuses_a_money_fight():
    """F4: a combatant restored from a snapshot has no build, so no money
    rule could read him. A MONEY fight refuses to step, naming him."""
    from kirby_combat.loop.run import check_fight_ready, nothing_after_phase, run_encounter
    from kirby_combat.money_gear import MoneyRulesNeedTheBuild
    from kirby_combat.serialization.from_dict import from_dict
    from kirby_combat.serialization.to_dict import to_dict

    session = _fight(MONEY_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[PISTOL]), _man("o", "b"),
                     groups={"m": {"Pistol": "HANDGUNS"}})
    restored = from_dict(to_dict(session.combatants["o"]))
    assert restored.snapshot is not None
    session = replace(session, combatants={**session.combatants, "o": restored})
    with pytest.raises(MoneyRulesNeedTheBuild, match="'o'"):
        check_fight_ready(session, template=session.template)
    with pytest.raises(MoneyRulesNeedTheBuild, match="'o'"):
        run_guarded_phase(_encounter(session), _First(), roller=RandomRoller(seed=1),
                          guards=OUT_OF_REACH, on_unresolvable="raise", campaign=None)
    with pytest.raises(MoneyRulesNeedTheBuild, match="'o'"):
        run_encounter(_encounter(session), _First(), roller=RandomRoller(seed=1),
                      max_turns=1, after_phase=nothing_after_phase,
                      stalemate_after=40, on_unresolvable="raise",
                      expected_sides=None, campaign=None)


def test_a_snapshot_rebuilt_fighter_in_a_points_fight_is_unchanged():
    from kirby_combat.loop.run import check_fight_ready
    from kirby_combat.serialization.from_dict import from_dict
    from kirby_combat.serialization.to_dict import to_dict

    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", equipment=[PISTOL]), _man("o", "b"))
    restored = from_dict(to_dict(session.combatants["o"]))
    session = replace(session, combatants={**session.combatants, "o": restored})
    check_fight_ready(session, template=session.template)
