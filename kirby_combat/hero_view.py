"""HD-shaped participant — wraps a kirby-cost LoadedHero.

This is the "Phase 2 redesign" participant that stands alongside the flat
``models.StatBlockCombatant``. See spec at
``kirby/docs/superpowers/specs/2026-04-30-kirby-combat-combatant-redesign.md``.

Status (2026-08-25): the dataclasses, ``from_build()``, ``combat_stats()``,
``attack_view()``, ``defense_view()``, and ``movement_view()`` are all
implemented. Stat derivation (``_compute_stats_from_hero``) reads
characteristics straight from the cost engine and walks HD powers for
resistant/mental/power/flash defenses; ``combat_stats()`` layers live
Drain/Aid deltas and the rPD/rED cap on top of that. There is no
``to_legacy()`` bridge any more — the resolution layer is driven
directly from these views.

Two things flagged in earlier commits as pending are still genuinely
open, not just stale text:
- Framework slot lookup (``_find_power`` / ``attack_view(slot_xmlid=...)``)
  finds a named slot under its parent framework, but there is no
  session-driven active-slot allocation yet.
- ``_compute_stats_from_hero`` splits FORCEFIELD/ARMOR/RESISTANTPROTECTION
  levels between PD and ED by assuming an even half-and-half split,
  because per-adder PD/ED parsing isn't wired up.

A known, tracked (not accidental) issue: a large share of this file
(``_compute_damage_dice``, ``_build_attack_power``,
``_power_to_defense_item``, ``_damage_type_for_power``,
``_modifier_levels``, ``_movement_capabilities``, and similar) derives
build facts from HD powers — work that, per the platform's stated
architecture, belongs to kirby-cost rather than the combat engine.
Moving it is deliberately out of scope here; it is tracked as §3c of
``kirby/docs/superpowers/specs/2026-08-25-combatant-redesign-addendum.md``.

Why this exists alongside ``models.StatBlockCombatant``:

- The flat stat block lops off power frameworks (Multipower / VPP /
  Elemental Control), modifiers (Reduced Endurance, Penetrating,
  AP, etc.), adders, and Compound power decomposition. Real HD
  characters can't be represented losslessly.
- HDC round-trip fidelity is a hard requirement (see kirby skill).
  The flat shape can't produce an equivalent HDC on export.
- The cost engine (``kirby_cost.io.hdc_loader.LoadedHero``) is
  already the canonical HD-shaped model. The combat engine should
  consume it directly.

Migration path is incremental: this file ships first as a non-breaking
addition. Resolution code (``to_hit``, ``damage``, ``defense``)
keeps its current signatures — it consumes the same flat
``AttackInput`` / ``AttackPower`` / ``DefenseItem`` records. What
changes is the *construction*: instead of hand-built records on the
caller side, a HeroCombatant builds them at attack time from its
LoadedHero + state.
"""
from __future__ import annotations

from kirby_combat.parts import parts_of
import contextlib

import re
import weakref
from dataclasses import dataclass, field, fields, replace
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, Optional

from kirby_cost.engine.csl import breadth_of, named_text
from kirby_cost.model.activation import (
    ActivationContext, CharacteristicState, Contribution,
)

from kirby_cost.model.modifiers import (
    find_modifier, has_modifier, modifier_levels,
)

from kirby_combat.models import BASE_REACH_M, AttackPower, DefenseItem, MovementCapability
from kirby_combat.side import Side
from kirby_combat.participant import CombatParticipant, Stunnable


#: The Mental Powers, per 6E1 p148. Owning any one of these is what makes a
#: character a mentalist for the purposes of the mental resolvers.
#: Deliberately excludes MENTALDEFENSE (a Defence Power) and MENTALAWARENESS
#: / CLAIRSENTIENCE (Senses) — those let you resist or perceive, not attack.
MENTAL_POWER_XMLIDS = frozenset({
    "EGOATTACK",        # Mental Blast
    "MENTALILLUSIONS",
    "MINDCONTROL",
    "MINDLINK",
    "MINDSCAN",
    "TELEPATHY",
})


#: Which ``HeroCombatStats`` fields ARE characteristics, and the HD xmlid of
#: each. A Drain or Aid naming one of these becomes a ``Contribution`` on that
#: characteristic; anything else (rpd/red/md/power_defense/flash_defense) is
#: bought as a Power in 6E and has no characteristic to attach to.
_CHARACTERISTIC_FOR_STAT: dict[str, str] = {
    "ocv": "OCV", "dcv": "DCV", "omcv": "OMCV", "dmcv": "DMCV",
    "spd": "SPD", "dex": "DEX", "ego": "EGO", "int_": "INT",
    "str_": "STR", "con": "CON", "pre": "PRE", "rec": "REC",
    "pd": "PD", "ed": "ED",
    "max_stun": "STUN", "max_body": "BODY", "max_end": "END",
}


if TYPE_CHECKING:                                  # pragma: no cover
    # Named in `framework_view`'s return annotation and imported only
    # inside the method body, so the annotation referred to nothing.
    from kirby_cost.engine.damage import Doubling

    from kirby_combat.models import EnduranceReserve, FrameworkView
    from kirby_combat.framework import StandingSplit
    # Avoid forcing kirby-cost import at module load time;
    # callers that don't use the new path won't pay the dep.
    from kirby_cost.io.hdc_loader import LoadedHero
    # Resolve the forward-ref on senses() -> list["SenseCapability"] (mirrors
    # how MovementCapability is imported, but lazily under TYPE_CHECKING —
    # perception imports hero_view at runtime, so a top-level import would
    # cycle). Perception isn't referenced here, so it's intentionally not
    # imported.
    from kirby_combat.perception import SenseCapability


# ─────────────────────────────────────────────────────────────────────────────
# Position — kept here for now to avoid a Scene import cycle. Will move to
# kirby_combat.scene when migration step 3 lands.
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class Position:
    """3D position in the active Scene's coordinate space (meters)."""

    x: float = 0.0
    y: float = 0.0
    z: float = 0.0


# ─────────────────────────────────────────────────────────────────────────────
# CombatState — runtime delta over a static LoadedHero
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class HeroCombatState:
    """Everything that changes during one combat session.

    The LoadedHero on a HeroCombatant is read-only during a session
    (ground truth from the HDC import). All run-time changes —
    damage taken, END spent, statuses applied, framework slot
    selection, charges burned — live here.
    """

    # Vital stat tracking
    current_stun: int
    current_body: int
    current_end: int
    #: Killed by one of the minor-NPC rules (`kirby_combat/mooks.py`): set
    #: by `apply_event` from a `MinorFoeKilled` row, read by `is_down`.
    dead_by_minor_rule: bool = False

    # Position + status
    position: Position = field(default_factory=Position)
    statuses: set[str] = field(default_factory=set)
    """Active conditions: {"stunned", "unconscious", "entangled", "flash:N", ...}.
    String tags chosen for serializability; richer status metadata can attach
    via separate dicts when needed."""

    # Framework slot allocation
    slot_points: dict[str, dict[str, int]] = field(default_factory=dict)
    """framework id -> slot id -> points allocated to that slot (0 = off).
    A framework with no entry has not been opened yet. Written only by the
    `SlotsAllocated` fold, which replaces one framework's entry whole."""
    standing_splits: dict[str, tuple["StandingSplit", ...]] = field(default_factory=dict)
    """framework id -> the player's named splits for it (spec §5.5a), as
    the consumer seated him: plain data the engine re-checks against the
    build in play before it offers one (`split_menu.presets_for`). Not
    changed by the fight."""

    # Adjustments (Aid/Drain/Transfer applied to this combatant)
    drains: dict[str, int] = field(default_factory=dict)
    """Stat name → -delta currently applied. Fade rate tracked separately."""
    aids: dict[str, int] = field(default_factory=dict)
    """Stat name → +delta currently applied."""
    adjusted_dice: dict[str, int] = field(default_factory=dict)
    """Attack power source id → whole dice added (+) or Drained (-), the
    projection of an Aid or Drain bought against that power (6E1 p.135,
    p.137). Written by `adjustments.project_onto` from the log, read by
    `HeroCombatant.attacks`."""
    doubling: "Doubling | None" = None
    """The GM's ruling on doubling (6E2 p.99; kirby-cost's `Doubling`), put
    here when the fight's terms are stated (`FightTermsStated`) and read by
    `HeroCombatant.attacks`. None until then: his attacks are as his sheet
    builds them, his STR no more than doubling a weapon."""

    # Charges
    used_charges: dict[str, int] = field(default_factory=dict)
    """Power xmlid → number of charges spent in this combat."""

    # Action state
    held_actions: list["Any"] = field(default_factory=list)
    """References to in-flight Held Actions; concrete shape comes from the
    session module in step 3."""
    last_acted_segment: Optional[int] = None
    aborted: bool = False
    """True if this combatant has aborted their next action this phase."""

    in_hero_id: bool = True
    """Whether the character is currently in their Hero identity.

    Purchases limited to that identity (the OIHID limitation) apply only when
    this is true. Defaults true: a character in a fight is overwhelmingly in
    costume, and defaulting the other way would silently weaken everyone whose
    abilities are bought that way.
    """


# ─────────────────────────────────────────────────────────────────────────────
# CombatStats — computed view of effective stats at a point in time
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class HeroCombatStats:
    """Effective stats AT A POINT IN TIME, derived from hero + state.

    This is what AttackInput.attacker actually needs for resolution.
    The resolution layer (``to_hit``, ``damage``, ``defense``,
    ``recovery``) reads from this — never directly from LoadedHero.

    Cheap to recompute per attack; we don't cache. If the cost engine
    ever becomes a hot-path bottleneck we can revisit.
    """

    # Combat values
    ocv: int
    dcv: int
    omcv: int
    dmcv: int
    spd: int

    # Primary characteristics
    dex: int
    ego: int
    # int_ used to sit here. It moved into the defaulted region below
    # (default 10) so this dataclass stays constructible by keyword
    # without INT — see int_'s new declaration for the rationale.
    str_: int
    con: int
    pre: int
    rec: int

    # Defenses
    pd: int
    ed: int
    rpd: int
    red: int
    md: int
    power_defense: int
    flash_defense: int

    # Vital pool maximums
    max_stun: int
    max_body: int
    max_end: int

    # Movement / reach
    reach_m: float = 0.0         # effective melee reach in metres (1m base + Stretching)

    #: 6E2 p.19 names INT as the GM's tie-break alternative to a DEX Roll.
    #: Carried here because timeline sorts on it; it was absent until
    #: 2026-08-26, which made timeline's INT branch dead code.
    #: Defaults to 10 — the HERO baseline for a normal human characteristic,
    #: and the value the old ``getattr(stats, "int_", ...)`` fallback used
    #: before INT was threaded through. A non-defaulted field would make an
    #: omission a construction error, which is right *inside* this repo but
    #: does not extend across the published-package boundary: kirby-api
    #: constructs combatants by keyword without always passing int_, and a
    #: TypeError there would ship as a breaking patch release.
    int_: int = 10


class WeaponUse(str, Enum):
    """Whether a bought maneuver is used barehanded, with a weapon, or both.

    6E2 p.92: a style that teaches its maneuvers with a weapon (Fencing) is
    used with one and he cannot use them with bare hands; any other style needs a
    Weapon Element to be used with a weapon, and is still usable barehanded.
    HD records the first half per maneuver (``USEWEAPON``) and the second as a
    WEAPON_ELEMENT purchase in the same Martial Arts section. PeterB's ruling
    (2026-11-13): HD's flag is trusted as stated --- the engine does not
    second-guess which weapon a Weapon Element was bought for, because a
    build's weapons carry no Weapon Familiarity category to check it against.
    """

    #: HD: not used with a weapon.
    BAREHANDED = "barehanded"
    #: HD: used with a weapon, and the character bought a Weapon Element.
    EITHER = "either"
    #: HD: used with a weapon, and no Weapon Element: a weapon style.
    WEAPON_ONLY = "weapon_only"


@dataclass(frozen=True)
class MartialManeuverView:
    """A combat-ready martial maneuver built from a character's OWN bought
    maneuver (not the static MARTIAL_MANEUVERS table). Feeds
    MartialArtsModifiers (actions/martial_arts.py) → resolve_attack.

    The boolean flags (is_attack/is_block/is_dodge/target_falls) are derived
    from the maneuver's raw EFFECT string — grounded in real character data
    (e.g. Martial Dodge effect="Dodge, Affects All Attacks, Abort";
    Martial Throw effect="[NORMALDC] +v/10, Target Falls").
    """

    maneuver_id: str       # stable id for declare(): "{xmlid}:{name}"
    name: str              # display/alias — what the menu shows ("Martial Dodge")
    ocv: int               # parsed flat OCV modifier (velocity → 0 at view time)
    dcv: int               # parsed flat DCV modifier
    #: The maneuver's own DCs PLUS every Extra Damage Class the character
    #: bought (6E2 p.92: an Extra Damage Class adds to every one of his Martial Maneuvers).
    dc_bonus: int
    #: The Extra Damage Classes in ``dc_bonus``: base damage for his unarmed
    #: maneuvers under a ruling on doubling (6E2 p.100).
    extra_dcs: int
    add_str: bool          # whether STR damage is added
    #: The damage family (``actions.maneuver_effects.ManeuverDamage``, a str
    #: Enum): from the EFFECT's damage token for a standard maneuver, from
    #: HD's damage-type code for a custom one. It was ``"killing"`` only for
    #: code 3 and ``"normal"`` for everything else, so a Killing Strike
    #: (token ``[KILLINGDC]``, code 0) read as Normal Damage.
    damage_type: str
    phase: str             # "1/2" | "full" | "none"
    category_is_ranged: bool
    reach_m: float         # HTH reach (0.0 if ranged)
    is_attack: bool        # makes a to-hit roll (False for Dodge/Escape/Block)
    is_block: bool         # reactive Block (abort-eligible)
    is_dodge: bool         # reactive Dodge (abort-eligible)
    target_falls: bool     # target knocked prone on a hit
    effect: str            # raw EFFECT string (display + future special handling)
    #: HD's DEFENSE attribute (Main6E.hdt): "SPECIAL" on Choke Hold, whose
    #: NND Life Support also stops (6E2 p.84); "NORMAL" / "NONE" elsewhere.
    hd_defense: str
    #: HD's INPUT --- the Sense Group a Martial Flash is bought against
    #: ("Sight", "Hearing"); "" when the maneuver takes none.
    sense_input: str
    #: Barehanded, with a weapon, or either (6E2 p.92; see ``WeaponUse``).
    weapon_use: WeaponUse

    def __post_init__(self) -> None:
        # A rebuilt snapshot hands the value back as its string.
        object.__setattr__(self, "weapon_use", WeaponUse(self.weapon_use))


# ─────────────────────────────────────────────────────────────────────────────
# CombatantSnapshot — every derived view, recorded once
# ─────────────────────────────────────────────────────────────────────────────


@dataclass
class CombatantSnapshot:
    """What a live ``HeroCombatant`` reports, recorded so a rebuilt one
    reports the same.

    THE DEFECT THIS CLOSES. ``serialization/to_dict`` projects a
    HeroCombatant to a flat snapshot and ``from_dict`` rebuilds it around a
    stub hero with no powers, no skills, no martial arts and no equipment.
    EVERY view on this class is derived from exactly those: ``attacks``
    walks ``hero.powers`` and ``hero.equipment``, ``csls`` walks
    ``hero.skills``, and ``defense_view``, ``senses``, ``movement_view``,
    ``maneuver_view``, ``framework_view``, ``has_combat_sense``,
    ``has_self_contained_breathing``, ``is_mentalist`` and
    ``skill_roll_value`` each walk one of them. So a round-tripped
    combatant reported NOTHING through any of them --- Dravik's three RKAs
    went in and none came back, and a rebuilt fight did no damage, had no
    maneuvers to declare, no framework reserve to spend, no Combat Skill
    Levels on any roll and no senses to see with.

    The previous attempt assigned two instance attributes,
    ``_snapshot_override_attacks`` and ``_snapshot_override_defenses``,
    which NOTHING in this engine ever read --- and which would not have
    reached the other seven views even if something had. It also
    monkeypatched ``combat_stats`` onto the instance, which
    ``dataclasses.replace`` drops (the same defect ``_SyntheticCombatant``
    was fixed for on 2026-09-06), so a rebuilt combatant lost its resistant
    defenses the first time it spent a point of END.

    ONE DOOR. ``CombatantSnapshot.of(live)`` reads every recorded view off a
    live combatant, and each view below returns the recorded value when a
    snapshot is present. The resolvers are untouched and unaware: they go on
    reading ``c.attacks``, ``c.csls``, ``c.senses()`` and get the same
    values either way. There is no second path through resolution, and
    nothing outside this class asks whether a combatant is a rebuilt one.

    FROZEN, NOT LIVE --- deliberately, and the same stance the stub hero
    already takes for characteristics: a snapshot is a point in time (spec
    §7), not the canonical character. What still moves after a rebuild is
    everything that hangs off ``state``: STUN, BODY, END, statuses, and
    Drains and Aids on characteristics, which ``combat_stats`` goes on
    applying. What does not move is anything only the build could answer ---
    a Multipower reallocated on the canonical character, a weapon picked up
    after the recording. To resume against the canonical character, call
    ``HeroCombatant.from_build(...)`` instead of rebuilding a snapshot.
    """

    #: The power-derived defenses. In 6E these are bought as Powers, not
    #: characteristics (6E1's Defense Powers), so unlike PD and ED they
    #: cannot be recomputed from the snapshot's characteristic values.
    rpd: int
    red: int
    md: int
    power_defense: int
    flash_defense: int
    #: Melee reach in metres --- 1m base plus Stretching, which is a power.
    reach_m: float
    #: Metres of Swimming. Recorded as the CAPABILITY, not as ``can_swim``'s
    #: verdict: that verdict also reads a session status which can be set or
    #: cleared after the rebuild, and freezing the answer would have made
    #: the status a no-op in one direction.
    str_source_id: Optional[str]
    swimming_m: float
    attacks: list[AttackPower]
    defenses: list[DefenseItem]
    csls: list
    senses: list
    movement: list[MovementCapability]
    #: His Endurance Reserves (6E1 p.205); their END left is folded from
    #: the log, not stored here.
    reserves: list
    maneuvers: list
    frameworks: list
    is_npc: bool
    is_mentalist: bool
    has_combat_sense: bool
    has_self_contained_breathing: bool
    #: Skill xmlid -> its 3d6 roll target, for every skill the character has
    #: a numeric roll for. ``skill_roll_value`` answers ``None`` for anything
    #: absent from here --- which is exactly what it answers live for a skill
    #: the character does not have.
    skill_rolls: dict[str, int]
    #: Everything bought's contribution to the defence half of the stat block
    #: (rPD/rED, MD, Power and Flash Defense, PD/ED as Powers), as written.
    #: A rebuilt combatant swaps each slot's terms for the rung its split
    #: picks and composes the stat block again (`compose_defences`).
    defence_terms: "DefenceTerms"
    #: Each framework slot's contribution to the characteristics AS WRITTEN
    #: (slot id -> {xmlid: amount}; a slot HD marks AFFECTS_TOTAL="No" adds
    #: nothing as written, and is absent). The recorded characteristics hold
    #: these; a rebuilt combatant swaps them for what his split's rung holds
    #: (`HeroCombatant._recorded_slot_shifts`, 6E1 p.402-404).
    slot_characteristics: dict
    #: Each framework slot's terms in ``defence_terms`` AS WRITTEN (slot id ->
    #: `DefenceTerms`), read off the same walk that totals ``defence_terms``
    #: (`defence_purchases`), so a PD/ED slot HD marks AFFECTS_TOTAL "No" holds
    #: no Resistant share here, as it holds none there. A rebuilt combatant
    #: takes these out and puts in the terms of the rung his split picks.
    #: Until 0.43.0's last fix he took out the full rung's terms, which the
    #: written total need not hold, and a Resistant PD slot read rPD -10 off.
    slot_defence_terms: dict
    #: Each framework slot's items in ``defenses`` AS WRITTEN (slot id ->
    #: `SlotDefenses`: its items and their place), off the same walk and
    #: classification, so a
    #: Hardened PD/ED slot HD marks AFFECTS_TOTAL "No" holds no item here,
    #: as it holds none there. A rebuilt combatant takes these out of the
    #: recorded items and puts in the ones his split's rung gives
    #: (`HeroCombatant.defense_view`). Until 0.44.0 he took out the full
    #: rung's items, which the written list need not hold.
    slot_defenses: dict
    #: The identity these views were recorded in (6E1 p.386). Read off the
    #: combatant's own state at record time, never assumed.
    in_hero_id: bool
    #: The same views in his OTHER identity, for a character who has two ---
    #: or ``None`` for one who has not, or a recording made before this
    #: field existed. See ``IdentityRecord``.
    other_identity: "IdentityRecord | None"

    @classmethod
    def of(cls, combatant: "HeroCombatant") -> "CombatantSnapshot":
        """Every recorded view, in BOTH identities when he has two.

        A combatant rebuilt from a snapshot changes identity through the
        same ``IdentityChanged`` row the live one did (``apply_event``), and
        a snapshot holding only the identity he started in could not say
        what he owns in the other. So the other is recorded beside it.
        """
        from dataclasses import replace as _replace

        other = None
        if combatant.has_alternate_identity():
            flipped = _replace(combatant, state=_replace(
                combatant.state, in_hero_id=not combatant.state.in_hero_id))
            other = IdentityRecord(
                views=cls._one(flipped, other_identity=None),
                characteristics=characteristic_values(flipped),
                instant_change=combatant.has_instant_change(),
            )
        return cls._one(combatant, other_identity=other)

    @classmethod
    def _one(cls, combatant: "HeroCombatant", *,
             other_identity: "IdentityRecord | None") -> "CombatantSnapshot":
        """Read every recorded view off a LIVE combatant.

        The only constructor ``to_dict`` uses, and it takes no arguments
        beyond the combatant, so a snapshot cannot be recorded half. A view
        added to ``HeroCombatant`` and not added here is caught by
        ``tests/serialization/test_a_rebuilt_combatant_is_the_same_combatant.py``,
        which derives the list of views to compare from the class's own
        public surface rather than from a list anybody keeps.
        """
        # THE BUILD, NOT WHAT A DISPEL LEFT OF IT. A snapshot is the views a
        # rebuilt combatant fights with for good; recording one with a
        # power switched off would leave it off after he restarts it
        # (`actions/dispel.py`).
        from kirby_combat.actions.dispel import original_hero

        if original_hero(combatant.hero) is not combatant.hero:
            combatant = replace(combatant, hero=original_hero(combatant.hero))
        # THE BUILD AS WRITTEN, NOT THE SPLIT. Every view below is recorded
        # with no framework opened, and each slot's priced ladder is recorded
        # beside them (`framework_view`), so a rebuilt combatant swaps each
        # slot's full rung for the one its split picks (6E1 p.402-404).
        # Recording the split in force would freeze it into the views.
        combatant = combatant._as_bought()
        stats = combatant.combat_stats()
        return cls(
            rpd=stats.rpd, red=stats.red, md=stats.md,
            power_defense=stats.power_defense,
            flash_defense=stats.flash_defense,
            reach_m=stats.reach_m,
            str_source_id=combatant._str_characteristic_id(),
            swimming_m=combatant.swimming_m(),
            attacks=list(combatant.unadjusted_attacks()),
            defenses=list(combatant.defenses),
            csls=list(combatant.csls),
            senses=list(combatant.senses()),
            movement=list(combatant.movement_view()),
            reserves=list(combatant.reserves()),
            maneuvers=list(combatant.maneuver_view()),
            frameworks=list(combatant.priced_framework_view()),
            is_npc=combatant.is_npc,
            is_mentalist=combatant.is_mentalist,
            has_combat_sense=combatant.has_combat_sense(),
            has_self_contained_breathing=(
                combatant.has_self_contained_breathing()),
            skill_rolls=combatant.skill_rolls(),
            defence_terms=combatant._defence_terms_as_written(),
            slot_characteristics=combatant._slot_characteristics_as_written(),
            slot_defence_terms=combatant._slot_defence_terms_as_written(),
            slot_defenses=combatant._slot_defenses_as_written(),
            in_hero_id=combatant.state.in_hero_id,
            other_identity=other_identity,
        )


