"""The condition -> CV-modifier seam.

**Why this file exists, and why it is not a change to ``hero_view.py``:**
Task 2 of ``conditions-must-bite`` was scoped to land in
``kirby_combat/hero_view.py`` ("or wherever CV reaches the resolvers --
say which and why"). ``HeroCombatStats``/``HeroCombatant`` (``hero_view.py``)
compute a combatant's CVs from ``hero`` + ``state`` only -- neither holds a
``CombatSession`` reference, and every condition this engine derives
(Stunned included) lives on the session's event log, read via
``statuses.py``/``statuses_for``. Threading a session into
``combat_stats()``/the ``ocv``/``dcv``/``omcv``/``dmcv`` properties would
mean giving a REQUIRED new parameter to methods called from many sites
across ``actions/`` and every resolver that reads ``attacker.dcv`` --
exactly the kind of ripple the plan's signature-discipline constraint
warns about, for a change that is additive by nature (nothing needs a
combatant's session-modified CV until an attack is being built). Instead,
this module is a new, free-standing, additive entry point: it reads a
``CombatSession`` + a combatant's *base* CV values and returns adjusted
ones. A caller building an ``AttackInput`` (kirby-api's driver today; this
engine's own examples/tests) calls this AFTER reading a combatant's base
CVs and BEFORE constructing the attack -- nothing existing changes shape,
and a combatant with no active condition round-trips unchanged (see
``test_unstunned_combatant_cv_is_unchanged`` in
``tests/test_stunned_enforcement.py``).

**The seam itself:** ``_CV_MODIFIER_SOURCES`` below is an ordered tuple of
``(session, combatant_id) -> dict[str, float]`` functions, one per
CV-affecting condition. Each source returns ``{}`` when its condition is
inactive, or a dict of ``*_factor`` keys (matching the convention already
established by ``Entangle.modifiers``/``Flash.modifiers``,
``kirby_combat/actions/entangle.py`` / ``actions/flash.py`` -- this module
extends that same shape to DMCV and the hit-location/Placed-Shot factor,
which those two don't touch) when active. ``cv_modifiers_for`` folds every
source's factors together by MULTIPLICATION, never by ``min()`` or a
hardcoded if/elif chain -- so a combatant under two conditions at once
(e.g. Stunned AND Entangled) gets both penalties compounded automatically,
and no source needs to know any other source exists.

**A prediction this docstring used to make, and what actually happened.**
It said the next spec (sense-affecting powers: Flash, Darkness, Images --
6E2 p.9's CV penalties for a character who cannot perceive his opponent
with a Targeting Sense) would "plug in by adding ONE more entry to
``_CV_MODIFIER_SOURCES``", with nothing in ``cv_modifiers_for``,
``CVModifiers`` or ``apply_cv_factor`` needing to change, because
``Flash.modifiers`` already computed the value. **That was wrong on both
counts**, and the second seam below exists because of it: 6E2 p.9's
worked example puts one combatant at DIFFERENT CVs against DIFFERENT
opponents in the same Segment, and states the mitigated case as a flat
-1 DCV rather than a factor. Neither fits a
``(session, combatant_id) -> factors`` source. See
``_PER_OPPONENT_CV_MODIFIER_SOURCES`` and ``kirby_combat.sense_penalties``.
The original seam is unchanged and still takes every
opponent-independent condition.
"""
from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession


# ---------------------------------------------------------------------------
# Stunned's own CV-window derivation
# ---------------------------------------------------------------------------

def _stunned_or_recovering(session: "CombatSession", combatant_id: str) -> bool:
    """True while Stunned OR recovering from being Stunned.

    6E2 p.39 (condition modifier table) gives these as two SEPARATE rows
    with the IDENTICAL penalty: "Stunned -> DCV 1/2, hit locations 1/2"
    and "Recovering from being Stunned -> DCV 1/2, hit locations 1/2".

    ``statuses.py``'s ``_is_stunned`` already derives the narrower
    ``stunned`` status id, and — by that function's own documented
    design — clears it at the START of the combatant's recovery Phase,
    matching 6E2 p.106-107's narrative text (he is no longer Stunned when his
    DEX comes up in the Segment, and has his full DCV again). That clear edge
    is right for the ``stunned`` status id. But p.39's penalty is a SEPARATE
    row that does not lift at that same instant --
    recovering-from-being-Stunned is its own condition with
    its own matching penalty -- so a CV-modifier source that gated only
    on ``STUNNED in statuses_for(...)`` would drop the penalty too early.
    The exact width of that extension -- one Segment (the recovery
    Segment itself), NOT one full Phase -- is derived and grounded in
    ``statuses.py::stunned_or_recovering_for``'s own docstring (see its
    CORRECTED WINDOW section, including the residual approximation it
    documents); this function does not re-derive it.

    As of Task 3 (``conditions-must-bite``), this is a thin wrapper over
    ``statuses.py::stunned_or_recovering_for`` -- the SAME wider window is
    also the one 6E2 p.106's "can take no Actions... cannot move... [is]
    unaffected by Presence Attacks" sentence names, so Task 3's action
    denials (``actions/reactive/abort.py``, ``scene/movement_legality.py``,
    ``pre_attacks/presence.py``) need the identical fold. Kept as its own
    named function here (rather than calling ``statuses_for`` directly at
    each CV-modifier call site) so this module's own contract -- "how
    Stunned contributes to the CV seam" -- stays readable as one
    self-contained unit; the fold itself now lives in exactly one place.
    """
    from kirby_combat.statuses import stunned_or_recovering_for

    return stunned_or_recovering_for(session, combatant_id)


