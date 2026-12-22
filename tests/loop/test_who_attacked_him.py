"""Who last made an attack on a man --- read off the record.

A player's Held Action order can name its target as "whoever attacks Lady
Blue". The engine is the one reader of the record (`threat.harm_witnessed`
joins `ActionDeclared` to `ActionResolved` the same way), so the answer is
here: the last combatant whose attack roll was made against her.
"""
from __future__ import annotations

from fixtures.terms import terms_stated

from conftest import encounter_of, fighter  # tests/loop/conftest.py
from kirby_combat.loop import run_guarded_phase
from kirby_combat.side import Side
from kirby_combat.squads import KEEP_ORDERS
from kirby_combat.threat import last_attacker_of
from kirby_dice import RandomRoller

HEROES, VILLAINS = Side.named("heroes"), Side.named("villains")


class ShootAt:
    """Each man on his own Phase shoots the named target; nobody Aborts."""

    def __init__(self, targets):
        self.targets = targets

    def give_orders(self, page):
        return KEEP_ORDERS

    def choose(self, situation):
        if situation.out_of_turn is not None:
            return situation.menu[0].action_id
        want = self.targets.get(situation.actor.id)
        for offer in situation.menu:
            if offer.kind == "attack" and offer.target_id == want:
                return offer.action_id
        return situation.menu[0].action_id


def test_nobody_has_attacked_her_yet():
    enc = encounter_of(fighter("blue", side=HEROES), fighter("brute", side=VILLAINS))
    assert last_attacker_of(enc.sessions[0], "blue") is None


def test_the_man_who_shot_her_is_named():
    enc = encounter_of(fighter("brute", side=VILLAINS, dex=30),
                       fighter("blue", side=HEROES, dex=10))
    result = run_guarded_phase(enc, ShootAt({"brute": "blue"}), roller=RandomRoller(seed=3),
                               on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)
    assert result.actor_id == "brute"
    assert last_attacker_of(result.session, "blue") == "brute"
    # She attacked nobody, so nobody is named for him.
    assert last_attacker_of(result.session, "brute") is None


def test_the_latest_attacker_is_named():
    enc = encounter_of(fighter("brute", side=VILLAINS, dex=30),
                       fighter("sniper", side=VILLAINS, dex=20),
                       fighter("blue", side=HEROES, dex=10))
    chooser = ShootAt({"brute": "blue", "sniper": "blue"})
    first = run_guarded_phase(enc, chooser, roller=RandomRoller(seed=3), on_unresolvable="raise",
                              guards=OUT_OF_REACH, campaign=None)
    second = run_guarded_phase(first.encounter, chooser, roller=RandomRoller(seed=4),
                               on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)
    assert [first.actor_id, second.actor_id] == ["brute", "sniper"]
    assert last_attacker_of(second.session, "blue") == "sniper"


# ── perception governs it ────────────────────────────────────────────────────
#
# Peter's standing requirement: perception GOVERNS combat, and a fighter may
# not act on what he could not perceive (anti-metagaming). "Whoever attacks
# the hero" is therefore the last attacker of the hero THAT HE CAN
# PERCEIVE, judged with the engine's own door (`concealment.perceives`,
# with the menu's Mind Scan locks) from where he stands. If the man who
# last attacked her is imperceptible to him, the answer is None --- never
# an earlier attacker he happened to see.

from kirby_combat.scene.scene import AmbientConditions, Position, Scene, SceneBounds
from kirby_combat.encounter import Encounter
from kirby_combat.session.combat_session import CombatSession
from kirby_combat.template import CombatTemplate
from kirby_combat.threat import last_attacker_perceived
from tests.guards import OUT_OF_REACH


class _Invisibility:
    xmlid = "INVISIBILITY"
    name = alias = "Invisibility"
    id = "inv"
    option_id = None
    assigned_adders: list = []
    #: Persistent (6E1 p.128: "on at all times"), so it is on without being
    #: switched on: `switched_powers.is_on`. An unswitched, non-Persistent
    #: Invisibility hides nobody since 2026-11-15.
    assigned_modifiers: list = [type("_Persistent", (), {"xmlid": "PERSISTENT"})()]
    sub_powers: list = []
    levels = 0


def _field(*people):
    spots = {"blue": (0, 0, 0), "h": (6, 0, 0), "brute": (20, 0, 0), "sniper": (20, 10, 0)}
    scene = Scene(
        id="field", name="field", bounds=SceneBounds(-50, -50, 0, 80, 80, 20),
        surfaces=[], walls=[], hazards=[], ambient=AmbientConditions(light_level=4),
        combatant_positions={p.id: Position(*spots[p.id]) for p in people},
    )
    session = terms_stated(CombatSession.create(
        id="s", combatants=list(people), scene=scene,
        template=CombatTemplate.default_6e_superheroic(),
        dice_roller=RandomRoller(seed=3),
    ).start())
    return Encounter(id="e", turn=1, segment=12, sessions=[session])


def _slow_ogre():
    """The Invisible Brute at DEX 20, so a DEX 30 man acts before him."""
    brute = fighter("brute", side=VILLAINS, dex=20)
    brute.hero.powers.append(_Invisibility())
    return brute


def _ogre(invisible):
    brute = fighter("brute", side=VILLAINS, dex=30)
    if invisible:
        brute.hero.powers.append(_Invisibility())
    return brute


def test_a_visible_attacker_is_named_for_the_man_who_sees_him():
    enc = _field(_ogre(False), fighter("blue", side=HEROES, dex=10),
                 fighter("h", side=HEROES, dex=5))
    result = run_guarded_phase(enc, ShootAt({"brute": "blue"}), roller=RandomRoller(seed=3),
                               on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)
    assert last_attacker_perceived(result.session, "blue", observer_id="h") == "brute"


