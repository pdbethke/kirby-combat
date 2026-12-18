"""from_dict — type-dispatched deserialization."""
from __future__ import annotations

from dataclasses import fields, is_dataclass
from datetime import datetime
from enum import Enum
from typing import Any, get_args, get_origin

# Populated below as modules are imported.
_TYPE_REGISTRY: dict[str, type] = {}


def _register(cls: type) -> None:
    _TYPE_REGISTRY[cls.__name__] = cls


def _ensure_registry() -> None:
    """Import types lazily to avoid circular deps."""
    if _TYPE_REGISTRY:
        return
    from kirby_world import (
        Scene, SceneBounds, Position, AmbientConditions, Surface, Wall, Hazard, HazardEffect,
    )
    from kirby_combat.models import (
        StatBlockCombatant, AttackPower, DefenseItem, CombatSkillLevel,
        DiceValues, AttackInput, ToHitResult, DamageResult,
        DefenseProfile, KnockbackResult, AttackResult,
        MovementCapability, FrameworkView, SlotView, EnduranceReserve,
        PricedSlotView,
    )
    # The rest of a combatant's derived views (see hero_view.CombatantSnapshot).
    from kirby_combat.hero_view import (
        DefenceTerms, MartialManeuverView, SlotDefenses, SlotEffect, SlotStep,
    )
    from kirby_combat.perception import SenseCapability
    from kirby_combat.side import Side
    from kirby_combat.vehicles import Vehicle, Passenger
    from kirby_combat.masscombat import Unit, UnitMorale
    from kirby_combat.breakables.object_combatant import ObjectCombatant
    from kirby_combat.session.timeline import (
        Timeline, ActingSlot, ActionIntent, HeldAction, AbortWindow,
    )
    from kirby_combat.session.combat_session import CombatSession
    # THE RULES THE FIGHT IS PLAYED UNDER. `CombatSession.template` is a
    # field like any other and `to_dict` has always written it, but it was
    # never registered here, so no saved session could be read back:
    # `from_dict` raised `unknown type 'CombatTemplate'` on the first one.
    from kirby_combat.template import CombatTemplate
    from kirby_combat.session.tie_rule import TieRule
    from kirby_combat.template import PageKnowledge
    # EVERY EVENT CLASS, DERIVED. This was a hand-written list beside the
    # import above, and it went stale silently: `VitalsChanged` -- the row
    # that now carries every point of STUN, BODY and END -- was in the
    # union, in `apply_event` and in the package's `__all__`, and
    # `from_dict` raised `unknown type 'VitalsChanged'` on it, so a
    # consumer persisting rows as JSON could not replay one point of
    # damage. Five more were missing with it (`BleedingSuffered`,
    # `PresenceApplied`, `PresenceFaded`, `ConstructDamaged`,
    # `ConstructSpawned`): six of twenty-eight.
    #
    # `EVENT_CLASSES` is `get_args(CombatEvent)` -- the union itself. An
    # event that exists is an event that deserialises, and there is no
    # second list to forget.
    from kirby_combat.session.events import EVENT_CLASSES, EventAuthor
    for cls in EVENT_CLASSES:
        _register(cls)
    # What a `RulingsStated` row carries (`kirby_combat.rulings`).
    from kirby_combat.rulings import Ruling
    _register(Ruling)
    # What a `GripsStated` / `WeaponGroupsStated` row carries.
    from kirby_combat.grips import Grip
    from kirby_combat.weapon_groups import WeaponGroup
    _register(Grip)
    _register(WeaponGroup)
    # What an `AttackPower` a Deadly Blow covers carries.
    from kirby_combat.models import DeadlyBlow, OnTop
    _register(DeadlyBlow)
    _register(OnTop)
    # What a `CalibresStated` row carries.
    from kirby_combat.ammunition import (
        Calibre, Carried, Clip, ClipOnGround, InGun, PlacedClip, WeaponCalibre,
    )
    _register(Calibre)
    _register(WeaponCalibre)
    # What the clip rows carry (`ClipsIssued`, `ClipsCarried`, `ClipsPlaced`).
    for cls in (Clip, InGun, Carried, ClipOnGround, PlacedClip):
        _register(cls)
    # What an `ArmorCoverageStated` row carries.
    from kirby_combat.armor_coverage import ArmorCoverage
    _register(ArmorCoverage)
    for cls in [
        Scene, SceneBounds, Position, AmbientConditions,
        Surface, Wall, Hazard, HazardEffect,
        StatBlockCombatant, AttackPower, DefenseItem, CombatSkillLevel,
        DiceValues, AttackInput, ToHitResult, DamageResult,
        DefenseProfile, KnockbackResult, AttackResult,
        Vehicle, Passenger, Unit, ObjectCombatant,
        Timeline, ActingSlot, ActionIntent, HeldAction, AbortWindow,
        CombatSession, CombatTemplate, EventAuthor,
        MovementCapability, FrameworkView, SlotView, EnduranceReserve,
        MartialManeuverView, SenseCapability, Side,
        SlotStep, SlotEffect, SlotDefenses, DefenceTerms, PricedSlotView,
    ]:
        _register(cls)
    # The shaped-attack modifiers an AttackPower carries
    # (`kirby_combat.power_modifiers`), so a rebuilt combatant still has
    # its Area, Damage Over Time, Side Effects and Increased END.
    from kirby_combat.power_modifiers import (
        AreaShape, AreaSpec, AreaTargeting, DamageOverTimeSpec, IncreasedEnd,
        SideEffectSeverity, SideEffectsSpec,
    )
    for cls in (AreaSpec, DamageOverTimeSpec, SideEffectsSpec, IncreasedEnd,
                AreaShape, AreaTargeting, SideEffectSeverity):
        _TYPE_REGISTRY[cls.__name__] = cls  # type: ignore[assignment]
    # kirby-cost's damage `Dice` (`AttackPower.unaugmented`): a NamedTuple,
    # so it crosses the wire as a list and `_coerce_field` rebuilds it.
    from kirby_cost.engine.damage import Dice
    _TYPE_REGISTRY["Dice"] = Dice  # type: ignore[assignment]
    # Enums register too so we can rehydrate enum-valued fields if needed.
    _TYPE_REGISTRY["UnitMorale"] = UnitMorale  # type: ignore[assignment]
    _TYPE_REGISTRY["TieRule"] = TieRule  # type: ignore[assignment]
    _TYPE_REGISTRY["PageKnowledge"] = PageKnowledge  # type: ignore[assignment]
    # Every timestamp is annotated `datetime`, which under PEP 563 arrives
    # here as the STRING "datetime"; unregistered, `_coerce_field`'s
    # datetime branch never matched and every event came back stamped with
    # a str. Nobody noticed because a str serialises to the same text.
    _TYPE_REGISTRY["datetime"] = datetime  # type: ignore[assignment]
    # `to_dict` still tags a StatBlockCombatant "Combatant" on the wire (a
    # pinned tag -- see to_dict.py -- so already-persisted sessions written
    # before the combatant-redesign rename keep loading). Accept BOTH tags
    # here so nothing written by either version fails: a fresh dict tagged
    # "StatBlockCombatant" already resolves via `_register` above (its
    # __name__); this line adds the old tag as a second name for the same
    # class.
    _TYPE_REGISTRY["Combatant"] = StatBlockCombatant


