"""The tactics read a Line Of Sight attack as ranged (fix round 1, I3).

6E1 p.344: a Line Of Sight attack reaches whom he perceives, without
metres. Item 8 made its ``range_m`` 0.0, and every tactics reader that
decided "ranged" by ``range_m > 0`` read a man with an LOS Blast as a
brawler (`_is_melee`: close_and_strike, grab_and_throw, abort_to_block) and
as no long-range blaster (`roles.classify_role`). They read `is_ranged` and
`actions.reach.ranged_reach_m` now (RULING, controller 2026-12-05: one
reading).
"""
from __future__ import annotations

import math
from dataclasses import replace

from shaped import armed, shaped_blast

from kirby_combat.roles import classify_role
from kirby_combat.tactics.catalog._filters import _is_melee
from kirby_combat.tactics.catalog.withdraw_when_outmatched import _longest_reach


def _los_blaster():
    zap = replace(shaped_blast("zap", 8), range_m=0.0, line_of_sight=True,
                  no_range_modifier=True, is_ranged=True)
    return zap, armed("eye", zap)


def test_a_line_of_sight_blast_is_not_melee():
    zap, _ = _los_blaster()
    assert _is_melee(zap) is False


def test_a_line_of_sight_blaster_is_a_ranged_blaster():
    _, man = _los_blaster()
    assert classify_role(man) == "ranged_blaster"


def test_a_line_of_sight_blast_outreaches_any_gun():
    _, man = _los_blaster()
    assert _longest_reach(man) == math.inf
