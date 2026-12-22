"""One step door: `run_guarded_phase` (plan 3b item 6).

`run_phase` is the step without the fight's guards. It was on the import surface beside
`run_guarded_phase`, and an unguarded public step is how plan 3's F2 happened: a player's fight
stepped through it ignored ``max_turns`` and played Turn 4 of a three-Turn fight. A docstring
warning was the alternative and was rejected: a warning is not a control. So it left the surface,
and nothing in this repository outside the loop package calls it.
"""
from __future__ import annotations

import ast
import pathlib

import kirby_combat
import kirby_combat.loop

ROOT = pathlib.Path(__file__).resolve().parents[2]
LOOP = ROOT / "kirby_combat" / "loop"


def test_the_unguarded_step_is_not_on_the_import_surface():
    assert "run_phase" not in kirby_combat.__all__
    assert not hasattr(kirby_combat, "run_phase")
    assert "run_phase" not in kirby_combat.loop.__all__
    assert "run_guarded_phase" in kirby_combat.__all__


def _calls_of_run_phase(path: pathlib.Path) -> list[int]:
    tree = ast.parse(path.read_text(), filename=str(path))
    lines = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", None)
            if name == "run_phase":
                lines.append(node.lineno)
        if isinstance(node, ast.ImportFrom) and any(a.name == "run_phase" for a in node.names):
            lines.append(node.lineno)
    return lines


def test_nothing_outside_the_loop_package_steps_a_fight_unguarded():
    """Every step this repository takes (tests, examples, scripts, the package) is guarded."""
    found = {}
    for folder in ("kirby_combat", "tests", "examples", "scripts"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            if LOOP in path.parents:
                continue
            lines = _calls_of_run_phase(path)
            if lines:
                found[str(path.relative_to(ROOT))] = lines
    assert found == {}, f"unguarded steps outside kirby_combat/loop: {found}"