def _stunned_cv_modifiers(session: "CombatSession", combatant_id: str) -> dict[str, float]:
    """Stunned's contribution to the seam.

    6E2 p.106, "Stunning": a Stunned man's DCV and DMCV fall at once to half,
    and so do the Placed Shot modifiers against him. 6E2 p.39's condition table
    confirms both DCV and hit-location factors for Stunned AND for recovering
    from being Stunned (see ``_stunned_or_recovering`` above for why both are
    covered by one check). DMCV is named explicitly in the p.106 quote but is
    not a row of its own on p.39's table (that table predates this engine's
    DMCV field); this module treats it identically to DCV since the p.106
    text gives it the identical "drop to 1/2".
    """
    if not _stunned_or_recovering(session, combatant_id):
        return {}
    return {"dcv_factor": 0.5, "dmcv_factor": 0.5, "hit_location_factor": 0.5}


#: The maneuvers that buy extra attacks with the actor's own defence
#: (6E2 p.71-76 Multiple Attack, at several men or several times at one, and p.56 Sweep). All of them leave
#: the attacker at ½ DCV for the Phase, which is the PRICE of the extra
#: shots -- without it the maneuver is strictly better than a single attack
#: and there is no reason ever to take one.
_HALF_DCV_MANEUVERS = frozenset({"multiple_attack", "rapid_fire", "sweep"})


def _took_a_multi_attack(session: "CombatSession", combatant_id: str) -> bool:
    """Did this combatant spend their current Phase on a multi-shot maneuver?

    Folded forward out of the log, like every other condition here: the
    flag is set by the maneuver's own ``ActionResolved`` and cleared on the
    next ``SegmentAdvanced`` into one of this combatant's Phase segments --
    the same approximation ``_is_stunned`` makes, and for the same reason
    (this layer folds a log, not a live DEX-ordered position).
    """
    from kirby_combat.tables import segments_for_spd

    combatant = session.combatants.get(combatant_id)
    if combatant is None:
        return False
    try:
        phase_segments = set(segments_for_spd(int(combatant.combat_stats().spd)))
    except Exception:                                   # noqa: BLE001
        phase_segments = set()

    active = False
    for evt in session.event_log:
        kind = getattr(evt, "kind", None)
        if kind == "ActionResolved":
            payload = getattr(evt, "result_payload", None) or {}
            author = getattr(getattr(evt, "author", None), "id", None)
            if (
                author == combatant_id
                and payload.get("kind") in _HALF_DCV_MANEUVERS
            ):
                active = True
        elif kind == "SegmentAdvanced" and active:
            if not phase_segments or evt.to_segment in phase_segments:
                active = False
    return active


def _multi_attack_cv_modifiers(session: "CombatSession", combatant_id: str) -> dict[str, float]:
    """The ½ DCV a multi-shot maneuver costs its user.

    THE PRICE THAT WAS NOT BEING CHARGED. `MultipleAttack.compute` returns
    ``dcv_factor=0.5`` and the resolver recorded it, and NOTHING read it --
    only Stunned and Presence were registered here. So a Multiple Attack
    had an OCV cost and no defensive one, which makes it strictly better
    than a single attack whenever more than one enemy is in front of you.

    Measured on the O.K. Corral benchmark: with the ladder visible the
    model still chose `multiple_attack` in 10 of 12 Phases -- and it was
    RIGHT to. Against DCV 4 the ladder 5/3/1/-1 is worth about 1.6 expected
    hits against 0.74 for a single shot. The maneuver was not being
    over-chosen; it was under-priced.
    """
    if not _took_a_multi_attack(session, combatant_id):
        return {}
    return {"dcv_factor": 0.5}


def _sense_penalty_cv_modifiers(
    session: "CombatSession", combatant_id: str, opponent_id: str,
    combat_type: str,
) -> dict[str, float]:
    """The inability-to-sense contribution to the seam (6E2 p.9).

    Thin delegation to ``kirby_combat.sense_penalties``, which owns the
    rule, the Targeting/Nontargeting distinction, and the Nontargeting
    PER Roll that mitigates it. Kept as a named function here so this
    module's seam still reads as a list of conditions.
    """
    from kirby_combat.sense_penalties import sense_penalty_modifiers

    return sense_penalty_modifiers(session, combatant_id, opponent_id, combat_type)


