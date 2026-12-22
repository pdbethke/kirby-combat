"""kirby-combat: HERO System 6E combat engine."""
from importlib.metadata import PackageNotFoundError, version as _version

try:
    #: Read from the installed distribution rather than restated here.
    #: A hardcoded literal drifts: this said "0.3.0" while pyproject said
    #: 0.3.28 and the built wheel carried 0.3.28, so anything introspecting
    #: the version got a wrong answer -- and 0.3.28 shipped to PyPI that way.
    __version__ = _version("kirby-combat")
except PackageNotFoundError:  # not installed (e.g. a source checkout on sys.path)
    __version__ = "0.0.0+unknown"

# kirby-cost is NOT optional, and this import is what makes that true at load
# time rather than in principle.
#
# Every `from kirby_cost...` in this package is function-local -- a leftover
# from when the dependency WAS optional and was imported behind try/except.
# That left a real hole: `dependencies = ["kirby-cost>=0.4.0"]` could be wrong,
# or satisfied by a version missing the modules this package calls, and nothing
# would notice until a specific combat function ran. Measured 2026-08-25: a
# wheel pinned to kirby-cost==0.3.0, which contains no `kirby_cost.engine`
# at all, installed and imported without complaint.
#
# So resolve the load-bearing modules here, eagerly. A floor that is too low
# now fails at `import kirby_combat` with a clear ImportError, which is a
# problem someone can act on, instead of surfacing mid-fight.
from kirby_cost.engine import damage as _damage  # noqa: F401,E402
from kirby_cost.engine import rolls as _rolls  # noqa: F401,E402

# ---------------------------------------------------------------------------
# THE IMPORT SURFACE
# ---------------------------------------------------------------------------
#
# `__all__` below is the CONTRACT. A name in it is supported: it will not move,
# rename or vanish without a deliberate decision. A name NOT in it is internal,
# and the package reorganises it freely -- including moving whole sub-packages
# to other distributions, which is exactly what
# `2026-08-28-kirby-world-module-design.md` is about to do to `scene/`.
#
# Why this exists (measured 2026-08-28): this list held THREE names while
# kirby-api imported 69 from 30 modules, nearly all two or three levels deep,
# plus five underscore-prefixed privates. A published surface of 3 against a
# real coupling surface of 74 meant every internal refactor was a cross-repo
# break, and every private a consumer reached had quietly frozen. `tests/
# test_import_surface.py` holds the measured consumer list and fails if the door
# stops covering it.
#
# ADDITIVE BY DESIGN. Nothing here hides or renames anything: every deep path
# that worked before still works. kirby-api is deliberately not being migrated
# (PeterB: "dont delete it - just stop worrying about it"), so this breaks
# nothing and asks nothing of it. What it changes is which path is OBVIOUS --
# when the front door is this visible, "call the engine" stops competing with
# "reimplement the rule over here", which is the failure this platform has
# already paid for once.
#
# PROVISIONAL SUBSET -- read this before treating all 80 names as equal.
#
# This surface was DERIVED from what kirby-api imports. That is the right way
# to find the names people actually need, and the wrong way to decide what the
# engine should VOUCH for -- because kirby-api is a consumer we have already
# agreed is architecturally wrong (it holds ~5,100 lines of rules math it
# should not; see kirby/docs/superpowers/notes/2026-08-28-rules-math-stranded-
# in-api.md). Deriving a contract from a mistaken consumer risks canonising the
# mistake.
#
# Measured 2026-08-28: eight exported names have NO usage anywhere in
# `examples/` -- the engine never demonstrates them as things a caller uses:
#
#     compute_impact_damage_dice, range_penalty,
#     apply_attack_to_construct, apply_autofire_to_construct,
#     gate_ranged_attack, has_line_of_sight, blocking_wall_for_shot
#
# They are exported because kirby-api reaches for them, and several are
# resolution internals a well-behaved consumer would never touch: you call
# `resolve_attack` and read the result, you do not compute the damage yourself.
#
# They are NOT removed today -- removing them would be churn that helps nobody
# while kirby-api is set aside. They are recorded here so that when the
# carve-out moves rules math into this engine, the question gets asked again:
# does anything still need this in public, or was it only ever a symptom?
# `tests/test_import_surface.py::test_the_undemonstrated_set_never_grows` keeps the
# list honest.

