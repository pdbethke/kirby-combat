"""Per-kind event formats, and the steps that walk an old row up to today.

Two-databases spec §6, R2. Each event class declares ``FORMAT`` (a
``ClassVar[int]`` on `BaseEvent`, 1 unless the class says otherwise), and
`to_dict` stamps it on every row as ``__format__``. A version per KIND, not
one global number (Peter, 2026-11-24: "sep events"): only the kinds whose
shape changes move, and each carries its own upgrade steps.

WHEN A KIND'S SHAPE CHANGES: raise its ``FORMAT`` by one and add
``UPGRADES[(kind, old_format)]``, a function from a row in ``old_format``
to the same row in ``old_format + 1``. Never edit an existing step: rows in
storage were written against it. `tests/serialization/test_event_formats.py`
refuses a kind whose chain has a gap.

THE ONE INFERRED STAMP. Rows written by kirby-combat 0.39.x and earlier
carry no ``__format__``. They are their kind's first format, by history
rather than by default: stamping did not exist, and every kind was at its
first format then. `UNSTAMPED_ROWS_ARE_FORMAT` names that fact; nothing
else is ever inferred.
"""
from __future__ import annotations

from collections.abc import Callable

#: Rows written before stamping existed (kirby-combat <= 0.39.x).
UNSTAMPED_ROWS_ARE_FORMAT = 1

#: (kind, format) -> the step from that format to the next.
UPGRADES: dict[tuple[str, int], Callable[[dict], dict]] = {}


def _fight_terms_gain_gear(row: dict) -> dict:
    """FightTermsStated format 1 -> 2: the row gains ``gear``.

    Every fight logged at format 1 (and every unstamped, pre-0.40 row)
    predates money gear (2026-12-02): gear was bought with character points
    and nothing else existed. So all of them were POINTS fights. That is a
    historical fact about those rows, not a default for new ones: a format-2
    row without ``gear`` is refused (`ending.gear_of`).
    """
    return {**row, "gear": "points"}


UPGRADES[("FightTermsStated", 1)] = _fight_terms_gain_gear


def _fight_terms_gain_real_objects(row: dict) -> dict:
    """FightTermsStated format 2 -> 3: the row gains ``real_objects``.

    Every fight logged at format 2 predates realistic ammunition
    (2026-12-08): none tracked real objects, so all of them gain False. That
    is a historical fact about those rows, as format 1 -> 2 writes
    ``gear="points"``, not a default for new ones: a format-3 row without
    ``real_objects`` is refused (`ending.real_objects_of`)."""
    return {**row, "real_objects": False}


UPGRADES[("FightTermsStated", 2)] = _fight_terms_gain_real_objects


def _fight_terms_gain_doubling(row: dict) -> dict:
    """FightTermsStated format 3 -> 4: the row gains ``doubling``.

    Every fight logged at format 3 predates the GM's ruling on doubling
    (2026-12-18): the engine cut what his STR added to double the weapon and
    nothing else (6E2 p.99), so all of them gain "strength". A historical
    fact about those rows, not a default for new ones: a format-4 row
    without ``doubling`` is refused (`ending.doubling_of`)."""
    return {**row, "doubling": "strength"}


UPGRADES[("FightTermsStated", 3)] = _fight_terms_gain_doubling


def _session_ended_gains_reason(row: dict) -> dict:
    """SessionEnded format 1 -> 2: the row gains ``reason``.

    Every end logged at format 1 predates the GM's stated reason for calling a fight
    (2026-12-20): none recorded one, so all of them gain None, which is also what an end nobody
    called carries today. A historical fact about those rows, not a default for new ones:
    `ending.call_fight` refuses a call without a reason."""
    return {**row, "reason": None}


UPGRADES[("SessionEnded", 1)] = _session_ended_gains_reason


def _clip_changed_gains_clip_id(row: dict) -> dict:
    """ClipChanged format 1 -> 2: the row gains ``clip_id``.

    Every reload logged at format 1 predates realistic ammunition
    (2026-12-08): each was a fresh clip in a pool, counted per supply, and
    none loaded a tracked clip. ``""`` is that historical fact, the meaning
    a new row without a clip still has (`ammunition.clips` ignores it)."""
    return {**row, "clip_id": ""}


UPGRADES[("ClipChanged", 1)] = _clip_changed_gains_clip_id


class UnknownEventFormat(Exception):
    """A row in a format this engine cannot read: newer than the kind's
    ``FORMAT``, or older with no upgrade step to walk it up."""


def upgrade(kind: str, row: dict, current: int) -> dict:
    """``row`` (a serialized event of ``kind``) walked up to ``current``."""
    version = row.get("__format__", UNSTAMPED_ROWS_ARE_FORMAT)
    if not isinstance(version, int) or version < 1:
        raise UnknownEventFormat(f"{kind} row has format {version!r}")
    if version > current:
        raise UnknownEventFormat(
            f"{kind} row is format {version}, newer than this engine's "
            f"{current}: read it with the engine that wrote it, or newer")
    while version < current:
        step = UPGRADES.get((kind, version))
        if step is None:
            raise UnknownEventFormat(
                f"{kind} row is format {version} and there is no upgrade "
                f"step from it (event_formats.UPGRADES)")
        row = step(row)
        version += 1
    return {**row, "__format__": current}


__all__ = ["UNSTAMPED_ROWS_ARE_FORMAT", "UPGRADES", "UnknownEventFormat", "upgrade"]
