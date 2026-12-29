"""Two sides stop shooting each other to face a third (`kirby_combat.truce`).

HERO has no truce rule. Peter's rulings, 2026-11-30, after a lone villain
walked onto the O.K. Corral lot and beat the Earps and the Cowboys in every
fight while they went on shooting each other ("the earps and the cowboys
realize that they need to team up or die anyway"):

* ANY man may call a truce, as free speech: a Zero Phase Action.
* EACH MAN ACCEPTS FOR HIMSELF, on his own Phase. The truce holds only
  between men who are in it (the one who called it, and each who
  accepted); a man who has not accepted is still everybody's enemy.

Before this the engine had no way for two sides to stop being enemies
(`Side.hostile_to`: any two different sides that are not neutral).
"""
from __future__ import annotations

from conftest import fighter, session_of  # tests/loop/conftest.py

from kirby_combat.action_time import ActionTime, time_of
from kirby_combat.loop.registry import resolve_chosen
from kirby_combat.roster import Roster
from kirby_combat.side import Side
from kirby_combat.truce import ACCEPT, OFFER, truce_offers

LAW, COW = Side.named("law"), Side.named("cowboys")


def _fight():
    return session_of(
        fighter("wyatt", side=LAW), fighter("virgil", side=LAW),
        fighter("billy", side=COW), fighter("frank", side=COW),
        fighter("drago"),                      # a side of his own
    )


def _say(session, who, kind, side):
    offers = {a.action_id: a for a in truce_offers(session, session.combatants[who])}
    action = offers[f"{kind}:{side.id}"]
    return resolve_chosen(session, session.combatants[who], action,
                          template=session.template, roller=None).session


def _enemies(session, who):
    return sorted(c.id for c in Roster(session).enemies_of(session.combatants[who]))


def test_anyone_may_call_a_truce_to_any_side_against_him():
    session = _fight()
    ids = {a.action_id for a in truce_offers(session, session.combatants["wyatt"])}
    assert f"{OFFER}:{COW.id}" in ids
    assert f"{OFFER}:{Side.solo('drago').id}" in ids
    assert not any(i.startswith(ACCEPT) for i in ids), "nobody has offered him one"


def test_calling_it_is_free_speech():
    session = _fight()
    offer = next(a for a in truce_offers(session, session.combatants["wyatt"])
                 if a.action_id == f"{OFFER}:{COW.id}")
    assert time_of(offer) is ActionTime.ZERO


def test_the_truce_holds_only_between_the_men_in_it():
    session = _say(_fight(), "wyatt", OFFER, COW)
    # Called but not yet answered: nothing has changed.
    assert _enemies(session, "wyatt") == ["billy", "drago", "frank"]

    session = _say(session, "billy", ACCEPT, LAW)
    assert _enemies(session, "wyatt") == ["drago", "frank"]
    assert _enemies(session, "billy") == ["drago", "virgil"], (
        "Virgil never called or accepted it: he is still Billy's enemy")
    assert _enemies(session, "frank") == ["drago", "virgil", "wyatt"]


def test_a_man_is_offered_the_truce_his_enemies_called():
    session = _say(_fight(), "wyatt", OFFER, COW)
    billy = {a.action_id for a in truce_offers(session, session.combatants["billy"])}
    assert f"{ACCEPT}:{LAW.id}" in billy
    session = _say(session, "billy", ACCEPT, LAW)
    billy = {a.action_id for a in truce_offers(session, session.combatants["billy"])}
    assert f"{ACCEPT}:{LAW.id}" not in billy, "he is already in it"
    assert f"{OFFER}:{LAW.id}" not in billy


def test_a_truce_is_on_the_log():
    session = _say(_say(_fight(), "wyatt", OFFER, COW), "billy", ACCEPT, LAW)
    said = [(e.kind, e.combatant_id) for e in session.event_log
            if e.kind in ("TruceOffered", "TruceAccepted")]
    assert said == [("TruceOffered", "wyatt"), ("TruceAccepted", "billy")]


def test_the_fight_is_over_when_nobody_standing_is_anybody_s_enemy():
    from dataclasses import replace

    from kirby_combat.ending import StopKind, condition_for

    session = _say(_say(_fight(), "wyatt", OFFER, COW), "billy", ACCEPT, LAW)
    for gone in ("virgil", "frank", "drago"):
        man = session.combatants[gone]
        session.combatants[gone] = replace(man, state=replace(man.state, current_stun=0))
    verdict = Roster(session).decide(condition_for(StopKind.LAST_SIDE_STANDING))
    assert verdict.over
    assert verdict.winner is None, "two sides stood: neither won alone"
    assert set(verdict.together) == {LAW, COW}


