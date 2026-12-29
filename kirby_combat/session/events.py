"""CombatEvent union — every state change in a session."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, ClassVar, Literal, get_args

# RUNTIME import: `RulingsStated.rulings` is walked by the schema and
# rehydrated by `from_dict`, both of which resolve the annotation by name.
# `rulings` imports nothing from the session at module level, so no cycle.
from kirby_combat.rulings import Ruling
from kirby_combat.grips import Grip
from kirby_world.scene import Position
from kirby_combat.ammunition import Carried, Clip, ClipOnGround, InGun, PlacedClip, WeaponCalibre
from kirby_combat.weapon_groups import WeaponGroup
from kirby_combat.armor_coverage import ArmorCoverage

if TYPE_CHECKING:
    from kirby_combat.session.timeline import ActionIntent


# ---------------------------------------------------------------------------
# Author
# ---------------------------------------------------------------------------

AuthorType = Literal["combatant", "gm", "engine"]


@dataclass(frozen=True)
class EventAuthor:
    """Who caused this event."""
    type: AuthorType
    id: str


def make_author_combatant(combatant_id: str) -> EventAuthor:
    return EventAuthor(type="combatant", id=combatant_id)


def make_author_gm(user_id: str) -> EventAuthor:
    return EventAuthor(type="gm", id=user_id)


def make_author_engine() -> EventAuthor:
    return EventAuthor(type="engine", id="engine")


# ---------------------------------------------------------------------------
# Base event shape
# ---------------------------------------------------------------------------

@dataclass
class BaseEvent:
    #: This kind's wire format (`kirby_combat.session.event_formats`). Raise
    #: it, with an upgrade step, whenever the kind's shape changes; `to_dict`
    #: stamps it on every row as ``__format__``.
    FORMAT: ClassVar[int] = 1

    id: str
    session_id: str
    sequence: int
    timestamp: datetime
    author: EventAuthor


# ---------------------------------------------------------------------------
# Concrete event types (discriminated by class; each has a `kind` Literal)
# ---------------------------------------------------------------------------

@dataclass
class SessionStarted(BaseEvent):
    kind: Literal["SessionStarted"] = field(default="SessionStarted", init=False)
    scene_id: str = ""
    combatant_ids: list[str] = field(default_factory=list)


@dataclass
class SegmentAdvanced(BaseEvent):
    kind: Literal["SegmentAdvanced"] = field(default="SegmentAdvanced", init=False)
    from_segment: int = 0
    to_segment: int = 0
    to_turn: int = 0


@dataclass
class ActingOrderResolved(BaseEvent):
    """Who acts, in what order, in one Segment of one fight.

    THE LOOP'S OWN DECISION, WHICH NEVER REACHED THE RECORD. The order is
    resolved once per Segment --- 6E2 p.16-19: the characters who have a
    Phase this Segment act in DEX order, ties broken by the campaign's tie
    rule --- and until this event existed it was written straight onto
    ``Timeline.acting_order`` and nowhere else. A consumer that persists
    only the log (which is what "the log is the record" has to mean) could
    replay every point of damage and still not know whose Phase it was, so
    a fight rebuilt by replay carried an empty order and nobody to act.

    ``order`` is the resolved sequence of combatant ids, first to last.
    The per-slot values a resolved ``ActingSlot`` also carries --- DEX at
    the Phase, the tie-break ladder, the Lightning Reflexes grants --- are
    DERIVED from the combatants and the Segment, so ``apply_event``
    rebuilds them rather than recording them twice. This event carries the
    decision, not the arithmetic behind it.

    ``intents`` IS part of the decision, not derived from anything. A
    declared ``ActionIntent`` changes what the order MEANS as well as how
    it sorted: a man who elected Lightning Reflexes for one named Action
    may not then do something else in that Phase (6E1 p.114(c)), and
    ``apply_event`` enforces exactly that off ``ActingSlot.intent``. Left
    out of this event, a replayed fight would ACCEPT a declaration the
    live fight refuses --- the rule enforced at one door and not the
    other. Keyed by combatant id; a combatant who declared nothing is
    simply absent.
    """

    kind: Literal["ActingOrderResolved"] = field(
        default="ActingOrderResolved", init=False)
    order: list[str] = field(default_factory=list)
    segment: int = 0
    turn: int = 0
    intents: dict[str, "ActionIntent"] = field(default_factory=dict)


@dataclass
class PhaseSpent(BaseEvent):
    """One combatant's slot in this Segment's order, used up.

    The other half of the same gap: an order that replay can restore still
    hands the same combatant every Phase forever if the SPEND is not in
    the log too. Emitted wherever the loop consumes a slot --- including
    the Phases nobody would call an action: a man held by a Presence
    Attack, a man with no legal action, and a chosen kind the registry
    cannot yet resolve each spend a Phase just as surely as a punch does.

    ``reason`` says WHICH of those it was. Two of them are not decisions
    the loop made at all but consequences of the man's condition --- he is
    down (6E2 p.106-107), or he has left the field --- and a consumer that
    folds no stats at all must still land on the same next actor as the
    fight that ran. That is only possible if the skip is in the log
    saying why.
    """

    kind: Literal["PhaseSpent"] = field(default="PhaseSpent", init=False)
    combatant_id: str = ""
    segment: int = 0
    turn: int = 0
    #: "acted" (he used it), "down" (unconscious or worse, 6E2 p.106-107),
    #: "left" (out of the scene's bounds, so no longer in the fight),
    #: "aborted" (he already spent it on an Abort, 6E2 p.22), "stunned"
    #: (he spent it recovering from being Stunned, 6E2 p.105) or "entranced"
    #: (lost in an EGO+30 Mental Illusion, 6E1 p.249), or "surrendered" (his
    #: nerve broke and he could not run, `kirby_combat.nerve`), or "stands"
    #: (a neutral body, a horse, taking no part until it spooks).
    reason: str = "acted"


@dataclass
class ActionDeclared(BaseEvent):
    kind: Literal["ActionDeclared"] = field(default="ActionDeclared", init=False)
    combatant_id: str = ""
    action_type: str = ""
    targets: list[str] = field(default_factory=list)
    parameters: dict[str, Any] = field(default_factory=dict)


@dataclass
class ActionResolved(BaseEvent):
    kind: Literal["ActionResolved"] = field(default="ActionResolved", init=False)
    declaration_event_id: str = ""
    result_payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class VitalsChanged(BaseEvent):
    """STUN, BODY or END moving on one combatant --- the whole of it.

    THE CHANGE WAS NEVER IN THE RECORD. Every resolver in this engine
    changed a combatant BESIDE the event that described what happened:
    `actions/recording.py` folded an attack's damage onto
    `session.combatants` and then logged an `ActionResolved` whose
    `result_payload` was a free-form dict; the END an attack, a move or a
    Push cost was taken off the fighter and logged nowhere at all. A
    consumer that persists the rows and rebuilds the fight by replaying
    them --- which is what "the log is the record" has to mean ---
    therefore rebuilt a fight in which nobody had ever been hit.
    Measured: two Phases in, a fighter stood at 27 STUN in the fight that
    ran and 50 in the fight replayed from its log.

    So the change itself is an event, and `apply_event` is the only thing
    that writes a vital. The deltas are SIGNED and they are DELTAS, not
    resulting values: `stun=-14` is fourteen STUN taken off him,
    `end=-5` is a Push paid for (6E2 p.133). That is the opposite
    discipline from `AdjustmentFaded.remaining_delta` and
    `PresenceFaded.segments_remaining`, which carry absolutes, and
    deliberately so --- those fold a running effect forward and this
    records a transaction. `apply_vitals_delta` clamps nothing in either
    direction, which is what keeps how far below zero a man fell
    readable (6E2 p.106-107), so a caller that owes a bounded amount bounds
    it before emitting and the number in the log is the number that
    happened.

    `reason` is for the reader, not the fold: "damage", "end_spent",
    "collapse". The rules-bearing losses have their own typed events and
    keep them --- `RecoveryTaken` (6E2 p.129) and
    `BleedingSuffered` (6E2 p.107/p.113) both already carried their
    numbers in typed fields and both now fold through the same one door.
    """

    kind: Literal["VitalsChanged"] = field(default="VitalsChanged", init=False)
    combatant_id: str = ""
    stun: int = 0
    body: int = 0
    end: int = 0
    reason: str = ""
    #: WHO DID IT: the combatant whose act caused the change, or None when
    #: nobody did (a hazard, a fading adjustment). His own id for a cost he
    #: paid himself (END, a Side Effect, recoil). The row said what happened
    #: to a man and never by whom, so "who knocked Tessaly out" was answered
    #: by lining rows up by sequence number.
    caused_by: str | None = None


@dataclass
class RecoveryTaken(BaseEvent):
    kind: Literal["RecoveryTaken"] = field(default="RecoveryTaken", init=False)
    combatant_id: str = ""
    stun_recovered: int = 0
    end_recovered: int = 0


@dataclass
class BleedingSuffered(BaseEvent):
    """BODY (and, under the optional rules, STUN) lost between Phases.

    6E2 p.107's bleeding to death is 1 BODY at the end of each Turn for
    anyone at or below 0 BODY; p.113's optional Bleeding rules take STUN
    per Turn from any wound, and a further BODY on a six. Both are losses
    nobody chose and no attack caused, so neither has an ActionResolved
    to hang off --- and a man who quietly got worse between Segments,
    with nothing in the log, is indistinguishable from a bookkeeping
    error to a reader and invisible to a replay.
    """

    kind: Literal["BleedingSuffered"] = field(
        default="BleedingSuffered", init=False)
    combatant_id: str = ""
    body_lost: int = 0
    stun_lost: int = 0
    #: "bleed_out" (p.107) or "wound" (p.113) --- two different rules that
    #: both take BODY, and a reader must be able to tell which fired.
    rule: str = ""
    dice: tuple[int, ...] = ()


@dataclass
class MovementResolved(BaseEvent):
    """Where a man went — and, since 0.18.5, WHAT APPLIES IT.

    `apply_event` folds this onto `session.scene.combatant_positions`,
    which makes it the one writer of where anybody stands. It used to be
    log-only, and `scene/placement.py::commit_move` wrote the landing
    onto the Scene beside it: a session rebuilt from its rows put every
    fighter at his starting placement for ever. Measured on a recorded
    fight — all fourteen checkpoints had Wyatt at (3.1, 3.7) although he
    moved at sequence 7.

    `from_pos` and `to_pos` carry `x`, `y`, `z` AND `facing` — radians,
    0 = east, the same four numbers `scene.Position` holds. Facing was
    dropped from the wire until 0.18.5, so a replay could put a man on
    the right spot pointing the wrong way, which a board draws.

    `to_pos is None` is not a missing value: it means this row records a
    movement that CHOSE NO DESTINATION (the deleted `MovementAction.resolve`
    wrote these until 0.26.0; old logs still hold them), so the fold moves
    nobody.
    """
    kind: Literal["MovementResolved"] = field(default="MovementResolved", init=False)
    combatant_id: str = ""
    from_pos: dict[str, float] | None = None
    to_pos: dict[str, float] | None = None
    velocity_mps: float = 0.0
    move_type: str = ""


@dataclass
class StatusEffectsChanged(BaseEvent):
    """THE ONE DOOR a condition goes through to reach the log.

    Conditions are not scalar — a combatant can be Entangled AND Flashed
    in two sense groups AND Knocked Out at once, and each id toggles
    independently (this is how Foundry's per-effect toggle API works).
    This event carries exactly that: the ids added and the ids removed at
    this change point.

    THE SECOND DOOR IS GONE (0.18.5). `StatusChanged` — a scalar
    `from_status`/`to_status` pair — stood beside this one with no
    producer anywhere in the engine and exactly one consumer, Prone's
    clear edge in `kirby_combat.statuses._is_prone`. Two shapes for one
    fact, one of them unreachable, is the shape this engine has paid for
    repeatedly; the clear edge now reads THIS event (`PRONE` in
    `removed`) and the scalar event is deleted. A combatant getting to
    his feet is still a consumer's explicit act, which is the whole
    reason that edge exists.

    `apply_event` folds it onto `CombatSession.statuses`, and
    `session/state_view.py` reads that folded set rather than deriving a
    second one. The RULE for what a condition is stays in
    `kirby_combat.statuses.statuses_for`, which is what
    `status_emission.record_status_changes` — the one emitter — diffs to
    decide that a row is owed.
    """
    kind: Literal["StatusEffectsChanged"] = field(default="StatusEffectsChanged", init=False)
    combatant_id: str = ""
    added: frozenset[str] = field(default_factory=frozenset)
    removed: frozenset[str] = field(default_factory=frozenset)


@dataclass
class AbortDeclared(BaseEvent):
    kind: Literal["AbortDeclared"] = field(default="AbortDeclared", init=False)
    combatant_id: str = ""
    to_action: str = ""
    #: The Phase he gave up (6E2 p.22, "HOW TO ABORT AN ACTION"). He can
    #: neither abort again nor act until it has passed, and when it comes
    #: round he does nothing in it.
    aborted_turn: int = 0
    aborted_segment: int = 0
    #: His next Phase after that one: what he aborted to (the Dodge's DCV)
    #: lasts until he takes it. Fixed HERE, at declaration, rather than
    #: re-derived from SPD when the clock moves, so a replayed log expires
    #: the abort at the same moments as the fight that ran even if his SPD
    #: was Drained in between.
    bonus_until_turn: int = 0
    bonus_until_segment: int = 0


@dataclass
class DivedForCover(BaseEvent):
    """A Dive for Cover, made at the attack's announcement (6E2 p.85).

    He Aborted to it (`AbortDeclared` with ``to_action="dive_for_cover"``,
    recorded beside this). ``roll`` is the 3d6 DEX Roll and ``target`` the
    number it had to make, after -1 per 2m of the dive. On a success
    ``destination`` is where he lands (the `MovementResolved` that follows
    moves him there) and he is prone. On a failure ``destination`` is None:
    he is "in the air" where he started until his next Phase, when he lands
    prone (`statuses._is_in_the_air`).

    ``origin`` is where he dived from: the spot an area aimed at him was
    aimed at, which it does not leave when he does
    (`area_attack._announced_spot`). ``x``, ``y``, ``z`` as on
    `MovementResolved`.
    """
    kind: Literal["DivedForCover"] = field(default="DivedForCover", init=False)
    combatant_id: str = ""
    against_id: str = ""
    success: bool = False
    roll: int = 0
    target: int = 0
    destination: dict[str, float] | None = None
    origin: dict[str, float] | None = None


@dataclass
class BlockPriorityGained(BaseEvent):
    """A successful Block earning its blocker the right to act first.

    6E2 p.58, "ACTING FIRST": a man who Blocks an attack successfully goes
    before that attacker in the next Phase both of them act in, whether or
    not the attacker attacks him again (paraphrased).

    NOT IN THE RECORD UNTIL NOW, and the only piece of fight state that
    was not. It was carried on `Encounter.acts_first` --- a field --- and
    a consumer that persists the rows and rebuilds the Encounter from the
    session's own timeline between steps held an empty mapping: the
    blocker won his Block in the live fight and lost his priority in the
    replayed one, so the two fights resolved the next shared Segment in
    different orders with nothing saying why.

    THE SPEND NEEDS NO EVENT OF ITS OWN. The rule spends the priority in
    the next Segment where both men have a Phase, which is exactly what
    `ActingOrderResolved` already records --- `apply_event` drops the
    entry when it applies an order containing both ids. A second event
    would be a second statement of one rule.
    """

    kind: Literal["BlockPriorityGained"] = field(
        default="BlockPriorityGained", init=False)
    blocker_id: str = ""
    attacker_id: str = ""


@dataclass
class HeldActionDeclared(BaseEvent):
    kind: Literal["HeldActionDeclared"] = field(default="HeldActionDeclared", init=False)
    combatant_id: str = ""
    trigger_condition: str = ""
    for_action: str | None = None


@dataclass
class HeldActionReleased(BaseEvent):
    kind: Literal["HeldActionReleased"] = field(default="HeldActionReleased", init=False)
    held_event_id: str = ""
    trigger_observed: str = ""


@dataclass
class AdjustmentApplied(BaseEvent):
    """An Aid, a Drain (6E1 p.167, p.195) landing on one stat of one target.

    ``delta`` is CHARACTER POINTS, signed: + for an Aid, - for a Drain. 6E1
    p.135 applies an Adjustment on a Characteristic's or Power's Active Points,
    and the 5-points-per-Turn fade (6E1 p.139) comes off those, so
    that is the unit the fold walks. ``stat`` is the characteristic's xmlid
    ("DEX") or ``"POWER:<source id>"`` for one attack power's dice.

    ``cost_per_point`` is what one point of ``stat`` cost on the TARGET's
    build when this landed (DEX 2, SPD 10, STUN 0.5; a power's Active Points
    per 1d6), so the log alone turns points into a characteristic and a
    replay needs no build to price it. 0 only on rows written before it was
    recorded, which `adjustments.live_adjustments` keeps and does not apply.
    """
    kind: Literal["AdjustmentApplied"] = field(default="AdjustmentApplied", init=False)
    target_id: str = ""
    stat: str = ""
    delta: int = 0
    fade_rate_per_turn: int = 5
    source_event_id: str = ""
    cost_per_point: float = 0.0
    #: How many Turns between fades: 1 is 6E1 p.139's "5 Character Points
    #: per Turn"; Delayed Return Rate (6E1 p.142) moves it down the Time
    #: Chart, e.g. 5 per Minute = every 5 Turns (`actions/adjust.py`). 1 on
    #: rows written before it was recorded, which faded every Turn.
    fade_interval_turns: int = 1


@dataclass
class AdjustmentFaded(BaseEvent):
    """What is LEFT of one Adjustment after it fades (or is Healed away).

    ``adjustment_id`` names the `AdjustmentApplied` it belongs to: two Drains
    on one stat fade separately (6E1 p.137). Empty only on rows written
    before instances were tracked, which set the whole stat's total
    (`session.effects.adjustment_instances`).
    """
    kind: Literal["AdjustmentFaded"] = field(default="AdjustmentFaded", init=False)
    target_id: str = ""
    stat: str = ""
    remaining_delta: int = 0
    adjustment_id: str = ""


@dataclass
class EntangleApplied(BaseEvent):
    kind: Literal["EntangleApplied"] = field(default="EntangleApplied", init=False)
    target_id: str = ""
    entangle_body: int = 0
    entangle_pd: int = 0
    entangle_ed: int = 0
    #: Levels of "Cannot Be Escaped With Teleportation" (+1/4 each) on the
    #: source Entangle (6E1 p218). 0 = teleport escape works normally.
    no_teleport_levels: int = 0
    #: A Mental Paralysis (6E1 p.217): escaped with EGO not STR, defended by
    #: ``entangle_md`` instead of PD/ED, and a separate Entangle from any
    #: physical one (physical Entangles and Mental Paralysis do not add to each
    #: other). The False default exists only so a log written before 0.22 still
    #: reads; every emitter states it (`Entangle.apply` /
    #: `Entangle.apply_mental_paralysis`).
    mental_paralysis: bool = False
    #: The Mental Paralysis's Resistant Mental Defense (6E1 p.217); 0 for a
    #: physical Entangle, whose defenses are ``entangle_pd``/``entangle_ed``.
    entangle_md: int = 0
    #: Takes No Damage From Attacks (6E1 p.219), an `entangle.Transparency`
    #: value: ``"none"``, ``"limited"`` / ``"all"`` (transparent to some or
    #: all outside attacks) or ``"str_only"`` (+1: nobody outside can affect
    #: it, and the victim breaks out with STR or EGO alone). The ``"none"``
    #: default exists only so a log written before it still reads; every
    #: emitter states it.
    transparency: str = "none"
    #: Entangle And Character Both Take Damage (6E1 p.218).
    both_take_damage: bool = False


@dataclass
class EntangleEscape(BaseEvent):
    kind: Literal["EntangleEscape"] = field(default="EntangleEscape", init=False)
    target_id: str = ""
    method: str = ""                      # "casual_str" | "full_str" | "full_ego" | "teleport" | "attack"
    damage_to_entangle_body: int = 0
    escaped: bool = False
    #: Which Entangle he is escaping: a Mental Paralysis (6E1 p.217) or the
    #: physical one. Default as on `EntangleApplied`, for older logs only.
    mental_paralysis: bool = False


@dataclass
class FlashApplied(BaseEvent):
    kind: Literal["FlashApplied"] = field(default="FlashApplied", init=False)
    target_id: str = ""
    sense_group: str = ""
    segments: int = 0


@dataclass
class FlashRecovered(BaseEvent):
    kind: Literal["FlashRecovered"] = field(default="FlashRecovered", init=False)
    target_id: str = ""
    sense_group: str = ""
    segments_remaining: int = 0


@dataclass
class IdentityChanged(BaseEvent):
    """He changed identity (6E1 p.386-387; see ``kirby_combat/identity.py``).

    ``in_hero_id`` is the identity he is in AFTER the change --- absolute,
    not a toggle, for the same reason ``FlashRecovered`` carries the
    remaining value: a replay that missed one row would otherwise come out
    in the wrong costume for the rest of the fight. ``zero_phase`` records
    whether it took No Time (Instant Change, 6E1 p.270) or the Full Phase
    p.387 requires.
    """
    kind: Literal["IdentityChanged"] = field(default="IdentityChanged", init=False)
    combatant_id: str = ""
    in_hero_id: bool = True
    zero_phase: bool = False


@dataclass
class PresenceApplied(BaseEvent):
    """A Presence Attack tier landing on a target (6E2 p.137).

    ``segments`` is the tier's full duration at the moment it lands. The
    fold in ``session/effects.py`` reads it forward; nothing inverts it.
    """
    kind: Literal["PresenceApplied"] = field(default="PresenceApplied", init=False)
    target_id: str = ""
    attacker_id: str = ""
    tier: str = ""
    segments: int = 0


@dataclass
class PresenceActionLost(BaseEvent):
    """The one Full Phase a Presence Attack costs its target (6E2 p.137).

    ITS OWN CLOCK, because the tier has two. At PRE+20 the book says
    does not act for one Full Phase and is at half DCV; about 5 Minutes:
    the DCV penalty runs the tier's duration and the LOST ACTION is a
    single Phase. Folding them together would delete a combatant from the
    whole fight on one good shout -- `awed` is five minutes and
    `overwhelmed` an hour -- which is not the rule.

    Recorded rather than counted in the timeline so it survives replay,
    like every other effect here.
    """
    kind: Literal["PresenceActionLost"] = field(
        default="PresenceActionLost", init=False)
    target_id: str = ""


@dataclass
class PresenceFaded(BaseEvent):
    """Time passing on a Presence effect.

    ``segments_remaining`` is the RESULTING value, absolute — never a delta
    to subtract. That is what lets ``presence_state`` fold forward and is the
    same contract ``FlashRecovered.segments_remaining`` and
    ``AdjustmentFaded.remaining_delta`` already hold to. A delta here would
    have to be inverted to read state backwards, and this project has already
    proved inversion cannot be made correct (END clamps at 0 on spend).
    """
    kind: Literal["PresenceFaded"] = field(default="PresenceFaded", init=False)
    target_id: str = ""
    segments_remaining: int = 0


@dataclass
class BreakoutRolled(BaseEvent):
    """A target's Breakout Roll against a continuing-effect Mental Power.

    6E1 p.149: from his next Phase after a continuing-effect Mental Power lands
    he may try to break free, subconsciously and at no time cost. p.150 prices
    it: EGO Roll, -1 per 5 points the effect beat its minimum, and later
    attempts at +1 after a Turn, +2 after a Minute and so on up the Time Chart.

    ``effect_id`` is the id of the ``ActionResolved`` that established the
    effect --- Mind Control or a Mind Scan lock --- which is where the
    effect itself is recorded (see `kirby_combat/mental/continuing.py`).
    ``turn``/``segment`` is when the roll was made: the Time Chart counts
    from the FIRST attempt, so the fold needs the clock of each one.
    """
    kind: Literal["BreakoutRolled"] = field(default="BreakoutRolled", init=False)
    target_id: str = ""
    effect_id: str = ""
    roll: int = 0
    target_number: int = 0
    bonus: int = 0
    broke_free: bool = False
    turn: int = 0
    segment: int = 0


@dataclass
class PhaseTimeUsed(BaseEvent):
    """Part of a Phase used by an Action that did NOT end it.

    6E2 p.18 sorts every Action by the time it takes: a Full Phase Action
    takes the Phase; a Half Phase Action takes half of it, a Phase holds two
    Half Phase Actions; an Attack Action is a Half Phase Action that ENDS the
    Phase; a Zero Phase Action and an Action that takes no time leave it as it
    was. The loop spends a Phase with `PhaseSpent`; this is the other half of
    the record --- the Actions after which the same Phase came back to him ---
    so a fight replayed from its log offers the second half exactly what the
    fight that ran offered it.

    ``time`` is an `action_time.ActionTime` value: ``"half"``, ``"zero"``
    or ``"no_time"``. ``action_kind`` / ``action_id`` name the offer taken.
    Written by `loop/run.py`; folded by `kirby_combat/action_time.py`.
    """
    kind: Literal["PhaseTimeUsed"] = field(default="PhaseTimeUsed", init=False)
    combatant_id: str = ""
    action_kind: str = ""
    action_id: str = ""
    time: str = ""
    turn: int = 0
    segment: int = 0


@dataclass
class ConcentrationBegan(BaseEvent):
    """A man used a power bought with the Concentration Limitation.

    6E1 p.372-373: he is at ½ DCV or 0 DCV (the Limitation's value) through the
    Phase he turns the power on and on until his next Phase; he may move no
    more than 2m a Phase and may not Dodge or take any other Action; and any
    STUN or BODY from an Attack Power breaks it. ``dcv`` is a
    `concentration.ConcentrationDCV` value (``"half"`` / ``"zero"``);
    ``oblivious`` is HD's OBLIVIOUS Adder ("totally unaware of nearby events").
    Folded by `kirby_combat/concentration.py`.
    """
    kind: Literal["ConcentrationBegan"] = field(default="ConcentrationBegan", init=False)
    combatant_id: str = ""
    power_id: str = ""
    dcv: str = ""
    oblivious: bool = False
    turn: int = 0
    segment: int = 0


@dataclass
class ForcedOffTheBoard(BaseEvent):
    """A man forced past the edge of the map, and how he is coming back.

    PETER'S RULING (2026-10-29): the edge of the map is not the edge of the
    world. Knockback, a Throw or a shove that carries a man past it leaves
    him off the board, where nobody can target him, and his Phases are
    spent bringing him back at COMBAT speed to ``exit_point``, where he
    crossed. ``mode`` is the movement that gets him back in the fewest
    Phases (`off_board.way_back`); ``phases`` counts the Half Phase it
    takes to get up first (6E2 p.114). ``returns_turn`` / ``returns_segment``
    is the Segment of the Phase he is due back in, by his SPD.

    A projection, written once, when he goes off: each Phase is worked out
    again when it comes (`off_board.come_back`), so a Stun or a lost
    Phase delays him and this row does not change. ``cause`` is the
    forced move's ``move_type``. Folded by `kirby_combat/off_board.py`.
    """
    kind: Literal["ForcedOffTheBoard"] = field(default="ForcedOffTheBoard", init=False)
    combatant_id: str = ""
    cause: str = ""
    exit_point: dict[str, float] = field(default_factory=dict)
    distance_m: float = 0.0
    mode: str = ""
    metres_per_phase: float = 0.0
    phases: int = 0
    returns_turn: int = 0
    returns_segment: int = 0


@dataclass
class MinorFoeKilled(BaseEvent):
    """A minor NPC dead by one of 6E2 p.119-120's rules (`mooks.py`).

    ``rule`` is ``zero_body`` (a minor foe at 0 BODY drops dead), ``stunned``
    (whenever a Normal or Killing Damage attack would Stun a minor NPC, he is
    dead instead) or ``hits`` (his `minor_hits` successful Attack Rolls have
    landed). ``cause_event_id`` is the row that did it: the attack's
    ``ActionResolved``, or empty for 0 BODY reached any way. Folded onto
    his state (`HeroCombatState.dead_by_minor_rule`), so `is_down` and
    `statuses._is_dead` both read it.
    """
    kind: Literal["MinorFoeKilled"] = field(default="MinorFoeKilled", init=False)
    combatant_id: str = ""
    rule: str = ""
    cause_event_id: str = ""


@dataclass
class SquadLeaderNamed(BaseEvent):
    """The engine's pick of who leads a squad (`kirby_combat/squads.py`).

    Written for every squad when the fight begins (``reason`` "fight
    began") and again, in the same step, after the resolution that downs the
    leader (``reason`` "<old id> went down"). ``leader_id`` is None when no
    member is left standing, and that is written once, not every step. When
    a man of such a squad stands again (he recovered from unconsciousness),
    he is named with ``reason`` "<id> came to".
    Folded by `squads.leader_of`: the latest row for the squad and side.
    """
    kind: Literal["SquadLeaderNamed"] = field(default="SquadLeaderNamed", init=False)
    squad: str = ""
    side: str = ""
    leader_id: str | None = None
    reason: str = ""


@dataclass
class SquadOrdersGiven(BaseEvent):
    """A squad leader's orders (`kirby_combat/squads.py`): every member
    standing when they were given, each in one fire team with one task.

    ``teams`` is one plain dict per `FireTeam`: ``member_ids`` (a list),
    ``task`` (the `TeamTask` value), ``target_id``, ``radius_m`` and
    ``position`` (``{x, y, z}``, the way `ReturnedToTheBoard.at` carries a
    point), each None when the task does not use it. Written only after
    `squads.validate_orders` has passed them; a `KEEP_ORDERS` answer writes
    nothing. Folded by `squads.orders_for`: the latest row for the squad
    and side, standing until the next one, even after the leader falls.
    """
    kind: Literal["SquadOrdersGiven"] = field(default="SquadOrdersGiven", init=False)
    squad: str = ""
    side: str = ""
    leader_id: str = ""
    #: One dict per team; every value is one of these (see above), so the
    #: schema describes it rather than waving it through as free-form.
    teams: list[dict[str, str | float | list[str] | dict[str, float] | None]] = field(
        default_factory=list)


@dataclass
class ReturnedToTheBoard(BaseEvent):
    """He is back on the board, at ``at``, by ``mode``: the end of the trip
    `ForcedOffTheBoard` began (`off_board.come_back`).

    Usually the point where he crossed. When somebody stands there he comes
    back to the nearest spot inside the map that nobody does (Peter's ruling,
    2026-10-31: he can see the board from off it, so he does not blunder
    onto a man; `placement.PERSONAL_SPACE_M`), so the crossing point alone
    no longer says where he is. Log-only.
    """
    kind: Literal["ReturnedToTheBoard"] = field(default="ReturnedToTheBoard", init=False)
    combatant_id: str = ""
    at: dict[str, float] = field(default_factory=dict)
    mode: str = ""


@dataclass
class EnduranceReserveChanged(BaseEvent):
    """END into or out of one of a character's Endurance Reserves (6E1 p.205).

    ``end`` is the change, negative for a spend: a power bought to take END
    from the Reserve is paid for here, never from his own END, and
    the Reserve recovers its REC in END each Turn (``reason`` "recovery")
    at the Post-Segment 12 Recovery --- even while he is Knocked Out, because
    it stands apart from the character (6E1 p.205). Clamped before it is written, so
    the log holds the END that really moved. Folded by
    `kirby_combat/endurance.py` (`reserve_end`).
    """
    kind: Literal["EnduranceReserveChanged"] = field(
        default="EnduranceReserveChanged", init=False)
    combatant_id: str = ""
    reserve_id: str = ""
    end: int = 0
    reason: str = ""


@dataclass
class PresenceYielded(BaseEvent):
    """An impressed man stepping back behind the one who impressed him.

    6E2 p.137, at PRE: he pauses long enough that the attacker may act before
    him that Phase. Applying it moves the target's first unspent
    slot in this Segment's acting order to just after the attacker's, so a
    fight replayed from its log hands the Phases out in the same order.
    Written by `pre_attacks/in_the_phase.py`.
    """
    kind: Literal["PresenceYielded"] = field(default="PresenceYielded", init=False)
    target_id: str = ""
    attacker_id: str = ""
    turn: int = 0
    segment: int = 0


@dataclass
class TruceOffered(BaseEvent):
    """A man calls out a truce to another side (`kirby_combat.truce`).

    HERO has no truce rule. Peter's ruling, 2026-11-30: any man may call one,
    as free speech (a Zero Phase Action), and calling it puts HIM in it.
    ``to_side_id`` is the side he called it to.
    """
    kind: Literal["TruceOffered"] = field(default="TruceOffered", init=False)
    combatant_id: str = ""
    to_side_id: str = ""


@dataclass
class TruceAccepted(BaseEvent):
    """A man accepts a truce another side called (`kirby_combat.truce`).

    Each man accepts for himself (Peter, 2026-11-30): the truce holds between
    the men who are in it, and ``with_side_id`` is the side that called it.
    """
    kind: Literal["TruceAccepted"] = field(default="TruceAccepted", init=False)
    combatant_id: str = ""
    with_side_id: str = ""


@dataclass
class TruceBroken(BaseEvent):
    """A man in a truce attacked one of its partners (`kirby_combat.truce`).

    Peter's ruling, 2026-11-30: the betrayal is offered like any other
    attack, and it ends the WHOLE truce, for everyone in it.
    ``with_side_id`` is the other side of the truce he broke.
    """
    kind: Literal["TruceBroken"] = field(default="TruceBroken", init=False)
    combatant_id: str = ""
    with_side_id: str = ""


@dataclass
class TruceWithdrawn(BaseEvent):
    """A man attacked a side he had called a truce to, and nobody on it had
    accepted yet: his own offer is taken back (`kirby_combat.truce`).

    Peter's ruling, 2026-12-29: attacking cancels the truce he offered.
    ``to_side_id`` is the side he had called it to.
    """
    kind: Literal["TruceWithdrawn"] = field(default="TruceWithdrawn", init=False)
    combatant_id: str = ""
    to_side_id: str = ""


@dataclass
class NerveRolled(BaseEvent):
    """A man's PRE Roll to stand when his side is breaking (`kirby_combat.nerve`).

    Western Hero p.121: a PRE roll may decide whether someone hopelessly
    outnumbered stands or flees. ``modifiers`` is each penalty as
    ``"label:value"``; ``outcome`` is ``held``, ``fled`` (he breaks off from
    here on) or ``surrendered`` (6E2 p.137: a cowed man may give up or flee; he
    is out of the fight). Recorded so a replay lands on the same outcome.
    """
    kind: Literal["NerveRolled"] = field(default="NerveRolled", init=False)
    combatant_id: str = ""
    roll: int = 0
    needed: int = 0
    modifiers: tuple[str, ...] = ()
    outcome: str = ""


@dataclass
class RageRolled(BaseEvent):
    """A roll against an Enraged/Berserk complication (6E1 p.422-423).

    ``roll_kind`` is ``"go"`` (his chance to give in to fury, rolled every
    Phase the circumstance holds) or ``"recover"`` (his chance to calm
    down). ``succeeded`` is the roll made: a made "go" roll puts him in a
    rage, a made "recover" roll ends it. ``target_id`` is who a rage that
    begins here is locked on ("" when there is nobody to lock on).
    ``reason`` says why the roll was owed: the circumstance class for a
    "go" roll, the recovery occasion for a "recover" roll.
    Folded by `kirby_combat/rage.py::rage_state`.
    """
    kind: Literal["RageRolled"] = field(default="RageRolled", init=False)
    combatant_id: str = ""
    complication_id: str = ""
    roll_kind: str = ""
    roll: int = 0
    target_number: int = 0
    succeeded: bool = False
    berserk: bool = False
    target_id: str = ""
    reason: str = ""
    turn: int = 0
    segment: int = 0


@dataclass
class FightRead(BaseEvent):
    """His roll to read the fight, made at the top of his Phase (6E1 p.91).

    Tactics: a success means the GM hints at what the foe plans next and how to
    answer it; a failure usually means no plan comes to mind, though it may
    mean a wrong one. A man without Tactics reads it on his INT
    Roll (RULING, ported from the deleted api driver's soft trigger: Tactics
    is a bonus to reading a fight, not a gate). ``skill`` is ``"TACTICS"``
    or ``"INT"``; ``made_by`` is the margin (negative on a miss). Rolled by
    the engine so every seat reads the same roll and the log holds it
    (`kirby_combat.fight_reading`).
    """
    kind: Literal["FightRead"] = field(default="FightRead", init=False)
    combatant_id: str = ""
    skill: str = ""
    roll: int = 0
    target_number: int = 0
    made: bool = False
    made_by: int = 0
    turn: int = 0
    segment: int = 0


@dataclass
class PerceptionRolled(BaseEvent):
    """A perception roll he made (`kirby_combat.sight`): at the top of his
    own Phase (`sight.roll_perception`), or in someone else's Phase when an
    attacker he had not yet rolled for attacks him and his Surprise turns on
    it (`sight.surprise_roll`; ``detail`` then carries ``rolled:as_attacked``).

    A Fringe PER roll within 2 m of an Invisible man (6E1 p.240), or the PER
    vs Stealth contest against a Hidden one. ``dice`` is every roll drawn, in
    order, so `Sight.of` replays `perceive` to the same answer; the outcome
    is kept beside it for a reader of the log. It holds until his next Phase
    begins (6E2 p.125; `sight.rolled_perception` draws the window).
    Audit-only: no fold changes state.
    """
    kind: Literal["PerceptionRolled"] = field(default="PerceptionRolled", init=False)
    combatant_id: str = ""
    target_id: str = ""
    dice: tuple[tuple[int, ...], ...] = ()
    perceived_physical: bool = False
    perceived_mental: bool = False
    detail: tuple[str, ...] = ()
    turn: int = 0
    segment: int = 0


@dataclass
class SelfDestructRolled(BaseEvent):
    """The INT Roll a man makes at the top of his Phase to judge that his
    squad is lost (`kirby_combat/self_destruct.py`).

    Made at most once a Phase, and only by a man in a squad whose
    ``casualty_fraction`` is above half who has a Self Only damaging power
    with a use left. ``succeeded`` is the roll made: a made roll puts
    `self_destruct` on his menu that Phase. ``squad`` and ``side`` name the
    squad he judged.
    """
    kind: Literal["SelfDestructRolled"] = field(default="SelfDestructRolled", init=False)
    combatant_id: str = ""
    squad: str = ""
    side: str = ""
    casualty_fraction: float = 0.0
    roll: int = 0
    target_number: int = 0
    succeeded: bool = False
    turn: int = 0
    segment: int = 0


@dataclass
class RageTargeted(BaseEvent):
    """A raging man turning on a new target after finishing the last.

    6E1 p.422 (Enraged): having failed to recover, he takes his rage out on
    other targets, beginning with those nearest in kind to his first one; p.423
    (Berserk): he attacks the closest target he can see.
    """
    kind: Literal["RageTargeted"] = field(default="RageTargeted", init=False)
    combatant_id: str = ""
    target_id: str = ""
    reason: str = ""


@dataclass
class LingeringAttackApplied(BaseEvent):
    """An attack that goes on hurting after it lands.

    Two Advantages make one hit into many, and the deleted api driver kept
    both in a JSON column on the combatant row (`continuous_effects`), so a
    fight rebuilt from its log had never been poisoned:

      * Constant (HD's CONTINUOUS), 6E1 p.127: the target is hurt in each
        Segment the attacker has a Phase in, on his DEX, until the attacker turns
        the Power off, stops keeping it up, or loses Line Of Sight to him.
      * Damage Over Time, 6E1 p.328-331: ``increments`` doses,
        ``interval_segments`` apart, the first one interval after the attack is
        used, whatever the attacker does after.

    ``mode`` is a `kirby_combat.lingering.LingeringMode` value. Each later
    dose is an ``ActionResolved`` whose ``declaration_event_id`` is THIS
    event's id and whose payload carries ``lingering_id`` and the resulting
    ``increments_remaining`` (absolute, never a delta --- the house pattern,
    see `session/effects.py`). ``applied_turn``/``applied_segment`` is when
    it landed: the Damage Over Time clock counts from here.
    """
    kind: Literal["LingeringAttackApplied"] = field(
        default="LingeringAttackApplied", init=False)
    attacker_id: str = ""
    target_id: str = ""
    power_source_id: str = ""
    power_name: str = ""
    mode: str = ""
    increments: int | None = None
    interval_segments: int | None = None
    applied_turn: int = 0
    applied_segment: int = 0
    #: A Damage Over Time DRAIN's targets (6E1 p.328 names Drain among the
    #: Instant powers the Modifier is for): the `AdjustmentApplied.stat` of
    #: each characteristic or power every increment drains, fixed at the use
    #: (a Variable Effect choice is made when the power is used, 6E1 p.142).
    #: Empty for a damage attack.
    adjusts: list[str] = field(default_factory=list)


@dataclass
class LingeringAttackEnded(BaseEvent):
    """A lingering attack stopped, and why (`lingering.LingeringEnd`).

    A Damage Over Time ends by running out of doses; a Constant attack ends
    when its attacker stops paying, is Stunned or Knocked Out (6E1 p.345),
    loses Line Of Sight (6E1 p.127), switches the slot off (6E1 p.400) or
    takes a Recovery (6E2 p.129). ``lingering_id`` is the
    `LingeringAttackApplied`.
    """
    kind: Literal["LingeringAttackEnded"] = field(
        default="LingeringAttackEnded", init=False)
    lingering_id: str = ""
    reason: str = ""


@dataclass
class StandingAreaEstablished(BaseEvent):
    """A zone a power has left in the scene, and goes on hurting from.

    A Constant or Damage Over Time Area Of Effect (6E1 p.127, p.330) stays
    where it landed --- or, with No Range, on the man who made it (6E1
    p.324) --- and catches whoever is in it on its owner's Phases (Constant)
    or on its own clock (Damage Over Time), and whoever walks into it. A
    Damage Shield (6E1 p.321) is the same thing on a man's skin:
    ``shape="surface"``, ``covered_id`` the wearer.

    Its running state is folded by `kirby_combat/standing_areas.py`: each
    dose is an ``ActionResolved`` declared by THIS event's id and carrying
    ``standing_area_id``. ``point`` is where it was set down (empty for one
    that follows its owner, which is wherever the log has put him);
    ``axis`` is the direction a Cone or Line opens. ``affected`` is who a
    Selective zone works on (6E1 p.324). A Persistent always-on aura has no
    such event: it is read off the build.
    """
    kind: Literal["StandingAreaEstablished"] = field(
        default="StandingAreaEstablished", init=False)
    owner_id: str = ""
    power_source_id: str = ""
    power_name: str = ""
    mode: str = ""
    shape: str = ""
    size_m: float = 0.0
    point: dict[str, float] = field(default_factory=dict)
    axis: dict[str, float] = field(default_factory=dict)
    follows_owner: bool = False
    covered_id: str = ""
    affected: list[str] = field(default_factory=list)
    persistent: bool = False
    increments: int | None = None
    interval_segments: int | None = None
    established_turn: int = 0
    established_segment: int = 0
    use_event_id: str = ""


@dataclass
class StandingAreaEnded(BaseEvent):
    """A zone stopped, and why (`standing_areas.StandingEnd`): its owner
    stopped paying, was Stunned or Knocked Out (6E1 p.345), lost sight of
    it (6E1 p.127), switched the slot off (6E1 p.400) or took a Recovery
    (6E2 p.129); a Damage Over Time zone ran its course (6E1 p.330)."""
    kind: Literal["StandingAreaEnded"] = field(
        default="StandingAreaEnded", init=False)
    area_id: str = ""
    reason: str = ""


@dataclass
class EnvironmentalTriggered(BaseEvent):
    kind: Literal["EnvironmentalTriggered"] = field(default="EnvironmentalTriggered", init=False)
    hazard_id: str = ""
    affected_combatants: list[str] = field(default_factory=list)
    effect: dict[str, Any] = field(default_factory=dict)


@dataclass
class GMOverride(BaseEvent):
    kind: Literal["GMOverride"] = field(default="GMOverride", init=False)
    tier: int = 1
    target_event_id: str | None = None
    patch: dict[str, Any] = field(default_factory=dict)
    justification: str = ""

    def __post_init__(self) -> None:
        if self.tier not in (1, 2, 3):
            raise ValueError(f"GMOverride.tier must be 1, 2, or 3 — got {self.tier}")


@dataclass
class ConstructDamaged(BaseEvent):
    kind: Literal["ConstructDamaged"] = field(default="ConstructDamaged", init=False)
    construct_id: str = ""
    body_rolled: int = 0
    def_value: int = 0
    body_through: int = 0
    body_after: int = 0
    destroyed: bool = False
    by_combatant: str = ""


@dataclass
class StructureBroughtDown(BaseEvent):
    """A construct's BODY ran out and it came down (`collapse.bring_it_down`).
    ``outcome`` is a `collapse.Outcome` value: ``smashed`` (gone),
    ``breached`` (a hole: no longer blocks sight, still blocks movement) or
    ``collapsed`` (gone; whoever it fell on is hurt on their own
    `VitalsChanged`). `apply_event` changes the board, so a replay does."""
    kind: Literal["StructureBroughtDown"] = field(
        default="StructureBroughtDown", init=False)
    construct_id: str = ""
    outcome: str = ""


@dataclass
class ConstructSpawned(BaseEvent):
    kind: Literal["ConstructSpawned"] = field(default="ConstructSpawned", init=False)
    construct_id: str = ""
    construct_kind: str = "force_wall"
    def_value: int | None = None
    body: int | None = None
    source_combatant: str = ""


@dataclass
class BarrierRaised(BaseEvent):
    """A Barrier put up in the fight (6E1 p.169) --- and what applies it.

    THE WALL WAS NEVER IN THE RECORD. `_resolve_force_wall` appended a
    `Wall` to `session.scene.walls` IN PLACE and logged an `ActionResolved`
    beside it, the same mutate-then-log shape `MovementResolved` was taken
    out of in 0.18.5. A fight rebuilt from its rows, a `rewind_to_sequence`
    and a Krackle replay all started from the authored scene and had no
    wall: the shot it was raised to stop went through on the replay.

    `apply_event` folds this onto `session.scene.walls`, so it is the one
    writer of a raised Barrier. `start`/`end` carry ``x``, ``y``, ``z`` ---
    the two ends of the wall's footprint, as `scene.Wall.segment` holds
    them. The BODY and DEFs are the Barrier's own; damage to it is folded
    from the log like any other construct's (`constructs.damage_by_object`).
    """
    kind: Literal["BarrierRaised"] = field(default="BarrierRaised", init=False)
    wall_id: str = ""
    name: str = ""
    start: dict[str, float] = field(default_factory=dict)
    end: dict[str, float] = field(default_factory=dict)
    height_m: float = 0.0
    body: int = 0
    def_value: int = 0
    ed_value: int = 0
    source_combatant: str = ""


@dataclass
class DarknessPlaced(BaseEvent):
    """A Darkness field put on the board (6E1 p.186) --- and what places it.

    THE FIELD WAS NEVER IN THE RECORD. `Darkness.place` appended a
    darkness_zone to `session.scene.constructs` IN PLACE and logged a
    `ConstructSpawned` beside it, which `apply_event` keeps as audit only.
    Anything that rebuilds a fight from its rows --- kirby-api at every
    Phase, `rewind_to_sequence`, a Krackle replay --- had no field, so the
    men it was cast to blind went on shooting through it (found live
    2026-11-11, local fight 35de6a41). The Force Wall's defect exactly, and
    its cure (`BarrierRaised`).

    `apply_event` folds this onto `session.scene.constructs`, so it is the
    one writer of a placed field. ONE event per Sense Group, because the
    engine's zone `Construct` carries one ``sense_group`` (see
    `Darkness.place`). ``polygon_xy`` is the footprint as ``[x, y]`` pairs;
    ``elevation_range_m`` its ``[bottom, top]``. The zone's
    ``created_at_seq`` is this event's own ``sequence``.
    `ConstructSpawned` is still emitted beside it: it is the cross-kind
    announcement Krackle and the narrator read.
    """
    kind: Literal["DarknessPlaced"] = field(default="DarknessPlaced", init=False)
    construct_id: str = ""
    polygon_xy: list[list[float]] = field(default_factory=list)
    elevation_range_m: list[float] = field(default_factory=list)
    sense_group: str = ""
    creator_immune: bool = False
    source_combatant: str = ""


@dataclass
class SlotsAllocated(BaseEvent):
    """A Multipower's reserve is split among its slots (6E1 p.402-404).

    ``slot_points`` is ABSOLUTE and names EVERY slot of the framework
    (0 = off), so the fold replaces that framework's entry on the combatant
    whole and never has to guess what an omitted slot meant. ``opening`` is
    True for the split a fight begins with, False for a later re-split.
    ``effect_text`` is what the split does, in kirby-cost's words, for the
    combat log (`split_menu.effect_text`; "nothing switched on" when all
    are off); the resolver always sets it.
    `apply_event` folds it onto `CombatantState.slot_points` (the same path
    an Aid or Drain takes onto ``adjusted_dice``). This event is data only:
    what a split may be is decided where it is chosen, not here.
    """
    kind: Literal["SlotsAllocated"] = field(default="SlotsAllocated", init=False)
    combatant_id: str = ""
    framework_id: str = ""
    slot_points: dict[str, int] = field(default_factory=dict)
    opening: bool = False
    effect_text: str = ""


@dataclass
class DarknessEnded(BaseEvent):
    """A Darkness field comes down (6E1 p.186) --- and what takes it down.

    A Darkness field lasts as long as he pays END for it (6E1 p.186): it is a
    Constant power, so it goes when he stops paying, loses sight of it, takes a
    Recovery, is Stunned or Knocked Out at the end of a Segment, turns it off,
    or its Framework slot loses the reserve (`kept_up`, which says which page
    each reason comes from). ``construct_ids`` are the fields ONE use put up
    (one per Sense Group, `DarknessPlaced`); ``reason`` is an
    `upkeep.UpkeepEnd` value. `apply_event` folds it off
    `session.scene.constructs`.
    """
    kind: Literal["DarknessEnded"] = field(default="DarknessEnded", init=False)
    construct_ids: list[str] = field(default_factory=list)
    reason: str = ""
    source_combatant: str = ""


@dataclass
class ChargeSpent(BaseEvent):
    """One Charge of a power used up OUTSIDE a use's own row.

    A use spends its Charge through its `ActionResolved` (``power_source_id``,
    `charges.spent_charges`). Keeping a Charged Constant power up spends one
    more each Phase with no use to carry it --- 6E1 p.367: a Charge usually
    lasts one Phase; p.401: a Constant Power uses one Charge a Phase, as usual
    --- so it is this row (`upkeep`). ``power_source_id`` is the power's own
    id; `spent_charges` counts it against the same pool a use would.
    """
    kind: Literal["ChargeSpent"] = field(default="ChargeSpent", init=False)
    combatant_id: str = ""
    power_source_id: str = ""
    reason: str = ""


@dataclass
class RulingsStated(BaseEvent):
    """The GM's rulings about one fighter, as this fight applies them.

    Appended once per fighter as the fight is created, by whoever pins the
    campaign's rulings to it (`rulings.state_rulings`), so a replay applies
    the same rulings the live fight did and an edit mid-fight applies from
    the next fight. ``rulings`` holds his body facts and the routes his
    powers travel by (`rulings.Ruling`). Data only: `apply_event` changes
    nothing on the snapshot (the gate reads the log, `rulings.rulings_for`)
    and refuses a second for the same fighter, and any once the log holds a
    row other than `SessionStarted` and `RulingsStated`: the first such row
    (an opening split's `ActionDeclared`/`SlotsAllocated`, else the first
    `ActingOrderResolved`/`SegmentAdvanced`) closes the window.
    """
    kind: Literal["RulingsStated"] = field(default="RulingsStated", init=False)
    combatant_id: str = ""
    rulings: tuple[Ruling, ...] = ()


@dataclass
class PowerDispelled(BaseEvent):
    """One of the target's powers stops working (6E1 p.193).

    `apply_event` folds it into the target's build (`actions/dispel.py`):
    every reader of his powers reads them without this one until a
    `PowerRestarted` for it.
    """
    kind: Literal["PowerDispelled"] = field(default="PowerDispelled", init=False)
    target_id: str = ""
    power_id: str = ""
    power_xmlid: str = ""
    source_combatant: str = ""


@dataclass
class PowerRestarted(BaseEvent):
    """He turns a dispelled power back on --- a Zero Phase Action at the
    start of his Phase (6E2 p.18; 6E1 p.193: the victim of a Dispel may start the power again)."""
    kind: Literal["PowerRestarted"] = field(default="PowerRestarted", init=False)
    combatant_id: str = ""
    power_id: str = ""


@dataclass
class WeaponMoved(BaseEvent):
    """An Accessible Focus changing hands, or landing on the ground.

    6E2 p.60 (a Disarm knocks it 1d6+1m), p.67 and 6E1 p.377 (a Grab wrenches
    it away), 6E2 p.23 (picking it up). Carries where it ENDED UP --- in
    ``holder_id``'s hand, or on the ground at (x, y, z) when ``on_map`` ---
    never a delta, so a replay folds the same place (`kirby_combat.weapons`).
    `apply_event` folds the owner's out-of-hand weapons out of his build, the
    way a Dispel's are (`actions/dispel.py`).
    """
    kind: Literal["WeaponMoved"] = field(default="WeaponMoved", init=False)
    owner_id: str = ""
    weapon_id: str = ""
    weapon_name: str = ""
    #: "" when it is on the ground.
    holder_id: str = ""
    #: False for a weapon on the ground in a fight with no map.
    on_map: bool = False
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    #: `kirby_combat.weapons.CAUSES`: "disarm" | "takeaway" | "pick_up".
    cause: str = ""
    by_id: str = ""


@dataclass
class GripsStated(BaseEvent):
    """Which hand holds each of one fighter's weapons (`kirby_combat.grips`).

    Stated once per fighter as the fight starts, in the same window as
    `RulingsStated` and `FightTermsStated` (Peter's ruling, 2026-11-27:
    grips are stated, never assumed). Data only: read from the log by
    `grips.grip_of`; `apply_event` refuses grips his weapons cannot have.
    """
    kind: Literal["GripsStated"] = field(default="GripsStated", init=False)
    combatant_id: str = ""
    grips: tuple[Grip, ...] = ()


@dataclass
class WeaponGroupsStated(BaseEvent):
    """The Weapon Familiarity group of each of one fighter's money weapons
    (`kirby_combat.weapon_groups`; 6E2 p.198, 6E1 p.94).

    Stated once per fighter as the fight starts, in the same window as
    `GripsStated` (Peter's ruling, 2026-12-02: stated, never guessed), and
    only in a MONEY fight. Data only: read from the log by
    `weapon_groups.group_of`.
    """
    kind: Literal["WeaponGroupsStated"] = field(default="WeaponGroupsStated", init=False)
    combatant_id: str = ""
    groups: tuple[WeaponGroup, ...] = ()


@dataclass
class DeadlyBlowStated(BaseEvent):
    """Whom one fighter's Deadly Blow applies to now (6E1 p.113;
    `kirby_combat.talents.dc_talents`): ``against`` names combatants, none of
    them when it is empty.

    May be stated at any point in a fight, and the latest statement about a
    Talent stands: a circumstance (from behind, off guard) comes and goes.
    Data only: read from the log by `dc_talents.deadly_blow_against`.
    """
    kind: Literal["DeadlyBlowStated"] = field(default="DeadlyBlowStated", init=False)
    combatant_id: str = ""
    talent_id: str = ""
    against: tuple[str, ...] = ()


@dataclass
class CalibresStated(BaseEvent):
    """The calibre of each of one fighter's real-object weapons that have
    Charges (`kirby_combat.ammunition`; a clip fits only a gun of its calibre,
    6E1 p.369).

    Stated once per fighter as the fight starts, beside `WeaponGroupsStated`,
    and only in a fight that tracks real objects. Data only: read from the log
    by `ammunition.calibre_of`.
    """
    kind: Literal["CalibresStated"] = field(default="CalibresStated", init=False)
    combatant_id: str = ""
    calibres: tuple[WeaponCalibre, ...] = ()


@dataclass
class ClipsIssued(BaseEvent):
    """Every clip the fight starts with, for every fighter, each with its
    place (`kirby_combat.ammunition.issue_clips`; 6E1 p.369): one in each
    real-object gun with Charges, spares carried. Written once, as the fight
    starts, after calibres are stated. Data only: folded by
    `ammunition.clips`."""
    kind: Literal["ClipsIssued"] = field(default="ClipsIssued", init=False)
    clips: tuple[PlacedClip, ...] = ()


@dataclass
class ClipsCarried(BaseEvent):
    """Clips stated on one fighter's person as the fight starts
    (`ammunition.carry_clips`)."""
    kind: Literal["ClipsCarried"] = field(default="ClipsCarried", init=False)
    combatant_id: str = ""
    clips: tuple[Clip, ...] = ()


@dataclass
class ClipsPlaced(BaseEvent):
    """Clips stated lying at a position as the fight starts
    (`ammunition.place_clips`); ``position`` is None in a fight with no map."""
    kind: Literal["ClipsPlaced"] = field(default="ClipsPlaced", init=False)
    clips: tuple[Clip, ...] = ()
    position: Position | None = None


@dataclass
class ArmorCoverageStated(BaseEvent):
    """The Hit Locations each of one fighter's rolled money defenses covers
    (`kirby_combat.armor_coverage`; 6E2 p.110, 6E1 p.392).

    Stated once per fighter as the fight starts, in the same window as
    `WeaponGroupsStated` (RULING, Peter, 2026-12-03: coverage is stated, by
    location name), only in a MONEY fight that uses Hit Locations for him.
    Data only: read from the log by `armor_coverage.covered`.
    """
    kind: Literal["ArmorCoverageStated"] = field(default="ArmorCoverageStated", init=False)
    combatant_id: str = ""
    coverage: tuple[ArmorCoverage, ...] = ()


@dataclass
class GripChanged(BaseEvent):
    """A weapon of his drawn into a hand, or put back in its holster
    (`kirby_combat.holster`; 6E1 p.76, 6E2 p.23). ``hands`` is the grip it
    ended in (`grips.HANDS`). `apply_event` refolds his sheet: a holstered
    weapon is off it, a drawn one back on.
    """
    kind: Literal["GripChanged"] = field(default="GripChanged", init=False)
    combatant_id: str = ""
    weapon_id: str = ""
    hands: str = ""


@dataclass
class ClipChanged(BaseEvent):
    """A fresh clip in a Charged power (6E1 p.369, `kirby_combat.reload`).
    ``pool_id`` is what `charges.charge_pool` counts uses against, as the
    reloader sees it (a `held_gear.held_id` for another man's gun).

    Without ``clip_id`` (every power that is not a clip gun): the uses
    counted against the pool restart here, and whatever was left in the old
    clip is gone with it. With ``clip_id`` (a real-object gun,
    `ammunition.clip_guns`): that clip, carried by the reloader, goes in,
    and `ammunition.clips` folds where every clip went (spec rulings 7, 8)."""
    FORMAT: ClassVar[int] = 2  # 2: `clip_id` (2026-12-08, realistic ammunition)
    kind: Literal["ClipChanged"] = field(default="ClipChanged", init=False)
    combatant_id: str = ""
    pool_id: str = ""
    #: What it took: "full" (6E1 p.369), or "half" on a made Fast Draw roll
    #: (6E1 p.76). The roll, when there was one; 0 when there was not.
    took: str = ""
    fast_draw_roll: int = 0
    needed: int = 0
    #: The carried clip loaded (`ammunition.Clip.clip_id`); "" for a power
    #: that is not a clip gun, and on every row upgraded from FORMAT 1.
    clip_id: str = ""


@dataclass
class ClipsMoved(BaseEvent):
    """Clips moved mid-fight by one man (`actions.clip_offers`; spec "The
    four moves"): taken off a downed man, handed to an ally, picked up, or
    taken out of a gun. ``to`` is where they ended up, never a delta, so a
    replay folds the same place (`ammunition.clips`); ``move`` is the offer
    kind (`ammunition.CLIP_MOVES`), which names where they came from, and the
    fold refuses a row whose clips are not there."""
    kind: Literal["ClipsMoved"] = field(default="ClipsMoved", init=False)
    combatant_id: str = ""
    clip_ids: tuple[str, ...] = ()
    to: InGun | Carried | ClipOnGround | None = None
    move: str = ""


@dataclass
class Braced(BaseEvent):
    """He Braced (6E2 p.60): a Zero Phase Action (6E2 p.23) that steadies his
    Ranged attacks. Folded off the log by `actions.brace.braced`, which also
    decides when it has ended; `BraceLost` is the row that says so."""
    kind: Literal["Braced"] = field(default="Braced", init=False)
    combatant_id: str = ""


@dataclass
class BraceLost(BaseEvent):
    """His Brace ended. ``cause`` is one of `actions.brace.LOST_CAUSES`:
    "stunned" (6E2 p.60), or "moved" (RULING, controller, 2026-12-03, on
    our reading of p.60 that bracing means keeping still). Written by `actions.brace.record_brace_lost`."""
    kind: Literal["BraceLost"] = field(default="BraceLost", init=False)
    combatant_id: str = ""
    cause: str = ""


@dataclass
class FightTermsStated(BaseEvent):
    """The fight's terms (`kirby_combat.ending`): which stop condition decides
    it (``stop``, a `StopKind` value) and who confirms its end (``end_mode``,
    an `EndMode` value), and which economy its gear was bought in (``gear``,
    a kirby-cost `GearEconomy` value, "points" or "money"). Stated once as the
    fight starts, in the same window as `RulingsStated`; ``run_phase`` reads it
    and refuses a fight without
    it. Data only: nothing on the snapshot holds it."""
    # 2: gained `gear` (2026-12-02); 3: `real_objects`; 4: `doubling` (2026-12-18)
    FORMAT: ClassVar[int] = 4
    kind: Literal["FightTermsStated"] = field(default="FightTermsStated", init=False)
    stop: str = ""
    end_mode: str = ""
    gear: str = ""
    #: Whether the fight tracks real weapons as real objects. None is unset,
    #: as ``gear``'s "" is, and is refused (`ending.real_objects_of`); a row
    #: upgraded from FORMAT 2 says False (`session.event_formats`).
    real_objects: bool | None = None
    #: The GM's ruling on doubling (6E2 p.99), a kirby-cost `Doubling` value.
    #: "" is unset and refused (`ending.doubling_of`); a row upgraded from
    #: FORMAT 3 says "strength" (`session.event_formats`).
    doubling: str = ""


@dataclass
class EndProposed(BaseEvent):
    """In an ``ASK`` fight, the engine's stop condition (or a guard) says the
    fight is over and asks the GM to confirm. ``ending`` is an `Ending`
    value, ``winner`` the winning side's id or None. The fight holds still
    until `ending.answer_end` or `ending.call_fight`."""
    kind: Literal["EndProposed"] = field(default="EndProposed", init=False)
    ending: str = ""
    winner: str | None = None


@dataclass
class EndDeclined(BaseEvent):
    """The GM said no to an `EndProposed`; the fight carries on, and the same
    (ending, winner) is not proposed again."""
    kind: Literal["EndDeclined"] = field(default="EndDeclined", init=False)
    ending: str = ""
    winner: str | None = None


@dataclass
class SessionEnded(BaseEvent):
    """THE end of the fight, and the only one (`kirby_combat.ending`).
    ``ending`` is an `Ending` value; ``winner`` the winning side's id, or None
    (a mutual knockout, a call, a stalemate). The author confirmed it: the
    engine for an auto-stop, the GM otherwise."""
    FORMAT: ClassVar[int] = 2  # 2: `reason` (2026-12-20, plan 3 Task 13)
    kind: Literal["SessionEnded"] = field(default="SessionEnded", init=False)
    ending: str = ""
    winner: str | None = None
    #: Why the GM called the fight (`ending.call_fight`, which requires it), or None for an end
    #: nobody called: one the stop condition, a guard or the GM's answer to a proposal wrote,
    #: and every row upgraded from FORMAT 1 (`session.event_formats`).
    reason: str | None = None


# ---------------------------------------------------------------------------
# Union alias — every concrete event type
# ---------------------------------------------------------------------------

CombatEvent = (
    SessionStarted
    | SegmentAdvanced
    | ActingOrderResolved
    | PhaseSpent
    | ActionDeclared
    | ActionResolved
    | VitalsChanged
    | RecoveryTaken
    | BleedingSuffered
    | MovementResolved
    | StatusEffectsChanged
    | AbortDeclared
    | DivedForCover
    | BlockPriorityGained
    | HeldActionDeclared
    | HeldActionReleased
    | AdjustmentApplied
    | AdjustmentFaded
    | EntangleApplied
    | EntangleEscape
    | FlashApplied
    | FlashRecovered
    | IdentityChanged
    | PresenceApplied
    # `PresenceActionLost` was declared beside the others, emitted by
    # `pre_attacks/presence_effects.py` and folded by `apply_event` --- and
    # left out of this union, so the registry `from_dict` derives from it
    # never knew the name. A fight in which a Presence Attack cost a man his
    # Phase could be written and never read back: `unknown type
    # 'PresenceActionLost'`. Same shape as the six `VitalsChanged` was in,
    # one level up --- `EVENT_CLASSES` guards the registry against the union
    # and could not guard the union against the classes. That derivation is
    # `tests/serialization/test_roundtrip.py`'s
    # `_event_classes_the_module_defines`.
    | PresenceActionLost
    | PresenceFaded
    | BreakoutRolled
    | PresenceYielded
    | PhaseTimeUsed
    | ConcentrationBegan
    | ForcedOffTheBoard
    | ReturnedToTheBoard
    | MinorFoeKilled
    | SquadLeaderNamed
    | SquadOrdersGiven
    | EnduranceReserveChanged
    | RageRolled
    | NerveRolled
    | TruceOffered
    | TruceAccepted
    | TruceBroken
    | TruceWithdrawn
    | SelfDestructRolled
    | FightRead
    | PerceptionRolled
    | RageTargeted
    | LingeringAttackApplied
    | LingeringAttackEnded
    | StandingAreaEstablished
    | StandingAreaEnded
    | EnvironmentalTriggered
    | ConstructDamaged
    | ConstructSpawned
    | BarrierRaised
    | DarknessPlaced
    | DarknessEnded
    | SlotsAllocated
    | ChargeSpent
    | RulingsStated
    | PowerDispelled
    | PowerRestarted
    | WeaponMoved
    | GMOverride
    | SessionEnded
    | FightTermsStated
    | GripsStated
    | WeaponGroupsStated
    | CalibresStated
    | DeadlyBlowStated
    | ClipsIssued
    | ClipsCarried
    | ClipsPlaced
    | ArmorCoverageStated
    | GripChanged
    | ClipChanged
    | ClipsMoved
    | Braced
    | BraceLost
    | StructureBroughtDown
    | EndProposed
    | EndDeclined
)

#: EVERY concrete event class, derived from the union above rather than
#: written out again. Two consumers need the list -- `serialization/
#: from_dict.py`'s type registry and the round-trip gate that guards it --
#: and both of them used to keep a hand-written copy. `VitalsChanged` was
#: added to the union, to `apply_event` and to the package's `__all__`,
#: and was still unreadable off the wire, because the copy in the registry
#: was not updated and the copy in the test could not notice: it listed
#: the same classes the registry did. Six of the 28 were missing.
#:
#: A list of where a property holds is not a guard on the property. This
#: is the derivation both of them now read.
EVENT_CLASSES: tuple[type, ...] = get_args(CombatEvent)

#: `kind` -> the class that carries it. The `kind` field is a Literal with
#: an `init=False` default on every event, so it can be read off the class
#: without building one.
EVENT_KINDS: dict[str, type] = {
    cls.__dataclass_fields__["kind"].default: cls for cls in EVENT_CLASSES
}