@dataclass
class IdentityRecord:
    """What a two-identity character is in the identity he is NOT in.

    ``views`` is that identity's ``CombatantSnapshot`` (its own
    ``other_identity`` is ``None``: two identities, not a chain).
    ``characteristics`` is its stat block before any Drain or Aid, keyed as
    the snapshot hero reads them (``characteristic_values``), because the
    characteristics bought Only In Alternate Identity move with it.
    ``instant_change`` is whether the change takes No Time (``identity.py``).
    """

    views: CombatantSnapshot
    characteristics: dict[str, int]
    instant_change: bool


#: The characteristics a snapshot hero answers for, keyed as kirby-cost
#: names them, and the ``HeroCombatStats`` field each is read off.
_SNAPSHOT_CHARACTERISTICS = {
    "OCV": "ocv", "DCV": "dcv", "OMCV": "omcv", "DMCV": "dmcv", "SPD": "spd",
    "DEX": "dex", "EGO": "ego", "INT": "int_", "STR": "str_", "CON": "con",
    "PRE": "pre", "REC": "rec", "PD": "pd", "ED": "ed", "STUN": "max_stun",
    "BODY": "max_body", "END": "max_end",
}


def characteristic_values(combatant: "HeroCombatant") -> dict[str, int]:
    """His characteristics in his current identity, before Drains and Aids."""
    stats = _compute_stats_from_hero(
        combatant._build(),
        ActivationContext(in_hero_id=combatant.state.in_hero_id),
        combatant._recorded_slot_shifts(),
        purchases=combatant._defence_purchases(),
        slots=combatant._held_slots())
    return {k: int(getattr(stats, f)) for k, f in _SNAPSHOT_CHARACTERISTICS.items()}


_ATTACK_XMLIDS = frozenset({
    "ENERGYBLAST", "RKA", "HKA", "EGOATTACK", "MENTALBLAST",
    "KILLINGATTACKRANGED", "KILLINGATTACKHTH",
    "HANDTOHANDATTACK", "HA",
})

#: The powers `_compute_stats_from_hero` totals: Resistant Protection and its
#: older names, the Mental / Power / Flash Defense powers, and PD / ED bought
#: as powers. A framework slot of one of these is priced at its split before
#: it is totalled. (NAKEDMODIFIER is an Advantage with no levels to ladder, so
#: it is read as bought.)
_STAT_POWER_XMLIDS = frozenset({
    "FORCEFIELD", "RESISTANTPROTECTION", "ARMOR", "PD", "ED",
    "MENTALDEFENSE", "POWERDEFENSE", "FLASHDEFENSE",
})


#: What marks a slot id `_slot_id_of` made up for a purchase with no id of
#: its own (`slot_id_is_stable`).
_PROCESS_LOCAL = "#"


def _slot_id_of(power) -> str:
    """A purchase's slot id: its object id, or --- for one with none --- its
    xmlid and the process id of the object. The one formula every reader of
    framework slots shares; the id-less form is stable only within a process
    call, so it must never be stored (`slot_id_is_stable`)."""
    raw_id = str(getattr(power, "id", "") or "")
    return raw_id or f'{(getattr(power, "xmlid", "") or "").upper()}{_PROCESS_LOCAL}{id(power)}'


def slot_id_is_stable(slot_id: str) -> bool:
    """Whether a slot id names the purchase in any process, i.e. is its own
    HD id and not the process-local stand-in `_slot_id_of` gives a purchase
    with none. A split is keyed on slot ids and outlives the process (the
    log, a snapshot), so a framework with an unstable one cannot be split."""
    return _PROCESS_LOCAL not in str(slot_id)


def _priced_at(power, points: int, *, hero):
    """The power as it stands holding ``points`` Active Points of its slot
    (6E1 p.402-404), or None when it holds none or not even its first step
    fits. The priced COPY is kirby-cost's (`levels_within`); this does no
    cost arithmetic. A slot holding its full cost is the power itself.
    `NotLadderable` (a power with no steps) is raised, not swallowed.
    ``hero`` is the build the power is bought on (kirby-cost words a rung
    with him as its active hero)."""
    from kirby_cost.engine.allocation import NotLadderable, levels_within

    if points <= 0:
        return None
    if points >= int(power.active_cost):
        return power
    try:
        fit = levels_within(power, points, hero=hero)
    except NotLadderable:
        raise
    except ValueError:
        return None             # not even the first step fits
    return fit.power if fit.levels > 0 else None


def _try_attack(power, *, str_for_augmentation: int, hero):
    """The attack a power builds, or None when it is not one that builds.
    ``hero`` is the build he fights from: a melee attack's Reach is his own
    (6E2 p.54) plus its weapon's (`weapon_reach_m`, 6E2 p.201)."""
    from kirby_combat.talents.dc_talents import with_dc_talents

    try:
        attack = _weapon_alone(power, str_for_augmentation=str_for_augmentation,
                               hero=hero)
    except (ValueError, TypeError, AttributeError):
        return None
    if attack.xmlid in _HAND_TO_HAND_XMLIDS and not (attack.damage_dice or attack.half_die):
        return None         # an HA with under ½d6 of STR behind it (6E1 p.231)
    # Outside the net above: a fault reading a Talent is not "no attack".
    return with_dc_talents(attack, power, hero)


@dataclass
class SlotEffect:
    """What one framework slot gives a fighter at some number of points
    (6E1 p.402-404): the attack it is, the defences it adds, the movement
    modes it grants and what it adds to the stat block. Any may be empty.

    ``attacks`` is every attack the slot holds: the slot's own, or, for a
    Compound Power slot (6E1 p.119), each part's that is one, in build
    order. Until 0.44.0 it was one ``attack``, and a Compound slot's parts
    were in none of these fields."""

    attacks: list[AttackPower]
    defenses: list[DefenseItem]
    movement: list[MovementCapability]
    #: What it adds to the stat block's defence half (rPD/rED, MD, Power and
    #: Flash Defense, PD/ED bought as Powers), as terms, so they are composed
    #: with the natural PD/ED as live and not added to a total.
    defence: "DefenceTerms"
    #: What it adds to the characteristics (a +30 STR slot: ``{"STR": 30}``),
    #: as the slot HOLDS it (kirby-cost's `contribution_from_held_slot`), by
    #: characteristic xmlid. A rebuilt combatant shifts his recorded
    #: characteristics by it (`HeroCombatant._recorded_slot_shifts`).
    characteristics: dict

    @classmethod
    def nothing(cls) -> "SlotEffect":
        return cls(attacks=[], defenses=[], movement=[],
                   defence=DefenceTerms.none(), characteristics={})


@dataclass
class SlotDefenses:
    """One framework slot's share of the recorded defense items AS WRITTEN
    (`CombatantSnapshot.slot_defenses`): its ``items``, and ``at``, the index
    in the written `defenses` list where the walk (`defence_purchases`)
    reads the slot, so its items begin there. A slot that wrote no items
    still has a place: a rebuilt combatant puts the items his split's rung
    gives at ``at``, where the live walk puts them, and not at the head of
    the list (review M1 of batch A). A slot the walk never reached (its
    framework off in this identity) takes its framework's place."""

    at: int
    items: list[DefenseItem]


@dataclass
class SlotStep:
    """One rung of a slot's priced ladder: holding ``points`` Active Points
    the slot is ``display`` (kirby-cost's words for it: "Blast 6d6"; "" at
    0) and has ``effect``. Recorded in a snapshot so a
    rebuilt combatant needs no build to price a split (kirby-cost's
    `ladder` prices it; nothing here does)."""

    points: int
    display: str
    effect: SlotEffect


def _held_characteristics(held) -> dict:
    """``{characteristic xmlid: amount}`` a slot adds holding ``held`` (the
    purchase at its share), read by kirby-cost (`contribution_from_held_slot`);
    empty for anything that is not a characteristic the stat block reads."""
    from kirby_cost.model.activation import contribution_from_held_slot

    c = contribution_from_held_slot(held)
    if c is None or c.xmlid not in _CHARACTERISTIC_SLOT_XMLIDS:
        return {}
    return {c.xmlid: int(c.delta)}


def _slot_contribution(power, points: int, *, str_for_augmentation: int,
                       hero, in_play) -> SlotEffect:
    """What ``power`` gives when its slot holds ``points`` Active Points.

    A pure function of the power and the points, plus the one piece of the
    fighter an attack is built against (his STR, which augments a Hand-To-Hand
    attack): nothing read from a session or a log, so a step of a ladder can
    be recorded as one. Nothing at 0 points. ``hero`` as for `_priced_at`.

    A slot with PARTS (a Compound Power, 6E1 p.119) gives what each part in
    play gives (``in_play(part)``, his identity's test, as the live walks
    ask it), read as the live walks read them: a part is no slot, so it is
    as bought and its PD/ED counted where HD's own flag says
    (`pd_ed_points` with no held slot). kirby-cost prices a Compound slot
    only as bought (it has no ladder), so it is on in full or off.
    """
    priced = _priced_at(power, points, hero=hero)
    if priced is None:
        return SlotEffect.nothing()
    reads = [(priced, PdEdPoints.ON_SHEET)]
    seen = {id(priced)}

    def descend(obj) -> None:
        for part in parts_of(obj):
            if id(part) in seen or not in_play(part):
                continue
            seen.add(id(part))
            reads.append((part, pd_ed_points(part, in_equipment=False,
                                              held_slots={})))
            descend(part)

    descend(priced)
    slot = _slot_identity(power)
    attacks: list[AttackPower] = []
    movement: list[MovementCapability] = []
    defenses: list[DefenseItem] = []
    terms = DefenceTerms.none()
    for obj, pd_ed in reads:
        xmlid = (getattr(obj, "xmlid", None) or "").upper()
        moved = _power_movement(obj)
        if moved is not None:
            movement.append(moved)
        attack = (_try_attack(obj, str_for_augmentation=str_for_augmentation,
                              hero=hero)
                  if xmlid in _ATTACK_XMLIDS else None)
        if (attack is not None and obj is priced and attack.slot_id
                and attack.slot_id != _slot_id_of(power)):
            # an id-less slot derives its id from id(power); the copy's differs.
            attack = replace(attack, slot_id=_slot_id_of(power))
        if attack is not None:
            attacks.append(attack if obj is priced
                           else _with_enclosing_slot(attack, slot))
        # A slot holding points is on the sheet (`pd_ed_points`), so a PD/ED
        # slot's Hardened share (6E1 p.147) is an item here as it is live.
        # Without it a rebuilt man kept the written item whatever the split.
        defenses.extend(_defense_items_of(DefencePurchase(obj, pd_ed)))
        # A slot holding points is on the sheet whatever HD's flag says
        # (`contribution_from_held_slot`); a rebuilt combatant shifts his
        # recorded PD/ED by ``characteristics`` below, so the terms add none.
        terms = terms + defence_terms(obj, pd_ed=pd_ed)
    return SlotEffect(
        attacks=attacks,
        defenses=defenses,
        movement=movement,
        defence=terms,
        characteristics=_held_characteristics(priced),
    )


# ─────────────────────────────────────────────────────────────────────────────
# HeroCombatant — the participant that wraps a LoadedHero
# ─────────────────────────────────────────────────────────────────────────────


#: Slot ladders, per build (`HeroCombatant._ladders`): build -> (in_hero_id,
#: STR) -> slot id -> steps. Weak, so a build that goes takes its ladders.
_LADDERS: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()


def _unpriced(framework):
    """A framework view with its slots as plain `SlotView`s: what
    `framework_view` answers, whether the ladders were recorded or not."""
    from kirby_combat.models import FrameworkView, SlotView

    names = [f.name for f in fields(SlotView)]
    return FrameworkView(
        framework_id=framework.framework_id, xmlid=framework.xmlid,
        name=framework.name, kind=framework.kind,
        reserve_or_pool=framework.reserve_or_pool,
        slots=[SlotView(**{n: getattr(sl, n) for n in names})
               for sl in framework.slots])


def _slot_label(slot, *, hero) -> str:
    """What a framework slot is called: the name its owner gave it, or,
    unnamed, kirby-cost's words for what it is (`slot_words`: the power
    with its Advantages, "Blast 10d6, Armor Piercing (+1/4)"). Two unnamed
    slots of the same power differ only in their Advantages, so a bare
    alias ("Blast") names neither."""
    from kirby_cost.engine.allocation import slot_words

    own = (slot.name or "").strip()
    return own if own else slot_words(slot, hero=hero)


def _with_adjusted_dice(attacks, adjusted: dict[str, int], doubling) -> list[AttackPower]:
    """Each attack with any Aid or Drain on its dice applied (6E1 p.135).

    Whole dice (6E1 p.138: an Adjustment moves whole increments, and a Blast's
    increment is 1d6). A power Drained to nothing is TURNED OFF and leaves
    the list --- 6E1 p.195: a power Drained to no Active Points at all is off.
    """
    from kirby_cost.engine.damage import Doubling

    # Before the fight's terms are stated, and under a ruling that limits his
    # STR alone, what he adds is as `_weapon_alone` built it (6E2 p.99).
    ruling = Doubling.STRENGTH if doubling is None else Doubling(doubling)
    if not adjusted and (ruling is Doubling.STRENGTH
                         or all(a.on_top is None for a in attacks)):
        # THE SAME LIST, not a copy: a synthetic fighter's attacks are its
        # own field, and callers that append to it must reach it.
        return attacks
    from kirby_combat.damage_classes import advantage_of, wielded, with_dice

    out: list[AttackPower] = []
    for a in attacks:
        delta = int(adjusted.get(str(a.source_id), 0) or 0)
        if not delta:
            if a.on_top is not None and ruling is not Doubling.STRENGTH:
                dice, row = wielded(a.unaugmented, a.damage_type, a.on_top,
                                    advantage=advantage_of(a), doubling=ruling)
                a = replace(with_dice(a, dice), dc_row=row)
            out.append(a)
            continue
        full = int(a.damage_dice) + delta
        # Off when ITS OWN dice are gone, whatever his STR or a Weaponmaster
        # put on top (`AttackPower.unaugmented`).
        own, half = ((full, a.half_die) if a.unaugmented is None else
                     (int(a.unaugmented.full) + delta, a.unaugmented.half))
        if full < 0 or own < 0 or (own == 0 and not half):
            continue
        if a.on_top is None:
            out.append(replace(a, damage_dice=full))
            continue
        # What he puts on top goes on the dice it has now (6E2 p.99-101).
        mine = a.unaugmented._replace(full=own)
        dice, row = wielded(mine, a.damage_type, a.on_top, advantage=advantage_of(a),
                            doubling=ruling)
        out.append(replace(with_dice(a, dice), unaugmented=mine, dc_row=row))
    return out


@contextlib.contextmanager
def _as_active_hero(hero):
    """Make ``hero`` kirby-cost's active hero for the reads inside, then restore.

    kirby-cost evaluates lazy values (skill rolls, maneuver and STR costs)
    against the single `EngineContext` active hero, and "multi-hero
    consumers must re-set the active hero ... before reading costs after
    any subsequent load" (`LoadedHero`). A fight holds many heroes.
    """
    from kirby_cost.core.context import EngineContext

    prior = EngineContext.active_hero()
    EngineContext.set_active_hero(hero)
    try:
        yield
    finally:
        EngineContext.set_active_hero(prior)


