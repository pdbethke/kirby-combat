"""What the page says about each person, and what bears on this Phase.

WHY THIS EXISTS. The fight's page used to be built outside this engine, by a
situation builder and a page renderer in the consumer that the 2026-09-17
harness refactor deleted. That page carried, per combatant: SPD, PD/ED and
their resistant halves, PRE, EGO, OMCV/DMCV, MD and INT; the character's
powers by their authored names; a health and status rung; held actions;
attacks already taken this Turn; Mind Control, Mental Illusion and Entangle
state; Damage Reduction and Negation; Drains and Aids; Trigger and Limited
Power texts; and every combatant's complications. After it, per enemy, a
reach-or-range line with elevation and the movement mode that closes; a
speed-and-toughness matchup; the mental-lock line for a mind you can reach
but cannot see; the Flashed and can't-swim warnings; and the frameworks
block. The engine's own Brief kept STUN, BODY, END, OCV, DCV, role and DOWN.
Everything else had gone, and a reader was choosing blind to most of what
the rules were about to use against it.

This module is the port. Each section reads a fold or a view the rules
already use --- `statuses_for`, `entangle_state`, `adjustments_for`,
`HeldAction.get_pending`, `continuing_effects`, `perceive`, `movement_reach`,
`framework_view`, `allocation_for` --- and derives no rule of its own.

FACTS, NOT ADVICE. The old page told its reader what to do ("close and
trade", "do NOT trade blows", "press a melee fight"). That is judgement, and
judgement is not the rules engine's to give: this page states what is so and
what is offered, and a chooser elsewhere decides what it means. So the
matchup section says how hard each side hits and who acts more often; the
reach section says who is in reach and which of your movement modes gets
there; neither says what to do about it.

WHAT YOU CANNOT PERCEIVE YOU CANNOT READ. The anti-metagaming line in this
engine is perception (`kirby_combat.perception`). Under page_knowledge SHEET
an enemy the actor perceives --- physically, or mentally through a Mind Scan
lock --- is shown as freely as the actor: the old page did exactly that.
Under JUDGED (every named template, PeterB 2026-11-01) he is described by
`kirby_combat.judgement` as she can judge him, not from his sheet. Either
way an enemy he cannot perceive at all is named, and nothing about his
condition is: his STUN, his Entangle and his held action are things you
learn by looking.

THE PAGE NEVER ROLLS. Perceiving a hidden or Invisible man can be a contest
(a Fringe PER roll, Stealth against PER --- 6E1 p.340, 6E2 p.13). The menu
already made that roll when it was enumerated; rolling it again here could
give a different answer, and the page would then contradict the menu it
lists. So where `perceive` would roll, this reads the menu instead: he is
perceived iff an offer the perception gate keeps names him.
"""
from __future__ import annotations

from kirby_combat.parts import parts_of
from dataclasses import dataclass
from typing import TYPE_CHECKING

from kirby_combat.defences import Defence
from kirby_combat.side import Side

if TYPE_CHECKING:
    from kirby_combat.loop.chooser import PhaseSituation


# ─────────────────────────────────────────────────────────────────────────
# Perception, without dice
# ─────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Sighting:
    """What the actor perceives of one enemy, as the menu's gate does."""

    enemy_id: str
    #: A Targeting Sense reaches him: physical offers against him survive.
    physical: bool
    #: His mind is in reach: sight gives that, and so does a Mind Scan lock.
    mental: bool
    #: Mental reach comes ONLY through a Mind Scan lock (6E1 p.263-265).
    through_lock: bool

    @property
    def perceived(self) -> bool:
        return self.physical or self.mental


def _gate_kinds() -> tuple[frozenset[str], frozenset[str]]:
    """The kinds the perception gate treats as mental, and the movement
    kinds it lets through ungated. Read from enumeration, not restated, so
    the page and the gate cannot disagree about a kind."""
    from kirby_combat.enumeration import _MENTAL_ACTION_KINDS, _MOVEMENT_ACTION_KINDS

    return _MENTAL_ACTION_KINDS, _MOVEMENT_ACTION_KINDS


def page_is_judged(situation: "PhaseSituation") -> bool:
    """Whether this page describes enemies as the actor JUDGES them
    (`CombatTemplate.page_knowledge` is JUDGED) and not from their sheets.

    The one predicate for that decision: the Brief's enemy block, matchup
    and offer text, and the out-of-turn Abort page all ask here. The
    template is the session's; a page with no session has no template to
    say, which is an error naming what to pass, not a guess. With no
    enemies there is nothing to describe either way, so a sessionless page
    of a man alone (a stub in a unit test) reads as not judged.
    """
    from kirby_combat.template import PageKnowledge

    session = situation.session
    if session is None:
        if not situation.enemies:
            return False
        raise ValueError(
            "a Brief needs situation.session to know its template's "
            "page_knowledge; pass the session the Phase is played in")
    return session.template.page_knowledge is PageKnowledge.JUDGED


def sightings(situation: "PhaseSituation") -> dict[str, Sighting]:
    """Every enemy's and every standing ally's `Sighting`, keyed by id.

    The same inputs `run_phase` hands the menu's gate --- the scene, the
    concealment map folded from the fight, the Mind Scan locks AND his
    Flash --- read through the engine's one door,
    `concealment.perception_of`, so the two answer the same question the
    same way. It asked `perceive` itself and left out his Flash, so a man
    Flashed in the Sight Group saw on his page and in his threat picture
    every enemy his menu offered him no shot at (batch B fix round 2,
    flagged; fixed in batch C item 5).

    With no fight (a hand-built situation) there is no concealment, Flash or
    lock to read, and he is asked as the scene-less fight he is.
    """
    from kirby_combat.perception import NoDice, WouldRoll, perceive
    from kirby_combat.sense_penalties import as_sensing_observer

    session = situation.session
    actor = situation.actor
    if session is not None:
        from kirby_combat.concealment import perception_of
        from kirby_combat.mental.continuing import mind_scan_locks

        locks = mind_scan_locks(session, actor.id)

        def _perceive(other):
            return perception_of(session, actor, other, roller=NoDice())
    else:
        locks = frozenset()

        def _perceive(other):
            return perceive(as_sensing_observer(actor), other, None,
                            target_invisible=False, target_hidden=False,
                            mind_scan_locked=False, roller=NoDice())

    out: dict[str, Sighting] = {}
    # Allies too: an Invisible friend is as unseen as an Invisible foe.
    for enemy in [*situation.enemies, *situation.allies]:
        locked = enemy.id in locks
        try:
            p = _perceive(enemy)
        except WouldRoll:
            out[enemy.id] = _sighting_from_menu(situation, enemy.id, locked)
            continue
        out[enemy.id] = Sighting(
            enemy_id=enemy.id,
            physical=bool(p.targetable_physical),
            mental=bool(p.targetable_mental),
            through_lock=bool(p.targetable_mental) and not p.targetable_physical,
        )
    return out


