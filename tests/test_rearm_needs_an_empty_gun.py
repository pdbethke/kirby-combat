"""`rearm` applies only to a man whose gun is out of ammunition.

THE DEFECT (O.K. Corral benchmark, 2026-12-08). A Cowboy fired 3 of 6 rounds
and was wounded; the flinch (6E2 p.108) took every attack off his menu, so
`has_ranged_offer` was False and `rearm` applied. With no reload or draw it
scavenged, and `unload` of his OWN loaded gun passed `offer_fits_a_gun`: he
took the clip out (a Half Phase) and spent the next Phase putting it back
(6E1 p.369). Lacking a ranged offer is not being empty: flinching, a hold
or no target all lack one.
"""
from __future__ import annotations

import pytest

from kirby_combat.ammunition import UNLOAD, Clip, holds_an_empty_gun
from kirby_combat.grips import HOLSTERED, RIGHT
from kirby_combat.loop.chooser import TacticChooser
from kirby_combat.loop.run import _situation_for
from kirby_combat.session.apply import apply_event
from kirby_combat.session.events import ActionDeclared, ActionResolved
from kirby_combat.tactics.catalog.rearm import Rearm
from tests.test_clip_moves import COLT, ONE, _base, _down, _fight, _fire, _source


@pytest.fixture(autouse=True)
def _template_needed():
    from tests.corpus import require_template
    require_template()


def _flinch(session, who):
    """A failed Wounding roll against ``who`` (6E2 p.108), as the log has it."""
    d = ActionDeclared(**_base(session), combatant_id="cowboy",
                       action_type="attack", targets=[who])
    session = apply_event(session, d)
    return apply_event(session, ActionResolved(
        **_base(session), declaration_event_id=d.id,
        result_payload={"kind": "attack", "hit": True, "target_id": who,
                        "wounding": {"target_id": who, "roll": 12, "needed": 7,
                                     "flinched": True}}))


def _own_unloads(session, who="doc"):
    return [o for o in _situation_for(session, who).menu
            if o.kind == UNLOAD and o.action_id.startswith(f"{UNLOAD}:{who}:")]


def test_a_flinching_man_with_rounds_left_does_not_rearm():
    s = _flinch(_fight(), "doc")
    s = _fire(s, "doc", "Colt")                      # 5 of 6 left
    sit = _situation_for(s, "doc")
    assert not sit.tactical_situation().has_ranged_offer   # the flinch took it
    assert _own_unloads(s), "the unload of his own gun is on the menu"
    assert not holds_an_empty_gun(s, "doc")
    sit = sit.tactical_situation()
    assert not Rearm().applicable(sit)
    assert not TacticChooser().choose(_situation_for(s, "doc")).startswith(UNLOAD)


def test_an_empty_gun_with_nothing_else_never_unloads_his_own():
    s = _fire(_fight(charges=ONE, cowboy_guns=()), "doc", "Colt")
    assert holds_an_empty_gun(s, "doc")
    assert not TacticChooser().choose(_situation_for(s, "doc")).startswith(f"{UNLOAD}:doc")


def test_a_dry_gun_with_a_spare_clip_still_reloads():
    s = _fire(_fight(charges=ONE, cowboy_guns=(),
                     carried={"doc": [Clip("spare", COLT, 1, 1)]}), "doc", "Colt")
    assert Rearm().applicable(_situation_for(s, "doc").tactical_situation())
    assert TacticChooser().choose(_situation_for(s, "doc")).startswith("reload")


def test_a_dry_gun_with_a_holstered_gun_still_draws():
    s = _fire(_fight(charges=ONE, cowboy_guns=(),
                     doc_guns=(("Colt", COLT), ("Spare", COLT)),
                     grips={"doc": {"Colt": RIGHT, "Spare": HOLSTERED}}), "doc", "Colt")
    assert Rearm().applicable(_situation_for(s, "doc").tactical_situation())
    assert TacticChooser().choose(_situation_for(s, "doc")).startswith(
        ("draw_weapon", "fast_draw_weapon"))


def test_a_man_with_only_a_holstered_loaded_gun_still_draws_it():
    """The opening draw: nothing in his hands, a full gun in its holster."""
    s = _fight(cowboy_guns=(), grips={"doc": {"Colt": HOLSTERED}})
    assert not holds_an_empty_gun(s, "doc")
    assert Rearm().applicable(_situation_for(s, "doc").tactical_situation())
    assert TacticChooser().choose(_situation_for(s, "doc")).startswith(
        ("draw_weapon", "fast_draw_weapon"))


def test_a_man_holding_a_loaded_gun_with_no_target_does_not_draw_another():
    s = _fight(cowboy_guns=(), doc_guns=(("Colt", COLT), ("Spare", COLT)),
               grips={"doc": {"Colt": RIGHT, "Spare": HOLSTERED}})
    assert not Rearm().applicable(_situation_for(s, "doc").tactical_situation())
