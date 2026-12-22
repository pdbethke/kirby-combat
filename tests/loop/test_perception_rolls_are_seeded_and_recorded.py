"""A perception roll comes from the fight's dice and is on the log (RULING F10).

Review I4: the menu's gate called `perceive` with no roller, so 1 m from an
Invisible man (inside the 2 m Fringe, 6E1 p.240) the PER roll drew fresh,
unseeded dice: 60 menus built from one session came out two ways (41/19), and
the roll that decided the shot was on no row. A bare ``except Exception``
around it read any fault as "he sees him".

Now the loop rolls it at the top of his Phase with the Phase's roller and
records `PerceptionRolled` (`sight.roll_perception`); the menu replays the
recorded dice (`sight.Sight.of`) and draws none of its own.
"""
from __future__ import annotations

import kirby_dice
import pytest
from combat_fixtures import an_invisible_fighter_session
from kirby_dice import FakeRoller, RandomRoller

from kirby_combat import perception
from kirby_combat.loop.run import _situation_for
from kirby_combat.session.parity import divergence
from kirby_combat.sight import Sight, roll_perception
from tests.guards import OUT_OF_REACH


@pytest.fixture(autouse=True)
def no_fresh_dice(monkeypatch):
    def refused():
        raise AssertionError("perception drew fresh, unseeded dice")

    monkeypatch.setattr(kirby_dice.RandomRoller, "fresh", staticmethod(refused))


def _menu(session, who="bob"):
    return [a.action_id for a in _situation_for(session, who).menu]


def _at_alice(session, who="bob"):
    return [a for a in _situation_for(session, who).menu if a.target_id == "alice"]


def _rolls(session):
    return [e for e in session.event_log if e.kind == "PerceptionRolled"]


def test_the_same_seed_gives_the_same_menu_60_of_60():
    menus = set()
    for _ in range(60):
        session = roll_perception(an_invisible_fighter_session(True), "bob",
                                  RandomRoller(seed=7))
        menus.add(tuple(_menu(session)))
    assert len(menus) == 1


def test_one_session_builds_one_menu_60_of_60():
    session = roll_perception(an_invisible_fighter_session(True), "bob",
                              RandomRoller(seed=7))
    assert len({tuple(_menu(session)) for _ in range(60)}) == 1


def test_the_roll_is_on_the_log_and_replays():
    session = roll_perception(an_invisible_fighter_session(True), "bob",
                              FakeRoller([[3, 3, 3]]))
    (rolled,) = _rolls(session)
    assert (rolled.combatant_id, rolled.target_id) == ("bob", "alice")
    assert rolled.dice == ((3, 3, 3),)
    assert rolled.perceived_physical is True
    assert divergence(session) == []


@pytest.mark.parametrize("dice,shot", [([3, 3, 3], True), ([6, 6, 6], False)])
def test_the_recorded_roll_decides_the_offer(dice, shot):
    """PER 11- (a normal man's 9 + INT/5): a 9 finds the Fringe and he is
    offered the man; an 18 does not, and he is not."""
    session = roll_perception(an_invisible_fighter_session(True), "bob",
                              FakeRoller([dice]))
    from kirby_combat.enumeration import _MOVEMENT_ACTION_KINDS

    aimed = [a.kind for a in _at_alice(session)
             if not a.blind and a.kind not in _MOVEMENT_ACTION_KINDS]
    assert bool(aimed) is shot


def test_no_roll_this_phase_is_not_a_find():
    """Unrolled, the contest is not won (`perception.NotRolled`), and nothing rolls."""
    session = an_invisible_fighter_session(True)
    assert Sight.for_session(session, "bob").of(
        session.combatants["bob"], session.combatants["alice"],
        session.scene).targetable_physical is False


def test_a_read_needs_no_roll_and_records_none():
    """Ten metres off, beyond the Fringe: a read, no dice, no row."""
    session = roll_perception(an_invisible_fighter_session(False), "bob",
                              FakeRoller([]))
    assert _rolls(session) == []


def test_it_is_rolled_once_a_phase():
    session = roll_perception(an_invisible_fighter_session(True), "bob",
                              FakeRoller([[3, 3, 3]]))
    again = roll_perception(session, "bob", FakeRoller([]))
    assert len(_rolls(again)) == 1


def test_the_loop_rolls_it_before_his_menu():
    """The seam: `run_phase` rolls at the top of his Phase with its own
    roller, the seat sees a menu built from that roll, and the fight
    replays."""
    from fixtures.terms import terms_stated
    from shaped import Picks

    from kirby_combat.encounter import Encounter
    from kirby_combat.loop.run import run_guarded_phase

    session = terms_stated(an_invisible_fighter_session(True))
    picks = Picks(lambda a, s: a.kind == "dodge")
    encounter = Encounter(id="e", turn=1, segment=12, template=session.template,
                          sessions=[session])
    seen = []
    while not seen:
        out = run_guarded_phase(encounter, picks, roller=RandomRoller(seed=7),
                                on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)
        encounter = out.encounter
        seen = [e for e in out.session.event_log if e.kind == "PerceptionRolled"]
        assert out.actor_id is not None
    (rolled,) = seen
    assert (rolled.combatant_id, rolled.target_id) == ("bob", "alice")
    assert divergence(out.session) == []


def test_an_unrolled_fringe_still_lets_his_other_senses_find_him():
    """Re-review N-M2 (fix round 2): a contest nobody rolled is lost by the
    sense that needed the roll, not by every sense (6E1 p.240: the Fringe is
    a PER roll with the affected Sense). Radar, untouched by a Sight Group
    Invisibility, still finds him 1 m off, and a mind he finds is a mind he
    can target. Sight alone does not."""
    from tests.test_perception import (
        _hero_with_sense, _real_character, _two_combatant_scene_adjacent,
    )

    concealed = Sight(concealment={"target": (True, False)}, flashed_groups=frozenset(),
                      mind_scan_locks=frozenset(), rolled={})
    with_radar, target = _hero_with_sense("RADAR"), _real_character()
    scene = _two_combatant_scene_adjacent(with_radar, target, gap_m=1.0)
    seen = concealed.of(with_radar, target, scene)
    assert seen.targetable_physical is True and seen.targetable_mental is True
    assert "radar" in seen.via

    sight_only, target = _real_character(), _real_character()
    scene = _two_combatant_scene_adjacent(sight_only, target, gap_m=1.0)
    unseen = concealed.of(sight_only, target, scene)
    assert unseen.targetable_physical is False and unseen.targetable_mental is False
