"""HERO System 6E combat data models."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from kirby_cost.engine.damage import Dice, Doubling

    from kirby_combat.hero_view import SlotStep
    from kirby_combat.resolution.surprise import Surprise
from typing import Any

from kirby_combat.side import Side
from kirby_combat.participant import CombatParticipant, Stunnable


@dataclass
class DiceValues:
    """Raw dice roll results for a single attack."""

    to_hit: list[int] = field(default_factory=list)
    damage: list[int] = field(default_factory=list)
    hit_location: list[int] = field(default_factory=list)
    stun_multiplier: list[int] = field(default_factory=list)
    knockback: list[int] = field(default_factory=list)
    #: One 3d6 TOTAL per rolled money defense he had on, in source-id order
    #: (6E1 p.392: Requires A Roll is made against every attack; MONEY
    #: fights with Hit Locations off, `armor_coverage.armor_on_hit`). Empty
    #: when none was rolled, as `knockback` is when none was owed.
    armor: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class OnTop:
    """What a man adds to an attack's own dice."""

    #: The STR it was struck with; 0 for an attack STR adds nothing to.
    strength: int
    #: His STR may no more than double its dice (6E2 p.99, p.199). False for
    #: a Hand-To-Hand Attack, which adds to his STR damage (6E1 p.231).
    doubles_at_most: bool
    #: The weapon has a STR Minimum: his STR may no more than double it
    #: whatever the GM rules on doubling (6E2 p.199).
    str_minimum: bool
    #: Damage Classes put on after his STR: a Weaponmaster's (6E1 p.116).
    damage_classes: int


@dataclass(frozen=True)
class DeadlyBlow:
    """A Deadly Blow (6E1 p.113) that covers the attack carrying it. Whom it
    applies to is the table's statement (`talents.dc_talents`)."""

    talent_id: str
    #: The Talent as the sheet names it.
    name: str
    #: The player's own words for when it applies; "" when never defined.
    against: str
    dcs: int