def _sighting_from_menu(situation, enemy_id: str, locked: bool) -> Sighting:
    """The contest's answer, read off the offers it left standing.

    A movement offer names a man without perceiving him (the gate passes
    those untouched), and a ``blind`` offer is the gate saying he is NOT
    perceived and is being struck at anyway, so neither counts as seeing.
    """
    mental_kinds, movement_kinds = _gate_kinds()
    named = [a for a in situation.menu
             if a.target_id == enemy_id and not getattr(a, "targets_construct", False)
             and a.kind not in movement_kinds]
    physical = any(a.kind not in mental_kinds and not getattr(a, "blind", False)
                   for a in named)
    mental = physical or any(a.kind in mental_kinds for a in named)
    return Sighting(enemy_id=enemy_id, physical=physical, mental=mental,
                    through_lock=mental and not physical and locked)


def perception_lines(situation: "PhaseSituation",
                     seen: dict[str, Sighting]) -> list[str]:
    """One line per enemy the actor cannot target physically.

    A clear view is the ordinary case and says nothing worth a line; the
    old page left those out too. What it carried, and what this carries,
    is the two cases a reader would otherwise get wrong: a mind you can
    reach through a Mind Scan lock though you cannot see the man (6E1
    p.265), and a man you cannot perceive at all, who is not a legal target
    for anything that needs to perceive him.
    """
    out: list[str] = []
    for enemy in situation.enemies:
        s = seen.get(enemy.id)
        if s is None or s.physical:
            continue
        name = _name(enemy)
        if s.mental:
            out.append(
                f"{name}: out of sight, so no physical attack reaches him; "
                f"his mind is in reach through your Mind Scan lock (6E1 p.265)"
                if s.through_lock else
                f"{name}: out of sight, so no physical attack reaches him; "
                f"his mind is in reach"
            )
        else:
            out.append(
                f"{name}: you cannot perceive him; nothing that needs to "
                f"perceive its target is offered against him"
            )
    return out


# ─────────────────────────────────────────────────────────────────────────
# One combatant
# ─────────────────────────────────────────────────────────────────────────

def _name(combatant) -> str:
    return getattr(combatant, "name", None) or combatant.id


def _stat(stats, name: str) -> int:
    return int(getattr(stats, name, 0) or 0)


#: Powers shown by their authored names, at most this many per combatant.
#: The old page's cap, for its reason: one corpus villain carried 27 named powers, and a
#: page shared by ten combatants is not improved by one of them owning it.
MAX_POWER_NAMES = 8

#: How many of a combatant's complications, Limited Power texts and Trigger
#: conditions are listed before the rest are counted.
MAX_LISTED = 6


def stat_line(combatant) -> str:
    """The numbers the rules use against and for this combatant, beyond
    the vitals and CVs the head of the line already carries.

    SPD says how often he acts; PD/ED with their resistant halves say what
    gets through; PRE is the number a Presence Attack is measured against
    (6E2 p.138); EGO, OMCV, DMCV and MD say whether a mind is worth
    attacking and whether he can attack one; INT makes his INT Roll.
    """
    s = combatant.combat_stats()
    return (
        f"SPD {_stat(s, 'spd')}, PD {_stat(s, 'pd')}/{_stat(s, 'rpd')}r, "
        f"ED {_stat(s, 'ed')}/{_stat(s, 'red')}r, PRE {_stat(s, 'pre')}, "
        f"EGO {_stat(s, 'ego')}, OMCV {_stat(s, 'omcv')}/DMCV {_stat(s, 'dmcv')}, "
        f"MD {_stat(s, 'md')}, INT {_stat(s, 'int_')}"
    )


def power_names(combatant) -> list[str]:
    """The character's powers by the names their designer wrote.

    80% of corpus villain powers carry one --- 'Devolutionized Body',
    'Eyes In The Darkness' --- and a name is the character in a nutshell.
    Recursive into frameworks and compound powers; a name shared by several
    pieces (PD, ED and a modifier all called 'Body Like Iron') is listed
    once.
    """
    names: list[str] = []
    seen: set[str] = set()

    def walk(powers) -> None:
        for p in powers or ():
            n = (getattr(p, "name", None) or "").strip()
            if n and n.lower() not in seen:
                seen.add(n.lower())
                names.append(n)
            walk(parts_of(p))

    walk(getattr(getattr(combatant, "hero", None), "powers", None))
    return names


def _capped(items: list[str], cap: int) -> str:
    shown = items[:cap]
    more = len(items) - len(shown)
    return "; ".join(shown) + (f"; +{more} more" if more > 0 else "")


def _modifiers(power) -> list:
    return list(getattr(power, "assigned_modifiers", None)
                or getattr(power, "modifiers", None) or [])


def _walk_powers(combatant):
    seen: set[int] = set()

    def walk(powers):
        for p in powers or ():
            if id(p) in seen:
                continue
            seen.add(id(p))
            yield p
            yield from walk(parts_of(p))

    yield from walk(getattr(getattr(combatant, "hero", None), "powers", None))


def trigger_conditions(combatant) -> list[str]:
    """What sets off each Triggered power (6E1 p.364), as the sheet words it."""
    out: list[str] = []
    for p in _walk_powers(combatant):
        for m in _modifiers(p):
            if (getattr(m, "xmlid", "") or "").upper() != "TRIGGER":
                continue
            cond = (getattr(m, "input_value", None) or getattr(m, "input", None)
                    or getattr(m, "notes", None) or "").strip()
            label = (getattr(p, "name", None) or getattr(p, "xmlid", "") or "").strip()
            out.append(f"{label}: {cond}" if cond else label)
    return out


def limited_powers(combatant) -> list[str]:
    """Each Limited Power limitation's text (6E1 p.384), ``power: text``.

    A Limited Power is restricted "in some way defined by character", so
    its text IS the rule, and only the sheet knows it. A limitation with
    no text says nothing a reader could act on and is left out.
    """
    out: list[str] = []
    for p in _walk_powers(combatant):
        for m in _modifiers(p):
            if (getattr(m, "xmlid", "") or "").upper() != "LIMITEDPOWER":
                continue
            alias = (getattr(m, "alias", None) or "").strip()
            notes = (getattr(m, "notes", None) or "").strip()
            text = (getattr(m, "input_value", None) or getattr(m, "input", None) or "").strip()
            said = f"{alias}: {notes}" if alias and notes else (text or notes)
            if not said:
                continue
            label = (getattr(p, "name", None) or getattr(p, "xmlid", "") or "").strip()
            out.append(f"{label}: {said}")
    return out


