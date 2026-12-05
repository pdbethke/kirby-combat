"""Breaking a Grab is a dice contest, not a comparison of STR.

`Grab.escape` decided it with `escaper_str > grabber_str` --- a raw
comparison, so a STR 20 man ALWAYS escaped a STR 10 man and a STR 10 man
NEVER escaped a STR 11 one. Two books say otherwise.

6E2 p.66:

    to escape a Grab both men roll 1d6 per 5 STR and compare Normal Damage
    BODY: a higher victim total frees him, a higher grabber total or a tie
    keeps him held, and the struggle hurts neither of them.

Western Hero p.104, the genre book for this benchmark, adds the margin:

    a victim who rolls more BODY than the grabber is free but does nothing else
    that Phase; one who rolls double is free at no time cost and keeps his
    whole Phase.

So the outcome has THREE states, not two, and a weaker man can still get
lucky --- which is the whole reason to roll.

AND `escape_attack` IS CORRECTLY ABSENT for a Grab. The struggle to break a
Grab hurts neither man, and the attack-to-escape rules on 6E2 p.126 are about
an Entangle. The engine's escape ladder offers `escape_attack` only under
`physical_entangle`, which is right, and this file records that rather than
leaving the absence to look like an oversight.
"""
from __future__ import annotations

import pytest

from kirby_combat.actions.grab import Grab


def test_dice_are_one_per_five_STR():
    """6E2 p.66: "1d6 for each 5 STR"."""
    assert Grab.escape_dice(10) == 2
    assert Grab.escape_dice(20) == 4
    assert Grab.escape_dice(4) == 0


def test_a_weaker_man_can_still_get_lucky():
    """The point of rolling. A raw comparison made this impossible."""
    assert Grab.escape_outcome(escaper_body=5, grabber_body=3) != "held"


def test_the_grabber_wins_ties():
    """A higher grabber total or a tie keeps him held (6E2 p.66)."""
    assert Grab.escape_outcome(escaper_body=4, grabber_body=4) == "held"


def test_the_grabber_wins_when_he_rolls_higher():
    assert Grab.escape_outcome(escaper_body=2, grabber_body=6) == "held"


def test_beating_him_frees_you_but_costs_the_phase():
    """Western Hero p.104: he is free but does nothing else that Phase."""
    assert Grab.escape_outcome(escaper_body=5, grabber_body=4) == "free_spent"


def test_doubling_him_frees_you_with_the_phase_intact():
    """A victim who rolls double is free at no time cost and keeps his whole Phase."""
    assert Grab.escape_outcome(escaper_body=8, grabber_body=4) == "free_acting"


def test_double_of_zero_is_still_a_clean_break():
    """A grabber who rolls no BODY at all has been beaten by any result,
    and `0 >= 2*0` must not make that a failure."""
    assert Grab.escape_outcome(escaper_body=1, grabber_body=0) == "free_acting"


def test_neither_man_is_hurt_by_the_struggle():
    """Neither man takes any damage. (Western Hero p.104,
    and 6E2 p.66 in the same words.)"""
    assert Grab.escape_deals_damage is False
