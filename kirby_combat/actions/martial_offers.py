"""What the menu offers a martial artist, and anyone a weapon is lying near.

Enumeration (`kirby_combat/enumeration.py`) asks here for three groups of
offers, each gated on the fact its rule turns on:

* MANEUVERS (``maneuver``), one per (attack maneuver x enemy) the engine can
  resolve (`maneuver_effects.decode_maneuver`), gated by what the maneuver
  must follow and how it reaches him:
    - Must Follow Grab: only the man he is HOLDING (6E2 p.62);
    - Must Follow Block: only the man whose blow he Blocked, in the Phase
      after (`reactive.blocking.block_follow_ups`);
    - Disarm / Takeaway: one offer per weapon in the target's hand
      (`kirby_combat.weapons`) --- a Disarm knocks a weapon or other thing from
      the target's hand (6E2 p.60), so a man holding nothing is not
      offered one; a Takeaway (6E2 p.67) only of a weapon he has the free
      hands for (RULING R6, `grips`);
    - FMove: a charge that can END in contact on his full Running (6E2 p.70),
      the gate `move_by` takes; everything else: within reach now;
    - WITH A WEAPON (6E2 p.92, p.99): a maneuver HD marks "used with a
      weapon" is offered once per hand-to-hand weapon of his own in his hand,
      its DCs added to the weapon's (`weapon_maneuver_power`). Without a
      Weapon Element it is a weapon style's and is not offered barehanded;
      one that adds no dice (a Killing Strike, an NND Strike, a Grab) is
      offered as it stands, with any weapon in hand.
* DISARM (``disarm``), the plain maneuver (6E2 p.60), per weapon in reach.
* PICK UP (``pick_up_weapon``), per weapon on the ground within reach, or
  within a Half Move (6E2 p.60: a Half Phase to reach the weapon and another
  Half Phase to pick it up).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from kirby_combat.actions.maneuver_effects import (
    ManeuverDamage, MustFollow, UnbuildableManeuver, decode_maneuver,
    describe_effect, describe_weapon_form, weapon_maneuver_power,
)


def _legal_action(**kw):
    from kirby_combat.enumeration import LegalAction

    return LegalAction(**kw)


def charge_connects(actor, enemy_id: str, *, scene, budget_m: float, reach_m: float) -> bool:
    """Can a charge on ``budget_m`` of Running END within ``reach_m`` of him?

    The `move_by` offer's own gate (`enumeration.py`, 6E2 p.54 + p.70): the
    Running case of `reach.closes_on`, the one copy of the question. No
    geometry to judge means no gate, the contract every scene gate in
    enumeration follows --- checked here, because `closes_on` itself never
    answers without geometry.
    """
    from kirby_combat import reach

    positions = (getattr(scene, "combatant_positions", None) or {}) if scene is not None else {}
    if positions.get(actor.id) is None or positions.get(enemy_id) is None:
        return True
    return reach.closes_on(scene, actor.id, enemy_id, mode="running",
                           budget_m=budget_m, reach_m=reach_m, session=None)


def _wielded_by(actor, *, own_attacks: list, weapons) -> list:
    """His own hand-to-hand weapon attacks that are in his hand now."""
    if weapons is None:
        return []
    in_hand: set[str] = set()
    for w in weapons.held_by(actor.id):
        if w.owner_id == actor.id:      # anybody else's is no use to him
            in_hand |= set(w.power_ids)
    return [ap for ap in own_attacks
            if not ap.is_ranged
            and str(getattr(ap, "source_id", "") or "") in in_hand]


def maneuver_offers(
    actor, *, maneuvers: list, enemies: list,
    gate_at: Callable[[str, float], str],
    friendly: Callable[[Any], str], strength: int, scene, held_target_ids: frozenset[str],
    block_follow_ups: frozenset[str], weapons, own_attacks: list, doubling,
) -> list:
    """Every ``maneuver`` offer (see the module docstring).

    ``gate_at(enemy_id, reach_m)`` is enumeration's band ('direct' | 'close'
    | 'block') for a blow reaching ``reach_m``. Each form is gated at its
    own reach, `actions.reach.maneuver_reach_m`: barehanded his own (6E2
    p.54), with a weapon the weapon's (6E2 p.99, p.201; 6E1 p.284), the
    same figure the resolution rolls at.
    """
    from kirby_combat.actions.reach import maneuver_reach_m
    from kirby_combat.grips import hand_to_take
    from kirby_combat.hero_view import WeaponUse

    out: list = []
    running_m = float(actor.hero.characteristic_value("RUNNING") or 0)
    wielded = _wielded_by(actor, own_attacks=own_attacks, weapons=weapons)
    for mv in maneuvers:
        if not getattr(mv, "is_attack", False) or getattr(mv, "category_is_ranged", False):
            continue
        # ONLY WHAT THE ENGINE CAN RESOLVE. A refused maneuver is not offered:
        # the menu does not promise what the resolver would have to
        # approximate.
        try:
            effect = decode_maneuver(mv)
        except UnbuildableManeuver:
            continue
        name = getattr(mv, "name", None) or "Maneuver"
        does = describe_effect(effect, strength=int(strength), doubling=doubling)
        # The forms he can make it in: None is barehanded, an AttackPower is
        # with that weapon, its DCs on the weapon's (6E2 p.99).
        use = WeaponUse(mv.weapon_use)
        adds_dice = (effect.damage is ManeuverDamage.NORMAL
                     and effect.must_follow is not MustFollow.GRAB)
        forms: list = []
        if use is not WeaponUse.WEAPON_ONLY or (wielded and not adds_dice):
            forms.append((None, does))
        if use is not WeaponUse.BAREHANDED and adds_dice:
            for ap in wielded:
                try:
                    form = weapon_maneuver_power(ap, mv, effect, velocity_mps=0.0,
                                                 doubling=doubling)
                except UnbuildableManeuver:
                    continue
                vel = (f" +1 DC per {effect.velocity_divisor}m of velocity"
                       if effect.velocity_divisor else "")
                forms.append((ap, f"{describe_weapon_form(form)}{vel} with his {ap.name}"))
        for enemy in enemies:
            if effect.must_follow is MustFollow.GRAB and enemy.id not in held_target_ids:
                continue
            if effect.must_follow is MustFollow.BLOCK and enemy.id not in block_follow_ups:
                continue
            # Each form reaches as far as IT does (`maneuver_reach_m`).
            in_reach = []
            for with_ap, form_does in forms:
                reach = maneuver_reach_m(actor, with_ap)
                if effect.fmove:
                    if not charge_connects(actor, enemy.id, scene=scene,
                                           budget_m=running_m, reach_m=reach):
                        continue
                elif gate_at(enemy.id, reach) != "direct":
                    # A maneuver at the end of a Half Move is not offered:
                    # `move_strike` does not compose with one.
                    continue
                in_reach.append((with_ap, form_does))
            if not in_reach:
                continue
            targets: list = [None]
            if effect.disarm or effect.grab_weapon:
                if weapons is None:
                    continue
                targets = list(weapons.held_by(enemy.id))
                if effect.grab_weapon:
                    # RULING R6 (controller, 2026-12-03): what he wrenches
                    # away (6E2 p.67) goes into the hands it needs, as a
                    # pickup does; with them full there is no Take
                    # (`grips.hand_to_take`).
                    free = weapons.free_hands_of(actor.id)
                    targets = [t for t in targets
                               if hand_to_take(free, t.hands) is not None]
            for weapon in targets:
                for with_ap, form_does in in_reach:
                    suffix = f":{weapon.owner_id}:{weapon.weapon_id}" if weapon else ""
                    if with_ap is not None:
                        suffix += f":with:{with_ap.source_id}"
                    what = f" — his {weapon.name}" if weapon else ""
                    out.append(_legal_action(
                        action_id=f"maneuver:{enemy.id}:{mv.maneuver_id}{suffix}",
                        kind="maneuver", target_id=enemy.id,
                        power_xmlid="MANEUVER", power_name=name,
                        summary=(f"{name} vs {friendly(enemy)}{what} "
                                 f"(OCV {mv.ocv:+d}/DCV {mv.dcv:+d} until your next "
                                 f"phase; {form_does})"),
                        _maneuver_view=mv, _weapon=weapon, _wielded=with_ap,
                    ))
    return out


def disarm_offers(*, enemies: list, melee_gate: Callable[[str], str],
                  friendly: Callable[[Any], str], weapons) -> list:
    """The plain Disarm (6E2 p.60), per weapon in an enemy's hand in reach."""
    out: list = []
    if weapons is None:
        return out
    for enemy in enemies:
        # Reach spec §2 (extended): Disarm is a pure STR melee maneuver ---
        # offered ONLY within reach.
        if melee_gate(enemy.id) != "direct":
            continue
        for w in weapons.held_by(enemy.id):
            out.append(_legal_action(
                action_id=f"disarm:{enemy.id}:{w.owner_id}:{w.weapon_id}",
                kind="disarm", target_id=enemy.id,
                power_xmlid="DISARM", power_name="Disarm",
                summary=(f"Disarm {friendly(enemy)} of his {w.name}: half-phase, "
                         f"-2 OCV, then STR vs STR; it flies 1d6+1m (6E2 p.60)"),
                _weapon=w,
            ))
    return out


