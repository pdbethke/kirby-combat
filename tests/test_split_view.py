"""`split_view`: what a Multipower split offer carries, as plain typed data.

An offer whose ``choice`` is a `SplitChoice` (the opening
``opening_split:<fw>:split``, a re-split ``reallocate_slots:<fw>:split``) is
answered by completing it with points per slot (6E1 p.402-404). A player
cannot write that answer without what the engine knows about the offer: the
reserve, each slot's priced ladder and its words, the split in force, and
the presets with their complete answers. kirby-api serialized it in
`split_out.split_block`; the view of the engine's own offer belongs beside
`SplitChoice`, and the wire model stays in the contracts.

Ported from kirby-api's `tests/combat/test_split_block.py` and
`test_opening_split.py` (the parts about the block, not the routes).
"""
from __future__ import annotations

from dataclasses import FrozenInstanceError, replace

import pytest
from kirby_dice import RandomRoller

from kirby_combat.enumeration import LegalAction
from kirby_combat.framework import (
    Preset,
    SlotTerms,
    SplitChoice,
    SplitPresetView,
    SplitSlotView,
    SplitStepView,
    SplitView,
    UnpricedSlot,
    share_of,
    split_view,
)
from kirby_combat.hero_view import HeroCombatant
from kirby_combat.loop import FightGuards, capture_situation, validate_choice
from kirby_combat.loop.chooser import complete_choice
from kirby_combat.side import Side
from tests.corpus import require_authored
from tests.loop.conftest import encounter_of
from tests.test_split_offer import _merrick, _splits


def _expected(offer) -> SplitView:
    """The view, spelled from the engine's own objects."""
    choice = offer.choice
    return SplitView(
        framework_id=choice.framework_id,
        reserve=choice.reserve,
        slots=tuple(SplitSlotView(
            slot_id=s.slot_id, name=s.name, variable=s.variable,
            max_points=s.max_points,
            current_points=(share_of(choice.current, s.slot_id, choice.framework_id)
                            if choice.current else None),
            steps=tuple(SplitStepView(points=p, display=d)
                        for p, d in zip(s.steps, s.displays, strict=True)),
        ) for s in choice.slots),
        presets=tuple(SplitPresetView(
            name=p.name, effect_text=p.effect_text, standing=p.standing,
            standard=p.standard, points=dict(p.points),
            action_id=complete_choice(offer, p.points),
        ) for p in choice.presets),
    )


def _opening():
    ravel = replace(HeroCombatant.from_build(require_authored("Ravel"), id="ravel"),
                    side=Side.named("heroes"))
    bokor = replace(HeroCombatant.from_build(require_authored("Bokor"), id="bokor"),
                    side=Side.named("villains"))
    situation = capture_situation(encounter_of(ravel, bokor), roller=RandomRoller(seed=10),
                                  guards=FightGuards(max_turns=20, stalemate_after=40))
    assert situation is not None and situation.opening
    [offer] = situation.menu
    return offer


def test_the_opening_shows_its_split_with_nothing_in_force():
    offer = _opening()

    view = split_view(offer)

    assert view == _expected(offer)
    # Before the opening nothing is in force (`split_menu.opening_offer`:
    # current {}), and "no split stated yet" is not "every slot off".
    assert offer.choice.current == {}
    assert [s.current_points for s in view.slots] == [None] * len(view.slots)


def test_a_resplit_shows_the_split_in_force_and_each_rung():
    [offer] = _splits(_merrick())

    view = split_view(offer)

    assert view == _expected(offer)
    assert view.reserve == 60
    assert {s.slot_id: s.current_points for s in view.slots} == {
        "bolt": 60, "wind": 0, "wall": 0}
    bolt = next(s for s in view.slots if s.slot_id == "bolt")
    assert bolt.steps[0] == SplitStepView(points=0, display="")
    assert len(bolt.steps) > 2
    wall = next(s for s in view.slots if s.slot_id == "wall")
    assert wall.variable is False and [st.points for st in wall.steps] == [0, 45]
    assert [p.name for p in view.presets] == [p.name for p in offer.choice.presets]


def test_every_presets_answer_is_one_the_offer_accepts():
    for offer in (_opening(), _splits(_merrick())[0]):
        view = split_view(offer)
        assert view.presets
        for preset in view.presets:
            assert validate_choice(preset.action_id, [offer]).action_id == preset.action_id


def test_an_offer_without_a_split_has_no_view():
    hero = _merrick()
    from kirby_combat.enumeration import enumerate_actions
    from kirby_combat.sight import Sight
    from tests.loop.conftest import fighter

    menu = enumerate_actions(hero, [fighter("foe", side=Side.named("villains"))],
                             sight=Sight.unobstructed())
    others = [a for a in menu if a.kind != "reallocate"]
    assert others
    assert all(split_view(a) is None for a in others)


def test_the_view_is_frozen():
    view = split_view(_splits(_merrick())[0])
    with pytest.raises(FrozenInstanceError):
        view.reserve = 0  # type: ignore[misc]


def test_a_slot_with_no_priced_ladder_is_an_engine_defect_not_an_empty_one():
    """The engine builds its split offers from a PRICED view; an unpriced
    slot has no rungs to show and is not shown as having none."""
    choice = SplitChoice(
        framework_id="fw", reserve=30,
        slots=(SlotTerms("s", "Dial", True, 30, None, None),),
        current={}, presets=(Preset("All in Dial", {"s": 30}, "Dial", False, False),),
    )
    offer = LegalAction(action_id="opening_split:fw:split", kind="opening_split",
                        target_id=None, power_xmlid=None, power_name=None,
                        summary="Open", choice=choice)

    with pytest.raises(UnpricedSlot, match="'s'"):
        split_view(offer)


def test_a_split_in_force_that_misses_a_slot_is_refused_by_name():
    """Once a split is in force it names every slot (off at 0): a slot it
    does not name is the split and the build disagreeing (`share_of`)."""
    choice = SplitChoice(
        framework_id="fw", reserve=30,
        slots=(SlotTerms("s", "Dial", True, 30, (0, 30), ("", "Dial")),
               SlotTerms("t", "Knob", True, 30, (0, 30), ("", "Knob"))),
        current={"s": 30}, presets=(),
    )
    offer = LegalAction(action_id="reallocate_slots:fw:split", kind="reallocate",
                        target_id=None, power_xmlid=None, power_name=None,
                        summary="Re-split", choice=choice)

    with pytest.raises(KeyError, match="'t'"):
        split_view(offer)