@dataclass
class AttackPower:
    """A power or weapon used to attack."""

    xmlid: str
    name: str
    damage_dice: int
    half_die: bool
    plus_one: bool
    damage_type: str              # "normal" | "killing"
    defense_type: str             # "pd" | "ed" | "md" | "mental" | "power" | "flash"
    #: "mental" and "md" name the same defence (6E2's Mental Combat);
    #: `hero_view` produces "mental", older callers say "md". Anything
    #: else raises in `resolution/defense.py` rather than quietly
    #: applying no defence at all.
    range_m: float
    uses_str: bool
    str_min: int
    armor_piercing: int           # levels of armor piercing
    penetrating: int              # levels of penetrating
    #: Levels of Increased STUN Multiplier, less those of Decreased (6E1
    #: p.242): added to the multiplier rolled, or to a Hit Location's STUNx.
    increased_stun_mult: int
    #: The 2d6-1 rung of the damage ladder. HD's MINUSONEPIP adder reads
    #: "+1d6 -1": ``damage_dice`` already carries the added die, and this
    #: takes the pip back. Defaulted so every existing construction site
    #: keeps working -- an attack that does not say otherwise loses no pip.
    minus_one: bool = False
    #: Uses remaining on the build's CHARGES modifier, or None when the
    #: power is not limited that way. NONE IS NOT ZERO --- "unlimited" and
    #: "has a clip" must never be the same answer. A charged power costs
    #: no END (6E1 p.130); see `kirby_combat.endurance`.
    charges: int | None = None
    #: Whose Charges those are: this power's id, or its framework reserve's
    #: when the reserve carries them and every slot shares one supply (6E1
    #: p.407). `charges.spent_charges` counts uses by this key. None for an
    #: attack stated by hand, which counts by its own `source_id`.
    charge_pool: str | None = None
    #: Reduced Endurance (0 END). `hero_view` has parsed this modifier for
    #: a long time and discarded it, with the comment "(END calc TBD)".
    #: Read only for an attack stated by hand: a built one carries
    #: `end_per_use`, which already has it.
    reduced_end: bool = False
    #: END for one use, as the character's sheet states it: the cost
    #: engine's `end_usage`, Hero Designer's END column (½ and 0 END,
    #: Increased Endurance Cost, Charges, Costs Endurance and a framework's
    #: own modifiers already in it). Set by `hero_view` for every attack
    #: built from a character; None for an attack stated by hand (a
    #: synthetic fighter, a martial maneuver), which prices from its stated
    #: `active_points` instead. See `kirby_combat.endurance.end_cost`.
    end_per_use: int | None = None
    #: Draws its END from an Endurance Reserve, not from the character (6E1
    #: p.205: a man with an Endurance Reserve decides which powers are fed from
    #: it). HD's USE_END_RESERVE, read off the build. See
    #: `kirby_combat.endurance.pay_end`.
    uses_end_reserve: bool = False
    #: 6E1 p.392's Activation Roll: the 3d6 number this power must make to
    #: go off at all, or None when it was not bought with one. HD's options
    #: ARE the numbers -- 8-, 9-, ... 15- -- so the field carries the target
    #: itself rather than a level.
    #:
    #: NONE IS NOT ZERO, and the distinction is the whole field. "Never
    #: fails" and "fails on anything above zero" must never be the same
    #: answer; a default of 0 would make every attack in the engine
    #: impossible to activate. It is the same reading `charges` already
    #: takes of "unlimited" versus "has a clip".
    activation_roll: int | None = None
    #: No Range Modifier (+1/2). 6E1 p.344: a power bought with it
    #: takes no Range Modifier on its Attack Rolls, so it hits
    #: as well at maximum range as at point blank. NOT a reduction -- the
    #: penalty does not apply at all.
    no_range_modifier: bool = False
    #: Beam. The HERO System Equipment Guide p.68 lists the limitations
    #: every firearm is built with and says it plainly: a bullet cannot be Spread.
    #: Spreading widens an attack (6E2 p.49) and a bullet does not widen.
    #:
    #: The corral arsenal has carried `BEAM` on every pistol since it was
    #: imported, and nothing read it -- so `spread` was offered 95 times
    #: across the western benchmarks for weapons that cannot do it.
    #: Defaults False so a power that does not declare the limitation
    #: does not acquire one.
    beam: bool = False
    #: No Knockback (-1/4), HD's NOKB. 6E1 p.145: an Attack Power with this
    #: Limitation does no Knockback, however much BODY is rolled. Also set on the
    #: engine's own synthetic powers for things that are not blows -- a fall, a
    #: Throw's landing -- so the impact itself never knocks anybody further.
    #: Defaults False, the same reading as `beam`: a power that does not declare
    #: it does Knockback.
    no_knockback: bool = False
    #: Double Knockback (+1/2), HD's DOUBLEKB. 6E1 p.334: the BODY counts double
    #: for Knockback, before the Knockback Roll. Bought once: Double Knockback may
    #: be bought only once on a power (the multiple purchases after it
    #: are a GM's Stop Sign option, and no corpus power has two).
    double_knockback: bool = False
    #: Does Knockback (+1/4), HD's DOESKB. 6E1 p.333: a power that would do
    #: none counts the Normal Damage BODY of the effect dice and rolls
    #: Knockback as usual. Read by the physical attack door only (an AVAD,
    #: a no-BODY attack). NOT BUILT for Mental Blast: `mental_blast` moves
    #: nobody, so the flag is carried there and has no effect yet.
    does_knockback: bool = False
    #: Lockout (6E1 p.386): this Limitation stops him using some or all of his
    #: other powers while it is in use, most often a Framework slot that bars the
    #: other slots. Carried on the view, like `beam`, so a rebuilt combatant
    #: (whose snapshot keeps its attacks but has no build to read modifiers off)
    #: still knows. What it blocks is `kirby_combat.lockout`'s business.
    #: Defaults False so a power that does not declare the limitation does
    #: not acquire one.
    lockout: bool = False
    #: The cost engine's Active Points for this power. 6E1 p.130 prices END
    #: at 1 per 10 Active Points, and this is the only place that figure
    #: was available -- `SlotView` carried one and a bare AttackPower did
    #: not, so the END calculation had been reading the DICE count instead,
    #: which is roughly double.
    active_points: int = 0
    #: Whether this is a Ranged attack (6E2 p.34) rather than Hand-To-Hand
    #: (6E2 p.54): True when it has a range (range_m > 0). REQUIRED, with no
    #: default: every attack states it, as it states `reduced_penetration`.
    is_ranged: bool = field(kw_only=True)
    #: His Reach when the view was built plus the weapon's (6E2 p.54, p.201),
    #: 0.0 for a ranged attack. A record for display and the tactics' rough
    #: "how far can he hurt anybody"; the reach a blow is gated and resolved
    #: at is `actions.reach.attack_reach_m` (his Reach now + `weapon_reach_m`).
    reach_m: float = 0.0
    avad: bool = False              # Attack Versus Alternate Defense / NND
    avad_defense: str = ""          # the named alternate defense (free text); "" when avad is False
    avad_does_body: bool = False    # AVAD does STUN only (6E1 p326) unless it bought Does BODY (+1)
    framework_xmlid: str = ""       # owning framework's TYPE (display / rules only)
    #: The owning framework's NAME ("Power Over Light And Heat"), or "".
    #: A Combat Skill Level bought BROAD names its group in words -- HD
    #: writes "with Power Over Light And Heat Multipower" -- and the xmlid
    #: (a TYPE, "MULTIPOWER") and the id (an opaque number) can neither of
    #: them be matched against that sentence. See `to_hit._csl_reaches`.
    framework_name: str = ""
    # The owning framework's object id — what consumers key on. The xmlid above
    # is a type and is ambiguous for the 113 corpus characters carrying two or
    # more frameworks. "" for a top-level power.
    framework_id: str = ""
    slot_id: str = ""               # the slot power's own object id ("" for a top-level power)
    # Identity of the power this view was derived from. The xmlid is a TYPE
    # ("this is an Energy Blast"), not an identity — a character can carry
    # several of the same type, and consumers that needed to find the source
    # power again were reduced to matching on xmlid + name. That is fragile in
    # both directions: two powers sharing a name both match, and a rename
    # silently detaches a power from its modifiers. It also failed outright
    # whenever the name was absent, which silently disabled AOE / TRIGGER /
    # SIDEEFFECTS / INCREASEDEND detection across the whole corpus.
    # None for synthetic views (the bare STR strike) that have no source power.
    source_id: int | None = None
    #: The dice before the wielder's STR, or his Weaponmaster, was added, or
    #: None when `hero_view` added neither (a gun, a Blast, an attack stated
    #: by hand). A money
    #: weapon's STR Minimum (6E2 p.199) lets only the STR above the minimum
    #: add damage, so `money_gear.str_minimum_deltas` re-adds from here.
    #: NONE IS NOT "NO DICE": it means these ARE the dice.
    unaugmented: Dice | None = None
    #: What is in the dice above on top of those: his STR and a
    #: Weaponmaster's DCs, to put on again when an Adjustment changes the
    #: weapon's own (`damage_classes.wielded`). None with ``unaugmented``.
    on_top: OnTop | None = None
    #: The base attack whose Damage Classes the GM may rule cannot be more
    #: than doubled (6E2 p.99-100), kept once a Haymaker, a maneuver or a
    #: Deadly Blow is put on an attack with nothing else on top. None: read
    #: it with `damage_classes.base_of`.
    base: Dice | None = None
    #: The Deadly Blows (6E1 p.113) that cover this weapon. Their DCs are NOT
    #: in the dice above until it is aimed at a man they apply to
    #: (`talents.dc_talents.deadly_blow_against`).
    deadly_blows: tuple[DeadlyBlow, ...] = ()
    #: The DCs of Deadly Blow that ARE in the dice: 0 until it is aimed.
    deadly_blow_dcs: int = 0
    #: The total of its Advantages that change how the victim takes damage
    #: (6E2 p.98): what one Damage Class is worth to it (`damage_classes`).
    #: A Mental Blast's counts its 10-point dice (kirby-cost's
    #: `damage_class_column`). `hero_view` states it for every attack. None is
    #: unstated, and refused for an attack written by hand with such an
    #: Advantage (`damage_classes.advantage_of`).
    dc_advantage: float | None = None
    #: The row of that Advantage's column (6E2 p.101) its dice came to, or
    #: None: two rows can hold the same dice.
    dc_row: int | None = None
    #: Its dice and row before a Deadly Blow was put on for one man, to aim
    #: it at another; None while it is aimed at nobody in particular.
    unaimed: tuple[Dice, int | None] | None = None
    #: Area Of Effect (6E1 p.319-324), or None when the power was not bought
    #: with it. A `power_modifiers.AreaSpec` says what shape and size, and
    #: whether the engine can resolve it at all (`AreaSpec.unbuilt`).
    #: `hero_view` reads it off the build; a power that carries one goes
    #: through `actions/area_attack.py` at the attack door instead of
    #: hitting one man.
    area: Any = None
    #: Constant (+1/2), HD's CONTINUOUS. 6E1 p.127: once it hits, the
    #: target takes the damage again in every Segment the attacker has a
    #: Phase, for as long as he pays the END and keeps Line Of Sight. See
    #: `kirby_combat/lingering.py`.
    constant: bool = False
    #: Damage Over Time (6E1 p.328-331), or None. A
    #: `power_modifiers.DamageOverTimeSpec`: how many increments, how many
    #: Segments apart. The hit does no damage itself; the increments do.
    damage_over_time: Any = None
    #: Side Effects (6E1 p.393-395), or None. A
    #: `power_modifiers.SideEffectsSpec`.
    side_effects: Any = None
    #: Increased Endurance Cost (6E1 p.374), or None. A
    #: `power_modifiers.IncreasedEnd`: END is this many times the usual.
    increased_end: Any = None
    #: Autofire (6E1 p.327), or None. A `power_modifiers.AutofireSpec`: the
    #: most shots one Phase may fire. Fired one shot at a time it is any
    #: attack; a burst is the `autofire` / `autofire_spray` kinds
    #: (`actions/autofire_attack.py`).
    autofire: Any = None
    #: Persistent (6E1 p.128, p.332): it is taken to be always on, even while he
    #: is unconscious. A Persistent Damage Shield or No Range aura is up from the
    #: first Segment and never needs switching on
    #: (`kirby_combat/standing_areas.py`).
    persistent: bool = False
    #: Uncontrolled (6E1 p.352): the power runs on an END pool its user
    #: feeds it, until a stated condition turns it off. Read so that the
    #: menu can refuse it (`power_modifiers.unbuilt_reasons`): neither the
    #: size of the pool nor the free-text condition is anything the engine
    #: can carry out.
    uncontrolled: bool = False
    #: Bought with the custom limitation "Self Only"
    #: (`power_modifiers.CustomLimitation`): it affects only its user. Read
    #: so that the menu can refuse it as an attack on anyone else.
    self_only: bool = False
    #: Concentration (6E1 p.372-373), or None. A
    #: `power_modifiers.ConcentrationSpec`: using it puts him at 1/2 or 0 DCV
    #: until his next Phase (`kirby_combat/concentration.py`).
    concentration: Any = None
    #: Reduced Penetration (-1/4), HD's REDUCEDPENETRATION. 6E1 p.388: the
    #: attack's damage is split into two equal halves whose BODY is applied
    #: against defenses separately; STUN comes from the whole roll and
    #: Knockback from the larger half. See
    #: `kirby_combat/resolution/reduced_penetration.py`. REQUIRED, with no
    #: default: every attack states whether it was bought with it, the same
    #: standard `AttackInput.shots_fired` is held to. Keyword-only so it can
    #: follow the defaulted fields.
    reduced_penetration: bool = field(kw_only=True)
    #: Reduced By Range (-1/4), HD's REDUCEDBYRANGE. 6E1 p.388: the attack
    #: loses Damage Classes with distance (`resolution/reduced_by_range.py`),
    #: before the dice are rolled and before Reduced Penetration splits what
    #: is left. REQUIRED, with no default, for the reason
    #: `reduced_penetration` is; keyword-only so it can follow defaulted fields.
    reduced_by_range: bool = field(kw_only=True)
    #: The weapon's OWN Reach in metres (6E2 p.201: Medium +1m, Long +2m,
    #: Extra Long +3m), bought as Stretching limited to the weapon (6E1
    #: p.284; `hero_view.weapon_reach_m`). 0.0 for an attack with no weapon
    #: Reach, and for every ranged attack. REQUIRED, with no default (RULING
    #: R22, controller, 2026-12-04): `actions.reach.attack_reach_m` adds it to
    #: his own Reach as it stands NOW, so a weapon keeps its metres when his
    #: own Reach changes mid-fight, and no view can stand in his own Reach
    #: for the weapon's by carrying a sentinel. Keyword-only, as
    #: `reduced_penetration` is.
    weapon_reach_m: float = field(kw_only=True)
    #: A Line Of Sight attack (6E1 p.344; a Mental Power's range, or the +1/2
    #: Advantage): no maximum Range in metres (``range_m`` is 0.0) and no
    #: Range Modifier, but he must have line of sight. kirby-cost's
    #: ``range_value`` -1. REQUIRED, with no default, keyword-only, as
    #: `reduced_penetration` is: a sentinel in ``range_m`` would be read as
    #: metres by any reader that forgot it.
    line_of_sight: bool = field(kw_only=True)


