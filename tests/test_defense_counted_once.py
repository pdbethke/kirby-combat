"""Every point of defense is counted once (6E1 p.277, 6E1 p.17).

A built character's defense Powers (Resistant Protection, and Mental, Power
and Flash Defense) are on his stat block: `combat_stats` composes them with
his natural PD/ED (`hero_view.compose_defences`), and that sheet is what
`compute_defense` totals. `defense_view` also lists each one as a
`DefenseItem`, for what the sheet cannot say (Hardened, Impenetrable). Until
0.43.0 `compute_defense` added those items' points on top of the sheet that
already held them: the total survived only because a Resistant Protection
item carries no non-resistant PD, but the resistant half was doubled and
then clamped to the total, so natural PD stopped Killing BODY; and Mental
Defense bought as a Power counted twice in full.

6E1 p.277: Resistant Protection gives resistant defense on top of the
character's PD and ED, split as he declares when he buys it. 6E1 p.17:
Normal defenses do not stop the BODY of Killing Damage; resistant ones do
(6E2 p.103-104).

Hand-built purchases only; no book items.
"""
from __future__ import annotations

import os
from dataclasses import replace

import pytest

from kirby_combat.models import AttackPower, DiceValues
from kirby_combat.resolution.damage_taken import damage_taken
from kirby_combat.resolution.defense import compute_defense
from tests.templates import PLAIN

_CHARS = ("STR", "DEX", "CON", "BODY", "STUN", "END", "SPD", "PD", "ED",
          "REC", "OCV", "DCV")


def _built(powers, equipment=()):
    """A Heroic man of base characteristics (natural PD 2, ED 2) with only
    ``powers`` and ``equipment``."""
    from kirby_cost.io.build_json import build_from_json

    from kirby_combat.hero_view import HeroCombatant
    from tests.corpus import require_template

    require_template()
    hero = build_from_json({
        "name": "t", "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0,
        "characteristics": [{"xmlid": x, "levels": 0} for x in _CHARS],
        "powers": list(powers), "skills": [], "perks": [], "talents": [],
        "martial_arts": [], "disadvantages": [], "equipment": list(equipment),
    })
    return HeroCombatant.from_build(hero, id="t")


def _rp(id_, name, *, pd, ed=0, modifiers=()):
    return {"id": id_, "xmlid": "FORCEFIELD", "name": name, "levels": pd + ed,
            "pd_levels": pd, "ed_levels": ed, "modifiers": list(modifiers)}


def _attack(*, killing=True, defense="pd", ap=0, dice=4) -> AttackPower:
    return AttackPower(
        xmlid="HKA" if killing else "HA", name="Claws", damage_dice=dice,
        half_die=False, plus_one=False,
        damage_type="mental" if defense == "mental" else (
            "killing" if killing else "normal"),
        defense_type=defense, range_m=0.0, uses_str=False, str_min=0,
        armor_piercing=ap, penetrating=0, increased_stun_mult=0,
        source_id="claws", is_ranged=False, reduced_penetration=False,
        reduced_by_range=False, weapon_reach_m=0.0, line_of_sight=False)


def test_two_resistant_protections_and_natural_pd():
    """Natural PD 2, Resistant Protection 10 PD as a Power and 8 PD worn:
    20 PD, 18 of it resistant (it read 20 and 20)."""
    man = _built([_rp("990301", "Hide", pd=10)],
                 equipment=[_rp("990302", "Suit", pd=8)])
    d = compute_defense(man, _attack())
    assert (d.total_defense, d.resistant_defense) == (20, 18)
    assert d.non_resistant_defense == 2


def test_killing_body_is_stopped_by_resistant_defense_only():
    """4d6 Killing, 14 BODY, against natural PD 2 and Resistant Protection
    6 PD: 6 stops, 8 gets through (it was 6, natural PD counted)."""
    man = _built([_rp("990303", "Hide", pd=6)])
    dice = DiceValues(damage=[2, 3, 4, 5], stun_multiplier=[5])
    template = replace(PLAIN, killing_stun_mult_base=1,
                       killing_stun_mult_fixed=None)
    taken = damage_taken(_attack(), man, dice, template, distance_m=None)
    assert taken.damage.body == 14
    assert taken.body == 14 - 6