def _presence_cv_modifiers(
    session: "CombatSession", combatant_id: str,
) -> dict[str, float]:
    """A landed Presence Attack's contribution to the seam (6E2 p.139).

    Thin delegation to ``pre_attacks/presence_effects.py``, which owns the
    tier ladder and its durations. Opponent-INDEPENDENT: an awed character
    is at half DCV against everyone, so this belongs here rather than in
    ``_PER_OPPONENT_CV_MODIFIER_SOURCES``.

    Its factors are 0.5 (awed) and 0.0 (cowed, overwhelmed) -- both grounded
    values ``apply_cv_factor`` already accepts, so this needed no new
    arithmetic. Cowed is the engine's SECOND real producer of the "a 0.0
    factor is applied last" branch; 6E2 p.9's Ranged OCV was the first.
    """
    from kirby_combat.pre_attacks.presence_effects import presence_cv_modifiers

    return presence_cv_modifiers(session, combatant_id)


def _illusion_cv_modifiers(
    session: "CombatSession", combatant_id: str,
) -> dict[str, float]:
    """A man lost in an EGO+30 Mental Illusion (6E1 p.251): such men are generally at half DCV, sometimes at 0.

    RULING: the usual case, 1/2 DCV. The 0 DCV and the "lesser reduction" for
    an illusion of a combat scene are GM options the engine does not take.
    """
    from kirby_combat.mental.continuing import illusions_believed

    if any(i.entranced for i, _e in illusions_believed(session, combatant_id)):
        return {"dcv_factor": 0.5}
    return {}


def _entangle_cv_modifiers(
    session: "CombatSession", combatant_id: str,
) -> dict[str, float]:
    """An Entangled man, physically or in a Mental Paralysis (an Entangle,
    6E1 p.219): his limbs are bound and his DCV is 0
    (6E1 p.217). `ENTANGLED_DCV_FACTOR` has said so since 0.7.2 and nothing
    in the fight read it."""
    from kirby_combat.actions.entangle import ENTANGLED_DCV_FACTOR, Entangle

    if Entangle.is_entangled(session, combatant_id)[0]:
        return {"dcv_factor": ENTANGLED_DCV_FACTOR}
    return {}


def _concentration_cv_modifiers(
    session: "CombatSession", combatant_id: str,
) -> dict[str, float]:
    """Concentrating on a power (6E1 p.374): at lowered DCV (half or 0, as the Limitation is worth) until his next Phase. See
    `kirby_combat/concentration.py`."""
    from kirby_combat.concentration import concentrating

    live = concentrating(session, combatant_id)
    if live is None:
        return {}
    return {"dcv_factor": live.dcv.factor}


def _brace_cv_modifiers(session: "CombatSession", combatant_id: str) -> dict[str, float]:
    """1/2 DCV while braced (6E2 p.62; DCV table 6E2 p.39), in any fight.
    The rule and its end live in `actions.brace`."""
    from kirby_combat.actions.brace import brace_cv_modifiers

    return brace_cv_modifiers(session, combatant_id)


#: Ordered sources folded into ``cv_modifiers_for``. THIS tuple is the
#: seam: add one more ``(session, combatant_id) -> dict`` entry here for a
#: new CV-affecting condition (see the module docstring's sense-affecting-
#: powers example). Nothing else in this module needs to change.
_CV_MODIFIER_SOURCES: tuple[
    Callable[["CombatSession", str], dict[str, float]], ...
] = (
    _stunned_cv_modifiers,
    _presence_cv_modifiers,
    _multi_attack_cv_modifiers,
    _illusion_cv_modifiers,
    _entangle_cv_modifiers,
    _concentration_cv_modifiers,
    _brace_cv_modifiers,
)


# ---------------------------------------------------------------------------
# The per-opponent seam (6E2 p.9)
# ---------------------------------------------------------------------------
#
# **Why a SECOND tuple rather than widening the first.** The module
# docstring above predicted that sense-affecting powers would "plug in by
# adding ONE more entry to ``_CV_MODIFIER_SOURCES``... Nothing in
# ``cv_modifiers_for``, ``CVModifiers``, or ``apply_cv_factor`` needs to
# change for that to work". **That prediction was wrong, and the reason it
# was wrong is the whole shape of this section**, so it is corrected here
# rather than quietly worked around: 6E2 p.9's example (the blind man) has one
# combatant at DIFFERENT CVs against DIFFERENT opponents in the same
# Segment (-1 DCV against the man he hears, 1/2 DCV against everyone else), and it
# expresses the mitigated case as a FLAT -1, which ``apply_cv_factor``
# refuses by design. A ``(session, combatant_id) -> factors`` source can
# express neither. So the existing seam is kept exactly as it is -- every
# opponent-independent condition (Stunned, and whatever follows it) still
# goes there and nothing about it changed -- and per-opponent conditions
# get their own tuple with the two extra pieces of context they need.
#
# Sources here return the same ``*_factor`` keys plus, optionally,
# ``*_delta`` keys for a flat modifier the book states as an integer.
def _ground_cv_modifiers(
    session: "CombatSession", combatant_id: str, opponent_id: str,
    combat_type: str,
) -> dict[str, float]:
    """Where he is standing -- or lying -- against this opponent.

    PRONE (6E2 p.51, p.129). A man lying prone is at half DCV; and from
    Groundfighting, a man on the ground is at half DCV against standing
    attackers but full DCV against other men on the ground, and attacking from
    the ground costs -2 OCV in HTH and at range. Per opponent, because the
    halving depends on whether the OTHER man is down too. Prone was set (Trip,
    Knockback, a fall) and changed no CV until this.

    A NARROW SURFACE (6E2 p.39): on a narrow footing (a tightrope, a ledge) DCV
    -2. Read off the Surface he stands on (`is_precarious`).

    NOT BUILT: Groundfighting's untrained -2 OCV / 1/2 DCV between two
    prone men and PS: Groundfighting (both GM options on p.129).
    """
    from kirby_combat.statuses import PRONE, statuses_for

    out: dict[str, float] = {}
    if PRONE in statuses_for(session, combatant_id):
        out["ocv_delta"] = -2
        if PRONE not in statuses_for(session, opponent_id):
            out["dcv_factor"] = 0.5
    if getattr(session, "scene", None) is not None:
        from kirby_combat.impact import precarious_under

        if precarious_under(session, combatant_id):
            out["dcv_delta"] = -2
    return out