@dataclass
class HeroCombatant(Stunnable, CombatParticipant):
    """A character/NPC in combat, sourced from a HD model.

    ``hero`` is the source of truth (LoadedHero, full HD fidelity,
    round-trippable to HDC). ``state`` carries combat-session-only
    deltas. Together they describe a combatant completely.

    Usage:

        combatant = HeroCombatant.from_build(build_from_json(doc))
        combatant.combat_stats()                 # → HeroCombatStats
        combatant.attack_view("CONEOFCOLD",      # → AttackPower
                              target=other,
                              distance_m=12.0)
        combatant.defense_view()                 # → list[DefenseItem]
    """

    id: str
    """Session-scoped identifier (NOT the HDC file's character_name)."""

    hero: "LoadedHero"
    """Read-only during a session. Full HD model — characteristics,
    powers, skills, modifiers, adders, frameworks."""

    state: HeroCombatState
    """All run-time changes during the session."""

    # Cached scalars (computed once at session start; updated only on
    # rare state changes like a permanent KB-RES gain)
    knockback_resistance: int = 0

    #: Which side of the fight this combatant is on, as a
    #: :class:`kirby_combat.side.Side` --- not a string. Any number of sides
    #: is legal: two teams, a three-way, the battle of four armies.
    #:
    #: ``None`` means "their own side" (``Side.solo(self.id)``), NOT a shared
    #: default. A roster of unlabelled combatants is an N-way free-for-all
    #: rather than one team that has already won. Resolve it through
    #: ``kirby_combat.loop.sides.side_of``, which applies that default.
    side: "Side | None" = None

    #: Every derived view, recorded off a live combatant --- or ``None`` on
    #: a combatant that still has its build to read. See
    #: :class:`CombatantSnapshot`: when it is present, each view below
    #: returns what was recorded rather than walking a stub hero that has
    #: nothing on it.
    #:
    #: A FIELD, not an instance attribute, and that is load-bearing:
    #: ``dataclasses.replace`` carries fields only, and the engine replaces a
    #: combatant on every vitals change. The instance-attribute version of
    #: this lost a rebuilt combatant's defenses the first time it spent END.
    snapshot: "CombatantSnapshot | None" = None
    #: A MINOR NPC (6E2 p.119-120), and how many hits kill him under the
    #: hit-counting rule: 1 is a one-hit wonder. None is everybody else ---
    #: player characters, major enemies and villains, who should fight just as
    #: player characters do. Which of the minor-NPC rules apply is the
    #: campaign template's (`minor_*`). Set by whoever seats the fight.
    minor_hits: "int | None" = None
    #: The squad he fights in, by name, or None for a man in no squad ---
    #: which is a meaning, not a default. Declared by whoever seats the
    #: fight, like `minor_hits`, and never inferred from the roster
    #: (`kirby_combat/squads.py`). A name is meaningful per side: the same
    #: name on two sides is two squads.
    squad: "str | None" = None

    def __post_init__(self) -> None:
        if self.squad is not None and not str(self.squad).strip():
            raise ValueError(
                f"{self.id!r}: squad is the name of the squad he fights in, "
                f"or None for no squad, not {self.squad!r}")
        if self.minor_hits is not None and int(self.minor_hits) < 1:
            raise ValueError(
                f"{self.id!r}: minor_hits is how many hits kill a minor NPC "
                f"(1 = a one-hit wonder), not {self.minor_hits!r}")

    # ─────────────────────────────────────────────────────────────────────
    # Identity (6E1 p.386): what he owns in the identity he is in
    # ─────────────────────────────────────────────────────────────────────

    def _build(self):
        """His build as it stands in his current identity.

        See ``kirby_combat.identity.build_in_play``: the build itself in his
        Hero identity, and otherwise a view that leaves out everything bought
        Only In Alternate Identity. Every view below walks this, not
        ``self.hero``, so one predicate decides what he owns this Phase.
        Private so the rebuilt-combatant gate does not compare a build with a
        snapshot's stub.
        """
        from kirby_combat.identity import build_in_play

        return build_in_play(self)

    def _in_play(self, purchase) -> bool:
        """The same predicate, for a walk that descends into a purchase."""
        from kirby_combat.identity import in_play

        return in_play(purchase, in_hero_id=self.state.in_hero_id)

    def _defence_terms_as_written(self) -> "DefenceTerms":
        """Everything bought's terms for the defence half of the stat block,
        with no framework opened (what `CombatantSnapshot` records)."""
        if self.snapshot is not None:
            return self._recorded().defence_terms
        return sum((defence_terms(p.purchase, pd_ed=p.pd_ed) for p in
                    self._as_bought()._defence_purchases()),
                   DefenceTerms.none())

    def _slot_defence_terms_as_written(self) -> dict:
        """Each framework slot's share of `_defence_terms_as_written`: slot id
        -> its terms, from the SAME walk and the same `pd_ed_points`
        classification (``DefenceTerms.none()`` for a slot the walk does not
        read, off or out of play). What a snapshot records
        (`slot_defence_terms`). A rebuilt combatant re-records his own."""
        if self.snapshot is not None:
            return self._recorded().slot_defence_terms
        from kirby_cost.io.framework_access import framework_kind, framework_slots

        build = self._build()
        out = {_slot_id_of(slot): DefenceTerms.none()
               for fw in build.powers or [] if framework_kind(fw) is not None
               for slot in framework_slots(build, fw)}
        owner = self._slot_of_each_purchase()
        for read in self._as_bought()._defence_purchases():
            key = owner.get(id(read.purchase))
            if key in out:
                out[key] = out[key] + defence_terms(read.purchase, pd_ed=read.pd_ed)
        return out

    def _slot_of_each_purchase(self) -> dict:
        """``id(purchase) -> slot id`` for every framework slot of his build
        and every purchase inside one (a Compound Power slot's parts, 6E1
        p.119): what a slot's written share is gathered by, since a part is
        read by the walk on its own."""
        from kirby_cost.io.framework_access import framework_kind, framework_slots

        build = self._build()
        out: dict = {}

        def own(obj, key) -> None:
            for part in parts_of(obj):
                if id(part) not in out:
                    out[id(part)] = key
                    own(part, key)

        for fw in build.powers or []:
            if framework_kind(fw) is None:
                continue
            for slot in framework_slots(build, fw):
                key = _slot_id_of(slot)
                out[id(slot)] = key
                own(slot, key)
        return out

    def _slot_defenses_as_written(self) -> dict:
        """Each framework slot's share of the defense items as written: slot
        id -> its items, from the SAME walk and classification
        `defense_view` reads (``[]`` for a slot the walk does not read, off,
        out of play, or a PD/ED slot that is neither Hardened nor counted).
        What a snapshot records (`slot_defenses`). A rebuilt combatant
        re-records his own."""
        if self.snapshot is not None:
            return self._recorded().slot_defenses
        from kirby_cost.io.framework_access import framework_kind, framework_slots

        build = self._build()
        bought = self._as_bought()
        # The walk itself, watched: each purchase it visits (whether or not
        # it reads it) and the number of written items before it, so every
        # slot has a place in the written list even when it wrote nothing.
        visited: list = []

        def fit(purchase):
            read = bought._defence_fit(purchase)
            visited.append((purchase, read))
            return read

        reads = iter(defence_purchases(build, fit=fit,
                                       held_slots=bought._held_slots()))
        owner = self._slot_of_each_purchase()
        place: dict = {}
        items_of: dict = {}
        written = 0
        for purchase, read in visited:
            key = owner.get(id(purchase), _slot_id_of(purchase))
            place.setdefault(key, written)
            if read is not None:
                got = _defense_items_of(next(reads))
                items_of[key] = items_of.get(key, []) + got
                written += len(got)
        out: dict = {}
        for fw in build.powers or []:
            if framework_kind(fw) is None:
                continue
            for slot in framework_slots(build, fw):
                key = _slot_id_of(slot)
                out[key] = SlotDefenses(
                    at=place[key] if key in place else place[_slot_id_of(fw)],
                    items=items_of.get(key, []))
        return out

    def _slot_characteristics_as_written(self) -> dict:
        """What each framework slot adds to the characteristics with no
        framework opened, as kirby-cost counts it as written
        (`contribution_from_purchase`: HD's AFFECTS_TOTAL decides), in his
        current identity: slot id -> {xmlid: amount}. What a snapshot
        records beside his characteristics (`slot_characteristics`).

        A rebuilt combatant has no build to walk; he re-records what he was
        recorded with, as `_defence_terms_as_written` does. (Latent until
        PD/ED slots joined `_CHARACTERISTIC_SLOT_XMLIDS`: re-recording a
        rebuilt man dropped every characteristic slot.)"""
        if self.snapshot is not None:
            return self._recorded().slot_characteristics
        from kirby_cost.io.framework_access import framework_kind, framework_slots
        from kirby_cost.model.activation import contribution_from_purchase

        ctx = ActivationContext(in_hero_id=self.state.in_hero_id)
        build = self._build()
        out: dict = {}
        for fw in build.powers or []:
            if framework_kind(fw) is None:
                continue
            for slot in framework_slots(build, fw):
                c = contribution_from_purchase(slot)
                if (c is None or c.xmlid not in _CHARACTERISTIC_SLOT_XMLIDS
                        or not c.applies(ctx) or not self._in_play(slot)):
                    continue
                out[_slot_id_of(slot)] = {c.xmlid: int(c.delta)}
        return out

    def _as_bought(self) -> "HeroCombatant":
        """Himself with no framework opened: every view reads the build as
        written (6E1 p.402-404 before any split). What a snapshot records,
        so the split in force is not frozen into the recorded views."""
        return replace(self, state=replace(self.state, slot_points={}))

    def _slot_swaps(self) -> "list[tuple[SlotEffect, SlotEffect]]":
        """`_slot_choices` without the slot ids."""
        return [(full, chosen) for _, full, chosen in self._slot_choices()]

    def _slot_choices(self) -> "list[tuple[str, SlotEffect, SlotEffect]]":
        """For each recorded slot of an OPENED framework: what the recording
        holds for it (its full rung, the build as written) and what the
        split he holds now gives it instead (6E1 p.402-404): the highest
        recorded step with ``points <= allocated``, which is the answer
        `levels_within` gives live. A fixed slot holding anything is as
        bought; one holding nothing is off. Frameworks not opened swap
        nothing. Each with its slot id.

        A slot the split does not name raises `KeyError`
        (`framework.share_of`): a split names every slot."""
        from kirby_combat.framework import share_of, slot_points_for

        out: list[tuple[str, SlotEffect, SlotEffect]] = []
        for fw in self._recorded().frameworks:
            split = slot_points_for(self, fw.framework_id)
            if split is None:
                continue
            for slot in fw.slots:
                if not slot.steps:
                    raise ValueError(
                        f"slot {slot.slot_id!r} of {fw.framework_id!r} carries "
                        "no `steps`: it was recorded before snapshots held each "
                        "slot's priced ladder, so a split cannot be read from "
                        "it; re-record the combatant")
                given = share_of(split, slot.slot_id, fw.framework_id)
                if given <= 0:
                    chosen = slot.steps[0]
                elif not slot.variable:
                    chosen = slot.steps[-1]
                elif ([st.points for st in slot.steps] == [0, slot.steps[-1].points]
                      and given < slot.steps[-1].points):
                    # Nothing lies between off and as bought (R9), and the live
                    # views raise NotLadderable on a share in between; a split
                    # never holds one (`framework._check_split`), so meeting it
                    # means the two paths disagree: say so, do not read it as off.
                    raise ValueError(
                        f"slot {slot.name!r} of {fw.framework_id!r} has no step "
                        f"between 0 and {slot.steps[-1].points} Active Points "
                        f"and was given {given}; such a share is not a split "
                        "(6E1 p.402-404)")
                else:
                    chosen = [st for st in slot.steps if st.points <= given][-1]
                out.append((slot.slot_id, slot.steps[-1].effect, chosen.effect))
        return out

    def _recorded_slot_shifts(self) -> "list[Contribution]":
        """A rebuilt combatant's characteristic slots at his split, as
        contributions to the recorded (as-written) characteristics: each
        opened slot's rung gives way to the one his split picks (6E1
        p.402-404), so the shift is what the picked rung holds less what
        the build as written counted for it (`slot_characteristics`;
        nothing for a slot HD marks AFFECTS_TOTAL="No"). The live
        combatant reads the same through kirby-cost
        (`characteristic_states(slots=...)`)."""
        if self.snapshot is None:
            return []
        written = self._recorded().slot_characteristics
        out: list[Contribution] = []
        for slot_id, _full, chosen in self._slot_choices():
            was = written.get(slot_id, {})
            for xmlid in sorted(set(was) | set(chosen.characteristics)):
                delta = chosen.characteristics.get(xmlid, 0) - was.get(xmlid, 0)
                if delta:
                    out.append(Contribution(
                        xmlid=xmlid, delta=float(delta),
                        source_label=f"slot {slot_id} at its split"))
        return out

    def _recorded_split(self, items: list, part, swaps=None) -> list:
        """A recorded list with each opened slot's full contribution
        replaced, in place, by the one its split gives (``part`` picks the
        list off a `SlotEffect`). In place so the order is the live order.
        ``swaps`` replaces `_slot_swaps` when a reader wants other
        replacements (`movement_outside`: one framework's slots all off).

        A slot's items are found by equality (an attack carries its slot id,
        so two like slots differ); a replacement is locked so it is not
        mistaken for the next slot's. A recording that does not contain a
        slot's own full contribution is inconsistent and raises."""
        out = [(x, False) for x in items]
        for full_eff, chosen_eff in (self._slot_swaps() if swaps is None else swaps):
            full, chosen = part(full_eff), part(chosen_eff)
            if full == chosen:
                continue
            at = next((i for i in range(len(out) - len(full) + 1)
                       if all(not out[i + j][1] and out[i + j][0] == f
                              for j, f in enumerate(full))), None)
            if at is None:
                raise ValueError(
                    "the recording does not hold a slot's full contribution "
                    f"{full!r}; it cannot be re-split")
            out[at:at + len(full)] = [(x, True) for x in chosen]
        return [x for x, _ in out]

    def _recorded(self) -> "CombatantSnapshot":
        """The snapshot's views for the identity he is in NOW.

        A snapshot records both identities of a character who has two
        (``CombatantSnapshot.of``), so a combatant rebuilt from one changes
        costume the way the live one did. One recorded in a single identity
        cannot answer for the other, and says so rather than answering for
        the wrong one.
        """
        snap = self.snapshot
        if snap is None:
            raise ValueError(f"{self.id!r} has no snapshot; it reads its build")
        if snap.in_hero_id == self.state.in_hero_id:
            return snap
        if snap.other_identity is not None:
            return snap.other_identity.views
        raise ValueError(
            f"{self.id!r} was recorded "
            f"{'in' if snap.in_hero_id else 'out of'} his Hero identity only "
            f"and is now {'in' if self.state.in_hero_id else 'out of'} it; "
            "re-record him with HeroCombatant.from_build(...)"
        )

    def has_alternate_identity(self) -> bool:
        """Does anything he owns depend on which identity he is in (6E1 p.386)?"""
        from kirby_combat.identity import build_has_alternate_identity

        if self.snapshot is not None:
            return self.snapshot.other_identity is not None
        return build_has_alternate_identity(self.hero)

    def has_instant_change(self) -> bool:
        """Can he change identity as a Zero Phase Action? (``identity.py`` ruling)"""
        from kirby_combat.identity import build_has_instant_change

        if self.snapshot is not None:
            record = self.snapshot.other_identity
            return record is not None and record.instant_change
        return build_has_instant_change(self.hero)

    # ─────────────────────────────────────────────────────────────────────
    # Stat-block-shaped read API
    #
    # The resolution layer (to_hit / damage / defense / knockback /
    # status / adjustments) was written against the flat
    # ``StatBlockCombatant`` and reads ``attacker.ocv``, ``target.pd``,
    # ``c.current_stun``, etc. directly. To let HeroCombatant flow into
    # those code paths WITHOUT rewriting every resolution call site,
    # expose the same fields as read-only properties — derived live from
    # ``combat_stats()`` and ``state``.
    #
    # These are the mirror image of ``StatBlockCombatant``'s
    # ``combat_stats()``/``state`` (which return ``self``, because its flat
    # fields ARE its stats and state). Together, both shapes expose the same
    # surface, so callers use ``c.ocv`` and ``c.combat_stats().ocv``
    # interchangeably on either. Both halves are permanent — the flat type
    # was renamed, not deleted, because Vehicle and ObjectCombatant subclass
    # it and have no LoadedHero to wrap.
    # ─────────────────────────────────────────────────────────────────────

    @property
    def name(self) -> str:
        n = getattr(self.hero, "name", None)
        return n or self.id

    @property
    def ocv(self) -> int: return self.combat_stats().ocv
    @property
    def dcv(self) -> int: return self.combat_stats().dcv
    @property
    def omcv(self) -> int: return self.combat_stats().omcv
    @property
    def dmcv(self) -> int: return self.combat_stats().dmcv
    @property
    def spd(self) -> int: return self.combat_stats().spd
    @property
    def dex(self) -> int: return self.combat_stats().dex
    @property
    def ego(self) -> int: return self.combat_stats().ego
    @property
    def int_(self) -> int: return self.combat_stats().int_
    @property
    def str_(self) -> int: return self.combat_stats().str_
    @property
    def con(self) -> int: return self.combat_stats().con
    @property
    def pre(self) -> int: return self.combat_stats().pre
    @property
    def rec(self) -> int: return self.combat_stats().rec
    @property
    def pd(self) -> int: return self.combat_stats().pd
    @property
    def ed(self) -> int: return self.combat_stats().ed
    @property
    def rpd(self) -> int: return self.combat_stats().rpd
    @property
    def red(self) -> int: return self.combat_stats().red
    @property
    def md(self) -> int: return self.combat_stats().md
    @property
    def power_defense(self) -> int: return self.combat_stats().power_defense
    @property
    def flash_defense(self) -> int: return self.combat_stats().flash_defense
    @property
    def max_stun(self) -> int: return self.combat_stats().max_stun
    @property
    def max_body(self) -> int: return self.combat_stats().max_body
    @property
    def max_end(self) -> int: return self.combat_stats().max_end

    @property
    def current_stun(self) -> int: return self.state.current_stun
    @property
    def current_body(self) -> int: return self.state.current_body
    @property
    def current_end(self) -> int: return self.state.current_end

    @property
    def attacks(self) -> list[AttackPower]:
        """Every attack-shaped power on this combatant — top-level
        + sub_powers (Multipower / framework slots). One AttackPower
        instance per source power; **no deduplication by xmlid**.

        Many characters carry multiple powers of the same xmlid
        (a small unnamed ENERGYBLAST alongside a larger themed one;
        multipower batteries with several EB slots; two HKAs bought
        separately for different limbs). Callers must be able to
        address each one — disambiguate by `AttackPower.name`,
        damage_dice, or position. Use ``attack_view(xmlid, name=...)``
        to fetch a specific instance.

        EQUIPMENT COUNTS, AND DID NOT UNTIL 2026-09-07. A weapon that is
        carried rather than innate lives in ``hero.equipment``, and NOTHING
        in this engine read that list — a grep for ``.equipment`` across
        ``kirby_combat/`` found one reference, in a serialization stub. So a
        character whose gun is equipment fought BARE-HANDED, and nothing
        complained, because a combatant with no attacks is a legal
        combatant.

        Measured on the local corpus: HERO Designer's "Lawman (Armed)"
        carries a Colt Peacemaker, a Winchester '73, a Coach Gun, a Bowie
        Knife and Handcuffs — six equipment entries, three of them
        firearms — and ``attacks`` returned ``[]``. The loader had parsed
        every one of them correctly; only this property never looked.

        A carried weapon and an innate power are the same thing to the
        resolution layer — an RKA is an RKA whether it is heat vision or a
        revolver — so equipment is walked with the same recursion and the
        same xmlid filter. What differs (Charges, OAF, who can take it
        away) is carried on the power's own modifiers, which
        ``_build_attack_power`` already reads.
        """
        if self.snapshot is not None:
            return _with_adjusted_dice(
                self._recorded_split(
                    self._recorded().attacks,
                    lambda e: e.attacks),
                self.state.adjusted_dice, self.state.doubling)
        return _with_adjusted_dice(
            self._attacks_from_build(at_split=True), self.state.adjusted_dice,
            self.state.doubling)

    def _attacks_from_build(self, *, at_split: bool) -> list[AttackPower]:
        """Every attack the build holds, before any Aid or Drain.

        ``at_split=True`` is what the combatant FIGHTS with: a framework slot
        is priced at the points its split gave it (`_power_at_split`).
        ``False`` is the slot as bought, which `framework_view` wants so a
        slot cut to nothing is still seen as an attack slot (a re-split from
        0 must be able to find it).
        """
        out: list[AttackPower] = []
        seen_ids: set[int] = set()  # recursion guard, not xmlid dedup
        def _walk(power_list, enclosing=None):
            for p in power_list or []:
                pid = id(p)
                if pid in seen_ids:
                    continue
                seen_ids.add(pid)
                if not self._in_play(p):
                    continue        # one part of a Compound Power, OIAID
                if at_split:
                    standing = self._slot_standing(p)
                    if standing is not None and standing[2] <= 0:
                        # A slot holding nothing is off WHATEVER its kind
                        # (6E1 p.402-403), its parts with it: a Compound
                        # Power slot (6E1 p.119) is no attack itself, and
                        # its Blast stayed on the menu switched off.
                        continue
                x = (getattr(p, "xmlid", None) or "").upper()
                if x in _ATTACK_XMLIDS:
                    # Priced OUTSIDE the try below: a power with no steps
                    # (NotLadderable is a ValueError) must raise, not vanish.
                    fitted = self._power_at_split(p) if at_split else (p, None)
                    if fitted is not None:
                        priced, slot_id = fitted
                        built = _try_attack(
                            priced, str_for_augmentation=self.combat_stats().str_,
                            hero=self._build())
                        if built is not None:
                            if slot_id is not None and built.slot_id != slot_id:
                                # an id-less slot derives its id from id(power);
                                # the copy's differs from the original's.
                                built = replace(built, slot_id=slot_id)
                            out.append(_with_enclosing_slot(built, enclosing))
                own = _slot_identity(p)
                _walk(parts_of(p), own if own["slot_id"] else enclosing)

        _walk(self._build().powers)
        # Carried weapons. Second, so an innate power keeps its position in
        # the list -- `attack_view` returns the first match for an xmlid,
        # and a character with both heat vision and a pistol should not have
        # the pistol shadow the power they were built around.
        _walk(getattr(self._build(), "equipment", None))
        return out

    def _power_at_split(self, power):
        """``(power to build the attack from, slot id)``, or None when the
        slot is off.

        6E1 p.402-404: a Multipower slot holds the points its split gave it.
        None for a slot holding none (it is off, so it is no attack), the
        power itself for anything outside a framework, a framework not yet
        opened (the build as written), a fixed slot (it fights as bought,
        p.402-403) or a slot holding its full cost; otherwise the priced
        COPY kirby-cost returns for those points, so dice, Active Points and
        Endurance (6E1 p.127-128, on the points used) all come from it.
        This does no cost arithmetic of its own.
        """
        from kirby_cost.io.framework_access import slot_is_variable

        standing = self._slot_standing(power)
        if standing is None:
            return power, None
        parent, slot_id, given = standing
        if given <= 0:
            return None
        if not slot_is_variable(parent, power):
            return power, slot_id
        priced = _priced_at(power, given, hero=self.hero)
        return None if priced is None else (priced, slot_id)

    def _slot_standing(self, power):
        """``(framework, slot id, points given)`` for a slot of an opened
        framework; None for anything else (outside a framework, or a
        framework not yet opened --- the build as written).

        The off-check (``points given <= 0``, 6E1 p.402-403) is the caller's
        to make on this, and applies to a slot of ANY kind. A slot of an
        opened framework that its split does not name raises `KeyError`
        (`framework.share_of`): a split names every slot.
        """
        from kirby_combat.framework import share_of, slot_points_for
        from kirby_cost.io.framework_access import framework_kind

        parent = getattr(power, "parent", None)
        # None is the one "not a slot" answer (`_slot_identity`); a fault
        # in the cost engine raises (re-review N3).
        kind = framework_kind(parent) if parent is not None else None
        if not kind:
            return None
        framework_id = str(getattr(parent, "id", "") or "")
        points = slot_points_for(self, framework_id)
        if points is None:
            return None
        slot_id = _slot_id_of(power)
        return parent, slot_id, share_of(points, slot_id, framework_id)

    def _fitted(self, power, xmlids: frozenset):
        """The power a READER of ``xmlids`` should read, or None when its
        slot is off.

        A slot holding no points is off whatever its kind. Only a power of a
        kind the reader looks at is then PRICED: a variable slot of some other
        kind is read as bought, since pricing it could raise `NotLadderable`
        for a purchase this reader never needed.
        """
        standing = self._slot_standing(power)
        if standing is not None and standing[2] <= 0:
            return None             # off, whatever its kind (6E1 p.402-403)
        if (getattr(power, "xmlid", None) or "").upper() not in xmlids:
            return power
        fitted = self._power_at_split(power)
        return None if fitted is None else fitted[0]

    def _defence_purchases(self) -> list:
        """`defence_purchases` of his build in his identity, each slot at
        his split: the one walk the stat block and `defense_view` share."""
        return defence_purchases(self._build(), fit=self._defence_fit,
                                 held_slots=self._held_slots())

    def _defence_fit(self, purchase):
        """`defence_purchases`' ``fit`` for him: the purchase at his split,
        or None when it is not in play in his identity or holds nothing."""
        if not self._in_play(purchase):
            return None
        return self._fitted(purchase, _DEFENCE_WALK_XMLIDS)

    def _powers_fitted(self, xmlids: frozenset) -> list:
        """``hero.powers`` with each framework slot of a kind in ``xmlids`` at
        the points its split gave it (6E1 p.402-404); slots holding none are
        left out."""
        out = []
        for p in self._build().powers or []:
            fitted = self._fitted(p, xmlids)
            if fitted is not None:
                out.append(fitted)
        return out

    def powers_at_split(self, xmlids) -> list:
        """THE DOOR for every reader that walks his powers for a kind and
        builds an offer, or resolves, from what it finds (Mind Control, Mind
        Scan, Flash, Entangle, Mental Illusions, Telepathy, Aid, Drain,
        Healing, Dispel, Force Wall, Darkness, Images).

        His in-play powers (``build_in_play(self).powers``, in build order)
        whose xmlid is in ``xmlids``, each a framework slot at the points its
        split gave it (6E1 p.402-404: a 6d6 STR Drain that has taken 40 points
        leaves him only 4d6, p.403): a slot holding none is LEFT OUT, so it is
        not offered; a variable slot holding part of its cost is kirby-cost's
        priced COPY (same id, fewer levels, Active Points and END on the
        points used); a fixed slot holding its cost, anything outside a
        framework, and a framework not yet opened read as bought. Reading
        ``levels`` off what this returns is reading the split.

        A rebuilt combatant (a snapshot) has a stub build with no powers,
        so it answers ``[]``, as walking its build always did.
        """
        want = frozenset((x or "").upper() for x in xmlids)
        return [p for p in self._powers_fitted(want)
                if (getattr(p, "xmlid", None) or "").upper() in want]

    def at_split(self, power):
        """``power`` (one of his own, from `build_in_play`) as his split has
        it: the priced copy, itself, or None when its slot holds nothing
        (`powers_at_split` for a single power a reader already found)."""
        if power is None:
            return None
        return self._fitted(power, frozenset({(getattr(power, "xmlid", None) or "").upper()}))

    def _held_slots(self) -> dict:
        """The characteristic slots of his OPENED frameworks as their split
        holds them, for kirby-cost's `characteristic_states(slots=...)`:
        slot id -> the purchase at its share (itself, or the priced copy),
        or None for a slot holding nothing (6E1 p.402-404). Empty for a
        framework not yet opened (the build as written) and for a rebuilt
        combatant (his stub has no powers; `_recorded_slot_shifts`)."""
        out: dict = {}
        for p in self._build().powers or []:
            if ((getattr(p, "xmlid", None) or "").upper()
                    not in _CHARACTERISTIC_SLOT_XMLIDS):
                continue
            standing = self._slot_standing(p)
            if standing is None:
                continue
            fitted = self._power_at_split(p)
            out[standing[1]] = None if fitted is None else fitted[0]
        return out

    def unadjusted_attacks(self) -> list[AttackPower]:
        """`attacks` as the build has them, before any Aid or Drain on a
        power's dice. What a snapshot records, so a rebuilt combatant applies
        ``state.adjusted_dice`` once and not twice."""
        if not self.state.adjusted_dice:
            return self.attacks
        return replace(self, state=replace(self.state, adjusted_dice={})).attacks

    @property
    def defenses(self) -> list[DefenseItem]:
        """Alias for ``defense_view()`` — read like a flat stat block."""
        return self.defense_view()

    @property
    def is_npc(self) -> bool:
        """Default False — combatant-redesign doesn't yet thread the
        is_npc flag through HeroCombatState. Override per-callsite if
        the legacy path was reading this."""
        if self.snapshot is not None:
            return self._recorded().is_npc
        return False

    @property
    def is_mentalist(self) -> bool:
        """Does this character own a Mental Power (6E1 p148)?

        Every mental resolver gates on this — mental_blast, mental_illusion,
        mental_entangle and telepathy all open with
        ``if not attacker.is_mentalist``. It was hardcoded ``return False``
        from faa9c65 ("step 6 partial"), so no character could use a Mental
        Power at all; a corpus villain holding TELEPATHY with OMCV 6 could
        not use it.

        6E1 p148 MENTAL POWERS lists exactly six. Note what is NOT on that
        list: MENTALDEFENSE is a Defence Power and MENTALAWARENESS a Sense.
        Resisting a mental attack is not making one, and MENTALDEFENSE is the
        single most common 'mental' xmlid in the corpus (230 instances), so
        counting it would make half the roster mentalists.

        Frameworks are walked, because mentalists routinely buy their powers
        as multipower slots.
        """
        def _any_mental(powers) -> bool:
            for p in powers or ():
                if not self._in_play(p):
                    continue
                if (getattr(p, "xmlid", None) or "").upper() in MENTAL_POWER_XMLIDS:
                    return True
                if _any_mental(parts_of(p)):
                    return True
            return False

        if self.snapshot is not None:
            return self._recorded().is_mentalist
        return _any_mental(getattr(self._build(), "powers", None))

    @property
    def csls(self) -> list:
        """This character's Combat Skill Levels, read off the build.

        6E1 p.70. THIS PROPERTY WAS A STUB: its body was `return []` under
        the comment "empty until the relational rows are wired through
        hero_view (future step)", and `resolution/to_hit.py` has summed
        `attack.attacker.csls` since to-hit resolution was written. So for
        every character this engine has ever resolved from a build, the sum
        was over an empty list --- a gunfighter with +3 CSLs with Ranged
        Combat shot exactly as well as one with none, and the only levels
        that ever reached a roll were the ones a test handed in by hand.

        The breadth travels with the level (see `CombatSkillLevel`): p.70
        charges 2 points for one attack and 10 for all of them, and a model
        that carried only the count would let the cheap one do the dear
        one's work.

        THE ALLOCATION IS A JUDGEMENT, and is labelled one here rather than
        smuggled in as RAW. p.70: a Combat Skill Level serves one thing at a
        time, and moving it to another is a Zero Phase Action. Which of OCV,
        DCV or damage each level is assigned to is therefore a choice made
        afresh each Phase, and this engine has no seat to ask it from.
        Build-derived levels are reported as OCV --- the one assignment the
        attack path can act on today, and the one a fighter with no reason to
        do otherwise makes
        --- and a caller that HAS made the choice passes its own list,
        which still wins (`synthetic.py`'s `_explicit_csls`, and any driver
        that grows a CSL-allocation seat later).

        Mental Combat Skill Levels are a different Skill
        (MENTAL_COMBAT_LEVELS) governing OMCV/DMCV, and are deliberately
        not folded in here: the mental path has its own CVs and this list
        feeds the physical Attack Roll.
        """
        from kirby_combat.models import CombatSkillLevel

        if self.snapshot is not None:
            return self._recorded().csls

        out: list[CombatSkillLevel] = []
        for skill in _csl_skills(self._build()):
            try:
                levels = int(getattr(skill, "levels", 0) or 0)
            except (TypeError, ValueError):
                continue
            if levels <= 0:
                continue
            out.append(CombatSkillLevel(
                levels=levels,
                applies_to="ocv",           # the JUDGEMENT, see above
                breadth=_csl_breadth(skill),
                named_attacks=named_text(skill),
            ))
        return out

    # ─────────────────────────────────────────────────────────────────────
    # Factories
    # ─────────────────────────────────────────────────────────────────────

    @classmethod
    def from_build(cls, hero: "LoadedHero", *,
                   id: Optional[str] = None) -> "HeroCombatant":
        """Wrap a LOADED BUILD as a combatant. The only way in.

        This used to be ``from_hdc(path)``, which parsed a HERO Designer
        file and then did what is left below. That made it the only door
        onto this class, so every consumer wanting a character had to
        hand the engine a file path -- and the product does not rest on
        files. It rests on a canonical, costed build that was imported
        ONCE (PeterB, 2026-07-30, and again 2026-09-08: "it needs to take
        LoadedHero object -- always").

        A ``LoadedHero`` is what the cost engine produces, whether it came
        from ``HDCLoader`` at import time or from
        ``kirby_cost.io.build_json.build_from_json`` on a stored build
        doc. Which of those it was is not this package's business, and
        parsing is not this package's job.

        ``id`` defaults to the hero's name (lowercased, spaces →
        underscores) -- callers override it for session-unique ids.
        """
        combatant_id = id if id is not None else (
            hero.name.lower().replace(" ", "_") if hero.name else "unnamed"
        )

        # Compute CombatStats once to derive the initial vitals via
        # _compute_stats_from_hero (real: characteristics from the cost
        # engine + defense powers walked and summed). The
        # NotImplementedError fallback below is defensive only —
        # _compute_stats_skeleton doesn't currently raise it — kept so a
        # future skeleton failure degrades to zeros instead of raising
        # out of from_build().
        try:
            stats = cls._compute_stats_skeleton(hero)
            initial_stun = stats.max_stun
            initial_body = stats.max_body
            initial_end = stats.max_end
        except NotImplementedError:
            initial_stun = 0
            initial_body = 0
            initial_end = 0

        return cls(
            id=combatant_id,
            hero=hero,
            state=HeroCombatState(
                current_stun=initial_stun,
                current_body=initial_body,
                current_end=initial_end,
            ),
            knockback_resistance=0,  # computed in a later commit
        )

    @staticmethod
    def _compute_stats_skeleton(hero: "LoadedHero") -> HeroCombatStats:
        """Initial-vital seed for from_build(). Reads temporal
        characteristic values via ``hero.temporal_characteristic(xmlid, ctx)``
        (Hero identity active by default, matching ``HeroCombatState``'s own
        default) and walks defense-type powers for resistant/mental/power/
        flash totals.

        This is a sub-piece of the full ``combat_stats()`` that runs
        without a CombatState (since at from_build() time there's no
        state yet to apply drains/aids from). The full instance method
        layers state deltas on top.
        """
        return _compute_stats_from_hero(
            hero, purchases=defence_purchases(hero, fit=as_written,
                                              held_slots={}),
            slots={})

    # ─────────────────────────────────────────────────────────────────────
    # Views (consumed by the resolution layer)
    # ─────────────────────────────────────────────────────────────────────

    def combat_stats(self) -> HeroCombatStats:
        """Effective integer stats at this moment.

        Every adjustment to a characteristic — a purchase conditional on
        ``state.in_hero_id``, a Drain, an Aid — is a ``Contribution`` on that
        characteristic's ``CharacteristicState``, and the value is read once
        with all of them in place. Drain and Aid used to be applied
        afterwards, to a number that had already been decided; that second
        mechanism is gone, so a Drain now lands on the characteristic the
        character actually has this Phase rather than on a total that ignored
        the condition.

        Only the stats that ARE characteristics move this way. rPD/rED, MD,
        Power Defense and Flash Defense are bought as Powers, not
        characteristics (6E1 lists them among the Defense Powers), so a
        Drain or Aid naming one of those has no characteristic to attach to
        and is still applied to the computed stat block directly.

        A Drain cannot take a characteristic below 0. That floor is measured
        against the undrained value, which is why ``_undrained`` is computed
        first when any drain is present: it reproduces exactly the floor the
        previous post-hoc form applied, including the case where an Aid on
        the same characteristic follows a Drain that overshot 0.

        rPD/rED post-cap: resistant defenses derived from a
        characteristic (via NAKEDMODIFIER+RESISTANT) cannot exceed
        the current characteristic total. So a Drain on PD also
        reduces rPD through the cap, even without a direct rPD drain.
        Aids on rPD/rED are NOT capped — they represent external
        bonuses (e.g. Force Wall Aid).
        """
        ctx = ActivationContext(in_hero_id=self.state.in_hero_id)

        # A Drain's floor is the characteristic's undrained value, and for
        # PD/ED that value includes the bonus from PD/ED-power rows, which
        # only _compute_stats_from_hero knows how to total. So when there
        # are drains, price the stat block once without them to read the
        # floor off, then once more with every adjustment in place.
        # The characteristic slots at his split (6E1 p.402-404): live, the
        # slots as held go to kirby-cost's walk; rebuilt, his recorded
        # characteristics are shifted by them.
        slots = self._held_slots()
        shifts = self._recorded_slot_shifts()
        adjustments: list[Contribution] = []
        if self.state.drains:
            undrained = _compute_stats_from_hero(
                self._build(), ctx, shifts,
                purchases=self._defence_purchases(), slots=slots)
            for stat, delta in self.state.drains.items():
                xmlid = _CHARACTERISTIC_FOR_STAT.get(stat)
                if xmlid is None:
                    continue
                floor = getattr(undrained, stat, 0)
                adjustments.append(Contribution(
                    xmlid=xmlid,
                    delta=-float(min(delta, floor)),
                    source_label="Drained",
                ))
        for stat, delta in self.state.aids.items():
            xmlid = _CHARACTERISTIC_FOR_STAT.get(stat)
            if xmlid is None:
                continue
            adjustments.append(Contribution(
                xmlid=xmlid, delta=float(delta), source_label="Aided"))

        stats = _compute_stats_from_hero(
            self._build(), ctx, shifts + adjustments,
            purchases=self._defence_purchases(), slots=slots)

        self._adjust_power_stats(stats)

        # The power-derived half. rPD/rED, Mental, Power and Flash Defense
        # are Powers rather than characteristics, and reach is 1m plus
        # Stretching --- all of which a rebuilt combatant's stub hero has
        # nothing to derive from, so they come off the snapshot. Last, after
        # the Drain/Aid pass and the rPD cap, which is where the instance
        # monkeypatch this replaces also sat: the recorded values ARE the
        # post-cap ones, and applying the cap to them again would shrink a
        # rebuilt man's armour on every read.
        if self.snapshot is not None:
            recorded = self._recorded()
            stats.rpd = recorded.rpd
            stats.red = recorded.red
            stats.md = recorded.md
            stats.power_defense = recorded.power_defense
            stats.flash_defense = recorded.flash_defense
            stats.reach_m = recorded.reach_m
            # The slots, at the split he holds (6E1 p.402-404): PD/ED bought
            # as Powers and the defence Powers follow it. Each slot's full
            # rung --- what the recording holds --- gives way to the rung
            # picked, in the TERMS of everything bought, and the stat block is
            # composed again from the characteristic PD/ED, so the natural-PD
            # cap on a Resistant advantage bites as it does live.
            choices = self._slot_choices()
            if choices:
                held = recorded.defence_terms
                terms = held
                # Out goes what the WRITTEN total holds for the slot
                # (`slot_defence_terms`, the same walk), not its full rung's
                # terms: a slot HD leaves off the total as written holds
                # nothing there, while its rung, held, is on the sheet.
                written = recorded.slot_defence_terms
                for slot_id, _full, chosen in choices:
                    terms = terms - written[slot_id] + chosen.defence
                (stats.pd, stats.ed, stats.rpd, stats.red, stats.md,
                 stats.power_defense, stats.flash_defense) = compose_defences(
                    stats.pd - held.pd_bonus - held.rpd,
                    stats.ed - held.ed_bonus - held.red, terms)
                self._adjust_power_stats(stats)
        else:
            stats.reach_m = _base_reach_m(self._build())
        return stats

    def _adjust_power_stats(self, stats: HeroCombatStats) -> None:
        """Drains and Aids on the power-derived defenses, which have no
        characteristic to be a contribution to, and then the cap on rPD/rED."""
        for stat, delta in self.state.drains.items():
            if stat in _CHARACTERISTIC_FOR_STAT:
                continue
            current = getattr(stats, stat, None)
            if current is not None:
                setattr(stats, stat, max(0, current - delta))
        for stat, delta in self.state.aids.items():
            if stat in _CHARACTERISTIC_FOR_STAT:
                continue
            current = getattr(stats, stat, None)
            if current is not None:
                setattr(stats, stat, current + delta)

        # Cap derived rPD/rED at current PD/ED (post-drain). This is
        # what makes the naked-mod-resistant promotion real-time-safe:
        # a Drain on PD shrinks the rPD pool through this cap.
        # Skip if Aid on rpd/red is in play — the aid represents an
        # external resistant defense that doesn't depend on the
        # characteristic.
        if "rpd" not in self.state.aids:
            stats.rpd = min(stats.rpd, stats.pd)
        if "red" not in self.state.aids:
            stats.red = min(stats.red, stats.ed)

    def attack_view(
        self,
        power_xmlid: str,
        *,
        slot_xmlid: Optional[str] = None,
        name: Optional[str] = None,
        target: Optional["HeroCombatant"] = None,
        distance_m: Optional[float] = None,
    ) -> AttackPower:
        """Build an ``AttackPower`` view from one of this combatant's HD powers.

        Walks ``hero.powers`` for the matching xmlid (or framework slot),
        reads levels + base/level cost rules to compute damage_dice,
        scans assigned modifiers for Penetrating / Armor Piercing /
        Reduced Endurance flags, and returns the flat record the
        resolution layer consumes.

        Disambiguation: when a combatant has multiple powers of the
        same xmlid (common — an unnamed low-dice EB alongside a larger
        named one), pass ``name=`` to
        select a specific one. Without ``name``, returns the first
        match in walk order (top-level before sub_powers). Raises
        ``ValueError`` if no power matches.
        """
        if self.snapshot is not None:
            # A rebuilt combatant has the ATTACKS but not the powers they
            # were built from, so the search runs over the recorded list.
            # A framework slot is an attack in its own right there, so
            # ``slot_xmlid`` names the one to find and the framework's own
            # xmlid is only how it was reached.
            want = (slot_xmlid or power_xmlid).upper()
            want_name = None if name is None else name.strip().lower()
            for recorded in self._recorded().attacks:
                if (recorded.xmlid or "").upper() != want:
                    continue
                if (want_name is not None
                        and (recorded.name or "").strip().lower() != want_name):
                    continue
                return recorded
            raise ValueError(
                f"power xmlid={power_xmlid!r} name={name!r} not found "
                f"on {self.id!r}"
            )

        if name is not None:
            target_name = name.strip().lower()
            target_xmlid = power_xmlid.upper()

            def _walk_named(power_list):
                for p in power_list or []:
                    x = (getattr(p, "xmlid", None) or "").upper()
                    pname = (getattr(p, "name", None) or "").strip().lower()
                    if x == target_xmlid and pname == target_name:
                        return p
                    found = _walk_named(parts_of(p))
                    if found is not None:
                        return found
                return None

            power = self._at_split_or_refuse(_walk_named(self._build().powers))
            if power is None:
                raise ValueError(
                    f"power xmlid={power_xmlid!r} name={name!r} not found "
                    f"on {self.id!r}"
                )
            return _build_attack_power(
                power, str_for_augmentation=self.combat_stats().str_,
                hero=self._build(),
            )

        power = self._at_split_or_refuse(
            _find_power(self._build(), power_xmlid, slot_xmlid=slot_xmlid))
        if power is None:
            raise ValueError(
                f"power xmlid={power_xmlid!r} not found on {self.id!r}"
            )
        return _build_attack_power(
            power, str_for_augmentation=self.combat_stats().str_,
            hero=self._build(),
        )

    def _at_split_or_refuse(self, power):
        """``power`` at his split (`at_split`; 6E1 p.402-404), None when he
        has no such power; a slot holding nothing is refused by name, since
        an attack view of a power that is off is not one he can use."""
        if power is None:
            return None
        held = self.at_split(power)
        if held is None:
            raise ValueError(
                f"{getattr(power, 'name', None) or power.xmlid!r} on {self.id!r} "
                "is a Multipower slot holding no points: it is off "
                "(6E1 p.402-403)")
        return held

    def str_strike_view(self) -> AttackPower:
        """Build the ``AttackPower`` for this combatant's implicit Strike.

        Every HERO 6E character has a baseline Strike maneuver that
        deals ``STR / 5`` d6 normal damage at melee range, costs
        STR/10 END (rounded up, ≥ 1), and uses the character's full
        OCV/DCV. This factory builds the ``AttackPower`` view for that
        maneuver so callers don't have to synthesise one — making
        Strike a first-class engine input alongside attack_view().

        Combatants whose sheets carry a built-up STR-based attack
        (HKA Claws, MartialStrike, custom HANDTOHANDATTACK, etc.)
        should still go through ``attack_view(xmlid)`` to pick up
        modifiers and naming. ``str_strike_view`` is the bare-handed
        baseline.
        """
        stats = self.combat_stats()
        # The engine's numbers, not a second copy of its arithmetic. These
        # two lines agreed with kirby-cost on all 61 STR values when this was
        # written, which is the point: nothing was keeping them that way.
        from kirby_cost.engine.damage import strike_dice
        full_dice, half_die = strike_dice(stats.str_)
        # The bare Strike IS the character's STR, so its identity is the STR
        # characteristic's object id. This was the one view carrying no id at
        # all, and a single identity-less view is enough to force every
        # consumer to keep a string fallback beside the id path.
        return AttackPower(
            source_id=self._str_characteristic_id(),
            xmlid="STR",
            name="Strike",
            damage_dice=full_dice,
            half_die=half_die,
            plus_one=False,
            damage_type="normal",
            defense_type="pd",
            range_m=0.0,
            uses_str=True,
            str_min=0,
            armor_piercing=0,
            penetrating=0,
            increased_stun_mult=0,
            is_ranged=False,
            reach_m=stats.reach_m, reduced_penetration=False, reduced_by_range=False,
            # His bare hand: no weapon, no weapon Reach (6E2 p.201).
            weapon_reach_m=0.0, line_of_sight=False,
        )

    def _str_characteristic_id(self) -> Optional[str]:
        """The id of the STR characteristic object --- the identity the bare
        Strike is named by.

        The only part of ``str_strike_view`` a rebuilt combatant cannot
        compute: the dice come from ``combat_stats().str_``, which is live
        (a Drain on STR still shrinks a rebuilt man's punch), and the reach
        from ``combat_stats().reach_m``. Only the id has to be carried.
        """
        if self.snapshot is not None:
            return self._recorded().str_source_id
        str_obj = next(
            (c for c in (getattr(self.hero, "characteristics", None) or [])
             if (getattr(c, "xmlid", "") or "").upper() == "STR"),
            None,
        )
        return getattr(str_obj, "id", None)

    def defense_view(self) -> list[DefenseItem]:
        """Build the active defense set from HD powers.

        Walks all defense-type powers (FORCEFIELD, RESISTANTPROTECTION,
        ARMOR, DAMAGEREDUCTION, MENTALDEFENSE, POWERDEFENSE,
        FLASHDEFENSE, KBRESISTANCE, etc.) and emits one DefenseItem
        per active defensive power. Characteristic-derived defenses
        (PD/ED) are NOT in this list — those go on CombatStats and
        the resolution layer reads them there. DefenseItem rows here
        represent power-bought defenses on top of the base.

        Recursive over sub_powers: HD's compound powers (e.g. a corpus hero's
        "Born In Fire" wrapping two nested DAMAGEREDUCTION children for
        Physical + Energy) need to surface every leaf defense, not
        just the parent. The walk is `defence_purchases`, the same one the
        stat block totals (RULING R24), so an on-sheet item is always on
        the sheet.
        """
        if self.snapshot is not None:
            # Out goes what the WRITTEN list holds for each slot
            # (`slot_defenses`, the same walk), not its full rung's items:
            # a Hardened PD/ED slot HD leaves off the total as written has
            # no item there, while its rung, held, is on the sheet and has
            # one (as `slot_defence_terms` does for the stat block).
            # Each slot's written items are swapped at their recorded place
            # (`SlotDefenses.at`), so a slot that wrote none still gets its
            # rung's items where the live walk reads them. Last place first,
            # so the places before it still hold; slots sharing a place are
            # spliced in reverse walk order, so they end in walk order.
            written = self._recorded().slot_defenses
            order = list(written)
            out = list(self._recorded().defenses)
            swaps = []
            for slot_id, _full, chosen in self._slot_choices():
                if slot_id not in written:
                    raise KeyError(
                        f"the recording holds no written defense items for "
                        f"slot {slot_id!r}; re-record the combatant")
                swaps.append((written[slot_id], order.index(slot_id), chosen))
            for share, _, chosen in sorted(
                    swaps, key=lambda w: (w[0].at, w[1]), reverse=True):
                end = share.at + len(share.items)
                if out[share.at:end] != share.items:
                    raise ValueError(
                        "the recording does not hold a slot's written defense "
                        f"items {share.items!r} at {share.at}; it cannot be "
                        "re-split")
                out[share.at:end] = list(chosen.defenses)
            return out

        items: list[DefenseItem] = []
        for read in self._defence_purchases():
            items.extend(_defense_items_of(read))
        return items

    def movement_view(self) -> list[MovementCapability]:
        """All movement modes available to this combatant, with distances + END.

        Mirrors ``attacks`` / ``defense_view``: one ``MovementCapability``
        entry per mode the combatant actually has (combat_m > 0).

        Characteristic-derived modes (RUNNING, LEAPING) come from the
        cost-engine figured values; power-derived modes (FLIGHT,
        TELEPORTATION, SWIMMING, TUNNELING) come from ``hero.powers``
        levels → metres. Zero-distance entries are suppressed.
        """
        if self.snapshot is not None:
            return self._recorded_split(
                self._recorded().movement, lambda e: e.movement)
        return _movement_from(
            self._build(), self._powers_fitted(_MOVE_POWER_XMLIDS),
            ctx=ActivationContext(in_hero_id=self.state.in_hero_id),
            slots=self._held_slots())

    def movement_outside(self, framework_id: str) -> list[MovementCapability]:
        """`movement_view` with every slot of ``framework_id`` left out,
        whatever its split, opened or not: the movement he has WITHOUT that
        framework's help (6E1 p.402-404). Every other framework's slots are
        read at their split, as `movement_view` reads them.

        A seat weighing a Multipower split asks this ("can he close on him
        without the split?"); before the opening `movement_view` counts the
        framework's slots as bought, so it cannot answer that. A framework
        he does not have raises `KeyError`.
        """
        frameworks = {f.framework_id: f for f in self.framework_view()}
        if framework_id not in frameworks:
            raise KeyError(
                f"{self.id!r} has no framework {framework_id!r}; he has "
                f"{sorted(frameworks)}")
        if self.snapshot is not None:
            (fw,) = [f for f in self._recorded().frameworks
                     if f.framework_id == framework_id]
            off = {s.slot_id for s in fw.slots}
            swaps = [(full, chosen) for sid, full, chosen in self._slot_choices()
                     if sid not in off]
            swaps += [(s.steps[-1].effect, SlotEffect.nothing()) for s in fw.slots]
            return self._recorded_split(
                self._recorded().movement, lambda e: e.movement, swaps=swaps)
        outside = [p for p in self._build().powers or []
                   if str(getattr(getattr(p, "parent", None), "id", "") or "")
                   != framework_id]
        fitted = [f for f in (self._fitted(p, _MOVE_POWER_XMLIDS) for p in outside)
                  if f is not None]
        # Its Running/Leaping slots hold nothing, whatever the split.
        off = {str(p.id): None for p in self._build().powers or []
               if str(getattr(getattr(p, "parent", None), "id", "") or "")
               == framework_id
               and (getattr(p, "xmlid", "") or "").upper() in _MOVE_CHARACTERISTICS}
        return _movement_from(
            self._build(), fitted,
            ctx=ActivationContext(in_hero_id=self.state.in_hero_id),
            slots={**self._held_slots(), **off})

    def senses(self) -> list["SenseCapability"]:
        """The character's Targeting Senses (spec §1a). Normal Sight always
        present; bought sense powers (IR, Radar, Mind Scan, …) added from
        hero.powers. Mirrors movement_view()."""
        if self.snapshot is not None:
            return self._recorded().senses
        from kirby_combat.perception import _sense_capabilities
        return _sense_capabilities(self._build())

    def has_combat_sense(self) -> bool:
        """True if this combatant has the Combat Sense Talent (spec §1a).
        The seam Plan 2 reads to negate the HtH-blind penalty; mirrors
        ``senses()``. The HtH negation lives in Plan 2."""
        if self.snapshot is not None:
            return self._recorded().has_combat_sense
        from kirby_combat.perception import has_combat_sense
        return has_combat_sense(self._build())

    def skill_roll_value(self, xmlid: str) -> int | None:
        """The 3d6 roll target for a skill the character has (e.g. STEALTH),
        from the cost engine's computed ``Skill.roll_value``. ``None`` if the
        skill is absent or has no numeric roll (caller treats None as "can't
        hide" / auto-perceived). Same source the driver's throw ``_roll_skill``
        reads.

        Verified against a real STEALTH-bearing character: ``roll_value``
        is the correct attribute and is an ``int`` for roll-based skills. Some
        skills (e.g. PROFESSIONAL_SKILL variants) expose ``roll_value`` as an
        unbound method rather than a computed value — guard against non-numeric
        so those never crash a perception contest.
        """
        return self.skill_rolls().get((xmlid or "").upper())

    def skill_rolls(self) -> dict[str, int]:
        """Every skill this character has a numeric 3d6 roll for, by xmlid.

        THE ONE DOOR ``skill_roll_value`` goes through, so a rebuilt
        combatant answers from the recorded rolls without a second lookup
        path in the resolvers --- ``perception`` asks for STEALTH, the
        Paramedics and Acrobatics resolvers ask for theirs, and all three go
        on calling ``skill_roll_value``.

        First occurrence of an xmlid wins, including when that first
        occurrence has no numeric roll: the search this replaced returned on
        the first xmlid match and answered ``None`` if that one's
        ``roll_value`` was an unbound method, and a later duplicate must not
        quietly start answering for it.
        """
        if self.snapshot is not None:
            return dict(self._recorded().skill_rolls)

        rolls: dict[str, int] = {}
        seen: set[str] = set()
        build = self._build()
        # kirby-cost works `roll_value` out lazily against ONE global active
        # hero, and `LoadedHero` tells multi-hero consumers to set it before
        # reading; without this every man in a fight rolled off the
        # characteristics of whoever was built last.
        with _as_active_hero(build):
            for sk in getattr(build, "skills", None) or []:
                xmlid = (getattr(sk, "xmlid", None) or "").upper()
                if not xmlid or xmlid in seen:
                    continue
                seen.add(xmlid)
                rv = getattr(sk, "roll_value", None)
                if rv is None:
                    continue
                try:
                    rolls[xmlid] = int(rv)
                except (TypeError, ValueError):
                    continue
        return rolls

    def maneuver_view(self) -> list["MartialManeuverView"]:
        """Build a MartialManeuverView per bought martial maneuver on this
        character (martial-arts §3). Reads ``self.hero.martial_arts``; parses
        the HD CV grammar via ``parse_cv``; reuses ``_base_reach_m`` for HTH
        reach. Robust to a missing list (returns ``[]``) and to a maneuver
        missing any field (getattr fallbacks).

        Only real maneuvers (``xmlid == "MANEUVER"``) are surfaced — the
        loader's MARTIALARTS section also yields a blank List wrapper
        (``GENERIC_OBJECT``) and extra-damage-class elements (``EXTRADC``),
        which are not declarable maneuvers and are filtered out.

        Flag heuristics are grounded in the maneuvers' actual EFFECT strings
        (real character data), not the display names:
          - is_dodge:  "dodge" in effect  (Martial Dodge: "Dodge, ...")
          - is_block:  "block" in effect  (Defensive Block: "Block, Abort")
          - target_falls: "target falls" in effect (Throws: "...; Target Falls")
          - is_attack: a to-hit maneuver — False for Dodge/Block and for
            Escape (escapes a Grab, no offensive roll: "[STRDC] vs. Grabs").
        """
        from kirby_combat.actions.cv_parser import parse_cv
        from kirby_combat.actions.maneuver_effects import damage_family

        if self.snapshot is not None:
            return self._recorded().maneuvers

        out: list[MartialManeuverView] = []
        reach = _base_reach_m(self._build())
        section = list(getattr(self._build(), "martial_arts", None) or [])
        # EXTRA DAMAGE CLASSES. 6E2 p.92: each adds one DC to every Martial
        # Maneuver. kirby-cost sums them in `Maneuver.total_dc_no_str`, which
        # reads the engine's global active hero and so cannot be asked about
        # this one; the sum is the same walk over the same section. Ranged
        # maneuvers take RANGEDDC instead, and are not offered here.
        extra_dc = sum(
            int(getattr(m, "levels", 0) or 0) for m in section
            if (getattr(m, "xmlid", "") or "").upper() == "EXTRADC"
        )
        # 6E2 p.92: a Weapon Element lets a barehanded style be used with a
        # weapon; without one, a maneuver HD marks "used with a weapon" is a
        # weapon style's, and is not used barehanded.
        has_weapon_element = any(
            (getattr(m, "xmlid", "") or "").upper() == "WEAPON_ELEMENT"
            for m in section
        )
        for m in section:
            # Only declarable maneuvers; skip List wrappers / EXTRADC elements.
            if (getattr(m, "xmlid", "") or "").upper() != "MANEUVER":
                continue

            effect = getattr(m, "effect", "") or ""
            effect_l = effect.lower()
            ocv = parse_cv(getattr(m, "ocv", "--")).flat()
            dcv = parse_cv(getattr(m, "dcv", "--")).flat()
            is_ranged = (getattr(m, "category", "Hand To Hand") or "").strip().lower().startswith("ranged")
            damage_type = damage_family(effect, int(getattr(m, "damage_type", 0) or 0))

            is_dodge = "dodge" in effect_l
            # A Block, not a blow that must FOLLOW one (Counterstrike's
            # "Must Follow Block" is an attack).
            is_block = bool(re.search(r"(?<!must follow )\bblock\b", effect_l))
            # Dodge / Block are reactive (no offensive to-hit). Escape ("vs. Grabs")
            # breaks free of a Grab and rolls no attack either.
            # "[DAMAGE] vs Grabs" (a custom one) writes it without the stop.
            is_escape = bool(re.search(r"\bvs\.? grabs\b|\bescape\b", effect_l))
            is_attack = not (is_dodge or is_block or is_escape)
            target_falls = "target falls" in effect_l

            name = str(getattr(m, "display", "") or getattr(m, "_alias", "") or "Maneuver")
            out.append(MartialManeuverView(
                # The maneuver object's own id. It was "{xmlid}:{name}", which
                # collided in 110 corpus cases (every maneuver shares the
                # xmlid "MANEUVER", so the name was carrying the whole burden)
                # and forced callers into a colon-delimited parse.
                maneuver_id=str(getattr(m, "id", "") or ""),
                name=name,
                ocv=ocv,
                dcv=dcv,
                dc_bonus=(int(getattr(m, "dc", 0) or getattr(m, "dcs", 0) or 0)
                          + (0 if is_ranged else extra_dc)),
                extra_dcs=0 if is_ranged else extra_dc,
                add_str=bool(getattr(m, "add_str", False)),
                damage_type=damage_type,
                phase=str(getattr(m, "phase", "1/2") or "1/2"),
                category_is_ranged=is_ranged,
                reach_m=0.0 if is_ranged else reach,
                is_attack=is_attack,
                is_block=is_block,
                is_dodge=is_dodge,
                target_falls=target_falls,
                effect=effect,
                hd_defense=str(getattr(m, "defense", "") or ""),
                sense_input=str(getattr(m, "input", "") or ""),
                weapon_use=(
                    WeaponUse.BAREHANDED if not getattr(m, "use_weapon", False)
                    else WeaponUse.EITHER if has_weapon_element
                    else WeaponUse.WEAPON_ONLY),
            ))
        return out

    def reserves(self) -> "list[EnduranceReserve]":
        """His Endurance Reserves (6E1 p.205), read off the build."""
        if self.snapshot is not None:
            return self._recorded().reserves
        return _endurance_reserves(self._build())

    def framework_view(self) -> "list[FrameworkView]":
        """Power frameworks (Multipower / Elemental Control / VPP) with
        reserve/pool + typed slots, each attack slot linked to its
        AttackPower. Pure read over the build model. Empty for combatants
        with no framework.

        Each slot's id is `_slot_id_of`'s, the one formula every reader of
        framework slots shares (the attacks, the split, the ladders), so a
        slot here links to its attack. A slot with no HD id of its own gets a
        process-local stand-in that must never be stored; a framework holding
        one cannot be split (`slot_id_is_stable`).
        """
        if self.snapshot is not None:
            return [_unpriced(fw) for fw in self._recorded().frameworks]
        return self._framework_views(priced=False, only=None)

    def priced_framework_view(self) -> "list[FrameworkView]":
        """`framework_view` with each slot's priced ladder (`PricedSlotView`).

        Pricing every rung of every slot is the costly part of reading a
        framework, and the per-Phase readers (allocation, enumeration,
        lockout, upkeep) never look at it, so `framework_view` leaves it out.
        Asked for by the snapshot, which records it, and by a split, which is
        held to it (`framework.SlotTerms`). The ladders are memoised
        (`_ladders`).
        """
        if self.snapshot is not None:
            return self._recorded().frameworks
        return self._framework_views(priced=True, only=None)

    def priced_framework(self, framework_id: str) -> "FrameworkView | None":
        """One framework with its ladders (`priced_framework_view`), or None
        when he has no framework of that id.

        Prices THAT framework only, so a reader offering or checking one
        Multipower's split (the menu, the brief, the resolver) cannot be
        broken by a ladder error in some other framework he carries; an error
        pricing this one still raises.
        """
        if self.snapshot is not None:
            views = self._recorded().frameworks
        else:
            views = self._framework_views(priced=True, only=framework_id)
        return next((v for v in views if v.framework_id == framework_id), None)

    def _framework_views(self, *, priced: bool,
                         only: str | None) -> "list[FrameworkView]":
        from kirby_cost.io.framework_access import (  # lazy
            framework_kind, framework_slots, reserve_or_pool, slot_is_variable,
            vpp_pool,
        )
        from kirby_combat.models import FrameworkView, PricedSlotView, SlotView

        # Every attack of each slot, in the order written: a Compound Power
        # slot's attack parts all carry its slot id (`_with_enclosing_slot`),
        # and the slot is all of them at once (6E1 p.119; re-review N2).
        attacks_by_slot: dict[str, list["AttackPower"]] = {}
        for a in _with_adjusted_dice(
                self._attacks_from_build(at_split=False), self.state.adjusted_dice,
                self.state.doubling):
            if a.slot_id:
                attacks_by_slot.setdefault(a.slot_id, []).append(a)
        ladders = self._ladders() if priced else None
        out: list[FrameworkView] = []
        for p in (self._build().powers or []):
            kind = framework_kind(p)
            if kind is None:
                continue
            if only is not None and str(getattr(p, "id", "") or "") != only:
                continue
            slots: list[SlotView] = []
            for child in framework_slots(self._build(), p):
                cx = (getattr(child, "xmlid", "") or "").upper()
                # Exact same formula as _build_attack_power so attacks_by_slot links.
                sid = _slot_id_of(child)
                atks = tuple(attacks_by_slot.get(sid, ()))
                plain = dict(
                    slot_id=sid,
                    name=_slot_label(child, hero=self.hero),
                    active_points=int(getattr(child, "active_cost", 0) or 0),
                    variable=slot_is_variable(p, child),
                    kind=("attack" if atks else "other"),
                    attacks=atks,
                )
                slots.append(
                    SlotView(**plain) if ladders is None else PricedSlotView(
                        **plain, steps=ladders(child, plain["variable"])))
            out.append(FrameworkView(
                # The framework's identity. Consumers matched on xmlid, which
                # is ambiguous for the 113 corpus characters carrying two or
                # more frameworks; xmlid stays for display and rules.
                framework_id=str(getattr(p, "id", "") or ""),
                xmlid=(getattr(p, "xmlid", "") or ""),
                name=(getattr(p, "name", None) or
                      getattr(p, "alias", "") or "Framework"),
                kind=kind,
                # A VPP's pool lives on ``levels`` (base_cost is 0 for a VPP),
                # so read it via vpp_pool; Multipower/EC reserve is base_cost.
                reserve_or_pool=(vpp_pool(p) if kind == "vpp"
                                 else reserve_or_pool(p)),
                slots=slots,
            ))
        return out

    def _ladders(self):
        """``(power, variable) -> steps``, memoised per build.

        A slot's ladder is a pure function of the purchase, the identity he
        is in (which parts of a Compound Power are in play) and the STR an
        attack is built against, so it is kept on the BUILD (`_LADDERS`),
        keyed by those, and a fresh combatant over the same build (every
        `replace`, every Phase) does not price it again.
        """
        str_ = self.combat_stats().str_
        held = _LADDERS.setdefault(self.hero, {}).setdefault(
            (self.state.in_hero_id, str_), {})

        def steps_of(power, variable: bool):
            key = _slot_id_of(power)
            if key not in held:
                held[key] = self._slot_steps(power, variable=variable, str_=str_)
            return held[key]
        return steps_of

    def _slot_steps(self, power, *, variable: bool, str_: int) -> "tuple[SlotStep, ...]":
        """The slot's ladder (6E1 p.402-404), for a snapshot to carry.

        A variable slot's rungs are kirby-cost's own (`ladder`); a fixed slot
        is nothing or as bought; a variable slot kirby-cost cannot ladder
        (`NotLadderable`: Damage Reduction, Damage Negation, flat-cost powers)
        has exactly those two (controller ruling R9). The live views raise on
        a part-share of one, so a split must never hold one
        (`framework._check_split` refuses it, from these steps) and a rebuilt
        combatant raises if it meets one (`_slot_swaps`). A slot not in play
        in this identity (one part of a Compound Power, Only In Alternate
        Identity) gives nothing at any rung. No cost arithmetic here.
        """
        from kirby_cost.engine.allocation import NotLadderable, ladder, step_display

        full = int(getattr(power, "active_cost", 0) or 0)
        in_play = self._in_play(power)

        def rung(points: int, display: str) -> SlotStep:
            return SlotStep(points, display, _slot_contribution(
                power, points, str_for_augmentation=str_, hero=self.hero,
                in_play=self._in_play)
                if in_play else SlotEffect.nothing())

        rungs = [SlotStep(0, "", SlotEffect.nothing())]
        if variable:
            try:
                fits = ladder(power, hero=self.hero)
            except NotLadderable:
                fits = []
            rungs += [rung(f.active_points, step_display(f.power, hero=self.hero))
                      for f in fits if 0 < f.active_points < full]
        # The top rung is the slot as bought. A purchase costing nothing (a
        # Naked Advantage) still has to hold a point to be on: a slot holding
        # none is off (6E1 p.402-403), so its rung is 1. Each rung's words
        # are kirby-cost's (`step_display`: "Blast 6d6", "Flight 30m").
        rungs.append(rung(max(full, 1), step_display(power, hero=self.hero)))
        return tuple(rungs)

    def has_self_contained_breathing(self) -> bool:
        """True if a Life Support power in the build he is in carries the
        Self-Contained Breathing Adder (6E1 p.245): he does not breathe, so
        nothing reaches him through his breath and he cannot suffocate.

        Read off the Adder's xmlid on ``assigned_adders``, where kirby-cost
        keeps a purchase's Adders. This used to match words in the power's
        name and in an ``adders`` attribute the build objects do not have,
        so a Life Support bought in Hero Designer (Ravel's, unnamed) never
        counted: only one whose NAME said "Self-Contained Breathing" did.
        Read off ``_build()``, so one bought Only In Hero ID counts only in
        his Hero identity (`identity.build_in_play`)."""
        # TODO: does not recurse into sub_powers — a LIFESUPPORT inside a
        # Multipower/Framework slot is missed (matches attack_view's first-pass
        # behavior; revisit if a framework-housed Life Support character appears).
        if self.snapshot is not None:
            return self._recorded().has_self_contained_breathing
        for p in getattr(self._build(), "powers", []) or []:
            if (getattr(p, "xmlid", "") or "").upper() != "LIFESUPPORT":
                continue
            if any((getattr(a, "xmlid", "") or "").upper() == "SELFCONTAINEDBREATHING"
                   for a in getattr(p, "assigned_adders", None) or []):
                return True
        return False

    def can_swim(self) -> bool:
        """False if explicitly flagged (the 'cannot_swim' session status — set by
        a driver or demo, for e.g. a cat) OR no swimming capability; else True.
        Everyone has base Swimming in 6E, so the marker is the decisive signal."""
        if "cannot_swim" in self.state.statuses:
            return False
        return self.swimming_m() > 0.0

    def swimming_m(self) -> float:
        """Metres of Swimming this character has.

        Split out of ``can_swim`` so the CAPABILITY is what a snapshot
        records and the session status stays live: freezing ``can_swim``'s
        verdict would have made setting or clearing ``cannot_swim`` on a
        rebuilt combatant a no-op in one direction.
        """
        if self.snapshot is not None:
            return self._recorded().swimming_m
        try:
            return float(self.hero.characteristic_value("SWIMMING")) or 4.0  # 6E base swimming
        except Exception:
            return 4.0  # 6E base swimming


