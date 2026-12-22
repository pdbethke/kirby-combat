"""STR Minimum follows the hands on the weapon (6E2 p.199-200), money fights.

Two hands on a One-Handed weapon lower its STR Minimum by 3; one hand on a
One-and-a-Half-Handed weapon that adds STR to damage raises it by 2; where
STR adds nothing (a gun) that one hand is -1 OCV instead. A POINTS fight is
unchanged. The grip is the fight's statement (`grips`), never assumed.
Peter's own hand-built purchases; no book items.
"""
from __future__ import annotations

import pytest
from fixtures.familiarity import groups_stated, wf_group
from fixtures.terms import MONEY_LAST_SIDE_STANDING_AUTO, POINTS_LAST_SIDE_STANDING_AUTO
from test_str_minimum import OAF, _attack, _fight, _knife, _man, _pistol, _str_min
from test_str_minimum import TEMPLATE as TEMPLATE_FOR_TEST

from kirby_combat.actions.recording import _fold_session_cvs
from kirby_combat.grips import GripsMissing, GripsWrong
from kirby_combat.models import AttackInput, DiceValues
from kirby_combat.money_gear import (
    effective_str_minimum,
    hands_ocv_delta,
    money_source_of,
    str_minimum_deltas,
)
from tests.guards import OUT_OF_REACH

@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


HALF = {"xmlid": "REQUIREDHANDS", "option_id": "ONEANDAHALF", "base_cost": -0.25}
TWO = {"xmlid": "REQUIREDHANDS", "option_id": "TWO", "base_cost": -0.5}
MONEY = MONEY_LAST_SIDE_STANDING_AUTO


def _gun(*extra, minimum="12"):
    g = _pistol(minimum)
    g["modifiers"] = g["modifiers"] + list(extra)
    return g


def _blade(*extra, minimum="10", **kw):
    k = _knife(2, minimum, **kw)
    k["modifiers"] = k["modifiers"] + list(extra)
    return k


def _eff(session, who, name):
    power = _attack(session, who, name)
    purchase = money_source_of(session, who, power)[2]
    return effective_str_minimum(session, attacker_id=who, power=power,
                                 purchase=purchase, shots=1, braced=False)


def _session(hands, *, strength=10, equipment, terms=MONEY, skills=()):
    return _fight(terms, _man("m", "a", strength=strength, equipment=equipment,
                              skills=skills), _man("o", "b"), hands=hands)


def test_two_hands_on_a_one_handed_weapon_lowers_the_minimum():
    one = _session("right", equipment=[_gun()])
    both = _session("both", equipment=[_gun()])
    assert _eff(one, "m", "Pistol") == 12
    assert str_minimum_deltas(one, "m", _attack(one, "m", "Pistol"), shots=1) == (-1, -1)
    assert _eff(both, "m", "Pistol") == 9
    # STR 10 meets 9: short 0, so no OCV (and no DC) is lost.
    assert str_minimum_deltas(both, "m", _attack(both, "m", "Pistol"), shots=1) == (0, 0)


def test_one_and_a_half_one_handed_adds_two():
    one = _session("right", equipment=[_blade(HALF)])
    both = _session("both", equipment=[_blade(HALF)])
    assert _eff(one, "m", "Knife") == 12      # STR 10 is 2 short of it
    assert _eff(both, "m", "Knife") == 10     # both hands: the listed one
    assert str_minimum_deltas(one, "m", _attack(one, "m", "Knife"), shots=1)[0] == -1
    assert str_minimum_deltas(both, "m", _attack(both, "m", "Knife"), shots=1)[0] == 0


def test_one_and_a_half_gun_one_handed_is_minus_one_ocv():
    one = _session("right", equipment=[_gun(HALF)])
    both = _session("both", equipment=[_gun(HALF)])
    # A gun adds no STR: its minimum is unchanged, the hand costs OCV.
    assert _eff(one, "m", "Pistol") == 12
    assert hands_ocv_delta(one, "m", _attack(one, "m", "Pistol")) == -1
    assert hands_ocv_delta(both, "m", _attack(both, "m", "Pistol")) == 0


def test_cannot_add_makes_the_one_handed_hand_cost_ocv_not_minimum():
    one = _session("left", equipment=[_blade(HALF, cannot_add=True)])
    assert _eff(one, "m", "Knife") == 10
    assert hands_ocv_delta(one, "m", _attack(one, "m", "Knife")) == -1


def test_a_plain_one_handed_weapon_costs_nothing_for_one_hand():
    one = _session("right", equipment=[_gun()])
    assert hands_ocv_delta(one, "m", _attack(one, "m", "Pistol")) == 0