@dataclass
class SlotView:
    """One slot in a framework (Multipower / Elemental Control / VPP)."""

    slot_id: str
    name: str
    active_points: int
    variable: bool
    kind: str                       # "attack" | "defense" | "movement" | "other"
    #: Every attack the slot makes, in the order written: one for a Blast
    #: slot, one per attack part of a Compound Power slot (6E1 p.119, all
    #: its powers at once), none for a slot that attacks nobody. Required:
    #: a slot says what it attacks with, or that it attacks with nothing.
    attacks: tuple[AttackPower, ...] = field(kw_only=True)


@dataclass
class PricedSlotView(SlotView):
    """A `SlotView` that also carries the slot's priced ladder.

    The ladder (6E1 p.402-404) is the rungs a split can put the slot on,
    ascending by points, each with what it then gives. It starts at 0 (off)
    and ends at the full cost; a fixed slot, and a variable one kirby-cost
    cannot ladder (Damage Reduction, Damage Negation, flat-cost powers:
    R9), have just those two. Pricing it is the expensive part of reading a
    framework, so only the readers that need it ask for it
    (`HeroCombatant.priced_framework_view`): a snapshot records it and a
    split is checked against it. Required, with no default: a view either
    is priced or is a plain `SlotView`.
    """

    steps: tuple[SlotStep, ...] = field(kw_only=True)