def reductions(combatant) -> list[str]:
    """Damage Reduction and Damage Negation, from the defenses the damage
    roll reads (6E1 p.185, p.186)."""
    out: list[str] = []
    for d in combatant.defense_view() if hasattr(combatant, "defense_view") else []:
        # THE CLASS THE BUILD NAMES (Physical / Energy / Mental, 6E1
        # p.185). Every one read "any class" until `hero_view` read the
        # power's `input` rather than the api column `input_value`. Only a
        # hand-built DefenseItem (a synthetic stat block) still carries no
        # class, and `resolution/defense.py` applies that one to every
        # attack, which is what the page says.
        cls = (f"{d.damage_class.capitalize()} attacks"
               if getattr(d, "damage_class", "") else "every damage class")
        if getattr(d, "damage_reduction_pct", 0):
            resistant = "resistant" if getattr(d, "dr_resistant", True) else "normal"
            line = f"Damage Reduction {d.damage_reduction_pct}% vs {cls} ({resistant})"
        elif getattr(d, "damage_negation", 0):
            line = f"Damage Negation -{d.damage_negation} DC vs {cls}"
        else:
            continue
        if line not in out:
            out.append(line)
    return out


def _complication_label(comp) -> str:
    """One complication, in the labels the actor's own "What drives you"
    section uses --- one vocabulary for the actor and the people he faces."""
    from kirby_combat.brief import _KINDS, _readable

    text = (getattr(comp, "name", "") or getattr(comp, "alias", "")
            or getattr(comp, "notes", "")).strip()
    severity = (getattr(comp, "adders", None) or {}).get("INTENSITY")
    if severity:
        text = f"{text} ({severity.title()})"
    return f"{_KINDS.get(comp.xmlid, _readable(comp.xmlid))}: {text}" if text else ""


def complication_lines(combatant) -> list[str]:
    from kirby_combat.complications import complications_of

    return [line for line in (_complication_label(c) for c in complications_of(combatant))
            if line]


#: Statuses that are conditions a reader can SEE, in reading order, with the
#: words the page uses. Entangled and Holding have lines of their own with
#: their numbers; Flashed is the actor's own warning, and is not something
#: you can see on another man.
def _status_words(session, combatant_id: str) -> list[str]:
    from kirby_combat import statuses as st

    have = st.statuses_for(session, combatant_id)
    words = [
        (st.DEAD, "dead"),
        (st.KNOCKED_OUT, "knocked out"),
        (st.STUNNED, "Stunned (6E2 p.106)"),
        (st.RECOVERING_FROM_STUNNED, "recovering from being Stunned (6E2 p.107)"),
        (st.PRONE, "prone"),
        (st.GRAB, "grabbed"),
        (st.ABORTED, "aborted to a defensive action"),
        (st.FLINCHING, "flinching from a wound: no offensive action this Phase (6E2 p.110)"),
        (st.FLEEING, "his nerve broke: he is getting out (Western Hero p.128)"),
        (st.SURRENDERED, "has surrendered (6E2 p.139)"),
    ]
    return [w for key, w in words if key in have]


def _attacks_this_turn(session, combatant_id: str) -> int:
    """Attacks resolved against him since this Turn began.

    The Turn begins at the last ``SegmentAdvanced`` out of Segment 12 (6E2
    p.18). An attack is a resolution whose payload names him as its target
    and says whether it hit --- counted hit or miss, because being shot at
    is what it witnesses.
    """
    start = 0
    log = list(getattr(session, "event_log", None) or [])
    for i, evt in enumerate(log):
        if getattr(evt, "kind", None) == "SegmentAdvanced" and getattr(evt, "from_segment", 0) == 12:
            start = i
    count = 0
    for evt in log[start:]:
        if getattr(evt, "kind", None) != "ActionResolved":
            continue
        p = getattr(evt, "result_payload", None) or {}
        if p.get("target_id") == combatant_id and "hit" in p:
            count += 1
    return count


def condition_lines(session, combatant, *, viewer_id: str) -> list[str]:
    """What is happening TO this combatant, as the fight's folds record it.

    Each line reads the fold the rules themselves read, so the page cannot
    say a man is Entangled when the escape ladder thinks otherwise.

    WHAT ONLY THE CASTER KNOWS. Mental Powers "are by default invisible"
    (6E1 p.151): a man under Mind Control, or believing a Mental Illusion,
    looks like a man making his own choices. So those two are shown on
    another man's line only to the one who cast them. Mental Paralysis is
    an Entangle bought as a Mental Power (6E1 p.219) and is shown to its
    victim, who knows he cannot move, and to nobody else.
    """
    if session is None:
        return []
    from kirby_combat.actions.entangle import Entangle
    from kirby_combat.actions.held_action import HeldAction
    from kirby_combat.mental.continuing import continuing_effects
    from kirby_combat.session.effects import adjustments_for, presence_state

    cid = combatant.id
    out: list[str] = []
    is_self = cid == viewer_id

    physical = Entangle.held(session, cid, mental_paralysis=False)
    if physical is not None:
        out.append(
            f"Entangled: BODY {physical.body}, DEF {physical.pd}/{physical.ed}; "
            f"DCV 0 while held (6E1 p.217)"
        )
    if is_self:
        paralysis = Entangle.held(session, cid, mental_paralysis=True)
        if paralysis is not None:
            out.append(
                f"Mentally Paralysed: BODY {paralysis.body}, MD {paralysis.md}; "
                f"no mental powers until free (6E1 p.219)"
            )

    for adj in adjustments_for(session, cid):
        word = "aided" if adj.net_delta > 0 else "drained"
        out.append(f"{adj.stat} {word} {adj.net_delta:+d}")

    pa = presence_state(session, cid)
    if pa.is_active:
        out.append(f"Presence Attack: {pa.tier} (6E2 p.138)")

    for held in HeldAction.get_pending(session, cid):
        what = getattr(held, "for_action", None)
        trigger = (getattr(held, "trigger_condition", "") or "").strip()
        bits = "holding an action"
        if what:
            bits += f" ({what})"
        if trigger:
            bits += f" until: {trigger}"
        out.append(bits)

    taken = _attacks_this_turn(session, cid)
    if taken:
        out.append(f"attacked {taken} time{'s' if taken != 1 else ''} this Turn")

    if not is_self:
        for effect in continuing_effects(session):
            if effect.target_id != cid or effect.attacker_id != viewer_id:
                continue
            if effect.kind == "mind_control":
                obeying = "obeying" if effect.attempts else "not yet obeying"
                out.append(f"under your Mind Control, order {effect.order!r} "
                           f"({obeying}; 6E1 p.258)")
            elif effect.kind == "mental_illusion":
                from kirby_combat.mental.mental_illusion import illusion_named

                believes = "believes" if effect.attempts else "has not yet tested"
                out.append(f"{believes} your Mental Illusion: "
                           f"{illusion_named(effect.illusion).shows}")
    return out