def _climbing_cv_modifiers(
    session: "CombatSession", combatant_id: str, opponent_id: str,
    combat_type: str,
) -> dict[str, float]:
    """A man on a wall (6E2 p.48-49): -1 DCV on an easy face, half DCV on a
    difficult one. Per-opponent only because the -1 is a flat delta, which
    only this seam carries; it is the same against everybody. See
    `climbing_state`."""
    from kirby_combat.climbing_state import climbing_cv_modifiers

    return climbing_cv_modifiers(session, combatant_id, opponent_id, combat_type)


def _wound_cv_modifiers(
    session: "CombatSession", combatant_id: str, opponent_id: str,
    combat_type: str,
) -> dict[str, float]:
    """Impairing wounds (6E2 p.113; Western Hero p.154): a leg is -2 DCV, a
    head -2 to his CVs. Per-opponent only because a flat delta rides this
    seam; it is the same against everybody. See `wounds`."""
    from kirby_combat.wounds import wound_cv_modifiers

    return wound_cv_modifiers(session, combatant_id)


_PER_OPPONENT_CV_MODIFIER_SOURCES: tuple[
    Callable[["CombatSession", str, str, str], dict[str, float]], ...
] = (
    _sense_penalty_cv_modifiers,
    _ground_cv_modifiers,
    _climbing_cv_modifiers,
    _wound_cv_modifiers,
)


@dataclass(frozen=True)
class CVModifiers:
    """A SUMMARY of composed CV factors from every active condition --
    see ``cv_modifiers_for``'s docstring for what this is (and is not)
    safe to use for.

    1.0 = no effect on that CV. Reported here as the plain product of
    every active source's factor -- e.g. Stunned x a hypothetical
    0.5-DCV condition would report ``dcv_factor=0.25`` -- never by
    ``min()`` or an override, so no condition's contribution needs to
    know any other condition exists. This product is a fine thing to
    compare against 1.0/0.5 ("is anything affecting this CV, and is it
    exactly one halving") but is NOT the value ``effective_dcv_for`` and
    friends compute a multi-condition result from: they hand each source's
    own factor to ``fold_cv``, which halves ONCE however many sources ask
    and cuts to 0 last (RULING F14, 6E2 p.36-37) -- a 0.25 here is two
    halving sources, not a quarter.
    """

    ocv_factor: float = 1.0
    dcv_factor: float = 1.0
    omcv_factor: float = 1.0
    dmcv_factor: float = 1.0
    #: Applies to the OCV penalty an ATTACKER suffers for a Placed Shot
    #: against this combatant (6E2 p.106: and so are the Placed Shot modifiers
    #: against him) -- not one of this combatant's own CVs.
    hit_location_factor: float = 1.0


def cv_modifiers_for(session: "CombatSession", combatant_id: str) -> CVModifiers:
    """The seam's public entry point: a SUMMARY of every active
    condition's CV contribution, as one composed ``CVModifiers``.

    Returns the all-1.0 default for a combatant with no active
    CV-affecting condition, so a caller that always applies this (even to
    a combatant it hasn't checked for conditions) gets today's behaviour
    back unchanged.

    **This composed value is informational, not a computation recipe.**
    Its fields are the plain product of every active source's factor for
    that CV (e.g. two independent 0.5-DCV conditions active at once would
    report ``dcv_factor=0.25``) -- useful for a caller asking "is
    anything at all affecting this combatant's DCV right now", which is
    all today's tests need (only one source, Stunned, is wired into
    ``_CV_MODIFIER_SOURCES``, so no field here is ever anything but 1.0
    or 0.5 in practice yet). It must NOT be fed into ``apply_cv_factor``
    when more than one source could be simultaneously active: 6E2 p.39
    only grounds a SINGLE halving's arithmetic (and its negative-CV
    variant), not a composed fraction like 0.25 -- see
    ``apply_cv_factor``'s docstring for why, and ``fold_cv``
    below (used by ``effective_dcv_for``/``effective_dmcv_for``/
    ``effective_ocv_for``) for how this module actually computes a
    multi-condition result: every addition, then ONE halving however many
    sources ask for it, then the cut to 0 (RULING F14, 6E2 p.36-37).
    """
    factors = {
        "ocv_factor": 1.0, "dcv_factor": 1.0, "omcv_factor": 1.0,
        "dmcv_factor": 1.0, "hit_location_factor": 1.0,
    }
    for source in _CV_MODIFIER_SOURCES:
        for key, value in source(session, combatant_id).items():
            factors[key] *= value
    return CVModifiers(**factors)