def test_natural_pd_alone_stops_no_killing_body():
    """No resistant defense at all: the whole 14 BODY gets through."""
    man = _built([])
    dice = DiceValues(damage=[2, 3, 4, 5], stun_multiplier=[5])
    template = replace(PLAIN, killing_stun_mult_base=1,
                       killing_stun_mult_fixed=None)
    taken = damage_taken(_attack(), man, dice, template, distance_m=None)
    assert compute_defense(man, _attack()).resistant_defense == 0
    assert taken.body == 14


def test_resistant_protection_split_as_bought():
    """The item and the sheet read the one split the build declares
    (6E1 p.277): 6 PD and 4 ED, not half and half."""
    man = _built([_rp("990304", "Hide", pd=6, ed=4)])
    (item,) = man.defense_view()
    assert (item.rpd, item.red) == (6, 4)
    assert compute_defense(man, _attack(defense="ed")).resistant_defense == 4
    assert compute_defense(man, _attack()).resistant_defense == 6


@pytest.mark.parametrize("xmlid,defense", [
    ("MENTALDEFENSE", "mental"), ("POWERDEFENSE", "power"),
    ("FLASHDEFENSE", "flash"),
])
def test_a_defense_power_counts_once(xmlid, defense):
    """5 points of Mental, Power or Flash Defense bought as a Power is 5
    (it read 10)."""
    power = {"id": "990305", "xmlid": xmlid, "name": "Ward", "levels": 5}
    if xmlid == "FLASHDEFENSE":
        power["option_id"] = "SIGHTGROUP"
    man = _built([power])
    assert compute_defense(man, _attack(defense=defense)).total_defense == 5


def test_hardened_resistant_protection_still_resists_armor_piercing():
    """6E1 p.149: AP halves only what is not Hardened. Natural PD 2 halves
    to 1; Hardened Resistant Protection 6 PD stays 6."""
    man = _built([_rp("990306", "Shell", pd=6,
                      modifiers=[{"xmlid": "HARDENED"}])])
    d = compute_defense(man, _attack(ap=1))
    assert (d.total_defense, d.resistant_defense) == (7, 6)


def test_a_recorded_defense_states_whether_it_is_on_the_sheet():
    """`on_sheet` goes over the wire; an item recorded before 0.43.0, which
    lacks it, is refused like any other pre-0.43.0 record."""
    from kirby_combat.models import DefenseItem
    from kirby_combat.serialization.from_dict import FightPredates043, from_dict
    from kirby_combat.serialization.to_dict import to_dict

    item = DefenseItem(name="Hide", pd=6, rpd=6, on_sheet=True)
    assert from_dict(to_dict(item)) == item
    old = {k: v for k, v in to_dict(item).items() if k != "on_sheet"}
    with pytest.raises(FightPredates043, match="Hide"):
        from_dict(old)


# ---- Inside a Compound Power: counted once, not zero times -------------
#
# RULING R24 (controller, 2026-12-04): the stat block and `defense_view`
# read ONE walk of his purchases (`hero_view.defence_purchases`), into
# Compound Powers, Lists and framework slots alike, so what the sheet totals
# and what is marked `on_sheet` cannot disagree. 6E1 p.277 for the points.

def _compound(*parts):
    return {"id": "990401", "xmlid": "COMPOUNDPOWER", "name": "Shell",
            "levels": 0, "sub_powers": list(parts)}


def test_defense_powers_inside_a_compound_count_once():
    """Resistant Protection 6 PD and Mental Defense 5 bought as one Compound
    Power: rPD 6 over natural PD 2, MD 5 (they read 0 and 0)."""
    man = _built([_compound(
        _rp("990402", "Shell RP", pd=6),
        {"id": "990403", "xmlid": "MENTALDEFENSE", "name": "Ward", "levels": 5})])
    d = compute_defense(man, _attack())
    assert (d.total_defense, d.resistant_defense) == (8, 6)
    assert compute_defense(man, _attack(defense="mental")).total_defense == 5