class FightPredates043(ValueError):
    """A recorded AttackPower with no `reduced_penetration`,
    `reduced_by_range` or `weapon_reach_m`, or a recorded DefenseItem with
    no `on_sheet`: the fight was recorded before kirby-combat 0.43.0 and
    must be re-recorded."""


class FightPredates044(ValueError):
    """A fight recorded before kirby-combat 0.44.0, which must be
    re-recorded: an AttackPower with no `line_of_sight` (an attack's maximum
    Range became the cost engine's, 6E1 p.129, p.344), or a framework slot
    with no `attacks` (a Compound Power slot is all its attack parts)."""


def _coerce_field(field_type: Any, value: Any) -> Any:
    """Best-effort coerce a primitive value into its declared type.

    Handles Enum subclasses (rehydrate from value), datetime ISO strings.
    `field_type` may be a string (PEP 563/forward ref) — we look it up in
    the type registry.
    """
    # Resolve string-typed (forward-ref) field types via the registry.
    resolved = field_type
    if isinstance(field_type, str):
        resolved = _TYPE_REGISTRY.get(field_type, field_type)

    if isinstance(resolved, type) and issubclass(resolved, Enum):
        if isinstance(value, resolved):
            return value
        try:
            return resolved(value)
        except (ValueError, KeyError):
            return value
    # A NamedTuple went over the wire as a list (`to_dict`); its own
    # fields, in order, rebuild it.
    if (isinstance(resolved, type) and issubclass(resolved, tuple)
            and hasattr(resolved, "_fields") and isinstance(value, list)):
        return resolved(*value)
    if resolved is datetime and isinstance(value, str):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            return value
    # CONTAINERS. JSON has a list and an object and nothing else, so a
    # frozenset, set or tuple goes over the wire as a list and comes back
    # as one unless its annotation says otherwise. This used to be two
    # top-level checks (`frozenset[...]`, `tuple[...]`), which missed
    # everything nested or bare: `CombatSession.statuses` (a dict OF
    # frozensets) came back holding lists and `record_status_changes`
    # raised on `frozenset - list`; `ActingSlot.lightning_reflexes_grants`
    # (a bare `tuple`) came back a list. Both were invisible to any test
    # that compared `to_dict` output, because a list and a frozenset
    # serialise alike.
    if isinstance(field_type, str):
        return _coerce_annotated(field_type, value)
    return value


