"""``synthetic_combatant()`` — a combatant from flat stats, with no build.

PROMOTED OUT OF `tests/fixtures` 2026-09-09. It began as a migration
helper and stayed a test fixture, and then a shippable example needed it:
`enumerate_actions` refuses a flat `StatBlockCombatant` ("carries no
`hero` to read powers and skills from"), so the ONLY way to put a
combatant in a fight is a build --- and every build this project can load
needs Hero Designer's licensed template, which the repo does not ship.

That made it impossible to author a scenario anyone else could run. A
public demo of the O.K. Corral cannot use the benchmark's cast, whose
archetypes and weapons come out of the Equipment Guide; it needs nine men
written from nothing. This is how they get made.

Still a stub, and the Limitations below still hold --- it is for
scenarios and tests, not for characters anybody has paid points for.

Originally: drop-in replacement for tests that construct a flat
``Combatant`` directly.

The combatant-redesign migration deletes ``LegacyCombatant`` in step 6.
Existing tests that build a Combatant with hand-picked stats need to
migrate to a HeroCombatant. This helper keeps the same flat-keyword
constructor signature the old class had so the migration becomes a
one-line search-and-replace per file:

    Combatant(id="x", name="X", ocv=8, dcv=8, ...)
    →
    synthetic_combatant(id="x", name="X", ocv=8, dcv=8, ...)

Internally it builds a minimal LoadedHero-shaped stub whose
``characteristic_value(xmlid)`` returns the requested int values.
combat_stats() / state / the legacy-shaped read properties on
HeroCombatant all flow through correctly.

Default values mirror Combatant's defaults so partial-arg tests
(e.g. only specifying STR + STUN) work the same way.

Limitations vs. real HeroCombatant.from_build():
  - ``hero.powers`` is empty by default. If the test wants attack
    powers, pass ``attacks=[...]`` (forwarded to the synthetic
    state where the legacy Combatant.attacks list lived).
  - ``hero.skills``, ``perks``, etc. are empty. Tests that read
    these probably need a real HDC fixture.
  - ``defense_view()`` returns the legacy ``defenses=[...]`` list
    verbatim (no power-walking). Plenty for unit tests.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Any

from kirby_combat.hero_view import HeroCombatant, HeroCombatState
from kirby_combat.models import AttackPower, DefenseItem


@dataclass
class _SyntheticCharacteristic:
    """Just enough of a characteristic object for the engine to name it,
    and to price it: an Adjustment divides by the characteristic's cost per
    point (6E1 p.135), which a real build reads off its template."""

    xmlid: str
    id: str
    level_cost: float
    level_value: float


#: The 6E standard cost of each characteristic as (LVLCOST, LVLVAL) ---
#: the numbers a real build carries from its template (6E1 p.40's
#: Characteristics Table: DEX 2 per point, SPD 10, END 1 per 5, STUN 1 per
#: 2). A synthetic hero has no template to read them off, so it carries the
#: standard ones.
_STANDARD_COSTS = {
    "STR": (1.0, 1.0), "DEX": (2.0, 1.0), "CON": (1.0, 1.0),
    "INT": (1.0, 1.0), "EGO": (1.0, 1.0), "PRE": (1.0, 1.0),
    "OCV": (5.0, 1.0), "DCV": (5.0, 1.0), "OMCV": (3.0, 1.0), "DMCV": (3.0, 1.0),
    "SPD": (10.0, 1.0), "PD": (1.0, 1.0), "ED": (1.0, 1.0), "REC": (1.0, 1.0),
    "END": (1.0, 5.0), "BODY": (1.0, 1.0), "STUN": (1.0, 2.0),
    "RUNNING": (1.0, 1.0), "SWIMMING": (1.0, 2.0), "LEAPING": (1.0, 2.0),
}


class _SyntheticHero:
    """Minimal LoadedHero stand-in for tests.

    Implements the slice of the HD model that ``hero_view._compute_stats_from_hero``
    + the legacy-shaped read properties consume:
      - ``.name``, ``.template_name``
      - ``.characteristic_value(xmlid)`` returns from a fixed dict
      - ``.temporal_characteristic(xmlid, ctx)`` returns the same fixed
        value — synthetic heroes carry no conditional purchases, so the
        activation context never changes the result
      - ``.powers`` is an empty list (or a list of pre-built attack
        records the test wants surfaced via the ``attacks`` legacy field)
      - ``.skills`` / ``.perks`` / ``.talents`` / ``.complications``
        empty lists (tests that need richer data should use a real HDC fixture)
    """

    def __init__(
        self,
        *,
        name: str,
        char_values: dict[str, int],
    ) -> None:
        self.name = name
        self.template_name = "synthetic.Test.hdt"
        self._char_values = char_values
        self.powers: list = []
        self.skills: list = []
        self.perks: list = []
        self.talents: list = []
        self.complications: list = []
        self.equipment: list = []
        # THE CHARACTERISTICS NEED IDS. `str_strike_view` builds the bare
        # Strike's `source_id` from the STR characteristic object's `id`,
        # and `_power_action_id` REFUSES to name a view with no id ---
        # "identity is an id", the rule that stopped 630 corpus objects
        # sharing a token. Without them, enumerating for any synthetic
        # fighter who has no weapon raises, which blocked three separate
        # legitimate tests before it was worth fixing here.
        self.characteristics = [
            _SyntheticCharacteristic(
                xmlid=x, id=f"synthetic-{x.lower()}",
                level_cost=_STANDARD_COSTS[x][0], level_value=_STANDARD_COSTS[x][1],
            )
            for x in sorted(char_values)
        ]

    def characteristic_value(self, xmlid: str) -> int:
        return self._char_values.get(xmlid.upper(), 0)

    def temporal_characteristic(self, xmlid: str, ctx: Any = None) -> int:
        """No synthetic hero carries a conditional (Hero-ID-limited)
        purchase, so the temporal value is always the base value
        regardless of ``ctx``."""
        return self.characteristic_value(xmlid)


@dataclasses.dataclass
class _SyntheticCombatant(HeroCombatant):
    """HeroCombatant subclass that lets tests preserve the flat
    ``attacks`` / ``defenses`` / ``is_npc`` / ``is_mentalist`` lists that
    legacy ``Combatant`` had as fields.

    The base HeroCombatant computes ``attacks`` and ``defenses`` from
    ``hero.powers``; for synthetic tests we want the test to specify them
    directly so the resolution layer sees exactly what the test constructed.

    THESE ARE REAL DATACLASS FIELDS, AND THAT IS LOAD-BEARING. They were
    plain instance attributes (``sc._explicit_attacks = ...``, set after
    construction) plus a monkeypatched ``combat_stats`` closure until
    2026-09-06. ``dataclasses.replace`` rebuilds through ``__init__`` and
    carries FIELDS ONLY, so every one of them was silently dropped the
    moment the engine replaced a combatant --- which it does on any vitals
    change. Measured against the then-current code::

        c = synthetic_combatant(..., rpd=7, attacks=[<one AttackPower>])
        d = _decrement_end(c, 3)          # an ordinary movement END spend
        d.attacks             -> []       (was [<AttackPower>])
        d.combat_stats().rpd  ->  0       (was 7)

    So a synthetic combatant that moved, or took its free Post-Segment-12
    Recovery, came out the other side with no attacks and no resistant
    defenses. No test caught it because none asserted on those AFTER a
    vitals change --- until damage application put a replace on the attack
    path, where the target's own attacks and defenses plainly still matter.

    Overriding ``__replace__`` does NOT fix this: ``dataclasses.replace``
    calls its own ``_replace`` rather than dispatching to the class's
    ``__replace__``, so the hook never fires. Fields are the fix.

    ``knockback_resistance`` is a dataclass field on the base
    ``HeroCombatant`` (not a property), so it is set via the constructor
    directly and inherited as-is.
    """

    _explicit_attacks: list = dataclasses.field(default_factory=list)
    _explicit_defenses: list = dataclasses.field(default_factory=list)
    _explicit_csls: list = dataclasses.field(default_factory=list)
    _explicit_is_npc: bool = False
    _explicit_is_mentalist: bool = False
    #: Resistant/mental/special defenses the caller asked for. The base
    #: ``_compute_stats_from_hero`` returns 0 for all of these because a
    #: synthetic hero has no defense powers to derive them from, so
    #: ``combat_stats`` below layers the requested values back on.
    _ov_rpd: int = 0
    _ov_red: int = 0
    _ov_md: int = 0
    _ov_power_defense: int = 0
    _ov_flash_defense: int = 0

    @property
    def attacks(self) -> list[AttackPower]:
        # An Aid or Drain on a power's dice reaches a synthetic fighter's
        # attacks exactly as it reaches a built one's.
        from kirby_combat.hero_view import _with_adjusted_dice

        return _with_adjusted_dice(self._explicit_attacks, self.state.adjusted_dice,
                                   self.state.doubling)

    def defense_view(self) -> list[DefenseItem]:
        """The caller's explicit list.

        Overriding `defense_view` rather than the `defenses` property, which
        is what this used to do: the base `defenses` IS `defense_view()`, so
        shadowing only the property left a synthetic combatant answering
        `[Vest]` through one door and `[]` through the other. Found by the
        rebuilt-combatant gate, which reads both.
        """
        return self._explicit_defenses

    @property
    def is_npc(self) -> bool:
        return self._explicit_is_npc

    @property
    def is_mentalist(self) -> bool:
        return self._explicit_is_mentalist

    @property
    def csls(self) -> list:
        """The caller's explicit allocation, or the build's levels.

        Unlike `attacks` and `defenses`, this does NOT shadow the base
        property unconditionally. `HeroCombatant.csls` reads COMBAT_LEVELS
        off `hero.skills` (6E1 p.70), which a synthetic hero can now carry,
        and returning `[]` over the top of it would have made this stub the
        one combatant shape in the engine for which the build's levels
        never reach a roll -- reproducing, inside the fixture, the exact
        defect the build wiring was written to close.

        An explicit list still wins, because a caller passing one has made
        p.70's per-Phase assignment itself and the build cannot know it.
        """
        return self._explicit_csls or super().csls

    def combat_stats(self):
        """Base stats with the caller's requested defenses layered on.

        Replaces a per-instance monkeypatch (``sc.combat_stats =
        _patched_combat_stats``) that, being an instance attribute rather
        than a field, did not survive ``dataclasses.replace`` --- see the
        class docstring.
        """
        s = super().combat_stats()
        s.rpd = self._ov_rpd
        s.red = self._ov_red
        s.md = self._ov_md
        s.power_defense = self._ov_power_defense
        s.flash_defense = self._ov_flash_defense
        return s


@dataclasses.dataclass
class _SyntheticSkill:
    """The two fields `hero_view.skill_roll_value` actually reads.

    Deliberately not a kirby-cost `Skill`: constructing one needs the
    licensed Hero Designer template, and the whole point of this module
    is a combatant that can be built without it.
    """

    xmlid: str
    roll_value: int = 0
    name: str = ""
    #: COMBAT_LEVELS carries a count and an OPTIONID rather than a roll --
    #: `hero_view.csls` reads these two, `skill_roll_value` reads the one
    #: above, and a stub that can only express a roll cannot make a
    #: character with Combat Skill Levels at all (6E1 p.70).
    levels: int = 0
    option_id: str = ""
    input: str = ""

    def __post_init__(self) -> None:
        self.name = self.name or self.xmlid.replace("_", " ").title()


def synthetic_combatant(
    *,
    id: str,
    name: str,
    ocv: int = 3,
    dcv: int = 3,
    omcv: int = 3,
    dmcv: int = 3,
    spd: int = 2,
    dex: int = 10,
    ego: int = 10,
    int_: int = 10,
    str_: int = 10,
    con: int = 10,
    pre: int = 10,
    rec: int = 4,
    pd: int = 2,
    ed: int = 2,
    rpd: int = 0,
    red: int = 0,
    md: int = 0,
    power_defense: int = 0,
    flash_defense: int = 0,
    max_stun: int = 20,
    max_body: int = 10,
    max_end: int = 20,
    current_stun: int | None = None,
    current_body: int | None = None,
    current_end: int | None = None,
    #: 6E1 p.41: base Running is 12m. Absent until 2026-09-06, which
    #: gave every synthetic combatant RUNNING 0 -- a person who cannot
    #: walk -- so no movement was ever enumerable for one, with or
    #: without a Scene.
    running: int = 12,
    side=None,
    attacks: list[AttackPower] | None = None,
    defenses: list[DefenseItem] | None = None,
    csls: list[Any] | None = None,
    is_mentalist: bool = False,
    is_npc: bool = False,
    minor_hits: int | None = None,
    squad: str | None = None,
    knockback_resistance: int = 0,
    skills: dict[str, int] | None = None,
    combat_levels: list[tuple[int, str, str]] | None = None,
) -> _SyntheticCombatant:
    """Construct a HeroCombatant with the same flat kwargs that the
    pre-migration Combatant dataclass accepted.

    Tests that did:
        c = Combatant(id="x", name="X", ocv=8, ...)

    migrate one-line to:
        c = synthetic_combatant(id="x", name="X", ocv=8, ...)
    """
    char_values = {
        "OCV": ocv, "DCV": dcv, "OMCV": omcv, "DMCV": dmcv,
        "SPD": spd, "DEX": dex, "EGO": ego, "INT": int_, "STR": str_,
        "CON": con, "PRE": pre, "REC": rec,
        "PD": pd, "ED": ed,
        "STUN": max_stun, "BODY": max_body, "END": max_end,
        "RUNNING": running,
        # rPD / rED / MD / POWD / FLASHD aren't characteristics in 6E
        # — they come from powers. _compute_stats_from_hero walks
        # hero.powers to total them. Since synthetic has no powers,
        # we override below by constructing the state directly with
        # the wanted defenses already in the explicit list.
    }
    hero = _SyntheticHero(name=name, char_values=char_values)

    # SKILLS, as ``{xmlid: roll target}``. `hero_view.skill_roll_value`
    # reads `hero.skills` for an `.xmlid` and a numeric `.roll_value` --
    # it is how STEALTH reaches a perception contest and how PARAMEDICS
    # reaches 6E2 p.107's stabilize roll -- and a synthetic hero had an
    # empty list with no way to fill it. So an authored cast could not
    # own a skill at all, which is a real limit on what this file was
    # built to make shippable, not a test convenience.
    for xmlid, roll in (skills or {}).items():
        hero.skills.append(_SyntheticSkill(xmlid=xmlid, roll_value=int(roll)))

    # COMBAT SKILL LEVELS, as ``(levels, option, named attacks)`` triples --
    # 6E1 p.70's count, its breadth (SINGLE / TIGHT / BROAD / HTH / RANGED /
    # ALL) and, for the three narrow breadths, the attacks it names. Written
    # onto `hero.skills` rather than handed to `csls=` on purpose: this
    # exercises the BUILD path `hero_view.csls` reads, where the levels of
    # every real character come from, and `csls=` overrides that path
    # entirely.
    for levels, option, named in (combat_levels or []):
        hero.skills.append(_SyntheticSkill(
            xmlid="COMBAT_LEVELS", levels=int(levels),
            option_id=str(option), input=str(named),
        ))

    state = HeroCombatState(
        current_stun=current_stun if current_stun is not None else max_stun,
        current_body=current_body if current_body is not None else max_body,
        current_end=current_end if current_end is not None else max_end,
    )

    return _SyntheticCombatant(
        id=id,
        hero=hero,  # type: ignore[arg-type]  # quacks like LoadedHero
        state=state,
        knockback_resistance=int(knockback_resistance),
        side=side,
        minor_hits=minor_hits,
        squad=squad,
        # Flat-Combatant explicit lists/flags, and the defenses the base
        # `_compute_stats_from_hero` cannot derive (a synthetic hero owns no
        # defense powers). All are real fields so they survive the
        # `dataclasses.replace` the engine performs on every vitals change --
        # see _SyntheticCombatant's docstring for the defect that caused.
        _explicit_attacks=list(attacks or []),
        _explicit_defenses=list(defenses or []),
        _explicit_csls=list(csls or []),
        _explicit_is_npc=bool(is_npc),
        _explicit_is_mentalist=bool(is_mentalist),
        _ov_rpd=rpd,
        _ov_red=red,
        _ov_md=md,
        _ov_power_defense=power_defense,
        _ov_flash_defense=flash_defense,
    )
