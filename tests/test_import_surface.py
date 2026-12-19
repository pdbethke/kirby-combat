"""The engine's IMPORT SURFACE — the names it exposes, and its contract.

**"Import surface", not "public API".** In this platform "API" means the
HTTP service (`kirby-api`); this is a library contract about which Python
names a consumer may rely on. See
`kirby/docs/superpowers/specs/2026-08-27-kirby-owns-its-vocabulary-design.md`
§4a.

`__all__` is the supported surface. Anything in it is versioned and may not
move or vanish without a deliberate decision; anything NOT in it is internal
and may be reorganised freely.

**Why this file exists.** Measured 2026-08-28: `__all__` held THREE names
(`Campaign`, `Encounter`, `World`) while kirby-api imported **69 names from
30 modules**, nearly all two or three levels deep — plus five underscore-
prefixed privates. The published surface was 3 and the real coupling surface
was 74, none of which anyone chose. The consequence was that any internal
refactor became a cross-repo break, and every private a consumer reached had
quietly frozen.

`REQUIRED_BY_CONSUMERS` below is that measured list, minus the place and
geometry names bound for `kirby-world`. It is not a wish list: every name in
it is one a real consumer imports today. The test that it is a subset of
`__all__` is what stops the front door drifting behind the walls again.
"""

import importlib

import kirby_combat


#: Names a consumer must be able to reach from the top level. Measured from
#: kirby-api 2026-08-28 by AST, not by grep -- multi-line parenthesised
#: imports hid a third of it from the first pass.
REQUIRED_BY_CONSUMERS = {
    # Building and resolving an attack
    "AttackInput", "AttackPower", "DiceValues", "Combatant", "resolve_attack",
    "StrikeAction", "RangedAttackAction",
    # Combatants and their views
    "HeroCombatant", "HeroCombatState", "ObjectCombatant", "Vehicle",
    # Maneuvers
    "AreaOfEffect", "Block", "BlockResult", "Grab", "MoveBy", "MoveThrough",
    "MultipleAttack", "Throw", "resolve_object_throw",
    "modifiers_for_maneuver_view",
    # The session and its log
    "CombatSession", "apply_event", "CombatEvent", "Timeline",
    "build_acting_order_for_segment",
    "AbortDeclared", "ActionDeclared", "ActionResolved", "SegmentAdvanced",
    "EnvironmentalTriggered", "GMOverride", "HeldActionDeclared",
    "HeldActionReleased", "MovementResolved",
    "make_author_combatant", "make_author_engine", "make_author_gm",
    # The event registry a recorder reads instead of re-deriving it. kirby-api
    # imported the PRIVATE `_BaseEvent` to learn the base fields and walked the
    # events module itself to find the kinds -- which is why it had to pin this
    # engine EXACTLY, and why it sat on 0.18.5 while 0.19/0.20 shipped.
    "BaseEvent", "EVENT_KINDS",
    # Perception and senses
    "perceive", "per_roll_target", "flash_groups", "darkness_groups",
    "darkness_personal_immunity", "disbelieve_image", "is_surprised",
    # Presence Attacks
    "base_pre_dice", "resolve_presence_attack",
    # Resolution helpers
    "compute_damage", "compute_defense",
    "compute_impact_damage_dice", "ImpactTarget",
    "apply_attack_to_construct", "apply_autofire_to_construct",
    "has_line_of_sight", "gate_ranged_attack", "blocking_wall_for_shot",
    "range_penalty",
    # Rules configuration
    "CombatTemplate", "RAW_SUPERHEROIC",
    # Terrain durability, 6E2 p171 -- the importer and kirby-api both need it
    "OBJECT_DURABILITY", "ObjectDurability",
    # The setting hierarchy
    "Campaign", "World", "Encounter",
    # NO dice. `RandomRoller`, `DiceRoller` and `FakeRoller` were on this
    # surface until 0.10.0 and now live in the `kirby-dice` package, which
    # consumers import directly. Deliberately not re-exported: a second name
    # for one thing is how a consumer ends up depending on the wrong repo.
    # Serialization
    "to_dict", "from_dict",
    # The generated contract: a viewer generates its event types from the
    # engine's own schema and checks its fold — position, conditions and
    # perception included — against the engine's own view.
    "json_schema", "state_view",
    "SessionStateView", "CombatantStateView", "PositionView",
    # What kirby-api's fight harness had to invent because the engine had no
    # public door for it (plan 3, Task 2): capture, the answer tape and the
    # split view. The campaign service steps fights through these.
    "capture_situation", "capture_question",
    "AnswerTape", "TapedAnswer", "TapeDiverged",
    "split_view", "SplitView", "SplitSlotView", "SplitStepView", "SplitPresetView",
    "UnpricedSlot",
}