def _split_args(inner: str, sep: str = ",") -> list[str]:
    """Split at top-level `sep` only ("str, tuple[int, int]" -> 2 parts)."""
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(inner):
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        elif ch == sep and depth == 0:
            parts.append(inner[start:i].strip())
            start = i + 1
    parts.append(inner[start:].strip())
    return [p for p in parts if p]


def _coerce_annotated(annotation: str, value: Any) -> Any:
    """Rebuild the containers a string annotation names, all the way down.

    Leaves are handed back to `_coerce_field` (enums, datetimes); anything
    it does not recognise passes through untouched, as before.
    """
    if value is None:
        return None
    annotation = annotation.strip()
    if annotation.startswith("Optional[") and annotation.endswith("]"):
        annotation = annotation[len("Optional["):-1]
    # A union: coerce against its one non-None arm. A union of two real
    # types is ambiguous from a JSON value alone, so it passes through.
    arms = [a for a in _split_args(annotation, "|") if a != "None"]
    if len(arms) != 1:
        return value
    annotation = arms[0]

    head, _, rest = annotation.partition("[")
    args = _split_args(rest[:-1]) if rest.endswith("]") else []
    if head in ("frozenset", "set", "tuple", "list") and isinstance(
            value, (list, tuple, set, frozenset)):
        if head == "tuple" and len(args) == 2 and args[1] == "...":
            items = [_coerce_annotated(args[0], v) for v in value]
        elif head == "tuple" and args:
            items = [_coerce_annotated(a, v) for a, v in zip(args, value)]
        elif args:
            items = [_coerce_annotated(args[0], v) for v in value]
        else:
            items = list(value)
        return {"frozenset": frozenset, "set": set, "tuple": tuple,
                "list": list}[head](items)
    if head == "dict" and isinstance(value, dict) and len(args) == 2:
        return {k: _coerce_annotated(args[1], v) for k, v in value.items()}
    if rest:
        return value
    if head in _TYPE_REGISTRY or head == "datetime":
        return _coerce_field(_TYPE_REGISTRY.get(head, datetime), value)
    return value


