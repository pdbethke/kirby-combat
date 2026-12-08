"""Another man's money weapon, in this man's hand (6E2 p.198).

In a Heroic campaign gear is bought with money, not Character Points: a gun
is an object, not anyone's Power, so it works for whoever holds it. A Focus
bought with points stays its owner's Power and is no use to anyone else
(6E1 p.380; the ruling in `kirby_combat.weapons`). Which a fight is, the
fight's own terms say (`ending.gear_economy`); a build's Equipment section is
its money gear (`weapons.Weapon.money`).

WHAT HE GAINS. `held_purchases` returns, in a MONEY fight, each money weapon
of someone else's in his hand, and `actions/dispel.fold_dispel` adds them to
his ``equipment`` (`HeroWithPowersOff`'s ``held``). Every reader of his build
then reads them: `HeroCombatant.attacks` builds the pistol into an attack at
HIS STR (`_attacks_from_build` augments with the holder's own), the menu
offers it, the resolver finds it. Nothing else needs telling.

WHY A VIEW, NOT THE PURCHASE. kirby-cost numbers a build's objects from 1, so
two men's identical pistols carry the same purchase id, and every reader keys
attacks, slots, splits and Charges by that id. A `HeldPurchase` is the
owner's purchase with its id, and every part's id, read as
``"<owner_id>/<original id>"``: the held pistol is a second attack beside
his own, never a collision. Its ``parent`` (and a Compound part's
``main_power``) points at the VIEW of the enclosing purchase, so a framework
slot finds its framework under the namespaced id (`framework_id`, the
holder's own split) and inherits its modifiers (kirby-cost's
`find_modifier` walks ``parent``). Everything else is the owner's purchase,
delegated: cost, dice, modifiers, and its class, so kirby-cost's
``isinstance`` checks (`framework_kind`) see a Multipower as one.

ALTERNATIVE CONSIDERED: copying the purchase tree and re-numbering the copy.
Rejected: a copy has to be re-parented by hand at every level and drifts from
the owner's build if anything on it is re-priced; a view cannot.

Ownership is unchanged: `weapons.accessible_foci` and `dispel.original_hero`
read the ORIGINAL build, so a held weapon is never "owned" twice, and its
owner (not the holder) is who can Disarm or Take it back.
"""
from __future__ import annotations

import copy as _copy
from typing import TYPE_CHECKING, Any

from kirby_combat.parts import PART_LISTS

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession

#: The links from a part to the purchase enclosing it (kirby-cost's
#: `enclosing_purchases` walks ``main_power``, then ``parent``).
_UP_LINKS = ("parent", "main_power")
#: kirby-cost's per-purchase child lists that `allocation._clone` re-points.
_CLONED_LISTS = ("_assigned_modifiers", "_assigned_adders")
#: This class's own slots; every other attribute is the purchase's.
_OWN = frozenset({"original", "owner_id", "_views", "_copied_from"})