@dataclass
class FrameworkView:
    """A power framework (Multipower / Elemental Control / VPP) with its
    reserve/pool size and typed slots. Populated by
    ``HeroCombatant.framework_view()``; consumed by the driver to enumerate
    available slots and enforce the reserve."""

    # The framework object's id — what consumers index on. The xmlid below is
    # a TYPE and is ambiguous for the 113 corpus characters carrying two or
    # more frameworks; it stays for display and rules, never as a key.
    framework_id: str
    xmlid: str
    name: str
    kind: str                       # "multipower" | "elemental_control" | "vpp"
    reserve_or_pool: int
    slots: list[SlotView]


@dataclass
class DefenseItem:
    """A single piece of armor, force field, or defensive ability."""

    name: str
    pd: int = 0
    ed: int = 0
    rpd: int = 0
    red: int = 0
    md: int = 0
    power_defense: int = 0
    flash_defense: int = 0
    hardened: int = 0             # levels of hardened
    impenetrable: int = 0         # levels of impenetrable
    damage_reduction_pct: int = 0
    damage_negation: int = 0      # in DCs (each = -1 DC pre-attack)
    knockback_resistance: int = 0
    is_resistant: bool = False
    # Damage Reduction / Damage Negation are class-split per HERO 6E:
    # bought separately for "physical", "energy", or "mental".
    # Empty string means "applies to any class" (e.g. for legacy
    # records or test fixtures where class isn't specified).
    damage_class: str = ""        # "" | "physical" | "energy" | "mental"
    # Resistant DR works on Killing too; non-resistant DR only on
    # Normal damage + AVADs. (6E1 p183.) Same flag distinguishes
    # "Resistant Damage Negation" (default) from non-resistant
    # negation taken via the Nonresistant -¼ Limitation.
    dr_resistant: bool = True
    #: Whether the points above are ALREADY on the combatant's stat block.
    #: True for a built character's defense Powers (`hero_view.defense_view`:
    #: Resistant Protection, Mental / Power / Flash Defense), which
    #: `combat_stats` composes into his PD/ED/rPD/rED/MD/... (6E1 p.275:
    #: Resistant Protection is resistant defense on top of his PD and ED);
    #: `compute_defense` then reads the item only for what the sheet cannot
    #: say (its Hardened share, its Impenetrable levels) and never adds its
    #: points again. False for a hand-stated item on a stat block that does
    #: not carry it, whose points `compute_defense` adds. REQUIRED, with no
    #: default: until 0.43.0 every item was added, and a built man's
    #: Resistant Protection counted twice. ``pd``/``ed`` are the points the
    #: item supplies, ``rpd``/``red`` the resistant part of them.
    on_sheet: bool = field(kw_only=True)