def test_an_invisible_attacker_is_named_for_nobody_who_cannot_see_him():
    enc = _field(_ogre(True), fighter("blue", side=HEROES, dex=10),
                 fighter("h", side=HEROES, dex=5))
    result = run_guarded_phase(enc, ShootAt({"brute": "blue"}), roller=RandomRoller(seed=3),
                               on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)
    # The record knows who it was ...
    assert last_attacker_of(result.session, "blue") == "brute"
    # ... and h, who cannot perceive him, is told nobody.
    assert last_attacker_perceived(result.session, "blue", observer_id="h") is None


def test_no_fallback_to_an_earlier_attacker_he_did_see():
    """Sniper (visible, DEX 30) shoots the hero, then the Invisible Brute
    (DEX 20). The last attacker is Brute, whom h cannot perceive: the answer
    is None, not Sniper."""
    sniper = fighter("sniper", side=VILLAINS, dex=30)
    enc = _field(sniper, _slow_ogre(), fighter("blue", side=HEROES, dex=10),
                 fighter("h", side=HEROES, dex=5))
    chooser = ShootAt({"brute": "blue", "sniper": "blue"})
    first = run_guarded_phase(enc, chooser, roller=RandomRoller(seed=3), on_unresolvable="raise",
                              guards=OUT_OF_REACH, campaign=None)
    second = run_guarded_phase(first.encounter, chooser, roller=RandomRoller(seed=4),
                               on_unresolvable="raise", guards=OUT_OF_REACH, campaign=None)
    assert [first.actor_id, second.actor_id] == ["sniper", "brute"]
    assert last_attacker_of(second.session, "blue") == "brute"
    assert last_attacker_perceived(second.session, "blue", observer_id="h") is None


# --- The read agrees with his menu, and rolls nothing (final review I1) ----
#
# `last_attacker_perceived` used to call `concealment.perceives` with a roller
# of its own, so a standing order re-rolled the Fringe PER roll his Phase had
# already made: one question, two answers in one Phase, and an unrecorded draw
# on the fight's dice. It now reads `sight.Sight`, the menu's own answer:
# the roll made at the top of his Phase (6E2 p.125), recorded as
# `PerceptionRolled`, replayed, never re-rolled.

class _Counting:
    """The fight's dice, counted, so a test can see a read draws none."""

    def __init__(self, seed):
        self.inner = RandomRoller(seed=seed)
        self.draws = 0

    def roll_dice(self, count, sides):
        self.draws += 1
        return self.inner.roll_dice(count, sides)

    def roll(self, *args, **kwargs):
        self.draws += 1
        return self.inner.roll(*args, **kwargs)


class _AskAtHisPhase(ShootAt):
    """The brute shoots blue; at h's own Phase it notes what his menu offers
    against the brute and what the attacker_of read says, and whether the read
    drew any dice."""

    def __init__(self, dice):
        super().__init__({"brute": "blue"})
        self.dice = dice
        self.seen: list[tuple[bool, str | None, str | None, int]] = []

    def choose(self, situation):
        from kirby_combat.enumeration import _MOVEMENT_ACTION_KINDS

        if situation.actor.id == "h" and situation.out_of_turn is None:
            offered = any(a.target_id == "brute" and not a.blind
                          and a.kind not in _MOVEMENT_ACTION_KINDS
                          for a in situation.menu)
            before = self.dice.draws
            read = last_attacker_perceived(situation.session, "blue", observer_id="h")
            drawn = self.dice.draws - before
            truth = last_attacker_of(situation.session, "blue")
            self.seen.append((offered, truth, read, drawn))
        return super().choose(situation)


def _fringe_field(dice):
    """The Invisible brute, with h 1 m from him: inside the Fringe, so h's
    perception of him is a PER roll (6E1 p.240)."""
    people = [_ogre(True), fighter("blue", side=HEROES, dex=10),
              fighter("h", side=HEROES, dex=5)]
    spots = {"blue": (0, 0, 0), "h": (19, 0, 0), "brute": (20, 0, 0)}
    scene = Scene(
        id="field", name="field", bounds=SceneBounds(-50, -50, 0, 80, 80, 20),
        surfaces=[], walls=[], hazards=[], ambient=AmbientConditions(light_level=4),
        combatant_positions={p.id: Position(*spots[p.id]) for p in people},
    )
    session = terms_stated(CombatSession.create(
        id="s", combatants=people, scene=scene,
        template=CombatTemplate.default_6e_superheroic(), dice_roller=dice,
    ).start())
    return Encounter(id="e", turn=1, segment=12, sessions=[session])


def test_the_attacker_of_read_agrees_with_his_menu_and_draws_no_dice():
    readings = []
    for seed in range(1, 13):
        dice = _Counting(seed)
        seat = _AskAtHisPhase(dice)
        enc = _fringe_field(dice)
        for _ in range(4):
            enc = run_guarded_phase(enc, seat, roller=dice, on_unresolvable="raise",
                                    guards=OUT_OF_REACH, campaign=None).encounter
        readings.extend(seat.seen)
    assert readings, "h never had a Phase"
    for offered, truth, read, draws in readings:
        assert draws == 0, "the read drew the fight's dice"
        if truth == "brute":
            # One question, one answer: the read names him exactly when the
            # menu offers a shot at him.
            assert (read == "brute") == offered, (offered, read)
    asked = [(o, r) for o, t, r, _ in readings if t == "brute"]
    # Both answers occur across the seeds, so the agreement is not vacuous.
    assert any(r == "brute" for _, r in asked), readings
    assert any(r is None for _, r in asked), readings
