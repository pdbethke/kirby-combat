"""A tactic's first step must NAME the action it wants.

THE DEFECT THIS PINS. Four tactics in the catalogue asked for one action
in `kind` and a different one in `notes`:

    PlanStep(kind="move",
             notes="Choose move_to_cover from the action menu...")

`TacticChooser` matches a plan's first step against the menu BY KIND and
takes `by_kind[kind][0]`. It never reads `notes` --- that prose was
written for a chooser that reads text, and against a kind-matching seat
it is a comment.

So a tactic that wanted COVER got whatever the first `move` offer
happened to be. On the O.K. Corral that was "close on the nearest enemy",
from two metres away, every Phase: `fight_from_cover` (priority 40)
outranks `sustained_fire`, so the three ARMED Cowboys walked at Wyatt
Earp for the whole fight and never fired a shot. The Earps won 4-0 and
the result line read like a clean doctrinal victory. It took a
play-by-play to notice that three of the five men on the losing side
never took their guns out.

The fix is not to teach the chooser to read prose. It is for the step to
say what it means --- `move_to_cover` and `attack_construct` are real
kinds. When the wanted kind is absent from the menu the chooser falls
through to the next tactic, which is the right answer: no cover to take
means take the shot instead.
"""
from __future__ import annotations

import re

import pytest

from kirby_combat.enumeration import ALL_ACTION_KINDS
from kirby_combat.models import AttackPower
from kirby_combat.tactics.base import Situation
from kirby_combat.tactics.library import all_tactics

#: Notes may DESCRIBE the step's action; they must not send the reader to
#: a different one. These are the phrasings that did.
_REDIRECT = re.compile(
    r"choose\s+(?:the\s+)?([a-z_]+(?::[a-z_]+)?)\s+"
    r"(?:from the action menu|action)",
    re.IGNORECASE,
)


def _gun(name="Colt", xmlid="RKA", range_m=100.0):
    return AttackPower(
        xmlid=xmlid, name=name, damage_dice=2, half_die=False, plus_one=False,
        damage_type="killing", defense_type="pd", range_m=range_m,
        uses_str=False, str_min=10, armor_piercing=0, penetrating=0,
        increased_stun_mult=0, is_ranged=range_m > 0, reduced_penetration=False, reduced_by_range=False, weapon_reach_m=0.0, line_of_sight=False)


class _Fighter:
    """The least an actor can be and still let every tactic execute."""

    def __init__(self, cid):
        self.id = cid
        self.attacks = [_gun(), _gun("Fists", "STR", 0.0)]
        self.current_stun = 20
        self.max_stun = 30
        self.current_body = 10
        self.max_body = 10
        self.current_end = 20
        self.is_ko = False


def _situation():
    return Situation(
        actor=_Fighter("actor"),
        allies=[_Fighter("ally")],
        enemies=[_Fighter("mark"), _Fighter("other")], menu_targets=frozenset(),
    )


def _plans():
    """Every tactic that can execute, with its plan. A tactic that raises
    on this deliberately-minimal situation is skipped rather than failed
    --- this test is about what the steps SAY, not about coverage."""
    from contextlib import ExitStack
    from unittest import mock

    situation = _situation()
    # THE STUBS' GUNS ARE IN SIGHT. `_Fighter` has no build, so it owns no
    # Focus for `weapons.attacks_in_sight` to see, and the tactics that ask
    # whether an enemy is armed raised here and dropped out of this file
    # without a word (2026-11-28). Patched only while the plans are made.
    with ExitStack() as patches:
        for module in ("disarm_the_armed", "grab_the_gun_arm"):
            patches.enter_context(mock.patch(
                f"kirby_combat.tactics.catalog.{module}.attacks_in_sight",
                lambda man: list(getattr(man, "attacks", []))))
        plans = []
        for tactic in all_tactics():
            for where in (situation, _situation_with_cover()):
                try:
                    plans.append((tactic, tactic.execute(where)))
                    break
                except Exception:                        # pragma: no cover
                    continue
    yield from plans


