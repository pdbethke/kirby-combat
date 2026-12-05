"""The Knockback roll is on the row (6E2 p.116).

Found in the arsenal fight (seed 5, 2026-12-05): a row recorded "3 dice,
8 m" of Knockback while `dice_rolled["knockback"]` was empty, so the roll
could not be checked from the log. The session door rolls the pool
(`impact.knockback_dice_for`) after the attack's own dice, and never wrote
it back. The row now carries the dice it rolled, and the pure resolver's
distance agrees with them: (BODY rolled - the roll) x 2 m.

Hand-built fighters (Peter's own kind of thing).
"""
from __future__ import annotations

from kirby_dice import FakeRoller

from tests.actions.test_attack_recording import _attacker, _session, _target
from kirby_combat.actions.recording import resolve_attack_in_session
from kirby_combat.models import AttackInput, DiceValues
from kirby_combat.session.parity import divergence


def _row(session):
    return [e for e in session.event_log if e.kind == "ActionResolved"][-1].result_payload


def test_the_pool_the_door_rolled_is_recorded():
    attacker, target = _attacker(), _target()
    session = _session(attacker, target)
    attack = AttackInput(
        attacker=attacker, target=target, power=attacker.attacks[0],
        distance_m=0, aim=None, shots_fired=1,
        # 10d6 of sixes: 20 BODY rolled. No Knockback pool: the door rolls it.
        dice=DiceValues(to_hit=[3, 3, 3], damage=[6] * 10))
    # The door's Knockback 2d6, then the ground's impact dice (no map:
    # 6E2 p.118, 1d6 per full 4 m).
    roller = FakeRoller([[1, 2], [1] * 8])
    session, result = resolve_attack_in_session(session, attack, session.template,
                                                roller=roller)
    row = _row(session)
    assert row["dice_rolled"]["knockback"] == [1, 2]
    assert result.knockback.dice == 2
    # (20 - 3) x 2 m (6E2 p.116), as the recorded dice say.
    assert result.knockback.distance_m == (20 - sum(row["dice_rolled"]["knockback"])) * 2
    assert divergence(session) == []


def test_no_knockback_owed_rolls_and_records_none():
    attacker, target = _attacker(), _target()
    session = _session(attacker, target)
    attack = AttackInput(
        attacker=attacker, target=target, power=attacker.attacks[0],
        distance_m=0, aim=None, shots_fired=1,
        dice=DiceValues(to_hit=[6, 6, 6], damage=[6] * 10))   # a miss
    session, _ = resolve_attack_in_session(session, attack, session.template,
                                           roller=FakeRoller([]))
    assert _row(session)["dice_rolled"]["knockback"] == []


def test_a_knockback_owed_with_no_dice_refuses_by_name():
    """Fix round 1, review I2: with no roller the door skipped an owed
    Knockback silently (`kb_roller is not None`); now it refuses."""
    import pytest

    attacker, target = _attacker(), _target()
    session = _session(attacker, target)
    attack = AttackInput(
        attacker=attacker, target=target, power=attacker.attacks[0],
        distance_m=0, aim=None, shots_fired=1,
        dice=DiceValues(to_hit=[3, 3, 3], damage=[6] * 10))
    with pytest.raises(ValueError, match="Knockback roll"):
        resolve_attack_in_session(session, attack, session.template, roller=None)