@dataclass
class CombatSkillLevel:
    """A set of Combat Skill Levels, their allocation and their breadth.

    6E1 p.70 prices a level by how much of a character's fighting it
    covers: 2 points with any single attack, 3 with a small group, 5 with a
    large group, 8 with HTH Combat, 8 with Ranged Combat, 10 with All
    Attacks. Carrying only ``levels`` would let a level bought for one
    pistol sharpen a punch --- the cheapest breadth applied at the dearest
    one's reach --- so the breadth travels with the level and the roll asks
    whether it covers THIS attack (``to_hit._csl_reaches``).
    """

    levels: int
    applies_to: str               # "ocv" | "dcv" | "dc" | "any"
    #: 6E1 p.70's option, lower-cased: "single" | "tight" | "broad" |
    #: "hth" | "ranged" | "all". Defaults to "all" so every
    #: `CombatSkillLevel` built before breadth existed --- and every one a
    #: caller hands in by hand, having already decided what it covers ---
    #: behaves exactly as it did.
    breadth: str = "all"
    #: What a "single"/"tight"/"broad" level names, from the build's INPUT
    #: field: the only thing that says WHICH attacks 2, 3 or 5 points
    #: bought. Free text written by whoever made the character, matched by
    #: name against the power being used. Empty for the breadths that need
    #: no list.
    named_attacks: str = ""


#: A character's base Reach: one metre (6E2 p.54; 6E2 p.38; 6E1 p.229). The
#: citations and the history of the old 2 m value are in hero_view.py's reach
#: constants, which add Stretching on top of this.
BASE_REACH_M: float = 1.0


