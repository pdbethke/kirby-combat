"""The resolvers — one per action kind the engine can execute.

``registry.py`` holds the mechanism (the decorator, the dispatch, the
raise); this file holds the work, and is the one that grows as the driver
carve-out proceeds. Splitting them keeps the dispatch readable while the
resolver list heads toward the 52 kinds enumeration can offer.

Every resolver here has the same shape::

    @resolves("<kind>")
    def _(session, actor, action, *, template, roller) -> ResolvedAction

and the same discipline: call the engine's existing rule, never re-derive
one. Where a resolver must decide something the books do not govern --- the
placement of an Image decoy, say --- that is labelled a JUDGEMENT at the
point of decision rather than smuggled in as though it were RAW.
"""
from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from kirby_combat.identity import build_in_play
from kirby_combat.models import DiceValues
from kirby_combat.actions.recording import (
    resolve_attack_in_session, resolve_mental_blast_in_session,
)
from kirby_combat.enumeration import LegalAction, is_down
from kirby_combat.sense_penalties import HTH
from kirby_combat.loop.registry import (
    ResolvedAction, UnresolvableAction, _events_since, resolves,
)
from kirby_combat.resolution.reduced_penetration import whole_dice_rolled

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession
    from kirby_combat.template import CombatTemplate


def _range_to(session, actor, target) -> float | None:
    """Metres between two combatants, or None when the map cannot say.

    THE RANGE MODIFIER WAS NEVER CHARGED. Every attack resolver here
    passed `distance_m=None`, so `resolution/to_hit.py` logged "Range
    penalty: 0 (HTH or distance not specified)" on every ranged attack
    this engine has ever resolved -- a revolver at twenty metres hit as
    easily as one pressed against a coat. 6E2's table was right,
    `range_penalty()` read it correctly, and nothing supplied the input.

    The distance was already being measured twice over: `distances_from`
    computes it to gate the MENU, and `Brief.bearings` prints it for
    whatever is choosing. Only resolution never asked.

    NONE IS NOT ZERO. A fight with no Scene, or a combatant the Scene has
    no position for, has an UNKNOWN range -- and `to_hit` charges nothing
    when it is unknown, which is the behaviour every scene-less fight and
    most of this suite depends on.
    """
    scene = getattr(session, "scene", None)
    if scene is None:
        return None
    from kirby_world.geometry import distance_3d
    from kirby_world.occupancy import position_of

    here = position_of(scene, getattr(actor, "id", None))
    there = position_of(scene, getattr(target, "id", None))
    if here is None or there is None:
        return None
    return distance_3d(here, there)


def _with_half_die(power, full_dice: int) -> int:
    """How many dice to ROLL for ``full_dice`` whole dice of ``power``.

    `compute_damage` reads the LAST die of `DiceValues.damage` as the
    power's ½d6 whenever `power.half_die` is set (6E2 p.98: roll the half die
    on its own). Every site here rolled `damage_dice` dice -- the whole
    dice only -- so a 4½d6 attack rolled four, `compute_damage` took the
    fourth as the half die, and the attack did 3½d6. One whole die short on
    every half-die attack in the engine: every 1½d6 HKA, every STR 15
    punch (2½d6), every half-die Blast.

    Asked of the power rather than passed as a flag so no site can forget
    it; a missile built here with `half_die=False` gets nothing added.

    AND BOTH PACKETS OF A REDUCED PENETRATION ATTACK (6E1 p.388): it is
    rolled as two halves, each with its own dice, and the count can differ
    from the whole attack's (1d6+1 Killing is 1/2d6 + 1/2d6, two dice).
    `reduced_penetration.dice_to_roll` owns that count; an unsplit attack is
    its whole dice and its half die, as before.
    """
    from kirby_combat.resolution.reduced_penetration import dice_to_roll

    return dice_to_roll(power, int(full_dice))


def _attack_dice(roller, dice_count: int) -> DiceValues:
    """Every die one attack on a PERSON needs, rolled in one place.

    THE STUN MULTIPLIER WAS NEVER ROLLED. 6E2 p.98: the STUN is a rolled STUN
    Multiplier (1/2d6) times the BODY done. `compute_damage`
    implements that exactly, reading the die from
    `DiceValues.stun_multiplier`, and not one construction site in this
    module ever wrote the field. Its fallback is 1, `(1 + 1) // 2` is 1,
    and so every killing attack came out at the template's base
    multiplier: STUN equal to BODY, forever.

    Heroic campaigns hid it. 6E2 p.98 offers the Hit Location table
    in place of a rolled STUN Multiplier and `actions/base` takes that
    branch, so the O.K. Corral's shotgun to the shoulder really did do
    x3 and the benchmark looked right. Turn Hit Locations off -- the
    default superheroic template, and everything the model-driven line
    runs on -- and the roll underneath stands exposed at its minimum.

    AND FIVE OF THE SIX SITES ROLLED NO LOCATION EITHER. Only the plain
    attack passed `hit_location`; a Push, a Haymaker, a sweep, a
    move-through and the autofire sequence did not, so a heroic fight
    quietly lost Hit Locations for exactly the dramatic attacks most
    likely to decide it.

    Both dice are rolled WHETHER OR NOT the campaign uses them, which is
    the rule this module already followed for the location: resolution
    ignores a value the template does not want, and rolling
    unconditionally keeps ONE dice sequence for a given seed instead of
    two that diverge by template.
    """
    return DiceValues(
        to_hit=roller.roll_dice(3, 6),
        damage=roller.roll_dice(dice_count, 6) if dice_count > 0 else [],
        hit_location=roller.roll_dice(3, 6),
        # 6E2 p.98's 1/2d6, passed as a raw d6 -- `compute_damage` does
        # the round-up halving, and has done all along.
        stun_multiplier=roller.roll_dice(1, 6),
    )



def _maybe_stray(session, actor, action, result, *, template, roller):
    """A near-miss into a melee may hit somebody else (6E2 p.43).

    A shot that misses only because of the Behind Cover penalty (by no more
    than the penalty) may have struck the cover, here another man in the melee,
    and the attacker rolls again against him with his base OCV only.

    The second shot is a whole new attack against a different man, so it
    goes through `resolve_attack_in_session` like any other rather than
    being hand-resolved here -- the stray must take his defenses, his hit
    location and his bleeding exactly as a deliberate shot would.

    Returns the ORIGINAL result when nothing strays, so the common path
    is unchanged.
    """
    if result is None or getattr(result, "to_hit", None) is None:
        return session, result
    # A RANGED attack's rule (6E2 p.43), as its penalty is
    # (`person_attack_input`): a fist that misses does not strike the man
    # in the hold beside his target.
    if not action._attack_view.is_ranged:
        return session, result
    cover = _melee_cover(session, actor, session.combatants.get(
        action.target_id), template)
    if not cover.applies or cover.other_body not in session.combatants:
        return session, result

    to_hit = result.to_hit
    if to_hit.hit:
        return session, result
    # `margin` is how much the roll beat the target number by, so a miss
    # is a negative margin and the shortfall is its magnitude.
    if not cover.strays(missed_by=abs(int(to_hit.margin))):
        return session, result

    from dataclasses import replace

    from kirby_combat.grappling import stray_ocv
    from kirby_combat.models import AttackInput
    from kirby_combat.talents.dc_talents import deadly_blow_against

    bystander = session.combatants[cover.other_body]
    # As it strikes HIM: a Deadly Blow is for the man it applies to.
    power = deadly_blow_against(session, actor.id, action._attack_view, bystander.id, as_of=None)
    stray = AttackInput(
        attacker=actor, target=bystander, power=power,
        distance_m=_range_to(session, actor, bystander), aim=None,
        dice=_attack_dice(roller, _with_half_die(power, whole_dice_rolled(power))),
        # BASE OCV ONLY, as this resolver BUILDS it: no Set and no Grab
        # factor, because the page strips Skill Levels, maneuvers and similar bonuses (6E2 p.43).
        #
        # NOT "no surprise", and not "no cover", which this comment claimed
        # while both were being applied a layer down. The stray goes
        # through `resolve_attack_in_session` exactly as a deliberate shot
        # does -- that is the whole point of routing it there -- so the
        # door folds the bystander's own conditions onto it: whether HE can
        # see the shooter (6E2 p.125), whether HE aborted to a Dodge, what
        # has been Drained off him, and the cover HE is behind. Those are
        # facts about the man taking the bullet, not the Combat Maneuvers
        # p.43 strips off the shooter.
        ocv_modifier=stray_ocv(base_ocv=actor.combat_stats().ocv,
                               effective_ocv=to_hit.effective_ocv)
        - actor.combat_stats().ocv, shots_fired=1
    )
    session, stray_result = resolve_attack_in_session(
        session, stray, template, action_type="attack", roller=roller,
    )
    # THE STRAY CAN FAIL TO GO OFF. 6E1 p.392's Activation Roll is made at
    # the door, so the second shot makes its own -- and a power that does
    # not fire comes back with `to_hit=None`. Reading `.hit` off that
    # raised AttributeError out of the middle of the Phase, past
    # `on_unresolvable="skip"`, on any Activation-limited weapon fired into
    # a melee. `_maybe_stray` guards `to_hit is None` on the INCOMING
    # result and nothing guarded this one.
    stray_to_hit = getattr(stray_result, "to_hit", None)
    if stray_to_hit is None:
        outcome = "the weapon did not go off (6E1 p392)"
    else:
        outcome = "HIT" if stray_to_hit.hit else "missed"
    note = (f"Firing into melee: missed {action.target_id} by "
            f"{abs(int(to_hit.margin))}, within the "
            f"{abs(cover.ocv_penalty)} cover penalty -- the shot strayed "
            f"to {cover.other_body} (6E2 p43) and {outcome}")
    return session, replace(
        result, to_hit=replace(to_hit, audit=list(to_hit.audit) + [note]))


def _melee_cover(session, actor, target, template):
    """The other bodies between this shooter and his target (6E2 p.43).

    OPTIONAL, and so template-gated: at the GM's option.
    Returns an inert `MeleeCover` when the campaign has not asked for the
    rule, so every call site can read `.ocv_penalty` without knowing.
    """
    from kirby_combat.grappling import MeleeCover, melee_cover, session_holds

    if not getattr(template, "use_firing_into_melee", False):
        return MeleeCover()
    return melee_cover(session_holds(session), attacker=actor.id,
                       target=getattr(target, "id", ""))


def _grab_cv(session, actor, target):
    """The Grab's CV effects for this pair (Western Hero p.97).

    `kirby_combat.grappling` owns the arithmetic; this only supplies the
    reader over the live fight, the same way `_set_bonus` supplies the
    session a Set declaration lives in.
    """
    from kirby_combat.grappling import grab_cv, session_holds

    return grab_cv(session_holds(session),
                   attacker=actor.id, target=getattr(target, "id", ""))


def _set_bonus(session, actor, target) -> int:
    """+1 OCV when this actor has Set on THIS target (6E2 p.79).

    Lives here rather than inside the attack resolver because a Set is a
    session fact -- a declaration in the event log -- and the resolver
    takes an `AttackInput`, not a session. This is the same seam the
    other situational modifiers use.
    """
    from kirby_combat.actions.set_action import Set

    return Set.ocv_bonus(session, actor.id, target_id=getattr(target, "id", None))


def person_attack_input(session, actor, target, power, *, template, dice,
                        ocv_modifier: int):
    """The `AttackInput` an attack on a MAN is rolled from, before the door's
    fold (`recording.fold_with_surprise`): what only the loop knows about
    this pair. The attack resolver, the Grab's own roll and the menu's
    "needs N-" all build it here, so the number shown is the number rolled.

    ``ocv_modifier`` is the maneuver's own (a Grab's -1, 6E2 p.66); no
    default, since every caller is one maneuver or none.
    """
    from kirby_combat.models import AttackInput

    grab = _grab_cv(session, actor, target)
    return AttackInput(
        attacker=actor, target=target, power=power,
        distance_m=_range_to(session, actor, target), aim=None, dice=dice,
        # A SET THAT BOUGHT NOTHING. `Set.ocv_bonus` existed, was correct,
        # and was read by nothing but its own unit test -- so a man could
        # spend a Full Phase drawing a bead (6E2 p.79) and be no more
        # accurate for it. Asked with the TARGET because the rule grants
        # the bonus on every attack at that target, not to whatever
        # he swings at next.
        ocv_modifier=(int(ocv_modifier) + _set_bonus(session, actor, target)
                      + grab.ocv_delta),
        # A GRAB CHANGED NOTHING ABOUT ANYONE'S COMBAT ABILITY until this
        # -- so grappling was strictly free, and never worth doing to a
        # man you could simply shoot. 6E2 p.66 prices it.
        grab_ocv_factor=grab.ocv_factor,
        grab_dcv_factor=grab.dcv_factor,
        # FIRING into melee: a RANGED attack's Behind Cover penalty (6E2
        # 6E2 p.43). A punch or a Grab at a man in a hold pays none; this
        # charged a fist and a Grab the -2 (size-rereview4.md I-B).
        melee_cover_ocv=(_melee_cover(session, actor, target, template).ocv_penalty
                         if power.is_ranged else 0),
        shots_fired=1,
    )


def shown_to_hit(session, actor, target, power, *, template):
    """The to-hit an attack on ``target`` with ``power`` would roll now, for
    the menu's "OCV X vs DCV Y, needs N-" (`enumeration.restate_to_hit`):
    `person_attack_input` folded by the door's own `_fold_session_cvs` and
    `resolve_to_hit`, so the number printed is the number the roll uses.

    Rolls nothing. A Surprise roll still owed is read as the log stands
    (`recording._surprise_for`); the roll itself is made at the door.
    """
    from kirby_combat.actions.recording import _fold_session_cvs
    from kirby_combat.resolution.to_hit import resolve_to_hit

    attack = person_attack_input(session, actor, target, power,
                                 template=template, dice=DiceValues(),
                                 ocv_modifier=0)
    return resolve_to_hit(_fold_session_cvs(session, attack), template)


def menu_to_hit(session, actor, menu: list) -> list:
    """Every attack offer at a man restated with the to-hit its roll will use
    (`shown_to_hit`, `enumeration.restate_to_hit`). An offer at an Image, or
    one that prints no to-hit, is left as it is."""
    from kirby_combat.enumeration import restate_to_hit

    out = []
    for offer in menu:
        target = session.combatants.get(offer.target_id) if offer.target_id else None
        if offer._to_hit_shown is None or target is None:
            out.append(offer)
            continue
        roll = shown_to_hit(session, actor, target, offer._attack_view,
                            template=session.template)
        out.append(restate_to_hit(offer, ocv=int(roll.effective_ocv),
                                  dcv=int(roll.effective_dcv),
                                  needs=int(roll.target_number)))
    return out


