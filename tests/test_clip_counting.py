"""A real-object weapon fires from the clip in it (realistic ammunition,
Task 5; 6E1 p.369 clips, p.332 Charges are uses, p.327 a Charge for every
Autofire shot).

In a fight whose log has `ClipsIssued`, a shot from a real-object weapon comes
out of the clip loaded in it (`ammunition.clips` folds it), and what is left
is that clip's rounds. Every other power, and every power in a fight with no
clips issued, counts exactly as before (`charges.spent_charges`).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from kirby_cost.builder import GearEconomy

from kirby_combat.ammunition import (
    Calibre,
    Carried,
    Clip,
    WeaponCalibre,
    carry_clips,
    clips,
    issue_clips,
    loaded_clip,
    rounds_left,
    state_calibres,
)
from kirby_combat.charges import (
    ammunition_of,
    charge_pool,
    has_charges_left,
    spent_charges,
)
from kirby_combat.ending import EndMode, FightTerms, StopKind, state_terms
from kirby_combat.grips import purchase_of
from kirby_combat.session.apply import apply_event
from kirby_combat.session.events import (
    ActionDeclared,
    ActionResolved,
    ChargeSpent,
    make_author_engine,
)
from kirby_combat.template import RAW_HEROIC
from tests.conftest_grips import OAF, gun, gunman, session_of
from kirby_cost.engine.damage import Doubling

REAL = {"xmlid": "REALWEAPON", "option_id": "", "base_cost": -0.25}
SIX = {"xmlid": "CHARGES", "option_id": "SIX", "base_cost": -0.75}
SIX_IN_TWO_CLIPS = {**SIX, "adders": [{"xmlid": "CLIPS", "levels": 1, "base_cost": 0.0,
                                       "selected": True}]}
AUTOFIRE_FIVE = {"xmlid": "AUTOFIRE", "option_id": "FIVE", "base_cost": 0.5}
COLT = Calibre(".45 Colt")
GAUGE = Calibre("12 gauge")


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _pistol(*, charges=SIX, real=True, autofire=False):
    g = gun("g", "Colt")
    g["modifiers"] = ([OAF] + ([REAL] if real else []) + [charges]
                      + ([AUTOFIRE_FIVE] if autofire else []))
    return g


def _terms(real):
    return FightTerms(stop=StopKind.LAST_SIDE_STANDING, end_mode=EndMode.AUTO_STOP,
                      gear=GearEconomy.POINTS, real_objects=real, doubling=Doubling.STRENGTH)


def _gid(session, owner="a1"):
    from kirby_combat.weapons import real_attack_sources
    return next(x.source_id for x in
                real_attack_sources(session, session.combatants[owner])
                if x.name == "Colt")


def _fight(*, real=True, charges=SIX, autofire=False):
    """a1 with his Colt (calibre .45 Colt, clips issued when real) and b1
    across from him."""
    a1 = gunman("a1", _pistol(charges=charges, real=real, autofire=autofire))
    b1 = gunman("b1", side="b")
    s = state_terms(session_of(a1, b1, template=RAW_HEROIC), _terms(real))
    if real:
        s = state_calibres(s, "a1", (WeaponCalibre(_gid(s), COLT),))
        s = issue_clips(s)
    return s


def _base(session):
    return {"id": str(uuid.uuid4()), "session_id": session.id,
            "sequence": len(session.event_log) + 1,
            "timestamp": datetime.now(UTC), "author": make_author_engine()}


def _pid(session, name, owner="a1"):
    """His power's id, as kirby-cost numbered it."""
    return str(next(p.id for p in session.combatants[owner].hero.powers
                    if p.name == name))


def _charge(session, times, who="a1", source=None):
    source = source or _pid(session, "Colt", who)
    for _ in range(times):
        session = apply_event(session, ChargeSpent(
            **_base(session), combatant_id=who, power_source_id=source))
    return session


def _shot(session, *, who="a1", source=None, shots=None):
    """One attack resolved from ``source`` (an Autofire burst of ``shots``)."""
    source = source or _pid(session, "Colt", who)
    d = ActionDeclared(**_base(session), combatant_id=who, action_type="attack",
                       targets=["b1"])
    session = apply_event(session, d)
    payload = {"kind": "attack", "hit": False, "power_source_id": source}
    if shots is not None:
        payload["shots_fired"] = shots
    return apply_event(session, ActionResolved(
        **_base(session), declaration_event_id=d.id, result_payload=payload))


def _colt(session, owner="a1"):
    return purchase_of(session.combatants[owner], _pid(session, "Colt", owner))


# -- the clip is what is spent ------------------------------------------------

def test_firing_spends_from_the_loaded_clip():
    s = _fight(charges=SIX_IN_TWO_CLIPS)
    s = _charge(s, 2)
    s = _shot(s)
    gid = _gid(s)
    assert loaded_clip(s, "a1", gid).rounds == 3
    assert rounds_left(s, "a1", gid) == 3
    # The spare is untouched: the shots came out of the clip in the gun.
    spare, = [c for c, p in clips(s).values() if p == Carried("a1")]
    assert spare.rounds == 6
    # Every reader of `spent_charges` sees the clip: 6 of one clip, 3 left.
    pool = charge_pool(_colt(s))[0]
    assert spent_charges(s, "a1")[pool] == 3
    assert has_charges_left(_colt(s), spent_charges(s, "a1"))