# NOT exported, deliberately: the world OPERATIONS (movement_reach,
# nearest_visible_point, cover, falling, the geometry primitives). Those are
# `kirby-world`'s surface. The place TYPES (Scene, Position, Wall, ...) ARE
# exported, because this package's own signatures take them and a caller
# cannot build an attack without them; after the split they re-export from
# kirby_world, which is ordinary for a library that exposes its dependency's
# types in its own API.

from kirby_combat.campaign import Campaign  # noqa: E402
from kirby_combat.encounter import Encounter  # noqa: E402
from kirby_combat.vitals import apply_vitals_delta
from kirby_world.world import World  # noqa: E402

from kirby_combat.models import (  # noqa: E402
    AttackInput, AttackPower, Combatant, DiceValues,
)
from kirby_combat.actions import (  # noqa: E402
    RangedAttackAction, StrikeAction, resolve_attack,
)
from kirby_combat.actions.area_of_effect import AreaOfEffect  # noqa: E402
from kirby_combat.actions.grab import Grab  # noqa: E402
from kirby_combat.actions.martial_arts import modifiers_for_maneuver_view  # noqa: E402
from kirby_combat.actions.move_by import MoveBy  # noqa: E402
from kirby_combat.actions.move_through import MoveThrough  # noqa: E402
# Close-and-strike composite (6E2 p34, p54)
from kirby_combat.actions.move_strike import (  # noqa: E402
    MoveStrikeOutcome, StrikePlan, resolve_move_strike,
)
from kirby_combat.actions.multiple_attack import MultipleAttack  # noqa: E402
from kirby_combat.actions.reach import ReachVerdict, within_reach  # noqa: E402
from kirby_combat.actions.reactive.block import Block, BlockResult  # noqa: E402
from kirby_combat.actions.throw import Throw, resolve_object_throw  # noqa: E402
from kirby_combat.breakables.object_combatant import ObjectCombatant  # noqa: E402
# The Objects Table (6E2 p171) lives in kirby-terrain, the leaf that owns
# what terrain IS. Re-exported here because combat is where it is used;
# defined there because a transcribed rulebook table gets ONE home.
from kirby_terrain import OBJECT_DURABILITY, ObjectDurability  # noqa: E402
from kirby_combat.vehicles.vehicle import Vehicle  # noqa: E402
from kirby_combat.enumeration import LegalAction, enumerate_actions
from kirby_combat.health import classify_health
from kirby_combat.roles import classify_role
from kirby_combat.tactics.base import Basis, Tactic
from kirby_combat.tactics.library import tactics_for
from kirby_combat.hero_view import (  # noqa: E402
    HeroCombatState, HeroCombatant, hero_combatant_from_build_doc,
)

from kirby_combat.session import apply_event  # noqa: E402
from kirby_combat.session.combat_session import CombatSession, SessionStatus  # noqa: E402
from kirby_combat.session.timeline import (  # noqa: E402
    Timeline, build_acting_order_for_segment,
)
from kirby_combat.session.events import (  # noqa: E402
    AbortDeclared, ActingOrderResolved, ActionDeclared, ActionResolved,
    BleedingSuffered, CombatEvent, PhaseSpent, RecoveryTaken, VitalsChanged,
    BaseEvent, EVENT_KINDS,
    EnvironmentalTriggered, GMOverride, HeldActionDeclared, HeldActionReleased,
    MovementResolved, SegmentAdvanced,
    make_author_combatant, make_author_engine, make_author_gm,
)