@pytest.mark.parametrize("part,defense,expected", [
    (_rp("990404", "Shell RP", pd=6), "pd", (8, 6)),
    (_rp("990405", "Shell RP", pd=0, ed=4), "ed", (6, 4)),
    ({"id": "990406", "xmlid": "MENTALDEFENSE", "name": "Ward", "levels": 5},
     "mental", (5, 5)),
    ({"id": "990407", "xmlid": "POWERDEFENSE", "name": "Ward", "levels": 5},
     "power", (5, 5)),
    ({"id": "990408", "xmlid": "FLASHDEFENSE", "name": "Ward", "levels": 5,
      "option_id": "SIGHTGROUP"}, "flash", (5, 5)),
])
def test_each_defense_inside_a_compound_counts_once(part, defense, expected):
    man = _built([_compound(
        part, {"id": "990409", "xmlid": "KBRESISTANCE", "name": "Mass",
               "levels": 2})])
    d = compute_defense(man, _attack(defense=defense))
    assert (d.total_defense, d.resistant_defense) == expected


_ON_SHEET = (("rpd", "rpd"), ("red", "red"), ("md", "md"),
             ("power_defense", "power_defense"),
             ("flash_defense", "flash_defense"))


def _missing_from_sheet(man) -> dict:
    """Both directions of "each point once" for a man fresh from his build
    (no split, no Drain), with no PD or ED bought as Equipment:

    * points an `on_sheet` item claims that his stat block does not hold;
    * natural PD/ED (his stat block less the Resistant Protection and the
      Equipment PD/ED the defense walk adds to it, its terms) other than
      kirby-cost's own characteristic total, which already holds every PD/ED
      Power it counts (RULING R25, controller, 2026-12-04).
    """
    from kirby_cost.model.activation import ActivationContext

    stats = man.combat_stats()
    items = [i for i in man.defense_view() if i.on_sheet]
    out = {}
    for item_attr, stat_attr in _ON_SHEET:
        claimed = sum(getattr(i, item_attr) for i in items)
        if claimed > getattr(stats, stat_attr):
            out[stat_attr] = (claimed, getattr(stats, stat_attr))
    ctx = ActivationContext(in_hero_id=man.state.in_hero_id)
    terms = man._defence_terms_as_written()
    for xmlid, stat_attr, added in (("PD", "pd", terms.rpd + terms.pd_bonus),
                                    ("ED", "ed", terms.red + terms.ed_bonus)):
        natural = getattr(stats, stat_attr) - added
        sheet = int(man.hero.temporal_characteristic(xmlid, ctx))
        if natural != sheet:
            out[f"natural {xmlid}"] = (natural, sheet)
    return out


def test_every_on_sheet_point_is_on_the_sheet():
    man = _built([_compound(
        _rp("990410", "Shell RP", pd=6, ed=3),
        {"id": "990411", "xmlid": "MENTALDEFENSE", "name": "Ward", "levels": 5},
        {"id": "990412", "xmlid": "POWERDEFENSE", "name": "Ward", "levels": 4})],
        equipment=[_rp("990413", "Suit", pd=2)])
    assert _missing_from_sheet(man) == {}


#: A directory of .hdc files (searched recursively) to hold the same check
#: over. Local only: such a library is licensed material and never ships.
LIBRARY_ENV = "KIRBY_COMBAT_HDC_LIBRARY"


def test_every_on_sheet_point_is_on_the_sheet_across_the_library():
    """Over a library: no on-sheet point missing from the stat block, and
    no PD/ED beyond kirby-cost's own total."""
    root = os.environ.get(LIBRARY_ENV)
    if not root:
        pytest.skip(f"{LIBRARY_ENV} is not set: no .hdc library to scan")
    from kirby_cost.io.hdc_loader import HDCLoader

    from kirby_combat.hero_view import HeroCombatant
    from tests.corpus import require_template

    require_template()
    paths = sorted(os.path.join(d, f) for d, _, fs in os.walk(root)
                   for f in fs if f.endswith(".hdc") and "__MACOSX" not in d)
    if not paths:
        pytest.skip(f"{LIBRARY_ENV}={root!r} holds no .hdc files")
    gaps = {}
    for path in paths:
        hero = HDCLoader().load_file(path)
        missing = _missing_from_sheet(HeroCombatant.from_build(hero, id="x"))
        if missing:
            gaps[os.path.relpath(path, root)] = missing
    assert gaps == {}


