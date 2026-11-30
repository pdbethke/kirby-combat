"""An attack is stopped by the defence its build names (PD or ED).

HD saves the choice in INPUT: 117 of the O.K. Corral's 121 Ranged Killing
Attacks say ``PD``. Combat ignored it and guessed from the xmlid, so every
RKA (every revolver at the corral) was resolved against ED: Wyatt Earp has
PD 5 and ED 3, and every hit on him took 2 points too little defence off
its STUN (found 2026-11-30, building a villain with the workshop tools).
"""
from __future__ import annotations

from types import SimpleNamespace

from kirby_combat.hero_view import _defense_type_for_power


def _power(input_, defense="NORMAL"):
    return SimpleNamespace(input=input_, defense=defense)


def test_a_revolver_saved_against_pd_is_stopped_by_pd():
    assert _defense_type_for_power(_power("PD"), "RKA") == "pd"


def test_an_energy_blade_saved_against_ed_is_stopped_by_ed():
    assert _defense_type_for_power(_power("ED"), "HKA") == "ed"


def test_a_mental_power_stays_mental():
    assert _defense_type_for_power(_power("", defense="MENTAL"), "MENTALBLAST") == "mental"


def test_a_build_that_does_not_say_keeps_the_labelled_guess():
    assert _defense_type_for_power(_power(""), "HKA") == "pd"
    assert _defense_type_for_power(_power(None), "RKA") == "ed"
