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

from kirby_combat.ammunition import (
    PICK_UP_CLIP, TAKE_CLIPS, UNLOAD, Calibre, Clip, guns_on, offer_fits_a_gun,
)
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


# -- only a clip that fits one of his guns ------------------------------------

ODD = Calibre(".50 BMG")  # fits nothing anyone here carries
CLIP_KINDS = (TAKE_CLIPS, PICK_UP_CLIP, UNLOAD)


def test_no_scavenging_a_clip_that_fits_none_of_his_guns():
    """Take, pick up and unload are all on his menu (the engine offers any
    clip), yet none yields a .45 clip: Rearm leaves them alone."""
    s = _dry(cowboy_guns=(("Coach Gun", ODD),),
             carried={"cowboy": [Clip("odd", ODD, 1, 1)]},
             placed=[([Clip("loose", ODD, 1, 1)], None)])
    s = _down(s, "cowboy")
    menu = {o.kind for o in _situation_for(s, "doc").menu}
    assert set(CLIP_KINDS) <= menu, menu
    assert not _choose(s).startswith(CLIP_KINDS), _choose(s)


def test_he_takes_from_the_man_whose_clips_fit():
    """Two men down; only the second carries a clip of his calibre."""
    s = _dry(rider=True, cowboy_guns=(("Odd Gun", ODD),), carried={"cowboy": [Clip("odd", ODD, 1, 1)],
                                  "rider": [Clip("slug", COLT, 1, 1)]})
    s = _down(_down(s, "cowboy"), "rider")
    assert _choose(s) == f"{TAKE_CLIPS}:rider", _choose(s)


def test_one_free_hand_still_picks_up_a_fitting_clip():
    """A one-hand gun in his hand leaves a free hand (the clip moves need
    one); a fitting clip on the ground is picked up."""
    s = _dry(grips={"doc": {"Colt": RIGHT}}, placed=[([Clip("loose", COLT, 1, 1)], None)])
    assert _choose(s).startswith(f"{PICK_UP_CLIP}:loose"), _choose(s)


def test_offer_fits_a_gun_reads_the_clip_not_the_summary():
    s = _dry(cowboy_guns=(("Odd Gun", ODD),),
             placed=[([Clip("mine", COLT, 1, 1), Clip("odd", ODD, 1, 1)], None)])
    offers = {o.action_id: o for o in _situation_for(s, "doc").menu if o.kind == PICK_UP_CLIP}
    assert offer_fits_a_gun(s, "doc", offers["pick_up_clip:mine"])
    assert not offer_fits_a_gun(s, "doc", offers["pick_up_clip:odd"])
    assert {c for _, c in guns_on(s, "doc")} == {COLT}


# -- the exact offer, not the first of its kind -------------------------------

def _listed(session, kind):
    return [o.action_id for o in _situation_for(session, "doc").menu if o.kind == kind]


def test_picks_up_the_fitting_clip_not_the_first():
    s = _dry(cowboy_guns=(("Odd Gun", ODD),),
             placed=[([Clip("odd", ODD, 1, 1), Clip("mine", COLT, 1, 1)], None)])
    assert _listed(s, PICK_UP_CLIP)[0] == "pick_up_clip:odd", "the wrong one is listed first"
    assert _choose(s) == "pick_up_clip:mine"


def test_unloads_the_fitting_gun_not_the_first():
    s = _dry(cowboy_guns=(("Odd Gun", ODD), ("Coach Gun", COLT)))
    s = _down(s, "cowboy")
    listed = _listed(s, UNLOAD)
    assert len(listed) == 2
    from tests.test_clip_moves import _source
    mine = f"{UNLOAD}:cowboy:{_source(s, 'cowboy', 'Coach Gun')}"
    assert listed[0] != mine, "the wrong one is listed first"
    assert _choose(s) == mine
