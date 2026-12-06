"""The Heroic template knocks men DOWN, not back (RULING F5, 6E2 p.112, p.114).

RULING F5 (controller, 2026-12-05): 6E2 p.114 has Heroic campaigns generally
use Knockdown instead of Knockback, and p.112 recommends Knockdown only for
Heroic play. `RAW_HEROIC` had Knockback on and Knockdown off; the arsenal
fight (seed 5) threw a man 8 m with one rifle hit.

Knockdown (6E2 p.112) is an optional rule used with Hit Locations: a hit
whose BODY at its location is an Impairing wound (over half his starting
BODY, 6E2 p.111) makes him retreat and roll DEX or fall; a Disabling one
(over all of it) puts him down. RULING (implementer, batch C item 2): the
Impairing and Disabling THRESHOLDS decide Knockdown whether or not the
campaign applies the Impairing/Disabling EFFECTS (6E2 p.111-112 are separate
optional rules; Knockdown names only Hit Locations). With the effects off the
row carries `knockdown` and no `wound`.

Gunmen as in tests/test_impairing.py (hand-built, no book items).
"""
from __future__ import annotations

from kirby_dice import FakeRoller

from tests.conftest_grips import gun, gunman, session_of, weapon_id
from kirby_combat.actions.recording import resolve_attack_in_session
from kirby_combat.grips import Grip, RIGHT, state_grips
from kirby_combat.models import AttackInput, DiceValues
from kirby_combat.session.parity import divergence
from kirby_combat.statuses import PRONE, statuses_for
from kirby_combat.template import RAW_HEROIC, CombatTemplate
from kirby_combat.wounds import KNOCKDOWN, WOUND

RULES = RAW_HEROIC


def _fight():
    from tests.corpus import require_template
    require_template()      # the gunmen are built by kirby-cost
    shooter = gunman("shooter", gun("big", "Big Gun", levels=4), side="b")
    hit = gunman("hit", gun("colt", "Colt"))
    session = session_of(shooter, hit, template=RULES)
    session = state_grips(session, "shooter", [Grip(weapon_id(shooter, "Big Gun"), RIGHT)])
    return session


def _shoot(session, where, body_dice, rolls):
    shooter = session.combatants["shooter"]
    attack = AttackInput(
        attacker=shooter, target=session.combatants["hit"], power=shooter.attacks[0],
        distance_m=2, aim=where,
        dice=DiceValues(to_hit=[1, 1, 1], damage=list(body_dice), stun_multiplier=[1]),
        shots_fired=1)
    session, result = resolve_attack_in_session(session, attack, RULES, roller=FakeRoller(rolls))
    return session, result, session.event_log[-1].result_payload


def test_the_heroic_template_uses_knockdown_not_knockback():
    assert RAW_HEROIC.use_knockback is False
    assert RAW_HEROIC.use_knockdown is True
    assert CombatTemplate.by_name("6e-heroic") is RAW_HEROIC
    # The superheroic template keeps Knockback (6E2 p.112: superheroic
    # campaigns should use Knockback).
    assert CombatTemplate.by_name("6e-superheroic").use_knockback is True


def test_a_disabling_hit_puts_him_down_by_knockdown_not_knockback():
    """24 BODY x 1/2 for the Leg = 12, over his 10 BODY: Disabling. He goes
    back by Knockdown's rule (24 rolled over his 10, item 23; moved on a map
    in tests/loop/test_knockdown_moves_him.py), and there is no Knockback."""
    session, result, row = _shoot(_fight(), "Leg", [6, 6, 6, 6], [])
    assert result.body_dealt == 12
    assert row[KNOCKDOWN]["severity"] == "disabled"
    assert row[KNOCKDOWN]["fell"] is True and row[KNOCKDOWN]["rolled"] is False
    assert WOUND not in row, "the Impairing/Disabling effects stay off"
    assert PRONE in statuses_for(session, "hit")
    assert "knockback" not in row, "no Knockback in Heroic"
    assert row["dice_rolled"]["knockback"] == []
    # No map here, so his 24 - 10 = 14 m goes nowhere (as Knockback's does).
    assert row[KNOCKDOWN]["moved"] == {"distance_m": 0.0}
    assert divergence(session) == []


def test_an_impairing_hit_is_a_dex_roll_or_fall():
    """12 BODY x 1/2 = 6, over half his 10: Impairing, DEX Roll (6E2 p.112)."""
    kept, _, row = _shoot(_fight(), "Leg", [3, 3, 3, 3], [[1, 2, 3]])
    assert row[KNOCKDOWN]["fell"] is False and row[KNOCKDOWN]["roll"] == 6
    assert PRONE not in statuses_for(kept, "hit")
    fell, _, row = _shoot(_fight(), "Leg", [3, 3, 3, 3], [[6, 6, 5]])
    assert row[KNOCKDOWN]["fell"] is True
    assert PRONE in statuses_for(fell, "hit")
    assert divergence(fell) == []


def test_under_half_his_body_does_not_knock_him_down():
    _, result, row = _shoot(_fight(), "Arm", [2, 2, 3, 3], [])
    assert result.body_dealt == 5 and KNOCKDOWN not in row