@dataclass
class StatBlockCombatant(Stunnable, CombatParticipant):
    """A character or NPC participating in combat, described by a flat stat
    block rather than a build (HDC/LoadedHero). Vehicles and breakable
    objects (a stone wall, a door) subclass this: they have BODY/DEF from a
    material table, not a LoadedHero to wrap."""

    id: str
    name: str
    ocv: int
    dcv: int
    omcv: int
    dmcv: int
    spd: int
    dex: int
    ego: int
    # int_ used to sit here. It moved into the defaulted region below
    # (default 10) so this dataclass stays constructible by keyword
    # without INT — kirby-api's Vehicle/ObjectCombatant call sites
    # (entity_service.py) never pass it. See int_'s new declaration
    # for the rationale.
    str_: int
    con: int
    pre: int
    rec: int
    pd: int
    ed: int
    rpd: int
    red: int
    md: int
    power_defense: int
    flash_defense: int
    max_stun: int
    max_body: int
    max_end: int
    current_stun: int
    current_body: int
    current_end: int
    attacks: list[AttackPower] = field(default_factory=list)
    defenses: list[DefenseItem] = field(default_factory=list)
    csls: list[CombatSkillLevel] = field(default_factory=list)
    #: The GM's ruling on doubling (6E2 p.99), put here when the fight's
    #: terms are stated, as on `CombatantState.doubling`. None until then.
    doubling: "Doubling | None" = None
    is_mentalist: bool = False
    is_npc: bool = False
    knockback_resistance: int = 0
    #: 6E2 p.19 names INT as the GM's tie-break alternative to a DEX Roll.
    #: Carried here because timeline sorts on it; it was absent until
    #: 2026-08-26, which made timeline's INT branch dead code.
    #: Defaults to 10 — the HERO baseline for a normal human characteristic,
    #: and the value the old ``getattr(stats, "int_", ...)`` fallback used
    #: before INT was threaded through. A non-defaulted field would make an
    #: omission a construction error, which is right *inside* this repo but
    #: does not extend across the published-package boundary: kirby-api
    #: constructs vehicles/objects by keyword without passing int_, and a
    #: TypeError there would ship as a breaking patch release. Vehicles and
    #: breakable objects still pass int_=0 explicitly — they have no INT and
    #: must not silently inherit a human default.
    int_: int = 10

    # ── CombatParticipant contract, for a stat block ──────────────────
    # CombatParticipant.combat_stats() / .state are abstract: every
    # participant must say where its stats and vitals live. Here they
    # live as plain fields on self, so both members are satisfied by
    # returning self -- "my stats are me" and "my state is me" are this
    # type's correct implementation, not a placeholder standing in for
    # one. The HD-shaped HeroCombatant satisfies the same contract by
    # computing from a LoadedHero instead.

    def combat_stats(self) -> "StatBlockCombatant":
        """Return self — flat fields ARE the stats. Mirrors
        :meth:`HeroCombatant.combat_stats` for uniform access."""
        return self

    def reserves(self) -> list["EnduranceReserve"]:
        """None. An Endurance Reserve is a power bought on a build (6E1
        p.205), and a stat block is not a build. Mirrors
        :meth:`HeroCombatant.reserves` so the Post-Segment 12 Recovery can
        ask every participant the same question."""
        return []

    def str_strike_view(self) -> AttackPower:
        """The bare-handed Strike: STR/5 dice, normal damage vs PD.

        The same view `HeroCombatant.str_strike_view` builds, from this
        block's own STR through the cost engine's `strike_dice`. A stat
        block has no Stretching to read, so its reach is the base metre.
        Without this, Trip and Disarm -- STR maneuvers enumeration offers
        to anyone with STR >= 5 -- could not be rolled by a stat block.
        """
        from kirby_cost.engine.damage import strike_dice

        full_dice, half_die = strike_dice(self.str_)
        return AttackPower(
            source_id=f"{self.id}:STR",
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
            reach_m=BASE_REACH_M, reduced_penetration=False, reduced_by_range=False, weapon_reach_m=0.0,
            line_of_sight=False,
        )

    @property
    def reach_m(self) -> float:
        """His Reach (6E2 p.54): the 1m base. A stat block has no build, so
        no Stretching to add; the figure his own Strike carries
        (`str_strike_view`), stated so the menu reads it rather than
        supplying one."""
        return BASE_REACH_M

    @property
    def state(self) -> "StatBlockCombatant":
        """Return self — flat ``current_*`` fields ARE the state.
        Mirrors :attr:`HeroCombatant.state` for uniform access.

        Returning ``self`` — the same object, not an equal one — is
        load-bearing, not incidental. ``actions/movement/base.py``
        (``_decrement_end``) dispatches on ``combatant.state is not
        combatant`` to decide whether END lives on a separate state object.
        Returning a copy would make that identity check false for every
        stat block, routing every stat-block END spend into the
        HeroCombatant branch, which does
        ``dataclasses.replace(combatant, state=...)`` — and
        ``StatBlockCombatant`` has no ``state`` FIELD to replace, so it
        would raise ``TypeError``. Pinned by
        ``tests/test_no_shim_remains.py``.
        """
        return self

    #: Which side of the fight this combatant is on, as a
    #: :class:`kirby_combat.side.Side` --- not a string. Any number of sides
    #: is legal: two teams, a three-way, the battle of four armies.
    #:
    #: ``None`` means "their own side" (``Side.solo(self.id)``), NOT a shared
    #: default. A roster of unlabelled combatants is an N-way free-for-all
    #: rather than one team that has already won. Resolve it through
    #: ``kirby_combat.loop.sides.side_of``, which applies that default.
    side: "Side | None" = None

