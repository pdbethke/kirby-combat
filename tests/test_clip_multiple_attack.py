"""A Multiple Attack from a clip gun fires no more shots than the clip
holds (fix round 1 of Task 7, review I1).

6E2 p.73: a Multiple Attack is several attacks in one Phase; 6E1 p.332: each
use of a Charged power spends a Charge, and a clip gun's Charges are the
rounds in the clip loaded in it (`ammunition.clips`). So for a clip gun in a
fight with clips issued:

* ``rapid_fire`` (several attacks at one man) is offered at most the rounds
  left, and not at all below two (one shot is a plain attack);
* ``multiple_attack`` (one attack at each of N enemies) is offered only
  when the clip holds N rounds (which N enemies to drop is not the menu's
  to choose);
* a resolver handed more shots than the clip holds refuses the offer
  (`UnresolvableAction`) instead of letting `ClipWrong` escape the loop.

Every other power is offered exactly as before.
"""
from __future__ import annotations

import pytest

from kirby_combat.ammunition import rounds_left
from kirby_combat.ending import EndMode, FightTerms, StopKind, state_terms
from kirby_combat.loop.registry import UnresolvableAction
from tests.conftest_grips import OAF, gun, gunman
from tests.test_clip_moves import (
    GAUGE,
    ONE,
    _fight,
    _fire,
    _menu,
    _resolve,
    _session,
    _source,
)
from kirby_cost.engine.damage import Doubling

SEQUENCES = ("rapid_fire", "multiple_attack")
SIX = {"xmlid": "CHARGES", "option_id": "SIX", "base_cost": -0.75}


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _sequences(session, gun_name):
    return [a for a in _menu(session) if a.kind in SEQUENCES and a.power_name == gun_name]


def _shots(offer):
    return (int(offer.action_id.rsplit(":", 1)[1]) if offer.kind == "rapid_fire"
            else len(offer.target_ids))


def _colt_fight(fired, *, drifter=False):
    s = _fight(rider=True, drifter=drifter)
    for _ in range(fired):
        s = _fire(s, "doc", "Colt")
    assert rounds_left(s, "doc", _source(s, "doc", "Colt")) == 6 - fired
    return s


def test_a_one_shot_clip_gun_is_offered_no_multiple_attack():
    s = _fight(doc_guns=(("Shotgun", GAUGE),), cowboy_guns=(), charges=ONE, rider=True)
    assert rounds_left(s, "doc", _source(s, "doc", "Shotgun")) == 1
    assert _sequences(s, "Shotgun") == []


def test_a_two_round_clip_is_offered_at_most_two_shots():
    s = _colt_fight(4)
    offers = _sequences(s, "Colt")
    rapid = [o for o in offers if o.kind == "rapid_fire"]
    assert rapid and all(o.action_id.endswith(":2") for o in rapid)
    assert all("2 attacks" in o.summary for o in rapid)
    assert [o for o in offers if o.kind == "multiple_attack"], "2 enemies, 2 rounds"
    assert max(_shots(o) for o in offers) == 2


def test_a_multiple_attack_needs_a_round_for_every_enemy():
    """Three enemies: offered with three rounds, not with two (which of
    them to leave out is not the menu's to choose)."""
    assert any(o.kind == "multiple_attack" and _shots(o) == 3
               for o in _sequences(_colt_fight(3, drifter=True), "Colt"))
    two = _sequences(_colt_fight(4, drifter=True), "Colt")
    assert two and not [o for o in two if o.kind == "multiple_attack"]
    assert _sequences(_colt_fight(5), "Colt") == [], "one round: neither sequence"


def test_a_stale_offer_past_the_clip_is_refused_not_crashed():
    """Offers taken while the clip was full, resolved with one round left:
    `UnresolvableAction`, never `ClipWrong`."""
    full = _colt_fight(0)
    rapid = next(o for o in _sequences(full, "Colt")
                 if o.kind == "rapid_fire" and o.action_id.endswith(":3"))
    multi = next(o for o in _sequences(full, "Colt") if o.kind == "multiple_attack")
    s = full
    for _ in range(5):
        s = _fire(s, "doc", "Colt")
    for stale in (rapid, multi):
        with pytest.raises(UnresolvableAction):
            _resolve(s, stale)


def test_a_points_power_is_offered_as_before():
    """No real objects: a Charged gun with one Charge left keeps today's
    three-shot offer (scope: clip guns only)."""
    from kirby_cost.builder import GearEconomy
    from kirby_dice import RandomRoller

    from kirby_combat.session.combat_session import CombatSession
    from kirby_combat.template import RAW_HEROIC

    g = {**gun("p", "Zapper"), "modifiers": [OAF, SIX]}
    s = CombatSession.create(
        id="s", combatants=[gunman("doc", g), gunman("cowboy", side="b"),
                            gunman("rider", side="b")],
        scene=None, template=RAW_HEROIC, dice_roller=RandomRoller(seed=1)).start()
    s = state_terms(s, FightTerms(stop=StopKind.LAST_SIDE_STANDING,
                                  end_mode=EndMode.AUTO_STOP,
                                  gear=GearEconomy.POINTS, real_objects=False, doubling=Doubling.STRENGTH))
    for _ in range(5):
        s = _fire(s, "doc", "Zapper")
    rapid = [o for o in _sequences(s, "Zapper") if o.kind == "rapid_fire"]
    assert rapid and all(o.action_id.endswith(":3") for o in rapid)
