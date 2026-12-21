"""`PhaseSituation.declarable_ids`: every id a declaration may name as it stands (plan 3 Task 19a,
finding O4).

An offer that carries a choice (a Multipower split, a Variable Effect's characteristics) is a door,
not an answer: the bare id is refused (`validate_choice`, "the offer names no choice") and only a
completion is taken. ``action_ids`` lists the menu's offers, doors included, so a consumer that
served it as "what you may declare" served ids the engine refuses. ``declarable_ids`` is the
engine's list of what it accepts as it stands: each offer that names no choice, and each answer the
engine suggests for one that does (a split's presets, `split_view`). A choice with no suggested
answers (a Variable Effect) is answered by completing its offer, so it has none here.
"""
from __future__ import annotations

from dataclasses import replace

from kirby_dice import RandomRoller

from kirby_combat.framework import split_view
from kirby_combat.hero_view import HeroCombatant
from kirby_combat.loop import FightGuards, capture_situation, validate_choice
from kirby_combat.side import Side
from tests.corpus import require_authored
from tests.loop.conftest import encounter_of, fighter
from tests.test_split_offer import _merrick, _splits

GUARDS = FightGuards(max_turns=20, stalemate_after=40)


def _ravel_opening():
    ravel = replace(HeroCombatant.from_build(require_authored("Ravel"), id="ravel"),
                    side=Side.named("heroes"))
    bokor = replace(HeroCombatant.from_build(require_authored("Bokor"), id="bokor"),
                    side=Side.named("villains"))
    situation = capture_situation(encounter_of(ravel, bokor), roller=RandomRoller(seed=10),
                                  guards=GUARDS)
    assert situation is not None and situation.opening
    return situation


def test_every_declarable_id_of_an_opening_is_accepted():
    situation = _ravel_opening()
    assert situation.declarable_ids, "the opening offers nothing to declare"
    for action_id in situation.declarable_ids:
        validate_choice(action_id, situation.menu)


def test_an_opening_declares_its_presets_not_its_bare_split():
    situation = _ravel_opening()
    [offer] = situation.menu
    assert offer.action_id not in situation.declarable_ids
    assert situation.declarable_ids == [p.action_id for p in split_view(offer).presets]


def test_a_resplit_declares_its_presets():
    [offer] = _splits(_merrick())
    view = split_view(offer)
    assert view.presets
    for preset in view.presets:
        validate_choice(preset.action_id, [offer])


def test_a_plain_page_declares_its_offers():
    """A page with no choice on it: ``declarable_ids`` is ``action_ids``."""
    enc = encounter_of(fighter("a", side=Side.named("x")), fighter("b", side=Side.named("y")))
    situation = capture_situation(enc, roller=RandomRoller(seed=2), guards=GUARDS)
    assert situation is not None
    assert all(o.choice is None for o in situation.menu)
    assert situation.declarable_ids == situation.action_ids
    for action_id in situation.declarable_ids:
        validate_choice(action_id, situation.menu)
