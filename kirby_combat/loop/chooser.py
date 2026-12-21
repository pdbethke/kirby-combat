"""The seat — the one thing in a fight the engine does not decide.

Everything else about a Phase is a rule and belongs here: who has a Phase in
this Segment (6E2 p.16), who among them acts first (6E2 p.19), what they
may legally do (``enumerate_actions``), what that does when they do it, and
whether the fight is over (6E2 p.106-107). What remains is the choice, and the
engine takes that from a ``Chooser``.

A ``Chooser`` is synchronous and performs no I/O. Anything that consults a
model is a chooser implemented OUTSIDE this package --- in ``kirby-ai``, or
in the consumer --- and the engine never learns what is on the other end of
the protocol. That separation is structural rather than a convention:
``tests/test_vocabulary.py`` forbids this repo from naming such a thing even
in a comment.

TWO CHOOSERS SHIP HERE, both pure and both deterministic:

* ``FirstLegalChooser`` takes the first offer in menu order. It exists to
  make the loop testable --- a fight has to be drivable without anything
  clever in the seat --- and is explicitly not a tactic.
* ``TacticChooser`` classifies the actor with ``classify_role`` and takes
  its doctrine from ``tactics_for``. This is what makes the shipped role and
  tactic work load-bearing rather than advisory: doctrine that nothing ever
  consults is documentation.

A CHOICE OUTSIDE THE MENU IS AN ERROR. ``choose`` returns an ``action_id``
that must appear in the menu it was given. Returning anything else raises
``InvalidChoice`` at the seat rather than failing three frames deeper in a
resolver, or --- worse --- being quietly dropped, which is how a fight ends
up spending phases doing nothing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from kirby_combat.ammunition import CLIP_MOVES
from kirby_combat.enumeration import LegalAction
from kirby_combat.roles import classify_role
from kirby_combat.complications import complications_of
from kirby_combat.tactics.base import Situation
from kirby_combat.tactics.library import tactics_for

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession
    from kirby_combat.rulings import Withheld
    from kirby_combat.squads import FireTeam, OrdersPage, SquadOrders, KeepOrders


class InvalidChoice(Exception):
    """A chooser returned an ``action_id`` that was not on the menu."""

    def __init__(self, action_id: str, offered: list[str], *, note: str = "") -> None:
        self.action_id = action_id
        self.offered = offered
        self.note = note
        if note:
            super().__init__(f"chooser returned {action_id!r}, which {note}")
            return
        super().__init__(
            f"chooser returned {action_id!r}, which was not offered; "
            f"the menu held {len(offered)} actions: {offered[:8]}"
            + (" ..." if len(offered) > 8 else "")
        )


class OutOfTurnReason(str, Enum):
    """The two questions the engine asks a man outside his own Phase."""

    #: He is being attacked: Abort his next Phase to a defence? (6E2 p.22)
    ABORT = "abort"
    #: Somebody else's Phase is starting: use his Held Action? (6E2 p.20)
    HELD_ACTION = "held_action"


@dataclass(frozen=True)
class IncomingAttack:
    """The attack a defender is asked to Abort against, as the rules see it.

    A seat that answers the Abort from a STANDING ORDER ("Dodge when a
    Killing attack comes at me", "Block his punches") has to test the
    attack against the order, and the two facts it tests are rules: whether
    the attack is hand-to-hand, which is what puts Block on the menu (6E2
    p.57, `reactions._is_hth`), and whether it does Killing Damage (6E2
    p.98). Handed over here so no seat above the engine re-derives either
    from a summary string or from the offer's private handles.

    ``killing`` reads the damage family of the power or maneuver the offer
    carries. An offer that carries neither (Trip, Disarm, Push, a thrown
    object) does no Killing Damage, so it is False, not unknown.
    """

    attacker_id: str
    action_id: str
    kind: str
    power_name: str | None
    summary: str
    hand_to_hand: bool
    killing: bool


@dataclass(frozen=True)
class OutOfTurn:
    """Why a chooser is being asked outside the actor's own Phase.

    ``by_id`` is the man whose Phase it is, and ``incoming`` his chosen
    offer when the question is "he is attacking you --- do you Abort?".
    ``attack`` is that offer described as the rules see it
    (`IncomingAttack`); None exactly when ``incoming`` is.
    """

    reason: OutOfTurnReason
    by_id: str
    incoming: LegalAction | None
    attack: IncomingAttack | None


@dataclass
class PhaseSituation:
    """What a chooser is shown when it is asked to decide one Phase.

    Deliberately a snapshot, not a handle on the engine: a chooser reads it
    and returns a string. It cannot resolve anything itself, which is what
    keeps the rules on this side of the seat.
    """

    actor: Any
    menu: list[LegalAction]
    enemies: list[Any] = field(default_factory=list)
    allies: list[Any] = field(default_factory=list)
    #: Allies who are DOWN. Separate from `allies` --- see
    #: `kirby_combat.tactics.base.Situation.fallen_allies`.
    fallen_allies: list[Any] = field(default_factory=list)
    #: enemy_id -> metres. Handed on to the tactic layer, which could not
    #: previously ask how far anybody was --- see
    #: `kirby_combat.tactics.base.Situation.distances_m`.
    distances_m: dict[str, float] = field(default_factory=dict)
    #: The actor's melee reach in metres (6E2 p.54).
    reach_m: float = 1.0
    session: "CombatSession | None" = None
    segment: int = 0
    turn: int = 1
    #: Set when this is NOT his Phase: the engine is asking him to react to
    #: something out of turn --- to Abort to a defence against an attack
    #: coming at him (6E2 p.22), or to use a Held Action before somebody
    #: else's Phase (6E2 p.20). See `loop/reactions.py`. None on his own
    #: Phase, which is what every chooser has always been shown.
    out_of_turn: "OutOfTurn | None" = None
    #: Set when this is the OPENING SPLIT of one of his Multipowers, asked
    #: before Segment 12 (6E1 p.402-404; spec §5.2): the menu is one
    #: ``opening_split`` offer that he answers with a split. False on every
    #: other question; a structural marker, not a domain choice.
    opening: bool = False
    #: The offers a gate took off this menu, each with its reason
    #: (`rulings.Withheld`): read by the page and the app rather than
    #: recomputed. Empty when nothing was withheld. Filled by the GM
    #: rulings gate (`rulings.rulings_gate`).
    withheld: list["Withheld"] = field(default_factory=list)

    @property
    def halves_left(self) -> int | None:
        """How much of the Phase this decision is taken from (6E2 p.18).

        Read from `action_time` --- the fold that cuts the menu --- so the
        seat is told the same thing the menu was built from, and nothing is
        stored here to drift from it:

        * his own Phase: `action_time.halves_left` --- 2 at the start, 1
          after a first Half Phase Action, 1 all along for a very impressed
          man (6E2 p.137);
        * a Held Action question: 1 when what he Holds is only the second
          half of a Phase (6E2 p.20, `holds_only_a_half`), else 2;
        * an Abort question: None. An Abort is not taken out of a Phase in
          hand; it costs his NEXT Phase (6E2 p.22).

        A situation with no fight behind it (``session`` None) cannot say,
        and raises rather than guessing.
        """
        from kirby_combat.action_time import halves_left, holds_only_a_half

        oot = self.out_of_turn
        if oot is not None and oot.reason is OutOfTurnReason.ABORT:
            return None
        if self.session is None:
            raise ValueError(
                "halves_left is read off the fight, and this situation has none")
        actor_id = str(self.actor.id)
        if oot is not None:
            return 1 if holds_only_a_half(self.session, actor_id) else 2
        return halves_left(self.session, actor_id)

    @property
    def squad_order(self) -> "FireTeam | None":
        """His fire team's order, if his squad's leader has given one
        (`squads.orders_for`). A fact for the seat, never a cut of the
        menu. Read off the fight, so a situation with none raises."""
        from kirby_combat.squads import orders_for

        if self.session is None:
            raise ValueError(
                "squad_order is read off the fight, and this situation has none")
        return orders_for(self.session, str(self.actor.id))

    @property
    def fight_read(self):
        """His read of the fight this Phase (`fight_reading.FightRead`, 6E1
        p.91), rolled by the engine at the top of the Phase; None out of
        turn, or with no fight behind the situation."""
        if self.session is None or self.out_of_turn is not None:
            return None
        from kirby_combat.fight_reading import fight_read

        return fight_read(self.session, str(self.actor.id))

    @property
    def action_ids(self) -> list[str]:
        return [a.action_id for a in self.menu]

    @property
    def declarable_ids(self) -> list[str]:
        """Every id a declaration may name as it stands, in menu order: each
        offer that names no choice, and each answer the engine suggests for
        one that does (a split's presets, `framework.split_view`).

        ``action_ids`` lists the menu's offers, and an offer carrying a
        choice is a door, not an answer: `validate_choice` refuses its bare
        id and takes only a completion. A consumer that served ``action_ids``
        as "what you may declare" served ids the engine refuses (plan 3 Task
        19a, finding O4). A choice with no suggested answers (a Variable
        Effect's characteristics, `adjustments.CharacteristicChoice`) has
        none here: it is answered by completing its offer (`complete_choice`).
        """
        from kirby_combat.framework import split_view

        out: list[str] = []
        for offer in self.menu:
            if offer.choice is None:
                out.append(offer.action_id)
                continue
            view = split_view(offer)
            if view is not None:
                out.extend(preset.action_id for preset in view.presets)
        return out

    @property
    def ordered_menu(self) -> list[LegalAction]:
        """The same offers, with scenery at the bottom.

        MEN BEFORE BUILDINGS. Virgil Earp takes cover behind Fly's Studio,
        where no Cowboy can be seen and so no offer against a Cowboy
        survives the perception gate. Doctrine correctly declines, the
        fallback takes the first legal offer --- and the first legal offer
        is ``attack:construct:harwood-interior``. The marshal of Tombstone
        spends his Phase shooting a house.

        ``LegalAction.targets_construct`` was added for exactly this and
        says so: "Terrain offers led the action list --- six of the first
        six entries in a 21-action menu --- while 'Flight toward <enemy>'
        sat at #18, so the picker spent 8 of 19 real actions demolishing
        scenery. Used for PRESENTATION ORDER only; the legal set is
        unchanged." It was set in three places, read by the resolver to
        route damage, and NOTHING EVER ORDERED ON IT.

        Here rather than in ``enumerate_actions`` because that function
        answers what is LEGAL and this object is the presentation of it.

        A stable partition, not a sort: relative order within each group
        is exactly what the enumerator decided. And the legal set is
        untouched --- when a wall is all there is, a wall is what he hits.
        """
        if not self.menu:
            return []
        real = [a for a in self.menu if not getattr(a, "targets_construct", False)]
        scenery = [a for a in self.menu if getattr(a, "targets_construct", False)]
        return real + scenery

    def brief(self):
        """This Phase written down, for a chooser that reads text.

        See ``kirby_combat.brief``. Imported lazily because a Brief is a
        view of a situation and a situation must not need one to exist.
        """
        from kirby_combat.brief import Brief

        return Brief(self)

    @property
    def targetable_enemies(self) -> list[Any]:
        """The enemies at least one offer on the menu names.

        WHO YOU MAY PLAN AGAINST, which is not the same question as who is
        in the fight. Measured over 25 seeded O.K. Corral runs: 142 of 638
        decisions fell through the entire tactic catalogue to
        ``FirstLegalChooser``, and Virgil Earp --- who spends the fight
        behind Fly's Studio, a LoS-blocking wall --- fell through on 51%
        of his own. Six tactics in a row named ``virgil_earp``, the
        perception gate had already dropped every offer against a man
        nobody could see, and so every plan was unexecutable.

        Perception governs combat here; an AI cannot target an enemy it
        cannot perceive. That was enforced on the MENU and never on the
        SITUATION, so doctrine went on making plans about a man it had no
        business knowing the position of.

        This re-derives none of it. The menu has already applied
        perception, range, reach, ammunition, frameworks and aborts, so
        reading the menu gets all of them for free --- including the one
        case where an enemy you cannot see is still fair game: an adjacent
        HtH offer survives the gate marked ``blind`` and keeps him on the
        list.

        Construct offers are excluded: ``attack_construct`` is keyed by
        WALL id, and a wall must never put a fighter back on the roll.

        An EMPTY menu filters nothing. A caller assembling a Situation
        without one is not claiming nobody is targetable, and blanking
        every enemy list there would be a silent, total change.
        """
        if not self.menu:
            return list(self.enemies)
        named = {
            a.target_id for a in self.menu
            if a.target_id and not getattr(a, "targets_construct", False)
        }
        return [e for e in self.enemies if getattr(e, "id", None) in named]

    def tactical_situation(self) -> Situation:
        """This Phase as the ``Situation`` the tactic catalogue consumes."""
        targetable = self.targetable_enemies
        return Situation(
            actor=self.actor,
            allies=list(self.allies),
            fallen_allies=list(self.fallen_allies),
            distances_m=dict(self.distances_m),
            reach_m=self.reach_m,
            # NOT ``self.enemies`` --- see ``targetable_enemies``.
            enemies=list(targetable),
            current_segment=self.segment,
            turn=self.turn,
            # Carries the event log, which is the half of `threat` that is
            # WITNESSED rather than merely visible. Without it a fighter
            # can see who is holding the axe but never learns who used it.
            session=self.session,
            out_of_turn=self.out_of_turn,
            menu_kinds=frozenset(a.kind for a in self.menu),
            # An offer's view is an `AttackPower` or a kirby-cost power (an
            # Aid, a Dispel): both say `is_ranged`. No view, no shot.
            has_ranged_offer=any(a._attack_view is not None and a._attack_view.is_ranged
                                 for a in self.menu),
            menu_targets=frozenset((a.kind, a.target_id) for a in self.menu
                                   if a.target_id is not None),
            clip_offers=tuple(a for a in self.menu if a.kind in CLIP_MOVES),
            # Two tactics have read these since the day tactics existed and
            # the loop never filled them, so `bait_enraged` and
            # `exploit_susceptibility` have never once fired in a
            # loop-driven fight.
            actor_complications=complications_of(self.actor),
            enemy_complications={
                getattr(e, "id", ""): complications_of(e) for e in targetable
            },
        )


@runtime_checkable
class Chooser(Protocol):
    """Decides one Phase. Must return an ``action_id`` from the menu."""

    def choose(self, situation: PhaseSituation) -> str: ...


@runtime_checkable
class OrdersChooser(Protocol):
    """A squad leader's seat: asked for orders at the top of his own Phase.

    Returns `squads.SquadOrders` (validated by `squads.validate_orders` and
    recorded as `SquadOrdersGiven`) or `squads.KEEP_ORDERS`, which records
    nothing. A structured answer, not an ``action_id``: an order names teams
    and tasks, which no menu offer can. Asked only when a fight declares
    squads and the man whose Phase it is leads one (`loop/run.py`), so a
    seat with no ``give_orders`` still runs every squadless fight.
    """

    def give_orders(self, page: OrdersPage) -> SquadOrders | KeepOrders: ...


class FirstLegalChooser:
    """Takes the first offer, in menu order.

    Not a tactic and not a fallback for a cleverer chooser that failed ---
    it is the deterministic seat that makes the loop itself testable. A
    fight driven by this chooser exercises every rule in the loop while
    holding the decision constant, which is what lets a test attribute a
    change to the loop rather than to the picker.
    """

    name = "first-legal"

    def give_orders(self, page: "OrdersPage") -> "KeepOrders":
        """Gives none: deciding the teams is not "the first offer"."""
        from kirby_combat.squads import KEEP_ORDERS

        return KEEP_ORDERS

    def choose(self, situation: PhaseSituation) -> str:
        if not situation.menu:
            raise InvalidChoice("<empty menu>", [])
        # `ordered_menu`, not `menu`: taking the first LEGAL offer must not
        # mean taking the first BUILDING. See `PhaseSituation.ordered_menu`.
        from kirby_combat.framework import SplitChoice

        # NO DEFAULTS: how a Multipower's reserve is divided (6E1 p.402-404)
        # is his to state, and "the first preset" would be this seat
        # choosing it for him. A re-split may be passed over (the split in
        # force stands); an opening may not, so it is refused by name.
        answerable = [a for a in situation.ordered_menu
                      if not isinstance(a.choice, SplitChoice)]
        first = answerable[0] if answerable else situation.ordered_menu[0]
        if isinstance(first.choice, SplitChoice):
            raise InvalidChoice(
                first.action_id, situation.action_ids,
                note=(f"asks for a split of {first.choice.framework_id!r}, "
                      f"which first-legal will not choose for him: state one "
                      f"(6E1 p.402-404)"))
        if first.choice is not None:
            # The first legal ANSWER: the first names it may pick, in sheet
            # order. Not a tactic, like the rest of this seat.
            return complete_choice(first, first.choice.domain[:first.choice.count])
        return first.action_id


@dataclass
class TacticPick:
    """One decision and the doctrine behind it.

    `ModelChooser` keeps the same record for the same reason --- "a fight
    driven by a model is worth being able to explain afterwards". A fight
    driven by DOCTRINE is worth it more, because doctrine can cite a page:
    `basis` is either a rulebook reference or a stated judgement, and it
    is what makes a choice arguable with a GM rather than merely observed.

    Without this the doctrine layer was unmeasurable. You could not ask
    which tactics fire, which never fire, or which correlate with winning
    --- and attributing picks after the fact is guesswork, because several
    tactics emit `attack` and only the chooser knows which one it took.
    """

    action_id: str
    tactic: str | None = None
    rationale: str = ""
    basis: str = ""
    fell_back: bool = False
    #: WHO decided and WHEN. Without these a record of decisions cannot
    #: answer "does this fighter fall through more than that one", which
    #: is the first question anyone asks of it.
    actor_id: str = ""
    turn: int = 0
    segment: int = 0


class TacticChooser:
    """Picks by role and doctrine.

    ``classify_role`` says what kind of fighter the actor is;
    ``tactics_for`` returns the tactics that apply to this situation, best
    first. Each tactic's ``execute`` emits a ``Plan`` whose first step names
    a ``kind`` and, in sixteen of the twenty-two, a ``target_id``; this
    chooser takes the strongest tactic whose first step matches something
    actually on the menu --- BOTH halves of it.

    WHEN DOCTRINE AND LEGALITY DISAGREE, LEGALITY WINS. A tactic may
    recommend a kind the actor cannot perform this Phase --- it is
    Entangled, the power is out of END, the target cannot be perceived.
    Enumeration has already applied those rules, so a recommendation absent
    from the menu is skipped rather than forced. Falling through every
    tactic leaves the first legal offer, which is a decision and not an
    error: a combatant with no applicable doctrine still has a Phase.
    """

    name = "tactic"

    def __init__(self, *, fallback: Chooser | None = None) -> None:
        self._fallback = fallback or FirstLegalChooser()
        #: Every decision, in order, with the doctrine that made it.
        self.picks: list[TacticPick] = []

    def _record(self, action_id: str, tactic=None, plan=None,
                fell_back: bool = False, situation=None) -> str:
        basis = getattr(tactic, "basis", None) if tactic else None
        self.picks.append(TacticPick(
            action_id=action_id,
            tactic=getattr(tactic, "name", None) if tactic else None,
            rationale=getattr(plan, "rationale", "") if plan else "",
            basis=(getattr(basis, "judgement", "")
                   or getattr(basis, "rulebook", "") or "") if basis else "",
            fell_back=fell_back,
            actor_id=getattr(getattr(situation, "actor", None), "id", ""),
            turn=getattr(situation, "turn", 0) or 0,
            segment=getattr(situation, "segment", 0) or 0,
        ))
        return action_id

    def give_orders(self, page: "OrdersPage") -> "KeepOrders":
        """Gives none. The doctrine catalogue picks one man's action; it has
        no tactic for a squad's teams, so it leaves the orders as they are."""
        from kirby_combat.squads import KEEP_ORDERS

        return KEEP_ORDERS

    def choose(self, situation: PhaseSituation) -> str:
        if not situation.menu:
            raise InvalidChoice("<empty menu>", [])

        # NOT THROUGH HIS OWN SIDE (Peter, 2026-11-27): an Area offer that
        # catches one of his men (`_area_allies`) is not doctrine's to take,
        # and not its fallback's either, while anything else is on offer.
        clear = [a for a in situation.menu if not getattr(a, "_area_allies", ())]
        if clear and len(clear) < len(situation.menu):
            from dataclasses import replace as _replace

            situation = _replace(situation, menu=clear)

        # NOR AT A MAN HE IS AT TRUCE WITH (`truce`). Doctrine never calls or
        # accepts a truce, so it never breaks one: betrayal is the judgement
        # of whoever made the truce. Found when a model seat's service went
        # down mid-fight and doctrine, taking over, shot Wyatt's truce partner
        # (2026-11-30). Unlike the Area rule above, this holds even when it
        # leaves nothing: an empty menu ends his Phase, it does not betray.
        if situation.session is not None:
            from dataclasses import replace as _replace

            from kirby_combat.truce import truce_partners_of

            partners = {c.id for c in truce_partners_of(situation.session, situation.actor)}
            if partners:
                kept = [a for a in situation.menu if a.target_id not in partners]
                if not kept:
                    raise InvalidChoice("<only truce partners to attack>",
                                        [a.action_id for a in situation.menu])
                situation = _replace(situation, menu=kept)

        by_kind: dict[str, list[LegalAction]] = {}
        # Scenery last here too: a tactic that names a kind but no target
        # takes `offers[0]`, and `attack` offers include every wall on the
        # map. Same reason as the fallback.
        for action in situation.ordered_menu:
            by_kind.setdefault(action.kind, []).append(action)

        tactical = situation.tactical_situation()
        for tactic in tactics_for(tactical):
            plan = tactic.execute(tactical)
            if not plan.steps:
                continue
            # A PLAN IS A SEQUENCE OF PREFERENCES, and this read one step
            # of it. `close_and_strike` plans [close, strike]: a melee
            # fighter whose enemy is at range has no attack on the menu,
            # so reading only the strike found nothing and fell through to
            # the fallback --- which is how Power Lad and the last Cowboy
            # stood two metres apart doing nothing to each other until the
            # stalemate guard fired.
            #
            # Same shape as this chooser discarding `target_id`: something
            # the tactics wrote and nothing read.
            for step in plan.steps:
                offers = by_kind.get(step.kind)
                if offers:
                    break
            else:
                continue
            # DOCTRINE NAMES A VICTIM, AND IT IS NOT DECORATION. Sixteen of
            # the catalogue's tactics set `target_id`; this read the kind
            # and took offers[0], which is the first offer in MENU order,
            # which is roster order. So for every fight this engine ran,
            # "who" was decided by where a combatant sat in the list.
            #
            # Found with Power Lad in the O.K. Corral: he killed seven men
            # and was shot at twice in twenty-five Phases, because he was
            # appended last and so was offer #5 of 5 for everybody.
            if step.action_id is not None:
                # THE EXACT OFFER, named by the tactic (e.g. which clip).
                exact = [o for o in offers if o.action_id == step.action_id]
                if not exact:
                    continue        # legality wins, as for a missing target
                return self._record(exact[0].action_id, tactic, plan,
                                    situation=situation)
            if step.target_id is not None:
                aimed = [o for o in offers if o.target_id == step.target_id]
                if not aimed:
                    # Legality wins, as this class already says. Firing the
                    # right KIND at the wrong MAN is worse than falling
                    # through, because it looks like a decision.
                    continue
                return self._record(aimed[0].action_id, tactic, plan,
                                    situation=situation)
            return self._record(offers[0].action_id, tactic, plan,
                                situation=situation)

        # Falling through to the fallback IS a decision, and this class
        # says so --- but it must be visible as one, or a fight driven
        # entirely by the fallback reads as doctrine working.
        return self._record(self._fallback.choose(situation), fell_back=True,
                            situation=situation)

    @staticmethod
    def role_of(combatant) -> str:
        """The actor's role, exposed so a caller can report what drove a
        pick without re-deriving it."""
        return classify_role(combatant)


def validate_choice(action_id: str, menu: list[LegalAction]) -> LegalAction:
    """Return the chosen ``LegalAction``, or raise ``InvalidChoice``.

    Called by the loop on every pick, including those from the choosers
    above --- a chooser is untrusted input by design, since the interesting
    ones are written elsewhere.
    """
    for action in menu:
        if action.action_id == action_id:
            if action.choice is not None:
                raise InvalidChoice(
                    action_id, [a.action_id for a in menu],
                    note=f"the offer names no choice; answer {action_id}"
                         f"{action.choice.instructions()}")
            return action
    completed = completion_of(action_id, menu)
    if completed is not None:
        return completed
    raise InvalidChoice(action_id, [a.action_id for a in menu])


def completion_of(action_id: str, menu: list[LegalAction]) -> LegalAction | None:
    """The offer ``action_id`` completes, with the answer in its id, or None
    when it completes none. An answer that completes an offer but breaks the
    rule (too many, a duplicate, one the power cannot reach) raises
    ``InvalidChoice`` saying which --- it is not "off the menu", it is wrong.

    6E1 p.142: a Variable Effect power's user names what each use affects;
    the offer carries what he may name (`LegalAction.choice`).
    """
    from dataclasses import replace

    base, sep, tail = action_id.rpartition("=")
    if not sep:
        return None
    for offer in menu:
        if offer.choice is None or offer.action_id != base:
            continue
        try:
            offer.choice.parse(tail)
        except ValueError as exc:
            raise InvalidChoice(action_id, [a.action_id for a in menu],
                                note=str(exc)) from exc
        return replace(offer, action_id=action_id)
    return None


def complete_choice(offer: LegalAction, picked) -> str:
    """The answer that takes ``offer`` with ``picked`` named --- the one way
    a seat writes it, so no seat spells the grammar itself."""
    if offer.choice is None:
        raise ValueError(f"{offer.action_id!r} carries no choice to complete")
    return offer.action_id + offer.choice.answer(picked)


def answer_of(offer: LegalAction, action_id: str):
    """What ``action_id`` names on ``offer``: `complete_choice`'s inverse,
    parsed by the offer's own choice (for a split, `SplitChoice.parse`: the
    points over EVERY slot, 0 = off). So a seat reading an answer back does
    not spell the grammar either.

    Raises ValueError when ``action_id`` does not complete ``offer`` (another
    offer's id, the bare offer id, anything else), or completes it and breaks
    the rule (the choice's own refusal).
    """
    if offer.choice is None:
        raise ValueError(f"{offer.action_id!r} carries no choice to read")
    base, sep, tail = (action_id or "").rpartition("=")
    if not sep or base != offer.action_id:
        raise ValueError(f"{action_id!r} does not complete {offer.action_id!r}")
    return offer.choice.parse(tail)