# ─────────────────────────────────────────────────────────────────────────────
# Helpers — pure functions over a LoadedHero. These are the bridge between
# HD's full-fidelity model and the flat AttackPower / DefenseItem records the
# resolution layer consumes.
# ─────────────────────────────────────────────────────────────────────────────

# Reach constants (reach spec §1; corrected 2026-08-31)
# BASE_REACH_M (now in models.py, so a stat block's Strike shares it): 1m, per
# THREE citations — 6E2 p54 (which sets a character's base Reach at one metre),
# 6E2 p38 (the Range Modifier table gives the reach band its own row at 1m,
# listed separately from the next band up), and 6E1 p229 (a character with no
# Growth can hit only targets within his own Reach, one metre).
#   This was 2.0, justified in a comment as 6E hex-adjacency (2m) with no
#   page behind it. A codex search finds no rule supporting a 2m reach.
#   Consequence (once the move_strike gate lands — nothing in this engine
#   gates on reach yet): many attacks that used to resolve as a direct strike
#   will require a real close, so the move_strike composite carries more
#   traffic.
# _STRETCH_M_PER_LEVEL: each level of the Stretching power extends reach by
#   1 metre. Verified against Main6E.hdt: LVLCOST="1" LVLVAL="1" → 1 CP per
#   1m, so LEVELS == metres of stretching. Evidence: Ravel.hdc LEVELS="8"
#   → 8m stretch, total reach 9m.
_STRETCH_M_PER_LEVEL: float = 1.0