def test_the_page_says_who_he_is_at_truce_with_and_who_called_one():
    from kirby_combat.truce import truce_lines

    session = _say(_fight(), "wyatt", OFFER, COW)
    billy = truce_lines(session, session.combatants["billy"])
    assert any("wyatt" in line and "called a truce" in line for line in billy), billy

    session = _say(session, "billy", ACCEPT, LAW)
    wyatt = truce_lines(session, session.combatants["wyatt"])
    assert any("At truce with" in line and "billy" in line for line in wyatt), wyatt
    assert truce_lines(session, session.combatants["drago"]) == []


def test_the_offer_says_who_is_in_it_and_who_is_not():
    """A model accepted Tom McLaury's truce because it "stops Frank from
    shooting at us"; Frank never accepted, so he was still their enemy
    (Opus run, 2026-11-30). The offer names both lists."""
    session = _say(_fight(), "billy", OFFER, LAW)
    accept = next(a for a in truce_offers(session, session.combatants["wyatt"])
                  if a.kind == ACCEPT)
    in_it, _, out_of_it = accept.summary.partition("Not in it")
    assert "In it: billy" in in_it and "frank" not in in_it
    assert "frank" in out_of_it
    assert "virgil" in out_of_it, "his own side's men not in it are named too"


# ---- Breaking it (Peter, 2026-11-30: an attack on a partner is offered like
# any other attack, and it ends the WHOLE truce for everyone in it) ----

def _menu(session, who):
    from kirby_combat.loop.run import _situation_for

    return _situation_for(session, who).menu


def _at_truce():
    return _say(_say(_say(_fight(), "wyatt", OFFER, COW), "billy", ACCEPT, LAW),
                "virgil", ACCEPT, COW)


def test_he_may_still_shoot_his_partner_and_the_offer_says_what_it_breaks():
    session = _at_truce()
    at_billy = [a for a in _menu(session, "wyatt")
                if a.kind == "attack" and a.target_id == "billy"]
    assert at_billy, "betrayal is on the menu like any attack"
    assert all("BREAKS THE TRUCE" in a.summary for a in at_billy)
    # Only attacks: nothing else is offered against a partner.
    assert not [a for a in _menu(session, "wyatt")
                if a.target_id == "billy" and a.kind in ("move", "move_strike_toward")]


def test_he_is_still_not_his_partner_s_enemy_until_he_shoots():
    session = _at_truce()
    assert _enemies(session, "wyatt") == ["drago", "frank"]


def test_shooting_a_partner_ends_the_truce_for_everyone_in_it():
    from kirby_combat.truce import break_if_betrayal

    session = _at_truce()
    shot = next(a for a in _menu(session, "wyatt")
                if a.kind == "attack" and a.target_id == "billy")
    session = break_if_betrayal(session, session.combatants["wyatt"], shot)
    assert [e.kind for e in session.event_log][-1] == "TruceBroken"
    assert _enemies(session, "wyatt") == ["billy", "drago", "frank"]
    assert _enemies(session, "virgil") == ["billy", "drago", "frank"], (
        "Virgil did not fire, but the whole truce is gone")


def test_a_shot_at_an_enemy_breaks_nothing():
    from kirby_combat.truce import break_if_betrayal

    session = _at_truce()
    shot = next(a for a in _menu(session, "wyatt")
                if a.kind == "attack" and a.target_id == "drago")
    assert break_if_betrayal(session, session.combatants["wyatt"], shot) is session


def test_the_page_says_a_truce_holds_only_while_it_is_kept():
    from kirby_combat.truce import truce_lines

    session = _at_truce()
    assert any("only while" in line for line in truce_lines(session, session.combatants["wyatt"]))


