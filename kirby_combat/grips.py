"""Which hand holds each of a man's weapons.

6E2 p.111: an Impairing wound to the hands, arms or shoulders is -3 OCV with
any attack made with that arm. `weapons` already knows WHO holds a weapon;
this knows WHICH HAND, because a wound to the left arm does not spoil a gun
in the right.

RULINGS (Peter, 2026-11-27):
  * Stated per weapon at the start of the fight (`GripsStated`, in the same
    window as `RulingsStated` and the fight's terms), never assumed. A
    weapon of his whose grip was never stated is refused when asked
    (`GripsMissing`), not given a hand.
  * A weapon its owner picks back up goes to a free hand, the right if both
    are free.
  * A weapon bought Two-Handed --- HD's ``REQUIREDHANDS`` option ``TWO``, the
    Required Hands Limitation (6E2 p.200; 6E1 Limitations) --- needs both.
    Read off the build: the Corral's Winchesters carry it, its Colts and
    coach gun do not.

RULING (Peter, 2026-11-27; extended to any holder 2026-12-03): a weapon
picked up off the ground (6E2 p.23, a Half Phase) goes into the hands it
needs, whoever picks it up --- both for a Two-Handed one, else the right if
it is free, else the left (`hand_to_take`). With no free hand there is no
pickup: none is offered (`actions.martial_offers.pick_up_offers`) and one
played anyway is refused (`loop.resolvers._resolve_pick_up_weapon`).

WHOSE GRIP. A weapon is gripped by the man holding it. His own weapons are
keyed by their ids; somebody else's, by the namespaced id it carries in his
hand, ``"<owner>/<id>"`` (`held_gear.held_id`). So `grip_of(session, "B",
"A/7")` is where B holds A's pistol, and A's own `grip_of` for it is None
while B has it. When it leaves the holder's hand (dropped, Disarmed, taken)
his grip on it ends.

IN ANY FIGHT. A held weapon fills the hand it is in whatever the fight's
gear economy: in a POINTS fight a picked-up Focus is no use to him (6E1
p.380, `weapons`' ruling), but his hand is still full of it, so `free_hands`
counts it and a draw into that hand, or a further pickup, waits.

A weapon out of its holder's hands (`weapons.holder_of` someone else, or on
the ground) has no grip: nothing he does with his arms touches it.

RULING R6 (controller, 2026-12-03, on Peter's 2026-11-27 ruling extended to
any holder 2026-12-03): a weapon TAKEN --- wrenched away by a Takeaway or a
Disarming Throw (6E2 p.67; 6E1 p.377) --- goes into the taker's hands by the
same rule (`hand_to_take`), its owner taking it back as anyone else. With
the hands it needs full there is no Take: none is offered
(`actions.martial_offers.maneuver_offers`) and one played anyway is
refused (`actions.martial_resolution.blow`).

NOT MODELLED: holstering or dropping a weapon he holds of somebody else's
is not offered (`holster.hand_offers` walks his own).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Iterable

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession

RIGHT, LEFT, BOTH = "right", "left", "both"
#: In its holster (or scabbard, or sling): his, and in no hand. STATED like
#: the others (Peter's ruling, 2026-11-27), never assumed for a weapon nobody
#: placed. Drawn with a Half Phase, Zero with Fast Draw (6E1 p.76; `holster`).
HOLSTERED = "holstered"
HANDS = (RIGHT, LEFT, BOTH, HOLSTERED)


class GripsMissing(LookupError):
    """A weapon in his hands whose grip the fight never stated."""


class GripsWrong(ValueError):
    """A stated grip the weapons cannot have: one hand, two guns."""


@dataclass(frozen=True)
class Grip:
    """One weapon, and the hand (or hands) holding it."""

    weapon_id: str
    hands: str

    def __post_init__(self) -> None:
        if self.hands not in HANDS:
            raise GripsWrong(f"{self.weapon_id!r}: hands {self.hands!r} is not "
                             f"one of {HANDS}")


def hands_needed(purchase: Any) -> int:
    """2 when the purchase carries Required Hands: Two-Handed, else 1."""
    from kirby_cost.model.modifiers import find_modifier

    from kirby_combat.power_modifiers import _option

    required = find_modifier(purchase, "REQUIREDHANDS", inherited=True)
    return 2 if required is not None and _option(required) == "TWO" else 1


#: Required Hands options (6E2 p.200): One-Handed is the book's -0 case, so a
#: weapon with no REQUIREDHANDS modifier is ONE; this is the book's reading,
#: not a default of ours.
ONE, ONEANDAHALF, TWO = "ONE", "ONEANDAHALF", "TWO"


def required_hands(purchase: Any) -> str:
    """``"ONE"``, ``"ONEANDAHALF"`` or ``"TWO"``: the purchase's Required
    Hands (6E2 p.199-200). A purchase with no REQUIREDHANDS is One-Handed,
    the -0 case of the table on 6E2 p.200. Any other option is refused."""
    from kirby_cost.model.modifiers import find_modifier

    from kirby_combat.power_modifiers import _option

    required = find_modifier(purchase, "REQUIREDHANDS", inherited=True)
    if required is None:
        return ONE
    option = _option(required)
    if option not in (ONE, ONEANDAHALF, TWO):
        raise GripsWrong(f"{getattr(purchase, 'id', None)!r}: Required Hands "
                         f"option {option!r} is not ONE, ONEANDAHALF or TWO")
    return option


def _sides(hands: str | None) -> frozenset[str]:
    """The hands a grip occupies: none for a holstered or absent weapon."""
    if hands is None or hands == HOLSTERED:
        return frozenset()
    return frozenset({RIGHT, LEFT}) if hands == BOTH else frozenset({hands})


def purchase_of(combatant: Any, weapon_id: str) -> Any:
    """The purchase of his, as bought, whose id is ``weapon_id`` (a power or
    Equipment, or any part under one). `GripsWrong` if he has none."""
    from kirby_combat.actions.dispel import original_hero
    from kirby_combat.parts import parts_of

    stack = list(getattr(original_hero(combatant.hero), "powers", None) or [])
    stack += list(getattr(original_hero(combatant.hero), "equipment", None) or [])
    while stack:
        p = stack.pop()
        if str(getattr(p, "id", "")) == weapon_id:
            return p
        stack.extend(parts_of(p))
    raise GripsWrong(f"{combatant.id!r} has no weapon {weapon_id!r}")


def check_grips(combatant: Any, grips: Iterable[Grip]) -> None:
    """Refuse grips his weapons cannot have. Raises `GripsWrong`."""
    from kirby_combat.weapons import accessible_foci

    owned = {w.weapon_id for w in accessible_foci(combatant)}
    used: set[str] = set()
    for grip in grips:
        if grip.weapon_id not in owned:
            raise GripsWrong(f"{combatant.id!r} owns no weapon {grip.weapon_id!r}")
        need = hands_needed(purchase_of(combatant, grip.weapon_id))
        if need == 2 and grip.hands not in (BOTH, HOLSTERED):
            raise GripsWrong(f"{combatant.id!r}'s {grip.weapon_id!r} needs two "
                             f"hands (Required Hands: Two-Handed)")
        clash = _sides(grip.hands) & used
        if clash:
            raise GripsWrong(f"{combatant.id!r}: two weapons in the "
                             f"{'/'.join(sorted(clash))} hand")
        used |= _sides(grip.hands)


def state_grips(session: "CombatSession", combatant_id: str,
                grips: Iterable[Grip]) -> "CombatSession":
    """Put one fighter's grips on the log (`GripsStated`), as the fight starts."""
    from datetime import UTC, datetime
    import uuid

    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import GripsStated, make_author_engine

    return apply_event(session, GripsStated(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=datetime.now(UTC),
        author=make_author_engine(), combatant_id=combatant_id,
        grips=tuple(grips)))


