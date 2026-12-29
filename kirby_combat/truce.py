"""A truce: men of two sides stop being each other's enemies.

HERO has no truce rule; these are Peter's rulings (2026-11-30), made after
a lone villain walked onto the O.K. Corral lot and beat the Earps and the
Cowboys in every fight while they went on shooting each other. A model in
every seat reasoned, correctly from what it was shown, "my Colt can't hurt
Drago, but the Cowboys are still fair targets": there was no way for two
sides to stop being enemies (`Side.hostile_to` is any two different sides
that are not neutral).

* ANY man may call a truce to another side, as free speech: a Zero Phase
  Action (`action_time`). Calling it puts him in it.
* EACH MAN ACCEPTS FOR HIMSELF, on his own Phase, when a man of the other
  side has called it.
* The truce holds ONLY BETWEEN MEN WHO ARE IN IT. Wyatt calls it and Billy
  Clanton accepts: those two are no longer enemies. Virgil, who said
  nothing, is still Billy's enemy, and Frank, who said nothing, is still
  Wyatt's.

State is folded from the log (`TruceOffered`, `TruceAccepted`, `TruceBroken`,
`TruceWithdrawn`), never kept on a combatant, so a replay lands on the same truce.

BREAKING IT (ruling, 2026-11-30): a man in a truce is still offered an
attack on a partner, like any other attack and labelled as what it breaks
(`betrayal_offers`). Taking it ends the WHOLE truce, for everyone in it,
before the attack resolves (`break_if_betrayal`), so the man he shoots is an
enemy again for everything downstream. Partners stay off `Roster.enemies_of`
until then: a truce nobody has broken is a truce.

TAKING IT BACK (ruling, 2026-12-29: "attacking cancels truce"): a man who
attacks a side he has called a truce to, while nobody on it has accepted,
takes his own offer back before the attack resolves (`withdraw_if_attacking`).
Another man's offer to that side stands, and he may call it again later. Once
somebody has accepted there is a truce, and the ruling above governs it: a
shot at a man who never accepted breaks nothing with the one who did.

NOT BUILT: hearing. A lot is within earshot (`pre_attacks.violence` makes
the same simplification and says so).
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from kirby_combat.loop.registry import ResolvedAction, UnresolvableAction, _events_since, resolves
from kirby_combat.side import Side

if TYPE_CHECKING:
    from kirby_combat.session.combat_session import CombatSession

OFFER = "offer_truce"
ACCEPT = "accept_truce"


def _pair(a: str, b: str) -> frozenset[str]:
    return frozenset((a, b))


def members(session: CombatSession) -> dict[frozenset[str], frozenset[str]]:
    """Each pair of side ids at truce, and the men in it."""
    out: dict[frozenset[str], set[str]] = {}
    for event in session.event_log:
        kind = getattr(event, "kind", "")
        if kind not in ("TruceOffered", "TruceAccepted", "TruceBroken",
                        "TruceWithdrawn"):
            continue
        man = session.combatants.get(event.combatant_id)
        if man is None:
            continue
        other = (event.to_side_id if kind in ("TruceOffered", "TruceWithdrawn")
                 else event.with_side_id)
        pair = _pair(Side.of(man).id, other)
        if kind == "TruceBroken":
            # The whole truce, for everyone in it (ruling 2026-11-30).
            out.pop(pair, None)
            continue
        if kind == "TruceWithdrawn":
            # Only his own offer; a pair with nobody left in it is no truce.
            inside = out.get(pair, set())
            inside.discard(man.id)
            if not inside:
                out.pop(pair, None)
            continue
        out.setdefault(pair, set()).add(man.id)
    return {k: frozenset(v) for k, v in out.items()}


def at_truce(session: CombatSession, a: Any, b: Any) -> bool:
    """Are these two men in one truce, on its two sides?"""
    side_a, side_b = Side.of(a).id, Side.of(b).id
    if side_a == side_b:
        return False
    inside = members(session).get(_pair(side_a, side_b), frozenset())
    return a.id in inside and b.id in inside


def open_offers_by(session: CombatSession, actor: Any) -> frozenset[str]:
    """The ids of the sides he has called a truce to that nobody on has
    accepted (nor called back to his)."""
    mine = Side.of(actor).id
    out = set()
    for pair, inside in members(session).items():
        if actor.id not in inside or mine not in pair:
            continue
        if all(Side.of(session.combatants[m]).id == mine for m in inside):
            out |= pair - {mine}
    return frozenset(out)


def truce_partners_of(session: CombatSession, actor: Any) -> list:
    """The men of other sides he is at truce with."""
    return [c for c in session.combatants.values()
            if c.id != actor.id and at_truce(session, actor, c)]


def truce_offers(session: CombatSession, actor: Any) -> list:
    """Call a truce to each side against him; accept one called to his side.

    A side is offered once: he cannot call twice what he already called, nor
    accept what he is already in.
    """
    from kirby_combat.enumeration import LegalAction, is_down

    mine = Side.of(actor)
    pairs = members(session)
    sides: dict[str, Side] = {}
    for c in session.combatants.values():
        theirs = Side.of(c)
        if mine.hostile_to(theirs) and not is_down(c):
            sides.setdefault(theirs.id, theirs)
    out = []
    for side_id, theirs in sorted(sides.items()):
        inside = pairs.get(_pair(mine.id, side_id), frozenset())
        if actor.id in inside:
            continue
        called = any(Side.of(session.combatants[m]).id == side_id for m in inside
                     if m in session.combatants)
        if called:
            out.append(LegalAction(
                action_id=f"{ACCEPT}:{side_id}", kind=ACCEPT, target_id=None,
                power_xmlid=None, power_name=None,
                summary=(f"Accept the truce {theirs.name} called: you stop being "
                         f"enemies with the men in it, and only them. "
                         f"{_who_is_in(session, actor, mine.id, side_id, inside)} "
                         f"Free speech, a Zero Phase Action (ruling)."),
            ))
        else:
            out.append(LegalAction(
                action_id=f"{OFFER}:{side_id}", kind=OFFER, target_id=None,
                power_xmlid=None, power_name=None,
                summary=(f"Call a truce to {theirs.name}: each of them who accepts "
                         f"stops being your enemy, and you his. Free speech, a Zero "
                         f"Phase Action (ruling)."),
            ))
    return out


def _name(c: Any) -> str:
    return getattr(getattr(c, "hero", None), "name", None) or c.id


def _who_is_in(session, actor: Any, mine: str, theirs: str, inside: frozenset[str]) -> str:
    """"In it: ... Not in it: ...", over the men of both sides still up.

    A model accepted a truce because it "stops Frank from shooting at us";
    Frank had never accepted, so he was still their enemy (2026-11-30). The
    offer names both lists, so nobody has to infer them.
    """
    from kirby_combat.enumeration import is_down

    both = [c for c in session.combatants.values()
            if c.id != actor.id and not is_down(c) and Side.of(c).id in (mine, theirs)]

    def listed(men) -> str:
        return ", ".join(f"{_name(c)} ({Side.of(c).name})" for c in men) or "nobody"

    in_it = [c for c in both if c.id in inside]
    out_of_it = [c for c in both if c.id not in inside]
    return (f"In it: {listed(in_it)}. Not in it, so still enemies until each "
            f"accepts: {listed(out_of_it)}.")


def _say(session, actor_id: str, event_cls, **fields):
    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import make_author_combatant

    return apply_event(session, event_cls(
        id=str(uuid.uuid4()), session_id=session.id,
        sequence=len(session.event_log) + 1, timestamp=datetime.now(UTC),
        author=make_author_combatant(actor_id), combatant_id=actor_id, **fields))


@resolves(OFFER, ACCEPT)
def _resolve_truce(session, actor, action, *, template, roller) -> ResolvedAction:
    from kirby_combat.session.events import TruceAccepted, TruceOffered

    offered = {a.action_id for a in truce_offers(session, actor)}
    if action.action_id not in offered:
        raise UnresolvableAction(action.kind, action.action_id)
    side_id = action.action_id.split(":", 1)[1]
    if action.kind == OFFER:
        after = _say(session, actor.id, TruceOffered, to_side_id=side_id)
    else:
        after = _say(session, actor.id, TruceAccepted, with_side_id=side_id)
    return ResolvedAction(session=after, kind=action.kind, action_id=action.action_id,
                          result=None, events=_events_since(session, after))


def truce_lines(session: CombatSession, actor: Any) -> list[str]:
    """What the page (`brief`) says about truces: who he is at truce with,
    and who of another side has called one he has not answered."""
    from kirby_combat.enumeration import is_down

    def name(c) -> str:
        return getattr(getattr(c, "hero", None), "name", None) or c.id

    out = []
    partners = [c for c in truce_partners_of(session, actor) if not is_down(c)]
    if partners:
        out.append("At truce with: " + ", ".join(
            f"{name(c)} ({Side.of(c).name})" for c in partners)
            + ". Neither of you is the other's enemy while it holds.")
        out.append("A truce holds only while everyone in it keeps it: any man in it "
                   "may still shoot a partner, which ends it for everyone.")
    for event in session.event_log:
        if getattr(event, "kind", "") == "TruceBroken" and event.combatant_id in session.combatants:
            traitor = session.combatants[event.combatant_id]
            out.append(f"{name(traitor)} ({Side.of(traitor).name}) broke a truce "
                       f"by attacking a partner.")
    called = open_offers_by(session, actor)
    waiting = sorted({Side.of(c).name for c in session.combatants.values()
                      if Side.of(c).id in called})
    if waiting:
        out.append(f"You called a truce to {', '.join(waiting)}; nobody has accepted yet. "
                   f"Attacking any of them takes your offer back.")
    mine = Side.of(actor).id
    for pair, inside in sorted(members(session).items(), key=lambda kv: sorted(kv[0])):
        if mine not in pair or actor.id in inside:
            continue
        callers = [session.combatants[m] for m in sorted(inside)
                   if m in session.combatants and Side.of(session.combatants[m]).id != mine]
        if callers:
            out.append(", ".join(f"{name(c)} ({Side.of(c).name})" for c in callers)
                       + " called a truce to your side. You may accept it: the men in "
                         "it stop being enemies; anyone not in it still is.")
    return out


def betrayal_offers(session: CombatSession, actor: Any, offers: list) -> list:
    """Of ``offers`` aimed at his truce partners, the ones that threaten a
    man (`defences.threatens_a_man`), each labelled as breaking the truce.
    Nothing else is offered against a partner: you do not Move By a friend."""
    from dataclasses import replace

    from kirby_combat.defences import threatens_a_man

    partners = {c.id: c for c in truce_partners_of(session, actor)}
    out = []
    for offer in offers:
        target = partners.get(offer.target_id or "")
        if target is None or not threatens_a_man(offer.kind):
            continue
        out.append(replace(offer, summary=(
            f"BREAKS THE TRUCE with {Side.of(target).name}, for everyone in it: "
            + offer.summary)))
    return out


def break_if_betrayal(session: CombatSession, actor: Any, action: Any) -> CombatSession:
    """The truce ends, on the log, if ``action`` threatens one of his partners.
    The same session back when it does not."""
    from kirby_combat.defences import threatens_a_man
    from kirby_combat.session.events import TruceBroken

    target = session.combatants.get(getattr(action, "target_id", None) or "")
    # Partner first: only a shot at a partner needs its kind classified, so
    # an unknown kind aimed at anyone else reaches the loop's own policy for
    # it (`on_unresolvable`) instead of raising here.
    if (target is None or not at_truce(session, actor, target)
            or not threatens_a_man(action.kind)):
        return session
    return _say(session, actor.id, TruceBroken, with_side_id=Side.of(target).id)


def withdraw_if_attacking(session: CombatSession, actor: Any, action: Any) -> CombatSession:
    """His own open offer is taken back, on the log, if ``action`` threatens a
    man of the side he called it to. The same session back when it does not."""
    from kirby_combat.defences import threatens_a_man
    from kirby_combat.session.events import TruceWithdrawn

    target = session.combatants.get(getattr(action, "target_id", None) or "")
    # The offer first, as in `break_if_betrayal`: a kind nobody has classified
    # reaches the loop's own policy unless there is an offer to take back.
    if (target is None or Side.of(target).id not in open_offers_by(session, actor)
            or not threatens_a_man(action.kind)):
        return session
    return _say(session, actor.id, TruceWithdrawn, to_side_id=Side.of(target).id)


def end_if_attacking(session: CombatSession, actor: Any, action: Any) -> CombatSession:
    """What an attack does to his truces, before it resolves: breaks the one he
    is in with its target, or takes back the one he only offered."""
    session = break_if_betrayal(session, actor, action)
    return withdraw_if_attacking(session, actor, action)