def _hero_combatant_from_dict(data: dict) -> Any:
    """Rehydrate a HeroCombatant snapshot back into an instance.

    Mirrors the to_dict projection: rebuild via a synthetic-hero stub
    that reports the snapshotted characteristic values. The original
    LoadedHero is NOT round-trippable through this path (intentional —
    snapshots are point-in-time, not the canonical character; spec §7).
    To resume a session against the canonical character, call
    ``HeroCombatant.from_build(...)`` or ``hero_combatant_from_db(...)``
    instead.
    """
    from kirby_combat.hero_view import HeroCombatant, HeroCombatState

    # Inline minimal stub hero (avoids importing the test fixture from
    # production code).
    class _SnapshotHero:
        def __init__(self, name: str, char_values: dict[str, int],
                     in_hero_id: bool,
                     other_char_values: dict[str, int] | None) -> None:
            self._in_hero_id = in_hero_id
            self._other_char_values = other_char_values
            self.name = name
            self.template_name = "snapshot"
            self.powers: list = []
            self.skills: list = []
            self.perks: list = []
            self.talents: list = []
            self.complications: list = []
            self.equipment: list = []
            self._char_values = char_values

        def characteristic_value(self, xmlid: str) -> int:
            return self._char_values.get(xmlid.upper(), 0)

        def temporal_characteristic(self, xmlid: str, ctx=None) -> int:
            # A man recorded in BOTH identities (``other_identity``) answers
            # for the one he is in now: the values above are the identity he
            # was recorded in, and the other identity's are recorded beside
            # them (6E1 p.386).
            if (ctx is not None and self._other_char_values is not None
                    and bool(ctx.in_hero_id) != self._in_hero_id):
                return self._other_char_values.get(xmlid.upper(), 0)
            # A snapshot has no purchase list to walk (self.powers is
            # empty above), so there is nothing conditional left to
            # apply — the snapshotted value already IS the temporal
            # value at the moment it was recorded. Consequence: this
            # is frozen, not live. Flipping identity on a rehydrated
            # combatant (``restored.state.in_hero_id = False``) is a
            # silent no-op in both directions — the stats stay exactly
            # what they were at record time regardless of ``ctx``.
            # Anyone needing a real identity flip must resume against
            # the canonical character via ``HeroCombatant.from_build(...)``
            # or ``hero_combatant_from_db(...)`` instead of this stub.
            return self.characteristic_value(xmlid)

    # The characteristic values the snapshot's stats are built from must be
    # the ones BEFORE drains and aids, because combat_stats() applies those to
    # whatever the hero reports. Reading the current (already-adjusted) values
    # applied every drain twice.
    #
    # "undrained" is written by to_dict whenever there is anything to apply.
    # Snapshots recorded before it existed are reconstructed by adding the
    # recorded adjustment back: exact, EXCEPT where a drain hit its floor and
    # clamped, which destroys the amount really taken — the same reason the
    # opening row exists in kirby-api rather than the log being walked
    # backwards.
    adjusted = data
    if "undrained" in data:
        adjusted = {**data, **data["undrained"]}
    elif data.get("drains") or data.get("aids"):
        adjusted = dict(data)
        for stat, delta in (data.get("drains") or {}).items():
            if stat in adjusted:
                adjusted[stat] = adjusted[stat] + delta
        for stat, delta in (data.get("aids") or {}).items():
            if stat in adjusted:
                adjusted[stat] = adjusted[stat] - delta

    data = adjusted
    char_values = {
        "OCV": data["ocv"], "DCV": data["dcv"],
        "OMCV": data["omcv"], "DMCV": data["dmcv"],
        "SPD": data["spd"], "DEX": data["dex"], "EGO": data["ego"],
        # .get, not [...]: snapshots written before 2026-08-26 have no
        # "int_" key, and a recorded combat must still replay.
        "INT": data.get("int_", 0),
        "STR": data["str_"], "CON": data["con"], "PRE": data["pre"],
        "REC": data["rec"],
        "PD": data["pd"], "ED": data["ed"],
        "STUN": data["max_stun"], "BODY": data["max_body"],
        "END": data["max_end"],
    }
    other_record = data.get("other_identity")
    hero = _SnapshotHero(
        name=data["name"], char_values=char_values,
        in_hero_id=bool(data.get("in_hero_id", True)),
        other_char_values=(None if other_record is None
                           else dict(other_record["characteristics"])),
    )
    if "slot_points" not in data:
        # No default: an absent split is a missing decision, not an empty
        # one. Fights recorded before the Multipower split (which carried
        # `active_slot_per_framework`, written by nothing) are disposable.
        old = ("it carries the retired `active_slot_per_framework`, so it was "
               "written before Multipower splits; such fights are not "
               "readable, re-create the fight"
               if "active_slot_per_framework" in data else
               "the key is required")
        raise ValueError(
            f"combatant {data.get('id')!r} has no `slot_points`: {old}")
    if "standing_splits" not in data:
        # Required, like `slot_points`: a snapshot written before standing
        # splits (spec §5.5a) cannot say which presets the player had.
        raise ValueError(
            f"combatant {data.get('id')!r} has no `standing_splits`: the key "
            f"is required (written before Multipower splits; re-create the "
            f"fight)")
    from kirby_combat.framework import StandingSplit

    state = HeroCombatState(
        current_stun=int(data["current_stun"]),
        current_body=int(data["current_body"]),
        current_end=int(data["current_end"]),
        statuses=set(data.get("statuses") or []),
        drains=dict(data.get("drains") or {}),
        aids=dict(data.get("aids") or {}),
        # Absent from snapshots written before Adjustments reached a power's
        # dice, which recorded none.
        adjusted_dice=dict(data.get("adjusted_dice") or {}),
        doubling=_doubling(data.get("doubling")),
        used_charges=dict(data.get("used_charges") or {}),
        slot_points={fw: dict(slots) for fw, slots in data["slot_points"].items()},
        standing_splits={
            fw: tuple(StandingSplit(name=sp["name"], points=dict(sp["points"]),
                                    standard=bool(sp["standard"]),
                                    position=int(sp["position"]))
                      for sp in splits)
            for fw, splits in data["standing_splits"].items()},
        last_acted_segment=data.get("last_acted_segment"),
        aborted=bool(data.get("aborted", False)),
        in_hero_id=bool(data.get("in_hero_id", True)),
        # Absent from snapshots written before the minor-NPC rules (0.28):
        # nobody was killed by one.
        dead_by_minor_rule=bool(data.get("dead_by_minor_rule", False)),
    )
    hc = HeroCombatant(
        id=data["id"],
        hero=hero,  # type: ignore[arg-type]
        state=state,
        knockback_resistance=int(data.get("knockback_resistance", 0)),
        side=from_dict(data["side"]),
        snapshot=_snapshot_from_dict(data),
        # Absent from snapshots written before 0.28: nobody was a minor NPC.
        minor_hits=data.get("minor_hits"),
        # Absent from snapshots written before squads: in no squad.
        squad=data.get("squad"),
    )
    return hc