# ---- PD and ED bought as Powers: the sheet already totals them ----------
#
# RULING R25 (controller, 2026-12-04): kirby-cost's characteristic total
# (the sheet) owns PD/ED points. It already counts a PD or ED Power HD adds
# to the total (AFFECTS_TOTAL), anywhere in his powers; the defense walk adds
# only what the sheet does not hold (the Resistant share, Hardened, Resistant
# Protection). 6E2 p.105: defenses bought as Powers add to natural PD/ED,
# once.

def _pd_power(id_, levels, *, resistant=False, xmlid="PD"):
    return {"id": id_, "xmlid": xmlid, "name": "Thick", "levels": levels,
            "modifiers": [{"xmlid": "RESISTANT"}] if resistant else []}


def test_a_pd_power_adds_once():
    """Natural PD 2 and a PD Power of 5: PD 7 (it read 12)."""
    man = _built([_pd_power("990501", 5)])
    d = compute_defense(man, _attack(killing=False))
    assert (d.total_defense, d.resistant_defense) == (7, 0)
    assert _missing_from_sheet(man) == {}


def test_a_pd_power_inside_a_compound_adds_once():
    """The same, Resistant, inside a Compound: PD 7, 5 of it resistant."""
    man = _built([_compound(_pd_power("990502", 5, resistant=True),
                            {"id": "990503", "xmlid": "KBRESISTANCE",
                             "name": "Mass", "levels": 2})])
    d = compute_defense(man, _attack())
    assert (d.total_defense, d.resistant_defense) == (7, 5)
    assert _missing_from_sheet(man) == {}


def test_resistant_pd_and_ed_bought_as_one_compound():
    """A beast's hide: Resistant PD 6 and Resistant ED 6 as one Compound,
    over natural PD/ED 2: PD 8 and ED 8, 6 of each resistant."""
    man = _built([_compound(_pd_power("990504", 6, resistant=True),
                            _pd_power("990505", 6, resistant=True, xmlid="ED"))])
    for defense in ("pd", "ed"):
        d = compute_defense(man, _attack(defense=defense))
        assert (d.total_defense, d.resistant_defense) == (8, 6)
    assert _missing_from_sheet(man) == {}


def test_pd_bought_as_equipment_is_added_here():
    """Equipment is outside kirby-cost's characteristic walk, so the
    defense walk adds it (`PdEdPoints.ADDED_HERE`): Resistant PD 4 worn over
    natural PD 2 is PD 6, 4 resistant."""
    man = _built([], equipment=[_pd_power("990601", 4, resistant=True)])
    d = compute_defense(man, _attack())
    assert (d.total_defense, d.resistant_defense) == (6, 4)


def test_a_pd_power_hd_leaves_off_the_total_counts_nowhere():
    """HD's AFFECTS_TOTAL "No" (`PdEdPoints.NOT_COUNTED`): kirby-cost leaves
    it off the sheet, and so does the defense walk: PD 2, none resistant."""
    power = {**_pd_power("990602", 5, resistant=True), "affects_total": False,
             "affects_primary": False}
    man = _built([power])
    d = compute_defense(man, _attack())
    assert (d.total_defense, d.resistant_defense) == (2, 0)


def test_a_hardened_pd_power_resists_armor_piercing():
    """6E1 p.327: Armor Piercing acts against half the defense; 6E1 p.149:
    not against a Hardened one. Resistant, Hardened PD 6 over natural PD 2,
    hit with AP: natural 2 halves to 1, the 6 stays: 7, 6 resistant (it
    read 4 and 3: Hardened was read only off items, and a PD Power made
    none)."""
    power = {**_pd_power("990603", 6, resistant=True)}
    power["modifiers"] = [{"xmlid": "RESISTANT"}, {"xmlid": "HARDENED"}]
    man = _built([power])
    d = compute_defense(man, _attack(ap=1))
    assert (d.total_defense, d.resistant_defense) == (7, 6)
    assert _missing_from_sheet(man) == {}