def identity_line(combatant) -> str | None:
    """Which identity he is in, for a character the question matters to.

    Only a character who bought something Only In Alternate Identity (HD's
    ``OIHID``, 6E1 p.388) has an identity worth naming: those purchases
    work in one of them only, and `combat_stats` reads them through
    ``state.in_hero_id``. A costume is a thing you see.
    """
    from kirby_cost.model.modifiers import has_modifier

    bound = [p for p in _walk_powers(combatant) if has_modifier(p, "OIHID")]
    if not bound:
        return None
    where = "in his Hero identity" if combatant.state.in_hero_id else "out of his Hero identity"
    return (f"{where}; {len(bound)} of his purchases work only in it "
            f"(Only In Alternate Identity, 6E1 p.388)")


def sheet_lines(combatant) -> list[str]:
    """What the character sheet says about him that the rules read: his
    powers by name, his reductions, and the texts of his Triggers and
    Limited Powers."""
    out: list[str] = []
    identity = identity_line(combatant)
    if identity:
        out.append(identity)
    names = power_names(combatant)
    if names:
        shown = names[:MAX_POWER_NAMES]
        more = len(names) - len(shown)
        out.append("powers: " + ", ".join(shown) + (f", +{more} more" if more > 0 else ""))
    red = reductions(combatant)
    if red:
        out.append("; ".join(red))
    triggers = trigger_conditions(combatant)
    if triggers:
        out.append("Triggered: " + _capped(triggers, MAX_LISTED))
    limited = limited_powers(combatant)
    if limited:
        out.append("Limited Power: " + _capped(limited, MAX_LISTED))
    return out


def health_words(session, combatant) -> list[str]:
    """The health rung and the visible conditions.

    The rung is `health.classify_health` --- this engine's own half-STUN
    and quarter-STUN judgement, stated once there and read by every
    consumer, the narrator and the tactics included. A page that computed
    its own would be the seventh copy that module exists to prevent.
    """
    from kirby_combat.health import classify_health

    words = [classify_health(combatant)]
    if session is not None:
        words.extend(_status_words(session, combatant.id))
    return words


def detail_lines(situation: "PhaseSituation", combatant, *,
                 complications: bool) -> list[str]:
    """Everything below the head line for one perceived combatant.

    ``complications`` is False for the actor, whose own section ("What
    drives you") already lists them in full.
    """
    session = situation.session
    lines = [stat_line(combatant), "condition: " + ", ".join(health_words(session, combatant))]
    lines.extend(condition_lines(session, combatant, viewer_id=situation.actor.id))
    lines.extend(sheet_lines(combatant))
    if complications:
        comps = complication_lines(combatant)
        if comps:
            lines.append("complications: " + _capped(comps, MAX_LISTED))
    return lines


# ─────────────────────────────────────────────────────────────────────────
# The actor's own situation
# ─────────────────────────────────────────────────────────────────────────

def order_lines(situation: "PhaseSituation") -> list[str]:
    """The Mind Control order the actor is obeying, and what it does to
    his menu.

    WHY THE PAGE SAYS SO. The engine bends his Phase to the order
    (`mental/continuing.obey`): under ``spare`` the controller's side drops
    off his list of enemies, under ``turn`` his own side becomes it, under
    ``withdraw`` the menu is cut to what fleeing allows (6E1 p.256). A
    reader shown that menu with no reason for it sees a fight that has
    stopped making sense.

    RULING: the page is the player's, not the character's. 6E1 p.255 says
    the target "won't know he's experiencing Mind Control until he succeeds
    with a Breakout Roll" --- the CHARACTER does not know. The player at a
    table is told the command his character must carry out, and 6E1 p.258
    has him choose how: "he has to fight as effectively as he does when
    he's under his own control". This is that telling, and no more: it
    names the order and its effect, and it does not hand the choice to the
    controller.

    CORRECTED FROM THE OLD PAGE, which told its reader "This combatant is
    YOUR PUPPET ... as controller you may target either side" and graded
    the instruction by degree (ego_push / simple / contrary / violent).
    The engine since 0.21 gives Mind Control an ORDER chosen when it lands,
    obeyed after a failed Breakout Roll (6E1 p.258), and the victim keeps
    his own chooser. A page telling him to act as the controller would
    describe a rule the engine does not run.
    """
    session = situation.session
    if session is None:
        return []
    from kirby_combat.mental.continuing import mind_control_orders

    out: list[str] = []
    for effect in mind_control_orders(session, situation.actor.id):
        controller = session.combatants.get(effect.attacker_id)
        who = _name(controller) if controller is not None else effect.attacker_id
        if effect.order == "spare":
            out.append(
                f"You are under orders (Mind Control, 6E1 p.256): leave {who} "
                f"and his side alone. Nobody on that side is listed as your enemy."
            )
        elif effect.order == "turn":
            out.append(
                "You are under orders (Mind Control, 6E1 p.256): attack your own "
                "side. Your side-mates are listed as your enemies, and you have no allies."
            )
        elif effect.order == "withdraw":
            out.append(
                "You are under orders (Mind Control, 6E1 p.256): flee the combat. "
                "Nothing that attacks anybody is on your menu."
            )
        else:
            raise ValueError(
                f"Mind Control order {effect.order!r} has no wording on the page; "
                f"add it to brief_detail.order_lines"
            )
    return out


#: Metres within which a hazard zone is worth a warning even when you are
#: not in it: the old page's figure, and roughly one Phase of Running.
HAZARD_NEAR_M = 10.0