#: The keys a snapshot must carry to describe a combatant that can fight.
#: NOT defaulted, and deliberately: the shape they replace defaulted every
#: one of them to empty, and an empty `attacks` list is a legal combatant --
#: so a rebuilt fighter with no attacks, no maneuvers, no frameworks and no
#: Combat Skill Levels resolved perfectly well and did nothing. A recording
#: written before this release cannot answer these questions at all, and
#: says so here rather than at the end of a fight that did no damage.
_REQUIRED_SNAPSHOT_KEYS = (
    "rpd", "red", "md", "power_defense", "flash_defense",
    "reach_m", "swimming_m", "str_source_id", "side",
    "attacks", "defenses", "csls", "senses", "movement", "reserves",
    "maneuvers", "frameworks", "is_npc", "is_mentalist", "has_combat_sense",
    "has_self_contained_breathing", "skill_rolls", "defence_terms",
    "slot_characteristics", "slot_defence_terms", "slot_defenses",
)

#: What an `IdentityRecord` on the wire must carry: the same views (his
#: ``side`` is the combatant's, not an identity's) and that identity's
#: characteristics.
_REQUIRED_IDENTITY_KEYS = (
    *(k for k in _REQUIRED_SNAPSHOT_KEYS if k != "side"),
    "characteristics", "in_hero_id", "instant_change",
)


