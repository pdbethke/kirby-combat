"""Minor NPCs: the book's three rules for making them fall like extras.

6E2 p.121-122 offers optional rules to make the game play more like a story or
a film, which is for minor NPCs only; important foes fight just as player
characters do:

* ``minor_dead_at_zero_body``: a minor foe at 0 BODY drops dead.
* ``minor_stunned_is_dead``: whenever a Normal or Killing Damage attack would
  Stun a minor NPC, he is dead instead (6E2 p.122).
* ``minor_hit_counting``: the GM does not need not track a minor foe's exact
  STUN and BODY, only how many hits he takes: the weakest go down to one
  successful Attack Roll, and a two-hit foe needs two, or one made by 2 or more
  (6E2 p.122). A hit made by N or more counts as N (at least 1).

A minor NPC is a combatant with ``minor_hits`` set (the GM's call when he
seats the fight); which rules apply is the campaign template's.

RULINGS, stated:

* An attack counts for these rules when it does Normal or Killing damage
  (``damage_type``), as the Stunned rule says in so many words; a Mental
  Blast, an Entangle or a Drain does not.
* Under hit counting his STUN and BODY are still rolled and folded, as the
  book has the players keep rolling damage to hide what he is doing (6E2 p.122),
  so he can still be knocked out by them. What the rule adds is the death.
  The book's a very good roll may count as making the Attack Roll by 1 or 2
  more (6E2 p.122) is the GM's discretion and is not applied.
"""
from __future__ import annotations

from typing import Any

#: The damage the minor-NPC rules count (6E2 p.122: a Normal or Killing Damage attack).
_COUNTED_DAMAGE = frozenset({"normal", "killing"})


def _killed_already(session: Any, combatant_id: str) -> bool:
    return any(getattr(e, "kind", "") == "MinorFoeKilled"
               and e.combatant_id == combatant_id for e in session.event_log)


def _attacks_on(session: Any, combatant_id: str):
    for e in session.event_log:
        if getattr(e, "kind", "") != "ActionResolved":
            continue
        payload = getattr(e, "result_payload", None) or {}
        if (payload.get("target_id") == combatant_id
                and payload.get("damage_type") in _COUNTED_DAMAGE):
            yield e, payload


def why_dead(session: Any, combatant_id: str) -> tuple[str, str] | None:
    """``(rule, cause event id)`` if a minor-NPC rule has killed him, else
    None. Reads the log and his vitals; writes nothing."""
    template = session.template
    combatant = session.combatants.get(combatant_id)
    hits_to_kill = getattr(combatant, "minor_hits", None)
    if combatant is None or hits_to_kill is None:
        return None
    if template.minor_dead_at_zero_body and int(combatant.state.current_body) <= 0:
        return "zero_body", ""
    landed = 0
    for event, payload in _attacks_on(session, combatant_id):
        if template.minor_stunned_is_dead and "Stunned" in (payload.get("status_changes") or ()):
            return "stunned", event.id
        if template.minor_hit_counting and payload.get("hit") is True:
            landed += max(1, int(payload.get("margin") or 0))
            if landed >= int(hits_to_kill):
                return "hits", event.id
    return None


def check_mooks(session: Any) -> Any:
    """Write a `MinorFoeKilled` for each minor NPC a rule has killed and no
    row says so yet. Called at the end of every Phase (`loop/run.py`)."""
    import uuid
    from datetime import datetime, timezone

    from kirby_combat.session.apply import apply_event
    from kirby_combat.session.events import MinorFoeKilled, make_author_engine

    for cid in list(session.combatants):
        if _killed_already(session, cid):
            continue
        dead = why_dead(session, cid)
        if dead is None:
            continue
        rule, cause = dead
        session = apply_event(session, MinorFoeKilled(
            id=str(uuid.uuid4()), session_id=session.id,
            sequence=len(session.event_log) + 1,
            timestamp=datetime.now(timezone.utc), author=make_author_engine(),
            combatant_id=cid, rule=rule, cause_event_id=cause,
        ))
    return session
