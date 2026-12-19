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


from kirby_dice import RandomRoller as _RealRoller


class RecordingRoller:
    """A seeded roller that writes down every draw: (count, sides)."""

    def __init__(self, seed):
        self.inner = _RealRoller(seed=seed)
        self.draws = []

    def roll_dice(self, count, sides):
        self.draws.append((count, sides))
        return self.inner.roll_dice(count, sides)


def _simulate_recording(monkeypatch, argv):
    import kirby_dice

    rollers = []

    def recording(seed):
        rollers.append(RecordingRoller(seed))
        return rollers[-1]

    monkeypatch.setattr(kirby_dice, "RandomRoller", recording)
    rc = cli.run(argv)
    return rc, rollers


def test_a_half_die_killing_attack_rolls_every_die_it_owes(monkeypatch, capsys):
    """Power Lad's Rending and Tearing is a 5 1/2d6 HKA. The old command
    rolled five dice (so `compute_damage` took the fifth as the half die:
    one whole die short) and no STUN Multiplier die (read as 1). The engine's
    draw (`attack_dice.roll_attack`) is used instead: to hit, six damage dice,
    the Hit Location, the STUN Multiplier."""
    require_template()
    lad, bokor = authored_doc("PowerLad"), authored_doc("Bokor")
    require_authored_doc("PowerLad"), require_authored_doc("Bokor")
    rc, [roller] = _simulate_recording(monkeypatch, [
        "simulate", str(lad), str(bokor), "--attack", "HKA", "--distance", "1",
        "--seed", "3", "--template", "6e-superheroic", "--shots", "1"])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert roller.draws == [(3, 6), (6, 6), (3, 6), (1, 6)]
    assert "5½d6" in out
    assert "Half-die enabled" in out


def test_the_dice_are_the_engines_attack_draw():
    """One implementation: the command's dice are `roll_attack`'s, die for die."""
    from kirby_dice import RandomRoller

    from kirby_combat.attack_dice import roll_attack
    from kirby_combat.models import AttackPower

    hka = AttackPower(
        xmlid="HKA", name="Claws", damage_dice=1, half_die=True, plus_one=False,
        damage_type="killing", defense_type="pd", range_m=0, uses_str=False, str_min=0,
        armor_piercing=0, penetrating=0, increased_stun_mult=0, source_id="claws",
        is_ranged=False, reduced_penetration=False, reduced_by_range=False,
        weapon_reach_m=0.0, line_of_sight=False)
    dice = roll_attack(RandomRoller(seed=5), hka)
    assert len(dice.to_hit) == 3 and len(dice.damage) == 2
    assert len(dice.hit_location) == 3 and len(dice.stun_multiplier) == 1


def test_a_heroic_fight_rolls_a_hit_location(capsys):
    """6e-heroic plays Hit Locations (6E2 p.108-109). The old command passed
    an empty roll, which sums to 0, so the location and its STUN multiplier
    were silently skipped."""
    require_template()
    lad, bokor = authored_doc("PowerLad"), authored_doc("Bokor")
    require_authored_doc("PowerLad"), require_authored_doc("Bokor")
    rc = cli.run(["simulate", str(lad), str(bokor), "--attack", "HKA", "--distance", "1",
                  "--seed", "3", "--template", "6e-heroic", "--shots", "1"])
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "Hit Location " in out, out


def test_a_json_that_is_not_a_build_doc_is_refused(tmp_path, capsys):
    require_template()
    _ravel, bokor = _docs()
    stray = tmp_path / "stray.json"
    stray.write_text('{"name": "nobody"}')
    rc = cli.run(["simulate", str(stray), str(bokor), "--attack", "RKA", "--distance", "10",
                  "--seed", "3", "--template", "6e-superheroic", "--shots", "1"])
    assert rc == 2
    assert "'attacker'" in capsys.readouterr().err


def test_an_unknown_template_is_refused_naming_the_known_ones(capsys):
    ravel, bokor = _docs()
    rc = cli.run(["simulate", str(ravel), str(bokor), "--attack", "RKA", "--distance", "10",
                  "--seed", "3", "--template", "6e-nowhere", "--shots", "1"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "6e-nowhere" in err and "6e-superheroic" in err


def test_the_docstring_example_runs(capsys):
    """The usage in `cli`'s docstring, with the suite's docs in place of the
    file names."""
    ravel, bokor = _docs()
    usage = cli.__doc__.split("kirby-combat simulate ", 1)[1]
    words = usage.replace("\\", " ").split()
    assert words[:2] == ["Ravel.json", "Bokor.json"]
    rc = cli.run(["simulate", str(ravel), str(bokor), *words[2:]])
    assert rc == 0, capsys.readouterr().err


def test_the_console_script_is_declared():
    import tomllib

    pyproject = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    assert pyproject["project"]["scripts"] == {"kirby-combat": "kirby_combat.cli:main"}


def test_it_runs_as_a_module_and_shows_its_help():
    done = subprocess.run([sys.executable, "-m", "kirby_combat.cli", "simulate", "--help"],
                          capture_output=True, text=True, timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    assert "--seed" in done.stdout and "--attack" in done.stdout
