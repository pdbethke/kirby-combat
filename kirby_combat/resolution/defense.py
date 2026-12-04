"""Defense aggregation for HERO System 6E combat resolution.

compute_defense(target, power) → DefenseProfile

Aggregation order:
  0. AVAD/NND short-circuit: if power.avad is True, apply all-or-nothing logic
     (6E1 p328) before the normal map lookup.
  1. Base (non-resistant) defense from target characteristics by defense_type.
     An unrecognised defense_type RAISES -- see the map below.
  2. Resistant defense from target characteristics.
  3. Defense items: add applicable pd/ed/md/power_defense/flash_defense and
     their resistant counterparts, for an item NOT already on the stat block
     (`DefenseItem.on_sheet`); an on-sheet item is read for its Hardened
     share only, so each point is counted once (6E1 p.277).
  4. Armor Piercing: halve total_defense and resistant_defense (integer division).
  5. Aggregate damage_reduction_pct, damage_negation, knockback_resistance.
"""
from __future__ import annotations

from kirby_combat.models import AttackPower, StatBlockCombatant, DefenseProfile


# Maps defense_type string → (base_attr, resistant_attr, item_base_attr, item_resistant_attr)
# For "pd" and "ed" we track separate resistant fields on Combatant; for others resistant
# is the same field (all items and characteristic values are already resistant).
_DEFENSE_MAP: dict[str, tuple[str, str, str, str]] = {
    "pd":    ("pd",             "rpd",          "pd",             "rpd"),
    "ed":    ("ed",             "red",          "ed",             "red"),
    "md":    ("md",             "md",           "md",             "md"),
    "power": ("power_defense",  "power_defense", "power_defense", "power_defense"),
    "flash": ("flash_defense",  "flash_defense", "flash_defense", "flash_defense"),
    # MENTAL DEFENSE, against a mental attack. 6E2's Mental Combat: Mental
    # Defense is what protects against mental attacks, and it does NOT
    # apply against physical or energy attacks --- which is why it is its
    # own row rather than being folded into pd/ed.
    #
    # THE KEY WAS MISSING AND THE CONSEQUENCE WAS TOTAL. `hero_view.
    # _defense_type_for_power` returns the string "mental" for any power
    # whose build says `DEFENSE="MENTAL"` (and for the EGOATTACK /
    # MENTALBLAST stubs), and this map only ever had "md" --- the
    # abbreviation nothing produces. So every mental attack fell through
    # to the unknown-type branch below, which returned a DefenseProfile of
    # ZERO, and a Mental Blast took full damage against any Mental
    # Defense at all. Same target attribute as "md"; both spellings
    # resolve here so an existing caller that says "md" is untouched.
    "mental": ("md",            "md",           "md",             "md"),
}


# ---------------------------------------------------------------------------
# AVAD / NND support (6E1 p328)
# ---------------------------------------------------------------------------

# Simple token → combatant attribute mapping for named alternate defenses that
# the engine tracks as numeric values. The token is the upper-cased, space-
# collapsed name. A target "has" the defense when the attribute is > 0.
_AVAD_SIMPLE_ATTR: dict[str, str] = {
    "POWERDEFENSE": "power_defense",
    "MENTALDEFENSE": "md",
    "FLASHDEFENSE": "flash_defense",
}