def test_all_is_declared_and_substantial():
    assert hasattr(kirby_combat, "__all__")
    assert len(kirby_combat.__all__) >= len(REQUIRED_BY_CONSUMERS)


def test_all_has_no_duplicates():
    assert len(kirby_combat.__all__) == len(set(kirby_combat.__all__))


def test_every_exported_name_actually_resolves():
    """An `__all__` entry that does not import is worse than no entry: it
    passes review and fails at `from kirby_combat import *`."""
    missing = [n for n in kirby_combat.__all__ if not hasattr(kirby_combat, n)]
    assert missing == [], f"declared but not importable: {missing}"


def test_the_measured_consumer_surface_is_covered():
    """The whole point. If this fails, a real consumer has to reach past the
    front door for the name it names."""
    missing = sorted(REQUIRED_BY_CONSUMERS - set(kirby_combat.__all__))
    assert missing == [], f"consumers need these but they are not exported: {missing}"


def test_no_private_name_is_exported():
    """A leading underscore in the import surface is a contradiction. The
    five privates kirby-api reaches for are a real gap, but the answer is a
    deliberate public function, never re-exporting the private."""
    private = [n for n in kirby_combat.__all__ if n.startswith("_")]
    assert private == [], f"private names in the import surface: {private}"


def test_star_import_gives_exactly_the_surface():
    ns: dict = {}
    exec("from kirby_combat import *", ns)  # noqa: S102 — that is the thing under test
    got = {k for k in ns if not k.startswith("__")}
    assert got == set(kirby_combat.__all__)


def test_place_and_geometry_operations_are_not_the_combat_surface():
    """Geometry belongs to the world, not the fight (see
    `2026-08-28-kirby-world-module-design.md`). The TYPES combat's own
    signatures take (Scene, Position) are exported because a caller cannot
    build an attack without them; the world OPERATIONS are not.

    This test is what stops the world's surface being absorbed into combat's
    before the split happens.
    """
    world_operations = {
        "movement_reach", "nearest_visible_point", "nearest_hidden_point",
        "compute_cover_level", "cover_ocv_modifier", "resolve_fall",
        "is_supported_at", "point_in_polygon_xy", "segments_intersect_xy",
        "segment_intersection_xy", "wall_height_blocks", "mode_requires_support",
        "resolve_construct_effect", "constructs_containing",
    }
    leaked = world_operations & set(kirby_combat.__all__)
    assert leaked == set(), f"world operations exported from combat: {sorted(leaked)}"


def test_enumeration_is_part_of_the_public_surface():
    """The engine can be asked what a combatant may legally do.

    This is the point of the carve-out: before it, `enumerate_actions` lived
    in the web wrapper, so the engine could not answer its own rules question
    and no fight could be driven without a database behind it.
    """
    assert "enumerate_actions" in kirby_combat.__all__
    assert "LegalAction" in kirby_combat.__all__
    assert kirby_combat.enumerate_actions is not None
    # A menu with no session, no scene and no enemies is still a legal
    # position -- the defensive offers remain.
    assert callable(kirby_combat.enumerate_actions)


def test_role_and_tactics_are_part_of_the_public_surface():
    """The engine can say what kind of combatant this is, and what to try.

    Enumeration answered "what is legal". This answers "who is choosing" and
    "what does the book advise" -- and the classification is load-bearing:
    abort-readiness gates a brawler OFF at or above 50% STUN, so a martial
    artist misread as a brawler eats hits instead of aborting.
    """
    for name in ("classify_role", "tactics_for", "Tactic", "Basis"):
        assert name in kirby_combat.__all__, name
    assert kirby_combat.classify_role is not None