def apply_cv_factor(base: int, factor: float) -> int:
    """Apply ONE condition's CV factor to a base int CV/penalty value.

    **Grounded by 6E2 p.39's halving clause, quoted in full because the
    sign-dependent arithmetic is easy to get backwards (and this module
    shipped that exact bug once -- see git history on this docstring):**

    > a man already at negative OCV who takes a halving penalty adds half of
    that negative OCV again, rounding as usual: OCV -4 becomes -6 (-4 and half
    of -4), and OCV -3 becomes -4.

    So halving a POSITIVE (or zero) CV shrinks it toward zero as expected
    (``ceil(base * 0.5)``: 8 -> 4, 5 -> ceil(2.5) -> 3), but halving a
    NEGATIVE CV makes it WORSE -- computed as ``cv + cv/2`` (i.e.
    ``cv * 1.5``), per the page's own worked examples: -4 -> ceil(-6.0) =
    -6 (exact); -3 -> ceil(-4.5) = -4. Both are pinned as tests in
    ``tests/test_stunned_enforcement.py``
    (``test_apply_cv_factor_matches_6e2_p39_negative_worked_examples``).
    "Normal rounding rules apply" is 6E2 p.39 invoking 6E1 p.14's general
    HERO rounding rule BY NAME (round to the nearest whole number in the
    character's favor, a half going whichever way helps him). **This IS an
    extrapolation, not a direct citation, and an earlier version of this
    docstring was right to call it one -- a later revision overstated it and
    that overstatement is corrected here.** 6E1 p.14's actual text is scoped to
    Character Point arithmetic (round any cost worked out by multiplying or
    dividing in the Player Character's favor) -- it is not a general-purpose
    combat-math rule, and it names the PLAYER CHARACTER specifically, not "the
    character" generically (see ``apply_hit_location_factor`` below for where
    that distinction actually bites). 6E2 p.39 borrows the ROUNDING
    DIRECTION ("round toward whoever benefits") for a combat-CV context
    p.14 was never written for; applying it here is defensible -- 6E2
    p.39 itself invokes "normal rounding rules" by name, so SOME external
    rounding rule has to fill that gap, and p.14 is the only one HERO 6E
    defines -- but it is extrapolation, and this docstring says so rather
    than dressing it up as a direct hit.

    **This function is for a combatant's own CV (OCV/DCV/OMCV/DMCV)
    only.** The hit-location/Placed-Shot factor is deliberately NOT
    routed through here -- see ``apply_hit_location_factor`` below for
    why p.39's sign-aware stacking rule does not apply to it.

    **Grounded only for factor 1.0 (no-op), 0.5 (halving, both branches
    above), and 0.0 (a condition that overrides a CV to 0 outright, e.g.
    6E2 p.9's Ranged unperceived-opponent OCV -- not produced by any
    source wired into this engine today, but planned for the
    sense-affecting-powers spec).** Nothing in this engine calls this
    function with any other factor -- ``_stunned_cv_modifiers`` only ever
    emits 0.5, and multi-condition composition goes through ``fold_cv``
    below, which calls this ONCE with 0.5 however many sources halve (RULING
    F14, 6E2 p.36-37) and applies a 0.0 itself, last; it never
    pre-multiplies factors into an ungrounded fraction. Any other factor has no page to ground its
    negative-CV arithmetic in yet, so rather than silently inventing one
    (this task's explicit brief), this function refuses it outright.
    """
    if factor == 1.0:
        return base
    if factor == 0.0:
        return 0
    if factor != 0.5:
        raise ValueError(
            f"apply_cv_factor: factor {factor!r} is not grounded in 6E2 "
            "p.39 (only 1.0, 0.5, and 0.0 are -- see this function's "
            "docstring); refusing to invent an arithmetic rule the book "
            "doesn't give."
        )
    if base < 0:
        # 6E2 p.39: halving a negative CV makes it WORSE (cv + cv/2).
        return math.ceil(base * 1.5)
    return math.ceil(base * 0.5)


