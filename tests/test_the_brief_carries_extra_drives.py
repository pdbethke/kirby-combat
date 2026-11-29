"""Lines from outside the engine about WHO the character is (spec 2026-10-07).

A caller that knows the character beyond the build --- the book's write-up,
the GM's notes --- puts lines under "What drives you". They are part of the
drives, not advice: the doctrine switch, which can only ever remove advice,
must never remove them, and they never appear in the doctrine section.
"""
from __future__ import annotations

from kirby_combat.brief import Brief
from kirby_combat.enumeration import LegalAction
from kirby_combat.loop.chooser import PhaseSituation
from tests.test_the_brief_says_what_you_want import _Actor, _comp

MENU = [LegalAction(action_id="dodge", kind="dodge", target_id=None,
                    power_xmlid=None, power_name=None, summary="Dodge")]


def _brief(actor):
    return Brief(PhaseSituation(actor=actor, menu=MENU, segment=12, turn=1))


def _with_drives():
    return _Actor(complications=[_comp("Sworn to uphold the law")])


def test_extra_drives_follow_the_complications():
    page = _brief(_with_drives()).render(extra_drives=["In character: wants X (Book p.1)"])
    drives = page.split("What drives you:")[1].split("\n\n")[0]
    assert "Sworn to uphold the law" in drives
    assert drives.rstrip().endswith("In character: wants X (Book p.1)")


def test_extra_drives_open_the_section_when_there_are_no_drives():
    page = _brief(_Actor()).render(extra_drives=["Won't: Y (Book p.1)"])
    assert "What drives you:\n  Won't: Y (Book p.1)" in page


def test_extra_drives_survive_doctrine_off(monkeypatch):
    monkeypatch.setenv("KIRBY_BRIEF_NO_DOCTRINE", "1")
    page = _brief(_with_drives()).render(doctrine=False, extra_drives=["Won't: Y"])
    assert "Won't: Y" in page and "What your doctrine says" not in page


def test_extra_drives_never_enter_the_doctrine_section():
    page = _brief(_with_drives()).render(extra_doctrine=["advice line"],
                                         extra_drives=["Won't: Y"])
    doctrine = page.split("What your doctrine says")[1].split("Legal actions")[0]
    assert "advice line" in doctrine and "Won't: Y" not in doctrine


def test_blank_extra_drives_are_dropped():
    page = _brief(_Actor()).render(extra_drives=["", "  "])
    assert "What drives you:" not in page