# ---- A Resistant PD Multipower slot, live and rebuilt ------------------

def _shell_slot_man():
    """A Multipower with a Resistant PD 10 slot HD marks AFFECTS_TOTAL "No"
    (its usual marking for a characteristic slot) beside a Blast slot."""
    from kirby_cost.io.build_json import build_from_json

    from kirby_combat.hero_view import HeroCombatant
    from tests.corpus import require_template

    require_template()
    hero = build_from_json({
        "name": "t", "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0,
        "characteristics": [{"xmlid": x, "levels": 0} for x in _CHARS],
        "powers": [
            {"id": "990701", "xmlid": "MULTIPOWER", "name": "Tricks",
             "base_cost": 20.0},
            {"id": "990702", "xmlid": "PD", "name": "Shell", "levels": 10,
             "parent": "990701", "affects_total": False,
             "affects_primary": False, "modifiers": [{"xmlid": "RESISTANT"}]},
            {"id": "990703", "xmlid": "ENERGYBLAST", "name": "Zap",
             "levels": 4, "input": "ED", "parent": "990701"},
        ],
        "skills": [], "perks": [], "talents": [], "martial_arts": [],
        "disadvantages": [], "equipment": []})
    return HeroCombatant.from_build(hero, id="t")


def _rebuilt(man):
    import json

    from kirby_combat.serialization import from_dict, to_dict
    return from_dict(json.loads(json.dumps(to_dict(man))))


@pytest.mark.parametrize("held", ["full", "none"])
def test_a_resistant_pd_slot_reads_the_same_live_and_rebuilt(held):
    """6E1 p.404-406: the slot gives what the split holds. Live and rebuilt
    (once and twice) read the same PD and rPD: 12 and 10 at full, 2 and 0
    at none (the rebuilt man read 12/0 and 2/-10)."""
    man = _shell_slot_man()
    (fw,) = man.framework_view()
    shell = next(sl for sl in fw.slots if sl.name == "Shell")
    split = {sl.slot_id: 0 for sl in fw.slots}
    split[shell.slot_id] = shell.active_points if held == "full" else 0
    live = replace(man, state=replace(
        man.state, slot_points={fw.framework_id: split}))
    want = (12, 10) if held == "full" else (2, 0)
    for who in (live, _rebuilt(live), _rebuilt(_rebuilt(live))):
        s = who.combat_stats()
        assert (s.pd, s.rpd) == want


# ---- A Hardened PD Multipower slot, live and rebuilt -------------------

def _hardened_shell_man(counted: bool, neighbours: bool = False):
    """The Resistant PD 10 slot above, Hardened too (6E1 p.149), marked
    AFFECTS_TOTAL "No" (HD's usual marking) or, ``counted``, "Yes".
    ``neighbours``: with a Flash Defense bought before the Multipower and a
    Resistant Protection after it, so the slot's item has a place between
    two others in `defense_view`."""
    from kirby_cost.io.build_json import build_from_json

    from kirby_combat.hero_view import HeroCombatant
    from tests.corpus import require_template

    require_template()
    hero = build_from_json({
        "name": "t", "template": "builtIn.Heroic6E.hdt", "base_points": 175,
        "disad_points": 50, "experience": 0,
        "characteristics": [{"xmlid": x, "levels": 0} for x in _CHARS],
        "powers": [
            *([{"id": "990804", "xmlid": "FLASHDEFENSE", "name": "Shades",
                "levels": 5, "option_id": "SIGHTGROUP"}] if neighbours else []),
            {"id": "990801", "xmlid": "MULTIPOWER", "name": "Tricks",
             "base_cost": 30.0},
            {"id": "990802", "xmlid": "PD", "name": "Shell", "levels": 10,
             "parent": "990801", "affects_total": counted,
             "affects_primary": counted,
             "modifiers": [{"xmlid": "RESISTANT"}, {"xmlid": "HARDENED"}]},
            {"id": "990803", "xmlid": "ENERGYBLAST", "name": "Zap",
             "levels": 4, "input": "ED", "parent": "990801"},
            *([_rp("990805", "Field", pd=4, ed=4)] if neighbours else []),
        ],
        "skills": [], "perks": [], "talents": [], "martial_arts": [],
        "disadvantages": [], "equipment": []})
    return HeroCombatant.from_build(hero, id="t")