def apply_hit_location_factor(base_penalty: int, factor: float) -> int:
    """Apply a hit-location/Placed-Shot factor to a base OCV penalty.

    **Deliberately separate from ``apply_cv_factor``, not a shared code
    path.** 6E2 p.39's sign-aware halving clause (a halving penalty on a
    negative OCV adds half that negative value again) describes STACKING a new
    penalty ON TOP OF a combatant's own already-penalized OCV -- a "penalty on
    a penalty" scenario where the compounding effect is meant to make
    things worse. The hit-location factor is a different thing: 6E2 p.106
    states its own, unambiguous direction in the same sentence that sets
    up DCV/DMCV halving -- The Placed Shot modifiers against him (a Stunned
    target) "drop to half" -- i.e. the table constant itself
    (``tables.py::HIT_LOCATIONS[...]["ocvMod"]``, e.g. Head's -8)
    is HALVED IN MAGNITUDE, unconditionally making it a smaller penalty,
    because a Stunned target is explicitly easier to aim at. There is no
    "already negative and now suffers a further penalty" framing here --
    the base value already IS the full penalty, and the whole point of
    the rule is to shrink it. Running it through ``apply_cv_factor``'s
    sign-aware formula would do the opposite of what p.106 says (e.g.
    -8 -> -12, a WORSE penalty against a Stunned target than an unstunned
    one) -- confirmed as a real bug caught during review of this module
    and fixed by giving this its own function rather than reusing
    ``apply_cv_factor``.

    Formula: ``math.ceil(base_penalty * factor)`` unconditionally (no
    sign branch). For a negative base, ``math.ceil`` rounds toward zero
    (less negative), which always shrinks the penalty's magnitude --
    consistent with 6E2 p.106's own stated direction ("drop to half",
    a smaller penalty), not derived from 6E1 p.14. **p.14 does NOT
    ground this rounding choice the way an earlier version of this
    docstring claimed:** p.14 is a Character-Point cost rule that rounds
    in favor of the PLAYER CHARACTER specifically (round in the Player
    Character's favor), and this function's caller is whichever combatant is
    making the Placed Shot -- against a Stunned target, that is routinely an
    NPC attacking a PC, the OPPOSITE of p.14's stated beneficiary. Rounding
    toward zero here is grounded directly in 6E2 p.106's own "drop to half"
    language (a smaller penalty is what "half" of a penalty means, regardless
    of who is rolling), not smuggled in as an extension of p.14's PC-favoring
    rule to whichever side happens to attack: -8 * 0.5 = -4.0 -> -4
    (exact); an odd penalty like -5 * 0.5 = -2.5 -> ceil -> -2 (smaller
    penalty, not -3).

    Same grounded-factor restriction as ``apply_cv_factor`` (1.0, 0.5, or
    0.0 only) -- refuses anything else rather than inventing arithmetic
    for it.
    """
    if factor == 1.0:
        return base_penalty
    if factor == 0.0:
        return 0
    if factor != 0.5:
        raise ValueError(
            f"apply_hit_location_factor: factor {factor!r} is not "
            "grounded in 6E2 p.106 (only 1.0, 0.5, and 0.0 are -- see "
            "this function's docstring)."
        )
    return math.ceil(base_penalty * factor)


#: The factors a CV can take: none, one halving, or the cut to 0.
_CV_FACTORS = frozenset({1.0, 0.5, 0.0})


class CombatValue(StrEnum):
    """WHICH combat value a fold is folding. Named, not inferred, because the
    book treats them differently at the floor: a DCV cannot be reduced below
    0, whatever modifiers apply, while an OCV may go negative (6E2 p.37,
    codex p.39).

    The value is the key `cv_parts` and the condition sources use
    (``"dcv"`` -> ``dcv_factor`` / ``dcv_delta``).
    """

    OCV = "ocv"
    DCV = "dcv"
    OMCV = "omcv"
    DMCV = "dmcv"

    @property
    def floored_at_zero(self) -> bool:
        """6E2 p.37 (codex p.39): a DCV never goes below 0.

        DMCV is floored the same way. 6E2 (codex p.41) says Mental Combat
        works just as normal combat does with MCV in place of CV, which
        carries the DCV floor across; 6E1 p.150 puts an unconscious mind at
        DMCV 0 and names no lower value. RULING (round 4, 2026-12-06): no
        negative DMCV, as the book states it for DCV only. Cost if wrong: a mentalist driven below DMCV 0 would be
        hit a point or two more easily than the engine says. (Mental rolls
        are still outside F14's one fold, a Known limit, so today only
        `effective_dmcv_for` reads this.)"""
        return self in (CombatValue.DCV, CombatValue.DMCV)


def fold_cv(base: int, *, cv: CombatValue, additions: Iterable[int],
            factors: Iterable[float]) -> int:
    """THE ONE FOLD of a combat value (RULING F14, controller 2026-12-06).

    6E2 p.36-37 (codex p.38-39), paraphrased: the base, then every
    additive modifier (Skill Levels, weapon, maneuver, Combat Modifiers,
    the Range Modifier, anything else); THEN the modifiers that halve it,
    and a CV is halved ONCE however many halving modifiers apply (codex
    p.197 restates it for a Vehicle: 1/2 DCV, not 1/4); a cut to 0 is a
    percentage reduction and is applied last of all. So:

    1. ``base + sum(additions)`` -- an OCV may be negative here (codex p.39);
    2. at most one halving, by `apply_cv_factor` (a negative OCV gets worse);
    3. a 0.0 factor anywhere makes the answer 0, and nothing after it
       changes that;
    4. a DCV (and a DMCV, `CombatValue.floored_at_zero`) is never below 0,
       whatever modifiers apply (codex p.39). Only an OCV stays negative; the
       target number ``OCV + 11 - DCV`` then charges it, which is the book's
       "add it to the target's DCV and roll at OCV 0".

    ``cv`` names the value being folded and has no default: step 4 turns on
    it, and a fold that guessed would floor an OCV or let a DCV go negative.

    SUPERSEDES the sequential composition this module used to make
    (`_fold_cv_factors`: "halve it, then halve the result again"), which
    cited p.39 for the opposite of what its checklist says. Every reader
    folds through here: `_effective_cv` (the condition-only CVs the brief
    reads), `folded_ocv` (the Block, Rolling With A Punch and the odds that
    price a Block), `resolve_to_hit` (every Attack Roll, both doors, the
    Grab's own roll, the menu's "needs N-", and the odds that price them),
    and the Multiple Attacker Bonus's floor.

    ``factors`` are 1.0, 0.5 or 0.0; anything else raises (no proportion
    other than a halving or a cut is grounded).
    """
    if not isinstance(cv, CombatValue):
        raise TypeError(
            f"fold_cv: cv must be a CombatValue (OCV, DCV, OMCV, DMCV); got {cv!r}")
    factors = list(factors)
    stray = [f for f in factors if f not in _CV_FACTORS]
    if stray:
        raise ValueError(
            f"a CV factor is 1.0, 0.5 or 0.0 (6E2 p.36-37); got {stray}")
    if 0.0 in factors:
        return 0
    value = int(base) + sum(int(a) for a in additions)
    if 0.5 in factors:
        value = apply_cv_factor(value, 0.5)
    if cv.floored_at_zero:
        value = max(0, value)
    return value


