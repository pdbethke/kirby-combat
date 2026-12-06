"""What an attack is worth before it is rolled, under the rules.

The resolver answers "what did this roll do". A seat that chooses needs
"what will it do, on average", and that is the same rules asked over every
roll the dice can make --- so it lives here, beside the resolver, and asks
the resolver's own functions: `resolve_to_hit` / `resolve_mental_to_hit`
for each 3d6 total, `actions.autofire.burst_hits_on` for a burst's hits,
`resolution.damage_taken.damage_taken` (the attack door's damage step) for
each damage roll, `area_attack_roll` for an area, `Block.resolve` for a
Block.

LIFTED FROM kirby-ai (`kirby_ai/sim/ev.py`, `kirby_ai/reactions.py`,
2026-11-10). It sat there with its own "ENGINE GAP: kirby-combat ... owns no
probability" note, assembled the damage step from pieces and so missed the
Penetrating minimum, and priced a damage roll by its TOTAL, which is wrong
wherever the faces matter (a Normal attack's BODY, Penetrating's minimum).
Here every damage roll is a real roll: the joint distribution of (total,
Normal BODY) over the dice, one representative roll per pair.

PURE. Nothing here rolls a die, writes an event or touches a session's log.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import Any

_FACES = (1, 2, 3, 4, 5, 6)


# ---------------------------------------------------------------------------
# The dice
# ---------------------------------------------------------------------------

@lru_cache(maxsize=None)
def sum_pmf(dice: int) -> tuple[tuple[int, float], ...]:
    """The exact distribution of the total of ``dice`` d6, as (total, p)."""
    pmf: dict[int, float] = {0: 1.0}
    for _ in range(max(0, dice)):
        rolled: dict[int, float] = {}
        for total, p in pmf.items():
            for face in _FACES:
                rolled[total + face] = rolled.get(total + face, 0.0) + p / 6.0
        pmf = rolled
    return tuple(sorted(pmf.items()))


def chance_of_rolling(at_most: int) -> float:
    """P(3d6 <= ``at_most``)."""
    return sum(p for total, p in sum_pmf(3) if total <= int(at_most))


def dice_totalling(count: int, total: int) -> list[int]:
    """``count`` faces summing to ``total``, for a question that reads only
    the total (an Attack Roll, a Skill Roll)."""
    faces = [1] * count
    left = total - count
    for i in range(count):
        take = min(5, left)
        faces[i] += take
        left -= take
        if left <= 0:
            break
    return faces


@lru_cache(maxsize=None)
def damage_rolls(dice: int) -> tuple[tuple[tuple[int, ...], float], ...]:
    """Every distinct (total, Normal BODY) ``dice`` d6 can show, as one real
    roll each with its probability.

    A damage roll is read by its total (Normal STUN, Killing BODY) and by
    its Normal BODY (0 for a 1, 1 for a 2-5, 2 for a 6: a Normal attack's
    BODY, and Penetrating's minimum, 6E1 p.342). Any two rolls agreeing on
    both read the same, so one stands for all of them.
    """
    from kirby_combat.resolution.damage import _body_for_normal_die

    states: dict[tuple[int, int], tuple[float, tuple[int, ...]]] = {(0, 0): (1.0, ())}
    for _ in range(max(0, dice)):
        nxt: dict[tuple[int, int], tuple[float, tuple[int, ...]]] = {}
        for (total, body), (p, roll) in states.items():
            for face in _FACES:
                key = (total + face, body + _body_for_normal_die(face))
                q, example = nxt.get(key, (0.0, roll + (face,)))
                nxt[key] = (q + p / 6.0, example)
        states = nxt
    return tuple((roll, p) for (p, roll) in sorted(states.values(), key=lambda v: v[1]))


def split_rolls(power: Any, whole: int) -> tuple[tuple[list[int], float], ...]:
    """Every roll a Reduced Penetration attack's dice can show, as faces in
    the order the attack door reads them (first packet, then second; a
    packet's 1/2d6 last within it, `reduced_penetration`), with its
    probability (6E1 p.388).

    Each packet is enumerated by `damage_rolls` (one roll per distinct total
    and Normal BODY), so the packets stay apart: their BODY meets the
    defenses separately and must not be merged into one total.
    """
    from kirby_combat.resolution.reduced_penetration import packets_of

    out: list[tuple[list[int], float]] = [([], 1.0)]
    for packet in packets_of(power, whole):
        mine = [(list(roll) + ([h] if h is not None else []),
                 p / 6.0 if h is not None else p)
                for roll, p in damage_rolls(packet.full)
                for h in (_FACES if packet.half else (None,))]
        out = [(a + b, pa * pb) for a, pa in out for b, pb in mine]
    return tuple(out)


# ---------------------------------------------------------------------------
# Hitting
# ---------------------------------------------------------------------------

def is_mental(power: Any) -> bool:
    """Whether the engine resolves this attack through mental combat: the
    power says so (`hero_view` writes "mental" off the build's own
    ``DEFENSE="MENTAL"``)."""
    return (power.damage_type.lower() == "mental"
            or power.defense_type.lower() == "mental")


def to_hit_by_roll(attacker: Any, target: Any, power: Any, *,
                   distance_m: float | None, template: Any,
                   dcv_modifier: int = 0, ocv_modifier: int = 0):
    """``(probability, the engine's to-hit answer)`` for every 3d6 total.

    Mental attacks go through `resolve_mental_to_hit`, which charges no
    Range Modifier (6E1 p.148) and on which a Dodge's DCV does nothing.
    """
    from kirby_combat.models import AttackInput, DiceValues
    from kirby_combat.resolution.to_hit import resolve_to_hit

    mental = is_mental(power)
    for total, weight in sum_pmf(3):
        faces = dice_totalling(3, total)
        if mental:
            from kirby_combat.mental import resolve_mental_to_hit

            result = resolve_mental_to_hit(attacker, target, faces,
                                           distance_m=distance_m)
        else:
            result = resolve_to_hit(
                AttackInput(attacker=attacker, target=target, power=power,
                            distance_m=distance_m, aim=None,
                            dice=DiceValues(to_hit=faces),
                            dcv_modifier=int(dcv_modifier),
                            ocv_modifier=int(ocv_modifier), shots_fired=1),
                template)
        yield weight, result


def chance_to_hit(attacker: Any, target: Any, power: Any, *,
                  distance_m: float | None = None, template: Any,
                  dcv_modifier: int = 0, ocv_modifier: int = 0) -> float:
    """P(this attack hits him)."""
    return sum(w for w, r in to_hit_by_roll(
        attacker, target, power, distance_m=distance_m, template=template,
        dcv_modifier=dcv_modifier, ocv_modifier=ocv_modifier) if r.hit)


def expected_burst_hits(attacker: Any, target: Any, power: Any, shots: int, *,
                        distance_m: float | None = None, template: Any,
                        dcv_modifier: int = 0, ocv_modifier: int = 0) -> float:
    """The hits an Autofire burst of ``shots`` lands on him, on average (6E2
    p.42, by `burst_hits_on`)."""
    from kirby_combat.actions.autofire import burst_hits_on

    return sum(w * burst_hits_on(r, shots) for w, r in to_hit_by_roll(
        attacker, target, power, distance_m=distance_m, template=template,
        dcv_modifier=dcv_modifier, ocv_modifier=ocv_modifier))


# ---------------------------------------------------------------------------
# Damage
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Through:
    """What one hit puts through his defences, on average."""

    stun: float = 0.0
    body: float = 0.0


def average_through(power: Any, target: Any, template: Any, *,
                    distance_m: float | None) -> Through:
    """The mean STUN and BODY one hit gets through, over every roll, by the
    attack door's own damage step (`damage_taken`).

    NO HIT LOCATION: a location is rolled per shot, so a shot nobody has
    aimed is priced on the body as a whole (the no-location branch). A
    Killing attack's STUN Multiplier is rolled through the engine unless the
    template fixes it.
    """
    from kirby_combat.models import DiceValues
    from kirby_combat.resolution.damage_taken import damage_taken, trimmed_power
    from kirby_combat.resolution.reduced_by_range import dc_loss_for

    # THE DICE THE DOOR ROLLS: Reduced By Range's lost DCs (6E1 p.388) come
    # off before the roll, so the rolls enumerated are the thinned attack's.
    # `damage_taken` thins the real power itself, from the leading dice.
    shot = trimmed_power(power, dc_loss_for(power, distance_m))
    whole = int(shot.damage_dice)
    half = bool(shot.half_die)
    # An attack with no dice may still have pips: a 0d6+1 attack is +1 and
    # nothing (6E2 p.97), and so is a Reduced Penetration packet (6E1
    # p.388); the door resolves the pip (`reduced_penetration.whole_dice_rolled`).
    if (whole <= 0 and not half and not bool(shot.plus_one)
            and not power.reduced_penetration):
        return Through()
    killing = power.damage_type == "killing"
    half_faces = _FACES if half else (None,)
    mult_faces = (_FACES if killing
                  and template.killing_stun_mult_fixed is None
                  else (None,))
    stun = body = 0.0
    if power.reduced_penetration:
        for faces, p in split_rolls(shot, whole):
            for m in mult_faces:
                taken = damage_taken(power, target, DiceValues(
                    damage=faces, stun_multiplier=[m] if m is not None else []),
                    template, distance_m=distance_m)
                stun += p / len(mult_faces) * taken.stun
                body += p / len(mult_faces) * taken.body
        return Through(stun=stun, body=body)
    weight_each = 1.0 / (len(half_faces) * len(mult_faces))
    for roll, p in damage_rolls(whole):
        for h in half_faces:
            faces = list(roll) + ([h] if h is not None else [])
            for m in mult_faces:
                taken = damage_taken(power, target, DiceValues(
                    damage=faces, stun_multiplier=[m] if m is not None else []),
                    template, distance_m=distance_m)
                stun += p * weight_each * taken.stun
                body += p * weight_each * taken.body
    return Through(stun=stun, body=body)


@dataclass(frozen=True)
class Expected:
    """What an attack does to one man, on average, before it is rolled."""

    chance_to_hit: float
    hits: float
    stun: float
    body: float


def expected(attacker: Any, target: Any, power: Any, *, shots: int = 1,
             distance_m: float | None = None, template: Any,
             dcv_modifier: int = 0, ocv_modifier: int = 0) -> Expected:
    """P(hit), the hits (a burst of ``shots``, 6E2 p.42; 1 for one shot)
    and the STUN and BODY through his defences. Each Autofire hit is its own
    damage roll against them (6E2 p.42: every Autofire shot is an attack of
    its own)."""
    kw = dict(distance_m=distance_m, template=template,
              dcv_modifier=dcv_modifier, ocv_modifier=ocv_modifier)
    chance = chance_to_hit(attacker, target, power, **kw)
    hits = (expected_burst_hits(attacker, target, power, shots, **kw)
            if shots > 1 else chance)
    if hits <= 0.0:
        return Expected(chance, 0.0, 0.0, 0.0)
    each = average_through(power, target, template, distance_m=distance_m)
    return Expected(chance, hits, hits * each.stun, hits * each.body)


def area_chance(session: Any, attacker: Any, named: Any, power: Any, *,
                template: Any) -> float:
    """P(an Area Of Effect use hits its point), by the engine's own roll
    against the point (6E1 p.319: DCV 3; DCV 0 within 2m or No Range)."""
    from kirby_combat.actions.area_attack import area_attack_roll
    from kirby_combat.models import AttackInput, DiceValues

    return sum(w for total, w in sum_pmf(3) if area_attack_roll(session, AttackInput(
        attacker=attacker, target=named, power=power, distance_m=None, aim=None,
        dice=DiceValues(to_hit=dice_totalling(3, total)), shots_fired=1), template).hit)


def expected_area(session: Any, attacker: Any, named: Any, target: Any,
                  power: Any, *, template: Any) -> Expected:
    """What an area aimed at ``named`` does to ``target``, on average.

    RULING: a hit on the point lands on him at full dice, a miss misses him.
    The engine moves a missed point (`area_attack._deviate`) and an
    Explosion loses dice with distance; neither is priced, so a man near the
    edge is priced as if at the centre. Reduced By Range (6E1 p.388) is
    priced, by his distance from the shooter.
    """
    chance = area_chance(session, attacker, named, power, template=template)
    if chance <= 0.0:
        return Expected(0.0, 0.0, 0.0, 0.0)
    # A Reduced By Range area thins by HIS distance from the shooter, as the
    # Area door does (6E1 p.388; RULING (controller, 2026-12-03)). Read only
    # for that power: any other needs no distance. No position raises there.
    distance = None
    if power.reduced_by_range:
        from kirby_combat.actions.area_attack import distance_between

        distance = distance_between(session, attacker.id, target.id)
    each = average_through(power, target, template, distance_m=distance)
    return Expected(chance, chance, chance * each.stun, chance * each.body)


def block_chance(defender: Any, attacker: Any, *, session: Any) -> float:
    """P(his Block succeeds) against ``attacker`` (6E2 p.57), as the roll
    makes it: his Block OCV (`blocking.block_ocv`: his own Block maneuver's
    OCV and the fight's conditions and Grab, folded once, RULING F14)
    against the attacker's OCV with HIS conditions and Grab folded
    (`cv_modifiers.folded_ocv`).

    ``session`` is required: the sheet alone priced a Block the fight's own
    roll does not make (a held Martial Blocker priced at 13- where he rolls
    8-). Priced as his FIRST Block of the Phase; the attack's own modifiers
    are not known until it is thrown.
    """
    from kirby_combat.actions.reactive.block import Block
    from kirby_combat.actions.reactive.blocking import block_ocv
    from kirby_combat.cv_modifiers import folded_ocv
    from kirby_combat.sense_penalties import HTH

    if session is None:
        raise ValueError("block_chance needs the fight's session: the Block "
                         "is priced as the fight rolls it (RULING F14)")
    blocker = block_ocv(session, defender.id, attacker.id, blocks_before=0)
    attacker_ocv = folded_ocv(session, attacker.id, against=defender.id,
                              combat_type=HTH, additions=())
    return sum(p for total, p in sum_pmf(3) if Block.resolve(
        blocker_ocv=blocker, blocker_dice=dice_totalling(3, total),
        attacker_ocv=attacker_ocv).success)


# ---------------------------------------------------------------------------
# Stunning (6E2 p.104) and Coordinated Attacks (6E2 p.44)
# ---------------------------------------------------------------------------

def stun_through_pmf(power: Any, target: Any, template: Any, *,
                    distance_m: float | None) -> tuple[tuple[int, float], ...]:
    """The distribution of STUN one hit gets through, as (stun, p), by the
    attack door's own damage step (`damage_taken`), over every roll."""
    from kirby_combat.models import DiceValues
    from kirby_combat.resolution.damage_taken import damage_taken, trimmed_power
    from kirby_combat.resolution.reduced_by_range import dc_loss_for

    # THE DICE THE DOOR ROLLS: Reduced By Range's lost DCs (6E1 p.388) come
    # off before the roll, so the rolls enumerated are the thinned attack's.
    # `damage_taken` thins the real power itself, from the leading dice.
    shot = trimmed_power(power, dc_loss_for(power, distance_m))
    whole = int(shot.damage_dice)
    half = bool(shot.half_die)
    # An attack with no dice may still have pips: a 0d6+1 attack is +1 and
    # nothing (6E2 p.97), and so is a Reduced Penetration packet (6E1
    # p.388); the door resolves the pip (`reduced_penetration.whole_dice_rolled`).
    if (whole <= 0 and not half and not bool(shot.plus_one)
            and not power.reduced_penetration):
        return ((0, 1.0),)
    killing = power.damage_type == "killing"
    half_faces = _FACES if half else (None,)
    mult_faces = (_FACES if killing
                  and template.killing_stun_mult_fixed is None
                  else (None,))
    each = 1.0 / (len(half_faces) * len(mult_faces))
    pmf: dict[int, float] = {}
    if power.reduced_penetration:
        for faces, p in split_rolls(shot, whole):
            for m in mult_faces:
                stun = damage_taken(power, target, DiceValues(
                    damage=faces, stun_multiplier=[m] if m is not None else []),
                    template, distance_m=distance_m).stun
                pmf[stun] = pmf.get(stun, 0.0) + p / len(mult_faces)
        return tuple(sorted(pmf.items()))
    for roll, p in damage_rolls(whole):
        for h in half_faces:
            faces = list(roll) + ([h] if h is not None else [])
            for m in mult_faces:
                stun = damage_taken(power, target, DiceValues(
                    damage=faces, stun_multiplier=[m] if m is not None else []),
                    template, distance_m=distance_m).stun
                pmf[stun] = pmf.get(stun, 0.0) + p * each
    return tuple(sorted(pmf.items()))


def _convolve(a: dict[int, float], b: tuple[tuple[int, float], ...]) -> dict[int, float]:
    out: dict[int, float] = {}
    for x, p in a.items():
        for y, q in b:
            out[x + y] = out.get(x + y, 0.0) + p * q
    return out


def chance_to_stun(attacker: Any, target: Any, power: Any, *, con: int,
                   shots: int = 1, coordinated: bool = False,
                   already_pooled: int = 0, distance_m: float | None = None,
                   template: Any, dcv_modifier: int = 0,
                   ocv_modifier: int = 0) -> float:
    """P(this attack leaves him Stunned), before it is rolled.

    6E2 p.104: Stunned when the STUN one attack does after defences
    "exceeds his CON" (strictly greater, as `determine_status_changes`
    reads it). An Autofire hit is its own attack (6E2 p.42), so on its own a
    burst Stuns if any one hit does. COORDINATED (6E2 p.44) the strike is
    one attack: the STUN of every hit is added to what the window has
    already dealt him this Segment (``already_pooled``, the engine's
    `coordination.pooled_stun`) and the total is checked against CON ---
    the way the engine folds it. This is what makes several Penetrating or
    Armor Piercing attacks, each short of his CON, Stun a man together.
    """
    from kirby_combat.actions.autofire import burst_hits_on

    per_hit = stun_through_pmf(power, target, template, distance_m=distance_m)
    # Summed directly, not as 1 - P(<= CON): a roll that can never get past
    # CON is exactly 0, not 1 - 0.999...
    over_con = sum(p for s, p in per_hit if s > con)
    pooled_by_hits: dict[int, dict[int, float]] = {0: {0: 1.0}}

    def pooled(k: int) -> dict[int, float]:
        if k not in pooled_by_hits:
            pooled_by_hits[k] = _convolve(pooled(k - 1), per_hit)
        return pooled_by_hits[k]

    total = 0.0
    for weight, result in to_hit_by_roll(
            attacker, target, power, distance_m=distance_m, template=template,
            dcv_modifier=dcv_modifier, ocv_modifier=ocv_modifier):
        hits = burst_hits_on(result, shots) if shots > 1 else (1 if result.hit else 0)
        if hits <= 0:
            continue
        if coordinated:
            p = sum(q for s, q in pooled(hits).items() if already_pooled + s > con)
        else:
            p = 0.0 if over_con <= 0.0 else 1.0 - (1.0 - over_con) ** hits
        total += weight * p
    return total