@pytest.mark.parametrize("neighbours", [False, True])
@pytest.mark.parametrize("counted", [False, True])
@pytest.mark.parametrize("held", ["full", "none"])
def test_a_hardened_pd_slot_reads_the_same_live_and_rebuilt(
        held, counted, neighbours):
    """6E1 p.404-406: the slot gives what the split holds; 6E1 p.149 and
    p.327: Armor Piercing acts against half a defense that is not Hardened.
    Held in full, Resistant Hardened PD 10 over natural PD 2, hit with AP:
    natural 2 halves to 1, the 10 stays: 11, 10 resistant. Held at none:
    natural PD 2 halves to 1, none resistant. Live, rebuilt and rebuilt
    twice read the same items and the same defense. Marked "Yes", the
    rebuilt man kept the written Hardened item whatever the split (a PD/ED
    slot's `SlotEffect` carried no items to swap); marked "No", the written
    list holds no item for the slot while its rung, held, has one, so the
    swap takes out the written share (`slot_defenses`), not the rung's.

    With ``neighbours`` (a Flash Defense before the Multipower, a Resistant
    Protection after it) the items keep their LIVE ORDER rebuilt too: the
    slot's item goes where the walk reads the slot, between the two, even
    when the written list holds none for it (review M1 of batch A: it went
    to the head of the list). Their points are on the sheet, so the
    defense against Armor Piercing is the Hardened slot's 10 over natural
    PD 2 and the Field's resistant PD 4, halved together: 2 + 4 = 6 halves
    to 3 (resistant 4 to 2), and the 10 stays: 13, 12 resistant."""
    man = _hardened_shell_man(counted, neighbours)
    (fw,) = man.framework_view()
    shell = next(sl for sl in fw.slots if sl.name == "Shell")
    split = {sl.slot_id: 0 for sl in fw.slots}
    split[shell.slot_id] = shell.active_points if held == "full" else 0
    live = replace(man, state=replace(
        man.state, slot_points={fw.framework_id: split}))
    want = {(False, "full"): (11, 10), (False, "none"): (1, 0),
            (True, "full"): (13, 12), (True, "none"): (3, 2)}[neighbours, held]
    items = live.defense_view()
    names = [i.name for i in items]
    assert names == {(False, "full"): ["Shell"], (False, "none"): [],
                     (True, "full"): ["Shades", "Shell", "Field"],
                     (True, "none"): ["Shades", "Field"]}[neighbours, held]
    for who in (live, _rebuilt(live), _rebuilt(_rebuilt(live))):
        assert who.defense_view() == items
        d = compute_defense(who, _attack(ap=1))
        assert (d.total_defense, d.resistant_defense) == want


# ---- An old recording of his other identity is refused by name ----------

@pytest.mark.parametrize("key", ["slot_defence_terms", "slot_defenses"])
def test_another_identity_recorded_without_a_slot_key_is_refused_by_name(key):
    """A two-identity man's snapshot records the same views for the
    identity he is not in (6E1 p.388; `IdentityRecord`). One recorded before
    those views held each slot's written share is refused by name, as the
    combatant's own views are; it raised a bare KeyError."""
    import json

    from kirby_combat.serialization import from_dict, to_dict

    data = json.loads(json.dumps(to_dict(_shell_slot_man())))
    own = {k: v for k, v in data.items() if k != "other_identity"}
    data["other_identity"] = {**own, "characteristics": {}, "in_hero_id": False,
                              "instant_change": False}
    from_dict(json.loads(json.dumps(data)))           # complete: it rebuilds
    data["other_identity"].pop(key)
    with pytest.raises(ValueError, match=f"other identity.*missing.*{key}"):
        from_dict(data)