def stated_grips(session: "CombatSession", combatant_id: str) -> dict[str, str]:
    """weapon id -> hands, as stated for him at the start of the fight."""
    for event in session.event_log:
        if (getattr(event, "kind", None) == "GripsStated"
                and event.combatant_id == combatant_id):
            return {g.weapon_id: g.hands for g in event.grips}
    return {}


def hand_to_take(free: frozenset[str], need: int) -> str | None:
    """Where a weapon needing ``need`` hands goes, given his ``free`` hands:
    both for a Two-Handed weapon (6E2 p.200) when both are free; else the
    right if it is free, else the left (the pickup ruling above). None when
    the hands it needs are full."""
    if need == 2:
        return BOTH if free >= {RIGHT, LEFT} else None
    if need != 1:
        raise GripsWrong(f"a weapon needs one hand or two, not {need!r}")
    if RIGHT in free:
        return RIGHT
    return LEFT if LEFT in free else None


def _hands(session: "CombatSession", combatant_id: str) -> dict[str, str | None]:
    """weapon key -> hand(s), for every weapon he has had a grip on.

    His own weapons by id, from the stated grips; somebody else's by its
    namespaced id (`held_gear.held_id`). Then the log, in order: a
    `GripChanged` of his sets one; a `WeaponMoved` into his hand by a pickup
    or a Take (rulings above) puts it in the hands it needs
    (`hand_to_take`); any other move of one he had (or of his own) takes it
    out of his hands.
    """
    from kirby_combat.held_gear import held_id
    from kirby_combat.weapons import PICKED_UP, TAKEN

    held: dict[str, str | None] = dict(stated_grips(session, combatant_id))
    for event in session.event_log:
        kind = getattr(event, "kind", None)
        if kind == "GripChanged" and event.combatant_id == combatant_id:
            held[event.weapon_id] = event.hands
            continue
        if kind != "WeaponMoved":
            continue
        mine = event.owner_id == combatant_id
        key = event.weapon_id if mine else held_id(event.owner_id, event.weapon_id)
        if event.cause in (PICKED_UP, TAKEN) and event.holder_id == combatant_id:
            busy = set().union(*(_sides(h) for k, h in held.items() if k != key))
            need = hands_needed(purchase_of(_owner(session, event.owner_id),
                                          event.weapon_id))
            held[key] = hand_to_take(frozenset({RIGHT, LEFT}) - busy, need)
        elif mine or key in held:
            held[key] = None
    return held


