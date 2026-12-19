"""kirby-combat's command line.

``kirby-combat simulate``: one attack between two fighters, each read from a
build doc file, resolved by the engine. A smoke test of the engine on real
builds. Lifted from kirby-api's ``kirby-build simulate-combat`` (plan 3,
ruling R9), which looked its fighters up by name in kirby-api's database.

The only I/O in this package is here, and it is reading the two build doc
files the caller names. The fighters are costed against kirby-cost's
configured template (``KIRBY_COST_HDT``), as kirby-api's command did. No
database, no network. Every other value is stated by the caller: the old
command's defaults (the first attack, 20m, a fresh random seed) are required
arguments here.

    kirby-combat simulate Ravel.json Bokor.json \\
        --attack ENERGYBLAST --distance 10 --seed 3 \\
        --template 6e-superheroic --shots 1
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

#: Exit codes, as kirby-api's command had them.
OK = 0
BAD_INPUT = 2          # a file that cannot be read (argparse also exits 2)
NO_SUCH_ATTACK = 3     # the attacker has no attack, or not the one named


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kirby-combat",
        description="The HERO System 6E combat engine, from the command line.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    simulate = commands.add_parser(
        "simulate",
        help="resolve one attack between two fighters read from build doc files",
        description="Resolve one attack between two fighters read from build doc files.",
    )
    simulate.add_argument("attacker", type=Path, help="the attacker's build doc (JSON)")
    simulate.add_argument("target", type=Path, help="the target's build doc (JSON)")
    simulate.add_argument(
        "--attack", required=True,
        help="the attack power's XMLID; the attacker's first attack with it is used")
    simulate.add_argument("--distance", type=float, required=True,
                          help="metres between the two")
    simulate.add_argument("--seed", type=int, required=True,
                          help="the dice seed (kirby_dice.RandomRoller)")
    simulate.add_argument(
        "--template", required=True,
        help="the engine's combat template, e.g. 6e-superheroic or 6e-heroic")
    simulate.add_argument(
        "--shots", type=int, required=True,
        help="shots fired (AttackInput.shots_fired): 1 for a single attack, "
             "the burst for Autofire")
    simulate.set_defaults(func=_simulate)
    return parser


def run(argv: Sequence[str]) -> int:
    """Parse ``argv`` (without the program name) and run the command."""
    args = build_parser().parse_args(list(argv))
    return args.func(args)


def main() -> int:
    """The console script ``kirby-combat``."""
    return run(sys.argv[1:])


def _read_doc(path: Path, role: str) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as e:
        sys.stderr.write(f"error: cannot read the {role}'s build doc {str(path)!r}: {e}\n")
        return None


def _simulate(args: argparse.Namespace) -> int:
    from kirby_dice import RandomRoller

    from kirby_combat.actions import AttackInput, RangedAttackAction, StrikeAction
    from kirby_combat.attack_dice import roll_attack
    from kirby_combat.hero_view import hero_combatant_from_build_doc
    from kirby_combat.template import CombatTemplate

    attacker_doc = _read_doc(args.attacker, "attacker")
    target_doc = _read_doc(args.target, "target")
    if attacker_doc is None or target_doc is None:
        return BAD_INPUT
    # The rules are named by the caller (`--template`): kirby-combat has no
    # default template.
    try:
        template = CombatTemplate.by_name(args.template)
    except KeyError as e:
        sys.stderr.write(f"error: {e.args[0]}\n")       # names the known templates
        return BAD_INPUT

    try:
        attacker = hero_combatant_from_build_doc(attacker_doc, id="attacker")
        target = hero_combatant_from_build_doc(target_doc, id="target")
    except (FileNotFoundError, ValueError) as e:
        # kirby-cost names what is missing (no template configured), and the
        # door names a doc that is not a build doc.
        sys.stderr.write(f"error: {e}\n")
        return BAD_INPUT

    power = next((p for p in attacker.attacks if p.xmlid == args.attack.upper()), None)
    if power is None:
        sys.stderr.write(
            f"error: attack xmlid {args.attack!r} not found on {attacker.name}; "
            f"available: {[p.xmlid for p in attacker.attacks]}\n")
        return NO_SUCH_ATTACK

    # The engine's own draw for an attack (`attack_dice.roll_attack`): the
    # half die, the Hit Location and the STUN Multiplier included, in the
    # order its resolver draws them.
    dice = roll_attack(RandomRoller(seed=args.seed), power)

    print(f"=== {attacker.name} attacks {target.name} ===")
    print(
        f"  attacker: OCV {attacker.ocv} / DCV {attacker.dcv} "
        f"(STR {attacker.str_}, SPD {attacker.spd}, "
        f"STUN {attacker.current_stun}/{attacker.max_stun})"
    )
    print(
        f"  target:   OCV {target.ocv} / DCV {target.dcv} "
        f"(PD {target.pd}/ED {target.ed}, rPD {target.rpd}/rED {target.red}, "
        f"STUN {target.current_stun}/{target.max_stun})"
    )
    print(
        f"  attack:   {power.name} {power.damage_dice}{'½' if power.half_die else ''}d6 "
        f"({power.damage_type} vs {power.defense_type}, range {power.range_m:.0f}m)"
    )
    print()

    attack = AttackInput(
        attacker=attacker, target=target, power=power,
        distance_m=args.distance, aim=None, dice=dice,
        ocv_modifier=0, dcv_modifier=0, dc_modifier=0,
        shots_fired=args.shots,
    )
    # Ranged or Hand-To-Hand (6E2 p.34, p.54) is the power's own statement:
    # a Line Of Sight attack's range_m is 0.0, so range_m cannot say it.
    action = RangedAttackAction() if power.is_ranged else StrikeAction()
    result = action.resolve(attack, template)

    print("=== RESULT ===")
    print(f"  hit:        {result.hit}")
    print(f"  STUN dealt: {result.stun_dealt}")
    print(f"  BODY dealt: {result.body_dealt}")
    print(f"  END spent:  {result.end_spent}")
    if result.status_changes:
        print(f"  status:     {result.status_changes}")
    print()
    print("Audit trail:")
    for line in result.audit_trail:
        print(f"  {line}")
    return OK


if __name__ == "__main__":
    raise SystemExit(main())
