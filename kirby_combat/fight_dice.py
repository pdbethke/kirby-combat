"""The fight's dice, required where a roll is owed.

Batch D fix round 1 (review I2): every rolling path takes the fight's roller
as an argument, and none falls back to `CombatSession.dice_roller` or skips
the roll. A path that owes a roll and was given no dice refuses, naming the
roll, so a missing roller is a loud fault and never a rule quietly dropped
(a Knockback that was not rolled, a bleed that never came).
"""
from __future__ import annotations


def owed(roller, what: str):
    """``roller``, or a `ValueError` naming ``what`` is owed."""
    if roller is None:
        raise ValueError(f"{what} is owed and no roller was given: pass the fight's dice")
    return roller