@dataclass
class AttackInput:
    """All inputs needed to resolve a single attack.

    ``attacker`` / ``target`` may be either a flat ``StatBlockCombatant`` or
    the HD-shaped ``HeroCombatant``. Both are ``CombatParticipant``s and
    expose ``.combat_stats()`` and ``.state.current_*`` as a uniform
    interface. Resolution code reads through that interface and works on
    either shape without per-call dispatch.
    """

    attacker: Any  # StatBlockCombatant | HeroCombatant
    target: Any    # StatBlockCombatant | HeroCombatant
    power: AttackPower
    distance_m: float | None
    aim: str | None
    dice: DiceValues
    ocv_modifier: int = 0
    dcv_modifier: int = 0
    dc_modifier: int = 0
    #: How much cover the TARGET has from this attacker, 0-4. Used to
    #: decide whether a rolled Hit Location finds the man or the thing he
    #: is behind (6E2 p.43). `_cover_against` has computed it per
    #: shooter-target pair since cover was wired; the pure resolver had no
    #: way to be told.
    target_cover_level: int = 0
    #: 6E2 p.50's Surprised, decided by `resolution/surprise.py` from the
    #: perception answer `perception.is_surprised` has always given. None
    #: means "nobody asked", which is what every caller in the engine did
    #: until this field existed, and is treated as not surprised.
    surprise: "Surprise | None" = None
    #: CV factors from a Grab in progress (6E2 p.66).
    #: Factors rather than deltas because 6E2 p.37 halves a CV, and they
    #: go through `cv_modifiers.apply_cv_factor`, which accepts 1.0, 0.5
    #: and 0.0 only. 1.0 means "no Grab is affecting this roll".
    grab_ocv_factor: float = 1.0
    grab_dcv_factor: float = 1.0
    #: Every OTHER factor on the two CVs the session's conditions put on
    #: this roll (`cv_modifiers.cv_parts`: Stunned's 1/2 DCV, 6E2 p.7's 1/2
    #: or 0 against an unperceived opponent, ...), kept as factors so
    #: `resolve_to_hit` folds them in the book's order with everything
    #: else (RULING F14, `cv_modifiers.fold_cv`): every addition, then one
    #: halving however many sources ask for it, then the cut to 0. Empty
    #: when no condition halves or zeroes the CV.
    ocv_factors: tuple[float, ...] = ()
    dcv_factors: tuple[float, ...] = ()
    #: 6E2 p.43: the OCV penalty for the other bodies in the target's
    #: melee. 0 when the rule is off or nobody is in the way.
    melee_cover_ocv: int = 0
    #: A save that HALVES the damage taken (6E2 p.83: a Thrown character's
    #: Breakfall halves the damage of a Throw). Applied
    #: after defenses and Damage Reduction, which is what "damage taken"
    #: is. 1.0 or 0.5 only; anything else raises in the resolver.
    damage_taken_factor: float = 1.0
    #: The Attack Roll this application does NOT make, because it was made
    #: elsewhere or is not made at all: an Area Of Effect's one roll against
    #: its target point (6E1 p.319: damage is rolled once and each victim takes
    #: it), or a Constant / Damage Over Time power's later damage, which takes "no
    #: further Attack Rolls" (6E1 p.127). None --- the ordinary case --- means
    #: roll it here.
    fixed_to_hit: "ToHitResult | None" = None
    #: BODY added to this hit's Knockback roll and to nothing else. 6E1 p.327:
    #: Knockback from Autofire takes the BODY of the biggest hit, +1 BODY for each
    #: further hit (6E2 p.114's 2m more for each further hit, one roll instead of
    #: many). Set on that one hit by `actions/autofire_attack.py`; 0 everywhere
    #: else.
    knockback_body_bonus: int = 0
    #: How many shots this use fires (6E2 p.199 reads it: a single shot from
    #: an Autofire weapon asks 5 less STR). 1 is not a project's value but the
    #: fact of every attack that is not an Autofire burst, but it is STATED,
    #: never defaulted (ruling R9, controller 2026-12-03): the Autofire
    #: resolvers (`loop/autofire_resolvers.py`) state their burst's size.
    #: Keyword-only so it can be required after the defaulted fields.
    shots_fired: int = field(kw_only=True)


@dataclass
class ToHitResult:
    """Result of the to-hit calculation."""

    hit: bool
    roll: int
    target_number: int
    margin: int
    effective_ocv: int
    effective_dcv: int
    range_penalty: int
    hit_location_penalty: int
    csl_bonus: int
    audit: list[str] = field(default_factory=list)


@dataclass
class DamageResult:
    """Result of the damage roll and application."""

    stun: int
    body: int
    dice_values: DiceValues
    damage_type: str
    hit_location: str
    stun_multiplier: int
    body_multiplier: float
    is_partial: bool
    audit: list[str] = field(default_factory=list)
    #: The BODY of each packet, in the order rolled: ``(body,)`` for an
    #: attack that is not split, two values for Reduced Penetration (6E1
    #: p.388), each applied against defenses on its own. They sum to
    #: ``body``. Required (keyword-only): one construction site,
    #: `resolution/damage.compute_damage`.
    packets: tuple[int, ...] = field(kw_only=True)
    #: Which of ``dice_values.damage`` were read as a 1/2d6 (their index):
    #: the last die of an attack with a half die, or of each Reduced
    #: Penetration packet that has one. A reader summing the dice must
    #: halve these (`half_die_face`). Required, as ``packets``.
    half_dice_at: tuple[int, ...] = field(kw_only=True)


@dataclass
class DefenseProfile:
    """Aggregated defenses for a target against a specific attack."""

    total_defense: int
    resistant_defense: int
    non_resistant_defense: int
    damage_reduction_pct: int
    damage_negation: int
    knockback_resistance: int
    defense_tags: list[str] = field(default_factory=list)
    audit: list[str] = field(default_factory=list)


@dataclass
class KnockbackResult:
    """Result of knockback calculation."""

    dice: int
    distance_m: float
    damage_dice: int
    resisted: bool
    target_passed_through: bool = False    # True if KB broke through a breakable object
    #: 6E2 p.114: a result of 0 knocks the defender down --
    #: no distance, but he is on the ground and must spend a Half Phase
    #: getting up. Distinct from `resisted`, which is also true here.
    knocked_down: bool = False
    audit: list[str] = field(default_factory=list)


