"""HERO System 6E to-hit resolution.

Formula: Roll 3d6 <= (OCV + 11 - DCV) to hit.
"""
from __future__ import annotations

from kirby_cost.engine.csl import Breadth, Reach, reaches

from kirby_combat.models import AttackInput, ToHitResult
from kirby_combat.tables import HIT_LOCATIONS, range_penalty as _range_penalty
from kirby_combat.template import CombatTemplate

_DEFAULT_ROLL = 11


def _csl_reaches(csl, power) -> bool:
    """Whether this Combat Skill Level covers ``power`` (6E1 p.72).

    The rule is kirby-cost's (`kirby_cost.engine.csl.reaches`), so the
    builder's limits and this roll read one rule: HTH / Ranged / All reach
    by range, a single / small group / large group level reaches the
    attacks its words name -- the power's own name or its framework's (a
    BROAD level is usually written across a framework: LUMEN-CV1's "with
    Power Over Light And Heat Multipower"). ``is_ranged`` is `AttackPower`'s
    own derived field, the one the reach gate and the blind-penalty row
    read.

    THIS ENGINE'S READING OF DOUBT: kirby-cost answers UNKNOWN when a
    level's words cannot say, and a fight reads that as "does not reach".
    Guessing would hand out All Attacks at the single-attack price, and an
    over-generous reading of a build is how a sim quietly makes everyone
    better than they were paid for.

    A level handed in by hand with no breadth ("") reads as All Attacks,
    as it always has: its caller has already decided what it covers.
    """
    name = (getattr(csl, "breadth", "") or "all").upper()
    breadth = Breadth[name] if name in Breadth.__members__ else None
    answer = reaches(breadth, getattr(csl, "named_attacks", "") or "",
                     (getattr(power, "name", None), getattr(power, "framework_name", None)),
                     power.is_ranged)
    return answer is Reach.YES


def range_penalty_of(attack: AttackInput) -> int:
    """The Range Modifier this attack's roll takes (6E2 p.40; step six of
    an Attack Roll, 6E2 p.38): 0 for a power bought No Range Modifier (6E1
    p.346), and 0 when the power has no range or no distance is given.

    The one reading: `resolve_to_hit` applies it, and the attack door
    (`actions/recording._fold_session_cvs`) and the Area aim read it to fold
    a Brace (6E2 p.62), which can cancel it up to 0 and no further.
    """
    if attack.power.no_range_modifier:
        return 0
    if attack.power.range_m is not None and attack.distance_m is not None:
        return _range_penalty(attack.distance_m)
    return 0