from kirby_combat.actions.entangle import (
    ENTANGLE_ESCAPE_AUTO_HITS, ENTANGLED_DCV_FACTOR, BreakoutResult,
    armor_piercing_levels, breakout, can_teleport_escape,
    entangle_default_defenses, noteleport_levels, stacked_entangle,
    str_escape_dice, str_escape_end_cost,
)
from kirby_combat.perception import (  # noqa: E402
    darkness_groups, darkness_personal_immunity, disbelieve_image,
    flash_groups, is_surprised, per_roll_target, perceive,
)
from kirby_combat.pre_attacks.presence import (  # noqa: E402
    IN_COMBAT_DICE_MODIFIER, STUNNED_IMMUNE_REASON,
    base_pre_dice, resolve_presence_attack,
)
from kirby_combat.pre_attacks.presence_effects import (  # noqa: E402
    PRESENCE_TIERS, PresenceEffects, PresenceTier, effect_for_tier,
)
from kirby_combat.resolution.damage import (  # noqa: E402
    compute_damage,
)
from kirby_combat.resolution.defense import compute_defense  # noqa: E402
from kirby_combat.resolution.knockback import (  # noqa: E402
    ImpactTarget, compute_impact_damage_dice,
)
from kirby_combat.resolution.line_of_sight import (  # noqa: E402
    blocking_wall_for_shot, gate_ranged_attack, has_line_of_sight,
)
from kirby_combat.resolution.object_damage import (  # noqa: E402
    apply_attack_to_construct, apply_autofire_to_construct,
)
# Whether a Reduced By Range offer can be resolved at a distance (6E1
# p.388): the predicate `enumerate_actions` and `dc_loss_for` share. Here so
# a seat, which may not import `resolution`, asks the engine's own test.
from kirby_combat.resolution.reduced_by_range import (  # noqa: E402
    range_is_known_for,
)
# The one reading of whether a ranged attack reaches a man (6E1 p.129;
# Line Of Sight 6E1 p.344, RULING F4): seats rank and gate by it rather
# than reading `range_m`, which is 0.0 for a Line Of Sight attack.
from kirby_combat.actions.reach import (  # noqa: E402
    ranged_reach_m, reaches_at_range,
)
from kirby_combat.tables import range_penalty  # noqa: E402
from kirby_combat.template import CombatTemplate, RAW_SUPERHEROIC  # noqa: E402
from kirby_combat.serialization import from_dict, json_schema, to_dict  # noqa: E402

# Place TYPES only -- see the note above on why the operations are absent.
from kirby_world.scene import (
    AmbientConditions, Furnishing, Hazard, HazardEffect, Position, Scene, SceneBounds, Surface,
    Wall,
)
from kirby_world.construct import Construct, ConstructEffect  # noqa: E402

# The turn loop, imported LAST and deliberately.
#
# `loop.chooser` imports `enumeration`, which does `from kirby_combat import
# within_reach` -- a name bound further up THIS module. Importing the loop
# with the other packages above puts it ahead of that binding and the
# package fails to import at all, with an error that reads like a missing
# name rather than a cycle. Everything the loop needs exists by this point.
from kirby_combat.brief import Brief, CombatantLine  # noqa: E402
from kirby_combat.critique import Finding, critique  # noqa: E402
from kirby_combat.loop import (  # noqa: E402
    Chooser, EncounterResult, FirstLegalChooser, InvalidChoice, PhaseResult,
    PhaseSituation, ResolvedAction, TacticChooser, UnresolvableAction,
    LastSideStanding, Roster, Side, StopCondition, Verdict,
    next_actor_id, registered_kinds, run_encounter,
    FightGuards, run_guarded_phase, end_if_due,
    nothing_after_phase, quiet_phases, something_happened,
    AnswerTape, TapeDiverged, TapedAnswer, capture_question, capture_situation,
)
from kirby_combat.framework import (  # noqa: E402
    SplitPresetView, SplitSlotView, SplitStepView, SplitView, UnpricedSlot,
    split_view,
)
from kirby_combat.ending import (  # noqa: E402
    Doubling, GearEconomy,
    Ending, EndMode, FightTerms, FightTermsMissing, StopKind,
    answer_end, call_fight, doubling_ruling, ended, gear_economy, open_proposal, state_terms,
    terms_of,
)
from kirby_combat.weapon_groups import (  # noqa: E402
    WeaponGroup, WeaponGroupMissing, WeaponGroupWrong, state_weapon_groups,
)
from kirby_combat.armor_coverage import (  # noqa: E402
    ArmorCoverage, ArmorCoverageMissing, ArmorCoverageWrong, ArmorRollUnreadable,
    state_armor_coverage,
)