@dataclass(frozen=True)
class GroundReach:
    """How he gets to a thing on the ground: ``dest`` is None when it is in
    reach where he stands (or there is no map to measure), else the spot a
    Half Move takes him to first."""

    dest: tuple[float, float, float] | None


def ground_reach(actor, *, here, spot, scene, reach_m: float,
                 half_move_m: float) -> GroundReach | None:
    """Can he lay a hand on a thing lying at ``spot`` this Phase: in reach
    where he stands, or after a Half Move (6E2 p.60)? None when not. With no
    map (``spot`` or ``here`` None) it is in reach. Shared by every pick-up
    (`pick_up_offers`, `clip_offers.pick_up_clip_offers`)."""
    from kirby_combat import within_reach
    from kirby_combat.enumeration import _xyz_dist
    from kirby_combat.reach import movement_reach

    if spot is None or here is None or within_reach(_xyz_dist(here, spot), reach_m).in_reach:
        return GroundReach(None)
    if half_move_m <= 0.0:
        return None
    moved = movement_reach("running", here, spot, half_move_m, scene, combatant_id=actor.id)
    if not (moved.reachable and within_reach(_xyz_dist(moved.landing, spot), reach_m).in_reach):
        return None
    return GroundReach((float(spot.x), float(spot.y), float(spot.z)))


