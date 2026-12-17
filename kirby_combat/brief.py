"""Brief — one Phase, written down.

WHAT THIS IS FOR. A chooser that reads text needs the Phase described:
who is acting, what shape they are in, who is standing where, and what
they may legally do. That description was the last thing keeping a fight
inside the parked kirby-api wrapper, where the equivalent builder is
160-odd lines that --- measured 2026-09-06 --- touch the database **zero**
times. It was already a pure function of engine state; only its location
was wrong.

WHY THIS IS NOT A VIOLATION OF THE ENGINE'S BOUNDARIES, which is worth
saying because two other homes were considered and rejected:

* The engine already renders itself to text and always has ---
  ``LegalAction.summary`` is a readable label, ``Tactic.narrative_summary``
  is "the one-liner shown to whatever picks one". A Brief is those, gathered
  into a page. It describes combat state and knows nothing about what reads
  it.
* ``kirby-ai`` was the obvious candidate and is the wrong one by its own
  charter, which says it owns the network hop and the policy around it ---
  and explicitly not content, rules, or rows. A description of a Phase is
  content, not transport.
* A module of its own would be one class with no second occupant.

**No word here names anything that reads a Brief**, and
``tests/test_vocabulary.py`` enforces that. The engine writes the page; who
reads it is somebody else's business. That is the same seam as ``Chooser``
--- the engine asks, and never learns what answered.

THE GROUND IS PART OF THE PHASE. A Brief that lists combatants and offers
and says nothing about where anyone is standing describes a fight in a
void. Measured 2026-09-07 on the O.K. Corral: the page mentioned no wall,
no cover and no range, so a reader could see that melee had vanished from
the menu and `move_strike` had appeared, and never know WHY --- it could
not prefer a target two metres away over one five metres off, because both
read identically, and it could not take cover behind a wagon it had no way
to know existed.

Everything needed was already computed elsewhere for the rules to use:
`distance_3d` for range, `compute_cover_level` and `cover_ocv_modifier`
for cover, `has_line_of_sight` for whether a shot is even possible. The
terrain section states those, and derives nothing of its own.

STABLE AND PARSEABLE, NOT PRETTY. Each action is listed with its
``action_id`` in brackets, because that token is what a chooser returns and
what ``validate_choice`` checks. The rest is a state line per combatant.
Formatting choices here are a view, not a rule --- a caller who wants a
different page builds one from the same objects.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from kirby_combat.enumeration import is_down
from kirby_combat.roles import classify_role
from kirby_combat.side import Side

if TYPE_CHECKING:
    from collections.abc import Sequence

    from kirby_combat.enumeration import LegalAction
    from kirby_combat.loop.chooser import PhaseSituation


def _stat(combatant, name: str, default: int = 0) -> int:
    stats = combatant.combat_stats()
    return int(getattr(stats, name, default) or default)


@dataclass(frozen=True)
class CombatantLine:
    """One combatant as a reader sees them.

    Enemy stats are shown as freely as the actor's. That is DELIBERATE and
    worth naming: the anti-metagaming line in this system is drawn by
    PERCEPTION --- an actor cannot target what it cannot perceive --- not by
    hiding numbers from whoever is choosing. Showing STUN and DCV but
    withholding, say, power names would be inconsistent rather than
    principled. The same line is why a combatant the actor cannot perceive
    at all gets his name on the page and nothing else (`Brief._combatant_block`).

    This is the HEAD of a combatant's entry. What sits under it on the
    page --- SPD, defenses, the mental numbers, health and status, what is
    being done to him, his powers by name --- is `brief_detail.detail_lines`.
    """

    combatant: object

    @property
    def name(self) -> str:
        return getattr(self.combatant, "name", None) or self.combatant.id

    @property
    def side(self) -> Side:
        return Side.of(self.combatant)

    @property
    def is_down(self) -> bool:
        return is_down(self.combatant)

    @property
    def role(self) -> str:
        return classify_role(self.combatant)

    def render(self) -> str:
        state = self.combatant.state
        bits = [
            f"STUN {state.current_stun}/{_stat(self.combatant, 'max_stun')}",
            f"BODY {state.current_body}/{_stat(self.combatant, 'max_body')}",
            f"END {state.current_end}/{_stat(self.combatant, 'max_end')}",
            f"OCV {_stat(self.combatant, 'ocv')}",
            f"DCV {_stat(self.combatant, 'dcv')}",
        ]
        line = f"{self.name} [{self.side}] {', '.join(bits)}, role={self.role}"
        return f"{line} -- DOWN" if self.is_down else line

    def __str__(self) -> str:
        return self.render()


@dataclass(frozen=True)
class EnemyBearing:
    """Where one enemy stands, relative to the actor.

    Every figure here is the SAME one the rules use --- the range that gates
    melee, the cover level that penalises a shot, the line of sight that
    decides whether the shot is possible at all. A reader weighing an offer
    and the engine resolving it quote the same numbers.
    """

    enemy_id: str
    name: str
    range_m: float | None = None
    cover_level: int = 0
    cover_ocv: int = 0
    in_line_of_sight: bool = True

    @property
    def range_ocv(self) -> int:
        """What this distance costs to hit, 6E2's Range Modifier table.

        DERIVED, never stored: it is a function of the range and nothing
        else, so it cannot drift from `range_m` the way a second field
        would. Zero when the position is unknown -- an unknown distance
        must stay unknown rather than reading as point blank.

        Quoted for the same reason `cover_ocv` is: a page that prints
        cover's price and leaves range as a bare distance asks its reader
        to know the table by heart to tell a free shot from a -6, and
        every fight this engine has run has had a reader who did not.
        A power bought with No Range Modifier (6E1 p.344) pays none of
        this; that is a property of the POWER, and the offer to use it
        says so.
        """
        from kirby_combat.tables import range_penalty

        return 0 if self.range_m is None else range_penalty(self.range_m)

    def render(self) -> str:
        if self.range_m is None:
            return f"{self.name}: position unknown"
        bits = [f"{self.range_m:.1f}m"]
        if self.range_ocv:
            bits.append(f"{self.range_ocv:+d} OCV at that range")
        if self.cover_level:
            if self.cover_ocv:
                bits.append(f"cover {self.cover_level}/4 ({self.cover_ocv:+d} OCV to hit)")
            else:
                # Hit Locations (6E2 p.43): the cover blocks the high
                # location rolls instead of costing OCV.
                from kirby_combat.resolution.hit_location import (
                    MAX_LOCATION_ROLL, ROLLS_HIDDEN_PER_COVER_LEVEL)

                blocked = MAX_LOCATION_ROLL - ROLLS_HIDDEN_PER_COVER_LEVEL * self.cover_level
                bits.append(f"cover {self.cover_level}/4 (a location roll of "
                            f"{blocked}+ hits the cover)")
        if not self.in_line_of_sight:
            bits.append("NO line of sight")
        return f"{self.name}: {', '.join(bits)}"


class Terrain:
    """The ground, as it bears on this Phase.

    Reads the Scene and reports; computes no rule of its own. A fight with
    no Scene has no terrain, and ``present`` is False --- which is a real
    answer, not an empty one: it says this fight happens nowhere in
    particular, and nothing on the page should imply otherwise.
    """

    def __init__(self, session, actor, enemies) -> None:
        self._session = session
        self._actor = actor
        self._enemies = list(enemies)

    @property
    def scene(self):
        return getattr(self._session, "scene", None) if self._session else None

    @property
    def present(self) -> bool:
        return self.scene is not None and self.position_of(self._actor.id) is not None

    def position_of(self, combatant_id: str):
        from kirby_world.occupancy import position_of

        return position_of(self.scene, combatant_id)

    @property
    def features(self) -> list:
        """Walls and obstacles, nearest first. A named thing a reader can
        aim for, hide behind, or shoot through."""
        return list(getattr(self.scene, "walls", None) or [])

    @property
    def sightings(self) -> list[str]:
        """Each feature as this actor sees it: how far, and what cover it
        would give THEM against the enemies actually present.

        A FIELD OF VIEW, NOT AN INVENTORY. Listing a wall's own
        `cover_level` says what the wall is; it does not say what it is
        worth from where you stand. A building behind you shields you from
        nobody, and its cover_level is 4 either way. So the number quoted
        is the one `cover_spots` computes for the spot beside it against
        the current threats -- the same figure the offer to move
        there quotes, and the same one the rules apply once you are behind
        it.
        """
        import math

        from kirby_world.cover import cover_spots

        from kirby_combat.brief_detail import feature_name

        from kirby_combat.loop.reactions import dive_mode
        from kirby_combat.loop.resolvers import _full_move

        here = self.position_of(self._actor.id)
        if here is None:
            return []
        threats = {
            e.id: p for e in self._enemies
            if (p := self.position_of(e.id)) is not None
        }
        # THE ONE DOOR. Cover is read from `cover_spots`, as the offer to
        # take it and the threat picture read it, so the page cannot say
        # "cover 3/4" about a place the menu would not send him. It has
        # already folded a Furnishing's edges, so a wagon is one entry; what
        # it leaves out (a wall that shields him from nobody) has no entry,
        # which is this page's "would not shield you".
        mode = dive_mode(self._session, self._actor.id)
        spots = {
            s.feature_id: s for s in cover_spots(
                self.scene, from_pos=here, threats=threats,
                reach_m=_full_move(self._actor, mode), mode=mode,
            )
        }
        # ONE THING, ONE LINE. A `Furnishing` projects its footprint into
        # four wall segments so movement and line of sight keep working,
        # and this reads `scene.walls` -- so a wagon arrived as four
        # planks at four distances, two of them saying "would not shield
        # you" because they are the far edges of the same object. A reader
        # cannot act on that, and the page is what a chooser acts on.
        #
        # Folded by `part_of`, which already means "a face of that
        # structure": nearest edge for the distance, best cover any edge
        # offers for the worth. Standing behind a wagon means standing
        # behind the side that faces the shooting.
        # ONLY THE DERIVED EDGES FOLD. A `Furnishing`'s four edges were
        # never authored --- they are one object's outline --- so they are
        # one line. A BUILDING's faces were: somebody wrote "C.S. Fly's
        # boarding house (west wall)" and "C.S. Fly's photograph gallery"
        # as separate walls because a fighter relates to them separately,
        # and folding them by `part_of` silently deleted the gallery from
        # the page. The same distinction Krackle draws in
        # `isFurnishingEdge`: an id that names a FURNISHING, not any
        # `part_of` at all.
        # THE SCENE ANSWERS THIS, so the Brief, `constructs_in` and the
        # front end cannot drift apart about what counts as one object.
        furnishing_ids = getattr(self.scene, "furnishing_ids", frozenset())
        best: dict[str, tuple] = {}
        out = []
        for wall in self.features:
            name = feature_name(wall)
            a, b = wall.segment
            mid = ((a.x + b.x) / 2.0, (a.y + b.y) / 2.0)
            distance = math.dist((here.x, here.y), mid)
            feature_id = (wall.part_of if wall.part_of in furnishing_ids
                          else wall.id)
            spot = spots.get(feature_id)
            level = max(spot.cover_by_threat.values()) if spot else 0
            worth = (
                f"would give you cover {level}/4" if level > 0
                else "would not shield you from where they are"
            )
            # HOW HARD, AND HOW MUCH. BODY alone says how much there is to
            # chew through and nothing about whether you can bite: under
            # 6E2 p.170 an object takes BODY damage reduced by its DEF, so
            # an attack that does not beat DEF never touches it. A DEF 4
            # boarding house falls to a pistol in three Phases; a DEF 8
            # bank never does, and on the old page the two read
            # IDENTICALLY. Measured at the O.K. Corral: 127 of 781
            # decisions were spent shooting buildings and nothing a reader
            # could see told them whether it was working.
            body = getattr(wall, "body", None)
            defense = getattr(wall, "def_value", None)
            hardness = ""
            if defense is not None and body is not None:
                hardness = f"; DEF {defense}, BODY {body} to break through"
            elif body is not None:
                hardness = f"; BODY {body} to break through"
            elif defense is not None:
                hardness = f"; DEF {defense}"
            line = f"{name}: {distance:.1f}m away, {worth}{hardness}"
            owner = getattr(wall, "part_of", None)
            if owner not in furnishing_ids:
                out.append(line)
                continue
            # Keep the best of the faces: more cover wins, and among equals
            # the nearer one -- which is the face a mover would actually
            # put between himself and the threat.
            prior = best.get(owner)
            if prior is None or (level, -distance) > (prior[0], -prior[1]):
                best[owner] = (level, distance, line)
        return out + [entry[2] for entry in best.values()]

    @property
    def formation(self):
        """How the enemy is arranged, or None when that is not a question.

        SWITCHABLE, because the reason this exists is to be MEASURED. Two
        Brief improvements predicted to help this week moved no decision
        at all, so a third arrives with a way to turn it off and compare
        rather than an assertion that it helps. `KIRBY_BRIEF_FORMATION=0`
        removes the line; anything else leaves it.
        """
        import os

        from kirby_combat.formation import formation_of

        if os.environ.get("KIRBY_BRIEF_FORMATION", "1") == "0":
            return None
        return formation_of([self.position_of(e.id) for e in self._enemies])

    @property
    def bearings(self) -> list[EnemyBearing]:
        from kirby_combat.resolution.line_of_sight import has_line_of_sight
        from kirby_world.cover import compute_cover_level
        from kirby_world.geometry import distance_3d

        from kirby_combat.actions.recording import cover_ocv

        here = self.position_of(self._actor.id)
        out: list[EnemyBearing] = []
        for enemy in self._enemies:
            name = getattr(enemy, "name", None) or enemy.id
            there = self.position_of(enemy.id)
            if here is None or there is None:
                out.append(EnemyBearing(enemy.id, name))
                continue
            cover = compute_cover_level(
                shooter_pos=here, target_pos=there,
                target_is_prone_or_diving=False, scene=self.scene,
            )
            out.append(EnemyBearing(
                enemy_id=enemy.id, name=name,
                range_m=distance_3d(here, there),
                cover_level=cover,
                # The cover LEVEL is 0-4; the OCV table is keyed on percent
                # covered, so the level is converted the way the rules do
                # rather than by a second table invented here.
                # With Hit Locations cover costs no OCV (6E2 p.43): it takes
                # the location rolls it hides instead (`recording.cover_ocv`).
                cover_ocv=cover_ocv(cover, template=self._session.template, target=enemy),
                in_line_of_sight=has_line_of_sight(self.scene, here, there),
            ))
        return sorted(out, key=lambda b: (b.range_m is None, b.range_m or 0.0))

    def render(self) -> str:
        if not self.present:
            return "Ground: open, featureless — no positions are being tracked."
        lines = [f"Ground: {getattr(self.scene, 'name', None) or 'unnamed'}"]
        lines.append("Where they are:")
        lines.extend(f"  {b.render()}" for b in self.bearings)
        # THE SHAPE, WHICH THE LIST ABOVE NEVER SAYS. Individual bearings
        # are exact and silent about whether one attack could catch
        # several. See `kirby_combat.formation` --- it exists because a
        # picture of this same moment told a reader "they are tightly
        # bunched together" and the page did not.
        shape = self.formation
        if shape is not None:
            lines.append(f"  {shape.render()}")
        if self.sightings:
            lines.append("What is around you:")
            lines.extend(f"  {sighting}" for sighting in self.sightings)
        return "\n".join(lines)


#: How each complication reads on the page. HD's xmlids, in the book's
#: own vocabulary (6E1 Complications).
_KINDS = {
    "PSYCHOLOGICALLIMITATION": "Psychological",
    "SOCIALLIMITATION": "Social",
    "PHYSICALLIMITATION": "Physical",
    "HUNTED": "Hunted by",
    "SUSCEPTIBILITY": "Susceptible to",
    "VULNERABILITY": "Vulnerable to",
    "DEPENDENTNPC": "Dependent NPC",
    "DEPENDENCE": "Dependent on",
    "ENRAGED": "Enraged",
    "BERSERK": "Berserk",
    "RIVALRY": "Rivalry",
    "DISTINCTIVEFEATURES": "Distinctive",
    "ACCIDENTALCHANGE": "Accidental change",
    "UNLUCK": "Unluck",
    "REPUTATION": "Reputation",
}


def _readable(xmlid: str) -> str:
    """A label for a complication this mapping has never seen.

    Never a bare string: an unlabelled line under "What drives you" reads
    as a motive whatever it actually is, which is the defect this exists
    to prevent.
    """
    return (xmlid or "Complication").replace("_", " ").title()


class Brief:
    """A written description of one Phase.

    Built from the engine's own ``PhaseSituation``, so it carries exactly
    what the actor was offered --- no more, and nothing re-derived.
    """

    def __init__(self, situation: "PhaseSituation") -> None:
        self._situation = situation
        #: The enemies he perceives, once asked (`_carries_out`).
        self._perceived: list | None = None

    @property
    def doctrine(self) -> list[str]:
        """The tactics that apply here, best first, in their own words.

        THE ADVICE WAS WRITTEN AND NEVER DELIVERED. Every tactic carries a
        `narrative_summary`; `Tactic`'s docstring calls it "the tactic
        listing a chooser sees" and the field's own comment says
        "one-liner shown to whatever picks one". They are written in the
        second person, addressed to whoever is deciding --- "You are
        injured, get behind cover NOW". Nothing rendered them. The only
        consumer a tactic ever had was `TacticChooser`, which reads
        `plan.steps[0].kind` and throws the prose away.

        So a reader that decides by reading was shown the map, the enemies
        and seventy offers, and never the paragraph written to tell it
        what to do.

        THIS ADVISES; IT DOES NOT DECIDE. The menu is not reordered, not
        filtered, and nothing here says the doctrine is correct --- a
        tactic is judgement, and `Basis` already records which ones the
        book actually advises. Each line names the action kind its first
        step wants, so the advice can be acted on rather than admired.
        """
        from kirby_combat.tactics.library import tactics_for

        try:
            situation = self._situation.tactical_situation()
        except Exception:
            return []

        # ONLY WHAT IS ON THE MENU. Advice pointing at an action the
        # actor cannot take this Phase is worse than no advice: it reads
        # as an instruction and cannot be followed. `dodge_under_fire`
        # and `abort_to_block` both name `kind="wait"`, which is not an
        # action kind at all, so both would otherwise head this list with
        # something unfindable. `TacticChooser` applies the same rule by
        # falling through such a tactic; this is that rule, said in prose.
        offered = {a.kind for a in self.menu}

        out: list[str] = []
        for tactic in tactics_for(situation):
            try:
                plan = tactic.execute(situation)
            except Exception:
                continue
            if not plan.steps:
                continue
            kind = plan.steps[0].kind
            if kind not in offered:
                continue
            summary = " ".join((tactic.narrative_summary or "").split())
            if not summary:
                continue
            # AND WHY FOR HIM. The summary is the tactic's general advice;
            # the plan's rationale is what it worked out for THIS man ("Not
            # Brave: he ducks", "he has nothing to shoot back with"). With
            # only the summary on the page a model reasoned past both:
            # Claiborne stood and Ike called himself armed (2026-11-27).
            why = " ".join((getattr(plan, "rationale", "") or "").split())
            line = f"{tactic.name} -> {kind}: {summary}"
            if why:
                line += f" For you: {why}"
            out.append(line)
        return out

    @property
    def actor(self) -> CombatantLine:
        return CombatantLine(self._situation.actor)

    @property
    def allies(self) -> list[CombatantLine]:
        return [CombatantLine(c) for c in self._situation.allies]

    @property
    def enemies(self) -> list[CombatantLine]:
        return [CombatantLine(c) for c in self._situation.enemies]

    @property
    def terrain(self) -> Terrain:
        """The ground, as it bears on this Phase."""
        return Terrain(self._situation.session, self._situation.actor,
                       self._situation.enemies)

    @property
    def drives(self) -> list[str]:
        """What this fighter will and will not do.

        A Brief listed the actor, the allies, the enemies, the ground, the
        doctrine and the menu, and never once said what the man WANTED. A
        reader got a complete tactical picture with the motive cut out of
        it and was then asked to choose --- so "sensible" could only ever
        mean "legal". That is the whole of Virgil Earp shooting the
        Harwood House: nothing on his page said he was a marshal whose
        business was the Cowboys, and the house was the first thing he was
        allowed to hit.

        HERO ALREADY HAS THIS AND IT IS NOT A NEW SUBSYSTEM. Psychological
        Complications are exactly a character's standing goals and
        refusals --- "Code Against Killing", "Overconfidence", "Protective
        Of Innocents" --- bought on the sheet and, per 6E2 p.136, severe
        enough that an attack playing to one is worth Presence dice.
        `complications_of` has read them since the loop learned to fill
        `Situation.actor_complications`; two tactics look at them and the
        page showed them to nobody.

        Severity travels with the text, because "Code Against Killing
        (Total)" and a Moderate reluctance are different instructions and
        the book already grades them on these rungs.
        """
        from kirby_combat.complications import complications_of

        out = []
        # A HUNTER IS NOT A MOTIVE. Measured on the corral: Billy
        # Clanton's page read "What drives you: Gunfighter / Law
        # Enforcement". "Law Enforcement" is who HUNTS him, and a reader
        # told that was a drive would conclude the Cowboy is motivated by
        # the marshals. `complications_of` returns every kind there is, so
        # each line says which kind it is.
        for comp in complications_of(self._situation.actor) or []:
            # `name` FIRST: `complications_of` fills it with the raw's
            # `input` -- the text a player actually wrote ("Code Against
            # Killing") -- and falls back to the alias only when there is
            # none. The alias alone is the generic "Psychological
            # Complication", which says nothing to anybody.
            text = (getattr(comp, "name", "") or getattr(comp, "alias", "")
                    or getattr(comp, "notes", "")).strip()
            if not text:
                continue
            severity = (getattr(comp, "adders", None) or {}).get("INTENSITY")
            if severity:
                text = f"{text} ({severity.title()})"
            out.append(f"{_KINDS.get(comp.xmlid, _readable(comp.xmlid))}: {text}")
        return out

    @property
    def menu(self) -> list["LegalAction"]:
        """The offers in READING order: `PhaseSituation.ordered_menu`,
        scenery last.

        The page listed `situation.menu` raw while both shipped choosers
        read `ordered_menu`, so the one reader that decides by reading was
        the one still handed six wall attacks before the first man --- the
        exact order `ordered_menu` was written to undo. Same set, same
        ids; only the order a reader meets them in.
        """
        return list(self._situation.ordered_menu)

    @property
    def sightings(self):
        """What the actor perceives of each enemy, as the menu's gate does.
        See `kirby_combat.brief_detail.sightings`."""
        from kirby_combat.brief_detail import sightings

        return sightings(self._situation)

    @property
    def judged(self) -> bool:
        """Whether this page describes enemies as a fighter JUDGES them
        (`CombatTemplate.page_knowledge`), not from their sheets. The
        template is the session's; a page with no session has no template
        to say, and that is an error, not a guess; but with no enemies there
        is nothing to describe either way, so a sessionless page of a man
        alone (a stub in a unit test) is left as it was."""
        from kirby_combat.brief_detail import page_is_judged

        return page_is_judged(self._situation)

    def offer_summary(self, action) -> str:
        """The text this page shows for an offer: the judged summary (no
        DCV, no to-hit number) on a judged page where the offer has one,
        else its sheet `summary`. The one place that choice is made;
        `render` and any consumer labelling options go through it.

        An offer that carries out his fire team's order (`squads.order_fit`)
        ends with `brief_detail.CARRIES_OUT_ORDERS`, on a SHEET page too:
        the order is his own, not a fact about an enemy."""
        from kirby_combat.brief_detail import CARRIES_OUT_ORDERS

        text = (action.judged_summary if self.judged and action.judged_summary
                else action.summary)
        return text + (CARRIES_OUT_ORDERS if self._carries_out(action) else "")

    def _carries_out(self, action) -> bool:
        """Whether ``action`` carries out his order. The enemies he perceives
        are worked out once for the page (`order_fit` would otherwise ask
        `sightings` for every offer)."""
        from kirby_combat.squads import _perceived, order_fit

        situation = self._situation
        if situation.session is None or getattr(situation.actor, "squad", None) is None:
            return False
        if situation.squad_order is None:
            return False
        if self._perceived is None:
            self._perceived = _perceived(situation)
        return order_fit(situation, action, perceived=self._perceived)

    def _enemy_block(self, line: CombatantLine) -> list[str]:
        """An enemy as the actor can judge him: looks, what he has been seen
        to do, how hits on him landed, and no sheet number. See
        `kirby_combat.judgement`."""
        from kirby_combat.judgement import judge_enemy, render_judgement

        return render_judgement(judge_enemy(self._situation, line.combatant))

    def _combatant_block(self, line: CombatantLine, seen, *, actor: bool) -> list[str]:
        """A combatant's head line and, below it, his detail.

        An enemy the actor cannot perceive is named and no more: his
        condition is something you learn by looking. See
        `kirby_combat.brief_detail`.
        """
        from kirby_combat.brief_detail import detail_lines

        sighting = seen.get(line.combatant.id) if seen is not None else None
        if sighting is not None and not sighting.perceived:
            return [f"{line.name} [{line.side}]: you cannot perceive him"]
        detail = detail_lines(self._situation, line.combatant, complications=not actor)
        return [line.render(), *(f"    {d}" for d in detail)]

    @property
    def action_ids(self) -> list[str]:
        """The tokens a chooser may return. ``validate_choice`` checks
        against exactly this list."""
        return [a.action_id for a in self.menu]

    def render(
        self, *, doctrine: bool | None = None,
        extra_doctrine: "Sequence[str]" = (),
        extra_drives: "Sequence[str]" = (),
    ) -> str:
        """The page, as one string.

        `doctrine` decides whether the section of ranked advice is on it.
        `None` means the caller has no opinion and it is shown. This is a
        property of the READER --- measured, the hint narrows a capable
        model and holds a local one together, so a seat carries the
        answer the way it carries `vision`.

        `extra_doctrine` is advice from OUTSIDE the engine --- a caller's
        plan for this fight --- appended after the engine's own lines,
        under the same heading and at the same indent. It enters the page
        HERE, through the one method that builds the page, so a caller
        that wants a line on the brief does not have to assemble a second
        brief of its own around this one; the moment it does, the two
        pages differ in everything except the part that was copied.

        It is advice, so it is governed by the same suppression as the
        advice this engine wrote: a suppressed section is empty of
        extras too (see below --- the override can only ever REMOVE, or
        an A/B arm stops being an arm). With extras and no doctrine of
        its own, the section opens with the extras alone.

        `extra_drives` are lines from outside the engine about WHO this
        character is --- what their published write-up or the GM's notes
        say they want and will not do --- printed under "What drives you"
        after the complications. They are part of the drives, NOT advice:
        the doctrine switch never removes them and they never appear in
        the doctrine section. With no complications, they open the section
        themselves. Blank lines are dropped.
        """
        from kirby_combat import brief_detail as detail

        situation = self._situation
        seen = self.sightings
        you = self._combatant_block(self.actor, None, actor=True)
        lines = [
            f"Turn {situation.turn}, Segment {situation.segment}.",
            "",
            f"YOU control: {you[0]}",
            *you[1:],
            # WHAT HE IS CARRYING (`brief_detail.hands_lines`).
            *(f"    {h}" for h in detail.hands_lines(situation)),
        ]

        # ASKED OUTSIDE HIS OWN PHASE (an Abort, or a Held Action), said
        # first: everything below reads differently when it is somebody
        # else's Phase. See `brief_detail.out_of_turn_lines`.
        out_of_turn = (detail.out_of_turn_lines(situation)
                       or detail.phase_time_lines(situation))
        if out_of_turn:
            lines.append("")
            lines.extend(out_of_turn)

        # WHY HIS MENU IS WHAT IT IS, and what will bite him, before anything
        # else about the fight. See `brief_detail.order_lines` for the ruling.
        heads_up = [*detail.order_lines(situation), *detail.warning_lines(situation)]
        if heads_up:
            lines.append("")
            lines.extend(heads_up)

        # WHAT HIS OWN LAST ACTIONS DID, as he saw them: facts, never advice
        # (`own_record`; combat-decisions spec Phase 7's feedback).
        from kirby_combat.own_record import own_record_lines

        record = own_record_lines(situation)
        if record:
            lines.append("")
            lines.append("What your last actions did:")
            lines.extend(f"  {row}" for row in record)

        if self.allies:
            lines.append("")
            lines.append("Allies:")
            for ally in self.allies:
                lines.extend(f"  {row}" for row in
                             self._combatant_block(ally, seen, actor=False))

        lines.append("")
        lines.append("Enemies:" if self.enemies else "Enemies: none standing.")
        judged = self.judged
        for enemy in self.enemies:
            rows = (self._enemy_block(enemy) if judged else
                    self._combatant_block(enemy, seen, actor=False))
            lines.extend(f"  {row}" for row in rows)

        # A TRUCE (`truce`, ruling 2026-11-30): who is no longer his enemy,
        # and who has called one to him.
        if situation.session is not None:
            from kirby_combat.truce import truce_lines

            said = truce_lines(situation.session, situation.actor)
            if said:
                lines.append("")
                lines.append("Truce:")
                lines.extend(f"  {row}" for row in said)

        lines.append("")
        lines.append(self.terrain.render())

        # NO HEADING OVER NOTHING, for each of these: most Phases have no
        # unseen enemy, no decisive matchup and no framework.
        for heading, rows in (
            ("Reaching them:", detail.reach_lines(situation, seen)),
            ("What you perceive:", detail.perception_lines(situation, seen)),
            # His defences and his speed are his sheet: under a judged page
            # the matchup estimate (STUN through HIS PD) is not on it.
            ("The matchup:", [] if judged else detail.matchup_lines(situation, seen)),
            ("Frameworks:", detail.framework_lines(situation)),
        ):
            if rows:
                lines.append("")
                lines.append(heading)
                lines.extend(f"  {row}" for row in rows)

        # WHAT BEARS ON HIM, in the engine's judged voice: names and shown
        # powers, no numbers. Read from the threat picture and the squad, so
        # a SHEET page shows them too and they hold only powers already seen.
        # "Cover" is the best-three view with reach and whom each spot hides
        # him from; "What is around you" above stays the field of view and
        # is the one place a feature's distance, cover number and hardness
        # are given, so no figure is said twice.
        if situation.session is not None:
            from kirby_combat.threat_picture import threat_picture

            picture = threat_picture(situation)
            for heading, rows in (
                ("What can hurt you:", detail.threat_lines(situation, picture)),
                ("Cover:", detail.cover_lines(situation, picture)),
                ("Your orders:", detail.orders_lines(situation)),
            ):
                if rows:
                    lines.append("")
                    lines.append(heading)
                    lines.extend(f"  {row}" for row in rows)

        # WHAT THE GM HAS RULED, verbatim, about anyone in the fight: the
        # table's facts are everybody's (`rulings.ruling_lines`).
        if situation.session is not None:
            from kirby_combat.rulings import ruling_lines

            rulings = ruling_lines(situation.session)
            if rulings:
                lines.append("")
                lines.append("GM rulings:")
                lines.extend(f"  {row}" for row in rulings)

        # HIS TALENTS THAT ADD NOTHING AS THINGS STAND, and why: the dice
        # above are what he rolls, and this says what they leave out.
        if situation.session is not None:
            from kirby_combat.talents.dc_talents import dc_talent_notes

            notes = dc_talent_notes(situation.session, situation.actor.id)
            if notes:
                lines.append("")
                lines.append("Your Talents that add nothing now:")
                lines.extend(f"  {row}" for row in notes)

        # WHAT THE SIDE WANTS, which is not the same as what the man
        # wants. See `Side.objective`.
        objective = getattr(getattr(self._situation.actor, "side", None),
                            "objective", None)
        if objective:
            lines.append("")
            lines.append(f"What your side is trying to do: {objective}")

        # NO HEADING OVER NOTHING. Most combatants carry no complications,
        # and an empty section is noise on a page something pays by the
        # token to read.
        drives = [*self.drives, *(d for d in extra_drives if str(d).strip())]
        if drives:
            lines.append("")
            lines.append("What drives you:")
            lines.extend(f"  {drive}" for drive in drives)

        import os as _os

        # KIRBY_BRIEF_NO_DOCTRINE is the measurement harness's global
        # override, and it can only ever REMOVE. A switch that could also
        # put the section back would make every A/B arm depend on which
        # seat answered, which is the one thing an arm must not do.
        suppressed = bool(_os.environ.get("KIRBY_BRIEF_NO_DOCTRINE"))
        # The caller's extra lines are advice too, and are suppressed by
        # the same switch for the same reason: an arm that removes the
        # engine's doctrine but keeps somebody else's plan has not
        # removed the doctrine.
        lines_of_doctrine = ([] if suppressed or doctrine is False
                             else [*self.doctrine, *extra_doctrine])
        if lines_of_doctrine:
            lines.append("")
            lines.append("What your doctrine says, best first:")
            lines.extend(f"  {line}" for line in lines_of_doctrine)

        # WHAT A GATE TOOK OFF HIS MENU, and why, just above the menu: a
        # reader who wonders where an attack went is told, and is not
        # offered it (`PhaseSituation.withheld`).
        if situation.withheld:
            lines.append("")
            lines.append("Not on your menu:")
            lines.extend(f"  {w.reason}" for w in situation.withheld)

        lines.append("")
        lines.append(f"Legal actions this Phase ({len(self.menu)}):")
        # The action_id is bracketed because it is the token a chooser
        # returns; the summary is for the reader, the id is the contract.
        # A judged page prints the summary that leaves out his DCV and the
        # number it gives away (`LegalAction.judged_summary`).
        lines.extend(f"  [{a.action_id}] {self.offer_summary(a)}"
                     for a in self.menu)
        return "\n".join(lines)

    def __str__(self) -> str:
        return self.render()

    def __len__(self) -> int:
        """How many actions were offered."""
        return len(self.menu)