def apply_cv_delta(base: int, delta: int) -> int:
    """Apply a FLAT CV modifier — plain integer addition, no rounding.

    Separate from ``apply_cv_factor`` because it is a different kind of
    thing, and the difference is exactly what 6E2 p.9's example (the blind man)
    turns on. The blind man, blinded but hearing the man he hears, is "-1 DCV... in HTH
    Combat" against him: an 8 DCV becomes 7. Routing that through
    ``apply_cv_factor`` would mean inventing a factor (0.875 for THIS
    combatant, something else for the next), which that function refuses
    outright and rightly so -- the page states a modifier, not a
    proportion, and a proportion would give a different answer for every
    starting DCV.

    No rounding rule is invoked because none is needed: both operands are
    integers. No sign branch either -- 6E2 p.39's sign-aware clause is
    scoped to a further penalty that would HALVE a CV, which this is not.
    """
    return base + int(delta)


def _factors_for(session: "CombatSession", combatant_id: str, key: str) -> list[float]:
    """The raw, per-source list of factors for one CV -- e.g.
    ``key="dcv_factor"`` returns one entry per source in
    ``_CV_MODIFIER_SOURCES`` that touches DCV. Feeds ``fold_cv`` (through
    ``cv_parts``), which needs to know WHICH sources halve and which cut to
    0, not their product: kept separate from ``cv_modifiers_for`` because
    that function returns a pre-multiplied SUMMARY (see its docstring).
    """
    return [
        source(session, combatant_id).get(key, 1.0)
        for source in _CV_MODIFIER_SOURCES
    ]


def _per_opponent_modifiers(
    session: "CombatSession", combatant_id: str, against: str | None,
    combat_type: str,
) -> list[dict[str, float]]:
    """Every per-opponent source's dict, or ``[]`` when no opponent is named.

    Naming no opponent is the honest answer for a caller asking "what is
    this combatant's DCV" in the abstract: 6E2 p.9's penalties do not
    HAVE an opponent-independent value (the blind man is simultaneously 4 DCV and
    7 DCV), so returning nothing is better than picking one arbitrarily.
    It is also what keeps every pre-existing call site unchanged.
    """
    if against is None:
        return []
    return [
        source(session, combatant_id, against, combat_type)
        for source in _PER_OPPONENT_CV_MODIFIER_SOURCES
    ]


@dataclass(frozen=True)
class CVParts:
    """What the fight's conditions do to one combatant's CV, unfolded:
    their flat ``additions`` and their ``factors`` (1.0 / 0.5 / 0.0), for a
    caller that folds them WITH its own modifiers (`fold_cv`, F14).
    """

    additions: tuple[int, ...]
    factors: tuple[float, ...]


def cv_parts(
    session: "CombatSession", combatant_id: str, key: str, *,
    against: str | None, combat_type: str,
) -> CVParts:
    """Every condition's contribution to ``key`` ("ocv", "dcv", "omcv",
    "dmcv"): the opponent-independent sources (Stunned, ...) and, when
    ``against`` names an opponent, the per-opponent ones (6E2 p.9).

    ADJUSTMENTS ARE NOT HERE: an Aid or Drain changes the characteristic
    itself (6E1 p.137), so it is already in the base `combat_stats()`
    gives; a second fold would apply it twice.
    """
    factor_key, delta_key = f"{key}_factor", f"{key}_delta"
    per_opponent = _per_opponent_modifiers(session, combatant_id, against,
                                           combat_type)
    factors = _factors_for(session, combatant_id, factor_key)
    factors += [m.get(factor_key, 1.0) for m in per_opponent]
    additions = [int(m[delta_key]) for m in per_opponent if delta_key in m]
    return CVParts(additions=tuple(additions),
                   factors=tuple(f for f in factors if f != 1.0))


