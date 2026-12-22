"""A Phase that ends before his read of the fight still ends the window
(final review M1).

`sight.rolled_perception` opened a new window only at his `FightRead`. A man
Stunned, recovering, held by a Presence Attack, lost in a Mental Illusion,
surrendered, off the board, or skipped because he was down or had Aborted,
spends his Phase before `read_the_fight` runs, so no `FightRead` is written
and the roll he made Phases earlier went on counting: an attack two Phases
later read it as his Surprise roll. 6E2 p.125 (paraphrased): finding him holds
only until the start of his next Phase.

Every Phase of his ends with exactly one `PhaseSpent` (`loop/run._mark_acted`,
the one door). A `PhaseSpent` with no `FightRead` of his since his previous
one is a Phase that began without a read, so its start closed the window.

Fixture: alice is Invisible, bob 1 m off (inside the Fringe, 6E1 p.240);
seed 7 finds her (`test_a_found_man_stays_found_until_his_next_phase`).
"""
from __future__ import annotations

from dataclasses import replace

from combat_fixtures import an_invisible_fighter_session
from fixtures.terms import terms_stated
from kirby_dice import RandomRoller

from kirby_combat.encounter import Encounter
from kirby_combat.loop.run import run_guarded_phase
from kirby_combat.session.apply import apply_event
from kirby_combat.session.events import ActionResolved, make_author_engine
from kirby_combat.session.parity import divergence
from kirby_combat.sight import Sight, rolled_perception
from kirby_combat.squads import KEEP_ORDERS
from tests.guards import OUT_OF_REACH

SEED = 7


class _Dodges:
    def give_orders(self, page):
        return KEEP_ORDERS

    def choose(self, situation):
        dodge = [a for a in situation.menu if a.kind == "dodge"]
        return (dodge[0] if dodge else situation.menu[0]).action_id


def _stun(encounter, who):
    s = encounter.sessions[0]
    s = apply_event(s, ActionResolved(
        id=f"stun-{len(s.event_log)}", session_id=s.id, sequence=len(s.event_log) + 1,
        timestamp=s.event_log[-1].timestamp, author=make_author_engine(),
        declaration_event_id="",
        result_payload={"kind": "attack", "target_id": who,
                        "status_changes": ["Stunned"]},
    ))
    return replace(encounter, sessions=[s])


def _until(encounter, roller, who, reason=None):
    """Run Phases until ``who`` spends one (with ``reason``, if named)."""
    for _ in range(40):
        out = run_guarded_phase(encounter, _Dodges(), roller=roller, on_unresolvable="raise",
                                guards=OUT_OF_REACH, campaign=None)
        encounter = out.encounter
        spent = [e.reason for e in out.events
                 if e.kind == "PhaseSpent" and e.combatant_id == who]
        if spent and (reason is None or reason in spent):
            return out
    raise AssertionError(f"{who} never spent a Phase ({reason})")


def _start():
    session = terms_stated(an_invisible_fighter_session(True))
    return Encounter(id="e", turn=1, segment=12, template=session.template,
                     sessions=[session])


def test_a_stunned_phase_ends_the_window():
    roller = RandomRoller(seed=SEED)
    out = _until(_start(), roller, "bob")
    # He found her at the top of that Phase, and it holds after he spent it.
    assert "alice" in rolled_perception(out.session, "bob")
    out = _until(_stun(out.encounter, "bob"), roller, "bob", reason="stunned")
    # His next Phase began (and went on recovering): the old roll is gone.
    assert rolled_perception(out.session, "bob") == {}
    assert Sight.for_session(out.session, "bob").rolled == {}
    assert divergence(out.session) == []


def test_the_roll_still_holds_until_then():
    roller = RandomRoller(seed=SEED)
    out = _until(_start(), roller, "bob")
    stunned = _stun(out.encounter, "bob")
    # Others act between his Phases; his roll still holds (re-review NEW-1).
    for _ in range(3):
        nxt = run_guarded_phase(stunned, _Dodges(), roller=roller, on_unresolvable="raise",
                                guards=OUT_OF_REACH, campaign=None)
        if any(e.kind == "PhaseSpent" and e.combatant_id == "bob" for e in nxt.events):
            break
        assert "alice" in rolled_perception(nxt.session, "bob")
        stunned = nxt.encounter