def test_an_empty_clip_takes_its_attacks_off_the_menu():
    from kirby_combat.loop.run import _situation_for

    s = _fight()
    before = [a for a in _situation_for(s, "a1").menu if a.kind == "attack"
              and getattr(a, "_attack_view", None) is not None
              and str(a._attack_view.source_id) == _pid(s, "Colt")]
    assert before, "a loaded Colt is offered"
    s = _charge(s, 6)
    assert rounds_left(s, "a1", _gid(s)) == 0
    assert not has_charges_left(_colt(s), spent_charges(s, "a1"))
    after = [a for a in _situation_for(s, "a1").menu if a.kind == "attack"
             and getattr(a, "_attack_view", None) is not None
             and str(a._attack_view.source_id) == _pid(s, "Colt")]
    assert after == []


def test_spare_counts_only_fitting_carried_clips():
    """He carries one more .45 Colt and one 12 gauge: only the Colt's fits."""
    a1 = gunman("a1", _pistol())
    shotgun = {**gun("sg", "Shotgun"), "modifiers": [OAF, REAL, SIX]}
    b1 = gunman("b1", shotgun, side="b")
    s = state_terms(session_of(a1, b1, template=RAW_HEROIC), _terms(True))
    s = state_calibres(s, "a1", (WeaponCalibre(_gid(s), COLT),))
    from kirby_combat.weapons import real_attack_sources
    sg = next(x.source_id for x in real_attack_sources(s, s.combatants["b1"]))
    s = state_calibres(s, "b1", (WeaponCalibre(sg, GAUGE),))
    s = carry_clips(s, "a1", (Clip("colt-spare", COLT, 6, 6),
                              Clip("buck", GAUGE, 6, 6)))
    s = issue_clips(s)
    s = _charge(s, 1)
    ammo = ammunition_of(s, "a1", _colt(s))
    assert (ammo.left, ammo.capacity, ammo.spare_clips) == (5, 6, 1)
    assert ammo.describe() == "5 of 6 Charges left, 1 spare clip"


def test_an_autofire_burst_is_capped_at_the_clip():
    """Review Focus 5: 2 rounds in the clip, the biggest burst is 2; none
    left, no attack and no burst."""
    from kirby_combat.autofire_offers import autofire_offers
    from kirby_combat.loop.run import _situation_for

    def bursts(session):
        return [a for a in _situation_for(session, "a1").menu if a.kind == "autofire"]

    s = _fight(autofire=True)
    assert [a.action_id.rsplit(":", 1)[1] for a in bursts(s)] == ["5"]
    s = _shot(s, shots=4)
    assert rounds_left(s, "a1", _gid(s)) == 2
    assert [a.action_id.rsplit(":", 1)[1] for a in bursts(s)] == ["2"]
    s = _shot(s, shots=2)
    assert rounds_left(s, "a1", _gid(s)) == 0
    menu = _situation_for(s, "a1").menu
    assert not [a for a in menu if a.kind in ("attack", "autofire")
                and getattr(a, "_attack_view", None) is not None
                and str(a._attack_view.source_id) == _pid(s, "Colt")]
    assert autofire_offers(s.combatants["a1"], menu, enemies=[s.combatants["b1"]],
                           scene=None, spent_charges=spent_charges(s, "a1")) == []


def test_a_points_power_counts_as_before():
    """The same Colt in a fight that tracks no real objects: no clips, and
    `spent_charges` is the per-pool use count it always was."""
    s = _fight(real=False)
    assert clips(s) == {}
    s = _charge(s, 2)
    s = _shot(s)
    assert spent_charges(s, "a1") == {_pid(s, "Colt"): 3}
    ammo = ammunition_of(s, "a1", _colt(s))
    assert (ammo.left, ammo.capacity, ammo.spare_clips) == (3, 6, 0)


def test_a_points_power_beside_a_real_one_counts_as_before():
    """A Charged power WITHOUT Real Weapon in a fight with clips issued: its
    own count, untouched by the clip fold."""
    plain = {**gun("p", "Zapper"), "modifiers": [OAF, SIX]}
    a1 = gunman("a1", _pistol(), plain)
    s = state_terms(session_of(a1, gunman("b1", side="b"), template=RAW_HEROIC),
                    _terms(True))
    s = issue_clips(state_calibres(s, "a1", (WeaponCalibre(_gid(s), COLT),)))
    s = _charge(s, 2, source=_pid(s, "Zapper"))
    assert spent_charges(s, "a1")[_pid(s, "Zapper")] == 2
    assert rounds_left(s, "a1", _gid(s)) == 6


def test_another_mans_shots_come_out_of_the_same_clip():
    """b1 holds a1's Colt (Peter's ruling 2026-12-08: a Real Weapon is an
    object anyone may use) and fires it under its `held_gear.held_id`: the
    rounds leave the clip in that gun, and both men read what is left."""
    from kirby_combat.held_gear import held_id
    from kirby_combat.weapons import accessible_foci, move_weapon

    s = _fight(charges=SIX_IN_TWO_CLIPS)          # a1 carries a spare
    pid, gid, colt_purchase = _pid(s, "Colt"), _gid(s), _colt(s)
    pool = charge_pool(colt_purchase)[0]
    colt = next(w for w in accessible_foci(s.combatants["a1"]) if w.name == "Colt")
    s = move_weapon(s, colt, by_id="b1", cause="pick_up", holder_id="b1", position=None)
    s = _charge(s, 2, who="b1", source=held_id("a1", pid))
    assert rounds_left(s, "a1", gid) == 4
    assert spent_charges(s, "b1")[held_id("a1", pool)] == 2
    assert spent_charges(s, "a1")[pool] == 2
    # Spares are the HOLDER's: a1 carries one, b1 none.
    assert ammunition_of(s, "a1", colt_purchase).spare_clips == 0
