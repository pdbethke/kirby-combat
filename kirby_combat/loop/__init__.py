"""The turn loop — the engine driving a fight from first Phase to decision.

Sub-project D of the driver carve-out. Spec:
``kirby/docs/superpowers/specs/2026-09-06-the-turn-loop-into-the-engine-design.md``

  - ``roster``   — who is on whose side, and when the fight is decided
  - ``chooser``  — the seat; the one thing the engine does not decide
  - ``registry``  — the dispatch mechanism, and the countable gap
  - ``resolvers`` — one resolver per kind the engine can execute
  - ``run``      — the loop itself
  - ``tape``     : the answer tape a paused Phase is run again with
  - ``capture``  : a Phase's situation, read without running it
  - ``progress`` : did a step move the fight (the stalemate guard's predicate)
"""
from kirby_combat.side import Side
from kirby_combat.loop.chooser import (
    Chooser, FirstLegalChooser, InvalidChoice, PhaseSituation, TacticChooser,
    validate_choice,
)
from kirby_combat.loop import resolvers as _resolvers  # noqa: F401  (registers them)
from kirby_combat.loop import standing_resolvers as _standing  # noqa: F401  (registers them)
from kirby_combat.loop import autofire_resolvers as _autofire  # noqa: F401  (registers them)
from kirby_combat import holster as _holster, reload as _reload, truce as _truce  # noqa: F401  (register theirs)
from kirby_combat.actions import clip_offers as _clip_offers  # noqa: F401  (registers its resolvers)
from kirby_combat.loop import half_phase_resolvers as _half_phase  # noqa: F401  (registers them)
from kirby_combat.actions import self_destruct as _self_destruct  # noqa: F401  (registers it)
from kirby_combat.loop.registry import (
    ResolvedAction, UnresolvableAction, registered_kinds, resolve_chosen, resolves,
)
from kirby_combat.loop.run import (
    EncounterResult, FightGuards, NoOpeningSplit, PhaseResult, TurnResult, check_fight_ready,
    next_actor_id, nothing_after_phase, pending_openings, resolve_next_actor,
    run_encounter, run_guarded_phase, end_if_due,
)
# NOT THE IMPORT SURFACE (0.51.0, plan 3b item 6). `run_phase`, the step without the fight's
# guards, left `kirby_combat.__all__` and this `__all__`: `run_guarded_phase` is the one step
# door. It stays importable here only because consumers' tests still reach it (kirby-ai, the
# campaign service), and goes once they have moved.
from kirby_combat.loop.run import run_phase  # noqa: F401
from kirby_combat.loop.progress import quiet_phases, something_happened
from kirby_combat.loop.tape import AnswerTape, TapeDiverged, TapedAnswer, question_of
from kirby_combat.loop.capture import capture_question, capture_situation
from kirby_combat.roster import (
    AmbiguousSides, LastSideStanding, Roster, StopCondition, UnexpectedSide,
    Verdict,
)

__all__ = [
    "Side",
    "Chooser", "FirstLegalChooser", "InvalidChoice", "PhaseSituation",
    "TacticChooser", "validate_choice",
    "ResolvedAction", "UnresolvableAction", "registered_kinds",
    "resolve_chosen", "resolves",
    "EncounterResult", "NoOpeningSplit", "PhaseResult", "StopCondition",
    "TurnResult", "pending_openings",
    "check_fight_ready", "next_actor_id", "resolve_next_actor", "run_encounter",
    "FightGuards", "run_guarded_phase", "end_if_due",
    "nothing_after_phase", "quiet_phases", "something_happened",
    "Roster", "Verdict", "LastSideStanding",
    "AmbiguousSides", "UnexpectedSide",
    "AnswerTape", "TapeDiverged", "TapedAnswer", "question_of",
    "capture_question", "capture_situation",
]
