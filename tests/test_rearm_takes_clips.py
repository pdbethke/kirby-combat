"""`rearm` takes the clip moves (realistic ammunition, kirby-combat 0.47.0).

A man with a dry gun, a free hand and nothing to fire used to do nothing about
ammunition lying about. Seams through `TacticChooser` on the menu the loop
builds (as `test_holster_and_reload`'s shotgun case): reload and draw first,
and only with neither on the menu, take clips off a downed man (6E1 p.369 for
clips), pick one up, or unload a gun that is not his. The take / pick-up /
unload timings are the engine's CALLs, for Peter to check.
"""
from __future__ import annotations

import pytest

from kirby_combat.ammunition import PICK_UP_CLIP, TAKE_CLIPS, UNLOAD, Clip
from kirby_combat.grips import HOLSTERED, RIGHT
from kirby_combat.loop.chooser import TacticChooser
from kirby_combat.loop.run import _situation_for
from tests.test_clip_moves import COLT, ONE, _down, _fight, _fire

DRAWS = ("draw_weapon", "fast_draw_weapon")


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _dry(**kw):
    """doc's one-shot Colt, fired empty; the cowboy (side b) still stands."""
    kw.setdefault("cowboy_guns", ())
    return _fire(_fight(charges=ONE, **kw), "doc", "Colt")


def _choose(session):
    return TacticChooser().choose(_situation_for(session, "doc"))


def test_dry_gun_takes_clips_off_the_downed_enemy():
    s = _dry(carried={"cowboy": [Clip("slug", COLT, 1, 1)]})
    s = _down(s, "cowboy")
    assert _choose(s).startswith(f"{TAKE_CLIPS}:cowboy"), _choose(s)


def test_dry_gun_picks_up_a_clip():
    s = _dry(placed=[([Clip("loose", COLT, 1, 1)], None)])
    assert _choose(s).startswith(f"{PICK_UP_CLIP}:loose"), _choose(s)


def test_dry_gun_unloads_a_dropped_gun():
    s = _dry(cowboy_guns=(("Coach Gun", COLT),))
    s = _down(s, "cowboy")
    assert _choose(s).startswith(f"{UNLOAD}:cowboy"), _choose(s)


def test_a_holstered_gun_beats_scavenging():
    s = _dry(doc_guns=(("Colt", COLT), ("Spare", COLT)),
             grips={"doc": {"Colt": RIGHT, "Spare": HOLSTERED}},
             carried={"cowboy": [Clip("slug", COLT, 1, 1)]})
    s = _down(s, "cowboy")
    picked = _choose(s)
    assert picked.startswith(DRAWS), picked
    assert not picked.startswith(TAKE_CLIPS)


def test_a_spare_clip_still_reloads_first():
    s = _dry(carried={"doc": [Clip("spare", COLT, 1, 1)], "cowboy": [Clip("slug", COLT, 1, 1)]})
    s = _down(s, "cowboy")
    assert _choose(s).startswith("reload"), _choose(s)