def _effective_cv(
    session: "CombatSession", combatant_id: str, key: str, base: int,
    against: str | None, combat_type: str,
) -> int:
    """The base CV with every condition folded on, by `fold_cv` (F14):
    the conditions' additions, one halving, the cut to 0. A reader that
    adds modifiers of its own (range, a maneuver) must not add them to
    this number -- that would put them after the halving -- but fold
    `cv_parts` with them instead, as `resolve_to_hit` and `folded_ocv` do.
    """
    parts = cv_parts(session, combatant_id, key, against=against,
                     combat_type=combat_type)
    return fold_cv(base, cv=CombatValue(key), additions=parts.additions,
                   factors=parts.factors)


def effective_dcv_for(
    session: "CombatSession", combatant_id: str, *,
    against: str | None = None, combat_type: str = "hth",
) -> int:
    """This combatant's DCV as modified by every active condition.

    ``against`` names the opponent this DCV is being read against, and
    ``combat_type`` (``"hth"`` / ``"ranged"``) the kind of combat between
    them. Both are optional and default to today's behaviour: without
    ``against``, only the opponent-independent conditions (Stunned, &c.)
    are folded, so every pre-existing call site returns exactly what it
    did before. With it, 6E2 p.9's inability-to-sense penalties apply --
    and they genuinely differ per opponent, which is why they cannot be
    folded without one.
    """
    combatant = session.combatants[combatant_id]
    return _effective_cv(session, combatant_id, "dcv",
                         combatant.combat_stats().dcv, against, combat_type)


def effective_dmcv_for(
    session: "CombatSession", combatant_id: str, *,
    against: str | None = None, combat_type: str = "hth",
) -> int:
    """This combatant's DMCV as modified by every active condition.

    No per-opponent source touches DMCV today: 6E2 p.9's penalties are
    stated for OCV and DCV, and this module does not extend them to the
    mental CVs on its own authority (Stunned's DMCV halving is written
    down on p.106 in as many words; nothing comparable is written for the
    inability to sense).
    """
    combatant = session.combatants[combatant_id]
    return _effective_cv(session, combatant_id, "dmcv",
                         combatant.combat_stats().dmcv, against, combat_type)


def effective_omcv_for(
    session: "CombatSession", combatant_id: str, *,
    against: str | None = None, combat_type: str = "hth",
) -> int:
    """This combatant's OMCV as modified by every active condition.

    The mental Attack Roll's own half of the fold. Nothing sets
    ``omcv_factor`` today -- Stunned halves DCV and DMCV, not the offensive
    values (6E2 p.106) -- so this returns the base OMCV with any Aid or
    Drain applied. It exists so `mental/attack_roll.py` asks the same door
    the physical to-hit asks, and the day a condition does touch OMCV it
    lands in one place.
    """
    combatant = session.combatants[combatant_id]
    return _effective_cv(session, combatant_id, "omcv",
                         combatant.combat_stats().omcv, against, combat_type)


def effective_ocv_for(
    session: "CombatSession", combatant_id: str, *,
    against: str | None = None, combat_type: str = "hth",
) -> int:
    """This combatant's OCV as modified by every active condition.

    No source in ``_CV_MODIFIER_SOURCES`` sets ``ocv_factor`` (Stunned
    does not touch OCV per 6E2 p.106/p.39 -- only DCV/DMCV/hit
    locations), so without ``against`` this still returns the base OCV.
    The per-opponent seam does set it: 6E2 p.9's 1/2 OCV in HTH and **0
    OCV at Range** against an opponent the combatant cannot perceive with
    a Targeting Sense -- the engine's first producer of the 0.0 factor,
    which ``fold_cv`` applies last of all (codex p.39).
    """
    combatant = session.combatants[combatant_id]
    return _effective_cv(session, combatant_id, "ocv",
                         combatant.combat_stats().ocv, against, combat_type)


def folded_ocv(
    session: "CombatSession", combatant_id: str, *, against: str,
    combat_type: str, additions: Iterable[int],
) -> int:
    """His OCV against ``against`` for a roll that is not an attack on a man:
    the Block (6E2 p.59), Rolling With A Punch (6E2 p.90) and the odds that
    price a Block. The fight's conditions (`cv_parts`) and the Grab in
    progress between the two men (6E2 p.66: -3 against his grabber, 1/2
    against anyone else) folded WITH the caller's own ``additions`` (the
    maneuver's OCV, each further Block's -2, p.90's -2) in the book's order
    (RULING F14, `fold_cv`): every addition, then one halving, then the cut.

    Those readers took `effective_ocv_for` -- already halved -- and added
    their maneuver after it, and read no Grab at all; a held Martial
    Blocker rolled at 11 where the book gives 6 (size-rereview3.md B1-B3).
    The attack doors fold through `resolve_to_hit`, which takes the same
    parts and the same Grab off its `AttackInput`.
    """
    from kirby_combat.grappling import grab_cv, session_holds

    parts = cv_parts(session, combatant_id, CombatValue.OCV, against=against,
                     combat_type=combat_type)
    grab = grab_cv(session_holds(session), attacker=combatant_id, target=against)
    return fold_cv(
        session.combatants[combatant_id].combat_stats().ocv, cv=CombatValue.OCV,
        additions=[*parts.additions, grab.ocv_delta, *additions],
        factors=[*parts.factors, grab.ocv_factor])