def warning_lines(situation: "PhaseSituation") -> list[str]:
    """The two conditions the old page put in capitals: your senses are
    Flashed, and deep water you cannot survive is underfoot or near.

    Facts, not instructions. The old Flash warning went on to say "press a
    melee fight ... or wait to recover"; that is a reader's call, and the
    rules part --- you perceive nothing through that group --- is what is
    kept.
    """
    session = situation.session
    if session is None:
        return []
    from kirby_combat.actions.flash import Flash

    out: list[str] = []
    actor = situation.actor
    _, flashed = Flash.is_flashed(session, actor.id)
    for group, segments in sorted(flashed.items()):
        out.append(
            f"You are Flashed in the {group.title()} Group for {segments} more "
            f"Segment{'s' if segments != 1 else ''} (6E1 p.228): you perceive "
            f"nothing through it, and an opponent you cannot perceive another way "
            f"carries 6E2 p.9's penalties."
        )
    out.extend(_drowning(session, actor))
    return out


def _drowning(session, actor) -> list[str]:
    """Deep water the actor is in or near and cannot survive.

    A suffocation zone is decided by `construct_effects.resolve_construct_effect`:
    Life Support's Self-Contained Breathing is immune and a swimmer treads
    water, so only a man with neither is warned --- the same test, asked of
    the same two methods.
    """
    scene = getattr(session, "scene", None)
    if scene is None:
        return []
    from kirby_world.construct import constructs_containing
    from kirby_world.occupancy import position_of

    here = position_of(scene, actor.id)
    if here is None:
        return []
    zones = [c for c in (getattr(scene, "constructs", None) or [])
             if c.kind == "hazard_zone" and c.effect is not None
             and c.effect.kind == "suffocation"]
    if not zones:
        return []
    if actor.has_self_contained_breathing() or actor.can_swim():
        return []
    inside = {id(c) for c in constructs_containing(here, zones)}
    out: list[str] = []
    for zone in zones:
        if id(zone) in inside:
            where = "you are in it"
        else:
            poly = zone.polygon_xy or []
            if not poly:
                continue
            cx = sum(p[0] for p in poly) / len(poly)
            cy = sum(p[1] for p in poly) / len(poly)
            d = ((here.x - cx) ** 2 + (here.y - cy) ** 2) ** 0.5
            if d > HAZARD_NEAR_M:
                continue
            where = f"{d:.0f}m away"
        out.append(f"Deep water ({zone.obj_id}): {where}. You cannot swim and you "
                   f"need to breathe.")
    return out


# ─────────────────────────────────────────────────────────────────────────
# Reach, elevation and the movement that closes
# ─────────────────────────────────────────────────────────────────────────

def reach_lines(situation: "PhaseSituation", seen: dict[str, Sighting]) -> list[str]:
    """Per perceived enemy: within reach, a half-move away, or neither ---
    and when neither, how far up or down he is and which of your movement
    modes reaches him this Phase.

    Reach is the engine's (`combat_stats().reach_m`, 6E2 p.56 plus
    Stretching) and the band is `within_reach`, the question the melee
    gate itself asks. A movement mode is named when `reach.closes_on` says
    a full combat move by it ENDS within his reach (the landing held to the
    reach, not just "the place lets him go there"), so the page never names
    a mode that arrives out of reach.
    """
    session = situation.session
    scene = getattr(session, "scene", None) if session is not None else None
    if scene is None:
        return []
    from kirby_combat.actions.reach import within_reach
    from kirby_combat.enumeration import is_down
    from kirby_combat.reach import closes_on
    from kirby_world.geometry import distance_3d
    from kirby_world.occupancy import position_of

    actor = situation.actor
    here = position_of(scene, actor.id)
    if here is None:
        return []
    reach = float(actor.combat_stats().reach_m)
    modes = {}
    for cap in actor.movement_view():
        if cap.combat_m > modes.get(cap.mode, 0.0):
            modes[cap.mode] = float(cap.combat_m)
    half_run = modes.get("running", 0.0) / 2.0

    out: list[str] = []
    for enemy in situation.enemies:
        if is_down(enemy) or not seen[enemy.id].perceived:
            continue
        there = position_of(scene, enemy.id)
        if there is None:
            continue
        d = distance_3d(here, there)
        verdict = within_reach(d, reach)
        name = _name(enemy)
        if verdict.in_reach:
            out.append(f"{name}: {d:.1f}m, within your {reach:.0f}m reach")
            continue
        if half_run >= verdict.shortfall_m:
            out.append(f"{name}: {d:.1f}m; a half-move of Running ({half_run:.0f}m) "
                       f"brings him within reach")
            continue
        dz = there.z - here.z
        elev = (f", {dz:.0f}m above you" if dz >= 1.0
                else f", {-dz:.0f}m below you" if dz <= -1.0 else "")
        reaching = []
        for mode, metres in sorted(modes.items(), key=lambda kv: kv[1]):
            if mode == "running":
                continue
            if closes_on(scene, actor.id, enemy.id, mode=mode, budget_m=metres,
                         reach_m=reach, session=session):
                reaching.append(f"{mode.title()} ({metres:.0f}m)")
        if reaching:
            out.append(f"{name}: {d:.1f}m{elev}; Running does not close, "
                       f"{' or '.join(reaching)} reaches him this Phase")
        else:
            out.append(f"{name}: {d:.1f}m{elev}; none of your movement brings "
                       f"you within reach to strike him this Phase")
    return out


# ─────────────────────────────────────────────────────────────────────────
# The matchup
# ─────────────────────────────────────────────────────────────────────────

#: The average of one d6 (STUN per die of a normal attack). A blunt measure
#: of a hit, the same one `enumeration._is_fragile_vs` uses, so the facts on
#: the page are the ones the defensive-reposition offer was decided on.
_STUN_PER_DIE = 3.5