def _snapshot_from_dict(data: dict) -> Any:
    """Rebuild the recorded views. See `hero_view.CombatantSnapshot`."""
    from kirby_combat.hero_view import CombatantSnapshot

    missing = [k for k in _REQUIRED_SNAPSHOT_KEYS if k not in data]
    if missing:
        raise ValueError(
            f"combatant snapshot {data.get('id')!r} is missing "
            f"{missing} -- it was recorded by an older kirby-combat that "
            f"did not carry them (before 0.18.1 a snapshot carried no "
            f"attacks, defenses, skills, senses, movement, maneuvers, "
            f"frameworks or Combat Skill Levels; Endurance Reserves came "
            f"later still). Re-record it from the canonical character with "
            f"HeroCombatant.from_build(...)."
        )
    from kirby_combat.hero_view import IdentityRecord

    # Old fights are disposable: a slot recorded without its ladder cannot be
    # split by a rebuilt combatant, and there is no compatibility path.
    for record in (data, data.get("other_identity") or {}):
        for fw in record.get("frameworks", ()):
            for slot in fw.get("slots", ()):
                if "attacks" not in slot:
                    raise FightPredates044(
                        f"combatant snapshot {data.get('id')!r}: slot "
                        f"{slot.get('slot_id')!r} of framework "
                        f"{fw.get('framework_id')!r} has no `attacks` --- it "
                        "was recorded before 0.44.0, when a slot carried one "
                        "`attack` and a Compound Power slot showed only its "
                        "last attack part. Re-record it from the canonical "
                        "character with HeroCombatant.from_build(...).")
                if "steps" not in slot:
                    raise ValueError(
                        f"combatant snapshot {data.get('id')!r}: slot "
                        f"{slot.get('slot_id')!r} of framework "
                        f"{fw.get('framework_id')!r} has no `steps` --- it was "
                        "recorded before snapshots held each slot's priced "
                        "ladder (6E1 p.402-404), so a rebuilt combatant could "
                        "not split his reserve as the live one did. Re-record "
                        "it from the canonical character with "
                        "HeroCombatant.from_build(...).")

    # A recording made before `other_identity` existed recorded one identity,
    # which is what None says; a current one always writes the key.
    other = data.get("other_identity")
    # HIS OTHER IDENTITY'S VIEWS ARE THE SAME VIEWS (`IdentityRecord`), so an
    # old one is refused by name as his own are, not with a bare KeyError.
    if other is not None:
        missing = [k for k in _REQUIRED_IDENTITY_KEYS if k not in other]
        if missing:
            raise ValueError(
                f"combatant snapshot {data.get('id')!r}: his other identity "
                f"is missing {missing} -- it was recorded by an older "
                "kirby-combat that did not carry them. Re-record it from the "
                "canonical character with HeroCombatant.from_build(...).")
    return _views_from_dict(
        data, CombatantSnapshot,
        in_hero_id=bool(data.get("in_hero_id", True)),
        other_identity=None if other is None else IdentityRecord(
            views=_views_from_dict(
                other, CombatantSnapshot,
                in_hero_id=bool(other["in_hero_id"]), other_identity=None),
            characteristics={str(k): int(v)
                             for k, v in other["characteristics"].items()},
            instant_change=bool(other["instant_change"]),
        ),
    )


def _views_from_dict(data: dict, CombatantSnapshot, *, in_hero_id: bool,
                     other_identity) -> Any:
    """One identity's recorded views."""
    return CombatantSnapshot(
        rpd=int(data["rpd"]),
        red=int(data["red"]),
        md=int(data["md"]),
        power_defense=int(data["power_defense"]),
        flash_defense=int(data["flash_defense"]),
        reach_m=float(data["reach_m"]),
        str_source_id=data["str_source_id"],
        swimming_m=float(data["swimming_m"]),
        attacks=[from_dict(a) for a in data["attacks"]],
        defenses=[from_dict(d) for d in data["defenses"]],
        csls=[from_dict(c) for c in data["csls"]],
        senses=[from_dict(x) for x in data["senses"]],
        movement=[from_dict(m) for m in data["movement"]],
        reserves=[from_dict(r) for r in data["reserves"]],
        maneuvers=[from_dict(m) for m in data["maneuvers"]],
        frameworks=[from_dict(f) for f in data["frameworks"]],
        is_npc=bool(data["is_npc"]),
        is_mentalist=bool(data["is_mentalist"]),
        has_combat_sense=bool(data["has_combat_sense"]),
        has_self_contained_breathing=bool(
            data["has_self_contained_breathing"]),
        skill_rolls={str(k): int(v) for k, v in data["skill_rolls"].items()},
        defence_terms=from_dict(data["defence_terms"]),
        slot_characteristics={
            str(sid): {str(x): int(v) for x, v in c.items()}
            for sid, c in data["slot_characteristics"].items()},
        slot_defence_terms={
            str(sid): from_dict(t) for sid, t in data["slot_defence_terms"].items()},
        slot_defenses={
            str(sid): from_dict(share)
            for sid, share in data["slot_defenses"].items()},
        in_hero_id=in_hero_id,
        other_identity=other_identity,
    )



