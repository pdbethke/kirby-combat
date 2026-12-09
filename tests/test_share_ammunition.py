"""`share_ammunition`: a man with a spare clip hands it to an ally whose gun is
dry (clips are 6E1 p.369; the hand-off's Half Phase is the engine's CALL).
Seams through `TacticChooser` on the menu the loop builds. Synthetic builds."""
from __future__ import annotations

import pytest
from kirby_world.scene import Position

from kirby_combat.ammunition import (
    HAND_CLIP,
    Clip,
    WeaponCalibre,
    carry_clips,
    gun_is_dry,
    issue_clips,
    state_calibres,
)
from kirby_combat.loop.chooser import TacticChooser
from kirby_combat.loop.run import _situation_for
from tests.conftest_grips import gunman
from tests.test_clip_moves import COLT, GAUGE, ONE, SIX, _fire, _real_gun, _session, _source

NEAR = {"doc": Position(10, 10, 0), "deputy": Position(11, 10, 0),
        "cowboy": Position(10, 35, 0)}


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _choose(session):
    return TacticChooser().choose(_situation_for(session, "doc"))


SPARE = Clip("spare", COLT, 1, 1)


def _lot(*, spare=SPARE, dry=True, doc_gun=False, cowboy_at=None,
         cowboy_gun=False):
    """doc (side a) carries ``spare``; his deputy has a one-shot gun, fired
    empty when ``dry``; a cowboy (side b) stands far off. doc has no gun
    unless ``doc_gun`` (then he has a loaded one and an enemy to shoot)."""
    doc = gunman("doc", *([_real_gun("d0", "Colt", SIX)] if doc_gun else []))
    deputy = gunman("deputy", _real_gun("p0", "Peacemaker", ONE))
    cowboy = gunman("cowboy", *([_real_gun("c0", "Coach Gun", ONE)] if cowboy_gun else []),
                    side="b")
    s = _session(doc, deputy, cowboy, positions={**NEAR, "cowboy": cowboy_at or NEAR["cowboy"]})
    s = state_calibres(s, "deputy", (WeaponCalibre(_source(s, "deputy", "Peacemaker"), COLT),))
    if cowboy_gun:
        s = state_calibres(s, "cowboy", (WeaponCalibre(_source(s, "cowboy", "Coach Gun"), GAUGE),))
    if doc_gun:
        s = state_calibres(s, "doc", (WeaponCalibre(_source(s, "doc", "Colt"), COLT),))
    s = carry_clips(s, "doc", (spare,))
    s = issue_clips(s)
    return _fire(s, "deputy", "Peacemaker") if dry else s


def test_hands_a_fitting_clip_to_a_dry_ally():
    s = _lot()
    assert gun_is_dry(s, "deputy", COLT)
    assert _choose(s).startswith(f"{HAND_CLIP}:spare:deputy"), _choose(s)


def test_keeps_fighting_when_he_can():
    s = _lot(doc_gun=True, cowboy_at=Position(14, 10, 0))
    assert _situation_for(s, "doc").tactical_situation().has_ranged_offer
    assert any(a.kind == HAND_CLIP for a in _situation_for(s, "doc").menu), "offered, not chosen"
    assert not _choose(s).startswith(HAND_CLIP), _choose(s)


def test_no_hand_off_to_a_loaded_ally():
    s = _lot(dry=False)
    assert not gun_is_dry(s, "deputy", COLT)
    assert not _choose(s).startswith(HAND_CLIP), _choose(s)


def test_no_hand_off_of_the_wrong_calibre():
    s = _lot(spare=Clip("spare", GAUGE, 1, 1), cowboy_gun=True)
    assert gun_is_dry(s, "deputy", COLT) and not gun_is_dry(s, "deputy", GAUGE)
    assert any(a.kind == HAND_CLIP for a in _situation_for(s, "doc").menu), "offered anyway"
    assert not _choose(s).startswith(HAND_CLIP), _choose(s)


def test_a_gun_with_no_clip_loaded_is_dry():
    """A clip gun of the calibre with NO clip loaded (unloaded by hand) is dry."""
    from kirby_combat.ammunition import loaded_clip
    from tests.test_clip_moves import _offer, _resolve

    s = _lot(dry=False)
    gid = _source(s, "deputy", "Peacemaker")
    assert loaded_clip(s, "deputy", gid) is not None and not gun_is_dry(s, "deputy", COLT)
    # the deputy takes the load out of his own gun, by the loop's own offer
    s = _resolve(s, _offer(s, f"unload:deputy:{gid}", "deputy"), "deputy")
    assert loaded_clip(s.session, "deputy", gid) is None
    assert gun_is_dry(s.session, "deputy", COLT)


def test_a_gunless_man_is_not_dry():
    assert not gun_is_dry(_lot(dry=False), "doc", COLT)


def test_the_qualifying_offer_is_chosen_not_the_first():
    """Two allies, hand_clip offers to both: the first (a loaded ally) does not
    qualify, the dry one does."""
    doc = gunman("doc")
    loaded = gunman("a_loaded", _real_gun("p1", "Peacemaker", ONE))
    dry = gunman("b_dry", _real_gun("p2", "Peacemaker", ONE))
    cowboy = gunman("cowboy", side="b")
    pos = {"doc": Position(10, 10, 0), "a_loaded": Position(11, 10, 0),
           "b_dry": Position(10, 11, 0), "cowboy": Position(10, 35, 0)}
    s = _session(doc, loaded, dry, cowboy, positions=pos)
    for who in ("a_loaded", "b_dry"):
        s = state_calibres(s, who, (WeaponCalibre(_source(s, who, "Peacemaker"), COLT),))
    s = issue_clips(carry_clips(s, "doc", (SPARE,)))
    s = _fire(s, "b_dry", "Peacemaker")
    offers = [a.action_id for a in _situation_for(s, "doc").menu if a.kind == HAND_CLIP]
    assert offers == ["hand_clip:spare:a_loaded", "hand_clip:spare:b_dry"]
    assert _choose(s) == "hand_clip:spare:b_dry"


def test_hand_clip_id_round_trips():
    from kirby_combat.ammunition import hand_clip_id, hand_clip_parts

    assert hand_clip_parts(hand_clip_id("c1", "deputy")) == ("c1", "deputy")
    with pytest.raises(ValueError):
        hand_clip_parts("take_clips:x")
