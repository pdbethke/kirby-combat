"""Reallocating a Multipower is a Zero Phase Action, once a Phase.

6E1 p.408: redistributing a Multipower's reserve is a Zero Phase Action, but
unless the GM allows otherwise only once a Phase.

The loop spent the whole Phase on it, so a man who switched slots never
fired the slot he switched to --- and a first-offer seat (kirby-api's
benchmark fight, 2026-10-26) had Bullet reallocate every Phase from Turn 4
to the cap, so the fight never ended.
"""
from __future__ import annotations

from conftest import encounter_of, fighter      # tests/loop/conftest.py
from kirby_combat.encounter import Encounter
from kirby_combat.loop import run_guarded_phase
from kirby_combat.side import Side
from kirby_combat.squads import KEEP_ORDERS
from kirby_dice import RandomRoller
from tests.guards import OUT_OF_REACH


def _framework():
    from kirby_combat.hero_view import SlotEffect, SlotStep
    from kirby_combat.models import FrameworkView, PricedSlotView

    return FrameworkView(
        framework_id="fw1", xmlid="MULTIPOWER", name="Tricks",
        kind="multipower", reserve_or_pool=45,
        slots=[PricedSlotView(
            slot_id=f"s{i}", name=f"s{i}", active_points=40, variable=False,
            kind="attack", attacks=(),
            steps=tuple(SlotStep(p, f"{p} pts", SlotEffect.nothing())
                        for p in (0, 40))) for i in (1, 2)],
    )


class Reallocates:
    """Reallocates whenever it may; otherwise the first offer."""

    def __init__(self):
        self.menus = []

    def give_orders(self, page):
        return KEEP_ORDERS

    def choose(self, situation):
        if getattr(situation, "out_of_turn", None) is not None:
            return situation.menu[0].action_id
        self.menus.append([a.kind for a in situation.menu])
        for a in situation.menu:
            if a.kind == "reallocate":
                return a.action_id
        return situation.menu[0].action_id


def _fight():
    from dataclasses import replace

    lad = fighter("lad", side=Side.named("heroes"), dex=30)
    # Opened with s1 up: a re-split is offered once the fight has a split.
    lad = replace(lad, state=replace(lad.state, slot_points={
        "fw1": {"s1": 40, "s2": 0}}))
    foe = fighter("foe", side=Side.named("villains"), dex=10)
    encounter = encounter_of(lad, foe)
    # Patched on the man in the fight: stating the terms puts the GM's ruling
    # on doubling on each combatant, which makes him a new object.
    lad = encounter.sessions[0].combatants["lad"]
    lad.framework_view = lambda: [_framework()]       # type: ignore[method-assign]
    # Both slots fixed: on at full or off, so the ladder is just off and on
    # (R10 reads the priced view, and the split's words come off it).
    lad.priced_framework = lambda fid: _framework()  # type: ignore[method-assign]
    return encounter


def test_a_reallocation_leaves_the_phase_his():
    chooser = Reallocates()
    first = run_guarded_phase(_fight(), chooser, roller=RandomRoller(seed=1),
                              on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)

    assert first.kind == "reallocate"
    assert not [e for e in first.events if e.kind == "PhaseSpent"]
    assert first.actor_id == "lad"


def test_the_same_phase_comes_back_without_the_offer_and_he_acts():
    chooser = Reallocates()
    first = run_guarded_phase(_fight(), chooser, roller=RandomRoller(seed=1),
                              on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)
    again = Encounter(id="e", turn=first.session.timeline.turn,
                      segment=first.session.timeline.segment,
                      sessions=[first.session])
    second = run_guarded_phase(again, chooser, roller=RandomRoller(seed=2),
                               on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)

    assert second.actor_id == "lad"
    assert "reallocate" in chooser.menus[0]
    assert "reallocate" not in chooser.menus[1]
    assert second.kind != "reallocate"
    assert [e for e in second.events if e.kind == "PhaseSpent"
            and e.combatant_id == "lad"]