def grip_of(session: "CombatSession", combatant_id: str, weapon_id: str) -> str | None:
    """The hand(s) holding this weapon in HIS hands, ``holstered``, or None
    when it is out of them (on the ground, or somebody else's).

    ``weapon_id`` is one of his own weapons' ids, or the namespaced id of
    somebody else's (``"<owner>/<id>"``, `held_gear.held_id`). The stated
    grip, then the log (`_hands`). One of his own whose grip was never
    stated and never picked up is refused (`GripsMissing`); somebody else's
    that never came into his hands has none. A namespaced id naming no
    weapon its owner has is refused (`GripsWrong`), never answered None.
    """
    from kirby_combat.held_gear import owner_of_held_id
    from kirby_combat.weapons import find_weapon

    held = _hands(session, combatant_id)
    if weapon_id in held:
        return held[weapon_id]
    theirs = owner_of_held_id(weapon_id, reader_id=combatant_id,
                              combatant_ids=session.combatants)
    if theirs is not None:
        owner_id, original = theirs
        if find_weapon(session, owner_id, original) is None:
            raise GripsWrong(f"{weapon_id!r}: {owner_id!r} has no weapon {original!r}")
        return None
    raise GripsMissing(
        f"{combatant_id!r}'s weapon {weapon_id!r} has no stated grip: state it "
        "with grips.state_grips as the fight starts")


def free_hands(session: "CombatSession", combatant_id: str) -> frozenset[str]:
    """The hands nothing is in: neither a weapon of his nor one he has
    picked up of somebody else's."""
    busy = set().union(*(_sides(h) for h in _hands(session, combatant_id).values()))
    return frozenset({RIGHT, LEFT}) - busy


def hand_for_draw(session: "CombatSession", owner_id: str, weapon_id: str) -> str | None:
    """Where drawing this weapon of his would put it (`hand_to_take`).
    None when the hands it needs are full."""
    return hand_to_take(free_hands(session, owner_id),
                        hands_needed(purchase_of(_owner(session, owner_id), weapon_id)))


def holstered_weapon_ids(session: "CombatSession", owner_id: str) -> frozenset[str]:
    """His weapons in their holsters now: off his sheet until drawn."""
    return frozenset(w for w in stated_grips(session, owner_id)
                     if grip_of(session, owner_id, w) == HOLSTERED)


def _owner(session: "CombatSession", owner_id: str) -> Any:
    return session.combatants[owner_id]
