"""Whether he is Surprised is rolled with the fight's dice and is on the log.

Batch D item 1. `actions/recording._surprise_for` asked
`perception.is_surprised` with no roller, and `perceive` then drew FRESH,
unseeded dice: an Invisible attacker 1 m from his man (inside the 2 m Fringe,
6E1 p.240) gave the same seed two different attacks (the defender's DCV
halved for Surprise, 6E2 p.50, or not), and the PER roll that decided it was
on no row. A bare ``except Exception`` around the call hid any fault as
"not surprised".

Now the roll is the defender's own perception roll (`sight`): one he made at
the top of his last Phase holds until his next (6E2 p.125) and is read back;
with none on the log, the fight's roller makes it when the attack is
announced and it is recorded as `PerceptionRolled`. `perceive` takes a
roller with no fallback; `is_surprised` takes his `Sight` and rolls nothing
(final review M3).
"""
from __future__ import annotations

import kirby_dice
import pytest
from combat_fixtures import an_invisible_fighter_session
from kirby_dice import FakeRoller, RandomRoller

import kirby_combat.loop.resolvers  # noqa: F401 -- registers the kinds
from kirby_combat import perception
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.loop.run import _situation_for
from kirby_combat.session.parity import divergence
from kirby_combat.sight import roll_perception
from tests.guards import OUT_OF_REACH


@pytest.fixture(autouse=True)
def no_fresh_dice(monkeypatch):
    drawn = []

    def fresh():
        drawn.append(1)
        raise AssertionError("perception drew fresh, unseeded dice")

    monkeypatch.setattr(kirby_dice.RandomRoller, "fresh", staticmethod(fresh))
    yield
    assert drawn == [], "perception drew fresh, unseeded dice"


def _alice_attacks_bob(session, roller):
    menu = _situation_for(session, "alice").menu
    attack = next(a for a in menu if a.kind == "attack" and a.target_id == "bob")
    return resolve_chosen(session, session.combatants["alice"], attack,
                          template=session.template, roller=roller).session


def _row(session):
    return [e for e in session.event_log if e.kind == "ActionResolved"][-1].result_payload


def _rolls(session, who="bob", of="alice"):
    return [e for e in session.event_log if e.kind == "PerceptionRolled"
            and (e.combatant_id, e.target_id) == (who, of)]


def test_the_same_seed_gives_the_same_attack_20_of_20():
    outcomes = set()
    for _ in range(20):
        after = _alice_attacks_bob(an_invisible_fighter_session(True),
                                   RandomRoller(seed=3))
        row = _row(after)
        outcomes.add((row["target_dcv"], row["hit"]))
    assert len(outcomes) == 1


def test_the_roll_made_at_the_attack_is_on_the_log_and_replays():
    after = _alice_attacks_bob(an_invisible_fighter_session(True),
                               RandomRoller(seed=3))
    (rolled,) = _rolls(after)
    assert len(rolled.dice) == 1 and len(rolled.dice[0]) == 3
    assert divergence(after) == []


@pytest.mark.parametrize("dice,surprised", [([3, 3, 3], False), ([6, 6, 6], True)])
def test_the_roll_he_made_at_his_own_phase_holds(dice, surprised):
    """6E2 p.125: the roll lasts until the beginning of his next Phase, so
    the attack rolls nothing new and reads the one on the log. PER 11-: a 9
    finds the Fringe, an 18 does not."""
    session = roll_perception(an_invisible_fighter_session(True), "bob",
                              FakeRoller([dice]))
    seen = _alice_attacks_bob(session, RandomRoller(seed=3))
    unseen = _alice_attacks_bob(
        roll_perception(an_invisible_fighter_session(True), "bob",
                        FakeRoller([[3, 3, 3]])), RandomRoller(seed=3))
    assert len(_rolls(seen)) == 1
    halved = _row(seen)["target_dcv"] < _row(unseen)["target_dcv"]
    assert halved is surprised


def test_perceive_and_is_surprised_take_no_default_roller():
    session = an_invisible_fighter_session(True)
    bob, alice = session.combatants["bob"], session.combatants["alice"]
    with pytest.raises(TypeError):
        perception.perceive(bob, alice, session.scene, target_invisible=True)
    # is_surprised reads his Sight and rolls nothing: it needs no roller,
    # and refuses to run without the Sight (no concealment default).
    with pytest.raises(TypeError):
        perception.is_surprised(observer=bob, attacker=alice, scene=session.scene)


def test_the_same_seed_gives_the_same_fight():
    """The seam: run_phase with the fight's seed, twice; every row the same,
    and the fight replays."""
    from fixtures.terms import terms_stated
    from shaped import Picks

    from kirby_combat.encounter import Encounter
    from kirby_combat.loop.run import run_guarded_phase

    def fight():
        session = terms_stated(an_invisible_fighter_session(True))
        encounter = Encounter(id="e", turn=1, segment=12, template=session.template,
                              sessions=[session])
        picks = Picks(lambda a, s: a.kind == "attack" and a.target_id == "bob")
        roller = RandomRoller(seed=11)
        for _ in range(8):
            out = run_guarded_phase(encounter, picks, roller=roller, on_unresolvable="raise",
                                    guards=OUT_OF_REACH, campaign=None)
            encounter = out.encounter
        return out.session

    first, second = fight(), fight()
    shape = [(e.kind, getattr(e, "result_payload", None), getattr(e, "dice", None))
             for e in first.event_log]
    assert shape == [(e.kind, getattr(e, "result_payload", None), getattr(e, "dice", None))
                     for e in second.event_log]
    assert any(e.kind == "ActionResolved" and e.result_payload.get("kind") == "attack"
               and e.result_payload.get("target_id") == "bob" for e in first.event_log)
    # Rolled as the attack was announced, before his Abort, with the fight's dice.
    announced = [e for e in _rolls(first) if "rolled:as_attacked" in e.detail]
    assert announced
    after = first.event_log[first.event_log.index(announced[0]) + 1]
    assert after.kind in ("AbortDeclared", "ActionDeclared")
    assert divergence(first) == []