def pick_up_offers(actor, *, scene, weapons, reach_m: float, half_move_m: float) -> list:
    """One offer per weapon on the ground he can reach this Phase and has
    the hands for.

    RULING (Peter, 2026-11-27; extended to any holder 2026-12-03): it goes
    into the hands it needs (both for a Two-Handed weapon, 6E2 p.200; else
    one), so with those hands full there is no pickup (`grips.hand_to_take`).
    """
    from kirby_combat.grips import hand_to_take

    out: list = []
    if weapons is None:
        return out
    positions = (getattr(scene, "combatant_positions", None) or {}) if scene is not None else {}
    here = positions.get(actor.id)
    free = weapons.free_hands_of(actor.id)
    for w, spot in weapons.on_ground:
        if hand_to_take(free, w.hands) is None:
            continue
        whose = "your" if w.owner_id == actor.id else f"{w.owner_id}'s"
        reached = ground_reach(actor, here=here, spot=spot, scene=scene,
                               reach_m=reach_m, half_move_m=half_move_m)
        if reached is None:
            continue
        dest = reached.dest
        ammo = weapons.ammunition.get((w.owner_id, w.weapon_id))
        out.append(_legal_action(
            action_id=f"pick_up_weapon:{w.owner_id}:{w.weapon_id}",
            kind="pick_up_weapon", target_id=None,
            power_xmlid=None, power_name=w.name,
            summary=(f"{'Move to and pick' if dest else 'Pick'} up {whose} "
                     f"{w.name} (6E2 p.60)"
                     + ("" if (w.owner_id == actor.id
                               or (w.owner_id, w.weapon_id) in weapons.usable_by_another)
                        else
                        " --- it is no use to you, but he cannot have it")
                     + ("" if ammo is None else f" --- {ammo.describe()}")),
            reposition_dest=dest, _weapon=w,
        ))
    return out