@dataclass
class AttackResult:
    """Complete result of a resolved attack."""

    hit: bool
    to_hit: ToHitResult
    damage: DamageResult | None
    defense: DefenseProfile | None
    stun_dealt: int
    body_dealt: int
    end_spent: int
    knockback: KnockbackResult | None
    status_changes: list[str]
    power_xmlid: str
    #: 6E2 p.118's Critical Hit: the Attack Roll was under half of what he
    #: needed, so the damage was rolled at maximum. False when the rule is
    #: off (`CombatTemplate.use_critical_hits`), on a miss, against an
    #: object, or where this application made no roll of its own.
    critical: bool
    #: Where it landed on the Hit Location table (6E2 p.109), or None: no
    #: Hit Locations, a miss, or the shot found the cover (p.43). What the
    #: Impairing and Disabling rules read (6E2 p.111, `wounds`).
    location: str | None
    audit_trail: list[str] = field(default_factory=list)
    #: The blow can knock him back (6E2 p.114) and was resolved with no
    #: Knockback pool to roll it with -- the session door rolls it
    #: (`recording.resolve_attack_in_session`). False when Knockback is off,
    #: impossible for this power, or already computed into `knockback`.
    knockback_owed: bool = False


@dataclass
class MovementCapability:
    """One movement mode available to a combatant (movement spec §1).

    Produced by ``HeroCombatant.movement_view()``. Mirrors ``AttackPower``
    in role: a flat, computed view of one mode read from characteristics
    (RUNNING/LEAPING) or powers (FLIGHT/TELEPORTATION/SWIMMING/TUNNELING).

    Fields:
        mode         — canonical name: running | leaping | flight |
                       teleportation | swimming | tunneling
        combat_m     — full-phase combat movement distance in metres
        noncombat_m  — noncombat distance (combat_m × NCM per mode)
        end_cost     — END for a FULL combat move (6E1 p.156: 1 END per 10
                       Active Points of the movement, the free Running
                       12m included). A movement power's is the cost
                       engine's own END figure (Reduced Endurance,
                       Increased Endurance Cost and Charges in it); a
                       characteristic's applies that rule to the template's
                       rate (Running 1 point per metre, Leaping 1 per 2m).
                       A part move pays a share (`endurance.movement_end`).
                       Replaced ``end_per_10m``, a hand-written table (2 per
                       10m for Teleportation, Leaping priced as Running)
                       that 6E does not say and nothing read.
        vertical_m   — maximum vertical distance in metres this mode can
                       gain. Per mode: flight / teleportation / tunneling =
                       combat_m (full movement in any direction); leaping =
                       combat_m / 2 (6E); running / swimming = 0.0.
                       Consumed downstream as `vertical_reach` by the vantage
                       search (scene/visibility.py) — a zero here means the
                       mode can never be offered a point above ground.
        active_cost  — the cost engine's Active Points for this mode, for
                       power-derived modes only (FLIGHT / TELEPORTATION /
                       SWIMMING / TUNNELING). None for the characteristic-
                       derived modes (RUNNING / LEAPING), which have no
                       power to read a cost from. Consumed downstream to
                       turn a Push's +10 Active Points into metres
                       (metres_per_point = combat_m / active_cost); None
                       there means "this mode cannot be pushed", never a
                       guessed constant.
    """

    mode: str
    combat_m: float
    noncombat_m: float
    end_cost: int
    vertical_m: float = 0.0
    active_cost: float | None = None
    #: A movement power bought to run off an Endurance Reserve (6E1 p.205),
    #: as `AttackPower.uses_end_reserve`. Always False for Running and
    #: Leaping as characteristics: they are not powers and HD has no flag
    #: for them.
    uses_end_reserve: bool = False


@dataclass(frozen=True)
class EnduranceReserve:
    """One Endurance Reserve a character owns (6E1 p.205).

    A separate store of END that runs powers:
    ``max_end`` is its storage, ``rec`` what it Recovers. It recovers its REC
    in END each Turn at the Post-Segment 12 Recovery, and
    keeps doing so while its owner is Knocked Out. ``recovers_every_turns``
    is how many Turns apart it Recovers --- 1, or longer when the REC was
    bought with Extra Time (a Limitation can slow that recovery (6E1 p.205))
    --- and None when it does not Recover in a fight at all
    (no REC, or a Limited Recovery whose circumstance is never a fight).

    Its END left is not stored here: it is folded from the log
    (`endurance.reserve_end`), like every other number that changes.
    """

    id: str
    name: str
    max_end: int
    rec: int
    recovers_every_turns: int | None


#: Deprecated alias. The flat type was called `Combatant` when it was the only
#: kind; it is one of three now (see kirby_combat.participant).
#:
#: It is kept for downstream consumers that still import the old name.
#: Retiring it is therefore THEIR change first, then this line -- this package
#: does not know who they are, and must not: an engine that names its callers
#: has already started depending on them.
#:
#: This deliberately does NOT say "kept for one release". It used to, and that
#: was untrue: 15 modules INSIDE this package imported and annotated with the
#: alias, so the deprecation clock measured nothing and "delete it next
#: release" would have broken the package itself. Those 15 were swept to
#: `StatBlockCombatant`; nothing in kirby-combat imports this name any more.
#: Verified 2026-08-25 by grep over kirby_combat/ and tests/.
Combatant = StatBlockCombatant