def test_deep_imports_still_work():
    """This change is ADDITIVE. Nothing is hidden, nothing is renamed, and no
    existing consumer breaks -- kirby-api is deliberately not being migrated.
    """
    for path in ("kirby_combat.scene.geometry",
                 "kirby_combat.session.events",
                 "kirby_combat.resolution.damage",
                 "kirby_combat.actions.reactive.block"):
        assert importlib.import_module(path) is not None


#: Exported, but never shown in `examples/` — the engine does not demonstrate
#: these as part of how it is meant to be used. Measured 2026-08-28: 19 of 80.
#:
#: Two different problems wear this label, and the set does not distinguish
#: them because the remedy is the same either way (look at it and decide):
#:
#: * **Symptoms.** `compute_impact_damage_dice`,
#:   `range_penalty`, `apply_attack_to_construct`, `apply_autofire_to_construct`,
#:   `gate_ranged_attack`, `has_line_of_sight`, `blocking_wall_for_shot` are
#:   resolution internals exported ONLY because kirby-api reaches for them. A
#:   well-behaved consumer calls `resolve_attack` and reads the result; it does
#:   not compute the damage itself. When the carve-out moves that rules math
#:   into this engine, ask again whether anything still needs them in public.
#: * **Gaps.** `to_dict` / `from_dict`, `make_author_gm`, `disbelieve_image`,
#:   `per_roll_target` and the sense-group readers are plausibly legitimate
#:   import surface that simply has no worked example yet. The fix there is to
#:   write one.
UNDEMONSTRATED = {
    # symptoms of rules math in the wrong repo
    "compute_impact_damage_dice", "range_penalty",
    "apply_attack_to_construct", "apply_autofire_to_construct",
    "gate_ranged_attack", "has_line_of_sight", "blocking_wall_for_shot",
    # gaps in the engine's own demonstrations
    "darkness_groups", "darkness_personal_immunity", "disbelieve_image",
    "flash_groups", "from_dict", "is_surprised", "make_author_gm",
    "modifiers_for_maneuver_view", "per_roll_target", "resolve_object_throw",
    "to_dict",
    # Added 2026-08-28 with the Presence-effects work. `effect_for_tier` is a
    # small lookup helper; the headline API is `PresenceEffects.apply`, which
    # is a class and therefore exempt from this check. A worked example for
    # the whole Presence ladder is OWED and would remove this entry.
    "effect_for_tier",
    # Added 0.39.0 with GM rulings. A worked example needs a fighter whose
    # build carries HD ids (a power ruling names one, and Self-Contained
    # Breathing is read off the build), and examples/ run without the
    # maintainer's corpus; the stat blocks they use have no build. OWED:
    # an example on a build doc the package can ship.
    "closed_routes", "rulings_for", "state_rulings",
    # Added 0.48.0 with Deadly Blow. The same reason: a Talent is read off a
    # build, and the examples' stat blocks have none. OWED with it.
    "dc_talent_notes", "state_deadly_blow",
    # Added 0.44.0 (batch B item 6): a rule predicate re-exported so a seat,
    # which may not import `resolution`, asks the engine's own Reduced By
    # Range test (6E1 p.388) instead of mirroring it. The engine's examples
    # never need to ask it: `enumerate_actions` does, inside the menu.
    "range_is_known_for",
    # Added 0.44.0 (fix round 1, I1-I3): the one reading of ranged reach,
    # so a seat never gates on `range_m` (0.0 for Line Of Sight, 6E1
    # p.344). The examples never ask: the engine's readers do.
    "ranged_reach_m", "reaches_at_range",
}


def _undemonstrated_now() -> set[str]:
    import pathlib as _p
    corpus = " ".join(
        f.read_text() for f in (_p.Path(__file__).parent.parent / "examples").glob("*.py")
    )
    # Types and classes are NAMED in signatures rather than called, so a
    # capitalised export needs no example to justify itself.
    callables = {n for n in kirby_combat.__all__ if n[:1].islower()}
    return {n for n in callables if n not in corpus}


