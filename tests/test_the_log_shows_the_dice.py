"""An attack's row on the log carries the dice it rolled.

The row said what the roll was made AGAINST (`effective_ocv`, `target_dcv`,
`margin`) and what got through (`stun_dealt`, `body_dealt`, `location`), but
never the dice themselves. A reader could work the to-hit roll back out of
the margin and could not recover the damage dice, the Hit Location roll or
the STUN Multiplier at all. A published fight log (Peter, 2026-11-30: "rolls,
reasoning, everything") needs the dice, so the row now carries them.

`dice_rolled` is every die the attack DREW, in the shape `DiceValues` holds
them. `loop/resolvers._attack_dice` rolls the location and the multiplier
whether or not the campaign uses them (one dice sequence per seed), so a
superheroic row shows a location roll nothing read. That is the honest
record of the roller; the row's own `location` says whether it counted.
"""
from __future__ import annotations

from test_blind_attacks import (
    DICE, OPEN, OPEN_2, _blast, _fight, _payload, _resolve, _scene,
)


def test_a_hit_carries_its_to_hit_roll_and_every_die_it_drew():
    power = _blast("brute-w")
    session = _fight(_scene({"brute": OPEN, "mark": OPEN_2}))
    payload = _payload(_resolve(session, [4, 4, 4], power=power))

    assert payload["to_hit_roll"] == 12
    assert payload["dice_rolled"] == {
        "to_hit": [4, 4, 4],
        "damage": [1] * DICE,
        "hit_location": [3, 3, 3],
        "stun_multiplier": [1],
        "knockback": [],
        "armor": [],
    }


def test_a_miss_carries_its_roll_too():
    power = _blast("brute-w")
    session = _fight(_scene({"brute": OPEN, "mark": OPEN_2}))
    payload = _payload(_resolve(session, [6, 6, 5], power=power))

    assert payload["hit"] is False
    assert payload["to_hit_roll"] == 17
    assert payload["margin"] == 15 - 17