def test_the_adjusted_minimum_never_goes_below_nothing():
    """RULING (controller, 2026-12-04), on 6E2 p.60 and p.199-200: the
    adjustments lower a STR Minimum to 0 and no further, so they never add
    STR he does not have. A knife listed at 2 in both hands (-3) asks 0, and
    a man of STR 9 adds his 9 to its damage, not 10. A pistol listed at 5,
    both hands (-3) and braced (-5), asks 0 too."""
    knife = _session("both", strength=9, equipment=[_blade(minimum="2")])
    assert _eff(knife, "m", "Knife") == 0
    assert str_minimum_deltas(knife, "m", _attack(knife, "m", "Knife"),
                              shots=1) == (0, 0)
    pistol = _session("both", equipment=[_gun(minimum="5")])
    power = _attack(pistol, "m", "Pistol")
    purchase = money_source_of(pistol, "m", power)[2]
    assert effective_str_minimum(pistol, attacker_id="m", power=power,
                                 purchase=purchase, shots=1, braced=True) == 0


def test_points_fight_unchanged():
    # No grips are stated for a POINTS fight's weapon and none are asked.
    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", strength=8, equipment=[_gun(HALF)]),
                     _man("o", "b"), hands="right")
    power = _attack(session, "m", "Pistol")
    assert str_minimum_deltas(session, "m", power, shots=1) == (0, 0)
    assert hands_ocv_delta(session, "m", power) == 0


class _ShootsOnce:
    """m takes the offered attack on o; o never Aborts."""

    def give_orders(self, page):
        from kirby_combat.squads import KEEP_ORDERS
        return KEEP_ORDERS

    def choose(self, situation):
        for a in situation.menu:
            if (situation.actor.id == "m" and a.kind == "attack"
                    and a.target_id == "o" and a._attack_view.name == "Pistol"):
                return a.action_id
        return next(a for a in situation.menu
                    if a.kind in ("no_abort", "dodge")).action_id


def test_offered_resolved_folded():
    """Seam (6E2 p.199): `run_phase` offers the One-and-a-Half-Handed pistol,
    resolves it, and the row it folds is 1 OCV lower held in one hand than in
    both; a rebuild from the log agrees."""
    from kirby_dice import RandomRoller
    from test_str_minimum import _encounter

    from kirby_combat.loop import run_guarded_phase
    from kirby_combat.session.parity import divergence

    def fired(hands):
        session = groups_stated(_session(
            hands, strength=20, equipment=[_gun(HALF)],
            skills=wf_group("SMALLARMS")), {"Pistol": "HANDGUNS"})
        step = run_guarded_phase(_encounter(session), _ShootsOnce(),
                                 roller=RandomRoller(seed=1), on_unresolvable="raise",
                                 guards=OUT_OF_REACH, campaign=None)
        assert (step.kind, step.actor_id) == ("attack", "m")
        after = step.encounter.sessions[0]
        declared = {e.id for e in after.event_log
                    if e.kind == "ActionDeclared" and e.combatant_id == "m"}
        (row,) = [e.result_payload for e in after.event_log
                  if e.kind == "ActionResolved"
                  and e.declaration_event_id in declared]
        assert row["target_id"] == "o" and row["power_name"] == "Pistol"
        assert divergence(after) == []
        return row["effective_ocv"]

    assert fired("right") - fired("both") == -1


def test_a_grip_never_stated_is_refused_not_assumed():
    session = _fight(MONEY, _man("m", "a", equipment=[_gun()]), _man("o", "b"),
                     hands=None)
    with pytest.raises(GripsMissing):
        str_minimum_deltas(session, "m", _attack(session, "m", "Pistol"), shots=1)


def test_a_two_handed_weapon_in_one_hand_is_refused():
    # `grips` will not state it; and were it seen, the hands are not computed.
    with pytest.raises(GripsWrong):
        _session("right", equipment=[_gun(TWO)])
    from kirby_combat.money_gear import _one_hand_or_both

    both = _session("both", equipment=[_gun(TWO)])
    purchase = money_source_of(both, "m", _attack(both, "m", "Pistol"))[2]
    assert _one_hand_or_both("both", purchase) == "both"
    with pytest.raises(GripsWrong):
        _one_hand_or_both("right", purchase)


def test_a_held_weapon_reads_the_hands_of_the_man_holding_it():
    from kirby_combat import weapons as W

    session = _fight(MONEY, _man("own", "a", strength=15, equipment=[_gun(HALF)]),
                     _man("hold", "b", strength=8), hands="right")
    weapon = next(w for w in W.accessible_foci(session.combatants["own"])
                  if w.name == "Pistol")
    after = W.move_weapon(session, weapon, by_id="hold", cause=W.TAKEN,
                          holder_id="hold", position=None)
    held = next(a for a in after.combatants["hold"].attacks
                if str(a.source_id) == "own/880301")
    assert hands_ocv_delta(after, "hold", held) == -1     # right hand, picked up


# ---------------------------------------------------------------------------
# Single shots from an Autofire weapon (6E2 p.199)
# ---------------------------------------------------------------------------
AUTO = {"xmlid": "AUTOFIRE", "option_id": "THREE", "base_cost": 0.25}