def _target_has_named_defense(target, avad_defense: str) -> bool:
    """Return True if the target possesses the AVAD's named alternate defense.

    ``avad_defense`` is **free text** from the HDC / power definition.  The
    strategy is:

    1. Normalise to upper-case and strip spaces, then check against the small
       set of simple defenses the engine tracks as numeric attributes on the
       combatant/combat-stats object (Power Defense, Mental Defense, Flash
       Defense).  We match both the compact form ("POWERDEFENSE") and the
       spaced form ("POWER DEFENSE") to cope with varied HDC wording.
    2. Walk the target's ``defenses`` list (DefenseItem objects) and look for
       any item whose name shares a meaningful word with the avad_defense text
       (≥ 4 chars, avoiding stop-word false-positives like "with", "that").
    3. Default **False** — the exotic defense is almost always absent, which is
       the NND "full damage" path and the safest fallback.
    """
    text = (avad_defense or "").upper()
    text_nospace = text.replace(" ", "")

    for token, attr in _AVAD_SIMPLE_ATTR.items():
        # Build the spaced form from the compact token, e.g.
        # "POWERDEFENSE" → "POWER DEFENSE"
        if token.endswith("DEFENSE"):
            spaced = token[:-7] + " DEFENSE"
        else:
            spaced = token

        if (token in text_nospace or spaced in text):
            # Check the live combat-stats object (the patched path in
            # synthetic_combatant forwards rPD/rED/MD/POWD/FLASHD there).
            combat_stats = getattr(target, "combat_stats", None)
            if callable(combat_stats):
                stats = combat_stats()
                if getattr(stats, attr, 0):
                    return True
            # Fallback: check the attr directly on the target.
            #
            # UNREACHABLE for anything in the CombatParticipant hierarchy:
            # `combat_stats()` is an @abstractmethod on the ABC, so every
            # participant satisfies the `callable` test above and this branch
            # is skipped. It is kept, not deleted, because it predates the
            # hierarchy and duck-typed callers from outside it may still
            # exist. Whoever removes it later: the ABC guarantee is what
            # makes that safe -- confirm no non-participant reaches here
            # first.
            elif getattr(target, attr, 0):
                return True

    # LIFE SUPPORT (SELF-CONTAINED BREATHING), which Choke Hold's NND names
    # (6E2 p.86: "The defense against this NND is ... Life Support:
    # Self-Contained Breathing"). It is a Life Support power, not a defence
    # item, so the walk below can never find it; the combatant answers.
    if "SELF-CONTAINED BREATHING" in text:
        breathes = getattr(target, "has_self_contained_breathing", None)
        if callable(breathes) and breathes():
            return True

    # Walk defense items (powers / armor / force fields) for keyword match.
    for d in (getattr(target, "defenses", None) or []):
        nm = (getattr(d, "name", "") or "").upper()
        if nm and any(w for w in nm.split() if len(w) > 3 and w in text):
            return True

    return False