def from_dict(data: Any) -> Any:
    """Reverse of to_dict. Non-dict inputs pass through."""
    if data is None or isinstance(data, (int, float, str, bool)):
        return data
    if isinstance(data, list):
        return [from_dict(x) for x in data]
    if isinstance(data, dict):
        _ensure_registry()
        type_name = data.get("__type__")
        if type_name is None:
            return {k: from_dict(v) for k, v in data.items()}
        # HeroCombatant: special-case path (not a flat dataclass-fields
        # roundtrip — see _hero_combatant_from_dict for the reconstruction).
        if type_name == "HeroCombatant":
            return _hero_combatant_from_dict(data)
        cls = _TYPE_REGISTRY.get(type_name)
        if cls is None:
            raise TypeError(f"unknown type {type_name!r}")
        if not is_dataclass(cls):
            raise TypeError(f"type {type_name!r} is not a dataclass")
        from kirby_combat.session.events import BaseEvent
        if isinstance(cls, type) and issubclass(cls, BaseEvent):
            # AN OLD ROW IS WALKED UP TO TODAY'S SHAPE FIRST
            # (`session.event_formats`): its kind's upgrade steps, in order.
            from kirby_combat.session.event_formats import upgrade
            kind = next(f.default for f in fields(cls) if f.name == "kind")
            data = upgrade(kind, data, cls.FORMAT)
        elif type_name == "AttackPower" and (
                missing := [k for k in ("reduced_penetration", "reduced_by_range",
                                        "weapon_reach_m")
                            if k not in data]):
            # Old fights are disposable (Peter, 2026-12-03: "you can nuke
            # the old fights"), as for a slot recorded without its `steps`:
            # no upgrade and no key-absence fallback.
            raise FightPredates043(
                f"attack {data.get('name')!r} (source {data.get('source_id')!r}) "
                f"was recorded without {', '.join(f'`{k}`' for k in missing)}: "
                "the fight predates kirby-combat 0.43.0, when Reduced "
                "Penetration (6E1 p.388) began to split an attack's BODY, "
                "Reduced By Range (6E1 p.388) to thin it with distance, and "
                "an attack to carry its weapon's own Reach (6E2 p.201). "
                "Re-record it from the canonical character with "
                "HeroCombatant.from_build(...).")
        elif type_name == "AttackPower" and "line_of_sight" not in data:
            # Old fights are disposable (Peter, 2026-12-03), as above.
            raise FightPredates044(
                f"attack {data.get('name')!r} (source {data.get('source_id')!r}) "
                "was recorded without `line_of_sight`: the fight predates "
                "kirby-combat 0.44.0, when an attack's maximum Range became "
                "10m a base point (6E1 p.129) and a Line Of Sight attack "
                "stopped being read as metres (6E1 p.344). Re-record it "
                "from the canonical character with HeroCombatant.from_build(...).")
        elif type_name == "DefenseItem" and "on_sheet" not in data:
            # Same: a defense recorded before 0.43.0 does not say whether
            # its points are on the stat block (`DefenseItem.on_sheet`).
            raise FightPredates043(
                f"defense {data.get('name')!r} was recorded without "
                "`on_sheet`: the fight predates kirby-combat 0.43.0, when "
                "each point of defense began to be counted once (6E1 "
                "p.275). Re-record it from the canonical character with "
                "HeroCombatant.from_build(...).")
        kwargs: dict[str, Any] = {}
        for f in fields(cls):
            # Skip init=False fields (e.g., the `kind` Literal on each event
            # subclass) — they auto-populate via __init__ default.
            if not f.init:
                continue
            if f.name in data:
                raw = from_dict(data[f.name])
                kwargs[f.name] = _coerce_field(f.type, raw)
            elif f.name == "int_":
                # StatBlockCombatant snapshots written before 2026-08-26
                # have no "int_" key. Default it rather than raising, so
                # a recorded combat can still replay.
                kwargs["int_"] = 0
        return cls(**kwargs)
    raise TypeError(f"cannot deserialize {type(data).__name__}")


def _doubling(value):
    """A combatant state's ruling on doubling; None before terms are stated."""
    from kirby_cost.engine.damage import Doubling

    return None if value is None else Doubling(value)
