"""Every script that drives a fight with `run_encounter` passes `after_phase`.

0.51.0 made the hook a required argument (no defaults). The examples run in
the suite (`test_examples.py`) and would fail loudly; `scripts/` need
licensed build docs CI does not have, so a call there that forgot the hook
would die on its first use, as `scripts/telemetry.py` did when 0.40.0 made
fight terms required. A source scan, call by call.
"""
from __future__ import annotations

import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CALL = "run_encounter("


def _calls(text: str):
    """The argument text of each `run_encounter(...)` call in ``text``."""
    start = 0
    while (at := text.find(CALL, start)) >= 0:
        start = at + len(CALL)
        if text[max(0, at - 4):at] == "def ":
            continue
        depth, end = 1, start
        while depth:
            depth += {"(": 1, ")": -1}.get(text[end], 0)
            end += 1
        yield text[start:end - 1]


def _scripts():
    for folder in ("scripts", "examples"):
        for path in sorted((ROOT / folder).glob("*.py")):
            if CALL in path.read_text():
                yield pytest.param(path, id=f"{folder}/{path.name}")


@pytest.mark.parametrize("path", list(_scripts()))
def test_every_run_encounter_call_passes_its_hook(path):
    missing = [args for args in _calls(path.read_text()) if "after_phase=" not in args]
    assert missing == [], f"{path.name}: run_encounter called without after_phase"


#: Every argument `run_encounter` takes with no default since final review
#: I-3 (0.51.0, unreleased): a script that forgot one would die on its
#: first use, as the hook's absence would.
STATED = ("max_turns=", "stalemate_after=", "on_unresolvable=",
          "expected_sides=", "campaign=")


@pytest.mark.parametrize("path", list(_scripts()))
def test_every_run_encounter_call_states_its_guards_and_terms(path):
    missing = [(name, args) for args in _calls(path.read_text())
               for name in STATED if name not in args]
    assert missing == [], f"{path.name}: run_encounter called without {missing}"


def test_the_scan_finds_the_scripts():
    assert any("telemetry" in p.id for p in _scripts())