def matchup_lines(situation: "PhaseSituation", seen: dict[str, Sighting]) -> list[str]:
    """Speed and toughness against the most dangerous perceived enemy.

    The old page drew two conclusions from these numbers: "kite and
    grapple" for a faster fighter one hit could ruin, "close and trade" for
    a slower one who could not be hurt. The conclusions were advice and
    stay out; the numbers they were drawn from are facts and are here ---
    who acts more often, what each side's heaviest attack averages through
    the other's worst defense, and what share of a STUN track that is.
    Shown only when one of the two old asymmetries holds, as before, so an
    even fight carries no line.
    """
    from kirby_combat.enumeration import _biggest_attack_dice, _is_fragile_vs, is_down

    actor = situation.actor
    candidates = [e for e in situation.enemies
                  if not is_down(e) and seen[e.id].perceived]
    if not candidates:
        return []
    enemy = max(candidates, key=_biggest_attack_dice)
    a, e = actor.combat_stats(), enemy.combat_stats()
    a_def = min(a.pd + a.rpd, a.ed + a.red)
    e_def = min(e.pd + e.rpd, e.ed + e.red)
    a_stun = max(1, int(a.max_stun))
    e_net = max(0.0, _biggest_attack_dice(enemy) * _STUN_PER_DIE - a_def)
    a_net = max(0.0, _biggest_attack_dice(actor) * _STUN_PER_DIE - e_def)
    slower = a.spd < e.spd or (a.spd == e.spd and a.dex < e.dex)
    name = _name(enemy)

    if _is_fragile_vs(actor, enemy):
        tools = []
        try:
            maneuvers = list(actor.maneuver_view())
        except AttributeError:
            maneuvers = []
        dodges = [m.name for m in maneuvers if getattr(m, "is_dodge", False)]
        throws = [m.name for m in maneuvers if getattr(m, "target_falls", False)]
        if dodges:
            tools.append(f"a Dodge ({', '.join(dodges)})")
        if throws:
            tools.append(f"a throw ({', '.join(throws)})")
        return [
            f"{name} acts less often than you (SPD {e.spd} to your {a.spd}); "
            f"his heaviest attack averages about {e_net:.0f} STUN through your "
            f"worst defense of {a_def}, {100 * e_net / a_stun:.0f}% of your "
            f"{a_stun} STUN in one hit. You have {' and '.join(tools)}."
        ]
    if slower and (e_net / a_stun) < 0.18 and a_net > 0:
        return [
            f"{name} acts at least as often as you (SPD {e.spd} to your {a.spd}); "
            f"his heaviest attack averages about {e_net:.0f} of your {a_stun} STUN "
            f"through your defense, and yours about {a_net:.0f} through his."
        ]
    return []


# ─────────────────────────────────────────────────────────────────────────
# Frameworks
# ─────────────────────────────────────────────────────────────────────────

_FRAMEWORK_KINDS = {
    "multipower": ("Multipower", "reserve"),
    "elemental_control": ("Elemental Control", "pool"),
    "vpp": ("Variable Power Pool", "pool"),
}


def framework_lines(situation: "PhaseSituation") -> list[str]:
    """The actor's frameworks: reserve or pool, each slot with its cost and
    whether it is fixed or variable, and the attack a slot fires --- its
    dice and, for an NND, the defense that stops it (6E1 p.328).

    For an opened Multipower (6E1 p.404-406): one line on what fixed and
    variable mean, the reserve in use and free, what each slot does at the
    points it holds now, the presets the re-split (or opening) offer carries
    with what each buys --- each named by the WHOLE id that takes it
    (`loop.chooser.complete_choice`), in the menu's ``[id] name: effect``
    form, because the offer's bare id is not an answer and a model copies
    the id it is shown --- and any standing split of the player's that no longer fits
    the build (spec §5.5a), with the rule it breaks.

    Switching slots and rebuilding a pool are named only when the menu
    offers them, because an offer that is not on the menu is not a fact
    about this Phase.
    """
    from kirby_combat.framework import share_of, slot_points_for
    from kirby_combat.loop.chooser import complete_choice
    from kirby_combat.loop.run import OPENING_KIND
    from kirby_combat.split_menu import slot_display, standing_refusals

    actor = situation.actor
    views = list(getattr(actor, "framework_view", lambda: [])() or [])
    if not views:
        return []
    offers = {a.choice.framework_id: a for a in situation.menu
              if a.kind in ("reallocate", OPENING_KIND) and a.choice is not None}
    out: list[str] = []
    for fw in views:
        label, unit = _FRAMEWORK_KINDS.get(fw.kind, (fw.kind.replace("_", " ").title(), "pool"))
        points = slot_points_for(actor, fw.framework_id) if fw.kind == "multipower" else None
        out.append(f"{fw.name} ({label}, {fw.reserve_or_pool}-point {unit}):")
        if points is not None:
            # This framework only (`priced_framework`), so another one's
            # ladder cannot break the page.
            pfw = actor.priced_framework(fw.framework_id)
            used = sum(points.values())
            free = max(0, int(fw.reserve_or_pool or 0) - used)
            out.append(f"  {used} of {fw.reserve_or_pool} points in use, {free} free")
            out.append("  A fixed slot draws its full Active Points or nothing; a "
                       "variable slot takes any share from 0 to its Active "
                       "Points and does as much as that buys (6E1 p.404-405).")
        if not fw.slots:
            out.append("  nothing in it yet")
        for slot in fw.slots:
            bits = [f"{slot.active_points} AP", "variable" if slot.variable else "fixed"]
            # Every attack the slot makes (a Compound slot makes all its
            # parts' at once, 6E1 p.121), each named when there are several.
            for atk in slot.attacks:
                dice = f"{atk.damage_dice}{'½' if atk.half_die else ''}d6"
                if atk.plus_one:
                    dice += "+1"
                kind = "killing" if atk.damage_type == "killing" else "normal"
                named = f"{atk.name} " if len(slot.attacks) > 1 else ""
                bits.append(f"{named}{dice} {kind} as bought")
                if atk.avad:
                    bits.append(f"NND, stopped only by {atk.avad_defense or 'its named defense'}")
            if points is not None:
                held = share_of(points, slot.slot_id, fw.framework_id)
                [pslot] = [s for s in pfw.slots if s.slot_id == slot.slot_id]
                bits.append(f"now {slot_display(pslot, held)} ({held} pts)"
                            if held > 0 else "off")
            out.append(f"  {slot.name}: {', '.join(bits)}")
        offer = offers.get(fw.framework_id)
        if offer is not None and offer.choice.presets:
            out.append("  Presets for the opening split:" if offer.kind == OPENING_KIND
                       else "  Presets for the re-split:")
            for preset in offer.choice.presets:
                own = ((" (his own, his usual set)" if preset.standard
                        else " (his own)") if preset.standing else "")
                out.append(f"    [{complete_choice(offer, preset.points)}] "
                           f"{preset.name}{own} → {preset.effect_text}")
        # A standing split that no longer fits, with the rule it breaks
        # (spec §5.5a): at the opening too, where it would have been a chip.
        standing = (actor.state.standing_splits.get(fw.framework_id, ())
                    if fw.kind == "multipower" else ())
        if standing:
            if points is None:
                pfw = actor.priced_framework(fw.framework_id)
            for sp, reason in standing_refusals(pfw, standing):
                out.append(f"  standing split '{sp.name}' no longer fits: {reason}")
    if any(fw.kind == "multipower" for fw in views):
        out.append("A Constant power (Darkness, Images) stops when its slot is "
                   "switched off (6E1 p.402).")
    kinds = {a.kind for a in situation.menu}
    if "reallocate" in kinds:
        out.append("Re-splitting a Multipower is on the menu (reallocate): a "
                   "Zero Phase Action, once a Phase (6E1 p.410).")
    if "reconfigure_vpp" in kinds:
        out.append("Rebuilding a pool is on the menu (reconfigure_vpp).")
    return out