def compute_defense(target: StatBlockCombatant, power: AttackPower) -> DefenseProfile:
    """Return a DefenseProfile for *target* against *power*.

    Parameters
    ----------
    target:
        The combatant receiving the attack.
    power:
        The attacking power, which determines which defense type applies and
        whether Armor Piercing is active.

    Returns
    -------
    DefenseProfile
        Fully aggregated defense totals with audit trail.
    """
    # ------------------------------------------------------------------
    # 0. AVAD / NND — all-or-nothing short-circuit (6E1 p328)
    # ------------------------------------------------------------------
    if getattr(power, "avad", False):
        named = getattr(power, "avad_defense", "") or ""
        has = _target_has_named_defense(target, named)
        _BIG = 10_000
        return DefenseProfile(
            total_defense=(_BIG if has else 0),
            resistant_defense=(_BIG if has else 0),
            non_resistant_defense=0,
            damage_reduction_pct=0,
            damage_negation=0,
            knockback_resistance=target.knockback_resistance,
            defense_tags=["avad:" + ("has" if has else "lacks")],
            audit=[
                "AVAD/NND vs "
                + (named or "?")
                + ": target "
                + ("HAS it → no damage" if has else "LACKS it → full damage, normal PD/ED ignored")
            ],
        )

    audit: list[str] = []
    defense_tags: list[str] = []

    dtype = power.defense_type
    mapping = _DEFENSE_MAP.get(dtype)

    if mapping is None:
        # AN UNKNOWN DEFENCE TYPE IS AN ERROR, not a defence of zero.
        #
        # This used to return a DefenceProfile of all zeroes with a line
        # in the audit, which is the most expensive kind of quiet
        # failure: a typo, or a spelling this map has not heard of,
        # silently strips a target of EVERY defence and every attack of
        # that type goes straight through. It is exactly how the
        # "mental" key going missing cost the engine Mental Defence
        # entirely, with an audit line nobody read and no test failing.
        #
        # There is no honest default here. "I do not know what stops
        # this" is not "nothing stops this".
        raise ValueError(
            f"unknown defense_type {dtype!r} on power "
            f"{getattr(power, 'name', '?')!r} ({getattr(power, 'xmlid', '?')}): "
            f"known types are {sorted(_DEFENSE_MAP)}"
        )

    char_base_attr, char_res_attr, item_base_attr, item_res_attr = mapping

    # ------------------------------------------------------------------
    # 1 & 2. Characteristic-based defense
    # ------------------------------------------------------------------
    char_base: int = getattr(target, char_base_attr, 0)
    char_res: int = getattr(target, char_res_attr, 0)

    # For pd/ed, characteristic resistant is a subset of the base pool.
    # For md/power/flash, the characteristic value is both base and resistant.
    if dtype in ("pd", "ed"):
        # total from characteristics = the base value (includes resistant portion).
        total_from_chars = char_base
        res_from_chars = char_res
    else:
        total_from_chars = char_base
        res_from_chars = char_res  # same field, effectively all resistant

    audit.append(
        f"Characteristic {dtype.upper()}: base={total_from_chars}, resistant={res_from_chars}"
    )
    if total_from_chars > 0:
        defense_tags.append(f"char_{dtype}")

    # ------------------------------------------------------------------
    # 3. Defense items
    # ------------------------------------------------------------------
    total_from_items = 0
    res_from_items = 0
    # HARDENED IS PER-DEFENSE, which is what decides the shape here. 6E1
    # p.149: "A character cannot have partially Hardened defenses. A given
    # defense must be all Hardened, or it's not Hardened at all. A
    # character can, however, have some defenses that are Hardened, and
    # others that are not." So Armor Piercing halves the UNHARDENED
    # portion and leaves the rest alone --- a single flag on the target
    # could not express that, and halving the combined total (which is
    # what happened) ignored the Advantage entirely.
    hardened_total = 0
    hardened_res = 0
    # Damage Reduction: per HERO 6E1 p185 multiple DR powers don't
    # stack — apply max(matching). Track candidate %s per class.
    matching_dr_pcts: list[int] = []
    # Damage Negation: per HERO 6E1 p185 stacks additively (each
    # 5 CP = -1 DC). Sum DCs for matching class.
    total_damage_negation = 0
    total_kb_from_items = 0

    # Map attack's defense_type to the DR/DN damage_class label.
    # Attacks with no engine-side class (defense_type == "") apply
    # universally; DR/DN with no class (legacy) match anything.
    attack_class = {
        "pd": "physical",
        "ed": "energy",
        "mental": "mental",
    }.get((power.defense_type or "").lower(), "")

    is_killing = (power.damage_type == "killing")

    for item in target.defenses:
        item_base: int = getattr(item, item_base_attr, 0)
        item_res: int = getattr(item, item_res_attr, 0)

        # EACH POINT ONCE (6E1 p.277: Resistant Protection is resistant
        # defense on top of PD and ED). A built man's defense Powers are on
        # his stat block already, read in steps 1 and 2; the stat block owns
        # their points, since it is what Drains and Aids, Multipower splits
        # and a rebuilt combatant's snapshot all act on. Such an item
        # (`on_sheet`) is read only for its Hardened share below. Until
        # 0.43.0 its points were added again: the resistant half doubled
        # and, clamped to the total, made natural PD stop Killing BODY
        # (6E1 p.17: only resistant defenses do); Mental, Power and Flash
        # Defense bought as Powers counted twice in full.
        added_base = 0 if item.on_sheet else item_base
        added_res = 0 if item.on_sheet else item_res

        total_from_items += added_base
        res_from_items += added_res
        # "Characters can buy Hardened multiple times to counteract
        # multiple purchases of Armor Piercing" -- level against level.
        # The item's own points are what is Hardened, wherever they are
        # counted.
        if power.armor_piercing > 0 and getattr(item, "hardened", 0) >= power.armor_piercing:
            hardened_total += item_base
            hardened_res += item_res
        total_kb_from_items += item.knockback_resistance

        # Class-match DR / DN per attack class. Empty class on item
        # OR attack means "applies".
        item_class = (item.damage_class or "").lower()
        class_matches = (
            not item_class
            or not attack_class
            or item_class == attack_class
        )

        if item.damage_reduction_pct > 0 and class_matches:
            # Resistant DR works on Normal + Killing.
            # Non-resistant DR works on Normal only (NOT killing).
            if (item.dr_resistant) or (not is_killing):
                matching_dr_pcts.append(item.damage_reduction_pct)
                audit.append(
                    f"DR matches '{item.name}' "
                    f"({item.damage_reduction_pct}% "
                    f"{'resistant' if item.dr_resistant else 'normal'} "
                    f"{item_class or 'any'})"
                )

        if item.damage_negation > 0 and class_matches:
            if (item.dr_resistant) or (not is_killing):
                total_damage_negation += item.damage_negation
                audit.append(
                    f"DN adds {item.damage_negation} DC from '{item.name}' "
                    f"({item_class or 'any'})"
                )

        if added_base > 0 or added_res > 0:
            audit.append(
                f"Item '{item.name}': {dtype}={added_base}, r{dtype}={added_res}"
            )
            defense_tags.append(f"item:{item.name}")

    # Pick highest matching DR (no stacking per 6E1 p185)
    total_damage_reduction_pct = max(matching_dr_pcts) if matching_dr_pcts else 0
    if matching_dr_pcts:
        audit.append(
            f"Damage Reduction selected: {total_damage_reduction_pct}% "
            f"(from {len(matching_dr_pcts)} candidate(s); 6E1 p185 — pick max, no stack)"
        )

    # ------------------------------------------------------------------
    # Combine totals before Armor Piercing
    # ------------------------------------------------------------------
    gross_total = total_from_chars + total_from_items
    gross_resistant = res_from_chars + res_from_items

    audit.append(
        f"Pre-AP totals: total={gross_total}, resistant={gross_resistant}"
    )

    # ------------------------------------------------------------------
    # 4. Armor Piercing — halves both totals (integer division)
    # ------------------------------------------------------------------
    if power.armor_piercing > 0:
        # Only what is NOT Hardened is halved (6E1 p.149). A character's
        # own PD/ED can be Hardened in the book and this model has nowhere
        # to record it -- `DefenseItem` carries the flag, the combatant's
        # characteristics do not -- so natural defenses are treated as
        # unhardened. Pre-existing behaviour, stated rather than hidden.
        # A Drain on the stat block can leave less there than an on-sheet
        # item's Hardened points; what is Hardened is never more than what
        # is there.
        hardened_total = min(hardened_total, gross_total)
        hardened_res = min(hardened_res, gross_resistant)
        soft_total = gross_total - hardened_total
        soft_res = gross_resistant - hardened_res
        gross_total = hardened_total + soft_total // 2
        gross_resistant = hardened_res + soft_res // 2
        audit.append(
            f"Armor Piercing x{power.armor_piercing}: "
            f"halved the unhardened portion (total {soft_total}, resistant "
            f"{soft_res}); Hardened kept total {hardened_total}, resistant "
            f"{hardened_res} -> total={gross_total}, resistant={gross_resistant}"
        )
        defense_tags.append("armor_piercing")
        if hardened_total or hardened_res:
            defense_tags.append("hardened")

    # ------------------------------------------------------------------
    # 5. Knockback resistance
    # ------------------------------------------------------------------
    total_kb = target.knockback_resistance + total_kb_from_items
    if total_kb > 0:
        audit.append(
            f"Knockback resistance: char={target.knockback_resistance}, "
            f"items={total_kb_from_items}, total={total_kb}"
        )
        defense_tags.append("knockback_resistance")

    # Guard: resistant can never exceed total (sanity clamp).
    gross_resistant = min(gross_resistant, gross_total)

    non_res = gross_total - gross_resistant

    if not defense_tags:
        defense_tags.append("no_defense")

    return DefenseProfile(
        total_defense=gross_total,
        resistant_defense=gross_resistant,
        non_resistant_defense=non_res,
        damage_reduction_pct=total_damage_reduction_pct,
        damage_negation=total_damage_negation,
        knockback_resistance=total_kb,
        defense_tags=defense_tags,
        audit=audit,
    )
