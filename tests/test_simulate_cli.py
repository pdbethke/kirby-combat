"""`kirby-combat simulate`: one attack between two build docs, through the engine.

Lifted from kirby-api's `kirby-build simulate-combat` (plan 3, ruling R9,
CDX-Q10), with its two test files:
`tests/builds/test_simulate_combat_cli.py` (the command resolves an attack)
and `tests/unit/test_simulate_combat_args.py` (the caller states the shots).

What changed in the lift:
  - The fighters are BUILD DOC FILES, not character names looked up in a
    database. No database, no network.
  - As before, the fighters are costed against kirby-cost's configured
    template (``KIRBY_COST_HDT``); with none configured the command refuses,
    naming it.
  - Every argument the old command defaulted is required (no defaults):
    ``--attack`` (was: the first attack), ``--distance`` (was: 20) and
    ``--seed`` (was: a fresh random seed).
  - The dice come from `kirby_dice`.

The fight is the owner's own: Ravel against Bokor.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from kirby_combat import cli
from tests.corpus import TEMPLATE_ENV, authored_doc, require_authored_doc, require_template

REQUIRED = {
    "--attack": "RKA", "--distance": "10", "--seed": "3",
    "--template": "6e-superheroic", "--shots": "1",
}


def _argv(**drop_or_set):
    argv = ["simulate", "a.json", "b.json"]
    for flag, value in REQUIRED.items():
        key = flag.lstrip("-")
        if drop_or_set.get(key, "keep") is None:
            continue
        argv += [flag, str(drop_or_set.get(key, value))]
    return argv


# ---- Arguments (no build, no template) ----------------------------------------

def test_every_argument_parses_to_what_was_stated():
    args = cli.build_parser().parse_args(_argv(shots="3"))
    assert (args.attacker, args.target) == (Path("a.json"), Path("b.json"))
    assert (args.attack, args.distance, args.seed) == ("RKA", 10.0, 3)
    assert (args.template, args.shots) == ("6e-superheroic", 3)


@pytest.mark.parametrize("flag", ["attack", "distance", "seed", "template", "shots"])
def test_the_caller_states_each_one(flag, capsys):
    """`--shots` was already required (kirby-combat 0.43.0, RULING R9: the
    burst is the caller's statement). `--attack`, `--distance` and `--seed`
    had defaults and lose them. Omitted, argparse refuses."""
    with pytest.raises(SystemExit) as refused:
        cli.build_parser().parse_args(_argv(**{flag: None}))
    assert refused.value.code == 2
    assert f"--{flag}" in capsys.readouterr().err


def test_a_command_is_required(capsys):
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args([])


def test_a_doc_that_is_not_there_is_refused_by_name(tmp_path, capsys):
    missing = tmp_path / "nobody.json"
    rc = cli.run(["simulate", str(missing), str(missing),
                  "--attack", "RKA", "--distance", "10", "--seed", "3",
                  "--template", "6e-superheroic", "--shots", "1"])
    assert rc == 2
    assert "nobody.json" in capsys.readouterr().err


# ---- The command (Ravel's and Bokor's docs, a template) ---------------------------

def _docs():
    require_template()
    ravel, bokor = authored_doc("Ravel"), authored_doc("Bokor")
    require_authored_doc("Ravel"), require_authored_doc("Bokor")      # skip or refuse a bad corpus
    return ravel, bokor


def _first_attack(path):

    from kirby_combat import hero_combatant_from_build_doc

    fighter = hero_combatant_from_build_doc(
        json.loads(Path(path).read_text()), id="a")
    return fighter.attacks[0].xmlid


def test_no_template_configured_is_refused_naming_it(monkeypatch, capsys):
    ravel, bokor = _docs()
    monkeypatch.delenv(TEMPLATE_ENV)
    rc = cli.run(["simulate", str(ravel), str(bokor), "--attack", "RKA",
                  "--distance", "10", "--seed", "3", "--template", "6e-superheroic",
                  "--shots", "1"])
    assert rc == 2
    assert TEMPLATE_ENV in capsys.readouterr().err


def test_ravel_attacks_bokor(capsys):
    ravel, bokor = _docs()
    attack = _first_attack(ravel)
    rc = cli.run(["simulate", str(ravel), str(bokor), "--attack", attack,
                  "--distance", "10", "--seed", "3", "--template", "6e-superheroic",
                  "--shots", "1"])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "=== RESULT ===" in out
    assert "Audit trail:" in out


def test_the_same_seed_rolls_the_same_attack(capsys):
    ravel, bokor = _docs()
    argv = ["simulate", str(ravel), str(bokor), "--attack", _first_attack(ravel),
            "--distance", "10", "--seed", "11", "--template", "6e-superheroic", "--shots", "1"]
    cli.run(argv)
    first = capsys.readouterr().out
    cli.run(argv)
    assert capsys.readouterr().out == first


def test_an_attack_he_does_not_have_is_refused_naming_his_attacks(capsys):
    ravel, bokor = _docs()
    rc = cli.run(["simulate", str(ravel), str(bokor), "--attack", "NOSUCHPOWER",
                  "--distance", "10", "--seed", "3", "--template", "6e-superheroic",
                  "--shots", "1"])
    assert rc == 3
    assert "NOSUCHPOWER" in capsys.readouterr().err


def test_the_console_script_is_declared():
    import tomllib

    pyproject = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    assert pyproject["project"]["scripts"] == {"kirby-combat": "kirby_combat.cli:main"}


def test_it_runs_as_a_module_and_shows_its_help():
    done = subprocess.run([sys.executable, "-m", "kirby_combat.cli", "simulate", "--help"],
                          capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    assert "--seed" in done.stdout and "--attack" in done.stdout
