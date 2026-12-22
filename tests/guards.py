"""The guards a test states when it steps a fight whose length is not what it tests.

`run_guarded_phase` is the one step door (plan 3b item 6: `run_phase` left the import surface,
because an unguarded public step is how plan 3's F2 happened), and its `FightGuards` are
required. A test about a Phase, a menu or a rule states `OUT_OF_REACH`: guards no test fight comes
near, so the step plays exactly what the unguarded step played. A test about a guard states its
own.
"""
from kirby_combat import FightGuards

#: Ten thousand Turns and ten thousand quiet Phases: no test fight comes near either.
OUT_OF_REACH = FightGuards(max_turns=10_000, stalemate_after=10_000)