def test_doctrine_never_breaks_a_truce():
    """Doctrine never calls or accepts a truce, so it does not break one
    either: betrayal is a judgement for whoever made the truce (a model
    seat). Found when a model run's service went down and doctrine, taking
    over Wyatt's seat, shot the man he had agreed a truce with (2026-11-30)."""
    from kirby_combat.loop import TacticChooser
    from kirby_combat.loop.run import _situation_for

    from dataclasses import replace

    session = _at_truce()
    # Nobody left to shoot but his truce partner: the case that broke it.
    for gone in ("frank", "drago"):
        man = session.combatants[gone]
        session.combatants[gone] = replace(man, state=replace(man.state, current_stun=0))
    situation = _situation_for(session, "wyatt")
    assert any(a.target_id == "billy" for a in situation.menu), "betrayal is on his menu"
    picked = TacticChooser().choose(situation)
    assert ":billy" not in picked, picked


# ---- Attacking takes your own offer back (Peter, 2026-12-29: "attacking
# cancels truce"). PowerLad called a truce, fought on for eight Turns, and
# Ravel then accepted the offer that was still standing ----

def _step(session, who, action_id):
    """One real Phase: ``who`` takes ``action_id`` through the loop's own door."""
    from dataclasses import replace

    from kirby_combat.encounter import Encounter
    from kirby_combat.loop import FightGuards, run_guarded_phase
    from kirby_dice import RandomRoller

    class Picks:
        def choose(self, situation):
            if situation.actor.id == who and action_id in {a.action_id for a in situation.menu}:
                return action_id
            return next(a.action_id for a in situation.menu
                        if a.kind in ("dodge", "no_reaction", "keep_holding"))

    enc = Encounter(id="e", turn=1, segment=12, sessions=[replace(session)])
    for _ in range(12):
        done = run_guarded_phase(enc, Picks(), roller=RandomRoller(seed=3),
                                 guards=FightGuards(max_turns=20, stalemate_after=40),
                                 on_unresolvable="raise", campaign=None)
        enc = done.encounter
        if done.actor_id == who:
            return enc.sessions[0]
    raise AssertionError(f"{who} never acted")


def _shot(session, who, at):
    return next(a for a in _menu(session, who) if a.kind == "attack" and a.target_id == at)


def _ids(session, who):
    return {a.action_id for a in truce_offers(session, session.combatants[who])}


def test_attacking_a_side_takes_back_his_own_open_offer_to_it():
    session = _say(_fight(), "wyatt", OFFER, COW)
    session = _step(session, "wyatt", _shot(session, "wyatt", "billy").action_id)
    kinds = [e.kind for e in session.event_log]
    assert kinds.index("TruceWithdrawn") < kinds.index("ActionDeclared"), (
        "before the attack resolves, as a broken truce ends")
    for cowboy in ("billy", "frank"):
        assert f"{ACCEPT}:{LAW.id}" not in _ids(session, cowboy), "nothing left to accept"
    assert f"{OFFER}:{COW.id}" in _ids(session, "wyatt"), "he may call another"


def test_attacking_somebody_else_leaves_his_offer_standing():
    session = _say(_fight(), "wyatt", OFFER, COW)
    session = _step(session, "wyatt", _shot(session, "wyatt", "drago").action_id)
    assert f"{ACCEPT}:{LAW.id}" in _ids(session, "billy")


def test_each_caller_takes_back_only_his_own_offer():
    session = _say(_say(_fight(), "wyatt", OFFER, COW), "virgil", OFFER, COW)
    session = _step(session, "wyatt", _shot(session, "wyatt", "billy").action_id)
    session = _say(session, "billy", ACCEPT, LAW)
    assert "virgil" not in _enemies(session, "billy"), "Virgil's offer stood"
    assert "wyatt" in _enemies(session, "billy"), "Wyatt took his back"


def test_an_accepted_truce_is_untouched_by_a_shot_at_a_man_who_never_took_it():
    """The 2026-11-30 ruling: Frank did not accept, so he is still an enemy,
    and shooting him breaks nothing with Billy, who did."""
    session = _say(_say(_fight(), "wyatt", OFFER, COW), "billy", ACCEPT, LAW)
    session = _step(session, "wyatt", _shot(session, "wyatt", "frank").action_id)
    assert not {"TruceWithdrawn", "TruceBroken"} & {e.kind for e in session.event_log}
    assert "billy" not in _enemies(session, "wyatt")


def test_the_caller_is_told_an_attack_takes_his_offer_back():
    from kirby_combat.truce import truce_lines

    session = _say(_fight(), "wyatt", OFFER, COW)
    mine = truce_lines(session, session.combatants["wyatt"])
    assert any("takes your offer back" in line for line in mine), mine
