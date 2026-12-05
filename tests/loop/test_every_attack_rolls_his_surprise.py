"""Every attack on a man rolls whether he is Surprised, with the fight's dice.

Batch D fix round 1 (review I1, I2, M1-M3). The first pass rolled the
defender's Surprise PER roll (6E2 p.52; the Fringe, 6E1 p.242) only at the
doors that resolve a damaging attack and at the announcement of a reactable
one. A Drain, Aid or Dispel folds its Attack Roll through
`actions/adjust.attack_roll`, which never rolled it, so 1 m from an
Invisible drainer the unmade roll read as lost and he was Surprised every
time. Now every door that folds an attack on a man rolls it first
(`recording.fold_with_surprise`), records it, and the resolution row names
the dice it read.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import kirby_dice
import pytest
from combat_fixtures import a_fighter, an_invisible_fighter_session
from kirby_dice import FakeRoller, RandomRoller

import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.loop.run import _situation_for
from kirby_combat.session.apply import apply_event
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.session.events import FlashApplied, make_author_engine
from kirby_combat.session.parity import divergence
from kirby_combat.sight import surprise_roll, surprised_by


@pytest.fixture(autouse=True)
def no_fresh_dice(monkeypatch):
    def fresh():
        raise AssertionError("perception drew fresh, unseeded dice")

    monkeypatch.setattr(kirby_dice.RandomRoller, "fresh", staticmethod(fresh))


class _Drain:
    """A ranged Drain DEX, in the shape the loader gives enumeration."""

    xmlid = "DRAIN"
    name = alias = "Drain DEX"
    id = "src-drain-dex"
    levels = 3
    level_value = 1.0
    input = "DEX"
    range = "Yes"
    range_value = 300
    is_ranged = True
    active_cost = 30
    assigned_adders: list = []
    assigned_modifiers: list = []
    sub_powers: list = []


def _drainer_session():
    session = an_invisible_fighter_session(True)
    session.combatants["alice"].hero.powers.append(_Drain())
    return session


def _drain_bob(session, roller):
    menu = _situation_for(session, "alice").menu
    drain = next(a for a in menu if a.kind == "drain" and a.target_id == "bob")
    return resolve_chosen(session, session.combatants["alice"], drain,
                          template=session.template, roller=roller).session


def _rolls(session, who="bob", of="alice"):
    return [e for e in session.event_log if e.kind == "PerceptionRolled"
            and (e.combatant_id, e.target_id) == (who, of)]


def _row(session):
    return [e for e in session.event_log if e.kind == "ActionResolved"][-1].result_payload


def test_a_drain_from_the_dark_rolls_his_fringe_and_records_it():
    """Over 40 seeds the Fringe roll sometimes finds the drainer and
    sometimes does not, so his DCV is sometimes halved and sometimes not;
    it was halved every time. Each roll is on the log, on the row, and the
    fight replays."""
    target_numbers = set()
    for seed in range(40):
        after = _drain_bob(_drainer_session(), RandomRoller(seed=seed))
        (rolled,) = _rolls(after)
        assert "rolled:as_attacked" in rolled.detail
        row = _row(after)
        assert row["surprise_per_dice"] == [list(d) for d in rolled.dice]
        target_numbers.add(row["target_number"])
        assert divergence(after) == []
    assert len(target_numbers) == 2


def test_the_same_seed_gives_the_same_drain():
    rows = {repr(_row(_drain_bob(_drainer_session(), RandomRoller(seed=5))))
            for _ in range(10)}
    assert len(rows) == 1


def test_a_drain_owed_a_surprise_roll_with_no_dice_raises_by_name():
    with pytest.raises(ValueError, match="is owed and no roller was given"):
        _drain_bob(_drainer_session(), None)


def test_a_door_read_with_no_roll_on_the_log_counts_it_lost():
    """The fold itself rolls nothing (`_fold_session_cvs` is a read): asked
    with no roll recorded, the Fringe did not find him, so he is Surprised.
    Every door now rolls before it reads, so this is only what a bare read
    (a prediction, `odds`) sees."""
    session = an_invisible_fighter_session(True)
    assert surprised_by(session, session.combatants["bob"],
                        session.combatants["alice"]) is True


@pytest.mark.parametrize("dice,surprised", [([3, 3, 3], False), ([6, 6, 6], True)])
def test_a_stat_block_defender_rolls_as_a_normal_human(dice, surprised):
    """RULING 3: a flat stat block is 6E2 p.9's normal human (PER 12- at
    INT 15), with no Danger Sense, so an Invisible attacker 1 m away can
    Surprise him. Before batch D he never could be."""
    base = an_invisible_fighter_session(True)
    session = CombatSession.create(
        id="sb", combatants=[base.combatants["alice"], a_fighter("bob")],
        scene=base.scene, template=base.template, dice_roller=None).start()
    after = surprise_roll(session, "bob", "alice", FakeRoller([dice]))
    assert len(_rolls(after)) == 1
    assert surprised_by(after, after.combatants["bob"],
                        after.combatants["alice"]) is surprised


def test_a_flashed_defender_is_judged_with_his_flash():
    """Review M2: the Surprise read goes through the one perception path
    (`Sight`), Flash and Mind Scan locks included. Flashed in the Sight
    Group, he cannot perceive even a visible attacker 1 m away."""
    session = an_invisible_fighter_session(True)
    alice = session.combatants["alice"]
    alice.hero.powers[:] = [p for p in alice.hero.powers if p.xmlid != "INVISIBILITY"]
    assert surprised_by(session, session.combatants["bob"], alice) is False
    flashed = apply_event(session, FlashApplied(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1,
        timestamp=datetime.now(timezone.utc), author=make_author_engine(),
        target_id="bob", sense_group="sight", segments=3))
    assert surprised_by(flashed, flashed.combatants["bob"], alice) is True


def test_the_attack_row_names_the_surprise_dice():
    """Review M1: the plain attack's row carries the PER dice its Surprise
    read, as well as the audit event."""
    session = an_invisible_fighter_session(True)
    menu = _situation_for(session, "alice").menu
    attack = next(a for a in menu if a.kind == "attack" and a.target_id == "bob")
    after = resolve_chosen(session, session.combatants["alice"], attack,
                           template=session.template, roller=RandomRoller(seed=3)).session
    (rolled,) = _rolls(after)
    assert _row(after)["surprise_per_dice"] == [list(d) for d in rolled.dice]
    # A man he can see needs no roll, and the row says so.
    plain = an_invisible_fighter_session(True)
    alice = plain.combatants["alice"]
    alice.hero.powers[:] = [p for p in alice.hero.powers if p.xmlid != "INVISIBILITY"]
    menu = _situation_for(plain, "alice").menu
    attack = next(a for a in menu if a.kind == "attack" and a.target_id == "bob")
    after = resolve_chosen(plain, alice, attack, template=plain.template,
                           roller=RandomRoller(seed=3)).session
    assert _rolls(after) == []
    assert _row(after)["surprise_per_dice"] is None
