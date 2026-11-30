"""The O.K. Corral opens as the record has it (Peter, 2026-11-29).

Ruling: the Cowboys open with guns drawn, or a Held Action, only if they
were expecting the Earps; they were not ("not expecting, set it up as the
record says"). So every man's gun starts where the testimony puts it, and
nobody is holding an action:

* Billy Clanton and Frank McLaury: Colts holstered.
* Tom McLaury: no weapon on him. Spicer found credible evidence he was
  unarmed, and none was found on his body.
* Wyatt: his Colt in his overcoat pocket, drawn like a holstered gun.
* Virgil: Doc's cane in his gun hand (his own testimony), his Colt holstered.
* Morgan: holstered. No account has it drawn before the shooting.
* Doc: the shotgun in both hands under his coat, his Colt holstered.
"""
from __future__ import annotations

from examples.the_ok_corral import COWBOYS, GRIPS, LAWMEN


def _weapons(roster, name):
    return next(weapons for who, _build, weapons in roster if who == name)


def test_the_cowboys_guns_are_holstered():
    assert GRIPS["Billy Clanton"] == {"Colt Frontier .44-40": "holstered"}
    assert GRIPS["Frank McLaury"] == {"Colt Frontier .44-40": "holstered"}


def test_tom_mclaury_carries_nothing():
    assert _weapons(COWBOYS, "Tom McLaury") == []
    assert GRIPS["Tom McLaury"] == {}


def test_the_earps_have_not_drawn_but_doc_has_his_shotgun_out():
    for earp in ("Wyatt Earp", "Virgil Earp", "Morgan Earp"):
        assert GRIPS[earp] == {"Colt Peacemaker": "holstered"}, earp
    assert GRIPS["Doc Holliday"] == {"10 Gauge Double-Barrel Shotgun": "both",
                                     "Colt Peacemaker": "holstered"}


def test_every_weapon_carried_has_a_stated_grip():
    """No defaults: a gun with no stated grip would start nowhere."""
    for who, _build, weapons in LAWMEN + COWBOYS:
        assert set(GRIPS[who]) == set(weapons), who