def resolve_to_hit(attack: AttackInput, template: CombatTemplate) -> ToHitResult:
    """Compute the to-hit result for a single attack.

    Parameters
    ----------
    attack:
        All inputs for this attack (attacker, target, power, dice, modifiers).
    template:
        Campaign-level settings (e.g. use_hit_locations).

    Returns
    -------
    ToHitResult
        Fully populated result including hit/miss, margin, effective stats,
        and a human-readable audit trail.
    """
    audit: list[str] = []

    # ------------------------------------------------------------------
    # 1. Base OCV from attacker
    # ------------------------------------------------------------------
    base_ocv = attack.attacker.ocv
    audit.append(f"Base OCV: {base_ocv}")

    # ------------------------------------------------------------------
    # 2. OCV modifier (maneuver / situational)
    # ------------------------------------------------------------------
    ocv_mod = attack.ocv_modifier
    if ocv_mod != 0:
        audit.append(f"OCV modifier (maneuver/situational): {ocv_mod:+d}")

    # ------------------------------------------------------------------
    # 3. Range penalty
    #    Applied only if the power has a range AND distance is provided.
    # ------------------------------------------------------------------
    rng_penalty = 0
    if attack.power.no_range_modifier:
        # 6E1 p.346. The audit must say WHY it is zero: a zero that was
        # bought with an Advantage and a zero that means "nobody measured"
        # are different facts, and for a long time this line only ever
        # reported the second one.
        audit.append("Range penalty: 0 (No Range Modifier)")
    elif attack.power.range_m is not None and attack.distance_m is not None:
        rng_penalty = range_penalty_of(attack)
        audit.append(
            f"Range penalty ({attack.distance_m}m): {rng_penalty:+d}"
        )
    else:
        audit.append("Range penalty: 0 (HTH or distance not specified)")

    # ------------------------------------------------------------------
    # 4. Combat Skill Level bonus
    #    Sum levels for CSLs allocated to "ocv" or "any".
    # ------------------------------------------------------------------
    csl_bonus = sum(
        csl.levels
        for csl in attack.attacker.csls
        if csl.applies_to in ("ocv", "any") and _csl_reaches(csl, attack.power)
    )
    if csl_bonus != 0:
        audit.append(f"CSL bonus (ocv/any): +{csl_bonus}")

    # ------------------------------------------------------------------
    # 5. Hit location penalty
    #    Applied only if aim is set AND template.use_hit_locations is True.
    # ------------------------------------------------------------------
    hl_penalty = 0
    if attack.aim is not None and template.use_hit_locations:
        loc = HIT_LOCATIONS.get(attack.aim)
        if loc is not None:
            hl_penalty = loc["ocvMod"]
            audit.append(
                f"Hit location aim ({attack.aim}): {hl_penalty:+d} OCV"
            )
        else:
            audit.append(f"Hit location aim ({attack.aim}): unknown location, no penalty")
    else:
        if attack.aim is not None and not template.use_hit_locations:
            audit.append("Hit location penalty: 0 (use_hit_locations is OFF in template)")
        else:
            audit.append("Hit location penalty: 0 (no aim specified)")

    # ------------------------------------------------------------------
    # 6. Effective OCV
    # ------------------------------------------------------------------
    # FIRING INTO MELEE (6E2 p.45): the other bodies are Behind Cover, so
    # the shot takes their OCV penalty. A DELTA, not a factor -- the page
    # treats it as an ordinary Behind Cover modifier, and the same
    # paragraph's example prices half-cover at -2 OCV.
    melee_cover_ocv = int(getattr(attack, "melee_cover_ocv", 0) or 0)
    if melee_cover_ocv:
        audit.append(
            f"Firing into melee: {melee_cover_ocv:+d} OCV for the other "
            f"bodies (6E2 p45)")

    # THE BOOK'S ORDER (RULING F14, `cv_modifiers.fold_cv`; 6E2 p.36-37):
    # every addition above, THEN one halving however many sources ask
    # (a Grab in progress, 6E2 p.66: 1/2 OCV against anyone but the man
    # in the hold; a condition's `ocv_factors`), THEN the cut to 0 (6E2
    # p.9's 0 OCV at Range), last of all. This halved the base before the
    # additions and halved again for each source: a man held at 20m was
    # OCV 1 where the book gives 3.
    from kirby_combat.cv_modifiers import CombatValue, fold_cv

    ocv_factors = [attack.grab_ocv_factor, *attack.ocv_factors]
    effective_ocv = fold_cv(
        base_ocv, cv=CombatValue.OCV,
        additions=[ocv_mod, rng_penalty, csl_bonus, hl_penalty, melee_cover_ocv],
        factors=ocv_factors)
    audit.append(
        f"Effective OCV: {base_ocv} {ocv_mod:+d} (mod) {rng_penalty:+d} (range)"
        f" +{csl_bonus} (CSL) {hl_penalty:+d} (location)"
        f"{f' {melee_cover_ocv:+d} (melee)' if melee_cover_ocv else ''}"
        f"{f' x{sorted(set(ocv_factors) - {1.0})}' if set(ocv_factors) - {1.0} else ''}"
        f" = {effective_ocv}"
    )

    # ------------------------------------------------------------------
    # 7. Effective DCV
    # ------------------------------------------------------------------
    base_dcv = attack.target.dcv
    dcv_mod = attack.dcv_modifier
    # THE SAME ORDER (F14): the DCV's additions, then one halving --
    # a Grab in progress (6E2 p.66: both men 1/2 DCV), Surprised (6E2 p.52:
    # 1/2 DCV, `resolution/surprise.py`), a condition's `dcv_factors`
    # (Stunned, 6E2 p.106; the p.9 row) -- however many apply, then the cut
    # to 0. Surprised and Stunned used to halve twice (DCV 5 -> 2). And never
    # below 0, whatever modifiers apply (codex p.39): a DCV 3 man under -5
    # is DCV 0, not -2 that every attacker would have been paid for.
    from kirby_combat.cv_modifiers import CombatValue, fold_cv

    surprise = getattr(attack, "surprise", None)
    dcv_factors = [attack.grab_dcv_factor, *attack.dcv_factors]
    if surprise is not None and surprise:
        dcv_factors.append(surprise.dcv_factor)
        audit.append(f"{surprise}: DCV x{surprise.dcv_factor}")
    effective_dcv = fold_cv(base_dcv, cv=CombatValue.DCV, additions=[dcv_mod],
                            factors=dcv_factors)
    audit.append(
        f"Effective DCV: {base_dcv} {dcv_mod:+d} (modifier)"
        f"{f' x{sorted(set(dcv_factors) - {1.0})}' if set(dcv_factors) - {1.0} else ''}"
        f" = {effective_dcv}"
    )

    # ------------------------------------------------------------------
    # 8. Target number
    # ------------------------------------------------------------------
    target_number = effective_ocv + 11 - effective_dcv
    audit.append(
        f"Target number: {effective_ocv} + 11 - {effective_dcv} = {target_number}"
    )

    # ------------------------------------------------------------------
    # 9. Roll
    #    Use first three dice from dice.to_hit; default to 11 if empty.
    # ------------------------------------------------------------------
    dice = attack.dice.to_hit[:3]
    if dice:
        roll = sum(dice)
        audit.append(f"Roll: {dice} = {roll}")
    else:
        roll = _DEFAULT_ROLL
        audit.append(f"Roll: (no dice provided, defaulting to {_DEFAULT_ROLL})")

    # ------------------------------------------------------------------
    # 10. Hit / miss
    # ------------------------------------------------------------------
    # 6E2 p.37: a 3 always hits and an 18 always misses, whatever the CVs. Absent
    # until 2026-10-26, so a target number of 2 made a man unhittable and one of
    # 18 made him unmissable.
    hit = roll == 3 or (roll != 18 and roll <= target_number)
    # Margin is whole-valued by construction, but arrives as a float
    # when OCV/DCV flow from canon HDC imports (the cost engine's
    # characteristic_value() returns float). Normalize once so
    # ToHitResult.margin honours its int annotation and the audit's
    # {:+d} format works for either input shape.
    margin = int(target_number - roll)
    outcome = "HIT" if hit else "MISS"
    audit.append(
        f"Result: {roll} vs {target_number} — {outcome}"
        f" (margin: {margin:+d})"
    )

    return ToHitResult(
        hit=hit,
        roll=roll,
        target_number=target_number,
        margin=margin,
        effective_ocv=effective_ocv,
        effective_dcv=effective_dcv,
        range_penalty=rng_penalty,
        hit_location_penalty=hl_penalty,
        csl_bonus=csl_bonus,
        audit=audit,
    )