# The readable projection of a fight, imported after the loop for the same
# reason the loop is imported last: it reads `next_actor_id` and
# `enumeration`, both of which need the names bound above.
from kirby_combat.session.state_view import (  # noqa: E402
    CombatantStateView, PositionView, SessionStateView, state_view,
)
from kirby_combat.session.involvement import events_involving  # noqa: E402
# Squad tactics (0.32.0). After the loop for the same reason as above:
# `OrdersChooser` lives in `loop.chooser`, and `threat_picture` reads the
# situation the loop builds.
from kirby_combat.defences import Defence, answers_to  # noqa: E402
from kirby_combat.judgement import powers_seen  # noqa: E402
from kirby_combat.loop.chooser import OrdersChooser, OutOfTurnReason  # noqa: E402
from kirby_combat.loop.reactions import Reaction  # noqa: E402
from kirby_combat.squads import (  # noqa: E402
    KEEP_ORDERS, FireTeam, InvalidOrders, KeepOrders, OrdersPage, Squad,
    SquadOrders, TeamTask, leader_of, order_fit, orders_for, squads_of,
    validate_orders,
)
from kirby_combat.threat_picture import (  # noqa: E402
    ThreatLine, ThreatPicture, threat_picture,
)
# GM rulings (0.39.0): the vocabulary, the row and the menu gate.
# The gate itself (`rulings_gate`, `routes_of`) runs inside the loop and is
# not on the surface: a consumer states rulings and reads what was withheld
# off `PhaseSituation.withheld`.
from kirby_combat.rulings import (  # noqa: E402
    CLOSES, BodyFact, DeliveryRoute, Ruling, Withheld, closed_routes,
    rulings_for, state_rulings,
)
from kirby_combat.session.events import RulingsStated  # noqa: E402

# Deadly Blow (6E1 p.113): the table states whom it applies to; the notes say
# which Damage Class Talents add nothing, and why.
from kirby_combat.models import DeadlyBlow  # noqa: E402
from kirby_combat.session.events import DeadlyBlowStated  # noqa: E402
from kirby_combat.talents.dc_talents import (  # noqa: E402
    dc_talent_notes, state_deadly_blow,
)