def phase_time_lines(situation: "PhaseSituation") -> list[str]:
    """On his own Phase: whether this is its second half (6E2 p.20).

    Since the Half Phase economy the same Phase comes back to him after a
    Half Phase Action, with the menu cut to what fits in the rest. Said, so
    a reader knows why the menu is shorter and that he has already acted.
    """
    if getattr(situation, "out_of_turn", None) is not None or situation.session is None:
        return []
    if situation.halves_left != 1:
        return []
    from kirby_combat.action_time import phase_so_far

    done = phase_so_far(situation.session, str(situation.actor.id)).half_kinds
    if done:
        first = done[0].replace("_", " ")
        return [f"This is the second half of your Phase: you have taken a Half "
                f"Phase Action ({first}), and only what fits in a Half Phase is "
                f"offered (6E2 p.20)."]
    return ["You have only a Half Phase this Phase (6E2 p.139): only what fits "
            "in a Half Phase is offered."]


def out_of_turn_lines(situation: "PhaseSituation") -> list[str]:
    """Why he is being asked when it is NOT his Phase, and what it costs.

    `loop/reactions.py` asks a chooser two questions outside his own Phase
    --- Abort to a defence against an attack coming at him (6E2 p.23-24), or
    use his Held Action before somebody else's Phase (6E2 p.22) --- and hands
    over a `PhaseSituation` whose `out_of_turn` says which. The page said
    neither, so a reader saw "Turn 1, Segment 3" and a menu of Dodge and
    Block with nothing to say an attack was coming, from whom, or that the
    answer costs his next Phase. Facts, not advice: whether to Abort is the
    reader's call.
    """
    from kirby_combat.loop.chooser import OutOfTurnReason

    why = getattr(situation, "out_of_turn", None)
    if why is None:
        return []
    session = situation.session
    by = session.combatants.get(why.by_id) if session is not None else None
    by_name = (getattr(by, "name", None) or why.by_id) if by is not None else why.by_id
    if why.reason is OutOfTurnReason.ABORT:
        return _abort_lines(situation, why, by, by_name)
    if why.reason is OutOfTurnReason.HELD_ACTION:
        return _held_lines(situation, by_name)
    raise ValueError(f"no page for an out-of-turn question of kind {why.reason!r}")


def _abort_lines(situation, why, attacker, attacker_name: str) -> list[str]:
    from kirby_combat.enumeration import _MENTAL_ACTION_KINDS
    from kirby_combat.loop.reactions import _is_hth, usable_hold
    from kirby_combat.sense_penalties import cannot_perceive

    incoming = why.incoming
    out = [
        "OUT OF TURN: this is not your Phase. An attack is coming at you and "
        "you may Abort to a defensive Action before it is rolled (6E2 p.23-24).",
    ]
    if incoming is not None:
        power = incoming._attack_view
        what = (incoming.power_name or getattr(power, "name", None)
                or incoming.kind.replace("_", " "))
        mental = incoming.kind in _MENTAL_ACTION_KINDS
        reach = "mental" if mental else ("hand-to-hand" if _is_hth(incoming) else "ranged")
        cv_name = "OMCV" if mental else "OCV"
        # His exact CV is his sheet: shown only on a "sheet" page.
        stats = (attacker.combat_stats() if attacker is not None
                 and not page_is_judged(situation) else None)
        cv = (getattr(stats, "omcv" if mental else "ocv", None)
              if stats is not None else None)
        cv_text = f", {cv_name} {cv}" if cv is not None else ""
        out.append(f"Incoming: {attacker_name}, {what} ({incoming.kind}, "
                   f"{reach}{cv_text}).")
        if attacker is not None and situation.session is not None:
            blind = cannot_perceive(situation.session, situation.actor, attacker)
            out.append(f"You {'cannot' if blind else 'can'} perceive "
                       f"{attacker_name} with a Targeting Sense.")
    if (situation.session is not None
            and usable_hold(situation.session, situation.actor.id) is not None):
        out.append("An Abort spends your Held Action instead of your next "
                   "Phase (6E2 p.24).")
    else:
        out.append("An Abort costs your next Phase (6E2 p.23-24).")
    return out


def _held_lines(situation, by_name: str) -> list[str]:
    from kirby_combat.loop.reactions import usable_hold

    out = [
        f"OUT OF TURN: this is not your Phase. {by_name}'s Phase is about to "
        "start and you are Holding an Action, which you may use now or keep "
        "holding (6E2 p.22).",
    ]
    if situation.session is not None and situation.halves_left == 1:
        out.append("What you Hold is only a Half Phase (you took a Half Phase "
                   "Action first, 6E2 p.22): only what fits in a Half Phase is "
                   "offered.")
    held = (usable_hold(situation.session, situation.actor.id)
            if situation.session is not None else None)
    if held is not None:
        for_what = (held.for_action or held.trigger_condition or "").strip()
        if for_what:
            out.append(f"You are holding for: {for_what}")
    return out


# ── The squad, the threat and the cover ────────────────────────────────────

#: Said after an offer that carries out his fire team's order
#: (`squads.order_fit`), through `Brief.offer_summary`.
CARRIES_OUT_ORDERS = " (carries out your orders)"

#: Each defence in the plain words the page speaks in (squad tactics spec,
#: section 2: names and shown powers, no stat lines, no dice). One table, so
#: the page cannot name a defence two ways. NONE has no phrase: it is said
#: as "no defence answers it". Said as the subject of "will help".
_DEFENCE_WORDS: dict[Defence, str] = {
    Defence.DODGE: "dodging",
    Defence.BLOCK: "blocking",
    Defence.DIVE_FOR_COVER: "diving clear",
    Defence.COVER: "getting behind cover",
    Defence.SPACING: "spacing out",
    Defence.DISTANCE: "getting out of its range",
    Defence.MOVE_OUT: "moving out of it",
}


def _join(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} or {words[-1]}"


def _say_answers(answered: frozenset[Defence]) -> str:
    """What answers a threat. Dodge is named when it does NOT: the page's
    reader would otherwise reach for it first (6E1 p.321: an area is rolled
    against the target point, so his DCV plays no part)."""
    helps = [_DEFENCE_WORDS[d] for d in _DEFENCE_WORDS
             if d in answered and d is not Defence.DODGE]
    dodges = Defence.DODGE in answered
    if dodges:
        helps.insert(0, _DEFENCE_WORDS[Defence.DODGE])
    if not helps:
        return "No defence answers it."
    if dodges:
        return f"{_join(helps).capitalize()} will help."
    return f"Dodge won't help; {_join(helps)} will."