def hero_combatant_from_build_doc(doc: dict, *, id: str) -> HeroCombatant:
    """A combatant from a stored build doc.

    THE ONE PLACE a build doc becomes a combatant. A fight is rebuilt from
    the doc pinned on its participant row, so every rebuild comes through
    here and gets a combatant built by the same rule. Lifted from
    kirby-api's `builds/combatant_loader.py` (plan 3, ruling R8), whose
    database half has successors elsewhere (kirby-build-store).

    ``id`` is required: it is the combatant's id in the fight's log (a
    participant row, say). kirby-api slugged the hero's name or fell back to
    a character id; a fight's ids are the caller's to state.

    The fighter is costed against kirby-cost's configured template, as
    before: `kirby_cost.io.build_json.build_from_json`, which reads
    ``KIRBY_COST_HDT``. This package does not load builds itself.

    A malformed doc raises ValueError naming ``id``.
    """
    from kirby_cost.io.build_json import BuildDocError, build_from_json

    try:
        hero = build_from_json(doc)
    except BuildDocError as e:
        raise ValueError(f"the build doc for combatant {id!r} is invalid: {e}") from e
    return HeroCombatant.from_build(hero, id=id)


def _base_reach_m(hero) -> float:
    """His own melee reach in metres: 1m base + Stretching levels (in metres).

    6E2 p54 sets a character's base Reach at one metre; 6E2 p38 and 6E1 p229
    agree.

    TOP-LEVEL POWERS ONLY, deliberately. Stretching bought inside a Compound
    Power beside an attack is that weapon's Reach (6E1 p.284; weapon lengths
    6E2 p.201), not the man's: RULING (controller, 2026-12-03) -- it reaches
    only with that weapon (`weapon_reach_m`), never with his fist. Equipment
    is not walked for the same reason.

    Mirrors the power-walk pattern used for FORCEFIELD/can_swim().
    """
    stretch = 0
    for p in getattr(hero, "powers", []) or []:
        if (getattr(p, "xmlid", None) or "").upper() == "STRETCHING":
            stretch += int(getattr(p, "levels", 0) or 0)
    return BASE_REACH_M + stretch * _STRETCH_M_PER_LEVEL


def weapon_reach_m(purchase) -> float:
    """The metres of Reach an attack's own weapon gives it, beyond his own.

    A weapon longer than Small reaches further than his arm (6E2 p.201:
    Medium +1m, Long +2m, Extra Long +3m), and that Reach is bought as
    Stretching limited to the weapon (6E1 p.284). The weapon is built as one
    Compound Power holding the attack and the Stretching (6E1 p.119), so the
    Reach is the STRETCHING levels inside the Compound that encloses
    ``purchase``; each level is a metre (`_STRETCH_M_PER_LEVEL`).

    0.0 when ``purchase`` is in no Compound, or its Compound holds no
    STRETCHING. The nearest enclosing Compound only: a Compound bought
    inside another is its own weapon. A part is found through kirby-cost's
    own up-links (`enclosing_purchases`: ``main_power``, then ``parent``),
    which a held weapon's view (`held_gear.HeldPurchase`) also answers, so
    the Reach travels with the weapon to whoever holds it (6E2 p.198).

    RULING (controller, 2026-12-03): applies in ANY fight, money or points:
    it is the weapon's construction, read off the build.
    """
    from kirby_cost.model.modifiers import enclosing_purchases

    compound = next(
        (p for p in enclosing_purchases(purchase)
         if (getattr(p, "xmlid", None) or "").upper() == "COMPOUNDPOWER"),
        None)
    if compound is None:
        return 0.0
    levels = 0
    seen: set[int] = {id(purchase)}

    def _walk(items) -> None:
        nonlocal levels
        for part in items:
            if id(part) in seen:
                continue
            seen.add(id(part))
            if (getattr(part, "xmlid", None) or "").upper() == "STRETCHING":
                levels += int(part.levels)
            _walk(parts_of(part))

    _walk(parts_of(compound))
    return levels * _STRETCH_M_PER_LEVEL


# ─────────────────────────────────────────────────────────────────────────────
# Movement capability view (movement spec §1)
#
# _MOVE_M_PER_LEVEL: each level of a movement power adds 1 metre of combat
#   speed. Verified against a real character: FLIGHT LEVELS="15" → 15m flight
#   (characteristic_value("FLIGHT") returns 0.0 — FLIGHT is a power, not a
#   characteristic; levels map 1:1 to metres). Applies equally to
#   TELEPORTATION, SWIMMING, and TUNNELING.
#
# Noncombat movement: `noncombat_multiple`. It was a table of x4 (running,
# leaping, flight, swimming) and x1 (teleportation, tunneling) that nothing
# cited and the book contradicts; see that function.
# ─────────────────────────────────────────────────────────────────────────────

_MOVE_M_PER_LEVEL: float = 1.0

# xmlids for movement powers (characteristics RUNNING/LEAPING handled separately)
_MOVE_POWER_XMLIDS: frozenset[str] = frozenset(
    {"FLIGHT", "TELEPORTATION", "SWIMMING", "TUNNELING"}
)

#: HERO's doubling progression, 6E1 p.448's table: x64, then x125, x250,
#: x500, x1,000 ... x64,000, x125,000. It repeats every ten doublings at
#: x1,000. 165 of 167 Improved Noncombat adders in the local library agree;
#: the other two, from an older Hero Designer, say x128 where the book says
#: x125.
_DOUBLING = (1, 2, 4, 8, 16, 32, 64, 125, 250, 500)


