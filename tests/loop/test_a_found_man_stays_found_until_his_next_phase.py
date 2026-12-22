"""The man he found stays found until his next Phase begins (6E2 p.125).

Re-review NEW-1 (fix round 2): `sight.rolled_perception` read the log after
his last `PhaseSpent`, so the roll stopped counting the moment his Phase was
spent. A Hold and a Haymaker both spend the Phase; their later menus (the Held
Action used out of turn, `loop/reactions.ask_holders`; the Haymaker landing,
`actions/haymaker.land_due`) then found nobody: the Held attack at the
Invisible man he had found was gone, and the Haymaker never landed ("the
attack was no longer there to make").

6E2 p.125 (paraphrased): the benefit of finding him lasts until the beginning
of the character's next Phase. The window now runs from the top of the Phase
the roll was made in (his `FightRead`, rolled there every Phase) to the top of
his next one.

Fixture: alice is Invisible (Sight Group, Persistent), bob 1 m off, inside the
Fringe (6E1 p.240); carol, alice's friend, 10 m off. Seed 7 finds her.
"""
from __future__ import annotations

from combat_fixtures import an_invisible_fighter_session
from fixtures.terms import terms_stated
from kirby_dice import RandomRoller

from kirby_combat.encounter import Encounter
from kirby_combat.enumeration import _MOVEMENT_ACTION_KINDS
from kirby_combat.loop.run import run_guarded_phase
from kirby_combat.session.parity import divergence
from tests.guards import OUT_OF_REACH

SEED = 7


class Seat:
    """Bob takes ``opening`` at his own Phase; out of turn he uses a Held
    attack at alice if one is offered. Everyone else Dodges."""

    def __init__(self, opening: str):
        self.opening = opening
        self.held_menus: list[list[str]] = []

    def give_orders(self, page):
        return None

    def choose(self, sit):
        out_of_turn = getattr(sit, "out_of_turn", None)
        if sit.actor.id == "bob" and out_of_turn:
            at_her = [a for a in sit.menu if a.target_id == "alice"
                      and not a.blind and a.kind not in _MOVEMENT_ACTION_KINDS]
            self.held_menus.append([a.kind for a in at_her])
            return (at_her[0] if at_her else sit.menu[0]).action_id
        if sit.actor.id == "bob":
            if self.opening == "hold":
                pick = [a for a in sit.menu if a.kind == "hold"]
            else:
                pick = [a for a in sit.menu
                        if a.kind == "haymaker" and a.target_id == "alice"]
            if pick:
                return pick[0].action_id
        if out_of_turn:
            return sit.menu[0].action_id
        dodge = [a for a in sit.menu if a.kind == "dodge"]
        return (dodge[0] if dodge else sit.menu[0]).action_id


def _fight(opening: str, phases: int = 6):
    session = terms_stated(an_invisible_fighter_session(True))
    seat = Seat(opening)
    encounter = Encounter(id="e", turn=1, segment=12, template=session.template,
                          sessions=[session])
    roller = RandomRoller(seed=SEED)
    for _ in range(phases):
        out = run_guarded_phase(encounter, seat, roller=roller, on_unresolvable="raise",
                                guards=OUT_OF_REACH, campaign=None)
        encounter = out.encounter
    return out.session, seat


def _found(session):
    return [e for e in session.event_log if e.kind == "PerceptionRolled"
            and e.combatant_id == "bob" and e.target_id == "alice"]


def test_he_found_her_on_this_seed():
    session, _ = _fight("hold")
    assert _found(session)[0].perceived_physical is True


def test_a_held_attack_at_the_man_he_found_is_still_offered():
    session, seat = _fight("hold")
    assert seat.held_menus, "his Held Action was never asked"
    assert seat.held_menus[0], "the man he found is gone from his Held menu"
    released = [e for e in session.event_log if e.kind == "HeldActionReleased"]
    assert released
    assert divergence(session) == []


def test_a_haymaker_lands_on_the_man_he_found():
    session, _ = _fight("haymaker")
    landings = [e.result_payload for e in session.event_log
                if getattr(e, "result_payload", None)
                and isinstance(e.result_payload, dict)
                and e.result_payload.get("kind") == "haymaker"
                and "landed" in e.result_payload]
    assert landings and landings[0]["landed"] is True, landings
    assert divergence(session) == []


def test_the_same_seed_gives_the_same_fight():
    first, _ = _fight("hold")
    again, _ = _fight("hold")

    def shape(s):
        return [(e.kind, getattr(e, "combatant_id", None)) for e in s.event_log]

    assert shape(first) == shape(again)
    assert [e.dice for e in _found(first)] == [e.dice for e in _found(again)]