def _auto_session(*, minimum="12", autofire=True, strength=10):
    mods = [AUTO] if autofire else []
    return groups_stated(_session(
        "right", strength=strength, equipment=[_gun(*mods, minimum=minimum)],
        skills=wf_group("SMALLARMS")), {"Pistol": "HANDGUNS"})


def _door(session, shots):
    """The OCV the attack door folds for this attack, `shots` fired."""
    power = _attack(session, "m", "Pistol")
    attack = AttackInput(attacker=session.combatants["m"],
                         target=session.combatants["o"], power=power,
                         distance_m=2, aim=None, dice=DiceValues(),
                         shots_fired=shots)
    return _fold_session_cvs(session, attack).ocv_modifier


def test_single_shot_from_an_autofire_weapon_is_five_lower():
    """RULING (Peter, 2026-12-03), 6E2 p.199: the listed 12 includes
    Autofire's +5; one shot asks 5 less: 7, which STR 10 meets."""
    session = _auto_session()
    assert _door(session, 1) - _door(session, 3) == 1   # no -1 OCV short


def test_single_shot_minimum_number():
    session = _auto_session()
    power = _attack(session, "m", "Pistol")
    purchase = money_source_of(session, "m", power)[2]
    assert effective_str_minimum(session, attacker_id="m", power=power,
                                 purchase=purchase, shots=1, braced=False) == 7


def test_a_burst_keeps_the_listed_minimum():
    session = _auto_session()
    power = _attack(session, "m", "Pistol")
    purchase = money_source_of(session, "m", power)[2]
    for shots in (2, 3):
        assert effective_str_minimum(session, attacker_id="m", power=power,
                                     purchase=purchase, shots=shots, braced=False) == 12
    assert str_minimum_deltas(session, "m", power, shots=3) == (-1, -1)
    assert str_minimum_deltas(session, "m", power, shots=1) == (0, 0)


def test_a_weapon_without_autofire_is_not_lowered():
    session = _auto_session(autofire=False)
    power = _attack(session, "m", "Pistol")
    purchase = money_source_of(session, "m", power)[2]
    assert effective_str_minimum(session, attacker_id="m", power=power,
                                 purchase=purchase, shots=1, braced=False) == 12
    assert _door(session, 1) == _door(session, 3)


def test_the_shots_must_be_stated():
    session = _auto_session()
    power = _attack(session, "m", "Pistol")
    with pytest.raises(TypeError):
        str_minimum_deltas(session, "m", power)


def test_points_fight_autofire_unchanged():
    session = _fight(POINTS_LAST_SIDE_STANDING_AUTO,
                     _man("m", "a", strength=8, equipment=[_gun(AUTO)]),
                     _man("o", "b"), hands="right")
    power = _attack(session, "m", "Pistol")
    assert str_minimum_deltas(session, "m", power, shots=1) == (0, 0)


def test_the_burst_resolver_states_its_shots_to_the_door():
    """Seam: the burst's AttackInput carries the offer's shot count, so the
    door reads a one-shot burst as single and a three-shot burst as a burst."""
    from kirby_dice import RandomRoller

    from kirby_combat.loop.autofire_resolvers import _attack_input

    session = _auto_session()
    power = _attack(session, "m", "Pistol")
    ocv = {}
    for shots in (1, 3):
        base = _attack_input(session, session.combatants["m"],
                             session.combatants["o"], power,
                             RandomRoller(seed=1), TEMPLATE_FOR_TEST,
                             ocv_modifier=0, shots=shots)
        assert base.shots_fired == shots
        ocv[shots] = _fold_session_cvs(session, base).ocv_modifier
    assert ocv[1] - ocv[3] == 1


def test_attack_input_requires_shots_fired():
    """Ruling R9: the shots are stated by every constructor, never defaulted."""
    session = _auto_session()
    with pytest.raises(TypeError, match="shots_fired"):
        AttackInput(attacker=session.combatants["m"],
                    target=session.combatants["o"],
                    power=_attack(session, "m", "Pistol"), distance_m=2,
                    aim=None, dice=DiceValues())


def test_area_aim_reads_the_shots():
    """The Area roll against its point (`area_attack._aim`) adds the OCV
    delta itself: one shot is not short, a burst is."""
    from kirby_combat.actions.area_attack import _aim

    session = _auto_session()
    power = _attack(session, "m", "Pistol")

    def aimed(shots):
        attack = AttackInput(attacker=session.combatants["m"],
                             target=session.combatants["o"], power=power,
                             distance_m=2, aim=None, dice=DiceValues(),
                             shots_fired=shots)
        return _aim(session, attack, None).roll_input.ocv_modifier

    assert aimed(1) - aimed(3) == 1


def test_an_autofire_minimum_under_five_is_refused_at_fight_start():
    from kirby_combat.money_gear import StrMinimumInconsistent, check_str_minimums

    session = _auto_session(minimum="4")
    with pytest.raises(StrMinimumInconsistent, match="Pistol"):
        check_str_minimums(session)
    check_str_minimums(_auto_session(minimum="5"))
    check_str_minimums(_auto_session(minimum="4", autofire=False))