__all__ = [
    # The setting hierarchy
    "Campaign", "World", "Encounter",
    # Building and resolving an attack
    "AttackInput", "AttackPower", "Combatant", "DiceValues",
    "RangedAttackAction", "StrikeAction", "resolve_attack",
    "apply_vitals_delta",
    # The turn loop (sub-project D)
    "Chooser", "FirstLegalChooser", "TacticChooser", "PhaseSituation",
    "InvalidChoice", "UnresolvableAction", "ResolvedAction",
    "PhaseResult", "EncounterResult",
    "run_encounter", "next_actor_id", "registered_kinds",
    # One driver (0.51.0): the hook a caller with nothing to do passes, and
    # the stalemate guard's predicate for a caller that steps a fight itself
    "nothing_after_phase", "quiet_phases", "something_happened",
    # A fight's guards, read by every step that drives it (0.51.0, plan 3
    # Task 19a): the guarded step a consumer stepping a fight one Phase at a
    # time takes, and the one run_encounter loops over
    "FightGuards", "run_guarded_phase",
    # The end at the limit (0.51.0, plan 3b item 7): after a declared Phase,
    # the end the next guarded step would write before anybody's Phase
    "end_if_due",
    "Side", "Roster", "Verdict", "LastSideStanding", "StopCondition",
    # What a consumer stepping a fight one Phase at a time needs (0.51.0):
    # the page before it is run, the paused question's live menu, the tape
    # that runs a paused Phase again, and a split offer laid out
    "capture_situation", "capture_question",
    "AnswerTape", "TapedAnswer", "TapeDiverged",
    "split_view", "SplitView", "SplitSlotView", "SplitStepView", "SplitPresetView",
    "UnpricedSlot",
    # The end of a fight (kirby_combat.ending)
    "Ending", "EndMode", "FightTerms", "FightTermsMissing", "StopKind",
    "answer_end", "call_fight", "ended", "open_proposal", "state_terms",
    "terms_of", "gear_economy", "doubling_ruling",
    # FightTerms' gear and doubling types (kirby-cost's, the same classes)
    "GearEconomy", "Doubling",
    # Vocabularies a store CHECKs its columns from (0.51.0): the session's
    # status, the Abort answers, the two out-of-turn questions
    "SessionStatus", "Reaction", "OutOfTurnReason",
    # Weapon Familiarity groups of money weapons (kirby_combat.weapon_groups)
    "WeaponGroup", "WeaponGroupMissing", "WeaponGroupWrong", "state_weapon_groups",
    # Money armor's coverage (kirby_combat.armor_coverage; 6E1 p.392, 6E2 p.110)
    "ArmorCoverage", "ArmorCoverageMissing", "ArmorCoverageWrong",
    "ArmorRollUnreadable", "state_armor_coverage",
    "Brief", "CombatantLine",
    "Finding", "critique",
    # Combatants
    "Basis",
    "LegalAction",
    "Tactic",
    "classify_health",
    "classify_role",
    "tactics_for",
    "enumerate_actions",
    "HeroCombatant", "HeroCombatState", "ObjectCombatant", "Vehicle",
    # A fighter from a stored build doc (0.51.0, lifted from kirby-api)
    "hero_combatant_from_build_doc",
    # Maneuvers
    "AreaOfEffect", "Block", "BlockResult", "Grab", "MoveBy", "MoveThrough",
    "MultipleAttack", "Throw", "modifiers_for_maneuver_view",
    "resolve_object_throw",
    # The session and its log
    "CombatSession", "Timeline", "apply_event", "build_acting_order_for_segment",
    # The readable projection of a fight, and the contract a viewer
    # generates from
    "CombatantStateView", "PositionView", "SessionStateView", "state_view",
    # Which rows of the record concern one fighter
    "events_involving",
    # Squad tactics: defences, the threat picture, squads and their orders
    "Defence", "answers_to", "powers_seen",
    "ThreatLine", "ThreatPicture", "threat_picture",
    "Squad", "squads_of", "leader_of",
    "TeamTask", "FireTeam", "SquadOrders", "KEEP_ORDERS", "KeepOrders",
    "OrdersPage", "OrdersChooser", "InvalidOrders", "validate_orders",
    "order_fit", "orders_for",
    # GM rulings: body facts, delivery routes, and what they withhold
    "BodyFact", "CLOSES", "DeliveryRoute", "Ruling", "RulingsStated",
    "Withheld", "closed_routes", "rulings_for", "state_rulings",
    # Deadly Blow: whom it applies to, and what adds nothing
    "DeadlyBlow", "DeadlyBlowStated", "dc_talent_notes", "state_deadly_blow",
    "AbortDeclared", "ActingOrderResolved", "ActionDeclared", "ActionResolved",
    "BleedingSuffered", "CombatEvent", "PhaseSpent", "RecoveryTaken",
    "VitalsChanged",
    # The registry a recorder maps rows with: base fields -> columns, kind ->
    # class. Public since 0.20.1; kirby-api reached the private name before.
    "BaseEvent", "EVENT_KINDS",
    "EnvironmentalTriggered", "GMOverride", "HeldActionDeclared",
    "HeldActionReleased", "MovementResolved", "SegmentAdvanced",
    "make_author_combatant", "make_author_engine", "make_author_gm",
    # Perception and senses
    "BreakoutResult", "ENTANGLE_ESCAPE_AUTO_HITS", "ENTANGLED_DCV_FACTOR",
    "armor_piercing_levels", "breakout", "can_teleport_escape",
    "entangle_default_defenses", "noteleport_levels", "stacked_entangle",
    "str_escape_dice", "str_escape_end_cost",
    "darkness_groups", "darkness_personal_immunity", "disbelieve_image",
    "flash_groups", "is_surprised", "per_roll_target", "perceive",
    # Presence Attacks
    "base_pre_dice", "resolve_presence_attack",
    "IN_COMBAT_DICE_MODIFIER", "STUNNED_IMMUNE_REASON",
    "PRESENCE_TIERS", "PresenceEffects", "PresenceTier", "effect_for_tier",
    # Resolution helpers
    "ImpactTarget", "apply_attack_to_construct", "apply_autofire_to_construct",
    "blocking_wall_for_shot", "compute_damage", "compute_defense",
    "compute_impact_damage_dice", "gate_ranged_attack", "has_line_of_sight",
    "range_is_known_for", "range_penalty", "ranged_reach_m", "reaches_at_range",
    # Rules configuration
    "CombatTemplate", "RAW_SUPERHEROIC",
    # Terrain durability, 6E2 p171
    "OBJECT_DURABILITY", "ObjectDurability",
    # The reach rule (6E2 p54)
    "ReachVerdict", "within_reach",
    # Close-and-strike composite (6E2 p34, p54)
    "MoveStrikeOutcome", "StrikePlan", "resolve_move_strike",
    # Dice
    # Serialization
    "from_dict", "to_dict",
    # The contract a viewer generates its event types from
    "json_schema",
    # Place TYPES (operations live in kirby-world)
    "AmbientConditions", "Construct", "ConstructEffect", "Hazard",
    "Furnishing",
    "HazardEffect", "Position", "Scene", "SceneBounds", "Surface", "Wall",
]