def threat_lines(situation: "PhaseSituation", picture) -> list[str]:
    """"What can hurt you": a line per power an enemy he perceives has been
    seen to use, and per enemy how many of his side that enemy can reach.
    Only seen powers (`threat_picture`), so a SHEET page tells no more than a
    judged one."""
    session = situation.session
    out: list[str] = []
    for enemy_id in dict.fromkeys(line.enemy_id for line in picture.lines):
        name = session.combatants[enemy_id].name
        for line in picture.lines:
            if line.enemy_id != enemy_id:
                continue
            said = f"{name} has shown {line.power_name}"
            if line.area_radius_m is not None:
                said += f", an area with a radius of {line.area_radius_m:g} m"
            if line.squadmates_it_would_catch is not None:
                caught = line.squadmates_it_would_catch
                said += (f"; {caught} of your squad stand inside one" if caught
                         else "; none of your squad stands inside one")
            reach = "It reaches you now." if line.can_reach_me else "It cannot reach you now."
            out.append(f"{said}. {reach} {_say_answers(line.answered_by)}")
        out.append(f"{name} can reach {picture.men_she_can_reach[enemy_id]} of your side.")
    return out


def feature_name(wall) -> str:
    """How the page names a wall or furnishing edge: its name, else its id.
    The one reading, shared by "What is around you" and "Cover"."""
    return getattr(wall, "name", None) or getattr(wall, "id", "?")


def cover_lines(situation: "PhaseSituation", picture) -> list[str]:
    """"Cover": the best spots, whether he can reach each this Phase, and
    from whom each hides him. The feature is named as "What is around you"
    names it (a furnishing's edges carry its name); that section alone gives
    the distance, the cover number and the hardness."""
    if not picture.cover:
        return []
    session = situation.session
    scene = session.scene
    names = {w.id: feature_name(w) for w in scene.walls}
    names.update({f.id: feature_name(f) for f in scene.furnishings})
    out = []
    for spot in picture.cover:
        if spot.feature_id not in names:
            raise KeyError(
                f"cover spot {spot.feature_id!r} is neither a wall nor a "
                f"furnishing of the scene; the cover and the scene disagree")
        hides = [session.combatants[i].name
                 for i, level in spot.cover_by_threat.items() if level > 0]
        reach = ("you can reach it this Phase" if spot.reachable_this_phase
                 else "you cannot reach it this Phase")
        out.append(
            f"{names[spot.feature_id]}: {reach}, hides you from "
            f"{_join(hides) if hides else 'none of them'}.")
    return out


def _say_task(session, team) -> str:
    from kirby_combat.squads import TeamTask

    task = team.task
    if task is TeamTask.FOCUS_FIRE:
        return f"focus fire on {session.combatants[team.target_id].name}"
    if task is TeamTask.CLOSE:
        return f"close on {session.combatants[team.target_id].name}"
    if task is TeamTask.TAKE_COVER:
        return "take cover and fire from there"
    if task is TeamTask.SPREAD_OUT:
        return f"keep {team.radius_m:g} m apart"
    if task is TeamTask.FLANK:
        return f"flank to ({team.position.x:g}, {team.position.y:g})"
    if task is TeamTask.HOLD:
        return "hold your action"
    if task is TeamTask.WITHDRAW:
        return "fall back"
    raise ValueError(f"no words for the task {task!r}")


def orders_lines(situation: "PhaseSituation") -> list[str]:
    """"Your orders": his squad's task for his team and his teammates by
    name. Nothing for a man in no squad (no squad is a meaning, not a gap);
    a man in one whose leader has not spoken is told so, by name."""
    from kirby_combat.squads import _latest, leader_of

    session, me = situation.session, situation.actor
    squad = getattr(me, "squad", None)
    if squad is None or session is None:
        return []
    team = situation.squad_order
    if team is not None:
        mates = [session.combatants[i].name for i in team.member_ids if i != me.id]
        rows = [f"Squad {squad}: {_say_task(session, team)}."]
        if mates:
            rows.append(f"With you: {', '.join(mates)}.")
        return rows
    leader = leader_of(session, squad, Side.of(me))
    who = session.combatants[leader].name if leader is not None else None
    if _latest(session, "SquadOrdersGiven", squad, Side.of(me)) is not None:
        return ["Your leader's orders did not name you."]
    if leader == me.id:
        return ["You lead the squad and have given no orders yet."]
    return [f"Your leader, {who}, has given no orders yet."]


# ─────────────────────────────────────────────────────────────────────────
# What is in his hands
# ─────────────────────────────────────────────────────────────────────────

_HANDS = {"right": "right hand", "left": "left hand", "both": "both hands"}


def hands_lines(situation: "PhaseSituation") -> list[str]:
    """What the actor is carrying, and where: one line, read off the fight.

    WHY. A model seat at the O.K. Corral (2026-11-28) called Ike Clanton
    "healthy and armed" with no weapon on his sheet, past a doctrine line
    that said he had nothing to shoot back with. The page gave his stats,
    his complications and the ground, and never what was in his hands.

    With grips stated (`grips`): each weapon in hand with its hand(s), each
    holstered one, each out of his hands. Without them, the weapons he has.
    No weapon and no attack: he is told he carries none. A man whose
    attacks are powers, not weapons, gets no line --- nothing to say.
    """
    from kirby_combat.grips import HOLSTERED, _purchase, grip_of, stated_grips
    from kirby_combat.weapons import accessible_foci

    actor, session = situation.actor, situation.session
    stated = stated_grips(session, actor.id) if session is not None else {}
    if stated:
        held, holstered, gone = [], [], []
        for weapon_id in stated:
            name = getattr(_purchase(actor, weapon_id), "name", None) or weapon_id
            grip = grip_of(session, actor.id, weapon_id)
            if grip == HOLSTERED:
                holstered.append(name)
            elif grip is None:
                gone.append(name)
            else:
                held.append(f"{name} ({_HANDS.get(grip, grip)})")
        line = "In hand: " + (", ".join(held) if held else "nothing") + "."
        if holstered:
            line += " Holstered: " + ", ".join(holstered) + "."
        if gone:
            line += " Out of your hands: " + ", ".join(gone) + "."
        return [line]
    weapons = [w.name for w in accessible_foci(actor)]
    if weapons:
        return ["Weapons: " + ", ".join(weapons) + "."]
    if not getattr(actor, "attacks", None):
        return ["In hand: nothing. You carry no weapon."]
    return []