def test_the_undemonstrated_set_never_grows():
    """A RATCHET, not a snapshot.

    The engine's import surface was derived from what kirby-api imports —
    the right way to find the names people need, and the wrong way to decide
    what the engine should VOUCH for, since kirby-api is a consumer we have
    already agreed is architecturally wrong. This test is the guard against
    that surface quietly becoming "whatever a mistaken consumer happened to
    import".

    Adding a NEW export with no example fails here. Writing an example for an
    existing one is rewarded by the sibling test below. The only way through
    is to demonstrate the thing or to argue it off the list deliberately.
    """
    grew = sorted(_undemonstrated_now() - UNDEMONSTRATED)
    assert grew == [], (
        "new exports with no example in examples/ — demonstrate them, or add "
        f"them to UNDEMONSTRATED with a reason: {grew}"
    )


def test_the_undemonstrated_set_is_not_stale():
    """The other half of the ratchet: once something IS demonstrated, it must
    leave the list, or the list stops meaning anything."""
    stale = sorted(UNDEMONSTRATED - _undemonstrated_now())
    assert stale == [], (
        "these are demonstrated in examples/ now — remove them from "
        f"UNDEMONSTRATED: {stale}"
    )


def test_the_event_registry_is_on_the_front_door():
    """A recorder maps the base fields to columns and looks a row's kind up.
    Both come from here, so no consumer walks `session.events` or reaches a
    private to do it."""
    import dataclasses

    from kirby_combat import EVENT_KINDS, BaseEvent
    from kirby_combat.session import events

    assert {f.name for f in dataclasses.fields(BaseEvent)} == {
        "id", "session_id", "sequence", "timestamp", "author",
    }
    assert EVENT_KINDS, "an empty registry would read every row as unknown"
    assert all(issubclass(cls, BaseEvent) for cls in EVENT_KINDS.values())
    assert not hasattr(events, "_BaseEvent"), (
        "the private name is gone, not aliased: a second name for one thing "
        "is how a consumer goes on depending on the wrong one"
    )


def test_range_is_known_for_is_on_the_surface():
    """A seat may not import `kirby_combat.resolution` (kirby-ai's
    `test_no_rules_here`), so the rule predicate it needs to tell whether
    a Reduced By Range offer can be resolved (6E1 p.388) is re-exported,
    the same function the engine itself asks."""
    import kirby_combat
    from kirby_combat.resolution.reduced_by_range import range_is_known_for

    assert "range_is_known_for" in kirby_combat.__all__
    assert kirby_combat.range_is_known_for is range_is_known_for


def test_the_one_reading_of_ranged_reach_is_on_the_surface():
    import kirby_combat
    from kirby_combat.actions.reach import ranged_reach_m, reaches_at_range

    assert kirby_combat.ranged_reach_m is ranged_reach_m
    assert kirby_combat.reaches_at_range is reaches_at_range


def test_the_fight_terms_gear_and_doubling_types_are_on_the_surface():
    """``FightTerms.gear`` and ``FightTerms.doubling`` are kirby-cost's
    `GearEconomy` and `Doubling`. A consumer that stores or states the terms
    (kirby-campaign's log, the campaign service) names them from here, the
    same class, never a copy: kirby-campaign may not import kirby-cost."""
    import kirby_combat
    from kirby_combat import ending
    from kirby_cost.builder import GearEconomy
    from kirby_cost.engine.damage import Doubling

    for name, cls in (("GearEconomy", GearEconomy), ("Doubling", Doubling)):
        assert name in kirby_combat.__all__ and name in ending.__all__
        assert getattr(kirby_combat, name) is cls
        assert getattr(ending, name) is cls


def test_the_status_and_reaction_vocabularies_are_on_the_surface():
    """A store CHECKs its columns from these (the campaign service's
    combat tables), so they are named from the front door."""
    import kirby_combat
    from kirby_combat.loop.chooser import OutOfTurnReason
    from kirby_combat.loop.reactions import Reaction
    from kirby_combat.session.combat_session import SessionStatus

    for name, cls in (("SessionStatus", SessionStatus), ("Reaction", Reaction),
                      ("OutOfTurnReason", OutOfTurnReason)):
        assert name in kirby_combat.__all__
        assert getattr(kirby_combat, name) is cls
