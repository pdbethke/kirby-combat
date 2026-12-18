"""The terms a hand-built test fight is fought under.

The engine has no default (`kirby_combat.ending`): a fight with no
`FightTermsStated` refuses to step. Tests written before 2026-11-24 all
fought under last side standing, ended by the engine, with gear bought in
character points, so that is what they state here, by name.
"""
from __future__ import annotations

from kirby_cost.builder import GearEconomy

from kirby_combat.ending import EndMode, FightTerms, StopKind, state_terms
from kirby_cost.engine.damage import Doubling

POINTS_LAST_SIDE_STANDING_AUTO = FightTerms(stop=StopKind.LAST_SIDE_STANDING,
                                            end_mode=EndMode.AUTO_STOP,
                                            gear=GearEconomy.POINTS, real_objects=False, doubling=Doubling.STRENGTH)
MONEY_LAST_SIDE_STANDING_AUTO = FightTerms(stop=StopKind.LAST_SIDE_STANDING,
                                           end_mode=EndMode.AUTO_STOP,
                                           gear=GearEconomy.MONEY, real_objects=False, doubling=Doubling.STRENGTH)


def terms_stated(session, terms: FightTerms = POINTS_LAST_SIDE_STANDING_AUTO):
    """``session`` with its terms on the log (a started, unmoved fight)."""
    return state_terms(session, terms)