def _situation_with_cover():
    """The same men on a map, with a low wall between the actor and his
    mark: `sustained_fire` plans only against a man behind cover (0.33),
    and on the map-less situation above it would raise and silently drop
    out of this file's parametrisation."""
    from types import SimpleNamespace

    from kirby_world.scene import (
        AmbientConditions, Position, Scene, SceneBounds, Surface, Wall,
    )

    scene = Scene(
        id="field", name="field", bounds=SceneBounds(-50.0, -50.0, 0.0, 80.0, 80.0, 20.0),
        surfaces=[Surface(id="g", name="g",
                          polygon_xy=[(-50, -50), (80, -50), (80, 80), (-50, 80)],
                          elevation_m=0.0, surface_type="ground", cover_level=0)],
        walls=[Wall(id="w", name="w",
                    segment=(Position(9.0, -3.0, 0.0), Position(9.0, 3.0, 0.0)),
                    height_m=1.0, blocks_los=False, blocks_movement=True,
                    cover_level=2)],
        hazards=[], ambient=AmbientConditions(light_level=4),
        combatant_positions={"actor": Position(0.0, 0.0, 0.0),
                             "ally": Position(0.0, 2.0, 0.0),
                             "mark": Position(10.0, 0.0, 0.0),
                             "other": Position(0.0, 20.0, 0.0)})
    base = _situation()
    return Situation(actor=base.actor, allies=base.allies, enemies=base.enemies,
                     distances_m={"mark": 10.0, "other": 20.0},
                     session=SimpleNamespace(scene=scene), menu_targets=frozenset())


_PLANS = list(_plans())
_IDS = [t.name for t, _p in _PLANS]


@pytest.mark.parametrize("tactic,plan", _PLANS, ids=_IDS)
def test_no_step_sends_the_reader_to_another_action(tactic, plan):
    for step in plan.steps or []:
        match = _REDIRECT.search(step.notes or "")
        if not match:
            continue
        # NO SPLITTING ON THE COLON. "move:cover" and "attack:construct"
        # are action-ID syntax for ids that never existed, and treating
        # them as "move" and "attack" is exactly the reading that let both
        # slip through: the prefix matched the step's kind, so the step
        # looked consistent while asking for something else.
        assert match.group(1) == step.kind, (
            f"{tactic.name}: step kind is {step.kind!r} but its notes tell "
            f"the reader to choose {match.group(1)!r}. The chooser matches "
            f"on kind and never reads notes, so this step gets an arbitrary "
            f"{step.kind!r} offer instead."
        )


#: Two tactics emit `kind="wait"`, which `ALL_ACTION_KINDS` does not
#: contain and no menu can offer, so both are INERT: they outrank their
#: juniors, fall through every time, and have never once been chosen.
#:
#: NOT FIXED HERE, and not because it is hard. Both mean "hold, then abort
#: when someone swings" --- a two-part intention the plan format cannot
#: express as one kind. Mapping them to the nearest real kinds (`dodge`,
#: `block`) would make them fire, and at priorities 52 and 48, in any
#: fight where the enemy has guns, EVERY fighter would dodge or block
#: every Phase and nobody would shoot. That is the same defect this file
#: is about, moved one tactic over.
#:
#: The real repair is either an abort-aware step kind or a priority pass,
#: and it wants its own change. Listed rather than skipped so the count is
#: visible: two of twenty tactics are dead weight in the ordering.
_INERT_BY_DESIGN_DECISION = {"abort_to_block", "dodge_under_fire"}


@pytest.mark.parametrize("tactic,plan", _PLANS, ids=_IDS)
def test_every_step_kind_is_a_real_action_kind(tactic, plan):
    """A step naming a kind nothing enumerates can never match, so the
    tactic is dead weight in the ordering --- it outranks its juniors and
    then always falls through."""
    if tactic.name in _INERT_BY_DESIGN_DECISION:
        pytest.xfail(f"{tactic.name} emits 'wait', which is not an action "
                     f"kind -- see _INERT_BY_DESIGN_DECISION")
    # THE ABORT MENU'S KINDS ARE REAL TOO. Out of turn, the menu is
    # `loop.reactions.Reaction` (``no_abort``, ``dodge``, ``block``, ...),
    # resolved by the reaction door and not the registry, so they are not
    # in ALL_ACTION_KINDS; `abort_or_stand` names them.
    from kirby_combat.loop.reactions import Reaction

    kinds = ALL_ACTION_KINDS | {r.value for r in Reaction}
    for step in plan.steps or []:
        assert step.kind in kinds, (
            f"{tactic.name}: step kind {step.kind!r} is not in "
            f"ALL_ACTION_KINDS, so no menu can ever satisfy it"
        )


def test_the_inert_list_has_not_quietly_grown():
    """An allowlist that absorbs new entries stops being a record of two
    known gaps and becomes permission. Pinned at two."""
    assert _INERT_BY_DESIGN_DECISION == {"abort_to_block", "dodge_under_fire"}


def test_the_catalogue_actually_loaded():
    """Guards the guard: an empty registry would pass everything above."""
    assert len(_PLANS) >= 8