@resolves("attack", "strike")
def _resolve_attack(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """A ranged or hand-to-hand attack against one target.

    The attack power comes off ``LegalAction._attack_view``, the engine-side
    handle enumeration attached when it built the offer. That handle, rather
    than a re-lookup by xmlid or name, is what keeps the right power: a
    character can hold several powers of the same xmlid, and matching on
    ``xmlid + name`` is the bug that silently killed every AOE and TRIGGER
    modifier in the corpus.

    WHAT THIS RESOLVER NO LONGER DOES. 6E2 p.125's blind penalty, p.61's
    Dodge, p.50's Surprised, 6E1 p.139's Drained CV and p.392's Activation
    Roll were all applied HERE, and by none of the other six callers that
    reach `resolve_attack_in_session` -- so a man in a Darkness field was
    blind to a punch and sighted to a move-and-strike. They live at that
    one door now (`actions/recording.py::_fold_session_cvs` and
    `_activation_check`), and what is left here is what only this resolver
    knows: the Set bonus and the Grab, both asked with THIS target.
    """
    from kirby_combat.actions.decoys import attack_decoy, is_decoy

    power = action._attack_view
    if power is None:
        raise UnresolvableAction(action.kind, action.action_id)
    # AN IMAGE OF A MAN, NOT THE MAN (6E1 p.236-237): the shot is spent on
    # nothing and the shooter rolls to see through it. See `actions/decoys`.
    if is_decoy(session, action.target_id):
        new_session, payload = attack_decoy(
            session, actor, image_id=action.target_id, power=power,
            action_kind=action.kind, template=template, roller=roller,
        )
        return ResolvedAction(
            session=new_session, kind=action.kind, action_id=action.action_id,
            result=payload, events=_events_since(session, new_session),
        )
    target = session.combatants[action.target_id]

    attack = person_attack_input(
        session, actor, target, power, template=template,
        dice=_attack_dice(roller, _with_half_die(power, whole_dice_rolled(power))),
        ocv_modifier=0)
    new_session, result = resolve_attack_in_session(
        session, attack, template, action_type="attack", roller=roller,
    )
    new_session, result = _maybe_stray(
        new_session, actor, action, result, template=template, roller=roller,
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


def _mcv_roll(session, actor, target, roller, *, omcv_modifier: int = 0):
    """The MCV Attack Roll every Mental Power makes first (6E1 p.148).

    One call for all six kinds --- see `mental/attack_roll.py` for why it is
    one door. Returns the roll; the caller records a miss and stops.
    """
    from kirby_combat.mental.attack_roll import mental_attack_roll

    return mental_attack_roll(session, actor, target, roller, omcv_modifier=omcv_modifier)


def _mental_miss(session, actor, target, action: LegalAction, to_hit) -> ResolvedAction:
    """Record a Mental Power whose MCV Attack Roll missed. No Effect Roll."""
    from kirby_combat.mental.recording import record_mental_miss

    new_session = record_mental_miss(session, actor, target, to_hit, action_type=action.kind)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=to_hit, events=_events_since(session, new_session),
    )


@resolves("mental_blast")
def _resolve_mental_blast(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """A Mental Blast. 6E1 p.247: STUN only, no BODY, no Knockback --- once
    the MCV Attack Roll has hit."""
    target = _behind_his_paralysis(session, session.combatants[action.target_id])
    to_hit = _mcv_roll(session, actor, target, roller)
    if not to_hit.hit:
        return _mental_miss(session, actor, target, action, to_hit)
    power = action._attack_view
    dice = max(1, int(getattr(power, "damage_dice", 1) or 1))
    new_session, result = resolve_mental_blast_in_session(
        session, actor, target, roller.roll_dice(dice, 6), to_hit=to_hit,
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


def _behind_his_paralysis(session, target):
    """A mental attack meets the Mental Paralysis's Mental Defense as well as
    his own (6E1 p.217); see `entangle.mentally_shielded`."""
    from kirby_combat.actions.entangle import mentally_shielded

    return mentally_shielded(session, target)


def _effect_dice(action: LegalAction, roller) -> list[int]:
    """Roll a mental power's effect dice.

    The dice count is the power's ``levels`` --- which is how enumeration
    built the offer's own summary, so the menu and the resolution agree by
    construction rather than by two readings of the same power.
    """
    power = action._attack_view
    levels = int(getattr(power, "levels", 0) or 0)
    return roller.roll_dice(max(1, levels), 6)


@resolves("mind_control")
def _resolve_mind_control(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Mind Control with an ORDER (6E1 p.253): MCV Attack Roll, then the
    Effect Roll less Mental Defense against EGO + the order's level.

    An established result is a continuing effect --- `mental/continuing.py`
    folds it forward, and the target obeys from the Phase he fails his first
    Breakout Roll. An offer without an order is a defect in whoever built
    it: the book names the order BEFORE the roll.
    """
    from kirby_combat.enumeration import _src_id
    from kirby_combat.mental.recording import resolve_mind_control_in_session

    if action.order is None:
        raise UnresolvableAction(action.kind, action.action_id)
    from kirby_combat.actions.area_effects import (
        is_area_effect, resolve_area_mind_control,
    )

    if is_area_effect(action._attack_view):
        # One order on everyone in the Area, OMCV against DMCV 3 (6E1 p.152).
        return resolve_area_mind_control(session, actor, action,
                                         template=template, roller=roller)
    target = _behind_his_paralysis(session, session.combatants[action.target_id])
    to_hit = _mcv_roll(session, actor, target, roller)
    if not to_hit.hit:
        return _mental_miss(session, actor, target, action, to_hit)
    new_session, result = resolve_mind_control_in_session(
        session, actor, target, _effect_dice(action, roller),
        order=action.order, source_id=_src_id(action._attack_view), to_hit=to_hit,
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


@resolves("mind_scan")
def _resolve_mind_scan(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """A Mind Scan for a mind the actor cannot see (6E1 p.261-264).

    The MCV Attack Roll takes the number-of-minds penalty, counted as every
    standing combatant on the field but the scanner. After a failed Mind Scan
    Effect Roll he knows roughly where the mind is and that it is there, so he
    takes the modifier two steps better (p.263) --- +4, once an earlier scan of
    this mind has hit.
    """
    from kirby_combat.enumeration import _src_id
    from kirby_combat.mental.attack_roll import mind_scan_omcv_modifier
    from kirby_combat.mental.mind_scan import COMBAT_SCAN_LEVEL
    from kirby_combat.mental.recording import resolve_mind_scan_in_session

    target = _behind_his_paralysis(session, session.combatants[action.target_id])
    minds = sum(1 for c in session.combatants.values()
                if c.id != actor.id and not is_down(c))
    modifier = mind_scan_omcv_modifier(max(1, minds))
    if _scanned_before(session, actor.id, target.id):
        modifier = min(0, modifier + 4)
    to_hit = _mcv_roll(session, actor, target, roller, omcv_modifier=modifier)
    if not to_hit.hit:
        return _mental_miss(session, actor, target, action, to_hit)
    new_session, result = resolve_mind_scan_in_session(
        session, actor, target, _effect_dice(action, roller),
        desired=COMBAT_SCAN_LEVEL, source_id=_src_id(action._attack_view), to_hit=to_hit,
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


def _scanned_before(session, scanner_id: str, target_id: str) -> bool:
    """Whether an earlier Mind Scan by this scanner found this mind."""
    for evt in session.event_log:
        if getattr(evt, "kind", None) != "ActionResolved":
            continue
        p = evt.result_payload or {}
        if (p.get("kind") == "mind_scan" and p.get("hit")
                and p.get("attacker_id") == scanner_id and p.get("target_id") == target_id):
            return True
    return False


@resolves("mental_illusion")
def _resolve_mental_illusion(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """A Mental Illusion naming its illusion (6E1 p.248): MCV Attack Roll,
    then the Effect Roll less Mental Defense against EGO + the illusion's
    level. Established, it is a continuing effect (`mental/continuing.py`)
    the target believes from the Phase he fails his first Breakout Roll.

    An offer without an illusion is a defect in whoever built it, exactly as
    a Mind Control offer without an order is: the book names it first.
    """
    from kirby_combat.enumeration import _src_id
    from kirby_combat.mental.mental_illusion import illusion_named
    from kirby_combat.mental.recording import resolve_mental_illusion_in_session

    if action.order is None:
        raise UnresolvableAction(action.kind, action.action_id)
    illusion = illusion_named(action.order)
    target = _behind_his_paralysis(session, session.combatants[action.target_id])
    to_hit = _mcv_roll(session, actor, target, roller)
    if not to_hit.hit:
        return _mental_miss(session, actor, target, action, to_hit)
    new_session, result = resolve_mental_illusion_in_session(
        session, actor, target, _effect_dice(action, roller),
        illusion=illusion,
        power_active_points=int(float(getattr(action._attack_view, "active_cost", 0) or 0)),
        source_id=_src_id(action._attack_view), to_hit=to_hit,
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


@resolves("telepathy")
def _resolve_telepathy(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Telepathy --- read the target's mind, and possibly be noticed doing it."""
    from kirby_combat.mental.recording import resolve_telepathy_in_session

    target = _behind_his_paralysis(session, session.combatants[action.target_id])
    to_hit = _mcv_roll(session, actor, target, roller)
    if not to_hit.hit:
        return _mental_miss(session, actor, target, action, to_hit)
    new_session, result = resolve_telepathy_in_session(
        session, actor, target, _effect_dice(action, roller), to_hit=to_hit,
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


def _record_outcome(session, actor, action: LegalAction, payload: dict):
    """Emit a declaration + resolution pair carrying ``payload``.

    For resolvers whose engine rule is a PURE calculator with no session of
    its own --- Presence Attacks, the mental powers --- the outcome still
    has to reach the log, because the log is what a consumer extrudes.
    Mirrors `actions/recording.py`'s pairing exactly.
    """
    import uuid
    from datetime import datetime, timezone

    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import (
        ActionDeclared, ActionResolved, make_author_combatant,
    )

    now = datetime.now(timezone.utc)
    declared = ActionDeclared(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=now,
        author=make_author_combatant(actor.id), combatant_id=actor.id,
        action_type=action.kind,
        targets=[action.target_id] if action.target_id else [],
        parameters={},
    )
    s = apply_event(session, declared)
    resolved = ActionResolved(
        id=str(uuid.uuid4()), session_id=s.id,
        sequence=len(s.event_log) + 1, timestamp=now,
        author=make_author_combatant(actor.id),
        declaration_event_id=declared.id, result_payload=payload,
    )
    return apply_event(s, resolved)


def _recorded(session, actor, action: LegalAction, result, payload: dict) -> "ResolvedAction":
    """Record a pure computer's outcome and wrap it as a ResolvedAction.

    The shape most of these resolvers share: the engine function returns an
    outcome and holds no session, so the outcome still has to reach the log
    for a consumer to extrude.
    """
    new_session = _record_outcome(session, actor, action, payload)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


#: Barrier geometry. JUDGEMENTS: 6E1 p.169 sizes a Barrier from the power's
#: Area Of Effect, which a synthetic offer does not carry. These are the
#: smallest dimensions that actually block a line between two combatants.
FORCE_WALL_STANDOFF_M = 2.0
FORCE_WALL_HALF_WIDTH_M = 3.0
FORCE_WALL_HEIGHT_M = 3.0


#: How far from the enemy a conjured decoy stands, in metres. A JUDGEMENT,
#: not RAW: 6E1 p.236 governs whether an Image is CREATED (an Attack Roll
#: against DCV 3) and whether it is BELIEVED (a PER Roll to disbelieve), and
#: says nothing about where a caster chooses to put one. Somewhere the target
#: can plainly see, close enough to be mistaken for a real combatant, is the
#: reading that makes the offer's own promise true.
DECOY_STANDOFF_M = 2.0


def _point_near_nearest_enemy(
    session: "CombatSession", actor, standoff_m: float = 2.0,
) -> tuple[float, float, float] | None:
    """A point ``standoff_m`` short of the nearest enemy, toward the caster.

    Enumeration's offer already committed to the policy --- its summary reads
    "Conjure an Image decoy near the nearest enemy" --- so the resolver
    honours that rather than inventing a second one. The point sits
    ``standoff_m`` short of that enemy, on the line back toward the caster:
    in the target's view, and not standing inside them. Shared by everything
    a caster aims at a place rather than a combatant --- a decoy, a Darkness
    field --- so the two cannot drift apart.

    Returns ``None`` when the scene cannot answer --- no map, or either
    party absent from it --- and the caller refuses rather than guessing a
    coordinate.
    """
    from kirby_combat.placing import point_short_of_nearest
    from kirby_combat.roster import Roster

    positions = getattr(session.scene, "combatant_positions", None) or {}
    return point_short_of_nearest(
        positions.get(actor.id),
        [(e.id, positions.get(e.id)) for e in Roster(session).enemies_of(actor)],
        standoff_m,
    )


def _distance_to(session: "CombatSession", actor, point) -> float | None:
    """Metres from ``actor`` to ``point`` on the map, or None off it."""
    here = (getattr(session.scene, "combatant_positions", None) or {}).get(actor.id)
    if here is None:
        return None
    x, y, z = point
    return ((here.x - x) ** 2 + (here.y - y) ** 2 + (here.z - z) ** 2) ** 0.5


def _placement_range_modifier(session: "CombatSession", actor, point, power) -> int:
    """The Range Modifier on the Attack Roll that places a thing at a point
    (6E2 p.38: an attack at Range takes the Range Modifier; the step it
    takes in an Attack Roll is 6E2 p.38's sixth). None for a power bought No Range Modifier (6E1
    p.344, HD's NORANGEMODIFIER), and none for a Line Of Sight power (6E1
    p.344: not subject to the Range Modifier; kirby-cost's ``range_value``
    -1, `actions.adjust.line_of_sight`)."""
    from kirby_combat.perception import range_modifier
    from kirby_combat.power_modifiers import _find

    from kirby_combat.actions.brace import range_ocv_delta

    from kirby_combat.actions.adjust import line_of_sight

    if _find(power, "NORANGEMODIFIER") is not None or line_of_sight(power):
        return 0
    distance = _distance_to(session, actor, point)
    modifier = 0 if distance is None else range_modifier(distance)
    # A BRACE (6E2 p.60): +2 against the Range penalty, up to 0 and no further.
    return modifier + range_ocv_delta(session, actor.id, modifier)


def _pay_for_the_use(session: "CombatSession", actor, power, template, *, roller):
    """A use's price, hit or miss, as every power's use is paid: a Charge if
    it has them (6E1 p.332) and its END off the sheet (6E1 p.130;
    `upkeep.end_of`, which is 0 for a 0 END or Charged power)."""
    from kirby_combat.actions.recording import _spend_attack_end
    from kirby_combat.upkeep import charged, end_of, spend_a_charge

    if charged(power):
        session = spend_a_charge(session, actor.id, power, why="use")
    return _spend_attack_end(session, session.combatants[actor.id],
                             end_of(power), template, power=power, roller=roller)


@resolves("image_decoy")
def _resolve_image_decoy(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Conjure an Image decoy near the nearest enemy.

    Reconnects ``kirby_combat.actions.images`` --- 480 lines whose only
    importer, until now, was its own test file. The parked kirby-api driver
    re-derived the placement itself in ``_resolve_create_image_decoy``,
    which is why the engine's version sat unreachable behind a green suite.

    ``Images.place`` owns everything the books govern: the Attack Roll
    against the Image's DCV, the events, and the projected Image itself.
    This function contributes only the two things that resolver takes as
    given --- WHERE (see ``_decoy_position``, a judgement) and WHICH SENSE
    GROUPS (``images_groups``, read off the power exactly as Flash and
    Darkness read theirs).
    """
    from kirby_combat.actions.images import Images
    from kirby_combat.enumeration import images_power
    from kirby_combat.perception import images_groups

    # At the split (6E1 p.402-404): a slot holding nothing has no Image.
    power = actor.at_split(images_power(build_in_play(actor)))
    if power is None:
        raise UnresolvableAction(action.kind, action.action_id)

    position = _point_near_nearest_enemy(session, actor, DECOY_STANDOFF_M)
    if position is None:
        raise UnresolvableAction(action.kind, action.action_id)

    new_session, placement = Images.place(
        session, caster_id=actor.id, position=position,
        sense_groups=sorted(images_groups(power)),
        ocv_modifier=_placement_range_modifier(session, actor, position, power),
        roller=roller,
    )
    # "Costs END: yes" (6E1 p.236), hit or miss; keeping it up costs it again
    # at each of his Phases (`kept_up.maintain_kept_up`).
    new_session = _pay_for_the_use(new_session, actor, power, template, roller=roller)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=placement, events=_events_since(session, new_session),
    )


@resolves("recover")
def _resolve_recover(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Take a Recovery as this Phase's Action (6E2 p.129).

    Distinct from the free Post-Segment 12 Recovery, which the Turn wrap
    applies to everyone; this is the actor spending their Phase on it.
    ``compute_recovery``'s "phase_12" branch already bounds the gain by
    ``max_stun - current_stun`` and returns ``(0, 0)`` for a KO'd
    combatant, so no clamping is applied on top of it here.
    """
    import uuid
    from datetime import datetime, timezone

    from kirby_combat.resolution.recovery import compute_recovery
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import RecoveryTaken, make_author_engine

    # THE SESSION'S MAN, not the caller's handle. `compute_recovery`
    # bounds the gain by `max_stun - current_stun`, so asking it about a
    # stale copy would hand back a Recovery computed against STUN he no
    # longer has.
    recovering = session.combatants.get(actor.id, actor)
    stun_delta, end_delta = compute_recovery(recovering, template, "phase_12")
    # 6E2 p.130 and 6E1 p.331 hold some or all of it back
    # (`kirby_combat/recovery_limits.py`).
    from kirby_combat.recovery_limits import allowed_recovery

    stun_delta, end_delta = allowed_recovery(session, recovering, stun_delta,
                                             end_delta)

    # APPLIED BY THE EVENT. This used to build the recovered combatant
    # itself and lay it on the session before logging a `RecoveryTaken`
    # that changed nothing --- so the man who spent his Phase getting his
    # wind back had not got it back in any fight rebuilt from the rows.
    # `apply_event` folds the event now; there is nothing to do beside
    # it.
    new_session = apply_event(
        session,
        RecoveryTaken(
            id=str(uuid.uuid4()),
            session_id=session.id,
            sequence=len(session.event_log) + 1,
            timestamp=datetime.now(timezone.utc),
            author=make_author_engine(),
            combatant_id=actor.id,
            stun_recovered=stun_delta,
            end_recovered=end_delta,
        ),
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=(stun_delta, end_delta),
        events=_events_since(session, new_session),
    )


# ---------------------------------------------------------------------------
# Declarations — actions whose whole effect is that they were declared.
#
# Dodge, Set and Haymaker resolve to nothing this Phase: each records an
# intent the engine reads LATER, from the log, when something needs it.
# Dodge's +3 DCV is answered by `Dodge.dcv_bonus`, Set's +1 OCV by the Set
# action's own reader, Haymaker's +4 DC by the attack that follows. So these
# resolvers emit the declaration and stop -- there is deliberately no
# outcome to record, and inventing one would put the same rule in two places.
# ---------------------------------------------------------------------------


@resolves("dodge")
def _resolve_dodge(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Dodge (6E2 p.61): abort to a Dodge, +3 DCV against all attacks.

    ``Dodge.declare`` marks the combatant as aborting, which is what makes
    the bonus true --- ``Dodge.dcv_bonus`` reads that mark back off the log.
    """
    from kirby_combat.actions.reactive.dodge import Dodge

    new_session, _event = Dodge.declare(session, actor.id)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=None, events=_events_since(session, new_session),
    )


@resolves("change_identity", "change_identity_instant")
def _resolve_change_identity(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Change identity (6E1 p.386-387): a Full Phase, or a Zero Phase with
    Instant Change (6E1 p.270). The `IdentityChanged` row is the whole
    effect: `apply_event` flips the combatant, and every view reads what
    he owns in the identity he is in (`kirby_combat/identity.py`)."""
    from kirby_combat.identity import CHANGE_IDENTITY_INSTANT, change_identity

    new_session = change_identity(
        session, actor.id,
        zero_phase=action.kind == CHANGE_IDENTITY_INSTANT,
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=None, events=_events_since(session, new_session),
    )


@resolves("set")
def _resolve_set(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Set (6E2 p.70): spend the Phase aiming, for +1 OCV next Phase."""
    from kirby_combat.actions.set_action import Set

    new_session, _event = Set.declare(
        session, actor.id, target_id=action.target_id,
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=None, events=_events_since(session, new_session),
    )


@resolves("brace")
def _resolve_brace(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Brace (6E2 p.60): one `Braced` row; a Zero Phase Action (6E2 p.23),
    so his Phase goes on (`action_time`)."""
    from kirby_combat.actions.brace import Brace

    new_session, _event = Brace.declare(session, actor.id)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=None, events=_events_since(session, new_session),
    )


@resolves("haymaker")
def _resolve_haymaker(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Haymaker (6E2 p.68): begin the named attack; it lands a Segment late.

    The declaration is the whole of this Phase. The blow itself is rolled at
    the very end of the next Segment (`actions/haymaker.land_due`, called by
    the loop), off his menu as it stands then, with +4 DC.
    """
    from kirby_combat.actions import haymaker

    new_session, _event = haymaker.declare(
        session, actor.id,
        attack_action_id=action.action_id.removeprefix(haymaker.PREFIX),
        target_id=action.target_id)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=None, events=_events_since(session, new_session),
    )


@resolves("presence_attack")
def _resolve_presence_attack(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """A Presence Attack (6E2 p.135-137) — PRE dice against the target's PRE.

    The outcome is an EFFECT on the target's willingness to act, not
    damage. It used to stop at naming the tier, so a chosen shout changed
    nothing; `pre_attacks/landing.py` now rolls it by the book and records
    the tier, which is what `can_act`, the DCV seam and the hesitation
    rules read.
    """
    from kirby_combat.pre_attacks.landing import (
        apply_presence_results, payload_for, roll_presence_attack,
    )

    target = session.combatants[action.target_id]
    results = roll_presence_attack(session, actor, [target], roller)
    result = results[target.id]
    new_session = _record_outcome(
        session, actor, action, {
            "kind": action.kind,
            "target_id": target.id,
            **payload_for(result),
        },
    )
    new_session = apply_presence_results(new_session, actor.id, results)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


# ---------------------------------------------------------------------------
# Powers with an engine resolver that the loop simply never reached.
#
# Flash, Entangle, Grab and Block each already had a session-aware entry
# point in `actions/`. Nothing in the engine called any of them: the parked
# driver wrote its own, so these sat behind green suites exactly as the
# mental resolvers and Images did.
#
# Each takes its numbers off `LegalAction._attack_view` -- the power object
# enumeration attached when it built the offer -- rather than re-looking-up
# by xmlid or name. An xmlid is a TYPE, not an identity: a character can
# hold two Blasts, and matching on xmlid+name is the bug that silently
# killed every AOE and TRIGGER modifier in the corpus.
# ---------------------------------------------------------------------------


def _levels(action: LegalAction, default: int = 1) -> int:
    """A power's ``levels`` --- the dice count enumeration used to write the
    offer's own summary, so menu and resolution agree by construction."""
    return max(default, int(getattr(action._attack_view, "levels", 0) or 0))


@resolves("flash")
def _resolve_flash(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Flash (6E1 p.226): blind a Sense Group for BODY − Flash Defense Segments.

    The Sense Group comes off the power via ``flash_groups``, the same
    reader Darkness and Images use. ``Flash.apply`` owns the rest ---
    including the absolute-remaining ``FlashRecovered`` bookkeeping that the
    durations pattern requires.
    """
    from kirby_combat.actions.flash import Flash
    from kirby_combat.perception import flash_groups

    power = action._attack_view
    if power is None:
        raise UnresolvableAction(action.kind, action.action_id)
    from kirby_combat.actions.area_effects import is_area_effect, resolve_area_effect

    if is_area_effect(power):
        # Everyone in the Area, from one roll (6E1 p.226, p.319, p.324).
        return resolve_area_effect(session, actor, action, template=template,
                                   roller=roller, kind="flash")

    from kirby_combat.actions.entangle import counted_body
    from kirby_combat.actions.targeted_effects import (
        effect_attack_roll, record_miss, roll_record,
    )

    target = session.combatants[action.target_id]
    # 6E1 p.226: he needs an Attack Roll; on a hit he rolls the Flash dice and
    # counts their Normal Damage BODY. This made no roll and summed the pips. See
    # `actions/targeted_effects.py`.
    rolled, to_hit = effect_attack_roll(session, actor, target, power, roller, template)
    if not to_hit.hit:
        new_session = record_miss(rolled, actor, action, to_hit,
                                  effect_type="flash_attack")
        return ResolvedAction(
            session=new_session, kind=action.kind, action_id=action.action_id,
            result=to_hit, events=_events_since(session, new_session),
        )
    groups = sorted(flash_groups(power)) or ["sight"]
    body = counted_body(roller.roll_dice(_levels(action), 6))

    new_session, result = Flash.apply(
        rolled,
        attacker_id=actor.id, target_id=target.id,
        sense_group=groups[0], body_dealt=body,
        flash_defense=int(target.combat_stats().flash_defense or 0),
        attack_roll=roll_record(rolled, actor.id, target.id, to_hit),
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


@resolves("entangle")
def _resolve_entangle(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Entangle (6E1 p.215): trap the target in something with its own BODY.

    He rolls the Entangle dice and counts their Normal Damage BODY; that is the
    Entangle's BODY, and it has 1 Resistant PD and 1 Resistant ED per 1d6. This
    summed the pips for BODY and gave the Entangle that sum as its PD and ED
    too.
    """
    from kirby_combat.actions.entangle import (
        Entangle, both_take_damage, counted_body, entangle_default_defenses,
        transparency_of,
    )

    power = action._attack_view
    if power is None:
        raise UnresolvableAction(action.kind, action.action_id)
    from kirby_combat.actions.area_effects import is_area_effect, resolve_area_effect

    if is_area_effect(power):
        # Everyone in the Area, from one roll (6E1 p.218, p.319).
        return resolve_area_effect(session, actor, action, template=template,
                                   roller=roller, kind="entangle")

    from kirby_combat.actions.targeted_effects import (
        effect_attack_roll, record_miss, roll_record,
    )

    # 6E1 p.215: Entangle needs an Attack Roll.
    # This bound every man it was aimed at. See `actions/targeted_effects.py`.
    target = session.combatants[action.target_id]
    rolled, to_hit = effect_attack_roll(session, actor, target, power, roller, template)
    if not to_hit.hit:
        new_session = record_miss(rolled, actor, action, to_hit,
                                  effect_type="entangle_attack")
        return ResolvedAction(
            session=new_session, kind=action.kind, action_id=action.action_id,
            result=to_hit, events=_events_since(session, new_session),
        )
    dice = _levels(action)
    body = counted_body(roller.roll_dice(dice, 6))
    per_die_pd, per_die_ed = entangle_default_defenses(dice)
    new_session, result = Entangle.apply(
        rolled,
        attacker_id=actor.id, target_id=action.target_id,
        entangle_body=body,
        entangle_pd=int(getattr(power, "entangle_pd", 0) or per_die_pd),
        entangle_ed=int(getattr(power, "entangle_ed", 0) or per_die_ed),
        # WHAT IT WAS BOUGHT WITH, written down (6E1 p.218-219): who may
        # attack it, and whether the victim may blast his way out.
        transparency=transparency_of(power),
        both_take_damage=both_take_damage(power),
        attack_roll=roll_record(rolled, actor.id, target.id, to_hit),
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


@resolves("grab")
def _resolve_grab(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Grab (6E2 p.66-67): an Attack Roll at -1 OCV to take hold.

    THE DOOR'S OWN FOLD (RULING F14; size-rereview3.md B4). The Grab rolled
    the sheet's OCV - 1 against the sheet's DCV: no Stunned, no Surprise, no
    6E2 p.7 row, no hold already in progress, and the -1 taken after any
    halving. Now it is an attack on a man like any other: built by
    `person_attack_input` with the maneuver's -1 as an addition, folded by
    `fold_with_surprise` on p.7's HTH row (a Grab is hand-to-hand whatever
    handle it carries), and rolled by `resolve_to_hit`. `Grab` records it.
    """
    from kirby_combat.actions.grab import GRAB_OCV_MODIFIER, Grab
    from kirby_combat.actions.recording import fold_with_surprise
    from kirby_combat.resolution.to_hit import resolve_to_hit

    target = session.combatants[action.target_id]
    rolled = list(roller.roll_dice(3, 6))
    attack = person_attack_input(
        session, actor, target, actor.str_strike_view(), template=template,
        dice=DiceValues(to_hit=rolled), ocv_modifier=GRAB_OCV_MODIFIER)
    session_after, folded = fold_with_surprise(session, attack, HTH, roller)
    # A BLOCK WORKS AGAINST A GRAB (6E2 p.57), rolled against the
    # grabber's OCV as his Grab modifies it, as at the attack door.
    from kirby_combat.actions.reactive.blocking import try_block

    session_after, block = try_block(session_after, folded, template,
                                     combat_type=HTH, roller=roller)
    to_hit = resolve_to_hit(folded, template)

    new_session, result = Grab.declare_and_resolve(
        session_after,
        attacker_id=actor.id, target_id=target.id,
        attacker_str=int(actor.combat_stats().str_),
        target_str=int(target.combat_stats().str_),
        effective_ocv=int(to_hit.effective_ocv),
        effective_dcv=int(to_hit.effective_dcv),
        attack_roll=sum(rolled),
        blocked=block is not None and block.success,
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


@resolves("block")
def _resolve_block(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Block (6E2 p.57): raise a Block that stands until his next Phase.

    A DECLARATION, like Dodge. This used to roll the contest here, in his
    own Phase, against the named enemy's bare OCV --- with no attack in the
    air, so the roll was made against nothing and the attack path never
    read it. 6E2 p.57 rolls a Block against the attacker's OCV as his attack
    modifies it, which only exists when the blow arrives:
    `actions/reactive/blocking.try_block` makes that roll from the
    attack door, against whoever swings at him (6E2 p.58 lets one Block
    meet further attacks on him, from the same man or others), and a success stops the blow.

    The offer still names the enemy it was offered against --- the man in
    Reach he expects to swing --- and that is presentation only.
    """
    from kirby_combat.actions.reactive.block import Block

    new_session, event = Block.declare(session, actor.id)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=event, events=_events_since(session, new_session),
    )


@resolves("mental_entangle")
def _resolve_mental_entangle(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Mental Entangle --- 6E1 p.217's Mental Paralysis, applied as an Entangle.

    MCV Attack Roll (it is bought ACV), then the Entangle dice counted as
    Normal Damage BODY with one point of Resistant Mental Defense per die
    (`mental/mental_entangle.py`), bound through `Entangle.apply_mental_paralysis`
    --- the same hold, escape ladder and DCV 0 a physical Entangle has, with
    EGO for STR. The target's own Mental Defense takes nothing off it.
    """
    from kirby_combat.actions.entangle import Entangle
    from kirby_combat.mental.mental_entangle import roll_mental_paralysis
    from kirby_combat.mental.recording import to_hit_payload

    target = _behind_his_paralysis(session, session.combatants[action.target_id])
    to_hit = _mcv_roll(session, actor, target, roller)
    if not to_hit.hit:
        return _mental_miss(session, actor, target, action, to_hit)
    result = roll_mental_paralysis(actor, target, roller.roll_dice(_levels(action), 6))
    new_session = _record_outcome(session, actor, action, {
        "kind": action.kind,
        "target_id": target.id,
        **to_hit_payload(to_hit),
        "entangle_body": result.body,
        "entangle_md": result.md,
    })
    from kirby_combat.actions.entangle import Transparency, transparency_of

    bought = transparency_of(action._attack_view)
    new_session, _held = Entangle.apply_mental_paralysis(
        new_session, attacker_id=actor.id, target_id=target.id,
        entangle_body=result.body, entangle_md=result.md,
        # 6E1 p.217: a Mental Paralysis is built with Takes No Damage From
        # Attacks; only the +1 STR-only level changes what anyone may do.
        transparency=(Transparency.STR_ONLY if bought is Transparency.STR_ONLY
                      else Transparency.ALL),
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


# ---------------------------------------------------------------------------
# Adjustment powers.
#
# THESE NOW FADE (2026-09-07). When this was written, `AdjustmentFaded` had
# no emitter anywhere in the engine -- the class existed, `apply_event`
# passed it through, `session/effects.py` folded it, and nothing ever
# constructed one, so an Aid or Drain lasted forever. `encounter.py`'s
# `_apply_adjustment_fade` is that emitter, firing on the Turn wrap beside
# the Post-Segment 12 Recovery.
#
# The fade rate is carried on the event, which is why a power with a
# bought-up rate keeps its own rather than being fixed at 5.
#
# AND THEY NOW APPLY (2026-09-07). `kirby_combat/adjustments.py` is the
# read surface, following the seam `cv_modifiers.py` established for
# Stunned: the base comes from the build, the session supplies the
# modifier, and the two compose at the point of use. Wired into the CV path
# and the Stunning check -- an Aided OCV hits more often, a Drained CON
# Stuns to blows that would otherwise fall short. A caller reading
# `combat_stats()` directly still gets the unadjusted value; see that
# module for what the seam does and does not reach.
# ---------------------------------------------------------------------------


def _adjustment(
    session: "CombatSession", actor, action: LegalAction, *, roller, sign: str,
    template: "CombatTemplate",
) -> ResolvedAction:
    """Shared body for Aid and Drain: `actions/adjust.py` owns the rule.

    This hard-coded ``stat="STUN"`` for every Adjustment Power whatever it
    was bought against, and divided the roll by 5 whatever the
    characteristic cost. The power's own stat, its cost per point, half
    effect on a defence, Aid's maximum and Drain's Attack Roll and Power
    Defense are all there now.
    """
    from kirby_combat.actions.adjust import resolve_aid_or_drain

    new_session, payload = resolve_aid_or_drain(
        session, actor, action, which=sign, roller=roller, template=template,
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=payload, events=_events_since(session, new_session),
    )


@resolves("aid")
def _resolve_aid(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Aid (6E1 p.167): a positive, fading boost to the stat the power is
    bought against, on the actor or an ally the offer names."""
    return _adjustment(session, actor, action, roller=roller, sign="aid",
                       template=template)


@resolves("drain")
def _resolve_drain(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Drain (6E1 p.195): an Attack Roll, then a fading reduction of the
    stat the power is bought against, less the target's Power Defense."""
    return _adjustment(session, actor, action, roller=roller, sign="drain",
                       template=template)


def _decoy_position(session: "CombatSession", actor):
    """Backwards-compatible alias used by the Images tests."""
    return _point_near_nearest_enemy(session, actor, DECOY_STANDOFF_M)


# ---------------------------------------------------------------------------
# Maneuvers and multi-shot attacks.
#
# These engine functions are PURE COMPUTERS -- they return an outcome and
# hold no session -- so each wrapper rolls what the rule needs, calls it
# unchanged, and records the result. None re-derives a number the engine
# already knows how to produce.
# ---------------------------------------------------------------------------


def _velocity_mps(actor) -> float:
    """The actor's velocity at impact: a full Move, in metres per Phase.

    6E2 p.16 makes a Segment one second, and a full Move covers the
    character's full RUNNING in a Phase, so metres-per-Phase is the figure a
    Move-By or Move-Through wants. Read from the build rather than assumed.
    """
    return float(actor.hero.characteristic_value("RUNNING") or 0)


@resolves("move_by")
def _resolve_move_by(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Move By (6E2 p.70): a Full Move past him, striking as you go, and a
    third of the blow back. See `actions/velocity_maneuvers.py`."""
    from kirby_combat.actions.velocity_maneuvers import resolve_velocity_maneuver

    return resolve_velocity_maneuver(session, actor, action, template=template,
                                     roller=roller, through=False)


@resolves("move_through")
def _resolve_move_through(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Move Through (6E2 p.70): run into him; half the blow back, or all of
    it if he did not go flying. See `actions/velocity_maneuvers.py`."""
    from kirby_combat.actions.velocity_maneuvers import resolve_velocity_maneuver

    return resolve_velocity_maneuver(session, actor, action, template=template,
                                     roller=roller, through=True)


def _refuse_past_the_clip(session: "CombatSession", actor, action: LegalAction,
                          shots: int) -> None:
    """Refuse a sequence of ``shots`` from a clip gun holding fewer rounds
    (6E1 p.332: a Charge a shot; `charges.clip_rounds`). Enumeration never
    offers one; an offer gone stale (the clip spent since) raises
    `UnresolvableAction` here, where the loop catches it, rather than
    `ammunition.ClipWrong` from the fold mid-sequence. Every power that is
    not a clip gun passes."""
    from kirby_combat.charges import charge_pool, clip_rounds
    from kirby_combat.enumeration import source_power_of

    rounds = clip_rounds(session, actor.id)
    if not rounds or action._attack_view is None:
        return
    pool = charge_pool(source_power_of(actor, action._attack_view))
    if pool is not None and pool[0] in rounds and rounds[pool[0]] < shots:
        raise UnresolvableAction(action.kind, action.action_id)


@resolves("rapid_fire")
def _resolve_multiple_attack_at_one_target(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """A Multiple Attack at ONE target with one attack (6E2 p.73-74).

    THE OFFER KIND IS `rapid_fire`, a stored name kept for the logs and the
    seats that read it; the 6E maneuver is Multiple Attack, which 6E2 p.73
    lets a man make at a single target with a single attack. Its rules are
    Multiple Attack's (review I2, fix round 1):
    - THE PENALTY IS FLAT (6E2 p.73-74): (N-1) x -2 on EVERY Attack Roll;
      p.74's example is three shots at one man, each at -4. This used a
      0/-2/-4 ladder, the first shot free.
    - A MISS ENDS IT (6E2 p.73): every remaining attack automatically
      misses. It ran on after a miss.

    The shot count comes from the OFFER (`_offer_count`).
    """
    from kirby_combat.actions.multiple_attack import MultipleAttack

    if getattr(action, "targets_construct", False):
        return _multiple_attack_at_construct(
            session, actor, action, template=template, roller=roller,
        )
    target = session.combatants.get(action.target_id)
    if target is None:
        raise UnresolvableAction(action.kind, action.action_id)

    shots = _offer_count(action, default=ONE_TARGET_ATTACKS)
    _refuse_past_the_clip(session, actor, action, shots)
    outcome = MultipleAttack.compute(
        base_ocv=int(actor.combat_stats().ocv),
        num_targets=shots,
    )
    # Every attack at the SAME target, which 6E2 p.73 allows.
    new_session, results = _resolve_shots(
        session, actor, action, template=template, roller=roller,
        targets=[target] * len(outcome.per_shot_ocv),
        per_shot_ocv=list(outcome.per_shot_ocv),
        stop_on_miss=True,
    )
    new_session = _record_outcome(new_session, actor, action, {
        "kind": action.kind, "target_id": action.target_id,
        "shot_ocvs": list(outcome.per_shot_ocv),
        "shots_taken": len(results),
        "hits": sum(1 for _t, r in results if r.hit),
        "stun_dealt": sum(r.stun_dealt for _t, r in results),
    })
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=results, events=_events_since(session, new_session),
    )


def _object_aimed_at(session, actor, action: LegalAction):
    """The object this offer is aimed at, as it stands now, or None when it
    has already fallen (the caller fires into the rubble). Refuses an offer
    that never named an object, carries no attack, or names one with no
    geometry: offered means resolvable (review M2), and enumeration offers
    no object without geometry."""
    from kirby_combat.constructs import constructs_in

    scene = session.scene
    construct = next(
        (c for c in (constructs_in(scene, session=session) if scene is not None else [])
         if c.obj_id == action.target_id),
        None,
    )
    if action._attack_view is None:
        raise UnresolvableAction(action.kind, action.action_id)
    if construct is not None and not construct.has_geometry:
        raise UnresolvableAction(action.kind, action.action_id)
    return construct


def _object_door(session, actor, action: LegalAction, construct, *, template,
                 roller, attacks: int, ocv_modifier: int):
    """THE ONE OBJECT DOOR both object offers take: the sequence of attacks
    at the object (`actions/object_attack.object_sequence`: an Attack Roll
    each, 6E2 p.170; a miss ends it, 6E2 p.73), then bring it down if it
    fell. Returns (sequence, session, caught)."""
    from kirby_combat.actions.object_attack import object_sequence

    power = action._attack_view
    dice = whole_dice_rolled(power)
    sequence = object_sequence(
        session, actor.id, power, construct, template, roller=roller,
        attacks=attacks, ocv_modifier=ocv_modifier,
        damage_dice=lambda: roller.roll_dice(_with_half_die(power, dice), 6),
    )
    caught: list = []
    if sequence.destroyed:
        from kirby_combat.collapse import bring_it_down

        session, caught = bring_it_down(
            session, construct, roller=roller, template=template,
            caused_by=actor.id,
        )
    return sequence, session, caught


def _multiple_attack_at_construct(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """A Multiple Attack at a wall, a door, a crate (6E2 p.73-74; offer kind
    `rapid_fire`, see `_resolve_multiple_attack_at_one_target`).

    Each attack is an Attack Roll at the object (6E2 p.170) at the sequence's
    flat penalty; a miss ends it (p.73). Each hit takes the object's defense
    on its own, which is what makes several attacks shred soft cover and
    barely chip steel. Once the object falls the sequence stops (p.73: he
    may stop after any successful attack).
    """
    from kirby_combat.actions.multiple_attack import MultipleAttack

    base_ocv = int(actor.combat_stats().ocv)
    outcome = MultipleAttack.compute(
        base_ocv=base_ocv,
        num_targets=_offer_count(action, default=ONE_TARGET_ATTACKS),
    )
    construct = _object_aimed_at(session, actor, action)
    if construct is None:
        return _fired_into_rubble(session, actor, action)
    sequence, session, caught = _object_door(
        session, actor, action, construct, template=template, roller=roller,
        attacks=len(outcome.per_shot_ocv),
        ocv_modifier=outcome.per_shot_ocv[0] - base_ocv)
    return _recorded(session, actor, action, sequence.shots, {
        "kind": action.kind, "target_id": action.target_id,
        # Read by `constructs.damage_by_object`, which is how the next shot
        # finds the wall already damaged.
        "targets_construct": True,
        "shot_ocvs": list(outcome.per_shot_ocv),
        "shots_taken": len(sequence.shots),
        "auto_missed": sequence.auto_missed,
        "not_taken": sequence.not_taken,
        "hits": sum(1 for s in sequence.shots if s.hit),
        "shots": [s.record() for s in sequence.shots],
        "body_dealt": sequence.body_dealt,
        "destroyed": sequence.destroyed,
        "collapsed_onto": caught,
    })


def _fired_into_rubble(session, actor, action: LegalAction) -> ResolvedAction:
    """A shot at a wall that has already come down.

    THE HELD ACTION THAT RAISED. A man Holds an Action and is offered
    `rapid_fire:wall_5:...` from the menu as it stood; somebody else's Phase
    brings wall_5 down; he loses the DEX contest and goes straight after
    (6E2 p.20). His resolver looked for wall_5, found only rubble --- which
    `constructs_in` rightly drops --- and raised, which under
    `on_unresolvable="raise"` stops the fight (seen on main as
    `rapid_fire:wall_5:1270951759401:3`).

    RULING, labelled: he fires at where it stood. The action is his and the
    Phase is spent; there is nothing left to damage, so nothing is. An id
    that was never in the place still raises (`constructs.already_destroyed`
    tells the two apart): that offer was never true.
    """
    from kirby_combat.constructs import already_destroyed

    if not already_destroyed(session.scene, session, action.target_id):
        raise UnresolvableAction(action.kind, action.action_id)
    return _recorded(session, actor, action, None, {
        "kind": action.kind, "target_id": action.target_id,
        "targets_construct": True, "body_dealt": 0, "destroyed": False,
        "already_destroyed": True,
    })


def _throw_grabbed(session, actor, action: LegalAction, *, template, roller):
    """Throw the man you are holding (6E2 p.62, p.81-83).

    THIS THREW HIM AS A 1d6 OBJECT AND LEFT HIM WHERE HE STOOD. The ``throw``
    kind fell through to the thrown-object branch, which looked for a held
    construct, found none, capped the damage at that nonexistent object's
    PD + BODY of 0 and rolled the 1d6 floor; nobody moved, the Grab held,
    and he stayed on his feet. Ported from the deleted driver's
    ``_resolve_throw``, checked against the book:

    - AN ATTACK ROLL. A Throw in a later Phase is an Attack Action with its own
      Attack Roll, not automatic (p.62), at +0 OCV (p.56), and the
      held man is at 1/2 DCV (`grappling.grab_cv`). CORRECTED: the driver
      auto-hit with +20 OCV. The same-Segment free Throw of p.62 is not
      offered (the Grab resolver would have to make it).
    - DAMAGE: the thrower's STR damage, at most the PD plus BODY of what he is
      thrown into (p.82) -- the bare Strike, with no Haymaker or Hand-To-Hand
      Attack (p.62). The ground carries no PD or BODY in a Scene, so only a wall
      caps it.
    - BREAKFALL halves it: a Breakfall roll at -1 per 2d6 of damage halves the
      damage of a Throw (p.83). RULING: rolled as the Throw is made, since the
      penalty is known then and only the hit decides whether it counts.
    - HE MOVES a Standing Throw's distance (p.62, p.81's table) straight
      away from the thrower, stopping at a wall, and FALLS if he leaves an
      edge (`impact.fall`, the driver's rule).
    - HE LANDS PRONE: the target usually lands prone (p.82).
    - THE GRAB ENDS, hit or miss. On a miss the GM decides whether he was
      thrown a harmless distance and is free, or slipped the thrower's hold and
      is still within Reach -- this engine rules the second.

    - THE THROWER ACTS FIRST when both men's next Phases share a Segment
      (p.82), recorded on the row (`throw_effects.THROWER_FIRST`) and
      folded when that Segment is ordered.
    - ACROBATICS at -3 keeps his feet (p.83), rolled as the Throw is made,
      like Breakfall; it does not stop the damage, and a fall off an edge
      still lands him prone.
    - A FALL OFF AN EDGE is checked against CON on its own (6E2 p.104), on
      a row of its own (`throw_effects.record_landing`).
    """
    from dataclasses import replace as _replace

    from kirby_combat.actions.grab import RELEASED, Grab
    from kirby_combat.actions.movement.knockback_movement import (
        away_from, resolve_forced_movement,
    )
    from kirby_combat.actions.throw import standing_throw_distance_m
    from kirby_combat.impact import (
        BREAKFALL, _record_move, can_save, fall, skill_roll,
    )
    from kirby_combat.models import AttackInput
    from kirby_combat.statuses import FELL
    from kirby_world.occupancy import position_of

    target = session.combatants.get(action.target_id) if action.target_id else None
    if target is None or Grab.is_grabbed(session, target.id) != (True, actor.id):
        raise UnresolvableAction(action.kind, action.action_id)

    metres = standing_throw_distance_m(int(actor.combat_stats().str_))
    scene = session.scene
    start = position_of(scene, target.id) if scene is not None else None
    source = position_of(scene, actor.id) if scene is not None else None
    moved = None
    if start is not None and source is not None and metres > 0:
        moved = resolve_forced_movement(
            combatant_id=target.id, start=start,
            direction_xy=away_from(source, start), distance_m=metres,
            scene=scene, gravity_scale=float(scene.ambient.gravity_scale),
            airborne=False,
        )

    strike = actor.str_strike_view()
    dice, half = int(strike.damage_dice), bool(strike.half_die)
    wall = moved.wall_collision if moved is not None else None
    if wall is not None and wall.pd is not None:
        cap = int(wall.pd) + int(wall.body)
        if dice >= cap:
            dice, half = cap, False
    power = _replace(strike, name="Throw", damage_dice=dice, half_die=half,
                     no_knockback=True)

    save = None
    if can_save(session, target.id):
        save = skill_roll(session, target.id, BREAKFALL,
                          modifier=-(dice // 2), roller=roller)
    halved = save is not None and save["made"]
    from kirby_combat.throw_effects import (
        THROWER_FIRST, keep_feet_roll, record_landing, shared_next_phase,
    )

    keep_feet = keep_feet_roll(session, target.id, roller=roller)
    on_feet = (keep_feet is not None and keep_feet["made"]
               and not (moved is not None and moved.fall is not None))
    thrower_first = shared_next_phase(session, actor.id, target.id)

    grab = _grab_cv(session, actor, target)
    attack = AttackInput(
        attacker=actor, target=target, power=power,
        distance_m=_range_to(session, actor, target), aim=None,
        # The Throw's ½d6, when its STR leaves one, is rolled too (6E2 p.98).
        dice=_attack_dice(roller, _with_half_die(power, dice)),
        ocv_modifier=_set_bonus(session, actor, target) + grab.ocv_delta,
        grab_ocv_factor=grab.ocv_factor, grab_dcv_factor=grab.dcv_factor,
        damage_taken_factor=0.5 if halved else 1.0, shots_fired=1
    )

    def _throw_payload(result) -> dict:
        landing = moved.final_position if (moved is not None and result.hit) else None
        return {
            "kind": "throw", "target_id": target.id,
            # The row `Grab.is_grabbed` folds as the end of the hold.
            "type": RELEASED, "attacker_id": actor.id,
            "throw_distance_m": metres if result.hit else 0.0,
            "breakfall": save if result.hit else None,
            "landing": ([landing.x, landing.y, landing.z]
                        if landing is not None else None),
            "wall_id": wall.wall_id if (wall is not None and result.hit) else None,
            "acrobatics": keep_feet if result.hit else None,
            THROWER_FIRST: thrower_first if result.hit else None,
            FELL: [target.id] if (result.hit and not on_feet) else [],
        }

    new_session, result = resolve_attack_in_session(
        session, attack, template, action_type="strike", roller=roller,
        combat_type=HTH, payload_extras=_throw_payload,
    )
    if result.hit and moved is not None:
        new_session = _record_move(new_session, target.id, start,
                                   moved.travel_end, move_type="thrown",
                                   distance_m=moved.distance_traveled_m)
        if moved.fall is not None:
            new_session, landed = fall(new_session, target.id, moved.travel_end,
                                       roller=roller, template=template,
                                       landing=moved.fall, caused_by=actor.id)
            throw_row = next(e for e in reversed(new_session.event_log)
                             if e.kind == "ActionResolved"
                             and e.result_payload.get("kind") == "throw")
            new_session = record_landing(
                new_session, thrower_id=actor.id, thrown_id=target.id,
                landed=landed, declaration_event_id=throw_row.declaration_event_id)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


@resolves("throw", "throw_object")
def _resolve_throw(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Throw (6E2 p.73): hurl a held combatant or object.

    ``Throw.compute`` derives both distance and damage from STR; at maximum
    range when no distance is asked for, which is what an offer with no
    distance on it means.
    """
    from kirby_combat.actions.throw import Throw

    # A HELD MAN is a different throw from an object (6E2 p.82, "Throwing A
    # Character"): see `_throw_grabbed`.
    if action.kind == "throw":
        return _throw_grabbed(session, actor, action, template=template,
                              roller=roller)

    outcome = Throw.compute(attacker_str=int(actor.combat_stats().str_))

    # THROWN AT THE SCENERY, which is a different resolution from thrown
    # at a person: 6E2 p.170 gives objects BODY and no STUN behaviour at
    # all, so the damage goes through `apply_attack_to_construct` exactly
    # as a shot at a wall does.
    #
    # The damage is `resolve_object_throw` --- min(STR dice, the thrown
    # object's own PD+BODY) --- which is the rule that stops a man putting
    # a pillow through a wall however strong he is.
    if getattr(action, "targets_construct", False):
        from kirby_combat.models import AttackPower, DiceValues
        from kirby_combat.resolution.object_damage import (
            apply_attack_to_construct,
        )
        from kirby_combat.constructs import constructs_in

        scene = session.scene
        here = constructs_in(scene, session=session) if scene is not None else []
        held_id = action.action_id.split(":")[1] if ":" in action.action_id else ""
        target = next((c for c in here
                       if getattr(c, "obj_id", None) == action.target_id), None)
        held = next((c for c in here
                     if getattr(c, "obj_id", None) == held_id), None)
        if target is None or held is None:
            raise UnresolvableAction(action.kind, action.action_id)

        from kirby_combat.actions.throw import resolve_object_throw

        dice, _dtype = resolve_object_throw(
            int(actor.combat_stats().str_),
            held.def_value if held.def_value is not None else 0,
            held.body if held.body is not None else 0,
            "normal",
        )
        missile = AttackPower(
            xmlid="THROWNOBJECT", name="thrown object",
            damage_dice=max(1, int(dice)), half_die=False, plus_one=False,
            damage_type="normal", defense_type="pd", range_m=0.0,
            uses_str=False, str_min=0, armor_piercing=0, penetrating=0,
            increased_stun_mult=0, source_id=held_id or "thrown", reduced_penetration=False, reduced_by_range=False, weapon_reach_m=0.0, is_ranged=False, line_of_sight=False,
        )
        hit = apply_attack_to_construct(
            missile, DiceValues(damage=roller.roll_dice(max(1, int(dice)), 6)),
            target, template,
        )
        caught: list = []
        if hit.destroyed:
            from kirby_combat.collapse import bring_it_down

            session, caught = bring_it_down(
                session, target, roller=roller, template=template,
                caused_by=actor.id,
            )
        return _recorded(session, actor, action, hit, {
            "kind": action.kind, "target_id": action.target_id,
            "object_id": held_id,
            "body_dealt": hit.body_through,
            "destroyed": hit.destroyed,
            "collapsed_onto": caught,
        })

    # THROWN AT A MAN, through the ordinary attack pipeline. This used to
    # compute a distance, record it, and apply damage to NOBODY --- so a
    # freight wagon sailed straight through Wyatt Earp all afternoon.
    #
    # A thrown wagon is an attack: it rolls to hit against DCV, defenses
    # stop it, and it can knock a man back. Building a second damage path
    # beside `resolve_attack_in_session` would have been a second set of
    # rules to keep in step with the first.
    target = (session.combatants.get(action.target_id)
              if action.target_id else None)
    if target is not None:
        from kirby_combat.actions.throw import resolve_object_throw
        from kirby_combat.models import AttackInput, AttackPower, DiceValues
        from kirby_combat.constructs import constructs_in

        scene = session.scene
        here = constructs_in(scene, session=session) if scene is not None else []
        held_id = action.action_id.split(":")[1] if ":" in action.action_id else ""
        held = next((c for c in here
                     if getattr(c, "obj_id", None) == held_id), None)
        dice, _dtype = resolve_object_throw(
            int(actor.combat_stats().str_),
            (held.def_value if held is not None and held.def_value is not None
             else 0),
            (held.body if held is not None and held.body is not None else 0),
            "normal",
        )
        dice = max(1, int(dice))
        missile = AttackPower(
            xmlid="THROWNOBJECT", name="thrown object",
            damage_dice=dice, half_die=False, plus_one=False,
            damage_type="normal", defense_type="pd",
            range_m=float(getattr(outcome, "distance_m", 0.0) or 0.0),
            uses_str=False, str_min=0, armor_piercing=0, penetrating=0,
            increased_stun_mult=0, is_ranged=True,
            source_id=held_id or "thrown", reduced_penetration=False, reduced_by_range=False, weapon_reach_m=0.0, line_of_sight=False,
        )
        attack = AttackInput(
            attacker=actor, target=target, power=missile,
            distance_m=None, aim=None,
            dice=_attack_dice(roller, _with_half_die(missile, dice)), shots_fired=1
        )
        new_session, result = resolve_attack_in_session(
            session, attack, template, action_type="throw_object",
            roller=roller,
        )
        return ResolvedAction(
            session=new_session, kind=action.kind,
            action_id=action.action_id, result=result,
            events=_events_since(session, new_session),
        )

    return _recorded(session, actor, action, outcome, {
        "kind": action.kind, "target_id": action.target_id,
        "distance_m": getattr(outcome, "distance_m", None),
    })


@resolves("maneuver")
def _resolve_maneuver(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """A martial maneuver the character bought (6E2 p.90-92), resolved now.

    A Martial Maneuver IS the attack, a Half Phase action like the Strike it
    improves on (6E2 p.91: they work like the standard maneuvers of the same
    name, with other modifiers). This used to DECLARE a static-table id for a
    later attack to read through ``modifiers_for_pending_attack`` --- which
    nothing read --- and refused every per-character maneuver the menu actually
    offered, because their ``power_xmlid`` is "MANEUVER". So a martial artist's
    first maneuver raised ``UnresolvableAction`` (prod 2026-10-26).

    Ported from the deleted kirby-api driver's ``_resolve_maneuver``, which
    resolved these live as "a STR strike modified by the maneuver's
    OCV/DCV/DC" through ``resolve_attack``, and set the target prone on
    Target Falls. Checked against the book as it came across, three things
    changed (see ``actions/maneuver_effects.py`` for each page):

    - The DCV is APPLIED. The driver recorded it and applied it to nothing;
      it now stands until his next Phase (6E2 p.66) through
      ``recording._fold_session_cvs``, the door every attack on him takes.
    - The damage is the maneuver's: Killing at 3 DC per die, NND at 1/2d6
      per DC with no STR. The driver added every DC as Normal d6 to a STR
      strike, so Ravel's Joint Lock/Throw (1d6 NND) hit for 4d6 Normal.
    - Grab and Disarm maneuvers grab and disarm, through the same rows the
      plain Grab and Disarm write.

    The Attack Roll goes through ``martial_resolution.martial_attack`` ->
    ``resolve_attack_in_session`` as Trip and Disarm do, so blindness,
    Dodges, Surprise, Drains, cover and a Grab's CV reach it exactly as they
    reach a punch.
    """
    from kirby_combat.actions.maneuver_effects import (
        UnbuildableManeuver, decode_maneuver,
    )
    from kirby_combat.actions.martial_resolution import resolve_martial

    mv = action._maneuver_view
    if mv is None or action.target_id not in session.combatants:
        raise UnresolvableAction(action.kind, action.action_id)
    try:
        effect = decode_maneuver(mv)
    except UnbuildableManeuver as exc:
        # Enumeration never offers one; a hand-built offer that names one is
        # refused, never resolved as something nearby.
        raise UnresolvableAction(action.kind, action.action_id) from exc
    # Every family --- Strike, Grab, Disarm, Takeaway, Shove, Flash, the held
    # man's Crush and Throw, the Block's follow-up, the charge --- is carried
    # out in `actions/martial_resolution.py`.
    return resolve_martial(session, actor, action, mv, effect,
                           template=template, roller=roller)


# ---------------------------------------------------------------------------
# Held actions and placed fields.
# ---------------------------------------------------------------------------


@resolves("hold")
def _resolve_hold(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Hold an Action (6E2 p.20): spend the Phase waiting for a trigger."""
    from kirby_combat.actions.held_action import HeldAction

    new_session, _event = HeldAction.declare(
        session, actor.id,
        trigger_condition=action.summary or "a trigger of the actor's choosing",
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=None, events=_events_since(session, new_session),
    )


@resolves("release_held")
def _resolve_release_held(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Release a held Action --- its trigger has fired.

    The offer's ``action_id`` carries the held event's id, since a combatant
    may be holding more than one and the engine must release the one the
    chooser picked rather than whichever comes first.
    """
    from kirby_combat.actions.held_action import HeldAction

    held_id = action.action_id.split(":", 1)[-1]
    pending = {e.id for e in HeldAction.get_pending(session, actor.id)}
    if held_id not in pending:
        raise UnresolvableAction(action.kind, action.action_id)

    new_session, _event = HeldAction.release(
        session, held_id, trigger_observed="the actor judged the moment right",
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=None, events=_events_since(session, new_session),
    )


#: Half-width of a placed Darkness field, in metres. A JUDGEMENT: 6E1 p.186
#: sizes the field from the power's Area Of Effect, which a synthetic offer
#: does not carry, and this is the smallest square that meaningfully occludes.
DARKNESS_HALF_WIDTH_M = 2.0


def _drop_kept(session, actor, action: LegalAction, kind):
    """He turns one thing off (6E2 p.18: "turning off a Power" is a Zero
    Phase Action). The offer's id names which (`kept_up.drop`)."""
    from kirby_combat.kept_up import drop

    item_id = action.action_id.partition(":")[2]
    try:
        new_session = drop(session, actor.id, kind, item_id)
    except KeyError:
        raise UnresolvableAction(action.kind, action.action_id) from None
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=None, events=_events_since(session, new_session),
    )


@resolves("drop_darkness")
def _resolve_drop_darkness(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    from kirby_combat.kept_up import KeptKind

    return _drop_kept(session, actor, action, KeptKind.DARKNESS)


@resolves("drop_desolid")
def _resolve_drop_desolid(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    from kirby_combat.kept_up import KeptKind

    return _drop_kept(session, actor, action, KeptKind.DESOLID)


@resolves("drop_invisible")
def _resolve_drop_invisible(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    from kirby_combat.kept_up import KeptKind

    return _drop_kept(session, actor, action, KeptKind.INVISIBLE)


def _turn_on(session, actor, action, switch, template, *, roller) -> ResolvedAction:
    """He switches a personal power on (6E2 p.18; `switched_powers`)."""
    from kirby_combat.switched_powers import turn_on

    new_session = turn_on(session, actor, switch, template=template, roller=roller)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=None, events=_events_since(session, new_session),
    )


@resolves("desolidify")
def _resolve_desolidify(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Desolidification on (6E1 p.190)."""
    from kirby_combat.switched_powers import Switched

    return _turn_on(session, actor, action, Switched.DESOLID, template, roller=roller)


@resolves("turn_invisible")
def _resolve_turn_invisible(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Invisibility on (6E1 p.239)."""
    from kirby_combat.switched_powers import Switched

    return _turn_on(session, actor, action, Switched.INVISIBLE, template, roller=roller)


@resolves("drop_image")
def _resolve_drop_image(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    from kirby_combat.kept_up import KeptKind

    return _drop_kept(session, actor, action, KeptKind.IMAGE)


@resolves("darkness_zone")
def _resolve_darkness_zone(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Darkness (6E1 p.186): put a field on the scene that blocks a Sense Group.

    ``Darkness.place`` owns the Attack Roll and the construct, including the
    one-zone-per-Sense-Group rule its docstring insists on. This contributes
    only WHERE (the shared placement helper, a judgement) and the groups,
    read off the power by ``darkness_groups`` --- the same reader Flash and
    Images use.
    """
    from kirby_combat.actions.darkness import Darkness
    from kirby_combat.enumeration import darkness_power
    from kirby_combat.perception import darkness_groups, darkness_personal_immunity

    power = action._attack_view or actor.at_split(darkness_power(build_in_play(actor)))
    if power is None:
        raise UnresolvableAction(action.kind, action.action_id)

    centre = _point_near_nearest_enemy(session, actor, DARKNESS_HALF_WIDTH_M)
    if centre is None:
        raise UnresolvableAction(action.kind, action.action_id)

    x, y, z = centre
    h = DARKNESS_HALF_WIDTH_M
    new_session, result = Darkness.place(
        session,
        attacker_id=actor.id,
        polygon_xy=[(x - h, y - h), (x + h, y - h), (x + h, y + h), (x - h, y + h)],
        elevation_range_m=(z, z + 2 * h),
        sense_groups=sorted(darkness_groups(power)) or ["sight"],
        personal_immunity=darkness_personal_immunity(power),
        ocv_modifier=_placement_range_modifier(session, actor, centre, power),
        roller=roller,
    )
    # "Costs END: yes" (6E1 p.186): the use costs its END or a Charge, hit or
    # miss, as every power's use does; keeping the field up costs it again
    # at each of his Phases (`kept_up.maintain_kept_up`).
    new_session = _pay_for_the_use(new_session, actor, power, template, roller=roller)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


# ---------------------------------------------------------------------------
# Escaping an Entangle.
#
# 6E1 p.216 lists the routes out, and the engine already implements all of
# them. The BODY an escape attempt does soaks against the ENTANGLE's PD/ED,
# never the victim's -- `escape_attempt` takes that already applied, which
# is why the roll happens here and the rule does not.
# ---------------------------------------------------------------------------


def _resolve_grab_escape(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Break a Grab: STR against the grabber's STR (6E2 p.64).

    `Grab.escape` owns the rule, including "grabber wins ties", and had
    never been called by anything --- the escape ladder was keyed to
    Entangle, so a grabbed man was offered no escape at all.

    A CASUAL attempt is half STR (6E2 p.64 gives the victim one
    immediately, at no cost to his action); a full attempt spends the
    Phase and uses all of it.
    """
    from kirby_combat.actions.grab import Grab

    grabber_id = action.target_id or Grab.is_grabbed(session, actor.id)[1]
    if not grabber_id or grabber_id not in session.combatants:
        raise UnresolvableAction(action.kind, action.action_id)

    casual = action.action_id.endswith(":casual")
    own_str = int(actor.combat_stats().str_)
    # MARTIAL ESCAPE (6E2 p.92): this maneuver's STR adds to his own for the BODY
    # roll to break out of a Grab. A maneuver is a Half Phase Action (6E2 p.91),
    # so it is the full attempt that uses it; the Casual roll that takes no time
    # does not.
    from kirby_combat.actions.reactive.martial import escape_maneuver

    martial = None if casual else escape_maneuver(actor)
    new_session, result = Grab.escape(
        session,
        escaper_id=actor.id,
        escaper_str=(own_str // 2 if casual
                     else own_str + (martial.str_bonus if martial else 0)),
        # A Martial Grab holds on with more than its STR (6E2 p.92).
        grabber_str=(int(session.combatants[grabber_id].combat_stats().str_)
                     + Grab.holding_str_bonus(session, actor.id)),
        roller=roller,
    )
    # The STR he used costs END (6E1 p.41's own example is Casual STR to break
    # out of a Grab); Casually, half's worth (6E1 p.132).
    from kirby_combat.actions.entangle import str_escape_end_cost
    from kirby_combat.actions.recording import _spend_attack_end

    new_session = _spend_attack_end(
        new_session, actor, str_escape_end_cost(own_str, casual=casual), template,
        power=None, roller=roller)
    if martial is not None and martial.grabber_falls and result.success:
        # A custom "[DAMAGE] vs Grabs, Target Falls": the break-out throws
        # the man who held him. RULING: on a successful escape, the only
        # roll the maneuver makes.
        from kirby_combat.statuses import FELL

        new_session = _record_outcome(new_session, actor, action, {
            "kind": "martial_escape", "maneuver": martial.name,
            "target_id": grabber_id, FELL: [grabber_id],
        })
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


@resolves("escape_str")
def _resolve_escape_str(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Escape by main force.

    TWO DIFFERENT CONTESTS SHARE THIS KIND. An Entangle escape chews
    through BODY and DEF (6E1 p.215); a Grab escape is STR against the
    grabber's STR, the grabber winning ties (6E2 p.64). Routing a Grab
    through `str_escape_dice` would roll against an Entangle that does
    not exist, so the branch is taken off the `escape:grab:` id the
    enumerator minted for exactly this.
    """
    if action.action_id.startswith("escape:grab:"):
        return _resolve_grab_escape(
            session, actor, action, template=template, roller=roller,
        )
    from kirby_combat.actions.entangle import (
        Entangle, counted_body, escape_body, str_escape_dice,
    )

    # COUNTED BODY, LESS THE ENTANGLE'S PD (6E1 p.216: enough BODY to get past
    # the Entangle's defenses; STR is Normal Damage, 6E2 p.98). This summed
    # the pips and soaked nothing, and a Casual attempt rolled full STR.
    hold = Entangle.held(session, actor.id, mental_paralysis=False)
    if hold is None:
        raise UnresolvableAction(action.kind, action.action_id)
    casual = action.action_id.endswith("casual")
    strength = int(actor.combat_stats().str_)
    dice = str_escape_dice(strength, casual=casual)
    new_session, result = Entangle.escape_attempt(
        session, target_id=actor.id,
        damage_body=escape_body(counted_body(roller.roll_dice(dice, 6)) if dice else 0, hold.pd),
        escape_type="casual" if casual else "full",
    )
    # AND THE STR COSTS END: 1 END per 10 STR used (6E1 p.41),
    # half's worth Casually (6E1 p.132). `str_escape_end_cost` was written
    # for this and never called. NOT BUILT: p.41, pays END for his STR only once
    # a Phase; each attempt pays for its own STR.
    from kirby_combat.actions.entangle import str_escape_end_cost
    from kirby_combat.actions.recording import _spend_attack_end

    new_session = _spend_attack_end(
        new_session, actor, str_escape_end_cost(strength, casual=casual), template,
        power=None, roller=roller)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


@resolves("escape_attack")
def _resolve_escape_attack(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Escape by attacking the Entangle with a power rather than with STR.

    No Attack Roll (6E1 p.216). The power's BODY --- rolled through the damage
    resolver, so Killing and Normal both count right --- less the Entangle's
    PD or ED as the power targets. Against a Mental Paralysis only a Mental
    Blast works, its STUN-only dice counted counted as for a Normal Damage
    attack against the paralysis's Mental Defense (6E1 p.217); the offer's
    ``escape:paralysis:`` id says which Entangle is meant.
    """
    from kirby_combat.actions.entangle import (
        Entangle, counted_body, escape_body, escape_through,
    )
    from kirby_combat.models import DiceValues
    from kirby_combat.resolution.damage import compute_damage

    power = action._attack_view
    if power is None:
        raise UnresolvableAction(action.kind, action.action_id)
    paralysis = action.action_id.startswith("escape:paralysis:")
    hold = Entangle.held(session, actor.id, mental_paralysis=paralysis)
    if hold is None:
        raise UnresolvableAction(action.kind, action.action_id)
    whole = whole_dice_rolled(power)
    # The physical branch goes through `compute_damage`, which reads the last
    # die as the ½d6; `counted_body` counts every die it is handed as whole,
    # so the paralysis branch rolls the whole dice only.
    dice = roller.roll_dice(whole if paralysis else _with_half_die(power, whole), 6)
    if paralysis:
        new_session, result = Entangle.escape_paralysis_attempt(
            session, target_id=actor.id,
            damage_body=escape_body(counted_body(dice), hold.md), method="attack",
        )
    else:
        damage = compute_damage(power, DiceValues(damage=dice), template)
        defense = hold.ed if power.defense_type == "ed" else hold.pd
        new_session, result = Entangle.escape_attempt(
            session, target_id=actor.id,
            # Packet by packet (6E1 p.388): `escape_through`.
            damage_body=escape_through(damage, defense),
            escape_type="full",
        )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


@resolves("escape_ego")
def _resolve_escape_ego(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Break a Mental Paralysis with EGO (6E1 p.217): 1d6 per 5 EGO, counted
    as Normal Damage BODY, against the paralysis's Mental Defense. His own
    Mental Defense adds nothing."""
    from kirby_combat.actions.entangle import (
        Entangle, counted_body, ego_escape_dice, escape_body,
    )

    hold = Entangle.held(session, actor.id, mental_paralysis=True)
    if hold is None:
        raise UnresolvableAction(action.kind, action.action_id)
    ego = int(actor.combat_stats().ego)
    dice = ego_escape_dice(ego)
    body = counted_body(roller.roll_dice(dice, 6)) if dice else 0
    new_session, result = Entangle.escape_paralysis_attempt(
        session, target_id=actor.id,
        damage_body=escape_body(body, hold.md), method="full_ego",
    )
    # At 1 END for each 10 points of EGO he puts in (6E1 p.217).
    from kirby_combat.actions.entangle import ego_escape_end_cost
    from kirby_combat.actions.recording import _spend_attack_end

    new_session = _spend_attack_end(new_session, actor, ego_escape_end_cost(ego),
                                    template, power=None, roller=roller)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


@resolves("escape_teleport")
def _resolve_escape_teleport(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Teleport out (6E1 p.216): no Attack Roll, no BODY --- simply elsewhere.

    An Entangle bought Cannot Be Escaped With Teleportation refuses it
    unless the Teleportation carries at least as many levels of Armor
    Piercing. `teleport_escape` owns that comparison; the AP levels are read
    off the escaper's own power.
    """
    from kirby_combat.actions.entangle import Entangle

    power = action._attack_view
    new_session, result = Entangle.teleport_escape(
        session, target_id=actor.id,
        teleport_ap_levels=int(getattr(power, "armor_piercing_levels", 0) or 0),
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


# ---------------------------------------------------------------------------
# Constructs, fields and the remaining adjustments.
# ---------------------------------------------------------------------------


@resolves("attack_construct")
def _resolve_attack_construct(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Attack a thing rather than a person --- a wall, a door, a debris pile.

    6E2 p.170: objects take BODY and break; they have no STUN behaviour at
    all. `apply_attack_to_construct` owns that, including the DEF an attack
    must beat.

    AN ATTACK ROLL FIRST (6E2 p.170: a human-sized object is DCV 3, other
    sizes take the Target Size modifiers of 6E2 p.51). This door hit
    automatically until 0.45.0. It is `_object_door` with one attack: the
    roll folds range, cover, Brace, Flash and the object's size; its three
    dice are drawn first and recorded on the row; a miss draws no damage
    dice and leaves the object whole. `ResolvedAction.result` is one
    `ObjectShot`, hit or miss.
    """
    construct = _object_aimed_at(session, actor, action)
    if construct is None:
        return _fired_into_rubble(session, actor, action)
    sequence, session, caught = _object_door(
        session, actor, action, construct, template=template, roller=roller,
        attacks=1, ocv_modifier=0)
    (shot,) = sequence.shots
    return _recorded(session, actor, action, shot, {
        "kind": action.kind, "target_id": action.target_id, **shot.roll.record(),
        "body_dealt": sequence.body_dealt,
        "destroyed": sequence.destroyed,
        "collapsed_onto": caught,
    })


@resolves("heal")
def _resolve_heal(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Healing (6E1 p.232): restore what the power is bought for, up to its
    starting value, and never fade.

    This recorded the roll and changed nothing --- a Healing healed nobody.
    `actions/adjust.resolve_heal` owns the rule.
    """
    from kirby_combat.actions.adjust import resolve_heal

    new_session, payload = resolve_heal(
        session, actor, action, roller=roller, template=template,
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=payload, events=_events_since(session, new_session),
    )


@resolves("dispel")
def _resolve_dispel(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Dispel (6E1 p.193): an Attack Roll, then the dice less Power Defense
    against the target power's Active Points; on a win the power is OFF
    until its owner restarts it.

    This recorded the roll and turned nothing off. `actions/dispel.py` owns
    the rule.
    """
    from kirby_combat.actions.dispel import resolve_dispel

    new_session, payload = resolve_dispel(
        session, actor, action, roller=roller, template=template,
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=payload, events=_events_since(session, new_session),
    )


@resolves("presence_attack_group")
def _resolve_presence_attack_group(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """A Presence Attack on everyone it is meant for.

    6E2 p.135 makes a Presence Attack an effect on those who witness it, so
    a group attack is the SAME roll judged against each target's PRE --- not
    a fresh roll per victim. Each landed tier is applied, exactly as the
    single-target door applies it (`pre_attacks/landing.py`).
    """
    from kirby_combat.pre_attacks.landing import (
        apply_presence_results, payload_for, roll_presence_attack,
    )
    from kirby_combat.roster import Roster

    enemies = Roster(session).enemies_of(actor)
    if not enemies:
        raise UnresolvableAction(action.kind, action.action_id)
    results = roll_presence_attack(session, actor, enemies, roller)
    new_session = _record_outcome(session, actor, action, {
        "kind": action.kind,
        "effects": {tid: r.effect for tid, r in results.items()},
        "targets": {tid: payload_for(r) for tid, r in results.items()},
    })
    new_session = apply_presence_results(new_session, actor.id, results)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=results, events=_events_since(session, new_session),
    )


@resolves("push")
def _resolve_push(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Push a power (6E2 p.133): +1 DC for +5 END.

    The offer promises exactly one DC for exactly five END, so this resolves
    the attack it names with one extra Damage Class and spends the END. It
    does NOT re-derive the exchange rate --- that is the offer's summary and
    the book's, not a number invented here.
    """
    from kirby_combat.models import AttackInput, DiceValues

    power = action._attack_view
    if power is None:
        raise UnresolvableAction(action.kind, action.action_id)

    target = session.combatants[action.target_id]
    from kirby_combat.resolution.damage_taken import pushed_power

    # The pushed Damage Class (6E2 p.97: a Killing die is 3 DC, so 1d6
    # Killing pushed is 1d6+1; a Normal die is 1 DC). The attack AS PUSHED.
    # RULING R13 (controller, 2026-12-03): its dice carry the pushed Damage
    # Class, so every reader of `power.damage_dice` (Damage Negation's trim,
    # which trims the attack as rolled; Reduced Penetration's split, which takes
    # added DCs before halving, 6E1 p.388) reads the attack that is rolled, not
    # the one on the sheet.
    power = pushed_power(power, 1)
    attack = AttackInput(
        attacker=actor, target=target, power=power,
        distance_m=_range_to(session, actor, target), aim=None,
        dice=_attack_dice(roller, _with_half_die(power, whole_dice_rolled(power))),
        shots_fired=1
    )
    new_session, result = resolve_attack_in_session(
        session, attack, template, action_type="attack", roller=roller,
    )
    # 6E2 p.133's price. The engine applies no END for a Push anywhere else,
    # so it is spent here rather than left owed -- and it goes through
    # `_spend_end` like every other spend, which puts it in the log. It
    # used to be folded straight onto the combatant and recorded nowhere,
    # so a replayed Push was free.
    new_session = _spend_end(new_session, actor.id, 5, power=power, roller=roller)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


@resolves("hide")
def _resolve_hide(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Hide --- a Stealth attempt against every watcher's PER.

    Contested per observer, because being unseen is not a property of the
    hider: one enemy may lose you while another keeps you in view. The
    engine's `_opposed_perceives` is the contest; this only supplies the two
    target numbers and records who lost track of whom.
    """
    from kirby_combat.perception import _opposed_perceives
    from kirby_combat.roster import Roster

    stats = actor.combat_stats()
    #: 6E1 p.41: a Characteristic Roll is 9 + CHAR/5.
    stealth_target = 9 + int(stats.dex) // 5

    unseen_by: list[str] = []
    for enemy in Roster(session).enemies_of(actor):
        per_target = 9 + int(enemy.combat_stats().int_) // 5
        perceives, _p, _s = _opposed_perceives(per_target, stealth_target, roller)
        if not perceives:
            unseen_by.append(enemy.id)

    return _recorded(session, actor, action, tuple(unseen_by), {
        "kind": action.kind, "unseen_by": unseen_by,
    })


@resolves("stabilize")
def _resolve_stabilize(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Stop a dying man losing BODY (6E2 p.107).

    A successful Paramedics roll by someone else (at -1 for each 2 BODY below
    0) stabilizes a man at 0 BODY or below; it restores no BODY, it only stops
    him losing more.

    So this restores NOTHING. What it changes is the end of every
    subsequent Turn: `encounter._apply_bleeding` reads the log for a
    successful stabilize and stops taking the BODY. Recorded rather than
    stored on the combatant for the reason everything else in this engine
    is --- the fight knows, and a `replace` on a vitals change cannot
    lose it.
    """
    from kirby_combat.resolution.bleeding import (
        EVERYMAN_PARAMEDICS, stabilize_target,
    )

    target_id = action.target_id
    if not target_id or target_id not in session.combatants:
        raise UnresolvableAction(action.kind, action.action_id)
    patient = session.combatants[target_id]

    paramedics = actor.skill_roll_value("PARAMEDICS") or EVERYMAN_PARAMEDICS
    needed = stabilize_target(paramedics_roll=paramedics,
                              current_body=patient.state.current_body)
    rolled = sum(roller.roll_dice(3, 6))
    # 6E1 55: a 3 always succeeds and an 18 always fails.
    made = rolled == 3 or (rolled != 18 and rolled <= needed)

    return _recorded(session, actor, action, made, {
        "kind": action.kind, "target_id": target_id,
        "stabilized": made, "roll": rolled, "needed": needed,
        "body_at": patient.state.current_body,
    })


@resolves("force_wall")
def _resolve_force_wall(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Raise a Barrier (6E1 p.169-171) between the actor and the nearest enemy.

    The wall's BODY and DEF come from the power's levels. WHERE it goes is a
    judgement, and the same one a decoy and a Darkness field make --- the
    shared placement helper --- because a barrier that is not between you
    and the threat is not a barrier.

    WHAT THE BOOK ASKS OF IT (6E1 p.170):
      * placing a Barrier at range takes an Attack Roll against DCV 3, with the Range Modifier
        (6E2 p.38). Within his Reach it is not at Range (6E2 p.38's table:
        "Within Reach (1m)"), and no roll is made.
      * a Barrier is Instant, so END is paid only when it is made --- paid for
        the use, hit or miss, with a Charge if it has them.
      * once made, a Barrier is a physical object that lasts until it is
        destroyed: nothing here or anywhere takes it down
        but damage, and nothing limits how many he raises.
    """
    import uuid
    from datetime import datetime, timezone

    from kirby_combat.models import BASE_REACH_M
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import BarrierRaised, make_author_combatant

    power = action._attack_view
    if power is None:
        raise UnresolvableAction(action.kind, action.action_id)

    scene = session.scene
    centre = _point_near_nearest_enemy(session, actor, FORCE_WALL_STANDOFF_M)
    if scene is None or centre is None:
        raise UnresolvableAction(action.kind, action.action_id)

    x, y, z = centre
    levels = _levels(action)
    half = FORCE_WALL_HALF_WIDTH_M
    wall_id = f"force-wall-{actor.id}-{len(getattr(scene, 'walls', []) or [])}"

    distance = _distance_to(session, actor, centre) or 0.0
    at_range = distance > BASE_REACH_M
    placement: dict = {"at_range": at_range, "hit": True}
    if at_range:
        from kirby_combat.actions.darkness import AREA_DCV

        modifier = _placement_range_modifier(session, actor, centre, power)
        target_number = actor.combat_stats().ocv + modifier + 11 - AREA_DCV
        roll = sum(roller.roll_dice(3, 6))
        placement = {"at_range": True, "hit": roll <= target_number,
                     "roll": roll, "target_number": target_number,
                     "target_dcv": AREA_DCV, "range_modifier": modifier}

    # THE WALL IS AN EVENT. This appended to `scene.walls` in place, so a
    # replay from the log never had it; `BarrierRaised` is what puts it on
    # the board now, through `apply_event` like a move.
    new_session = _record_outcome(session, actor, action, {
        "kind": action.kind,
        "wall_id": wall_id if placement["hit"] else None,
        "body": levels, **placement,
    })
    new_session = _pay_for_the_use(new_session, actor, power, template, roller=roller)
    if not placement["hit"]:
        return ResolvedAction(
            session=new_session, kind=action.kind, action_id=action.action_id,
            result=None, events=_events_since(session, new_session),
        )
    new_session = apply_event(new_session, BarrierRaised(
        id=str(uuid.uuid4()), session_id=new_session.id,
        sequence=len(new_session.event_log) + 1,
        timestamp=datetime.now(timezone.utc),
        author=make_author_combatant(actor.id),
        wall_id=wall_id, name="Force Wall",
        start={"x": x - half, "y": y, "z": z},
        end={"x": x + half, "y": y, "z": z},
        height_m=FORCE_WALL_HEIGHT_M,
        body=levels, def_value=levels, ed_value=levels,
        source_combatant=actor.id,
    ))
    wall = next(w for w in new_session.scene.walls if w.id == wall_id)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=wall, events=_events_since(session, new_session),
    )


# ---------------------------------------------------------------------------
# Movement — the kinds that were blocked on nobody writing a position down.
#
# `scene/movement_legality.movement_reach` has always decided where a mover
# ends up, clamped by walls, surfaces and capacity. `scene/placement.py` is
# the step that records it. Neither judges the other's business: the first
# never moves anybody, the second never decides legality.
# ---------------------------------------------------------------------------


def _move_capacity(actor, mode: str) -> float:
    """How far this mover can go in a Phase, by mode.

    Off `movement_view`, the same view the menu made the offer from. This
    read `characteristic_value(mode.upper())`, which answers for RUNNING and
    LEAPING and is 0 for FLIGHT, TELEPORTATION, SWIMMING and TUNNELING ---
    they are powers, not characteristics (`hero_view`'s own note says so) ---
    so every full move by a flier went nowhere while the menu kept offering
    it. A mode he does not have has no capacity, which `movement_reach` then
    treats as "cannot get there" rather than as an error.
    """
    caps = [c for c in actor.movement_view() if c.mode == mode]
    return max((float(c.combat_m) for c in caps), default=0.0)


def _reach_of(actor, action) -> float:
    """How close this attack needs the actor to be, in metres.

    The attack's own reach --- his (6E2 p.54's 1m base plus a metre per
    level of Stretching) plus its weapon's (6E2 p.201) --- the same figure
    `enumeration` gates the offer on (`actions.reach.attack_reach_m`),
    asked of the same objects rather than re-derived here. An action with
    no attack view (a Grab, a Trip) reaches as far as he does.
    """
    from kirby_combat.actions.reach import attack_reach_m

    power = getattr(action, "_attack_view", None)
    if power is None:
        return float(actor.combat_stats().reach_m)
    return attack_reach_m(actor, power)


def _stop_at_reach(here, there, reach_m: float):
    """A point on the line to `there`, `reach_m` short of it.

    Returns `here` when the mover is already inside reach: closing on
    someone you can already hit is no move at all. It returned `there`,
    the man's own point, and the "move" walked the mover onto him.
    """
    from kirby_world.geometry import distance_3d
    from kirby_world.scene import Position

    if here is None:
        return there
    gap = distance_3d(here, there)
    if gap <= reach_m or gap == 0.0:
        return here
    keep = (gap - reach_m) / gap
    return Position(
        here.x + (there.x - here.x) * keep,
        here.y + (there.y - here.y) * keep,
        here.z + (there.z - here.z) * keep,
    )


def _half_move(actor, mode: str = "running") -> float:
    """A Half Move --- what a combatant covers while still attacking (6E2 p.40)."""
    return _move_capacity(actor, mode) / 2.0


def _full_move(actor, mode: str = "running") -> float:
    """A Full Move --- the whole Phase spent moving, no attack (6E2 p.40)."""
    return _move_capacity(actor, mode)


def closing_move(session: "CombatSession", actor, action: LegalAction):
    """The move a ``move`` or ``half_move`` offer makes, as
    ``(destination, mode, metres)``; None when the man it names is not on
    the map, or a ``half_move`` carries no mode.

    TO WITHIN REACH OF HIM, NOT ONTO HIM (6E2 p.54; Peter's ruling,
    2026-10-31: tests/loop/test_no_two_men_in_one_place.py). A ``move`` is
    the whole Phase spent getting there, a Full Move; a ``half_move`` is
    half of his movement and the Phase is still his after it (6E2 p.24).
    Both resolvers and `squads.order_fit` ask here, so the move judged is
    the move made.
    """
    from kirby_combat.half_phase_offers import HALF_MOVE
    from kirby_world.occupancy import position_of

    if action.kind == HALF_MOVE:
        if action.mode is None:
            return None
        mode, allowance = action.mode, _half_move(actor, action.mode)
    elif action.kind == "move":
        mode = action.mode or "running"
        allowance = _move_capacity(actor, mode)
    else:
        raise ValueError(f"closing_move: {action.kind!r} is not a move or half_move")
    there = position_of(session.scene, action.target_id)
    if there is None:
        return None
    destination = _stop_at_reach(position_of(session.scene, actor.id),
                                 there, _reach_of(actor, action))
    return destination, mode, allowance


@resolves("move")
def _resolve_move(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Close on the named enemy.

    A full Move, since this offer carries no attack --- the actor is
    spending the whole Phase getting there. Where they actually end up is
    `movement_reach`'s call, not this function's: a wall, a missing
    supporting surface or plain distance may leave them short, and a partial
    move is a real move.
    """
    from kirby_combat.placement import move_toward

    closing = closing_move(session, actor, action)
    if closing is None:
        raise UnresolvableAction(action.kind, action.action_id)
    destination, mode, allowance = closing

    new_session, outcome = move_toward(
        session, actor.id, destination,
        mode=mode, distance_m=allowance, template=template, roller=roller
    )
    if outcome is None:
        raise UnresolvableAction(action.kind, action.action_id)

    out = _recorded(new_session, actor, action, outcome, {
        "kind": action.kind, "target_id": action.target_id, "mode": mode,
        "reached": outcome.reachable,
        "landing": [outcome.landing.x, outcome.landing.y, outcome.landing.z],
    })
    # THE MOVE IS PART OF THIS STEP, and so is the END it cost: `_recorded`
    # measures from the session after the move (see `_reposition`).
    return replace(out, events=_events_since(session, out.session))


def _reposition(session, actor, action, *, template, roller, then_attack: bool):
    """Shared body for the four reposition kinds.

    Each offer already chose its destination --- enumeration put it on
    ``reposition_dest`` --- so the resolver moves there and, for the
    strike variants, resolves the attack from the new position. Re-deciding
    the destination here would mean the menu advertised one place and the
    engine went to another.
    """
    from kirby_combat.models import AttackInput, DiceValues
    from kirby_combat.placement import move_toward
    from kirby_world.scene import Position

    if action.reposition_dest is None:
        raise UnresolvableAction(action.kind, action.action_id)

    mode = action.mode or "running"
    x, y, z = action.reposition_dest
    # 6E2 p.24: a Full Move is more than half his movement, and after it he takes
    # no other Action that Phase. So a reposition that ENDS IN AN ATTACK gets a
    # Half Move and nothing more. `enumeration._melee_gate` has always applied
    # that rule when deciding whether to OFFER the close (`half_move_m >=
    # verdict.shortfall_m`); this handed the mover his whole Running anyway, and
    # the sibling resolvers below already ask `_half_move` / `_full_move` by
    # name.
    allowance = (_half_move(actor, mode) if then_attack
                 else _move_capacity(actor, mode))
    new_session, outcome = move_toward(
        session, actor.id, Position(x, y, z),
        mode=mode, distance_m=allowance, template=template, roller=roller
    )
    if outcome is None:
        raise UnresolvableAction(action.kind, action.action_id)

    payload = {
        "kind": action.kind, "target_id": action.target_id, "mode": mode,
        "reached": outcome.reachable,
        "landing": [outcome.landing.x, outcome.landing.y, outcome.landing.z],
    }

    power = action._attack_view
    if not (then_attack and power is not None and action.target_id):
        out = _recorded(new_session, actor, action, outcome, payload)
        # THE MOVE IS PART OF THIS STEP. `_recorded` measures from the
        # session it is handed, which is the one AFTER the move, so the
        # step's events left out the `MovementResolved` the move had just
        # written --- a consumer persisting what it is handed lost the walk.
        return replace(out, events=_events_since(session, out.session))

    # The strike happens FROM the landing point, which is the whole reason
    # these are one action rather than two: the move buys the shot.
    target = new_session.combatants[action.target_id]
    attack = AttackInput(
        attacker=new_session.combatants[actor.id], target=target, power=power,
        # FROM THE LANDING POINT. `new_session` already holds the new
        # position, so this is the range after the move, which is the only
        # one the shot is actually taken at.
        distance_m=_range_to(new_session, new_session.combatants[actor.id], target),
        aim=None,
        dice=_attack_dice(roller, _with_half_die(power, whole_dice_rolled(power))), shots_fired=1
    )
    after, result = resolve_attack_in_session(
        new_session, attack, template, action_type="attack",
        roller=roller,
    )
    return ResolvedAction(
        session=after, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, after),
    )


@resolves("reposition", "reposition_vantage", "reposition_push")
def _resolve_reposition(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Move to a chosen point --- for cover, for a vantage, or to shove past.

    No attack follows: the destination IS the action. `reposition_vantage`
    differs only in why enumeration picked the point (a line of sight it
    wanted), which is already baked into ``reposition_dest``.

    AND A PUSH IS PAID FOR. `reposition_push` is the offer to shove past
    your normal movement --- the menu prints it as "+8m for +10 END" ---
    and `LegalAction.push_end` carries that price. Enumeration set it and
    this read `reposition_dest` and nothing else, so the extra metres were
    free in every fight the engine has run. 6E2 p.133 is the rule the
    engine already cites for Pushing: END is what a Push is bought with.

    The distance was never the bug --- enumeration computes the
    destination inside the pushed radius, so the actor does travel it.
    Only the price was missing.
    """
    out = _reposition(session, actor, action, template=template, roller=roller, then_attack=False)
    cost = int(getattr(action, "push_end", 0) or 0)
    if action.kind == "reposition_push" and cost > 0:
        mode = action.mode or "running"
        caps = [c for c in actor.movement_view() if c.mode == mode]
        out = replace(out, session=_spend_end(
            out.session, actor.id, cost,
            power=max(caps, key=lambda c: c.combat_m) if caps else None, roller=roller))
    return out


def _spend_end(session, combatant_id: str, cost: int, *, power, roller):
    """Take a Push's END: the Pushed reposition (6E2 p.133) and the Pushed
    attack (6E2 p.133), from the pool the pushed power draws on --- A power fed
    by an Endurance Reserve can be Pushed (6E1
    p.205). See `kirby_combat.endurance.spend_from`."""
    from kirby_combat.endurance import spend_from

    return spend_from(session, combatant_id, cost, power=power, roller=roller)


@resolves("reposition_strike", "move_strike")
def _resolve_reposition_strike(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Move, then strike from where you land.

    `move_strike` closes on the target; `reposition_strike` goes to a point
    enumeration chose. Both end in an attack resolved from the NEW position,
    which is what makes them a single action rather than two.
    """
    from kirby_world.occupancy import position_of

    if action.reposition_dest is None and action.target_id:
        # `move_strike` names an enemy rather than a point: close on them.
        # TO WITHIN REACH OF HIM, not ONTO him. This used the target's own
        # position as the destination, so a closing fighter walked the
        # whole gap and finished the Phase standing in the same spot as
        # the man he had just hit --- and paid the full distance for it,
        # which is what pushed the move over a Half Move (6E2 p.24).
        destination = position_of(session.scene, action.target_id)
        if destination is None:
            raise UnresolvableAction(action.kind, action.action_id)
        here = position_of(session.scene, actor.id)
        destination = _stop_at_reach(here, destination, _reach_of(actor, action))
        object.__setattr__(
            action, "reposition_dest",
            (destination.x, destination.y, destination.z),
        )
    return _reposition(session, actor, action, template=template, roller=roller, then_attack=True)


@resolves("pickup")
def _resolve_pickup(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Pick up an adjacent debris chunk, to throw next Phase.

    Enumeration already applied every gate the rule has --- the chunk is
    within reach, the actor is not already holding one, STR is enough to
    lift it. What is left is recording that they now hold it, keyed by the
    construct id the offer names.
    """
    obj_id = action.action_id.split(":", 1)[-1]
    if not obj_id:
        raise UnresolvableAction(action.kind, action.action_id)
    return _recorded(session, actor, action, obj_id, {
        "kind": action.kind, "object_id": obj_id,
    })


# ---------------------------------------------------------------------------
# The three maneuvers that had NO ENGINE RULE — sub-project B.
#
# Unlike everything above, these were not unwired rules waiting for a caller.
# Nothing in the engine implemented them at all. Each is an Attack Roll at a
# CV penalty with a specific consequence, and each citation below comes from
# enumeration's own offer summary -- the menu has been promising these exact
# numbers to choosers all along, with nothing behind them.
# ---------------------------------------------------------------------------


def _maneuver_attack(
    session, actor, action: LegalAction, *, template, roller, power,
    ocv_modifier: int, damage_dice: int | None = None,
    action_type: str = "strike", payload_extras=None,
):
    """An Attack Roll at a maneuver's CV penalty.

    Goes through `resolve_attack_in_session` rather than rolling to-hit by
    hand, so a maneuver gets every rule a normal attack gets -- CV
    modifiers, the hit determination, damage application -- instead of a
    second, thinner copy of the resolution path.

    6E2 p.125's two questions of perception -- the attacker's OCV turns on
    whether HE can perceive the target, the target's DCV on whether the
    TARGET can perceive the attacker -- are asked by
    `recording.py::_fold_session_cvs`, on the path this function already
    takes, along with the Dodge, the Surprise and any Drained CV. They were
    asked here for a week and at one other resolver, which is how a rule
    ends up at two doors out of seven.

    THE CALLER NAMES THE POWER. Trip and Disarm are STR maneuvers and roll
    with the bare-handed Strike; Spread trades dice off the power on its
    offer. This used to pick `action._attack_view or actor.attacks[0]`
    itself, so a man with no attack powers could not Disarm (the menu had
    offered it: prod 2026-10-26) and a blaster Disarmed through his blast.
    """
    from kirby_combat.models import AttackInput, DiceValues

    target = session.combatants[action.target_id]
    # `damage_dice` is the count ROLLED, half die included (see `_with_half_die`).
    dice = (damage_dice if damage_dice is not None
            else _with_half_die(power, int(power.damage_dice or 0)))
    attack = AttackInput(
        attacker=actor, target=target, power=power,
        distance_m=_range_to(session, actor, target), aim=None,
        dice=_attack_dice(roller, max(0, dice)),
        ocv_modifier=ocv_modifier, shots_fired=1
    )
    new_session, result = resolve_attack_in_session(
        session, attack, template, action_type=action_type,
        roller=roller,
        # HAND-TO-HAND, and said so rather than derived. Trip (6E2 p.83)
        # and Disarm (p.60) are hand-to-hand maneuvers; the power on the
        # offer is only a damage handle and may well be a ranged one, which
        # would put them on p.7's Ranged row -- OCV to ZERO rather than
        # halved. A2's helper hard-coded the HTH row for exactly this
        # reason; the door takes the same fact as a parameter.
        combat_type=HTH,
        # A maneuver's own payload keys, folded in BEFORE the row is
        # applied. See `resolve_attack_in_session`: a row is never edited
        # after `apply_event` has committed it.
        payload_extras=payload_extras)
    # `effective_ocv`, `target_dcv` and `margin` are stamped by
    # `resolve_attack_in_session` itself now -- the one path an attack and a
    # maneuver both take -- so the re-stamping helper that used to run here
    # (and only here) is gone.
    return new_session, result


#: The house-rule save's skill (kirby-api Spec C §3). Named once so
#: the resolver and any future reader agree on the xmlid the cost engine
#: writes for Acrobatics.
ACROBATICS = "ACROBATICS"


def _acrobatics_save(session, target_id: str | None, result, *, roller):
    """The tripped man's roll to keep his feet, or None if he never rolls.

    House rule (kirby-api Spec C §3, 2026-08), NOT
    6E2 p.83, which states Trip with no save. See `_resolve_trip` for why it
    is carried here and labelled rather than blended in.

    Returns `{"rolled", "target", "roll", "kept_feet"}` on a hit against a
    target that owns ACROBATICS, and None otherwise: a missed Trip and a man
    with no skill both leave nothing to record.
    """
    if not result.hit or not target_id or target_id not in session.combatants:
        return None
    tripped = session.combatants[target_id]
    # A flat stat block owns no skills at all -- it has no `skill_roll_value`
    # to ask -- which is the same fact as "this man has no ACROBATICS", and
    # is recorded the same way. Asked for rather than assumed: until this
    # line, a landed Trip against a stat-block combatant raised
    # AttributeError and took the whole Phase down with it.
    if not hasattr(tripped, "skill_roll_value"):
        return None
    skill_roll = tripped.skill_roll_value(ACROBATICS)
    if skill_roll is None:
        return None
    # `-max(0, margin)`: never a bonus for having been hit by a hair.
    needed = int(skill_roll) - max(0, int(result.to_hit.margin))
    rolled = sum(roller.roll_dice(3, 6))
    return {
        "rolled": True, "target": needed, "roll": rolled,
        "kept_feet": rolled <= needed,
    }


@resolves("trip")
def _resolve_trip(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Trip (6E2 p.83): −1 OCV, no damage, and on a hit the target goes prone.

    THE CONSEQUENCE NOW HAS SOMEWHERE TO LIVE. `prone` was a documented gap
    in `statuses.py` --- its consumers existed (`scene/cover.py` takes
    `target_is_prone_or_diving`, `actions/martial_arts.py` has
    `target_falls`) and nothing could ever set it. This resolver is that
    source: the payload carries `kind="trip"` and `hit`, and
    `statuses._is_prone` folds it.

    No damage: the Attack Roll decides whether they go down, and that is
    the whole effect.

    House rule (kirby-api Spec C §3, 2026-08): a target with
    ACROBATICS may roll to keep its feet, at a penalty equal to the margin
    by which the Trip landed. THIS IS NOT IN 6E2 p.83 --- the book states
    the maneuver above and no save, and none is invented here; the save
    arrives from the consuming application, which has resolved Trip this
    way, and it is labelled rather than blended in so that removing it is a
    single deletion. The penalty is `-max(0, margin)`: a Trip that barely
    landed is easier to recover from, and a margin can never become a
    BONUS to the man being tripped.

    The save is rolled only on a hit and only when the skill is there. No
    ACROBATICS means no roll at all, recorded as `acrobatics_save: None`
    rather than as a save that was made and failed --- "there was nothing
    to roll" and "the roll was lost" are different facts, and a reader of
    the log should be able to tell them apart.
    """
    def _trip_payload(result) -> dict:
        """The Trip's own keys, built BEFORE the row is applied.

        THIS USED TO EDIT A COMMITTED ROW. The resolver ran the attack
        through `apply_event`, then rebuilt the log list and
        `dataclasses.replace`d `event_log[-1]`'s payload to stamp
        `kind="trip"` and the save onto it. A consumer that persists rows
        as they are emitted -- which is what an append-only record means
        -- stored the row BEFORE the edit, `statuses._is_prone` folded
        that, and the replayed fight had a man standing whom the live
        fight had prone: different DCV, different legal actions, a
        different next actor.

        `kind` is re-labelled here because the attack wrapper calls it a
        "strike", which is what it mechanically is; the fold needs to know
        it was a Trip.

        The save is read off the session as it stands BEFORE the attack.
        It asks for ACROBATICS, which is a build fact -- being hit does
        not take a man's skills away -- so the answer is the same either
        way, and asking here is what lets the row be finished before it is
        written.
        """
        save = _acrobatics_save(
            session, action.target_id, result, roller=roller,
        )
        return {
            "kind": "trip", "target_id": action.target_id,
            "acrobatics_save": save,
            # The single fact `statuses._is_prone` folds. Prone is applied
            # when the Trip landed AND the save is absent or lost --
            # computed once, here, rather than re-derived by every reader
            # out of `hit` and the save together.
            "is_prone_after": bool(
                result.hit and (save is None or not save["kept_feet"])
            ),
        }

    new_session, result = _maneuver_attack(
        session, actor, action, template=template, roller=roller,
        power=actor.str_strike_view(), ocv_modifier=-1, damage_dice=0,
        payload_extras=_trip_payload,
    )

    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


@resolves("disarm")
def _resolve_disarm(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Disarm (6E2 p.60): -2 OCV to knock a weapon out of the target's hand.

    THE DISARMING IS REAL NOW. This engine tracked no weapons, so a Disarm
    that landed took nothing away. The offer names the weapon
    (`kirby_combat.weapons`, an Accessible Focus in the target's hand,
    6E1 p.377), and 6E2 p.60 decides it: on a hit the two men have a STR Versus
    STR Contest, each rolling 1d6 per 5 STR and counting Normal Damage BODY; a
    higher attacker total or a tie means the Disarm works and the weapon flies
    1d6+1 meters the way the blow went. Off his sheet until somebody picks it
    up (`pick_up_weapon`).

    NOT MODELLED: p.60's optional modifiers (unarmed against a weapon,
    two-handed weapons, a Surprised target's Casual STR, a Martial Disarm's
    STR resisting), each the GM may choose to apply.
    """
    from kirby_combat import weapons as W

    weapon = action._weapon
    target = session.combatants.get(action.target_id) if action.target_id else None
    if weapon is None or target is None or W.holder_of(session, weapon) != target.id:
        raise UnresolvableAction(action.kind, action.action_id)
    strength = int(actor.combat_stats().str_)
    won: dict = {}

    def _disarm_payload(result) -> dict:
        p = {"kind": "disarm", "target_id": target.id,
             "weapon_owner_id": weapon.owner_id, "weapon_id": weapon.weapon_id,
             "weapon_name": weapon.name, "disarm_str": strength}
        if result.hit:
            contest = W.disarm_contest(
                roller, attacker_str=strength,
                defender_str=int(target.combat_stats().str_))
            p["disarm_contest"] = contest
            won["yes"] = contest["won"]
        return p

    new_session, result = _maneuver_attack(
        session, actor, action, template=template, roller=roller,
        power=actor.str_strike_view(), ocv_modifier=-2, damage_dice=0,
        payload_extras=_disarm_payload,
    )
    if won.get("yes"):
        new_session, _landing = W.knock_away(
            new_session, weapon, attacker_id=actor.id, target_id=target.id,
            roller=roller)
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


def reach_the_spot(session: "CombatSession", actor, action: LegalAction, spot, *,
                   template: "CombatTemplate", roller) -> "CombatSession":
    """Get him to within reach of ``spot`` (a thing on the ground) for a
    pick-up: the Half Move the offer named (``reposition_dest``), then a
    check that he is in reach. ``spot`` None (no map) is always in reach.
    Raises `UnresolvableAction` when he is not. Shared by every pick-up
    (``pick_up_weapon``, ``pick_up_clip``; 6E2 p.60)."""
    from kirby_combat.placement import move_toward
    from kirby_world.geometry import distance_3d
    from kirby_world.occupancy import position_of
    from kirby_world.scene import Position

    if spot is None:
        return session
    reach = float(getattr(actor.combat_stats(), "reach_m", 1.0) or 1.0)
    if action.reposition_dest is not None:
        dest = Position(*action.reposition_dest)
        session, _ = move_toward(session, actor.id, _stop_at_reach(
            position_of(session.scene, actor.id), dest, reach),
            mode="running", distance_m=_half_move(actor), template=template, roller=roller)
    here = position_of(session.scene, actor.id)
    if here is None or distance_3d(here, spot) > reach + 1e-6:
        raise UnresolvableAction(action.kind, action.action_id)
    return session


@resolves("pick_up_weapon")
def _resolve_pick_up_weapon(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Pick a weapon up off the ground (6E2 p.23: picking up a Disarmed weapon takes a Half Phase; p.60: getting a Disarmed weapon back usually takes a Half Phase to reach it and another Half Phase to pick it up).

    The offer says whether he must move first (``reposition_dest`` is the
    weapon's spot): a Half Move to it, then the pick-up. Back in its owner's
    hand it is his again (`apply_event` folds it back onto his sheet); in
    anybody else's it is out of the owner's reach, and no use to the holder
    unless it is a money weapon in a money fight (`kirby_combat.weapons`'
    ruling, 6E1 p.380; 6E2 p.198, `held_gear`).

    RULING (Peter, 2026-11-27; extended to any holder 2026-12-03): it goes
    into the hands it needs (Required Hands, 6E2 p.200; `grips`); with them
    full there is no pickup, so one played anyway is refused here.
    """
    from kirby_combat import weapons as W
    from kirby_combat.grips import free_hands, hand_to_take

    weapon = action._weapon
    if weapon is None or not W.on_ground(session, weapon):
        raise UnresolvableAction(action.kind, action.action_id)
    if hand_to_take(free_hands(session, actor.id), weapon.hands) is None:
        raise UnresolvableAction(action.kind, action.action_id)
    start = session
    session = reach_the_spot(session, actor, action, W.ground_position(session, weapon),
                             template=template, roller=roller)
    session = W.move_weapon(session, weapon, by_id=actor.id, cause=W.PICKED_UP,
                            holder_id=actor.id, position=None)
    return ResolvedAction(
        session=session, kind=action.kind, action_id=action.action_id,
        result=None, events=_events_since(start, session),
    )


#: Dice traded for OCV by a Spread. The offer is built with exactly two
#: (`enumeration.py` appends `:2` to the action_id), so the resolver reads
#: it off the id rather than assuming.
SPREAD_DEFAULT_DICE = 2


@resolves("spread")
def _resolve_spread(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Spread (6E2 p.50): sacrifice damage dice, one for one, for OCV.

    The trade is symmetrical --- N fewer dice buys +N OCV --- and the count
    rides on the action_id's trailing `:N`, because that is where
    enumeration put it when it wrote the offer. Reading it back means the
    menu and the resolution cannot disagree about how many dice were sold.
    """
    power = action._attack_view
    if power is None:
        raise UnresolvableAction(action.kind, action.action_id)

    tail = action.action_id.rsplit(":", 1)[-1]
    spread = int(tail) if tail.isdigit() else SPREAD_DEFAULT_DICE
    base = int(power.damage_dice or 0)
    if spread >= base:
        # Selling every die buys OCV for an attack that cannot hurt anyone.
        raise UnresolvableAction(action.kind, action.action_id)

    # The attack AS SPREAD: the whole dice left after the trade, and the ½d6
    # still on top of them --- Spread sells whole dice (6E2 p.50). RULING R13
    # (controller, 2026-12-03): the power carries the count, so every reader
    # of `damage_dice` (Damage Negation's trim, Reduced Penetration's split,
    # 6E1 p.388) sees the attack as rolled; the count rolled is stated
    # explicitly from that same power.
    spread_power = replace(power, damage_dice=base - spread)
    new_session, result = _maneuver_attack(
        session, actor, action, template=template, roller=roller,
        power=spread_power, ocv_modifier=+spread,
        damage_dice=_with_half_die(spread_power, spread_power.damage_dice),
        action_type="attack",
    )
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=result, events=_events_since(session, new_session),
    )


# ---------------------------------------------------------------------------
# The last three — the ones that needed machinery rather than wiring.
# ---------------------------------------------------------------------------


@resolves("coordinate")
def _resolve_coordinate(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Join a coordinated strike (6E2 p.44).

    A Teamwork roll --- or Tactics, or a flat DEX 8- for a character with
    neither --- to time this Phase's blow with an ally's. The window lives
    in the log and `coordination.window_for` folds it; nothing is held in a
    dict on the session, for the same reason `session/effects.py` gives.

    THE POOL IS APPLIED. 6E2 p.44's payoff --- participants' STUN pooled
    against the target's CON, so two blows that each fall short can
    together Stun --- happens as a DERIVATION rather than by rescheduling
    attacks to resolve simultaneously, which a one-actor-per-Phase loop
    cannot do. `statuses._is_stunned` reads the pool as a second SET source
    alongside a single attack's own `status_changes`. See
    `kirby_combat/coordination.py` for why the derivation is the honest
    mechanism and not a workaround.
    """
    from kirby_combat.coordination import CoordinationRoll, roll_profile

    skill, target_number = roll_profile(actor)
    attempt = CoordinationRoll(
        combatant_id=actor.id, target_id=action.target_id,
        skill=skill, target_number=target_number,
        roll=sum(roller.roll_dice(3, 6)),
    )
    return _recorded(session, actor, action, attempt, {
        "kind": action.kind,
        "combatant_id": actor.id,
        "target_id": action.target_id,
        "segment": session.timeline.segment,
        "skill": skill,
        "target_number": target_number,
        "roll": attempt.roll,
        "joined": attempt.joined,
    })


def _resolve_split(
    session: "CombatSession", actor, action: LegalAction, *,
    kind_prefix: str, opening: bool,
) -> ResolvedAction:
    """Record a split of a Multipower's reserve and fold it onto the actor.

    6E1 p.402-404: the reserve is divided among the slots. The completed id
    (`framework.SPLIT_SUFFIX`) carries the points; they are re-held to the
    rule HERE rather than trusted from the menu, because an offer is not a
    permission slip --- a hand-built id would otherwise switch on a split
    the build cannot pay for. An id that does not state a split (the
    retired slot-list shape among them) is refused (`split_of_action`).

    Two events: the ActionDeclared/ActionResolved pair every resolver
    records, and `SlotsAllocated`, which `apply_event` folds onto
    `CombatantState.slot_points`. An opening is not a re-split: its kind is
    ``opening_split``, so `reallocated_this_phase` (6E1 p.408) never counts
    it.
    """
    import uuid
    from datetime import datetime, timezone

    from kirby_combat.framework import (
        split_choice_of, split_of_action,
    )
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import SlotsAllocated, make_author_combatant
    from kirby_combat.split_menu import effect_text

    framework_id, tail = split_of_action(action.action_id, kind_prefix)
    if not framework_id:
        raise UnresolvableAction(action.kind, action.action_id)
    # The framework WITH ITS LADDERS, so the split is held to every rule
    # (`SlotTerms.steps`, R9/R10). One the actor cannot price is refused,
    # never checked against half the rule.
    view = actor.priced_framework(framework_id)
    if view is None:
        raise UnresolvableAction(action.kind, action.action_id)
    # A split is keyed on slot ids and outlives this process (the log, a
    # snapshot); a slot with no id of its own has only a process-local one
    # (`hero_view.slot_id_is_stable`), so its framework cannot be split.
    from kirby_combat.hero_view import slot_id_is_stable

    unstable = [s.name for s in view.slots if not slot_id_is_stable(s.slot_id)]
    if unstable:
        raise UnresolvableAction(action.kind, action.action_id) from ValueError(
            f"{view.name}: slot(s) {unstable!r} carry no id of their own, so "
            "a split of it could not be read back (6E1 p.402-404)")

    in_session = session.combatants.get(actor.id)
    if in_session is None:
        raise UnresolvableAction(action.kind, action.action_id)
    # An absent entry is "not opened yet" (structural), not a domain default.
    opened = framework_id in in_session.state.slot_points
    if opening == opened:
        # An opening on an opened framework, or a re-split of one never opened.
        raise UnresolvableAction(action.kind, action.action_id)
    current = in_session.state.slot_points[framework_id] if opened else {}
    try:
        # The presets are the menu's; the resolver holds the answer to the
        # rule alone, so it builds the choice without them.
        slot_points = split_choice_of(view, current, presets=()).parse(tail)
    except ValueError as exc:
        raise UnresolvableAction(action.kind, action.action_id) from exc

    drawn = sum(slot_points.values())
    new_session = _record_outcome(session, actor, action, {
        "kind": action.kind,
        "combatant_id": actor.id,
        "framework_id": framework_id,
        "slot_points": slot_points,
        "active_points_drawn": drawn,
    })
    new_session = apply_event(new_session, SlotsAllocated(
        id=str(uuid.uuid4()), session_id=new_session.id,
        sequence=len(new_session.event_log) + 1,
        timestamp=datetime.now(timezone.utc),
        author=make_author_combatant(actor.id),
        combatant_id=actor.id, framework_id=framework_id,
        slot_points=slot_points, opening=opening,
        effect_text=effect_text(view, slot_points, lead=None),
    ))
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=(framework_id, slot_points),
        events=_events_since(session, new_session),
    )


@resolves("reallocate")
def _resolve_reallocate(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Re-split a Multipower's reserve as a Zero Phase Action (6E1 p.402-404,
    once a Phase: p.408). See `_resolve_split`."""
    return _resolve_split(session, actor, action,
                          kind_prefix="reallocate_slots", opening=False)


@resolves("opening_split")
def _resolve_opening_split(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """State the split a fight begins with (6E1 p.402-404). Not a re-split,
    so it does not spend the Phase's one allowance (p.408). See
    `_resolve_split`."""
    return _resolve_split(session, actor, action,
                          kind_prefix="opening_split", opening=True)


@resolves("reconfigure_vpp")
def _resolve_reconfigure_vpp(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Reconfigure a Variable Power Pool --- record the intent.

    WHAT THIS DELIBERATELY DOES NOT DO: build the power. The offer says
    "build a new power from the catalog", and constructing a costed power
    is the BUILD engine's work (kirby-cost), not combat's. Combat consumes
    the build engine's shape; it does not become a second one. A consumer
    builds the power, checks it against the pool, and brings it back as a
    normal attack power.

    So this records that the pool was opened for reconfiguration, keyed by
    framework, which is the part that belongs to the fight. Doing more here
    would put cost math in the combat engine --- the exact thing the north
    star forbids.
    """
    from kirby_combat.framework import framework_id_of

    framework_id = framework_id_of(action.action_id)
    if not framework_id:
        raise UnresolvableAction(action.kind, action.action_id)

    return _recorded(session, actor, action, framework_id, {
        "kind": action.kind,
        "combatant_id": actor.id,
        "framework_id": framework_id,
    })


# ---------------------------------------------------------------------------
# The eight kinds a literal-only AST scan could not see.
#
# `enumerate_actions` builds three of its offers with a COMPUTED kind --
# `kind = "sweep" if is_hth else "multiple_attack"`, the interaction-skill
# loop, and the climb loop -- so a scan matching `kind="literal"` counted 51
# where the real total is 59. The "every offered kind is registered" test was
# passing against an incomplete set, which is why `ALL_ACTION_KINDS` now
# names them all in one place instead.
#
# Found by running the O.K. Corral: 27 of 31 model picks came back
# `multiple_attack` and were skipped, in a fight the count said was fully
# covered.
# ---------------------------------------------------------------------------


#: Three attacks in a Multiple Attack at one target (6E2 p.74's example is
#: three shots at one man; p.73 suggests a GM cap of 2-3); enumeration writes that into
#: the offer. The constant is the fallback for a hand-built action that
#: names no count.
ONE_TARGET_ATTACKS = 3


def _offer_count(action: LegalAction, *, default: int) -> int:
    """The shot or target count the OFFER named, from its action_id tail.

    Enumeration writes the number it advertised into the id (`...:3`), so
    reading it back is what keeps the menu and the resolution quoting the
    same figure. A tail that is not a number means the offer did not say,
    and the default applies.
    """
    tail = (action.action_id or "").rsplit(":", 1)[-1]
    return int(tail) if tail.isdigit() and int(tail) > 0 else default


def _resolve_shots(session, actor, action: LegalAction, *, template, roller,
                   targets: list, per_shot_ocv: list,
                   stop_on_miss: bool = False) -> tuple:
    """Resolve one attack per (target, OCV) pair, in order.

    THE THING THAT WAS MISSING. `MultipleAttack.compute` and `Sweep.compute`
    return the OCVs --- they are modifier
    calculators, not resolvers. Recording that ladder and stopping means a
    Multiple Attack hits nobody, which is worse than not offering it: the
    menu promises "hit all N enemies", the Phase is spent, and no damage
    moves.

    Found by running the O.K. Corral to a finish. The model picked
    `multiple_attack` in 139 of 143 Phases and the fight could never end,
    because every one of those Phases was a no-op. A test asserting the
    OCVs were recorded passed the whole time.

    Each shot goes through `resolve_attack_in_session` at its own OCV, so
    every shot gets the real to-hit, the real damage and the real damage
    application -- rather than a second, thinner copy of any of them.

    `stop_on_miss` is 6E2 p.73's other half: in a Multiple Attack, missing
    any Attack Roll makes every remaining attack in the sequence miss too.
    Without it the maneuver is many chances at no risk; the page's own
    example turns on it, stopping a character who misses his second
    attack from reaching the third target at all.
    """
    from kirby_combat.models import AttackInput, DiceValues
    from kirby_combat.talents.dc_talents import deadly_blow_against

    power = action._attack_view or next(iter(actor.attacks or []), None)
    if power is None:
        raise UnresolvableAction(action.kind, action.action_id)

    base_ocv = int(actor.combat_stats().ocv)
    results = []
    for target, ocv in zip(targets, per_shot_ocv):
        current = session.combatants.get(target.id)
        if current is None or is_down(current):
            continue          # a shot at someone already down is wasted
        # Each shot as it strikes this man (a Deadly Blow may be for one).
        shot = deadly_blow_against(session, actor.id, power, current.id, as_of=None)
        attack = AttackInput(
            attacker=session.combatants[actor.id], target=current, power=shot,
            # Each shot pays the Range Modifier a single shot at this man
            # would (6E2 p.73 charges the multi-shot penalty on top of the
            # usual modifiers). This was `None`, so a Multiple Attack at
            # 64 m rolled at OCV 18 where a single shot rolled at 14.
            distance_m=_range_to(session, actor, current), aim=None,
            dice=_attack_dice(roller, _with_half_die(shot, whole_dice_rolled(shot))),
            ocv_modifier=ocv - base_ocv, shots_fired=1
        )
        session, result = resolve_attack_in_session(
            session, attack, template, action_type="attack",
            roller=roller,
        )
        results.append((target.id, result))
        if stop_on_miss and not result.hit:
            # The rest of the sequence automatically misses, so there is
            # nothing further to roll. They are absent from `results`
            # rather than recorded as misses: a shot that was never taken
            # and a shot that was taken and missed are different facts,
            # and the caller's `hits` count reads the same either way.
            break
    return session, results


def _multi_attack(session, actor, action, *, template, roller, sweep: bool):
    """Sweep and Multiple Attack (6E2 p.73-74, both Multiple Attacks in 6E): several targets in
    one Phase at a widening OCV penalty, and half DCV for the whole Phase.

    Identical arithmetic --- `Sweep.compute` delegates to
    `MultipleAttack.compute` --- and the engine keeps them as two names
    because the book does: a Sweep is hand-to-hand and can only reach what
    is already within Reach, which enumeration has already gated.

    EVERY ENEMY THE OFFER NAMED, AND NO OTHERS. The offer carries its
    targets in ``target_ids`` and quotes the OCV for exactly that many, so
    the count is the chooser's to weigh, neither the resolver's to shrink
    nor its to widen.
    """
    from kirby_combat.actions.multiple_attack import MultipleAttack
    from kirby_combat.actions.sweep import Sweep

    from kirby_combat.roster import Roster

    # THE OFFER'S TARGETS, NOT THE ROSTER'S. Enumeration gated a Sweep to
    # the enemies in Reach and priced the OCV for that many; rebuilding the
    # list from the roster here struck men the offer never named, at a
    # penalty it never quoted. An offer with no `target_ids` was built by
    # hand rather than by `enumerate_actions`, and keeps the old meaning:
    # every enemy.
    if action.target_ids:
        targets = [session.combatants[i] for i in action.target_ids
                   if i in session.combatants]
    else:
        targets = Roster(session).enemies_of(actor)
    if not targets:
        raise UnresolvableAction(action.kind, action.action_id)

    _refuse_past_the_clip(session, actor, action, len(targets))
    compute = Sweep.compute if sweep else MultipleAttack.compute
    outcome = compute(base_ocv=int(actor.combat_stats().ocv),
                      num_targets=len(targets))
    new_session, results = _resolve_shots(
        session, actor, action, template=template, roller=roller,
        targets=targets, per_shot_ocv=list(outcome.per_shot_ocv),
        stop_on_miss=True,
    )
    new_session = _record_outcome(new_session, actor, action, {
        "kind": action.kind,
        "target_ids": [t.id for t in targets],
        "shots_taken": len(results),
        "per_target_ocv": list(outcome.per_shot_ocv),
        "dcv_factor": outcome.dcv_factor,
        "hits": sum(1 for _t, r in results if r.hit),
        "stun_dealt": sum(r.stun_dealt for _t, r in results),
    })
    return ResolvedAction(
        session=new_session, kind=action.kind, action_id=action.action_id,
        result=results, events=_events_since(session, new_session),
    )


@resolves("sweep")
def _resolve_sweep(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Sweep --- a hand-to-hand Multiple Attack (6E2 p.73)."""
    return _multi_attack(session, actor, action, template=template, roller=roller, sweep=True)


@resolves("multiple_attack")
def _resolve_multiple_attack(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Multiple Attack --- the ranged form (6E2 p.73)."""
    return _multi_attack(session, actor, action, template=template, roller=roller, sweep=False)


#: How badly a Climbing roll must miss before the climber falls. GM RULING,
#: ported from the deleted driver: 6E1 p.68 says a failed roll usually means he
#: cannot climb it, though a very bad roll may mean a fall, and leaves
#: "spectacularly" to the GM. Missing by 5 or more is this engine's reading.
CLIMB_SPECTACULAR_MISS = 5


def _climb(session, actor, action: LegalAction, *, fast: bool, roller, template):
    """Climb a wall (6E1 p.68, 6E2 p.46-47): roll, then move -- or fall.

    THE CLIMB USED TO GO NOWHERE. This recorded a `climbing:<wall>` status
    nothing folded and the modifiers nothing read, rolled nothing and moved
    nobody, so a man spent Phase after Phase "climbing" at the foot of the
    wall. The driver it was carved out of did the climb; this ports it.

    - THE ROLL. 6E1 p.68: most people climb ordinary things like ladders with
      no Skill; a Climbing roll lets a man climb hard surfaces. So a difficult
      face (``climb_difficulty > 0``) is a Climbing roll at minus its
      difficulty; an ordinary face needs no roll at the ordinary rate.
      CORRECTED from the driver, which made a man who HAD the Skill roll for
      a ladder the man without it walked up.
    - HURRYING. +2m a Phase for each -3 he takes on the Climbing roll (6E1 p.68), so
      ``climb_fast`` is always a roll, at -3 more (enumeration offers it
      only to a man with the Skill).
    - SUCCESS: he moves to the point the offer named (`movement_reach`
      already passed it), and is on his feet doing it -- a man on a wall is
      not lying on the ground (the driver's rule, kept).
    - FAILURE: no progress. Missing by `CLIMB_SPECTACULAR_MISS` or more
      while he is off the ground, he falls (`impact.fall`) and lands prone.
      A man who never left the ground has nothing to fall from.

    - ON THE WALL: until he tops out, falls or is moved off it, he fights
      at the face's penalties (6E2 p.46-47; `climbing_state`).
    """
    from kirby_combat.climbing import CLIMB_FAST_PENALTY
    from kirby_combat.impact import fall, skill_roll
    from kirby_combat.placement import move_toward
    from kirby_combat.standing import is_prone, _on_his_feet
    from kirby_combat.statuses import FELL
    from kirby_world.occupancy import position_of
    from kirby_world.scene import Position

    # `climb_wall_id` is the offer's own field; the action_id is the
    # fallback for a hand-built action. Split only when there IS a
    # separator -- `"climb".split(":", 1)[-1]` returns "climb", so an
    # unqualified id would name the KIND as the wall and climb it.
    wall_id = action.climb_wall_id
    if not wall_id and ":" in action.action_id:
        wall_id = action.action_id.split(":", 1)[1]
    scene = session.scene
    if not wall_id or scene is None or action.reposition_dest is None:
        raise UnresolvableAction(action.kind, action.action_id)
    wall = next((w for w in scene.walls if str(w.id) == str(wall_id)), None)
    start = position_of(scene, actor.id)
    if wall is None or start is None:
        raise UnresolvableAction(action.kind, action.action_id)

    difficulty = int(wall.climb_difficulty or 0)
    modifier = -difficulty + (CLIMB_FAST_PENALTY if fast else 0)
    save = None
    if difficulty > 0 or fast:
        save = skill_roll(session, actor.id, "CLIMBING", modifier=modifier,
                          roller=roller)
        if save is None:
            # Enumeration offers a roll-requiring climb only to a man with
            # the Skill; reaching here without it is a hand-built offer.
            raise UnresolvableAction(action.kind, action.action_id)
    payload = {
        "kind": action.kind, "wall_id": str(wall_id), "hurried": fast,
        "difficulty": difficulty, "climbing_roll": save,
        "climbed": False, FELL: [],
    }

    if save is None or save["made"]:
        x, y, z = action.reposition_dest
        dest = Position(x, y, z, facing=start.facing)
        import math as _math

        distance = _math.dist((start.x, start.y, start.z), (x, y, z))
        new_session, outcome = move_toward(
            session, actor.id, dest, mode="climbing", distance_m=distance,
            template=template, roller=roller
        )
        if outcome is None:
            raise UnresolvableAction(action.kind, action.action_id)
        if is_prone(new_session, actor.id):
            new_session = _on_his_feet(new_session, actor.id)
        top_z = min(wall.segment[0].z, wall.segment[1].z) + wall.height_m
        topped_out = outcome.landing.z >= top_z - 1e-6
        payload.update({
            "climbed": bool(outcome.reachable),
            "landing": [outcome.landing.x, outcome.landing.y, outcome.landing.z],
            "topped_out": topped_out,
            # 6E2 p.47: a Climbing roll removes these penalties, apart from any
            # roll to keep climbing. RULING in `climbing_state`: made with each
            # climb by a man with the Skill, at the face's difficulty.
            "penalties_roll": (None if topped_out else skill_roll(
                new_session, actor.id, "CLIMBING", modifier=-difficulty,
                roller=roller)),
        })
        out = _recorded(new_session, actor, action, outcome, payload)
        return replace(out, events=_events_since(session, out.session))

    base_z = min(wall.segment[0].z, wall.segment[1].z)
    missed_by = -int(save["made_by"])
    if missed_by < CLIMB_SPECTACULAR_MISS or start.z <= base_z + 1e-6:
        return _recorded(session, actor, action, save, payload)

    new_session, landed = fall(session, actor.id, start, roller=roller,
                               template=template, caused_by=actor.id)
    payload.update({"fall": landed, FELL: [actor.id],
                    # The fall's damage is checked against CON like any
                    # other (6E2 p.104); the row names him so the Stun fold
                    # can read it.
                    "target_id": actor.id,
                    "status_changes": ["Stunned"] if landed.get("stunned") else []})
    out = _recorded(new_session, actor, action, landed, payload)
    return replace(out, events=_events_since(session, out.session))


@resolves("stand_up")
def _resolve_stand_up(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Get up off the ground (6E2 p.49). See `kirby_combat.standing`."""
    from kirby_combat.standing import stand_up

    new_session, payload = stand_up(session, actor.id)
    out = _recorded(new_session, actor, action, payload, payload)
    return replace(out, events=_events_since(session, out.session))


@resolves("climb")
def _resolve_climb(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Climb at the ordinary rate."""
    return _climb(session, actor, action, fast=False, roller=roller,
                  template=template)


@resolves("climb_fast")
def _resolve_climb_fast(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Climb faster, for a worse roll."""
    return _climb(session, actor, action, fast=True, roller=roller,
                  template=template)


#: The interaction skills 6E1 p.57 makes Skill-vs-Skill contests. Kept as a
#: set rather than four near-identical resolvers, because the RULE is the
#: same for all of them and only the Skill named changes.
INTERACTION_SKILLS = ("charm", "persuasion", "conversation", "trading")


@resolves(*INTERACTION_SKILLS)
def _resolve_interaction(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """An interaction skill used in combat --- Charm, Persuasion,
    Conversation, Trading.

    THE FOURTH RULE WITH NO ENGINE HOME. Sub-project B named four: trip,
    disarm, spread and interaction. The first three were wired earlier;
    this is the last, and it was invisible to the count because
    enumeration builds these four offers from a loop variable rather than
    a literal.

    A Skill Roll (6E1 p.56: 9 + CHAR/5) against the target's EGO-based
    resistance. The margin is what matters --- how much you talked them
    round --- so the payload carries it rather than a bare success flag.
    """
    target = session.combatants[action.target_id]
    stats, target_stats = actor.combat_stats(), target.combat_stats()

    #: Interaction Skills are PRE-based (6E1 p.62).
    skill_target = 9 + int(stats.pre) // 5
    #: The target resists with EGO, the characteristic that says how hard
    #: they are to talk into anything.
    resist = 9 + int(target_stats.ego) // 5
    roll = sum(roller.roll_dice(3, 6))
    margin = skill_target - roll

    return _recorded(session, actor, action, margin, {
        "kind": action.kind,
        "target_id": target.id,
        "skill_target": skill_target,
        "resistance": resist,
        "roll": roll,
        "margin": margin,
        "succeeded": roll <= skill_target and margin >= (resist - skill_target),
    })


@resolves("move_to_cover")
def _resolve_move_to_cover(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Move to the covered spot the OFFER identified.

    Enumeration already computed where that is and what cover it gives ---
    against the actual threats, not from the feature's own cover_level ---
    and put the point on `reposition_dest`. Re-deriving it here would mean
    the menu advertised one spot and the engine went to another, which is
    the same disagreement the one-target Multiple Attack's count had.
    """
    from kirby_combat.placement import move_toward
    from kirby_world.scene import Position

    if action.reposition_dest is None:
        raise UnresolvableAction(action.kind, action.action_id)

    x, y, z = action.reposition_dest
    mode = action.mode or "running"
    new_session, outcome = move_toward(
        session, actor.id, Position(x, y, z),
        mode=mode, distance_m=_half_move(actor, mode), template=template, roller=roller
    )
    if outcome is None:
        raise UnresolvableAction(action.kind, action.action_id)

    wall_id = action.action_id.split(":", 1)[1] if ":" in action.action_id else ""
    out = _recorded(new_session, actor, action, outcome, {
        "kind": action.kind,
        "wall_id": wall_id,
        "reached": outcome.reachable,
        "landing": [outcome.landing.x, outcome.landing.y, outcome.landing.z],
    })
    return replace(out, events=_events_since(session, out.session))


@resolves("disengage")
def _resolve_disengage(
    session: "CombatSession", actor, action: LegalAction, *,
    template: "CombatTemplate", roller,
) -> ResolvedAction:
    """Break off and get clear --- the third way to stop fighting.

    The other two were unconscious and dying. A fighter who runs is not
    hurt at all, and until this existed the loop had no way to represent
    one: it would keep enumerating Phases for a man who, in the fight
    being modelled, had already gone.

    The destination came from the offer (directly away from the enemies'
    centroid, a full combat move), for the same reason `move_to_cover`
    takes its spot from the offer --- so the menu and the engine cannot
    disagree about where the actor went.

    `left_field` is recorded as an ABSOLUTE fact about the resulting
    position, not as a flag toggled by this action, which is the house
    contract for anything a later reader has to fold forward.
    """
    from kirby_combat.placement import move_toward
    from kirby_world.scene import Position

    if action.reposition_dest is None:
        raise UnresolvableAction(action.kind, action.action_id)

    x, y, z = action.reposition_dest
    mode = action.mode or "running"
    new_session, outcome = move_toward(
        session, actor.id, Position(x, y, z),
        mode=mode, distance_m=_full_move(actor, mode), template=template, roller=roller
    )
    if outcome is None:
        raise UnresolvableAction(action.kind, action.action_id)

    out = _recorded(new_session, actor, action, outcome, {
        "kind": action.kind,
        "reached": outcome.reachable,
        "landing": [outcome.landing.x, outcome.landing.y, outcome.landing.z],
        "left_field": _off_the_field(new_session, actor.id),
    })
    return replace(out, events=_events_since(session, out.session))


def _off_the_field(session: "CombatSession", combatant_id: str) -> bool:
    """Is this combatant outside the scene's bounds?

    `SceneBounds` already says where the fight IS --- "Combatants must
    stay within", per its own docstring. Someone beyond it has left, and
    that is a reading of the position rather than a new piece of state to
    keep in sync.
    """
    scene = getattr(session, "scene", None)
    if scene is None:
        return False
    bounds = getattr(scene, "bounds", None)
    pos = (getattr(scene, "combatant_positions", None) or {}).get(combatant_id)
    if bounds is None or pos is None:
        return False
    return not (
        bounds.min_x <= pos.x <= bounds.max_x
        and bounds.min_y <= pos.y <= bounds.max_y
    )