def noncombat_multiple(improved_levels: int) -> int:
    """Noncombat movement as a multiple of combat movement.

    6E1 p.155: his Noncombat Movement is twice his Combat Movement; p.157,
    Improved Noncombat: each +5 Character Points doubles his Noncombat rate in
    one mode of movement; p.300: Teleportation has a Noncombat mode, as other
    Movement Powers do. So x2, doubled once per level.
    """
    doublings = 1 + int(improved_levels)
    return 1000 ** (doublings // 10) * _DOUBLING[doublings % 10]


def _improved_noncombat_levels(obj) -> int:
    """Levels of IMPROVEDNONCOMBAT bought on this power or characteristic."""
    return sum(int(getattr(a, "levels", 0) or 0)
               for a in (getattr(obj, "assigned_adders", None) or [])
               if (getattr(a, "xmlid", "") or "").upper() == "IMPROVEDNONCOMBAT")


def _characteristic_move_end(hero, xmlid: str, combat_m: float) -> int:
    """A full move's END for Running or Leaping bought as a characteristic.

    Hero Designer prints no END for these, so there is no cost-engine
    figure to take. 6E1 p.156 prices it all the same: 1 END per 10 Active
    Points of the Movement Power, the free Running 12m included The points'
    worth of his whole move is the metres at the TEMPLATE's rate (LVLCOST
    per LVLVAL: Running 1 per metre, Leaping 1 per 2m) --- read off the
    characteristic, never written here. The book's own sheets: Running 14m
    1 END, Leaping 8m 1 END (6E2 p.178).
    """
    from kirby_combat.endurance import end_for_points

    char = next((c for c in getattr(hero, "characteristics", []) or []
                 if (getattr(c, "xmlid", "") or "").upper() == xmlid), None)
    if char is None:
        # NOT BOUGHT UP, so not on the build: a .hdc lists Running and
        # Leaping only when they are, and the cost engine seeds the base
        # (12m, 4m) from the template (`LoadedHero.compute_characteristic_
        # values`). The rate comes from that same template, asked the same
        # way.
        from kirby_cost.template.hdt_provider import HDTTemplateProvider

        char = HDTTemplateProvider().get_template_data(xmlid)
        if char is None:
            raise ValueError(f"{xmlid} has a value and the template does not define it")
    return end_for_points(combat_m * float(char.level_cost) / float(char.level_value))

# 6E1 p68: how fast he climbs depends on what he climbs, but the base rate is at
# most 2m a Phase. There is no CLIMBING characteristic and no CLIMBING power —
# the Skill is not a movement stat — so unlike every other mode this rate cannot
# be read from the cost engine. It is a rulebook constant, cited, in the same
# spirit as this module's END/NCM table.
_CLIMB_BASE_M: float = 2.0

# Per-mode vertical capability, as a fraction of combat_m.
#
# vertical_m is consumed downstream as `vertical_reach` (see
# scene/visibility.py: a vantage candidate over a wall only qualifies when
# `observer.z + vertical_reach >= wall_top`). A zero here means the mode can
# never be offered a point above ground, so every value must reflect what the
# mode can actually do in RAW terms:
#
#   running       0.0  — ground movement only (movement_reach._running gates
#                        on same elevation).
#   leaping       0.5  — 6E: vertical leap is half the horizontal distance;
#                        matches movement_reach._leaping's vertical_cap.
#   flight        1.0  — flight is full movement in ANY direction, straight up
#                        included; movement_reach._flight is a 3D range check
#                        (capped by the scene ceiling), not a horizontal one.
#   swimming      0.0  — only legal toward a water surface, and
#                        movement_reach._swimming requires the destination to
#                        be IN water at that surface's elevation; a vertical
#                        vantage in open air is never a legal swim landing.
#   teleportation 1.0  — you arrive anywhere within range, altitude included.
#                        movement_reach._teleportation still requires a
#                        *supported* landing, so unsupported mid-air arrivals
#                        remain refused — this only stops the vantage search
#                        being pruned before that guard ever runs.
#   tunneling     1.0  — tunneling moves through material in any direction,
#                        including up. NOTE: movement_reach._tunneling is a v1
#                        simplification (same elevation only, material DEF
#                        deferred), so a raised tunneling destination is still
#                        refused at resolution time today; this value describes
#                        the mode's capability, and is inert until that
#                        resolver grows vertical support.
_MOVE_VERTICAL_FRACTION: dict[str, float] = {
    "running":       0.0,
    "leaping":       0.5,
    "flight":        1.0,
    "swimming":      0.0,
    "teleportation": 1.0,
    "tunneling":     1.0,
    "climbing":      1.0,       # climbing is vertical by definition
}

# Map power xmlid → canonical mode name
_MOVE_XMLID_TO_MODE: dict[str, str] = {
    "FLIGHT":        "flight",
    "TELEPORTATION": "teleportation",
    "SWIMMING":      "swimming",
    "TUNNELING":     "tunneling",
}


def _movement_capabilities(hero) -> list[MovementCapability]:
    """Every movement mode the hero has as BOUGHT (see `_movement_from`):
    in his Hero identity, every framework read as written."""
    return _movement_from(hero, getattr(hero, "powers", []) or [],
                          ctx=ActivationContext(in_hero_id=True), slots={})


def _power_movement(p) -> MovementCapability | None:
    """The mode one movement power gives, or None when it gives no metres."""
    xmlid = (getattr(p, "xmlid", None) or "").upper()
    if xmlid not in _MOVE_POWER_XMLIDS:
        return None
    combat_m = int(getattr(p, "levels", 0) or 0) * _MOVE_M_PER_LEVEL
    if combat_m <= 0:
        return None
    mode = _MOVE_XMLID_TO_MODE[xmlid]
    ncm = noncombat_multiple(_improved_noncombat_levels(p))
    try:
        active_cost = float(getattr(p, "active_cost", None))
    except (TypeError, ValueError):
        active_cost = None
    if active_cost is not None and active_cost <= 0:
        active_cost = None      # unusable as a points-per-metre divisor
    return MovementCapability(
        mode=mode,
        combat_m=combat_m,
        noncombat_m=combat_m * ncm,
        # The cost engine's END column, modifiers and all (6E1 p.156).
        end_cost=int(getattr(p, "end_usage", 0) or 0),
        vertical_m=combat_m * _MOVE_VERTICAL_FRACTION[mode],
        active_cost=active_cost,
        uses_end_reserve=bool(getattr(p, "use_end_reserve", False)),
    )


def _movement_from(hero, powers, *, ctx: ActivationContext,
                   slots: dict) -> list[MovementCapability]:
    """Enumerate every movement mode available to the hero.

    ``powers`` are the purchases to read the power-derived modes from: the
    build's own for `_movement_capabilities`, or the same list with each
    framework slot at the points its split gave it (6E1 p.402-404).

    Emits one ``MovementCapability`` per mode that has combat_m > 0:
    - RUNNING and LEAPING are the characteristic's TOTAL, read through the
      cost engine's activation wheel as the stat block reads STR: the
      characteristic plus every purchase HD counts toward it (a speedster's
      Running power, 6E1 p.277), with ``slots`` saying how his frameworks
      hold their slots (6E1 p.402-404) and ``ctx`` his identity. A hero
      with no purchase walk (the test stubs) gives ``characteristic_value``.
    - FLIGHT/TELEPORTATION/SWIMMING/TUNNELING are powers — walk hero.powers
      for each xmlid and convert levels → metres via ``_MOVE_M_PER_LEVEL``.

    Zero-distance modes (no levels, or characteristic value == 0) are
    omitted so callers never see dead entries.
    """
    out: list[MovementCapability] = []

    # ── Characteristic-derived modes ────────────────────────────────────────
    read_states = getattr(hero, "characteristic_states", None)
    states = (read_states(_MOVE_CHARACTERISTICS, slots=slots)
              if read_states is not None else None)
    for xmlid, mode in (("RUNNING", "running"), ("LEAPING", "leaping")):
        combat_m = (float(states[xmlid].value(ctx)) if states is not None
                    else float(hero.characteristic_value(xmlid)))
        if combat_m <= 0:
            continue
        char = next((c for c in getattr(hero, "characteristics", []) or []
                     if (getattr(c, "xmlid", "") or "").upper() == xmlid), None)
        ncm = noncombat_multiple(_improved_noncombat_levels(char))
        vertical_m = combat_m * _MOVE_VERTICAL_FRACTION[mode]
        out.append(MovementCapability(
            mode=mode,
            combat_m=combat_m,
            noncombat_m=combat_m * ncm,
            end_cost=_characteristic_move_end(hero, xmlid, combat_m),
            vertical_m=vertical_m,
        ))

    # ── Power-derived modes ─────────────────────────────────────────────────
    for p in powers:
        capability = _power_movement(p)
        if capability is not None:
            out.append(capability)

    # ── Climbing (6E1 p68) ──────────────────────────────────────────────────
    # Neither a characteristic nor a power, so it gets its own unconditional
    # block: EVERY hero can climb ordinary things without the Skill. Having the
    # Climbing Skill gates DIFFICULT faces (enforced by the consumer against a
    # face's climb_difficulty), not whether the mode exists.
    # RULING: no END. Climbing is a Skill (6E1 p.68), not a Movement Power,
    # and the book prints no END for it; Skills cost none (6E2 p.131).
    out.append(MovementCapability(
        mode="climbing",
        combat_m=_CLIMB_BASE_M,
        # RULING: climbing has no noncombat rate. It is a Skill, not a
        # Movement Power, and 6E1 p.155's doubling is a Movement rule.
        noncombat_m=_CLIMB_BASE_M,
        end_cost=0,
        vertical_m=_CLIMB_BASE_M * _MOVE_VERTICAL_FRACTION["climbing"],
        active_cost=None,
    ))

    return out


#: Extra Time on a Reserve's REC (HD's EXTRATIME options) -> the Time
#: Chart key in `actions.adjust.DELAYED_RETURN_TURNS`, which measures the
#: chart in Turns. The steps of a Turn or less are absent on purpose: an
#: Endurance Reserve recovers no more than once a Turn
#: (6E1 p.205), so those Recover every Turn.
_EXTRA_TIME_TO_CHART = {
    "1MINUTE": "MINUTE", "5MINUTES": "FIVEMINUTES", "20MINUTES": "20MINUTES",
    "1HOUR": "HOUR", "6HOURS": "6HOURS", "1DAY": "DAY", "1WEEK": "WEEK",
    "1MONTH": "MONTH", "1SEASON": "SEASON", "1YEAR": "YEAR",
    "5YEARS": "FIVEYEARS", "25YEARS": "TWENTYFIVEYEARS", "1CENTURY": "CENTURY",
}
_A_TURN_OR_LESS = frozenset({"PHASE", "SEGMENT", "FULL", "EXTRA", "TURN"})


def _reserve_recovers_every(reserve) -> int | None:
    """Turns between a Reserve's Recoveries, or None if it never Recovers in
    a fight (6E1 p.205-206).

    - No REC, or REC 0: nothing to Recover.
    - Limited Recovery (6E1 p.206: recovers END only in some circumstances,
      such as while plugged in to a power socket): RULING, never in a fight ---
      the circumstance is the build's prose, which no engine reads, and a fight
      is not where one recharges.
    - Extra Time: its step on the Time Chart, in Turns.
    - Otherwise every Turn.
    Custom Limitations (HD's free-text LIMITEDPOWER, a bare MODIFIER) say
    nothing machine-readable about timing and are not read for it.
    """
    from kirby_cost.model.modifiers import find_modifier

    from kirby_combat.actions.adjust import DELAYED_RETURN_TURNS

    rec = getattr(reserve, "rec", None)
    if rec is None or int(getattr(rec, "levels", 0) or 0) <= 0:
        return None
    if find_modifier(rec, "LIMITEDRECOVERY") is not None:
        return None
    extra = find_modifier(rec, "EXTRATIME")
    if extra is None:
        return 1
    option = str(extra.option_id or "").upper()
    if option in _A_TURN_OR_LESS:
        return 1
    if option not in _EXTRA_TIME_TO_CHART:
        raise ValueError(
            f"Endurance Reserve {getattr(reserve, 'id', '?')!r}: its REC's "
            f"Extra Time option {option!r} is not on the Time Chart this "
            "engine reads")
    return DELAYED_RETURN_TURNS[_EXTRA_TIME_TO_CHART[option]]


def _endurance_reserves(hero) -> "list[EnduranceReserve]":
    """Every ENDURANCERESERVE on the build, wherever a List puts it."""
    from kirby_combat.models import EnduranceReserve

    out: list = []

    def walk(objs):
        for o in objs or []:
            if (getattr(o, "xmlid", "") or "").upper() == "ENDURANCERESERVE":
                rec = getattr(o, "rec", None)
                out.append(EnduranceReserve(
                    id=str(getattr(o, "id", "") or ""),
                    name=str(getattr(o, "name", "") or getattr(o, "alias", "") or ""),
                    max_end=int(getattr(o, "levels", 0) or 0),
                    rec=int(getattr(rec, "levels", 0) or 0) if rec is not None else 0,
                    recovers_every_turns=_reserve_recovers_every(o),
                ))
            walk(parts_of(o))

    walk(getattr(hero, "powers", None))
    for r in out:
        if not r.id:
            raise ValueError("an Endurance Reserve on the build has no id to be spent by")
    return out


# Defense xmlids that appear on hero.powers and contribute to defense_view().
_DEFENSE_XMLIDS = {
    "FORCEFIELD",                    # 6E: still parses; display 'Resistant Protection'
    "RESISTANTPROTECTION",
    "ARMOR",                          # 5E carryover; some HDC files still use it
    "DAMAGENEGATION",
    "DAMAGEREDUCTION",
    "MENTALDEFENSE",
    "POWERDEFENSE",
    "FLASHDEFENSE",
    "KBRESISTANCE",
    "FORCEWALL",                      # treats as defensive in this iteration
}

#: The kinds `HeroCombatant._defence_purchases` prices at a framework split:
#: everything the stat block totals and everything `defense_view` lists, so
#: both read the same priced purchase.
_DEFENCE_WALK_XMLIDS = frozenset(_STAT_POWER_XMLIDS | _DEFENSE_XMLIDS)


def _csl_skills(hero) -> list:
    """Every COMBAT_LEVELS purchase on this build, wherever it was bought.

    SKILLS **AND** POWERS. This walked `hero.skills` alone for a day, and
    PowerLad -- one of the three authored corpus characters -- buys his
    Combat Skill Levels in the POWERS section, which HERO Designer permits
    and which `hero.skills` therefore never shows. His levels were not
    merely unmatched; they were never found. Containers are recursed for
    the same reason `_has_modifier` recurses: a purchase inside a List or a
    Compound Power is still a purchase.
    """
    from kirby_combat.parts import purchases_in

    return [p for p in purchases_in(hero, ("skills", "powers", "talents", "perks"))
            if (getattr(p, "xmlid", None) or "").upper() == "COMBAT_LEVELS"]


def _csl_breadth(skill) -> str:
    """Which of 6E1 p.70's six breadths this level was bought at, as
    kirby-cost reads it (`kirby_cost.engine.csl.breadth_of`), lower-cased
    for `CombatSkillLevel.breadth`.

    THE FALLBACK IS THE NARROW END, not the broad one: an option that is
    none of the six reads as "single", which reaches only an attack the
    level names and so reaches nothing when it names none. Defaulting to
    "all" would mean every level that could not be classified quietly
    became the ten-point breadth, which is the error a sim never notices:
    everybody is simply a little better than they paid to be.
    """
    breadth = breadth_of(skill)
    return breadth.value.lower() if breadth is not None else "single"


def _has_modifier(power, mod_xmlid: str) -> bool:
    """True if the modifier binds this power. Delegates to the engine.

    This used to be a flat loop over ``assigned_modifiers``, which answered a
    narrower question than every caller was asking. It did not recurse into a
    container (a List holds its contents in ``objects``, a CompoundPower in
    ``powers``) and it did not read an enclosing purchase's modifiers, so a
    Multipower slot fought without the Advantage its POOL carries. Everything
    behind it — ARMORPIERCING, PENETRATING, HARDENED, IMPENETRABLE, DOESBODY —
    was silently under-reported for exactly those powers.

    Both rules belong to the object model, so they live in kirby-cost with the
    objects rather than being re-derived here. See
    ``kirby_cost.model.modifiers``.
    """
    return has_modifier(power, mod_xmlid)


def _modifier_levels(power, mod_xmlid: str) -> int:
    """Levels on that modifier, 0 when absent. See ``_has_modifier``."""
    return modifier_levels(power, mod_xmlid)


def _activation_roll(power) -> int | None:
    """6E1 p.392's Activation Roll for this power, or None if it has none.

    HD's ACTIVATIONROLL options ARE the numbers -- OPTION XMLIDs "8"
    through "15", the 8- at -2 and the 15- at -1/4 -- so the target is read
    straight off the chosen option rather than mapped from a level.

    Through `find_modifier`, which is `_has_modifier`'s own resolver: it
    recurses into containers and reads an enclosing purchase's modifiers,
    so a Multipower slot inherits an Activation Roll its POOL was bought
    with. A flat loop over `assigned_modifiers` would have missed exactly
    the builds where a whole framework is unreliable.

    None on anything unreadable, never 0: see `AttackPower.activation_roll`
    for why those two answers must never be the same one.
    """
    mod = find_modifier(power, "ACTIVATIONROLL")
    if mod is None:
        return None
    option = getattr(mod, "_selected_option", None)
    for candidate in (getattr(option, "xmlid", None),
                      getattr(mod, "option_id", None)):
        try:
            return int(str(candidate).strip())
        except (TypeError, ValueError):
            continue
    return None


# NAKEDMODIFIER INPUT-field parsing.
#
# HD lets you buy a "naked advantage" (xmlid=NAKEDMODIFIER) that
# applies an Advantage to a slice of an existing power or
# characteristic. The classic defensive use is "Tough As Granite":
# buy a NAKEDMODIFIER carrying RESISTANT, with INPUT="for 45 PD/45 ED",
# meaning 45 points of the character's PD and 45 of their ED become
# resistant. Without this parse, STONEWARD-class bricks show rPD=0
# and die to any HKA — a foundational rules error in any sim.
_INPUT_DEFENSE_RE = re.compile(
    r"(\d+)\s*(PD|ED|MD|POWD|POWER\s*DEFENSE|FLASHD|FLASH\s*DEFENSE|MENTAL\s*DEFENSE)",
    re.IGNORECASE,
)


def _parse_input_for_defenses(input_str: str | None) -> dict[str, int]:
    """Parse a NAKEDMODIFIER INPUT string into {DEFENSE_KEY: points}.

    INPUT examples seen in published HDC:
      "for 45 PD/45 ED"     → {"PD": 45, "ED": 45}
      "for 30 ED"           → {"ED": 30}
      "for 20 Mental Def"   → {"MD": 20}

    Returns empty dict on no parse.
    """
    if not input_str:
        return {}
    out: dict[str, int] = {}
    for amount, kind in _INPUT_DEFENSE_RE.findall(input_str):
        k = re.sub(r"\s+", "", kind).upper()
        # Normalise common aliases to HeroCombatStats field-keyed names
        if k in ("MENTALDEFENSE",):
            k = "MD"
        elif k in ("POWERDEFENSE",):
            k = "POWD"
        elif k in ("FLASHDEFENSE",):
            k = "FLASHD"
        out[k] = out.get(k, 0) + int(amount)
    return out


def _has_assigned_modifier(power, target_xmlid: str) -> bool:
    target = target_xmlid.upper()
    for m in getattr(power, "assigned_modifiers", None) or []:
        if (getattr(m, "xmlid", "") or "").upper() == target:
            return True
    return False


#: Every characteristic the stat block reads, so the purchase tree can be
#: walked once for all of them. Kept beside _CHARACTERISTIC_FOR_STAT, whose
#: values this mirrors: a characteristic missing here simply falls back to the
#: per-xmlid walk, so the two drifting is a slowdown, never a wrong answer.
_STAT_XMLIDS = (
    "OCV", "DCV", "OMCV", "DMCV", "SPD", "DEX", "EGO", "INT", "STR",
    "CON", "PRE", "REC", "PD", "ED", "END", "BODY", "STUN",
)


#: The characteristics a framework slot adds to through the split
#: (`HeroCombatant._held_slots`, `SlotEffect.characteristics`), PD and ED
#: included: RULING R25 (controller, 2026-12-04), the sheet (kirby-cost's
#: characteristic total) owns PD/ED points, so a PD slot is totalled there at
#: the split (`contribution_from_held_slot`) and its defence terms add no
#: levels (`PdEdPoints.ON_SHEET`). Until 0.43.0 PD/ED slots were left out
#: here and added as defence terms instead, on top of whatever kirby-cost
#: had already totalled.
#: The movement characteristics a purchase can add to (6E1 p.277).
_MOVE_CHARACTERISTICS = ("RUNNING", "LEAPING")
_CHARACTERISTIC_SLOT_XMLIDS = frozenset(_STAT_XMLIDS) | set(_MOVE_CHARACTERISTICS)


def _characteristic_value(
    hero: "LoadedHero",
    xmlid: str,
    ctx: ActivationContext,
    extra: "list[Contribution]",
    states: "dict[str, CharacteristicState] | None" = None,
) -> float:
    """One characteristic's value with ``extra`` contributions in play.

    Prefers ``hero.characteristic_state(xmlid)`` — the cost engine's own
    base-plus-contributions object — and appends ``extra`` to its list, so a
    Drain, an Aid and a purchase limited to the Hero identity are all weighed
    by the same ``CharacteristicState.value()``.

    ``states`` is the whole block read in one walk (see
    ``LoadedHero.characteristic_states``); it is the same object
    ``characteristic_state`` would return, fetched once for every
    characteristic instead of once each.

    Falls back to ``temporal_characteristic`` for heroes that do not offer
    ``characteristic_state``: the replay snapshot stub in
    ``serialization/from_dict.py`` and the test stubs. Those carry a flat
    table of values and no purchase list, so their temporal value IS their
    base, and standing ``extra`` on top of it is the whole computation.
    """
    if states is not None and xmlid in states:
        state = states[xmlid]
        state = CharacteristicState(
            xmlid=state.xmlid,
            base=state.base,
            contributions=tuple(state.contributions) + tuple(extra),
        )
        return state.value(ctx)
    read_state = getattr(hero, "characteristic_state", None)
    if read_state is not None:
        state = read_state(xmlid)
        state = CharacteristicState(
            xmlid=state.xmlid,
            base=state.base,
            contributions=tuple(state.contributions) + tuple(extra),
        )
    else:
        state = CharacteristicState(
            xmlid=xmlid,
            base=float(hero.temporal_characteristic(xmlid, ctx)),
            contributions=tuple(extra),
        )
    return state.value(ctx)


@dataclass(frozen=True)
class DefenceTerms:
    """What purchases add to the defence half of the stat block, before the
    natural PD/ED are weighed against them (`_compute_stats_from_hero`).

    ADDITIVE across purchases, which is what lets a snapshot record one
    framework slot's terms at each step of its ladder and a rebuilt
    combatant sum the steps it chose.
    """

    pd_bonus: int       # extra non-resistant PD bought via PD-power rows
    ed_bonus: int
    rpd: int            # resistant PD from FORCEFIELD / ARMOR / RESISTANTPROTECTION
    red: int
    md: int
    powd: int
    flashd: int
    #: Slice of natural PD/ED/... that NAKEDMODIFIER+RESISTANT (or a RESISTANT
    #: advantage on a bare PD/ED power row) converts to resistant; capped
    #: against the pool at composition.
    naked_resistant: dict

    @classmethod
    def none(cls) -> "DefenceTerms":
        return cls(0, 0, 0, 0, 0, 0, 0,
                   {"PD": 0, "ED": 0, "MD": 0, "POWD": 0, "FLASHD": 0})

    def __sub__(self, other: "DefenceTerms") -> "DefenceTerms":
        return DefenceTerms(
            self.pd_bonus - other.pd_bonus, self.ed_bonus - other.ed_bonus,
            self.rpd - other.rpd, self.red - other.red, self.md - other.md,
            self.powd - other.powd, self.flashd - other.flashd,
            {k: v - other.naked_resistant[k]
             for k, v in self.naked_resistant.items()})

    def __add__(self, other: "DefenceTerms") -> "DefenceTerms":
        return DefenceTerms(
            self.pd_bonus + other.pd_bonus, self.ed_bonus + other.ed_bonus,
            self.rpd + other.rpd, self.red + other.red, self.md + other.md,
            self.powd + other.powd, self.flashd + other.flashd,
            {k: v + other.naked_resistant[k]
             for k, v in self.naked_resistant.items()})


_RESISTANT_PROTECTION_XMLIDS = frozenset({"FORCEFIELD", "RESISTANTPROTECTION",
                                          "ARMOR"})


def resistant_protection_split(p) -> tuple[int, int, int, int]:
    """``(pd, ed, md, power_defense)`` one Resistant Protection gives, as
    the build declares it (6E1 p.275: the buyer says which defenses it
    provides when he buys it). The one reading of the split: the stat block
    (`defence_terms`) and the item (`_power_to_defense_item`) both take it
    from here.

    ASK THE BUILD. HD splits Resistant Protection across PD/ED/MD/POWD on
    the element itself (PDLEVELS/EDLEVELS/...), and `ForceField.XML_ATTRS`
    has read them for a long time. This used to guess half-and-half instead
    -- Power Lad's 45 points became 23/22 rather than the 25/20 he bought --
    because the split was believed to live on adders.

    NO SPLIT IS NOT A SPLIT. In HD the split IS the power: `ForceField
    .getLevels()` returns PDLEVELS + EDLEVELS + MDLEVELS + POWDLEVELS,
    `restoreFromSave` resets LEVELS to that sum and `getSaveXML` writes all
    four, so every build HD wrote states it (all 505 Resistant Protections
    in the 795-file library do, and each sums to its LEVELS, 2026-12-05).
    A power with levels and no split could only be hand-built; it was read
    half PD, half ED (a default), and is now refused by name. A power of no
    levels gives nothing, HD's own reading.
    """
    fields = ("pd_levels", "ed_levels", "md_levels", "powd_levels")
    split = tuple(int(getattr(p, f)) for f in fields)
    levels = int(p.levels)
    if not any(split) and not levels:
        return split
    if any(split) and sum(split) == levels:
        return split
    if any(split):
        # HD resets LEVELS to the split's sum on load (`restoreFromSave`), so
        # a doc whose two disagree has lost one of them: refused, not guessed.
        raise ValueError(
            f"Resistant Protection {getattr(p, 'name', None) or p.xmlid!r} "
            f"(id {getattr(p, 'id', None)!r}) has {levels} levels but its "
            f"split {dict(zip(fields, split))} sums to {sum(split)}: re-export "
            "it from its .hdc (6E1 p.275; HD's levels are the split's sum)")
    raise ValueError(
        f"Resistant Protection {getattr(p, 'name', None) or p.xmlid!r} "
        f"(id {getattr(p, 'id', None)!r}) has {int(p.levels)} levels and no "
        f"split: state {', '.join(fields)} (6E1 p.275: the buyer says which "
        "defenses it gives; HD's levels are the split's sum)")


def defence_terms(p, *, pd_ed: PdEdPoints) -> "DefenceTerms":
    """One purchase's terms (`_compute_stats_from_hero` composes them).

    ``pd_ed`` is where a PD or ED Power's levels are counted
    (`pd_ed_points`); it is read only for those two kinds."""
    pd_bonus = ed_bonus = rpd = red = md = powd = flashd = 0
    naked_resistant: dict[str, int] = {"PD": 0, "ED": 0, "MD": 0,
                                       "POWD": 0, "FLASHD": 0}

    def _terms() -> "DefenceTerms":
        return DefenceTerms(pd_bonus, ed_bonus, rpd, red, md, powd, flashd,
                             naked_resistant)

    xmlid = (getattr(p, "xmlid", None) or "").upper()
    levels = int(getattr(p, "levels", 0) or 0)
    if xmlid in _RESISTANT_PROTECTION_XMLIDS:
        split_pd, split_ed, split_md, split_powd = resistant_protection_split(p)
        rpd += split_pd
        red += split_ed
        md += split_md
        powd += split_powd
    elif xmlid in ("PD", "ED"):
        # RULING R25 (controller, 2026-12-04): the sheet owns PD/ED points.
        # A PD or ED Power the sheet totals adds no levels here (it is in
        # the characteristic already); this purchase adds only its
        # Resistant share. One the sheet leaves off (HD's AFFECTS_TOTAL
        # "No") is not counted at all. See `pd_ed_points`.
        if pd_ed is PdEdPoints.NOT_COUNTED:
            return _terms()
        if pd_ed is PdEdPoints.ADDED_HERE:
            if xmlid == "PD":
                pd_bonus += levels
            else:
                ed_bonus += levels
        # If this PD-power row carries a RESISTANT advantage, the
        # whole bonus is resistant.
        if _has_assigned_modifier(p, "RESISTANT"):
            naked_resistant[xmlid] += levels
    elif xmlid == "MENTALDEFENSE":
        md += levels
    elif xmlid == "POWERDEFENSE":
        powd += levels
    elif xmlid == "FLASHDEFENSE":
        flashd += levels
    elif xmlid == "NAKEDMODIFIER":
        # Defensive naked advantages: carry a RESISTANT or
        # HARDENED advantage targeting "for X PD/X ED/...".
        # `input`, the loaded power's field (kirby-cost GenericObject).
        # This read `input_value`, the api's COLUMN name, which no
        # loaded power has: every naked Resistant/Hardened advantage on
        # a real character parsed as nothing.
        input_str = getattr(p, "input", None)
        parsed = _parse_input_for_defenses(input_str)
        if not parsed:
            return _terms()
        if _has_assigned_modifier(p, "RESISTANT"):
            for k, amt in parsed.items():
                if k in naked_resistant:
                    naked_resistant[k] += amt
        # HARDENED on a NAKEDMODIFIER affects how Penetrating /
        # AP interact with the named defense — not surfaced on
        # HeroCombatStats yet (it's a per-DefenseItem flag in the
        # current resolver). Tracked TODO.
    return _terms()


def compose_defences(cv_pd: int, cv_ed: int, t: "DefenceTerms") -> tuple:
    """``(pd, ed, rpd, red, md, power_defense, flash_defense)`` from the
    characteristic PD/ED and the terms of everything bought.

    Compose. TWO DIFFERENT THINGS, and conflating them cost Power Lad
    69 active points of armor.

    `rpd` is defense BOUGHT as a Power -- Resistant Protection. 6E2 p.103
    (paraphrased): defenses bought as Powers, such as Resistant Protection or
    limited PD and ED, add to a character's natural PD and ED. Its worked
    example puts armor PD 3 on top of natural PD 4 for 7 in all; the armor
    is not capped at 4. So it ADDS, to the resistant column and to the
    total -- resistant defense stops Normal Damage too.

    `naked_resistant` is natural PD PROMOTED to resistant by the Resistant
    Advantage. That one IS capped, and by exactly this number: an example
    on the same page has a character whose PD is far larger than its
    resistant part. You cannot promote more PD than you own.

    The cap used to be applied to both, so a brick whose armor was a Power
    and whose characteristic PD was 2 read rPD 2.
    """
    natural_pd = cv_pd + t.pd_bonus
    natural_ed = cv_ed + t.ed_bonus
    return (
        natural_pd + t.rpd,
        natural_ed + t.red,
        t.rpd + min(t.naked_resistant["PD"], natural_pd),
        t.red + min(t.naked_resistant["ED"], natural_ed),
        t.md + t.naked_resistant["MD"],
        t.powd + t.naked_resistant["POWD"],
        t.flashd + t.naked_resistant["FLASHD"],
    )


class PdEdPoints(Enum):
    """Where a PD or ED Power's levels are counted (RULING R25, controller,
    2026-12-04: the sheet, kirby-cost's characteristic total, owns them)."""

    #: kirby-cost's characteristic total already holds them: a purchase in
    #: his powers HD adds to the total (its AFFECTS_TOTAL flag, read through
    #: `contribution_from_purchase`), or a framework slot his split holds
    #: (`contribution_from_held_slot`, which ignores the flag). 6E2 p.103:
    #: defenses bought as Powers add to his natural PD/ED, once.
    ON_SHEET = "on_sheet"
    #: Equipment, which kirby-cost's characteristic walk never reaches
    #: (`LoadedHero.characteristic_states` walks his powers only): counted
    #: here, as kirby-cost would count it.
    ADDED_HERE = "added_here"
    #: HD's AFFECTS_TOTAL "No": situational, left off the sheet by kirby-cost
    #: (`kirby_cost.model.activation._affects_the_characteristic`), and so
    #: off here.
    NOT_COUNTED = "not_counted"


def pd_ed_points(purchase, *, in_equipment: bool, held_slots: dict) -> PdEdPoints:
    """Where ``purchase``'s PD/ED levels are counted, from kirby-cost's own
    rules (no list of kinds of our own): ``held_slots`` is the split passed
    to the sheet (`HeroCombatant._held_slots`, ``{}`` as written)."""
    from kirby_cost.model.activation import contribution_from_purchase

    if not in_equipment and str(getattr(purchase, "id", "") or "") in held_slots:
        return PdEdPoints.ON_SHEET
    if contribution_from_purchase(purchase) is None:
        return PdEdPoints.NOT_COUNTED
    return PdEdPoints.ADDED_HERE if in_equipment else PdEdPoints.ON_SHEET


class DefencePurchase(NamedTuple):
    """One purchase of `defence_purchases`: what to read, and where its
    PD/ED levels are counted."""

    purchase: Any
    pd_ed: PdEdPoints


def defence_purchases(build, *, fit, held_slots: dict) -> list[DefencePurchase]:
    """Every purchase his defenses are read from, each once: ``build.powers``
    then ``build.equipment``, descending into each purchase's parts
    (framework slots, Lists, Compound Power parts; `parts.parts_of`).

    THE ONE WALK (RULING R24, controller, 2026-12-04). The stat block
    (`_compute_stats_from_hero`, through `defence_terms`) and the defense
    items (`HeroCombatant.defense_view`, marked `DefenseItem.on_sheet`) both
    read what this returns, so the purchases the sheet totals and the items
    `compute_defense` reads only for their Hardened share cannot disagree
    (6E1 p.275: each point of defense counted once). The stat block used to
    walk only the top level of ``powers`` (and the parts of equipment) while
    the items descended everywhere; after 0.43.0 marked the items on-sheet,
    Resistant Protection and Mental Defense bought inside a Compound Power
    counted zero times.

    ``fit(purchase)`` is the purchase to read (a framework slot at its
    split, `HeroCombatant._fitted`) or None when it is off (a slot holding
    nothing, a purchase not in play in his identity); an off purchase's
    parts are off with it. Each purchase is visited once by identity, so a
    slot a build lists both at the top level and inside its framework is
    read once. Each comes with where its PD/ED levels are counted
    (`pd_ed_points`; ``held_slots`` is the split the sheet is read at).
    """
    out: list[DefencePurchase] = []
    seen: set[int] = set()

    def walk(objects, *, in_equipment: bool) -> None:
        for obj in objects or ():
            if id(obj) in seen:
                continue
            seen.add(id(obj))
            read = fit(obj)
            if read is None:
                continue
            out.append(DefencePurchase(read, pd_ed_points(
                obj, in_equipment=in_equipment, held_slots=held_slots)))
            walk(parts_of(obj), in_equipment=in_equipment)

    walk(getattr(build, "powers", None), in_equipment=False)
    walk(getattr(build, "equipment", None), in_equipment=True)
    return out


def as_written(purchase):
    """`defence_purchases`' ``fit`` for the build as written: every purchase
    read as bought (no split, no identity), for a reader with no combatant
    state (`HeroCombatant._compute_stats_skeleton`, a snapshot's undrained
    block)."""
    return purchase


def _compute_stats_from_hero(
    hero: "LoadedHero",
    ctx: ActivationContext | None = None,
    adjustments: "list[Contribution] | None" = None,
    *,
    purchases: list,
    slots: dict,
) -> HeroCombatStats:
    """Read the temporal characteristic values + sum defense powers.

    ``hero.temporal_characteristic(xmlid, ctx)`` returns the effective
    value after all bumps + figured-from-primary derivations PLUS any
    contributions conditional on ``ctx`` (e.g. a purchase limited to the
    character's Hero identity, 6E1 p.386), so the primaries
    (STR/DEX/CON/INT/EGO/PRE) and combat values (OCV/DCV/OMCV/DMCV/SPD)
    plus PD/ED/REC/END/STUN/BODY come straight from there. ``ctx``
    defaults to ``ActivationContext()`` (Hero identity active) when the
    caller has no state yet (``_compute_stats_skeleton`` at from_build()
    time).

    Resistant defenses (rPD/rED), MD, POWD, FLASHD are bought via
    powers, not characteristics. ``purchases`` is what to total them from:
    `defence_purchases`, the one walk `defense_view` reads too (framework
    slots at their split, Compound parts, equipment).

    ``adjustments`` are extra ``Contribution`` records to weigh alongside the
    hero's own purchases — this is how ``combat_stats()`` hands Drains and
    Aids in. Each one is matched to its characteristic by xmlid, so a Drain
    on DEX is judged in the same list as the DEX bought only in the Hero
    identity, rather than subtracted from the answer afterwards.

    Real-time-correctness: this function is called fresh from
    ``combat_stats()`` on every read, so Drain/Aid effects and
    Armor-Piercing advantages (applied at attack-resolve time in
    ``resolution.defense.compute_defense``) compose on top of these
    values without staleness. Don't cache per-combatant.

    Int boundary: ``hero.temporal_characteristic()`` returns float (the
    cost engine computes in floats; canon HDC/build-doc imports yield
    whole-valued floats like ``OCV=4.0``). HeroCombatStats declares
    int fields and the whole resolution layer assumes integer stats
    (``pre // 5`` dice counts, ``{margin:+d}`` audit formats), so we
    coerce HERE, at the engine→combat seam, rather than sprinkling
    int() downstream. Truncation is also the rules-correct reading for
    the one legitimately fractional case (5E figured SPD, e.g. 2.7
    plays as SPD 2).
    """
    active_ctx = ctx if ctx is not None else ActivationContext()
    all_adjustments = list(adjustments or ())

    # One walk of the purchase tree for the whole stat block, rather than one
    # per characteristic. Nothing is cached: the walk happens on every read,
    # because Drains, Aids and identity flips must compose live — it is paid
    # once instead of ~18 times. Stubs (the replay snapshot hero, test heroes)
    # do not offer it and fall through to the per-xmlid path below.
    # ``slots`` is how his Multipowers are split, characteristic slot by
    # slot (`HeroCombatant._held_slots`; ``{}`` is the build as written), so
    # a +30 STR slot adds what it holds (6E1 p.402-404).
    read_states = getattr(hero, "characteristic_states", None)
    states = (read_states(_STAT_XMLIDS, slots=slots)
              if read_states is not None else None)

    def cv(xmlid: str) -> int:
        extra = [c for c in all_adjustments if c.xmlid == xmlid]
        return int(_characteristic_value(hero, xmlid, active_ctx, extra, states))

    terms = DefenceTerms.none()
    # A combatant whose Multipower has been split passes its slots at the
    # points the split gave (6E1 p.402-404). Worn gear is in the walk too:
    # until 2026-12-01 a bodysuit bought as Equipment gave its wearer rPD 0
    # (6E2 p.103: bought defenses add).
    for p in purchases:
        terms = terms + defence_terms(p.purchase, pd_ed=p.pd_ed)
    pd, ed, rpd, red, md, powd, flashd = compose_defences(
        cv("PD"), cv("ED"), terms)

    return HeroCombatStats(
        ocv=cv("OCV"),
        dcv=cv("DCV"),
        omcv=cv("OMCV"),
        dmcv=cv("DMCV"),
        spd=cv("SPD"),
        dex=cv("DEX"),
        ego=cv("EGO"),
        int_=cv("INT"),
        str_=cv("STR"),
        con=cv("CON"),
        pre=cv("PRE"),
        rec=cv("REC"),
        pd=pd,
        ed=ed,
        rpd=rpd,
        red=red,
        md=md,
        power_defense=powd,
        flash_defense=flashd,
        max_stun=cv("STUN"),
        max_body=cv("BODY"),
        max_end=cv("END"),
    )


#: The damage classes Damage Reduction and Damage Negation are bought
#: against (6E1 p.183-184; Main6E.hdt's DAMAGEREDUCTION examples and
#: DAMAGENEGATION adders): Physical, Energy, Mental.
_DAMAGE_CLASSES = ("physical", "energy", "mental")


def _damage_reduction_class(power, option_id: str) -> str:
    """Which class of attack a Damage Reduction stops.

    THE FIELD WAS WRONG. This read ``power.input_value`` --- the name of the
    api's relational COLUMN --- and a loaded power carries ``input``
    (kirby-cost ``GenericObject``). So every class came back empty, and
    `resolution/defense.py` applies an empty class to EVERY attack: Ravel's
    50% Physical and 50% Energy Damage Reduction also halved Mental Blasts.

    HD's three ``LVLnnMENTAL`` options are Mental Damage Reduction whatever
    the INPUT says (three corpus rows read "Energy" on a Mental option);
    otherwise INPUT names the class. Anything else RAISES naming the power:
    an unknown class applied to everything is the defect this replaces.
    """
    if "MENTAL" in option_id:
        return "mental"
    raw = (getattr(power, "input", None) or "").strip().lower()
    if raw in _DAMAGE_CLASSES:
        return raw
    raise ValueError(
        f"Damage Reduction {getattr(power, 'name', None) or getattr(power, 'id', '')!r} "
        f"names no damage class: INPUT is {getattr(power, 'input', None)!r} and "
        f"OPTIONID {option_id!r}; 6E1 p.183 buys it against Physical, Energy "
        "or Mental attacks")


def _defense_items_of(read: DefencePurchase) -> list[DefenseItem]:
    """The defense items one purchase of the walk gives: a defense Power's
    (`_power_to_defense_items`), or a PD/ED Power's Hardened share
    (`_hardened_pd_ed_item`). The one reading `defense_view` and the
    snapshot's `slot_defenses` share."""
    xmlid = (getattr(read.purchase, "xmlid", None) or "").upper()
    if xmlid in _DEFENSE_XMLIDS:
        return _power_to_defense_items(read.purchase, xmlid)
    if xmlid in ("PD", "ED"):
        item = _hardened_pd_ed_item(read)
        return [] if item is None else [item]
    return []


def _hardened_pd_ed_item(read: DefencePurchase) -> DefenseItem | None:
    """A Hardened PD or ED Power as an item, for its Hardened share (6E1
    p.147: a Hardened defense resists Armor Piercing, which otherwise acts
    against half the defense, 6E1 p.325). Its points are on the stat block
    (RULING R25: kirby-cost's total, or the walk for Equipment), so the item
    is `on_sheet` and adds none. None for a PD/ED Power that is not
    Hardened, or that nothing counts (`PdEdPoints.NOT_COUNTED`): the item
    exists only to say what the stat block cannot."""
    power = read.purchase
    hardened = _modifier_levels(power, "HARDENED")
    if not hardened or read.pd_ed is PdEdPoints.NOT_COUNTED:
        return None
    xmlid = (getattr(power, "xmlid", None) or "").upper()
    levels = int(getattr(power, "levels", 0) or 0)
    resistant = levels if _has_assigned_modifier(power, "RESISTANT") else 0
    name = (getattr(power, "name", None) or "").strip() or xmlid
    if xmlid == "PD":
        return DefenseItem(name=name, pd=levels, rpd=resistant,
                           hardened=hardened, is_resistant=bool(resistant),
                           on_sheet=True)
    return DefenseItem(name=name, ed=levels, red=resistant,
                       hardened=hardened, is_resistant=bool(resistant),
                       on_sheet=True)


def _power_to_defense_items(power, xmlid: str) -> list[DefenseItem]:
    """Every DefenseItem one power contributes --- one for most, and one
    per damage class for Damage Negation.

    Damage Negation's DCs are bought per class on the PHYSICAL / ENERGY /
    MENTAL Adders (Main6E.hdt; 5 CP per DC, 6E1 p.183), so "-2 DC Physical,
    -1 DC Energy" is one power and two defenses. This also read
    ``input_value`` (always empty, so every DN applied to every class) and
    took its DCs from the OPTIONID digits, which DN does not have.
    Nonresistant (6E1 p.183: "only functions against Normal Damage attacks
    and AVADs") is its Limitation, not the default.
    """
    if xmlid != "DAMAGENEGATION":
        item = _power_to_defense_item(power, xmlid)
        return [] if item is None else [item]
    name = (getattr(power, "name", None) or "").strip() or xmlid
    resistant = not _has_assigned_modifier(power, "NONRESISTANT")
    adders = (getattr(power, "assigned_adders", None)
              or getattr(power, "adders", None) or [])
    out: list[DefenseItem] = []
    for adder in adders:
        cls = (getattr(adder, "xmlid", "") or "").lower()
        if cls not in _DAMAGE_CLASSES:
            continue
        dcs = int(getattr(adder, "levels", 0) or 0)
        if dcs <= 0:
            continue
        out.append(DefenseItem(
            name=name, damage_negation=dcs, damage_class=cls,
            dr_resistant=resistant, on_sheet=False,
        ))
    return out


def _power_to_defense_item(power, xmlid: str) -> DefenseItem | None:
    """Convert a defense-type HD power to a DefenseItem record.

    Returns None if the power is not a defense type (caller iterates
    every power and filters via this).
    """
    if xmlid not in _DEFENSE_XMLIDS:
        return None

    name = (getattr(power, "name", None) or "").strip() or xmlid
    levels = int(getattr(power, "levels", 0) or 0)
    hardened = _modifier_levels(power, "HARDENED")
    impenetrable = _modifier_levels(power, "IMPENETRABLE")

    # The defense Powers below are on his stat block already
    # (`defence_terms` -> `compose_defences`), so each item says so
    # (`on_sheet`): `compute_defense` reads it for its Hardened share and
    # never adds its points a second time (6E1 p.275).
    if xmlid in _RESISTANT_PROTECTION_XMLIDS:
        rpd, red, md, powd = resistant_protection_split(power)
        return DefenseItem(
            name=name, pd=rpd, ed=red, rpd=rpd, red=red, md=md,
            power_defense=powd,
            hardened=hardened, impenetrable=impenetrable,
            is_resistant=True, on_sheet=True,
        )
    if xmlid == "DAMAGEREDUCTION":
        # HD encodes the % tier in OPTIONID ("LVL25"/"LVL50"/"LVL75"
        # optionally suffixed "RESISTANT") and the damage class in
        # INPUT ("Physical"/"Energy"/"Mental"). 6E1 p183.
        opt = (getattr(power, "option_id", "") or "").upper()
        pct = 0
        if "LVL75" in opt: pct = 75
        elif "LVL50" in opt: pct = 50
        elif "LVL25" in opt: pct = 25
        resistant = "RESISTANT" in opt
        cls = _damage_reduction_class(power, opt)
        return DefenseItem(
            name=name,
            damage_reduction_pct=pct,
            damage_class=cls,
            dr_resistant=resistant,
            is_resistant=resistant, on_sheet=False,
        )
    if xmlid == "DAMAGENEGATION":
        # One power, up to three classes: HD buys the DCs per class as the
        # PHYSICAL / ENERGY / MENTAL Adders (Main6E.hdt), so it is not one
        # item -- see `_power_to_defense_items`.
        raise ValueError(
            "Damage Negation is one DefenseItem per damage class; read it "
            "through _power_to_defense_items")
    if xmlid == "MENTALDEFENSE":
        return DefenseItem(name=name, md=levels, hardened=hardened,
                           on_sheet=True)
    if xmlid == "POWERDEFENSE":
        return DefenseItem(name=name, power_defense=levels, hardened=hardened,
                           on_sheet=True)
    if xmlid == "FLASHDEFENSE":
        return DefenseItem(name=name, flash_defense=levels, hardened=hardened,
                           on_sheet=True)
    if xmlid == "KBRESISTANCE":
        # Not on the stat block (`HeroCombatant.knockback_resistance` is 0).
        return DefenseItem(name=name, knockback_resistance=levels,
                           on_sheet=False)
    return None


# Damage-dice computation: HERO 6E charges per d6 of damage by power.
# Energy Blast / Blast: 5 pts/d6.
# Killing Attacks: 15 pts/d6 for the first die, with half-die granularity.
# Mental Blast / Ego Attack: 10 pts/d6.
# RKA-class falls under killing.
_PTS_PER_DIE_NORMAL = 5
_PTS_PER_DIE_KILLING = 15
_PTS_PER_DIE_MENTAL = 10


def _damage_type_for_power(power, xmlid: str) -> str:
    """AttackPower.damage_type ('normal'|'killing'|'mental'), FROM THE POWER.

    Main6E states both facts on the power itself -- `KILLING="Yes"` and
    `DEFENSE="MENTAL"` -- and kirby-cost now carries them, so the xmlid lists
    this used to keep are gone. They were a second copy of the template.

    The xmlid is still taken for the fallback, but ONLY for an object that
    carries no such attribute at all -- a stub in this package's own tests.
    ABSENT and FALSE are different answers and the fallback must not confuse
    them: a campaign whose .hdt sets `KILLING="No"` on the killing attacks is
    SAYING no, and an xmlid list that overrode that would put the house rule
    back. That is the whole point of the facts coming from the template.
    """
    killing = getattr(power, "killing", None)
    defense = getattr(power, "defense", None)
    if killing is not None or defense is not None:
        if killing:
            return "killing"
        if (defense or "").upper() == "MENTAL":
            return "mental"
        return "normal"
    # Stub-shaped objects with no template behind them.
    if xmlid in {"RKA", "HKA", "KILLINGATTACK", "KILLINGATTACKRANGED",
                 "KILLINGATTACKHTH"}:
        return "killing"
    if xmlid in {"EGOATTACK", "MENTALBLAST"}:
        return "mental"
    return "normal"


def _defense_type_for_power(power, xmlid: str) -> str:
    """AttackPower.defense_type ('pd'|'ed'|'mental').

    MENTAL comes from the power: Main6E states `DEFENSE="MENTAL"` and
    kirby-cost now carries it.

    THE PD/ED SPLIT IS THE BUILD'S INPUT. Main6E says `DEFENSE="NORMAL"` for
    an HKA and an Energy Blast alike; the choice is saved per purchase in
    INPUT ("PD" or "ED"). This docstring once said the build "does not
    record" it, and the guess below ran for every attack: all 117 of the
    corral's Ranged Killing Attacks saved against PD were resolved against
    ED (tests/test_the_build_says_which_defence.py, 2026-11-30).

    The guess remains ONLY for a build that does not say, and stays labelled
    as one.
    """
    if (getattr(power, "defense", "") or "").upper() == "MENTAL":
        return "mental"
    stated = (getattr(power, "input", "") or "").strip().upper()
    if stated in ("PD", "ED"):
        return stated.lower()
    if xmlid in {"EGOATTACK", "MENTALBLAST"}:      # stub fallback
        return "mental"
    if xmlid in {"HKA", "KILLINGATTACKHTH", "STR", "HANDTOHANDATTACK",
                 "HANDTOHAND"}:
        return "pd"
    return "ed"


def _compute_damage_dice(power, xmlid: str) -> tuple[int, bool, bool]:
    """Return (full_dice, half_die, plus_one, minus_one) from HD's level fields.

    HD stores ``levels`` as the buy count and ``level_value`` as the
    dice-per-level increment, so dice = ``levels * level_value`` for every
    damage type. The cost engine is the authority on both, and its numbers
    are oracle-verified — trust them rather than hard-coding a rule per
    damage type.

    This previously special-cased killing attacks on the belief that they
    carried ``level_cost=5, level_value=⅓`` and advanced ½d6 per level, so it
    read ``levels`` as half-die STEPS (3 levels -> 3 // 2 = 1d6+½). That is
    not what the engine stores. Measured across the whole corpus, all 1,037
    killing attacks (575 HKA + 462 RKA) carry ``level_cost=15.0,
    level_value=1.0`` with ``base_cost=0`` — matching 6E1 p241, 15 Character
    Points for each 1d6 of killing attack. The old formula therefore rendered
    EVERY killing attack at roughly half its real damage: Dravik's 3d6
    "sniper rifle" came through as 1d6+½, which cannot scratch a
    DEF 6 wall. The ``base_cost >= 15`` branch never fired either — base_cost
    is 0 on all of them.
    """
    levels = int(getattr(power, "levels", 0) or 0)
    level_value = float(getattr(power, "level_value", 1.0) or 1.0)

    # A fractional product is a genuine half-die (HD writes 1d6+½ that way);
    # this keeps working if a template ever does use a fractional increment.
    raw = levels * level_value
    full = int(raw)
    half = (raw - full) >= 0.5

    # DAMAGE ADDERS, which this read for the first time on 2026-09-07.
    #
    # HD buys the fractional part of an attack as an ADDER rather than as a
    # level: a 1d6+1 pistol is one level plus PLUSONEPIP, and a ½d6 knife is
    # ZERO levels plus PLUSONEHALFDIE. Reading only `levels * level_value`
    # therefore under-counted every such attack, and rounded the ones bought
    # entirely out of adders down to nothing.
    #
    # Measured over a random 120-character sample of the corpus: 50 attack
    # powers carry one of these adders. A Black Mamba's Bite and a hunting
    # dog's Bite both came through as 0d6 -- attacks that cannot hurt
    # anything -- and a .41 Handgun as 1d6 instead of 1½d6.
    #
    # MINUSONEPIP was left out here on 2026-09-07 and put back the same
    # day, because both halves of the reasoning were wrong.
    #
    # Its ALIAS in the file is "+1d6 -1": it is the 2d6-1 rung of the
    # ladder, so it ADDS a die and takes back a pip. Reading the NAME as
    # "one pip below the levels" makes it look like a rounding detail
    # worth skipping; it is most of a die.
    #
    # And the "once in the whole corpus" count was taken over CHARACTERS.
    # Weapons are equipment, and among them the adder is ordinary: the
    # Colt Peacemaker is RKA LEVELS=1 + MINUSONEPIP. Five of the nine men
    # at the O.K. Corral carried one, and their side lost every fight
    # without landing a shot.
    adders = {
        (getattr(a, "xmlid", "") or "").upper()
        for a in (getattr(power, "assigned_adders", None)
                  or getattr(power, "adders", None) or [])
    }
    if "PLUSONEHALFDIE" in adders:
        # Two halves make a die, so a power that already rounded to a half
        # from its levels goes up a full die rather than carrying two.
        if half:
            full += 1
            half = False
        else:
            half = True
    # "+1d6 -1": up a die, back a pip. Applied after the half-die rung so
    # a power carrying both still lands somewhere sane.
    minus_one = "MINUSONEPIP" in adders
    if minus_one:
        full += 1

    plus_one = "PLUSONEPIP" in adders
    return full, half, plus_one, minus_one


def _find_power(hero: "LoadedHero", power_xmlid: str, *,
                slot_xmlid: Optional[str] = None):
    """Locate a power by xmlid on hero.powers, walking sub_powers.

    Search order:
      1. If ``slot_xmlid`` is given, find the framework (parent) by
         ``power_xmlid`` and return its slot whose xmlid matches.
      2. Otherwise, breadth-first walk of ``hero.powers`` and every
         power's ``sub_powers``, returning the first xmlid match.
         This means a top-level Energy Blast wins over a Multipower
         slot Energy Blast — top-level is examined first.

    Returns the purchase AS BOUGHT: it knows nothing of a split. A caller
    that fights with it prices it at the split itself
    (`HeroCombatant.at_split`, `_power_at_split`; 6E1 p.402-404).
    """
    target = power_xmlid.upper()

    if slot_xmlid is not None:
        slot_target = slot_xmlid.upper()
        for p in hero.powers:
            x = (getattr(p, "xmlid", None) or "").upper()
            if x == target:
                for sub in parts_of(p):
                    sx = (getattr(sub, "xmlid", None) or "").upper()
                    if sx == slot_target:
                        return sub
        return None

    # BFS — top-level first, then one level of sub_powers.
    queue = list(hero.powers)
    seen: set[int] = set()
    while queue:
        p = queue.pop(0)
        if id(p) in seen:
            continue
        seen.add(id(p))
        x = (getattr(p, "xmlid", None) or "").upper()
        if x == target:
            return p
        queue.extend(parts_of(p))
    return None


_STR_USING_XMLIDS = frozenset({
    "HKA", "STR", "KILLINGATTACKHTH", "HANDTOHANDATTACK", "HA",
})

_HAND_TO_HAND_XMLIDS = frozenset({"HANDTOHANDATTACK", "HA"})


class MeleeViewNeedsTheBuild(Exception):
    """A melee attack view was asked for without his build: its Reach is his
    own (6E2 p.54) plus its weapon's (6E2 p.201), and neither can be read
    without it. RULING R22 (controller, 2026-12-04). Not a ValueError, so
    `_try_attack`'s "not an attack that builds" net cannot swallow it."""


def _slot_identity(power) -> dict[str, str]:
    """The framework slot ``power`` IS: ``slot_id``, ``framework_xmlid``,
    ``framework_id``, ``framework_name``, all "" for a power that is no
    slot (its ``parent`` is no framework). The one reading, for an attack
    built from the slot and for the parts of a Compound Power slot, whose
    own parent is the compound (`_with_enclosing_slot`)."""
    from kirby_cost.io.framework_access import framework_kind

    parent = getattr(power, "parent", None)
    # `framework_kind` answers None for a parent that is no framework (its
    # tests are isinstance, and raise nothing): that is the one "not a slot"
    # case. Anything it raises is a cost-engine fault and is not read as
    # "no slot", which would take the slot's rules off the power (re-review
    # N3).
    fw_kind = framework_kind(parent) if parent is not None else None
    if not fw_kind:
        return {"slot_id": "", "framework_xmlid": "", "framework_id": "",
                "framework_name": ""}
    return {"slot_id": _slot_id_of(power),
            "framework_xmlid": getattr(parent, "xmlid", "") or "",
            "framework_id": str(getattr(parent, "id", "") or ""),
            "framework_name": getattr(parent, "name", "") or ""}


def _with_enclosing_slot(attack: AttackPower, slot: dict[str, str] | None
                         ) -> AttackPower:
    """A Compound Power part's attack, placed in the slot the compound
    fills (6E1 p.119, p.402-404): its own parent is the compound, so it
    read as no slot and no slot rule (the split, Lockout, the slot's END)
    saw it. Fix round 1, M8. An attack already in a slot, or outside any,
    is returned as it is."""
    if slot is None or not slot["slot_id"] or attack.slot_id:
        return attack
    return replace(attack, **slot)


class RangeNotStated(LookupError):
    """An attack power with no ``range_value``: its maximum Range (6E1
    p.129, p.344) is the cost engine's to state. Not a ValueError, so
    `_try_attack`'s "not an attack" test cannot swallow it."""


def _build_attack_power(power, *, str_for_augmentation: int, hero) -> AttackPower:
    """The attack ``power`` makes in his hands: `_weapon_alone`, with his
    Weaponmaster's Damage Classes on last, after his STR, and any Deadly Blow
    that covers it noted (6E1 p.113, p.116)."""
    from kirby_combat.talents.dc_talents import with_dc_talents

    return with_dc_talents(
        _weapon_alone(power, str_for_augmentation=str_for_augmentation, hero=hero),
        power, hero)


def _weapon_alone(
    power,
    *,
    str_for_augmentation: int,
    hero,
) -> AttackPower:
    """Project a HD power into the flat AttackPower record.

    ``str_for_augmentation`` is the wielder's effective STR. When the
    attack's xmlid is a STR-using type (HKA, HANDTOHANDATTACK, HA),
    STR adds to the base dice, at what a Damage Class is worth to its
    Advantages (6E2 p.99-101; kirby-cost's `add_strength`, and
    `hand_to_hand_dice` for an HA). REQUIRED, keyword (it defaulted to 0,
    so a caller that forgot it got a STR attack with none of his STR); pass
    0 only to inspect the bare power on purpose.

    ``hero`` (REQUIRED, keyword): the build he fights from. A melee
    attack's ``reach_m`` is his Reach (1m base + Stretching, 6E2 p.54) plus
    the weapon's own, and ``weapon_reach_m`` the weapon's own alone
    (`weapon_reach_m`, 6E2 p.201, 6E1 p.284); a ranged attack carries 0.0
    for both. RULING R22 (controller, 2026-12-04): ``hero=None`` is accepted
    only for a ranged attack, which needs no Reach; a melee one raises
    `MeleeViewNeedsTheBuild` rather than carrying a silent 0.0 Reach.
    """
    from kirby_cost.io.framework_access import framework_kind, avad_alternate_defense
    _fw_access = True

    xmlid = (getattr(power, "xmlid", None) or "").upper()
    name = (getattr(power, "name", None) or "").strip() or xmlid

    # Framework slot identity — slots are top-level powers whose .parent is a framework.
    identity = _slot_identity(power)
    slot_id = identity["slot_id"]
    framework_xmlid = identity["framework_xmlid"]
    framework_id = identity["framework_id"]
    framework_name = identity["framework_name"]

    # AVAD / NND detection — uses the Task-1 accessor which reads assigned_modifiers[].input.
    if _fw_access:
        try:
            avad_def = avad_alternate_defense(power)
        except Exception:
            avad_def = ""
    else:
        avad_def = ""
    # AVAD/NND does STUN only (6E1 p326) unless it bought the Does BODY (+1) Advantage.
    avad_does_body = _has_modifier(power, "DOESBODY")

    full_dice, half_die, plus_one, minus_one = _compute_damage_dice(power, xmlid)
    damage_type = _damage_type_for_power(power, xmlid)
    defense_type = _defense_type_for_power(power, xmlid)

    # 6E1 p.242, No STR Bonus (-1/2): his STR adds nothing to it.
    uses_str = xmlid in _STR_USING_XMLIDS and not _has_modifier(power, "NOSTRBONUS")
    # What one Damage Class is worth to it (6E2 p.97-101).
    from kirby_cost.engine.damage import (
        BOOK_DAMAGE_ADVANTAGES, Dice, damage_class_column,
    )

    from kirby_combat.damage_classes import wielded
    from kirby_combat.models import OnTop
    dc_advantage = damage_class_column(power, BOOK_DAMAGE_ADVANTAGES)
    dc_row = None
    # The pre-STR dice, kept whenever STR is added: a money weapon's STR
    # Minimum (6E2 p.199) adds only the STR above it, which
    # `money_gear.str_minimum_deltas` works out from these. None when no STR
    # is added (`AttackPower.unaugmented`).
    unaugmented = on_top = None
    # An HA goes on top of all his STR damage (6E1 p.231), unless it is a
    # weapon with a STR Minimum, which his STR can only double (6E2 p.199).
    on_his_str = (uses_str and xmlid in _HAND_TO_HAND_XMLIDS
                  and not _has_modifier(power, "STRMINIMUM"))
    if uses_str and (on_his_str or str_for_augmentation > 0):
        unaugmented = Dice(full=full_dice, half=half_die, plus_one=plus_one,
                           minus_one=minus_one)
        on_top = OnTop(strength=str_for_augmentation, doubles_at_most=not on_his_str,
                       str_minimum=_has_modifier(power, "STRMINIMUM"), damage_classes=0)
        # As his sheet has it: his STR no more than doubles a weapon (6E2
        # p.99). The fight's ruling is read in `HeroCombatant.attacks`.
        from kirby_cost.engine.damage import Doubling
        (full_dice, half_die, plus_one, minus_one), dc_row = wielded(
            unaugmented, damage_type, on_top, advantage=dc_advantage,
            doubling=Doubling.STRENGTH)

    # Modifiers
    armor_piercing = _modifier_levels(power, "ARMORPIERCING")
    penetrating = _modifier_levels(power, "PENETRATING")
    # END CALC NO LONGER TBD. This line carried `# noqa: F841 (END calc
    # TBD)` for a long time: the modifier was parsed and thrown away, and
    # nothing in the engine ever charged END for an attack. See
    # `kirby_combat.endurance`.
    reduced_end = _has_modifier(power, "REDUCEDEND")
    # 6E1 p.344. HD writes the +1/2 Advantage as NORANGEMODIFIER. Nothing
    # downstream can honour a modifier the view never carries, and every
    # ranged attack was paying full range penalties regardless.
    no_range_modifier = _has_modifier(power, "NORANGEMODIFIER")
    # Equipment Guide p.68: a bullet cannot be Spread. Parsed here
    # beside the modifiers this function already reads, because a
    # limitation the build declares and the view drops is unenforceable
    # everywhere downstream.
    beam = _has_modifier(power, "BEAM")
    # 6E1 p.145, No Knockback (-1/4). HD writes it NOKB; until this line a
    # power bought with it knocked people about like any other.
    no_knockback = _has_modifier(power, "NOKB")
    # 6E1 p.334 and p.333. Read here beside NOKB for the same reason.
    double_knockback = _has_modifier(power, "DOUBLEKB")
    does_knockback_adv = _has_modifier(power, "DOESKB")
    # 6E1 p.386. Parsed beside BEAM for the same reason: the limitation
    # reaches the menu only if the view carries it (`kirby_combat.lockout`).
    lockout = _has_modifier(power, "LOCKOUT")
    # 6E1 p.388, Reduced Penetration (-1/4): the BODY is applied in two
    # packets (`resolution/reduced_penetration.py`). Read here beside the
    # other limitations, because a limitation the view drops is a discount
    # the character keeps for nothing.
    reduced_penetration = _has_modifier(power, "REDUCEDPENETRATION")
    # 6E1 p.388, Reduced By Range (-1/4): the attack loses DCs past 8m
    # (`resolution/reduced_by_range.py`). Read beside its sibling for the
    # same reason: a limitation the view drops is a discount for nothing.
    reduced_by_range = _has_modifier(power, "REDUCEDBYRANGE")
    # 6E1 p.392. The commonest Limitation in any bestiary, and this view
    # carried no field for it -- so every character who had taken points
    # off a power for an Activation Roll fired it at will and kept the
    # discount.
    activation_roll = _activation_roll(power)
    # THE MODIFIERS THAT CHANGE AN ATTACK'S SHAPE. Detected by the deleted
    # kirby-api driver and read by nothing in the engine since it went
    # (kirby-api 70ad60f); see `kirby_combat.power_modifiers`.
    from kirby_combat.power_modifiers import (
        CustomLimitation, area_spec_of, autofire_of, concentration_of,
        custom_limitations_of, damage_over_time_of, increased_end_of,
        is_constant, side_effects_of,
    )

    area = area_spec_of(power)
    constant = is_constant(power)
    damage_over_time = damage_over_time_of(power)
    side_effects = side_effects_of(power)
    increased_end = increased_end_of(power)
    autofire = autofire_of(power)
    concentration = concentration_of(power)
    persistent = _has_modifier(power, "PERSISTENT")
    uncontrolled = _has_modifier(power, "UNCONTROLLED")
    self_only = CustomLimitation.SELF_ONLY in custom_limitations_of(power)
    from kirby_combat.charges import charge_pool

    # Its own Charges, or its framework reserve's (6E1 p.407): one supply.
    pool = charge_pool(power)
    charges = pool[1] if pool is not None else None
    charge_pool_id = pool[0] if pool is not None else None
    try:
        active_points = int(float(getattr(power, "active_cost", 0) or 0))
    except (TypeError, ValueError):
        active_points = 0

    # Range. 6E1 p.129: Standard Range is 10m x the Character Points of the
    # BASE power (Adders and Advantages not counted); No Range is HTH
    # range. 6E1 p.344: a Line Of Sight power has no Range in metres and no
    # Range Modifier but needs line of sight. The cost engine derives it
    # (kirby-cost `range_value`, HD's getRangeValue: -1 is Line Of Sight,
    # 0 no range). This read Active Points as metres (a tenth of the book,
    # and growing with Advantages), falling back to ``levels`` and 0.0.
    # A Hand-To-Hand kind (HKA, HA, ...) is No Range unless it is bought
    # Ranged or Line Of Sight (6E1 p.130, p.344): kirby-cost's
    # `range_value` already says which (0 for the plain power). RULING F7
    # (controller, 2026-12-05). "STR" is his bare Strike, no power at all.
    if xmlid == "STR":
        range_value = 0
    else:
        # Read it, and tell "states no range_value" from a fault INSIDE the
        # cost engine's property by the AttributeError's own `name`:
        # `hasattr` swallowed the second as the first. (A held weapon is a
        # proxy forwarding through __getattr__, so the class cannot be asked
        # instead.)
        try:
            raw = power.range_value
        except AttributeError as missing:
            if missing.name != "range_value":
                raise
            raise RangeNotStated(
                f"{getattr(power, 'name', '?')!r} ({xmlid}, id "
                f"{getattr(power, 'id', '?')}) states no range_value: pass "
                "the cost engine's (kirby-cost GenericObject.range_value, "
                "metres, -1 for Line Of Sight)") from missing
        range_value = int(raw)
    # NO RANGE (-1/2, HD's NORANGE; NORANGEMODIFIER is the +1/2 Advantage,
    # a different thing). kirby-cost already gives it 0; kept explicit.
    if _has_modifier(power, "NORANGE"):
        range_value = 0
    line_of_sight = range_value == -1
    range_m = float(range_value) if range_value > 0 else 0.0
    is_ranged = range_m > 0 or line_of_sight
    if line_of_sight:
        no_range_modifier = True
    # A melee attack reaches as far as he does (6E2 p.54) plus its own
    # weapon's Reach (6E2 p.201, bought as Stretching on the weapon, 6E1
    # p.284; `weapon_reach_m`).
    if not is_ranged and hero is None:
        raise MeleeViewNeedsTheBuild(
            f"{name!r} is a melee attack: its Reach is his own (6E2 p.54) plus "
            "its weapon's (6E2 p.201), so _build_attack_power needs hero=<the "
            "build he fights from>.")
    weapon_reach_val = 0.0 if is_ranged else weapon_reach_m(power)
    reach_m_val = 0.0 if is_ranged else _base_reach_m(hero) + weapon_reach_val

    return AttackPower(
        # Identity, so consumers can find this power again without guessing
        # from xmlid + name. See AttackPower.source_id.
        source_id=getattr(power, "id", None),
        unaugmented=unaugmented,
        on_top=on_top,
        dc_advantage=dc_advantage,
        dc_row=dc_row,
        xmlid=xmlid,
        name=name,
        damage_dice=full_dice,
        half_die=half_die,
        plus_one=plus_one,
        minus_one=minus_one,
        damage_type=damage_type,
        defense_type=defense_type,
        range_m=range_m,
        uses_str=uses_str,
        str_min=0,
        armor_piercing=armor_piercing,
        penetrating=penetrating,
        increased_stun_mult=(_modifier_levels(power, "INCREASEDSTUNMULTIPLIER")
                             - _modifier_levels(power, "DECREASEDSTUNMULTIPLIER")),
        is_ranged=is_ranged,
        reach_m=reach_m_val,
        weapon_reach_m=weapon_reach_val,
        avad=bool(avad_def),
        avad_defense=(avad_def or ""),
        avad_does_body=avad_does_body,
        charges=charges,
        charge_pool=charge_pool_id,
        reduced_end=reduced_end,
        # The sheet's own END column (6E1 p.130, p.345, p.374). The engine
        # recomputed it from Active Points and knew Reduced Endurance only
        # as "on": every ½ END power cost nothing.
        end_per_use=int(getattr(power, "end_usage", 0) or 0),
        uses_end_reserve=bool(getattr(power, "use_end_reserve", False)),
        activation_roll=activation_roll,
        no_range_modifier=no_range_modifier,
        beam=beam,
        no_knockback=no_knockback,
        double_knockback=double_knockback,
        does_knockback=does_knockback_adv,
        area=area,
        constant=constant,
        damage_over_time=damage_over_time,
        side_effects=side_effects,
        increased_end=increased_end,
        autofire=autofire,
        persistent=persistent,
        uncontrolled=uncontrolled,
        self_only=self_only,
        concentration=concentration,
        lockout=lockout,
        active_points=active_points,
        framework_xmlid=framework_xmlid,
        framework_id=framework_id,
        framework_name=framework_name,
        slot_id=slot_id,
        reduced_penetration=reduced_penetration,
        reduced_by_range=reduced_by_range, line_of_sight=line_of_sight,
    )