class HeldPurchase:
    """One purchase of ``owner_id``'s, seen from another man's hand.

    ``id`` and every part's ``id`` read ``f"{owner_id}/{original_id}"``;
    ``parent`` and ``main_power`` point at the view of the enclosing
    purchase; everything else is ``original``'s. ``_views`` is shared by
    every view of one held weapon, so each purchase has exactly one view
    (walks dedupe by object identity).
    """

    def __init__(self, original: Any, owner_id: str, *,
                 _views: dict[int, HeldPurchase] | None = None,
                 _copied_from: Any = None):
        if not owner_id:
            raise ValueError("a held purchase names its owner")
        object.__setattr__(self, "original", original)
        object.__setattr__(self, "owner_id", str(owner_id))
        object.__setattr__(self, "_views", {} if _views is None else _views)
        object.__setattr__(self, "_copied_from", _copied_from)
        self._views[id(original)] = self

    # -- identity ---------------------------------------------------------

    @property
    def __class__(self):
        return type(self.original)

    @property
    def id(self):
        raw = getattr(self.original, "id", None)
        if raw in (None, ""):
            # An id-less purchase has no identity to namespace; the readers
            # that need one (`hero_view._slot_id_of`) fall back to the view
            # object's own, which is already unique.
            return raw
        return held_id(self.owner_id, raw)

    def _view(self, purchase: Any) -> HeldPurchase:
        if type(purchase) is HeldPurchase:
            return purchase
        found = self._views.get(id(purchase))
        if found is not None and found.original is purchase:
            return found
        return HeldPurchase(purchase, self.owner_id, _views=self._views)

    # -- links up and down -------------------------------------------------

    def _up(self, attr: str):
        above = getattr(self.original, attr, None)
        return None if above is None else self._view(above)

    @property
    def parent(self):
        return self._up("parent")

    @property
    def main_power(self):
        return self._up("main_power")

    def _down(self, attr: str):
        nested = getattr(self.original, attr, None)
        if not isinstance(nested, list):
            return nested
        return [self._view(p) for p in nested]

    @property
    def sub_powers(self):
        return self._down("sub_powers")

    @property
    def objects(self):
        return self._down("objects")

    @property
    def powers(self):
        return self._down("powers")

    # -- everything else is the purchase's --------------------------------

    def __getattr__(self, name):
        # Only reached for what this class does not define. Its own slots
        # are always set in __init__; asking for one here means a half-built
        # object, and recursing into it would never end.
        if name in _OWN:
            raise AttributeError(name)
        return getattr(self.original, name)

    def __setattr__(self, name, value):
        if name in _OWN:
            raise AttributeError(f"{name} is fixed when the view is made")
        if name in _UP_LINKS or name == "id" or name in PART_LISTS:
            raise AttributeError(
                f"{name!r} on a held purchase is the view's; set it on the owner's build")
        if name in _CLONED_LISTS and self._copied_from is not None:
            # kirby-cost's `allocation._clone` copies a power, then its
            # modifier and adder lists, re-pointing each child that pointed
            # at the power it copied. It compares with ``is`` against the
            # VIEW, which no child points at, so do its re-pointing here:
            # a child of the purchase this copy was made from points at the
            # copy.
            for kid in value or []:
                if getattr(kid, "parent", None) is self._copied_from:
                    kid.parent = self.original
        setattr(self.original, name, value)

    def __copy__(self):
        """A copy of the purchase, still seen from the same hand (what
        kirby-cost's pricing at a split takes, `allocation._clone`)."""
        return HeldPurchase(_copy.copy(self.original), self.owner_id,
                            _views=self._views, _copied_from=self.original)

    def __repr__(self) -> str:
        return f"HeldPurchase({self.original!r}, owner_id={self.owner_id!r})"


def held_id(owner_id: str, original_id: Any) -> str:
    """The id a purchase of ``owner_id``'s reads in another man's hand."""
    return f"{owner_id}/{original_id}"


def owner_of_held_id(key: str, *, reader_id: str,
                     combatant_ids) -> tuple[str, str] | None:
    """``(owner id, original id)`` when ``key`` is a `held_id` as
    ``reader_id`` (the man who fired or reloaded it) saw it; None for a key
    of his own. Only another combatant can own a held purchase, so a key
    is read as held only when its prefix names one --- kirby-cost's own ids
    are numbers and never do.
    """
    owners = [str(o) for o in combatant_ids
              if str(o) != reader_id and key.startswith(f"{o}/")]
    if not owners:
        return None
    owner = max(owners, key=len)        # the most specific prefix
    return owner, key[len(owner) + 1:]


def held_purchases(session: CombatSession, combatant_id: str) -> tuple:
    """Each money weapon of someone else's in his hand, as a `HeldPurchase`,
    in the order they came into it. ``()`` in a POINTS fight.

    The fight's gear economy is asked only when there is such a weapon, so a
    fight with only points-bought Foci moving is read exactly as before.

    A LOG WITH NO TERMS AT ALL predates money gear, so it is folded as the
    POINTS fight it was (`ending.predates_gear_economy`; 2026-12-02, the
    reasoning that upgrades a format-1 terms row to points). Replaying such
    a log, a money-shaped weapon changing hands gives the holder nothing,
    as it did when the log was written. A live fight never gets here
    without terms: `loop.run.check_fight_ready` refuses it.
    """
    from kirby_combat.ammunition import usable_by_another
    from kirby_combat.ending import predates_gear_economy
    from kirby_combat.grips import purchase_of
    from kirby_combat.weapons import InHand, find_weapon, locations

    mine = InHand(combatant_id)
    theirs = []
    for (owner_id, weapon_id), place in locations(session).items():
        if owner_id == combatant_id or place != mine:
            continue
        weapon = find_weapon(session, owner_id, weapon_id)
        if weapon is None:
            continue
        theirs.append((session.combatants[owner_id], weapon))
    if not theirs or predates_gear_economy(session):
        return ()
    return tuple(HeldPurchase(purchase_of(owner, weapon.weapon_id), str(owner.id))
                 for owner, weapon in theirs if usable_by_another(session, weapon))


__all__ = ["HeldPurchase", "held_id", "held_purchases", "owner_of_held_id"]
