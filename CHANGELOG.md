# Changelog

## 0.53.0 — 2026-12-31

**Flight and charges by the book.** Spec `2026-12-31-flight-and-player-movement-design.md`, stage 1. Needs kirby-world 0.2.6.

### Breaking
- **A `move_by`, `move_through` or FMove maneuver offer names its movement** (`LegalAction.mode`). One with `mode=None` is refused with `UnresolvableAction`. Running keeps its ids (`move_by:<enemy>`); another movement is `move_by:<mode>:<enemy>`, and `…:by:<mode>` on a maneuver.
- **`martial_offers.maneuver_offers` takes a required `movement`**; `martial_offers.charge_connects` is gone (`actions/charge.py`).

### Fixed
- **A flier no longer passes through walls and floors**, climbs at double cost and dives further (kirby-world 0.2.6). A flight that turns writes one `MovementResolved` for each leg, and is charged END for the metres it uses (6E2 p.25). A flier behind a wall too tall to clear in one Phase is still offered the move over it.
- **A charge is made by any movement but Teleportation** (6E2 p.70): Running, Flight, Swimming or Leaping. Only Running counted, so 60m of Flight charged at 12m.
- **A charge hits at the velocity its run-up buys**, 5m for each metre moved up to his Combat Movement (6E2 p.25; 6E1 p.156's example), plus what a dive adds. It always hit at his full rate. The offer quotes the dice and velocity the blow rolls.
- **A flier who is Stunned or knocked out falls** (6E2 p.106), and takes the fall's damage. He hung in the air. His row is an `ActionResolved` of kind `fell_from_the_air`.

### Added
- A Move By or Move Through row, and an FMove's movement rows, name the `mode`.

## 0.52.0 — 2026-12-31 (published in 0.53.0)

### Added
- **Attacking takes your own truce offer back** (ruling, 2026-12-29). A fighter who has called a truce to a side and then attacks anyone on it, before anybody there has accepted, withdraws that offer: `TruceWithdrawn` (`combatant_id`, `to_side_id`) goes on the log before the attack resolves. Until now the offer stood, so a fighter could call a truce, fight on for eight Turns, and still have it accepted. Only his own offer goes, and he may call it again. An accepted truce is unchanged. The caller's page says so.

## 0.51.1 — 2026-12-29

### Fixed
- **A menu names each choice once.** A man with no attack to use has his bare hands as his attack, and the close-and-strike offers added them a second time: two offers with one `action_id`, which stopped a person's page from working. Same choices, same resolution; the repeat is gone.

## 0.51.0 — 2026-12-25

**What kirby-api's fight harness had to invent now lives in the engine, and there is one fight driver.** kirby-api lift plan 3 (fights), Tasks 2 and 3. A service steps a fight one Phase at a time, pauses on a player's question, resumes it with the same dice, and drives a whole run, all through the engine.

### Breaking
- **`run_encounter` takes a required `after_phase`** (a callable given each step's `PhaseResult`). A caller with nothing to do passes `nothing_after_phase`. It is called once per step, after that step's events are in the log and before the next step: every `run_phase` call (an opening split and the step that ends the fight included), plus the conclusion a guard writes when it trips. So the events it is handed, in order, are every event the run wrote. An exception from it stops the run and propagates unchanged; a caller states its own limits (a step budget, a paused question) by raising its own exception from the hook. The engine has no step budget.
- **`EncounterResult.ending`** (required): the `Ending` written in `SessionEnded` (DECIDED, CALLED, STALEMATE, TURN_LIMIT), or None while the fight has not ended (an ask fight awaiting the GM).
- **The run's guards read the fight, not the call** (plan 3 Task 13). `max_turns` is the last Turn the fight may play, measured against its own Turn number, not Turns counted from the start of the call. The stalemate guard compares `stalemate_after` with the quiet Phases on the log's tail (`progress.quiet_phases(session)`, a Phase being the run of events up to its `PhaseSpent`), not an in-memory count of steps. **The count changed: it is Phases ended, not steps** (a Phase of two Half Phase steps is one), **and only Phases a fighter could use**: the skips the loop writes for a man with no Phase to use (`progress.NO_PHASE_TO_USE`: `down`, `left`, `surrendered`, a neutral body that `stands`) are passed over, so a fight with a man down stalemates on the live men's Phases, as it did before 0.51. Phases spent on an Abort taken early, on recovering from Stunned, or lost in an Illusion (`aborted`, `stunned`, `entranced`) still count. Both are checked before each step, so a fight driven in many calls, each stopped from the caller's hook, ends on the same event as the same fight run in one. A guard whose ending the GM has declined no longer stops the run (with both declined, the caller's own budget bounds it).
- **`call_fight(session, *, gm_id, reason)`**: the GM's reason is required (a blank one is refused) and carried on `SessionEnded.reason`. `SessionEnded` is FORMAT 2: every other end writes `reason=None`, and a format-1 row upgrades to `reason=None` (no end before it recorded one). `end_fight` takes `reason` as a required keyword.
- **A fight's guards are read by every step, and the turn guard plays nothing past the last Turn** (plan 3 Task 19a, finding F2). `FightGuards(max_turns, stalemate_after)` (both required, at least 1) and `run_guarded_phase(encounter, chooser, *, roller, guards, on_unresolvable, campaign)`: `run_phase` with the fight's guards, the step a consumer driving a fight one Phase at a time takes; `run_encounter` is a loop over it. The guards were read only in `run_encounter`'s loop, so a fight stepped through `run_phase` ignored both (a three-Turn fight played Turn 4). The turn guard is now also read as the clock moves: the step that finishes the last allowed Turn (its Post-Segment 12 and `SegmentAdvanced` included) stops the clock before the next Turn's first Segment is resolved and concludes the fight, so no acting order, Segment-start effect or Phase of a later Turn happens. Read only before each step, `run_encounter` played the first Phase of the next Turn and stopped after it. **Measured change**: a guard's concluding step now carries that last advance as well as its `SessionEnded`/`EndProposed`, a fight decided only by that extra Phase now ends `TURN_LIMIT` (or is put to the GM as one), and a decided fight is concluded decided before the stalemate guard is read. `PhaseResult.guard` names the guard that concluded a step (`Ending.STALEMATE` or `Ending.TURN_LIMIT`, None otherwise). `run_phase` is unchanged and unguarded.
- **`capture_situation` and `capture_question` take a required `guards`** (`FightGuards`): the page and the paused question's replay are the guarded step's, so a fight its guard ends offers no page (None).
- **`run._something_happened` is gone**: the stalemate predicate is public as `loop.progress.something_happened(before, after)`; the guard reads `progress.quiet_phases(session)`, which judges each event by the same vocabulary. Its event vocabulary is `progress.PROGRESS_EVENTS` and `progress.PROGRESS_IF_NONZERO`.

### Fixed
- **One implementation of an attack's dice** (`kirby_combat.attack_dice`): `attack_dice(roller, dice_count)`, `rolled_dice_count(power, full_dice)` and `roll_attack(roller, power)`, formerly the resolvers' private `_attack_dice` and `_with_half_die`. Every resolver and the command line draw through them. Same draws in the same order, so seeded fights are unchanged.
- **The turn guard no longer splits a decision from its end.** A Phase on the last allowed Turn that decided the fight was concluded as `TURN_LIMIT` with no winner while the stop condition said it was won (measured: 76 of 600 short seeded duels). It is now concluded `DECIDED` with its winner, as `run_phase` would have, and as the guard's own ending only if the GM already declined that verdict.

### Added
- **Capture** (`loop.capture`): `capture_situation(encounter, *, roller)` reads the page the next Phase would show its seat, and `capture_question(encounter, tape, *, roller)` the live menu of a paused question, without choosing, resolving or writing anything.
- **The answer tape** (`loop.tape`): `AnswerTape(inner, replay)`, `TapedAnswer(combatant_id, reason, action_id)` and `TapeDiverged` run a paused Phase again with its earlier answers replayed, never re-asked. `question_of(situation)` is the key a taped answer is matched on. `AnswerTape.situation_of(combatant_id)` is the latest situation that combatant was asked about in the run, or None.
- **`PhaseResult.phase_spent` and `.decided`**, read off the result's own events and session.
- **`PhaseSituation.declarable_ids`** (plan 3 Task 19a, finding O4): every id a declaration may name as it stands, in menu order: each offer that names no choice, and each answer the engine suggests for one that does (a split's presets). `action_ids` lists the offers, and an offer carrying a choice is refused by its bare id, so a consumer serving `action_ids` as "what you may declare" served ids the engine refuses. A Variable Effect choice has no suggested answers and so no entry: it is answered by completing its offer.
- **`Side.solo_member_id`**: the member of a solo side, without its prefix.
- **`defences.could_stop_a_man(kind)`**: whether an offered attack could take a man out of the fight. A Presence Attack, a Flash, Darkness, Telepathy, Mind Scan, a Dispel, a Trip, a Disarm and a push act on him and leave him in it. Every threat kind is classified; an unclassified one raises.
- **The split view** (`framework.split_view(offer)`): a split offer laid out as frozen dataclasses (`SplitView`, `SplitSlotView`, `SplitStepView`, `SplitPresetView`), refusing an unpriced slot (`UnpricedSlot`).
- **`hero_combatant_from_build_doc(doc, *, id)`**: a combatant from a stored build doc, with the caller's id (required). Lifted from kirby-api's `combatant_loader`: built over kirby-cost's `build_from_json`, so the fighter is costed against kirby-cost's configured template (`KIRBY_COST_HDT`), as before.
- **`kirby-combat simulate`**, the package's first console script: one attack between two fighters read from build doc files, rolled with `kirby_dice`. Lifted from kirby-api's `kirby-build simulate-combat`; every argument the old command defaulted (`--attack`, `--distance`, `--seed`) is required. It rolls the engine's attack draw (`roll_attack`): the half die, the Hit Location and the STUN Multiplier, which the old command left out (a killing attack read its STUN Multiplier as 1, a half-die attack came out a whole die short, and a heroic fight skipped its Hit Location). A file that is not a build doc, an unknown `--template` and a missing kirby-cost template exit 2 with the reason.
- On the import surface: `FightGuards`, `run_guarded_phase`, `capture_situation`, `capture_question`, `AnswerTape`, `TapedAnswer`, `TapeDiverged`, the split view names, `nothing_after_phase`, `something_happened`, `quiet_phases`, `hero_combatant_from_build_doc`. Worked examples: `examples/a_paused_question.py` (now building Merrick through `hero_combatant_from_build_doc`) and `examples/a_phase_written_down.py` (a hook counting steps with `something_happened`).
- On the import surface: `GearEconomy` and `Doubling`, the types of `FightTerms.gear` and `FightTerms.doubling` (kirby-cost's own classes, re-exported from `kirby_combat` and `kirby_combat.ending`), so a consumer that may not import kirby-cost (kirby-campaign's log) names the same class.
- **`SessionStatus`** (`session.combat_session`): a StrEnum of the engine's four session statuses (`setup`, `active`, `paused`, `ended`). `CombatSession.status` is that type; a stored plain string is read back as its member and any other value is refused by name. It compares equal to, and serializes as, the plain string, so stored logs and replay are unchanged. `to_dict` now writes any Enum as its plain value before treating it as a str or int. On the import surface, with `Reaction` (`loop.reactions`) and `OutOfTurnReason` (`loop.chooser`), the vocabularies a store CHECKs its columns from.
- **`run_encounter` takes no default** (final review I-3). `max_turns`, `stalemate_after`, `on_unresolvable`, `expected_sides` and `campaign` are required, as `run_guarded_phase` requires the guards, `on_unresolvable` and `campaign`: a caller that forgot a guard silently got a 20-Turn, 40-quiet-Phase fight, and the two doors to the one driver disagreed on whether the guards are stated. A caller that relied on a default now states it (`max_turns=20`, `stalemate_after=40`, `on_unresolvable="raise"`, `expected_sides=None`, `campaign=None` were the old values). **Breaking** for any caller that omitted one.

### Plan 3b (2026-12-22): the engine half of plan 3's open items 6, 7 and 8

#### Breaking
- **`run_phase` left the import surface** (item 6). It is gone from `kirby_combat` and from `kirby_combat.__all__` and `kirby_combat.loop.__all__`; `run_guarded_phase` is the one step door. Why: an unguarded public step is how plan 3's F2 happened (a player's fight stepped through it played Turn 4 of a three-Turn fight); keeping it public with a docstring warning was rejected, because a warning is not a control. Every call in this repository (tests, examples, scripts) moved to `run_guarded_phase` with stated guards (the tests' `tests/guards.py::OUT_OF_REACH`, ten thousand Turns and quiet Phases, so each step plays what it played before), and a source scan holds it there (`tests/loop/test_one_step_door.py`). `kirby_combat.loop.run_phase` stays importable only because consumers' tests still import it (kirby-ai's suite, the campaign service's `test_fight_step.py` and `test_fights_reads.py`); it goes once they have moved. The replay-parity sweep (`--replay-parity`) now wraps `run_guarded_phase`, so it also checks every `run_encounter` step and every capture that runs to the end, where before it saw only direct `run_phase` calls.
- **A Held Action's own status is not progress for the stalemate guard** (item 8). A `StatusEffectsChanged` whose only ids are `holding` (taken, or lapsed) no longer resets the quiet count; a row that moves any other id still does (`progress.HOLD_ONLY_STATUSES`). Measured: the row was written whenever a hold changed between two of the log's status checks, which with Ravel and Bokor is at the Segments both act in (12 and 3, either side of each Turn's Post-Segment 12) and with two fighters of one SPD is every Phase, so a fight of nothing but holds never stalemated once `stalemate_after` exceeded the Phases between two such rows (plan 3 ledger 169 named it "a Turn-end status update"; the row is the hold's, not the wrap's). Ground: 6E2 p.20 keeps a Held Action until the Segment of the holder's next Phase begins and loses it as that Segment begins, and Holding does not by itself change his Combat Value; 6E2 p.16's Post-Segment 12 takes no time. The book does not define "nothing happened": the stalemate guard is the engine's own, and this is its definition's reading of a hold, the same one `PROGRESS_EVENTS` already gave an `ActionResolved` for holding. A hold-only fight now stalemates on exactly `stalemate_after` live Phases, across Turns (`tests/loop/test_a_hold_is_not_progress.py`, synthetic fighters and Ravel against Bokor).

#### Added
- **`end_if_due(encounter, *, roller, guards, campaign)`** (item 7), on the import surface: after any step, the step that writes the fight's end when the next guarded step would write it before anybody's Phase, else None (nothing written). It is that next step, run with a seat that may not be asked, so the end is exactly `run_guarded_phase`'s (the guard's `Ending`, `guard` and `notes`, the last Turn's wrap before a turn limit, a decision concluded as decided); an end it finds rather than writes (already ended, awaiting the GM) is answered with `guard` None. The seam a service needs to conclude a player's fight from the declaration that reached its limit, where the player's page is withheld. Demonstrated in `examples/the_end_of_a_fight.py` (part 4).

## 0.50.0 — 2026-12-18

**The GM rules on doubling, per fight.** 6E2 p.99: a character cannot more than double the Damage Classes of his base attack "unless [the GM] rules otherwise". The engine limited his STR alone and had no way to rule otherwise. Needs kirby-cost 0.18.0.

### Breaking
- **`FightTerms` has a fifth required term, `doubling`** (kirby-cost's `Doubling`): `NOTHING` is limited, his `STRENGTH` alone, or `EVERYTHING` he adds. No default. `Doubling.STRENGTH` is what every fight did until now.
- **`FightTermsStated` is FORMAT 4** and carries `doubling`. A stored FORMAT 3 row gains `"strength"`, which is what the engine did when it was written.
- `haymaker.with_bonus`, `maneuver_power`, `weapon_maneuver_power`, `describe_effect`, `maneuver_offers` and `damage_classes.wielded` take a required `doubling`. `decode_effect` takes `extra_dcs`; `MartialManeuverView` and `MartialEffect` carry it. `OnTop` states `str_minimum`.

### What each ruling does
- **`STRENGTH`**: as before. His STR no more than doubles a weapon; a Haymaker, a maneuver, a Deadly Blow and a Weaponmaster go on top.
- **`NOTHING`**: all his STR adds. 1d6 Armor Piercing HKA at STR 60 is 4d6, not 2d6.
- **`EVERYTHING`**: STR, a Weaponmaster, a Deadly Blow, a Haymaker, a Martial Maneuver and velocity together stop at double the base attack (6E2 p.99). The base is a weapon's or an Attack Power's own dice; barehanded it is his STR damage with his Extra DCs; a Hand-To-Hand Attack counts as STR damage (6E2 p.99-100).
- **A weapon with a STR Minimum** is doubled at most by STR under every ruling (6E2 p.199).

### How it is read
- Stating the terms puts the ruling on each combatant (`CombatantState.doubling`), and `attacks` reads it there, so the sheet, the offers and the rolls agree. `ending.doubling_ruling(session)` reads it from the log; `damage_classes.ruling_for(combatant)`, `base_of` and `limited` are the rule.

### Not covered
- Combat Skill Levels turned into damage (6E2 p.99) and a Move By or Move Through with a weapon (6E2 p.70) are not built, so no ruling reaches them. A Push is not limited: the book does not list it among the ways of adding damage (6E2 p.99).
- An NND or other maneuver that takes no STR has no base attack and is never cut.

## 0.49.0 — 2026-12-18

**Every rule that adds or removes Damage Classes now follows the book's table.** On an attack whose Advantages change how the victim takes damage, a Damage Class buys less (6E2 p.97-98), and the table on 6E2 p.101 says how much. 0.48.0 did this for Deadly Blow and Weaponmaster alone. Needs the next kirby-cost (0.17.0).

### What changes
- **STR** on an HKA goes down its Advantages' column (6E2 p.99-101). 1d6 Penetrating at STR 10 is 1d6+1, not 1½d6.
- **Haymaker** can be made with any Normal or Killing attack (6E2 p.68): Armor Piercing, Penetrating, Increased STUN Multiplier and AVAD attacks were refused. RKA 2d6 Armor Piercing becomes 3d6.
- **A maneuver with a weapon** does the same (6E2 p.99-101); Advantaged weapons were refused.
- **Damage Negation** (6E1 p.183-184), **Reduced By Range** (6E1 p.388) and a DC penalty (6E2 p.47) go back up the column. Damage Negation now also comes off a Damage Over Time dose whose defenses apply once.
- **Spread** sells Damage Classes, not whole dice (6E2 p.49-50): 3d6 Killing spread by 2 is 2d6+1, not 1d6. An Area Of Effect is no longer offered a Spread (6E2 p.50).
- **An Explosion with other Advantages** loses a Damage Class for each 2m, not a die (6E1 p.323).
- **A Hand-To-Hand Attack adds to all of his STR damage** (6E1 p.231) and is not cut to double its own dice (6E2 p.99): 4d6 at STR 50 is 14d6, not 8d6. One with a STR Minimum still stops at double (6E2 p.199). Under ½d6 of STR it is not offered.
- **Increased and Decreased STUN Multiplier** work (6E1 p.242): they were read off the build as 0. They change the multiplier rolled, a fixed one, and a Hit Location's STUNx; never below 1.
- **No STR Bonus** (6E1 p.242) takes no STR.
- **A Mental Blast** goes through the damage step every attack does, so Mental Damage Negation (½d6 for a DC, 6E2 p.97), Damage Reduction, Armor Piercing and its own half die count.
- **A Drain or Aid of a weapon's dice** changes the weapon's, and his STR goes on what that leaves (6E2 p.99).
- **Push is unchanged**: its Advantages come free (6E2 p.133).

### Calls that change
- `AttackPower.dc_advantage` is `None` unless stated. `hero_view` states it for every attack. One written by hand with an Advantage that counts must state it, or the first rule that moves its Damage Classes raises.
- `resolve_mental_blast(attacker, target, power, dice, template=)`, and the same for `resolve_mental_blast_in_session`: the attack is now needed.
- `AreaSpec.advantage`, `AttackPower.on_top`, and `kirby_combat.damage_classes`, the one place that moves an attack along the table.
- An attack recorded by 0.48.0 carries `dc_advantage` 0.0 whatever its Advantages were.

## 0.48.0 — 2026-12-17

**Deadly Blow and Weaponmaster add their damage in a fight.** Each level is +3 Damage Classes on weapons of the kind it was bought for: HKAs, RKAs, or Normal Damage weapons instead (6E1 p.113, p.116). Until now neither reached a fight. Which weapons each covers is kirby-cost's rule (`kirby_cost.engine.talents`, 0.16.0), the one the builder's Damage Classes limit reads.

### What changes
- **Weaponmaster is in the weapon's dice** wherever an attack is built, added after STR. A narrow one counts only with a weapon whose whole name is in the Talent's words.
- **Deadly Blow waits for the table.** Its circumstances are the player's own words about somebody else, so nothing is added until `state_deadly_blow(session, combatant_id, talent_id, against=(...))` says whom it applies to (`DeadlyBlowStated`, new event). It may be stated at any point, the latest statement standing, since "from behind" comes and goes. `against=()` says nobody.
- **Offers at that man state and roll the higher dice**: attack, Haymaker, Push, weapon maneuver, Autofire, Multiple Attack, move and strike. A spray, sweep or volley gives each man his own, as does a stray shot. Each dose of a Damage Over Time, and each Phase of a Constant attack, strikes as its blow landed, whatever the table states afterwards.
- **A weapon with Advantages gains what the book's table says** (6E2 p.99-101): a Damage Class is a row of its Advantages' column, so 1d6 Killing with Armor Piercing and 3 DCs is 2d6-1, not 2d6. The Advantages that count are 6E2 p.98's typical list (`BOOK_DAMAGE_ADVANTAGES`).
- **An HKA bought with Ranged is an HKA**, by the Power it is.
- **In an Area, the men a Deadly Blow applies to take it.** The damage is still rolled once (6E1 p.319): each of them takes that roll and the dice the Talent adds, everyone else and every wall the roll alone. The same for a standing Area's later doses, where the statement in force at the dose decides. The offer says who takes how much more.
- **`dc_talent_notes(session, combatant_id)`** names each of the two Talents that adds nothing as things stand, and why; the page shows it under "Your Talents that add nothing now:".
- **An attack Drained of all its own dice is off** (6E1 p.195) even when STR or a Weaponmaster had added to it; it used to stay on with only the added dice.
- **Offers state a pip off the dice.** `dice_label` left it out, so a 2d6-1 attack was offered as 2d6 and rolled as 2d6-1.
- `AttackPower` carries `deadly_blows`, `deadly_blow_dcs`, `dc_advantage`, `dc_row` and `unaimed`; `parts.purchases_in` is the one walk over a build's purchases.

### Calls for Peter to check
- **The Talents are not cut to double the weapon's own Damage Classes.** 6E2 p.99 offers that to the GM as a guideline for every method together; this engine applies it to STR alone, so a Talent stacks as a Haymaker does.

### Not changed
- STR, a Haymaker, a Push, a weapon maneuver and Damage Negation still count a Damage Class at the plain rate on a weapon with Advantages, or refuse it, as before. 6E2 p.99-101 covers them too.

## 0.47.3 — 2026-12-16

**A Combat Skill Level bought for a named framework now counts.** Needs kirby-cost 0.15.0, whose build doc keeps a Skill's OPTION_ALIAS ("with Brick Tricks Multipower"). Before, such a level reached the fight naming nothing, so it added nothing to any attack (6E1 p.70). A build doc written by an earlier kirby-cost must be written again to gain this. No code, event or format change here; `kirby_combat/schema/events.json` differs only in its version stamp.

## 0.47.2 — 2026-12-12

**`RULABLE_OBJECT_TYPES`: the build-object types a GM may rule on by power.** `kirby_combat.rulings.RULABLE_OBJECT_TYPES` is `frozenset({"power", "sub_power", "equipment"})`: purchased powers (a framework's slots among them), a Compound Power's parts and carried gear. It moved here from kirby-api's rulings route (`_POWER_TYPES`) so the codex that lists the objects a GM may pick from and the campaign service that validates the rulings read the engine's own word, beside `Ruling`. No event, schema or format change; `kirby_combat/schema/events.json` differs only in its version stamp.

## 0.47.1 — 2026-12-08

**Rearm learns the clip moves, and a man with a spare clip hands it to a dry ally.** 0.47.0 made clips things in the fight (`take_clips`, `pick_up_clip`, `unload`, `hand_clip`) but no tactic used them, so a dry man still dropped his gun. No event, schema or format change; `kirby_combat/schema/events.json` differs only in its version stamp.

### What changes
- **`rearm` takes, picks up and unloads clips.** Order: reload / fast_reload first, then a draw (a holstered loaded gun is quicker than scavenging), then the clip moves `take_clips` -> `pick_up_clip` -> `unload`, only when neither a reload nor a draw is on the menu, then `drop_weapon` as before. It scavenges only a clip that fits one of his own guns (`ammunition.offer_fits_a_gun`); a plan step names the exact clip offer.
- **`rearm` applies only to a man holding an empty gun** (fix, found in an O.K. Corral benchmark run). A wounded Cowboy with 3 of 6 rounds left was FLINCHING (6E2 p.108: no offence in his next Phase), so no ranged offer was on his menu, `rearm` applied, scavenged an `unload` of his OWN loaded gun and spent the next Phase reloading it (6E1 p.369). Now `rearm` requires `ammunition.holds_an_empty_gun(session, holder_id)` (new: a gun in hand or holster with a spent or missing clip, or spent Charges; the dry shotgun with a holstered Colt still draws) or a draw on the menu with no loaded gun in his hands (`ammunition.holds_a_loaded_gun_in_hand`, new: the opening draw from a holster), and `ammunition.offer_fits_a_gun` says no to an `unload` of a gun the man holds himself.
- **`share_ammunition`** (new tactic, priority 29): a man carrying a clip hands it (`hand_clip`) to an ally whose gun of that calibre is dry (`ammunition.gun_is_dry`). Priority 29 is below every tactic that attacks (`coordinated_focus_fire` 30 and up) and above `presence_attack_demoralize` 25.
- **`weapon_groups.wf_vocabulary()`**: the sorted WF adder XMLIDs the template defines, i.e. the groups a GM may state. `check_statement` now validates through it, so a list shown to a caller and the engine's refusal are one source.
- **`weapons.real_weapon_sources(combatant)`** and the **`weapons.RealWeaponSource`** value (`source`, `charged`): the points-bought Real Weapons a man carries and whether each has Charges (a blade has none), read with no fight in hand. What a caller needs to know which Real Weapons must state a calibre or only a WF group.
- **`ammunition.offer_fits_a_gun(session, holder_id, offer)`** and **`ammunition.gun_is_dry(session, holder_id, calibre)`**: the two questions the tactics above ask. **`ammunition.hand_clip_id(clip_id, recipient_id)`** / **`hand_clip_parts(action_id)`** build and read a `hand_clip` offer's action id, so nothing parses it by hand.
- **`PlanStep.action_id`**: a tactic's step can name the exact offer (which clip); the chooser honours it before `target_id`, and skips the step if that offer is not on the menu (legality wins, as for a missing target).
- **`Situation.clip_offers`**: the clip-move offers (`ammunition.CLIP_MOVES`) on his menu, whole; empty when none are offered or the caller built no menu.

### Calls for Peter to check
- **Rearm order**: reload, then draw, then take / pick up / unload, then drop. Cost if wrong: a man scavenges before drawing a holstered gun, or the reverse.
- **`share_ammunition` priority 29**: it outranks demoralising but never a tactic that attacks.
- As in 0.47.0, the Half Phase cost of `take_clips`, `pick_up_clip`, `hand_clip` and `unload` is a call, not the book's. The book gives the reload itself (6E1 p.369 for clips; a Half Phase with a made Fast Draw, 6E1 p.76) and picking up (6E2 p.60).

### Benchmark
`examples/the_ok_corral.py` is unchanged: **19 phases, Earps win, `{'Earps': 4}`**.

## 0.47.0 — 2026-12-08

**A clip is a thing in the fight: it has a calibre, a round count and a place, and it can be taken off a downed man, handed to an ally, picked up or placed by the GM.** At the O.K. Corral (qwen4 seat, seed 1, 2026-12-07) Doc Holliday dropped an empty shotgun, drew his Colt, then picked the shotgun back up. 0.46.0 made the offers state what is left; Peter then ruled what an empty gun is worth (2026-12-07/08, spec `kirby/docs/superpowers/specs/2026-12-08-realistic-ammunition-design.md`). kirby-combat has no dependency on kirby-arsenal; a caller that fights arsenal guns needs kirby-arsenal at or after the release that adds `Spec.cartridge` (kirby-arsenal 0.3.0), to state their calibres.

### BREAKING: `FightTerms.real_objects` is REQUIRED
`FightTerms(...)` takes a required `real_objects: bool` (the field is required and has no default; omitting it raises a TypeError). Every caller must pass it: `kirby_combat/`, `tests/` and `examples/` are updated with `real_objects=False`, and so must kirby-ai, kirby-api and any script that builds terms. `FightTermsStated` is FORMAT 3 and carries it.

### Peter's rulings (2026-12-07/08)
1. **Which weapons are real objects**, in a fight stated with `real_objects=True` (with False, none is). Any weapon in a MONEY fight (6E2 p.198), or a points-bought weapon carrying the Real Weapon Limitation (6E2 p.200) in ANY fight (`ammunition.real_object`). A points power without Real Weapon is unchanged: no loose ammo, and useless to anyone but its owner once dropped (6E1 p.380).
2. **Peter's ruling 2026-12-08, beyond the book: a Real Weapon in another man's hand can be fired by him, subject to Weapon Familiarity.** 6E2 p.200 speaks of upkeep, draw time and jams, not of who may use it, so this is a GM ruling and is cited as one. The OWNER of a points-bought Real Weapon takes no Weapon Familiarity penalty with it (CALL); anyone else does. Money gear is unchanged (WF applies to everyone, 2026-12-02).
3. **An empty gun is always offered for pick-up**, and no offer says it cannot be reloaded (begun in 0.46.0).
4. **Ammunition fits only if the calibre fits.**
5. **Loose ammunition comes from both** clips that come loose in the fight and clips a GM places before it.
6. **Who can be relieved of ammunition: all three** a dead man, an unconscious man, and an ally who hands a clip over.
7. **Carried ammunition is stated at fight start, and a load can be taken out of a gun**, since nearly every gun is bought as one clip and a downed man would otherwise carry nothing.
8. **Fit is calibre; loading is capped at what the gun holds.** A 15-round .44-40 clip fits a 6-shot revolver: 6 go in, the other 9 stay a carried clip.
9. **Ruling 2 covers Real Weapon melee weapons too** (a sword or club bought with points plus Real Weapon).

### What changes
1. **`Calibre`** (new `ammunition.py`), a value object, never a bare string. **`CalibresStated`** (new event) and `state_calibres`, stated per real-object weapon with Charges at fight start like Weapon Familiarity groups. **Required**: `check_calibres` raises `CalibreMissing` naming the weapon, from `check_fight_ready`; so does `check_clips_issued` (`ClipsNotIssued`, naming the weapon and `issue_clips`) when a real-object weapon with Charges has no clips issued. A weapon without Charges (a Real Weapon sword) needs no calibre. Calibres are closed per fight: a carried or placed clip whose calibre no weapon states is refused by name. A calibre names the cartridge AND its load where the load changes the attack (buck vs slug).
2. **Clips as things.** `Clip(clip_id, calibre, rounds, capacity)` with a place, `InGun | Carried | ClipOnGround`, folded from the log (`ammunition.clips`), never stored on a combatant. New events: **`ClipsIssued`** (each real-object weapon with Charges: one clip in the gun, the rest carried by its owner; two men's identical pistols get DISTINCT clip ids; absent from a fight whose only real objects are swords), **`ClipsCarried`** (`carry_clips`, the caller says what a man carries; no default load-out), **`ClipsPlaced`** (`place_clips`, GM ammunition on the ground, engine API only), **`ClipsMoved`** (a clip taken, handed, picked up or unloaded; `to` is the place object, serialized like Grip in `GripsStated`, never a dict), and `ClipChanged` gains **`clip_id`** (FORMAT 2).
3. **New offers**, each a Half Phase (6E2 p.60 for picking up; the rest are CALLs for Peter to check, see below) and needing one free hand: **`take_clips`** (every carried clip off a man within reach who is dead or knocked out), **`hand_clip`** (one carried clip to an ally within reach), **`pick_up_clip`** (a clip on the ground, with a Half Move first as `pick_up_weapon`), **`unload`** (the load out of a gun in his hand, on the ground, or in a downed man's hand or holster within reach). A gun on the ground with no map position is reachable when the fight has no map, as `pick_up_weapon` treats it. Any clip may be taken, handed or picked up; only fitting ones can be loaded.
4. **`reload` / `fast_reload` per clip** (6E1 p.369; Half Phase with a made Fast Draw, 6E1 p.76): one offer per carried clip that fits the gun in hand, in place of "bought with more than one clip". Loading REPLACES the load; the ejected clip keeps its rounds and becomes carried by the man who reloaded. Other powers keep today's test (Equipment Guide p.57).
5. **Per-clip counting for real-object weapons.** Firing spends from the clip in the gun; `has_charges_left` / `spent_charges` read it. Firing more than the clip holds is refused at apply (`ClipWrong`), not at read. Every other power counts exactly as before.
6. **Multiple Attack and Autofire are capped at the rounds in the clip**: a burst offered from a 2-round clip offers at most 2 shots, an empty one is not offered, and a Multiple Attack (offer kind `rapid_fire`) is offered no longer than the clip.
7. **Ammunition wording** states calibre, rounds and what it fits ("Take Bart's 2 clips (.45 Colt, 6 and 6) --- fits your Colt Peacemaker"); `Ammunition.describe()` counts the CARRIED clips that fit. Offer summaries changed, so recordings that pin summary text need re-taking.
8. **The widened gate.** `held_gear`, `weapon_groups` and the pick-up offer now ask `real_object`, so a Real Weapon points gun is usable by another man with the WF penalty, and `weapon_groups.check_statement`'s refusal in a POINTS fight is lifted for Real Weapon weapons only. **The pick-up wording is fixed:** "it is no use to you, but he cannot have it" is said only of a weapon that is NOT a real object (it was wrong in a MONEY fight).

### Decisions that change behaviour (recorded as "Ruling:" lines in the build ledger)
- **No reload to fewer rounds.** No reload is offered for an empty clip or one that would leave fewer rounds in the gun than it holds: a man never chooses to load less. Extends the old "no reload while full" rule.
- **A Multipower with a Focus on each slot and Charges on the reserve is REFUSED at `issue_clips`**, loudly: which slot holds the clip is undecided. Such builds cannot run `real_objects=True` fights.
- **`multiple_attack` is dropped, not trimmed**, when the clip holds fewer rounds than named enemies: which men to omit is the chooser's choice. `rapid_fire` (one target) is still offered.
- **Cartridge naming** (kirby-arsenal `Spec.cartridge`): the designation only, plus buck/slug for shotgun shells, so a .22 pistol and a .22 rifle share cartridges. Cost if wrong: strings only. For Peter: `coach-gun-12` stays "12 gauge" (source unclear buck vs bird) and so does not take a modern "12 gauge 2-3/4 in buck"; ".308 Winchester" and "7.62x51" are kept separate.
- A loaded clip's capacity is rewritten to min(capacity, what the gun holds) on loading (flag to Peter).

### Calls for Peter to check
Stated as fact above; each is a call in the spec, not yet confirmed by Peter.
- The OWNER of a points-bought Real Weapon takes no Weapon Familiarity penalty with it; anyone else does.
- A calibre names the load only where it changes the attack (buck vs slug).
- Calibres are closed per fight: no substitutes, and ammunition for a gun nobody has cannot be placed.
- Autofire is capped at the rounds in the clip.
- `take_clips`, `hand_clip` and `unload` are each a Half Phase.
- A loaded clip's capacity is rewritten to min(capacity, what the gun holds).
- kirby-arsenal `coach-gun-12` is named plain "12 gauge", so it will not take modern buck shells.
- ".308 Winchester" and "7.62x51" are kept as separate calibres.

### Replay: fights stated before this release replay exactly as before
A `FightTermsStated` row stored at FORMAT 2 (before `real_objects`) is upgraded to `real_objects=False`, a historical fact written by the upgrade as format 1 gains `gear="points"`; a FORMAT-3 row without it is refused (`ending.real_objects_of`) and every clip rule above is off for it; a `ClipChanged` without `clip_id` upgrades from FORMAT 1 and keeps the old per-supply count. Reason: a stored fight is a historical fact, and re-deriving it under rules it was not played by would change what happened. The existing suite passes unchanged under `--replay-parity`.

### Benchmark
`examples/the_ok_corral.py` (seed 18811026, `KIRBY_CORRAL_BUILDS=~/Documents/Champions/builds/corral`) states `real_objects=False` and gives the baseline exactly: **19 phases, Earps win, `{'Earps': 4}`**.

### Known limits / not built
- Not built: ammunition as a campaign gear item, Increased Reloading Time (6E1 p.369's table), topping off a part-loaded gun round by round, jams and misfires (6E2 p.207).
- Points powers with plain Charges are still offered a 3-shot Multiple Attack beyond the Charges left (pre-existing, no crash, outside clip fights).
- **Refused, not built: a real-object weapon whose Charges are not one supply.** A Multipower with Charges bought on each slot, a List of guns with Charges on the List (each item its own supply, HD manual p.25), or a part with its own Charges under a charged reserve raises `ClipWrong` naming the weapon (`check_calibres`, `issue_clips`, `check_fight_ready`): which part's Charges a clip is is undecided. Buy the Charges once on the weapon or the reserve, or leave Real Weapon off. Before the final review these were silently counted the old way.
- A `ClipChanged` with no `clip_id` on a clip gun is refused (`ClipWrong`, at apply and on read).
- Real-object fights reread the log per shot and reload (quadratic in fight length).
- Downstream, separate plans after Peter's go: kirby-ai pin bump; kirby-api states `real_objects`, calibres, carried and placed ammunition at fight create; kirby-app GM UI; Krackle re-recordings.


## 0.46.0 — 2026-12-07

**An offer says what is left in a weapon.** The engine counted every Charge and took an empty gun's attacks off the menu, but no offer a chooser reads stated the count: at the O.K. Corral (qwen4 seat, seed 1) Doc Holliday dropped his empty shotgun to draw his Colt, then picked the same shotgun back up, reasoning that his revolver "may be empty". Wording only: no offer is added or removed, and no rule or number changed.

1. New `charges.Ammunition` (Charges left, clip size, spare clips; 6E1 p.332, p.369) and `charges.ammunition_of(session, owner_id, purchase)`, counted against the owner's supply (the key `has_charges_left` checks). None for a weapon nothing limits: unlimited is not full, and has no count to state.
2. The draw, put-away and drop offers (`holster.hand_offers`) and the pick-up offer (`martial_offers.pick_up_offers`) end with `Ammunition.describe()`: "4 of 6 Charges left", "…, 2 spare clips", "empty; 1 spare clip, a Full Phase to change (6E1 p.369)", or "empty, no spare clips".
3. `WeaponsInPlay` gains a REQUIRED field `ammunition`, keyed `(owner id, weapon id)`, so the pick-up offer can state it (enumeration holds no session). Only `weapons_in_play` builds one.
4. RULING (Peter, 2026-12-07): an empty gun with no spare clips is still offered for pick-up, and its offer never says it cannot be reloaded: he may find rounds that fit lying around or on a dead enemy. Loose ammunition and calibre are not modelled yet.

Offer summaries changed, so recordings and captures that pin summary text need re-taking.

Also in this release:
- Book-text quotes are paraphrased, each keeping its printed-page cite.
- Book cites now name the PRINTED page of the book, in comments, docs, menu and refusal text, event payloads and test names; no rule or number changed. Earlier released notes below used the codex's PDF page numbers (printed + 2 for 6E1/6E2/APG, +1 for the Equipment Guide, +7 for Western Hero, +4 for the Hero Designer manual), so a page in an older entry may be higher than the printed one.

## 0.45.0 — 2026-12-06

**An object has a size, and a shot at it is an Attack Roll.** 6E2 p.172: how easy an object is to hit depends on its size; a human-sized inanimate object typically has DCV 3, and a larger or smaller one applies the Target Size modifiers (6E2 p.51) to the attacker's OCV. Both object doors hit automatically until now. Closes 0.44.0's Known limit (batch B item 9) and builds RULING F1 (Brace against an object). **And a Multiple Attack at one target follows 6E rules** (6E2 p.75-76: one flat penalty, a miss ends it) at both doors. Workspace `kirby/.superpowers/sdd/2026-12-05-followups/` (size-brief, size-review, size-report). Requires **kirby-terrain >= 0.5.0** (`TargetSize`, `largest_extent_m`, `target_size_from_extent`) and **kirby-world >= 0.2.3** (`Construct.target_size`, `Construct.has_geometry`).

### POINTS fights: what changes
1. **A shot at an object rolls to hit** (6E2 p.172, p.51). `attack_construct` and the Multiple Attack at a construct both run `actions/object_attack.object_sequence` (one attack, or several), whose every attack is `object_attack_roll`: DCV 3 (`OBJECT_DCV`); the object's Target Size modifier on the attacker's OCV (kirby-world's `Construct.target_size`, measured by kirby-terrain on RULING F13's scale: +1 per factor of root two past 2m, rounded toward human size, the scale 6E2 p.189's Vehicle Size Table uses); the Range Modifier (6E2 p.40) to the object's nearest point; the cover something else gives the object (6E2 p.45); every condition of the attacker's own a shot at a man folds (`actions/recording.attacker_deltas`, split out of `_fold_session_cvs`: his CV modifiers, an Impaired arm, Brace, STR Minimum, Weapon Familiarity, hands); **6E2 p.9's sense row when he is Flashed** (none of his Targeting Senses reaches anything: 1/2 OCV hand-to-hand, 0 at Range, as at a man; review I3); and **a Grab he is in** (1/2 OCV against anything but the man holding him, 6E2 p.66, codex p.68; review M3). A miss rolls no damage and leaves the object whole. The rows record `hit`, `to_hit_dice`, `effective_ocv`, `target_dcv`, `margin`, `range_penalty`, `distance_m`, `target_size`, `size_ocv`, `cover_level`, `cover_ocv`, `cannot_target`.
2. **A Multiple Attack at one target (offer kind `rapid_fire`) is 6E's** (review I2): every attack at the same flat (N-1) x -2 (6E2 p.75-76; p.76's example is three shots at one man, each at -4), replacing the 5E 0/-2/-4 ladder in which the first shot was free; and **a miss makes every remaining attack miss** (6E2 p.75), at the person door (`_resolve_multiple_attack_at_one_target`, `_resolve_shots(stop_on_miss=True)`) and at the object door. Rows gain `shots_taken`; the object row also `auto_missed` and `not_taken`.
3. **At an object the sequence stops once the object falls** (6E2 p.75: he may stop after any successful attack; review M8). DICE ORDER: each attack draws its three to-hit dice, then on a hit its damage dice, before the next attack; nothing is drawn after a miss or after the object falls. **Every fight that shoots scenery draws different dice from here on**, and so does every one-target Multiple Attack at a man that misses before its last attack.
4. **Brace is offered for a shot at an object** (RULING F1, 6E2 p.62): `attack_construct` counts as a shot Brace steadies (`actions/brace._a_steady_shot`), and its +2 against the Range Modifier is folded into the object roll.
5. **Every combat value is folded in the book's order** (RULING F14, controller 2026-12-06; 6E2 p.36-37, codex p.38-39; reviews N5, R1, R2). One fold, `cv_modifiers.fold_cv`: the base plus every additive modifier (Skill Levels, the maneuver, the Range Modifier, size, cover, a Multiple Attack's penalty, Brace, an Impaired arm or leg, a Set, the -3 against his grabber, a condition's own flat delta), then AT MOST ONE halving however many sources ask (a Grab, 6E2 p.66; Stunned, p.106; Surprised, p.52; 6E2 p.9 hand-to-hand), then the cut to 0 (6E2 p.9 at Range) last of all. OCV may go negative before the halving and halving a negative makes it worse. Every reader folds through it: `resolve_to_hit` (both doors, the Area aim, the odds that price an attack), `_effective_cv` (the condition-only CVs the brief reads), and from fix round 4 the Block, Rolling With A Punch, the Block odds, the Grab's roll and the menu (item 7). The conditions come to the roll UNFOLDED (`cv_modifiers.cv_parts`; new `AttackInput.ocv_factors` / `dcv_factors`; `recording.attacker_deltas` now returns `AttackerFold`). What changes, OCV 9 / DCV 5: held at 20m is 3 (was 1); Flashed and held hand-to-hand against a third man is 5 (was 3: halved twice); Flashed at Range past 8m is 0 (was -4: the Range Modifier added after the cut); Stunned and Surprised is DCV 3 (was 2: halved twice). Supersedes the sequential halving (`_fold_cv_factors`, removed) and fix round 2's `halved_by_a_grab_delta` (removed); the Surprise-and-p.9 "halve once" judgement is now the book's rule for every source. The Area aim now takes an Impaired arm's -3 (it used `effective_ocv_for` and left the arm out).
6. **A DCV is never below 0** (fix round 4; 6E2 p.37, codex p.39: whatever modifiers apply). `fold_cv` now takes a REQUIRED `cv: CombatValue` (`OCV`, `DCV`, `OMCV`, `DMCV`; new, `cv_modifiers.CombatValue`) and floors a DCV at 0 after the halving; an OCV still goes negative, and the target number `OCV + 11 - DCV` charges it (the book's "add it to his DCV, roll at OCV 0"). DMCV is floored the same way (RULING below). What changes: a DCV 3 man under -5 is DCV 0 and is hit on OCV + 11 (was DCV -2, OCV + 13); a DCV 1 man with a leg wound while Stunned is DCV 0 (was -1, the negative "halved worse", a rule the book gives OCV alone).
7. **Every other physical CV reader folds through the same fold** (fix round 4; size-rereview3.md B1-B4, B7). New `cv_modifiers.folded_ocv` (his conditions, the Grab between the two men, and the caller's own additions, folded once) and `blocking.block_ocv`.
   - **The Block roll** (6E2 p.59-60): the Block maneuver's OCV and each further Block's -2 are additions BEFORE the halving, and the Grab is read. A held Martial Blocker (OCV 9, +2) rolls at 6 (was 11: no Grab, maneuver after the halving).
   - **Rolling With A Punch** (6E2 p.90): the -2 is an addition before the halving, the Grab read. A held man rolls at 4 (was 7).
   - **`odds.block_chance(defender, attacker, *, session)`** (BREAKING: `session` is required) prices the roll the Block makes: `block_ocv` against the attacker's `folded_ocv`. The held Martial Blocker above is 8- (56/216), where the sheet priced 13- (181/216).
   - **The Grab's own Attack Roll** (6E2 p.66) is an attack on a man like any other: `resolvers.person_attack_input` (new; the attack resolver builds its input there too) with the maneuver's -1 (`grab.GRAB_OCV_MODIFIER`) as an addition, folded by `fold_with_surprise` on 6E2 p.9's HTH row, rolled by `resolve_to_hit`. A grab at a Stunned man is against DCV 3 (was 5); a man held by a third who grabs is at (9-1)/2 = 4 (was 8); a Dodge, a Surprise, a Set and a hold already in progress now count. **BREAKING:** `Grab.declare_and_resolve` takes `effective_ocv` / `effective_dcv` (already folded, the -1 included) in place of `attacker_ocv` / `target_dcv`, and its `ActionDeclared.parameters` carry those two keys. DICE: a Grab that owes a Surprise roll now draws it (after the Grab's to-hit dice).
   - **The menu's "OCV X vs DCV Y -- needs N-"** on an `attack` offer at a man is the roll's own number: the loop restates it (`resolvers.menu_to_hit` -> `shown_to_hit`, the door's `_fold_session_cvs` and `resolve_to_hit`; `enumeration.restate_to_hit`, `to_hit_phrase`, `judged_to_hit_phrase`, `LegalAction._to_hit_shown`). A man held by a third, 4m from his mark, is shown OCV 5, needs 11- (was OCV 9, needs 15-). Enumeration called without a session still prints the sheet. A shown number now includes the Range Modifier, a Set, firing into melee and every condition.
   - Fix round 4 also fixes the `fold_cv` docstring (it named itself for the removed `_fold_cv_factors`), four docstrings that still described halving each source in turn, and `attacker_deltas`' annotation (`-> AttackerFold`).
8. **Grappling by the book** (fix round 5; size-rereview4.md I-B, M3, N1, N2; each rule checked in the codex):
   - **Firing into melee is a Ranged attack's rule** (6E2 codex p.45). `person_attack_input` charges its Behind Cover penalty, and `_maybe_stray` sends a near miss to the other body, only when the power is Ranged. A punch at a man in a hold is OCV 9 (was 7) and a Grab at him 8 (was 6); a fist that misses by 1 strikes no one else (it struck the grabber). The menu shows the same.
   - **The grabber is at -2 DCV** (codex p.58's table; codex p.68). A Grab that misses leaves him at DCV 5 - 2 = 3 until his next Phase (it was 5: nothing applied the -2), recorded on the Grab's row as `maneuver_dcv_delta` (`grab.GRAB_DCV_MODIFIER`) and folded by `martial_arts.maneuver_dcv_delta` like a martial maneuver's. A Grab that takes hold puts him at the hold's 1/2 DCV IN PLACE of the -2 (codex p.68's example), so 3, not 2. The offer's summary said "-2 DCV until released", wrong both ways; it now says what the book does.
   - **A Grabbed man uses no Combat Maneuver but Strike** (RULING F16, controller; codex p.68's default, and codex p.58's table lists Dodge, Block, Set and Brace among them) **and cannot move** (RULING F17, controller; codex p.65). `enumeration.HELD_MAN_REFUSED_KINDS` / `refused_while_held` / `held_man_menu` refuse every maneuver but Strike (Grab, Trip, Disarm, Haymaker, Move By/Through, Multiple Attack, Sweep, Throw, Shove, Dodge, Block, Set, Brace, Roll With A Punch, a bought martial maneuver unless it is a plain Strike) and every movement (Move, Half Move, Disengage, every reposition, Move To Cover, Climb, Dive For Cover, any offer that moves him first). Applied in ONE place, last, over the whole menu (`_situation_for`), so Brace and the Half Move added late cannot pass it; a held man has nothing to Abort to (`reaction_menu`); and `resolve_chosen` refuses the same for a held man (`loop.registry.RefusedWhileHeld`, an `UnresolvableAction`), so a hand-built or stale offer cannot walk him out of a hold. His own attacks, Strike, a martial Strike and the escapes stay. Before this a held man was offered Dodge, Block, Set, Brace and a 12m Disengage, which left him 12m off and still held.
   - **A Block works against a Grab** (codex p.59): a standing Block is rolled against the Grab, and `grab` is now Abortable (`loop.reactions.REACTABLE_KINDS`). A blocked Grab takes no hold; its row says `blocked`. **BREAKING:** `Grab.declare_and_resolve` takes a required `blocked`.
   - DMCV's floor now cites 6E2 codex p.41 and 6E1 p.150 (review M1).
9. **The menu**: no object without a segment or footprint is offered (review M2: offered means resolvable; one that arrives anyway is refused as `UnresolvableAction`); a melee offer's reach is measured to `object_attack.aim_point`, the same nearest point the roll uses (review M4; it measured the centroid); the summaries state the object's size and the 6E maneuver name. A destructible object with no extent cannot be built at all (kirby-world 0.2.3 refuses it by name), so it cannot take the menu down (review N3).

### Import surface (BREAKING)
- `RapidFire` and `kirby_combat.actions.rapid_fire` are removed ("Rapid Fire" is a 5E maneuver; 6E has Multiple Attack, which may be made at one target). Use `MultipleAttack.compute(base_ocv, num_targets)`. `loop.resolvers.RAPID_FIRE_SHOTS` is now `ONE_TARGET_ATTACKS`.
- **The offer KIND stays `rapid_fire`** (RULING, fix round 1): it is a stored and wire name, in every logged `ActionDeclared.action_type`, every row's `kind`, `constructs.damage_by_object`'s fold, and kirby-ai's `intent/objectives.py` and `standing_orders.py`. Renaming it would break replay of stored fights and the seats. Internals, docstrings and summaries now say Multiple Attack. Cost if wrong: one 5E word survives on the wire.
- New in `actions/object_attack`: `ObjectShot` (review M7: ONE result type for a shot at an object, hit or miss; `damage` is None on a miss), `ObjectSequence`, `object_sequence`. `attack_construct`'s `ResolvedAction.result` is one `ObjectShot`; the Multiple Attack door's is a list of them.

### Rulings (2026-12-06, object-size task and fix round 1; each recorded where it is made)
- **The size scale is RULING F13** (controller): kirby-terrain's. It follows the book's worked examples (every row of 6E2 p.189's Vehicle Size Table, the 6E2 p.61 automobile, p.51's exact multiples, Growth on 6E1 p.162, the 6E2 p.176 log) and **departs from p.51's printed ranges**, which conflict with p.189: a thing between rows gets the step it has reached, so 2-4m is 0 or +1 (range: +2), between the larger multiples up to 2 less than the range's row, 1-2m is 0 or -1 (range: -2), between the smaller multiples up to 2 less penalty. Human-sized spans about 1.42m to 2.82m. The four differences are spelled out in kirby-terrain's `size.py`.
- **Below human size the scale is mirrored** (RULING, fix round 2, review N2): no book example sizes anything between human and half human. Cost if wrong: small objects are up to 2 points easier to hit than p.51's ranges make them. Peter's call.
- **The largest dimension decides** (6E2 p.51 measures a man by height; 6E2 p.188 a Vehicle by length), one reader in kirby-terrain (`largest_extent_m`) used by terrain and world alike. p.188 also allows a volume reading; Peter's call.
- **The size modifier goes on the attacker's OCV, DCV stays 3** (6E2 p.172's wording).
- **Range and melee reach are to the object's nearest point**, at the shooter's height clamped to the object's own.
- **Cover at an object is the Behind Cover OCV penalty even with Hit Locations on** (an object has no locations). The object, its faces and its footprint are taken out of the scene first.
- **Knockback meets no made-up BODY** (fix round 3): an impermeable construct with DEF but no BODY is refused by name (it took `body or 6`); one with no DEF is indestructible and its `WallCollision.body` is None.
- **DMCV is floored at 0 like DCV** (fix round 4, `CombatValue.floored_at_zero`): the core books state the floor for DCV only; DMCV stands where DCV does in the mental Attack Roll (6E1 p.150), and no page gives a negative DMCV a meaning. Cost if wrong: a mentalist driven below DMCV 0 is hit a point or two less easily than he should be.
- **No position, no scene: refused by name.** A shot at an object from a man with no position, or in a fight with no scene, raises ValueError rather than reading "no range, no cover" (review M5).

### Known limits / not built
- **RULING F15** (controller, fix round 4): `AttackInput.ocv_factors` / `dcv_factors` keep their `()` default, as recorded debt. `()` silently means "no condition halves this roll", so a door that forgets to fold the session's conditions gets unhalved CVs with no error (the Grab roll was such a door until this round). Making the two required would not catch it (every site would write `()`, and the dataclass defaults its other fold inputs: `grab_*_factor`, `surprise`, `ocv_modifier`, `dcv_modifier`, `melee_cover_ocv`). Cost: a new door that skips `fold_with_surprise` rolls against the sheet, silently, until a seam test catches it. The planned fix is to make "already folded" explicit (`resolve_to_hit` refusing an input that did not come through a fold).
- The menu's other OCV-only summaries (a Punch's "OCV n", a Multiple Attack's and a Sweep's per-attack OCV, an attack at an Image) still print the sheet; only the `attack` offer's "needs N-" is restated. A Surprise roll still owed when the menu is built is read as the log stands (`recording._surprise_for`); the door rolls it.
- Trip and Disarm (`resolvers._maneuver_attack`) fold the fight's conditions at the door but read no Grab or Set (pre-existing); they do not go through `person_attack_input`. (Firing into melee is a Ranged rule, so their paying none is right.)
- A Grabbed man's attacks at third parties are not limited to the ones the hold leaves free (6E2 codex p.68): the engine does not know which limbs a power uses (RULING, fix round 5). His 1/2 OCV against them stands. A GM cannot yet permit a held man a maneuver the default refuses.
- **Teleporting out of a Grab is not built.** 6E2 codex p.65 says Teleportation lets a man escape most Grabs; the engine's `escape_teleport` is the Entangle's (6E1 p.218). Until a Grab escape by Teleportation is built, a held man's Teleport move is refused with all movement (F17), since it would leave him elsewhere and still held.
- An Autofire attack (`autofire_resolvers`) still takes the firing-into-melee penalty whether or not its power is Ranged (pre-existing; a hand-to-hand Autofire is rare).
- F14 reaches the PHYSICAL CVs only. The mental Attack Roll (`mental/attack_roll.py`, `half_phase_resolvers`, `area_effects`) still takes OMCV/DMCV folded by `effective_*_for` (one halving now, F14) and adds its own modifiers after it. The placement rolls for a Darkness field, an Image and a Barrier read raw OCV plus their modifier and fold no condition at all (pre-existing).
- An Area attack's constructs need no roll of their own (6E1 p.321), so `actions/area_attack.py` is unchanged. A Selective or Nonselective Area still attacks no construct. 6E1 p.321's lower-DCV option for a very large target is not built.
- 6E2 p.9 at an object asks only his Flash: a Darkness field on the ray, or a wall hiding the object whole, is not asked (the engine's Darkness test is between two combatants). No Nontargeting PER Roll is made at an object.
- 6E2 p.75 charges END/Charges for every attack in a Multiple Attack, the automatic misses included; the object doors spend no END or Charge (pre-existing), and the person door's spend is unchanged by this release.
- A money weapon's STR Minimum DC penalty (6E2 p.201) does not reach the object's damage (pre-existing).
- Other rules that name Target Size are not wired to an object's size yet: Knockback into a small object (6E2 p.118), Throwing into an object (6E2 p.84), Blocking a Ranged attack with a large object (6E2 p.61), an object used as a weapon (6E2 p.176).

### Downstream
- **kirby-ai** must pass the fight to `odds.block_chance` (`session=`): `reactions._block_chance` does on kirby-ai's `feat/object-size` branch, which must ship with the pin. It reads no object row key and imports neither `RapidFire` nor `RAPID_FIRE_SHOTS`; two comments in `intent/objectives.py` still say "RAPID FIRE". It pins `kirby-combat<0.45.0`, so only the pin widens.
- **kirby-api** (parked) builds `Construct`s by keyword; the size is derived, so no constructor changes.
- **Release order:** kirby-terrain 0.5.0, then kirby-world 0.2.3 (carries the unreleased 0.2.2), then kirby-combat 0.45.0, then kirby-ai's pin.

## 0.44.0 — 2026-12-05

**Follow-ups to 0.43.0.** Batch A: lingering attacks hurt where they landed, a one-defense Damage Over Time dose takes its location, a Hardened PD/ED framework slot reads the same live and rebuilt, a landing that finds the cover starts no doses. Batch B: an attack's maximum Range is the book's (10m a base point) and a Line Of Sight attack reaches whom he perceives with no Range Modifier, a Ranged Aid or Healing reaches, a Compound Power slot follows the split, a Resistant Protection with no split is refused, the remaining attack-field defaults removed. Batch C: doctrine closes and strikes the man it can reach; the Heroic templates use Knockdown, not Knockback (RULING F5); the Knockback roll is on the row; the row says which damage dice counted; a Flashed man's page sees whom his menu sees; a Line Of Sight Aid is gated like the shot; Knockdown moves him (the O.K. Corral now ends 19 phases, {'Earps': 4}). Batch D: whether he is Surprised, and every other perception contest, is rolled with the fight's dice, recorded as `PerceptionRolled` and replayed through one path (`sight.Sight`), so the menu, the page, the fog board, Surprise and a Held Action's "whoever attacks her" give one answer; every owed roll takes a REQUIRED roller and refuses by name without one (`fight_dice.owed`), and no module reads `CombatSession.dice_roller`; quoted book text is paraphrased with its page. Workspace `kirby/.superpowers/sdd/2026-12-05-followups/` (batches A-D, their fix rounds and the final review). Every rule cites its book and page; our own rulings are labelled RULING with who made them. Requires kirby-cost >= 0.13.1 (`is_ranged`, batch B item 7).

### POINTS fights: what changes
Every change here is a defect fixed or a ruling on a rule the book leaves open, so each applies in ANY fight:
1. **A Constant attack's later doses hurt where it landed** (RULING F2, controller 2026-12-05, matching Peter's 2026-12-05 Damage Over Time ruling (0.43.0 item 14) and R19; 6E1 p.129 gives the hit and then the doses with no further Attack Roll, and says nothing of where they land; 6E2 p.110-111). Each dose rolled a fresh 3d6 Hit Location, so a beam on the leg could burn the head on the next Phase while its armor stayed judged at the leg. The Constant landing row, written at the ordinary attack door (`actions/recording.py`), now records `aim` and `hit_location_dice`, and every dose resolves there (`lingering.landing_location`, shared with Damage Over Time) and draws no location dice. Every Constant fight draws different dice from here on (no location 3d6 per dose), with or without Hit Locations.
2. **A defense-applies-once Damage Over Time dose takes its Hit Location's multipliers** (RULING F3, controller 2026-12-05; 6E2 p.110-111, 6E1 p.332). `lingering._dose_against_one_defense` never read the location, so with Hit Locations on an acid in the head hurt like one anywhere. The dose now takes the landing's location (the aim, else the landing's 3d6, as at the attack door) in the order `resolution/hit_location.py` and `damage_taken.through_defenses` use, the one shared pool standing for the defenses: a Killing dose's STUN is its BODY times STUNx BEFORE the pool, with no STUN Multiplier; a Normal dose's STUN is multiplied by N STUNx AFTER it; BODY is multiplied by BODYx after it, packet by packet (R14's shared pool unchanged). The pool spends in unmultiplied points, the defense's own. Its row now names its `location` (None with Hit Locations off). Worked example (tests/loop/test_one_defense_dot_takes_its_location.py): 1d6 Killing in the Head against PD 4 / rPD 2, doses of 1, 3 and 2 BODY, take 1, 15 and 10 STUN and 0, 4 and 4 BODY (it was 0, 2 and 2 STUN, 0, 2 and 2 BODY). Hit Locations off: unchanged.
3. **A Hardened PD or ED framework slot reads the same live and rebuilt** (parked after R26; 6E1 p.149, p.327, p.404-406). Live, such a slot held at its split is an on-sheet item carrying its Hardened share; a rebuilt combatant kept what was written: marked AFFECTS_TOTAL "Yes", its Hardened item at ANY split (a slot held at 0 still resisted Armor Piercing); marked "No" (HD's usual marking), no item at all, even held in full. `_slot_contribution` now gives a PD/ED slot's Hardened item (one reading, `hero_view._defense_items_of`, shared with `defense_view`), and the rebuilt `defense_view` takes out each slot's WRITTEN items (`slot_defenses`, below), not its full rung's, as R26 did for `slot_defence_terms`. Only rebuilt combatants change. The ledger counted 0 of 795 library characters with such a slot (2026-12-04); not recounted here.
4. **A Constant or Damage Over Time attack whose landing finds the cover starts no doses** (RULING F6, controller 2026-12-05, review M2 of batch A; 6E2 p.45: with Hit Locations, a Hit Location roll on a covered location hits the cover and does him no damage). The landing did nothing to him, but `result.hit` was True, so the effect began and every dose resolved at the covered location (item 1 and 0.43.0 item 14: where it landed), with no cover level and at full damage. Now neither door begins lingering when its unaimed landing roll finds the cover; the one test is `resolution.hit_location.landing_finds_cover`, shared with the attack door's own no-damage step. The Damage Over Time landing row carries `found_cover`. An aimed shot rolls no location and is unchanged. Only fights with Hit Locations on and a target Behind Cover change.
5. **A Resistant Protection with no declared split is refused by name, not read half and half** (6E1 p.277: the buyer says which defenses it gives; batch B item 1). `hero_view.resistant_protection_split` gave a protection with levels and no PD/ED/MD/Power Defense split half PD, half ED (a default). In HD the split IS the power: `ForceField.getLevels()` is PDLEVELS + EDLEVELS + MDLEVELS + POWDLEVELS, loading resets LEVELS to that sum and saving writes all four, so a build HD wrote always states it. Library survey (2026-12-05): 505 Resistant Protections in the 795 `.hdc` files, 0 with no split, 0 whose split does not sum to its LEVELS; Ravel, Bokor and PowerLad state theirs. A protection with `levels` and no split now raises `ValueError` naming it; one of no levels gives nothing (HD's reading); one whose split does not sum to its LEVELS is refused too (fix round 1, M6: HD resets LEVELS to the sum on load, so the two disagreeing is a lossy record). **This refuses real stale records** (review I5): the HDC files are clean, but rows written by older imports are not. On the local corpus DB 601 `character_objects` Resistant Protection rows carried levels and no split: a published villain from the corpus (a fightable character; the import's backfill keyed on (xmlid, name, levels), which his two protections share, so it never filled them; he fought 15/15 twice, his .hdc says 0/30 and 24/6), HSEG "Science Fiction Defensive Equipment" (15 rows inside Compound Powers), and three `[Library]` collections (584 rows). That villain and the HSEG list were backfilled from their .hdc, locally on 2026-12-05 and on prod on 2026-12-06 (prod had the same 601-row gap); the three libraries come from `.hdp` power libraries, are no fighter, and still hold none. Two corral build docs exported on 2026-09-08 (`Gunfighter.json`, `Skilled Gunfighter.json`, which name a Resistant Protection "Combat Luck") predate the split fields and were re-exported from their .hdc. Any build doc or row written before the split fields existed raises when fought until it is re-exported.
6. **An attack's own fields are read, not defaulted** (batch B item 2; no fight changes on the corpus). Melee or ranged is `AttackPower.is_ranged` everywhere the menu and the threat picture asked (`enumeration._is_melee`, `ranged_damaging_attacks` behind the construct and Rapid Fire-at-construct offers, the Rapid Fire and Sweep/Multiple Attack offers, `threat_picture._can_reach`); they asked `range_m > 0` or a `getattr` chain falling back to it, so a ranged attack with no metres (a Line Of Sight power, 6E1 p.132) read as melee. The menu reads his Reach off his stats (`s.reach_m`; a stat block now states it, `StatBlockCombatant.reach_m`, the 6E2 p.56 base its own Strike carries) instead of `getattr(s, "reach_m", 1.0)`. `hero_view._build_attack_power`'s `str_for_augmentation` is required (it defaulted to 0; the Area Flash/Entangle view now passes his STR). `odds` reads `damage_type`, `defense_type`, `damage_dice`, `half_die` and the template's `killing_stun_mult_fixed` directly.
7. **A Compound Power bought as a Multipower slot follows the split** (6E1 p.404-406, p.121; batch B item 3). The slot is no attack or defense itself, so the readers that price a slot by its kind read its PARTS as bought: switched off (held at 0), its Blast stayed on the menu; and a rebuilt combatant's slot effect held none of its parts, so rebuilt he kept its attacks and defenses at any split. Live, an off slot now takes its parts with it in the attack walk (the defense walk already did); a slot's `SlotEffect` holds every part in play (`hero_view._slot_contribution`, read as the live walks read them), and a part's written defense share is gathered to its slot (`slot_defenses`, `slot_defence_terms`). kirby-cost prices a Compound slot only as bought (no ladder: `allocation.shares`, "a Compound Power is on as bought"), so like every slot it cannot ladder (ruling R9) it is on in full or off, and a share in between is refused by `framework.validate_split`; scaling its parts by a part-share would need kirby-cost to price one, and is not built. Library: 36 Compound Multipower slots in 27 files (34 fixed, 2 variable); 1 holds two attack parts; none holds a characteristic part. Every fight in which such a slot is switched off changes.
8. **A Ranged Aid or Healing reaches; a Line Of Sight adjustment power reaches what he can see** (6E1 p.169 Aid, p.233 Healing, p.132 and p.344 Ranged, p.346 Line Of Sight; batch B item 7). `actions.adjust.is_ranged` read HD's `range` field, which says only whether a power is ranged BY DEFAULT and stays "No" on a Ranged Aid, so every Ranged Aid and Healing was offered only at touch. It now reads kirby-cost's `is_ranged` and `range_value` (kirby-cost 0.13.1): a Ranged Aid 2d6 reaches 120m. RULING F4 (controller, 2026-12-05): a Line Of Sight power (`range_value` -1, `adjust.line_of_sight`) reaches any distance at which he perceives the man (`perception.perceive`, sight and line of sight), not metres, and takes no Range Modifier (6E1 p.346); before, its range read as -1 and it was treated as touch. Aid and Healing are no attack, so Brace is unchanged (attacks only). Library: 6 Ranged Aid/Healing powers in 5 files, and 4 Line Of Sight Aid/Healing/Drain/Dispel powers. A hand-built power stub must now state `is_ranged` and `range_value`, as kirby-cost does.
9. **POINTS: an attack's maximum Range is the book's** (6E1 p.131, p.346; batch B item 8). `hero_view._build_attack_power` set it to the Active Points in metres (a tenth of 6E1 p.131's 10m a base point, and growing with Advantages), falling back to `levels` and 0.0. It now reads kirby-cost's `range_value` (HD's getRangeValue, oracle-validated) with no fallback: an attack power without one raises `hero_view.RangeNotStated` naming it (a LookupError, so `_try_attack`'s "not an attack" test cannot swallow it). No Range (NORANGE) and the Hand-To-Hand kinds stay 0. A Line Of Sight attack (`range_value` -1: every Mental Power, and the +1/2 Advantage) is the new `AttackPower.line_of_sight`: no metres, no Range Modifier, ranged. Library (795 files, 2910 attacks): **1529 attacks in 286 characters change** — 1380 ranged attacks get a different reach (nearly all longer), 136 Line Of Sight attacks stop being read as their Active Points in metres, 9 attacks that read as 0m become ranged, 4 ranged ones become 0. Corral arsenal: the guns went from their Active Points (12-69m) to 20-450m (a Colt Peacemaker 34m to 170m; Limited Range guns 20m). For a Standard Range attack the Range Modifier is by distance and does not move; what moves is which targets are in reach (the threat picture, the tactics, the Entangle offers; `enumerate_actions` still gates no maximum range). **A Line Of Sight attack now takes no Range Modifier** (6E1 p.346): before, `no_range_modifier` came from HD's NORANGEMODIFIER alone, so those of the 136 LOS attacks that are not Mental Powers (a Mental Power goes through mental combat, which already took none, 6E1 p.105) took the Range Modifier; they no longer do, at the attack door and (fix round 1, M3) when placing an area (`loop/resolvers._placement_range_modifier`). Of the 13 flips: the 4 ranged-to-0 are a dragon's breath slots (one Multipower, 2 slots, counted twice by the survey's walk), whose framework is bought No Range, which the old reading never saw on the framework; the 9 0-to-ranged are 6 Hand-To-Hand Killing Attacks bought Ranged (thrown shields, a thrown spear, knives, darts; 5 files), which item 8 still forced to 0m and fix round 1 makes ranged (RULING F7, below).
10. **One reading of ranged reach; a Line Of Sight attack reaches whom he perceives** (fix round 1, review I1-I3; 6E1 p.131, p.346; RULING F4). Item 9 made a Line Of Sight attack's `range_m` 0.0, and every reader that gated on `range_m` read it as reaching nobody or as melee: `threat_picture._can_reach` (its lines, `enemies_who_can_reach_me`, `i_can_reach`; e.g. Ravel's Brain Poke and Bokor's Tetrodotoxin Powder), the Entangle-shooting offers (`entangle_offers._in_reach`), and the tactics (`_filters._best_ranged_attack`, `_is_melee`, `_has_ranged_enemy`, `roles.classify_role`, `withdraw_when_outmatched` and `throw_something_heavy`'s `_longest_reach`, `dodge_under_fire`, `keep_range`, `disarm_the_armed`, `grab_the_gun_arm`, `defences._ranged`). They all read `AttackPower.is_ranged` and the new `actions.reach.reaches_at_range` / `ranged_reach_m` (on the import surface): Standard Range by metres, Line Of Sight by perception (mentally for a mental power), without limit in metres. Fix round 2 (re-review N1): the perception is the engine's one door, the new `concealment.perception_of` (the man's switched Invisibility and Hide, the attacker's Flash, the stat-block grounding, and the Mind Scan locks, which carry a mental power to a mind he cannot see, 6E1 p.266, never a physical one); fix round 1 asked a bare `perception.perceive` that knew none of them, so Ravel with Active Camoflage on read as reached by Bokor's powder at 10m while Bokor's own menu offered him nothing but Grab and Trip. `reaches_at_range(session, attacker, target, attack, *, distance_m)` takes the session. RULING: it is a READ and never rolls (`perception.NoDice`, promoted from `brief_detail`); where perceiving him would take a roll (Fringe within 2 m of an Invisible man, a Hidden man's Stealth contest) an LOS power does not reach him yet, and the menu's gate rolls when it offers the shot (superseded by item 24: the roll is made at the top of his Phase and the gate replays it; this read stays for an ENEMY's reach, and the actor's own reads `sight.Sight`, item 30). The Entangle-shooting offer perceives the HOLD, not the man (fix round 3, re-review 2 R2-1): the shot is at the Entangle, targeted on its own at DCV 0 (6E1 p.218), and an Entangle gives away an Invisible man caught in it (6E1 p.242); RULING F9 (controller, 2026-12-05) reads a Hidden man's the same way. `concealment.perception_of_entangle_on` leaves out his Invisibility and Hide and keeps the shooter's Flash and the walls; a Mental Paralysis is reached through his mind. The threat picture reads his OWN Line Of Sight reach from the page's `Sighting` (the menu's answer, contests rolled with the Phase's dice), so it never drops a man the menu offers. In the threat picture an ENEMY's LOS reach also needs the map's line of sight unless a Mind Scan lock carries it (SEEN, NOT OWNED: a wall-piercing sense he has never been shown is not shown to him). A man whose best attack is a Line Of Sight Blast is a ranged blaster, not a brawler.
11. **A Hand-To-Hand attack bought Ranged reaches as bought** (RULING F7, controller 2026-12-05; 6E1 p.132, p.344, p.346; fix round 1, M2). The view forced HKA, HA, Hand-To-Hand Attack and Killing Attack HTH to 0m whatever their Advantages; it reads kirby-cost's `range_value`, which is 0 for the plain power. Library: 6 such powers in 5 files (thrown shields, a thrown spear, knives, web-darts).
12. **No Brace for an attack that takes no Range Modifier** (RULING F8, controller 2026-12-05; 6E2 p.62; fix round 1, M4). Brace's +2 only cancels the Range Modifier, so a Line Of Sight or No Range Modifier attack steadied nothing and he paid 1/2 DCV for it. It is not offered for one, unless a STR Minimum bites on it now (MONEY gear he is short of STR for, `money_gear.str_minimum_deltas`), when the Brace's -5 STR Minimum (6E2 p.62, p.201) is its gain.
13. **A Compound Power part's attack is in its slot** (fix round 1, M8; 6E1 p.121, p.404-406). A part's parent is the compound, so its attack carried no `slot_id` and no slot rule (the split, Lockout, the slot's END) saw it as the Multipower's. It carries the slot the compound fills (`hero_view._slot_identity`), live and rebuilt. Fix round 2 (re-review N2): the framework view kept one attack per slot id, so a Compound slot showed only its LAST attack part (and read `kind="attack"` where it had read `"other"`); `SlotView.attacks` is now every attack the slot makes, in the order written, and the page's slot line names each ("Zap 6d6 normal as bought, Sear 2d6 normal as bought"). A Compound slot with an attack part is an attack slot: `kind="attack"`, so enumeration's split ordering (`_attackish`, `_attack_slots`) counts it as one. Library: 1 Compound slot with two attack parts. Re-review N3: `_slot_identity` and `HeroCombatant._slot_standing` caught every exception around kirby-cost's `framework_kind` and read it as "not a slot"; `framework_kind` answers None for a non-framework and raises nothing, so the catch is gone and a cost-engine fault raises.
14. **The last readers ask whether a power is ranged** (re-review M5/N4). Eleven readers still asked `getattr(power, "is_ranged", False)`, reading a power that did not say as No Range: `autofire_offers._is_burst_power`, `standing_areas` (`is_personal_surface`, `is_always_on`, `_spared`, a zone's `follows`, a dose's Range Modifier), `enumeration._no_range_area_covers`, `power_modifiers.unbuilt_reasons` (Instant Surface), `area_attack._no_range`, `martial_offers._wielded_by`, `go_around_the_cover._best_ranged`, and the chooser's `has_ranged_offer`. Each receives an `AttackPower` or a kirby-cost power, both of which state `is_ranged`, so each reads it.
15. **Brace's STR Minimum exception asks the offer's own shots** (re-review M4 gap; 6E2 p.62, p.201). RULING F8's STR-Minimum test asked one shot for every offer, so an Autofire burst's +5 STR Minimum (which one shot takes off) never counted; it asks the Autofire offer's own count (`autofire_resolvers.offered_shots`), as the attack door asks `attack.shots_fired`.
16. **Doctrine closes and strikes the man it can reach this Phase** (batch C item 1; arsenal fight finding A). In all six seeds the Swordsman's first Phase went to a Presence Attack and then Dodge while `move_strike` at the Pikeman sat on his menu. `close_and_strike` aimed every step at the most dangerous enemy (the Shotgunner, beyond a half move); the chooser found the kind, missed the man, and dropped the whole tactic, its own `move` at the Shotgunner (also on the menu) with it. The fix is the tactic's: it aims each step at the most dangerous enemy the menu offers THAT step against (new `Situation.menu_targets`, `(kind, target_id)` per offer, filled by `PhaseSituation.tactical_situation`), so a strike this Phase at a lesser man beats a walk at the worst one, as its basis says. The chooser is unchanged (fix round 1, review I1: an earlier draft read a plan's later steps as alternatives, which would have changed every multi-step tactic whose steps are a sequence). Any doctrine-seat fight where a melee man's most dangerous enemy is out of his strike changes. Arsenal fight on the branch (seeds 1-5 and 20261205): the Swordsman opens with `move_strike:pikeman` in all six (on item 1 alone, five: in seed 5 a Knockback had already broken his side); Wardens still win all six, parity clean.
17. **The Heroic templates knock men down, not back** (RULING F5, controller 2026-12-05: 6E2 p.116 has Heroic campaigns generally use Knockdown instead of Knockback; Knockdown 6E2 p.114, which recommends it only for Heroic play; batch C item 2, arsenal fight finding C). `RAW_HEROIC` is now `use_knockback=False, use_knockdown=True`, and so are the templates built from it (`CINEMATIC_HEROIC`, `CINEMATIC_HEROIC_GANG`; registry keys `6e-heroic`, `6e-heroic-cinematic`, `6e-heroic-cinematic-gang`). Knockdown was built only inside the Impairing/Disabling rule (`wounds.after_the_wound`), which RAW Heroic leaves off, so turning the flag on alone would have done nothing. RULING (implementer): the Impairing and Disabling THRESHOLDS (6E2 p.113: BODY at the location over half, or over all, of his starting BODY) decide Knockdown whether or not the campaign applies the Impairing/Disabling EFFECTS, a separate optional rule; with the effects off, the row carries `knockdown` (`wounds.KNOCKDOWN`: target, location, severity, and the DEX Roll an Impairing hit takes) and no `wound`, and a man who falls is in the row's `statuses.FELL` (Prone). Knockdown's movement is built in fix round 1 (item 23). Every Heroic fight changes: no Knockback distance, impact damage or Knockback dice; a hit over half his BODY at the location can put him down. The O.K. Corral (`GRITTY_HEROIC`, which states its own Knockdown and Knockback) is unchanged by this item: 34 phases, {'Earps': 3} (until item 23, whose Knockdown movement makes it 19 phases, {'Earps': 4}). The examples on `RAW_HEROIC` (`a_squad_takes_cover`, `the_long_street`, `the_shootout_we_can_publish`) play out differently (e.g. the squad fight 56 -> 67 Phases).
18. **The Knockback roll is on the row** (6E2 p.116; batch C item 3, arsenal fight finding D). The session door (`recording.resolve_attack_in_session`) rolls the Knockback pool after the attack's own dice (`impact.knockback_dice_for`) and never wrote it back, so a row said "3 dice, 8 m" with `dice_rolled["knockback"]` empty. The pool is now on `dice_rolled["knockback"]`, and the row's distance is (BODY rolled - their sum) x 2 m less Knockback Resistance, checkable from the log. No dice change; replay parity unchanged.
19. **The row says which damage dice counted** (6E2 p.201; 6E1 p.185, p.390; 6E2 p.49; batch C item 4, arsenal fight finding G). The Clubber's row listed 6 damage dice (the bat's and his STR's) where 3 counted. RULING (implementer): the book takes a DC penalty (STR Minimum's -1 DC per 5 STR short and a melee weapon adding only the STR over the minimum, 6E2 p.201; likewise Damage Negation, a climb, Reduced By Range) off the ATTACK, so the trimmed attack is what is rolled; the engine keeps drawing the untrimmed pool (one dice sequence per seed, as the Hit Location and STUN Multiplier dice are drawn whether or not they count) and the trimmed attack rolls its leading dice, which are distributed exactly as a fresh draw of that many. So no dice change; the attack row gains `damage_counted`, the dice the damage was figured from (the maxima on a Critical Hit; empty on a miss), beside `dice_rolled["damage"]`. Arsenal fight, seed 3: the bat drew [4, 1, 1, 5, 5, 1] and counted [4, 1, 1].
20. **A Flashed man's page sees whom his menu sees** (6E1 p.226-228; 6E2 p.9; batch C item 5, flagged in batch B fix round 2). `brief_detail.sightings` asked `perception.perceive` with the concealment map and the Mind Scan locks but not his Flash, so a man Flashed in the Sight Group read every enemy on his page ("What you perceive", "Reaching them") and in his threat picture (`i_can_reach`, and so `judgement`) as seen while the menu's gate, handed his Flash, offered him no shot. It now reads `concealment.perception_of`, the one door (concealment, Flash, stat-block grounding, Mind Scan locks), still a read that never rolls (`perception.NoDice`; a contest falls back to the menu's answer as before). Only a Flashed man's page and doctrine change.
21. **A Line Of Sight Aid, Drain, Healing or Dispel is gated like the shot** (RULING F4; 6E1 p.346; batch C item 6, flagged in batch B fix round 2). `adjustment_offers._in_range` asked a bare `perceive` for a Line Of Sight power, blind to the fight's concealment and the actor's Flash; enemy offers were re-gated by the menu's perception pass, but a FRIEND's were not, so a Flashed medic, or one whose friend was Invisible or Hidden, was offered a Line Of Sight Aid or Healing at him. `enumerate_actions` now hands its concealment map and the actor's Flashed Sense Groups (`adjustment_offers.Sight`) to the adjustment and Dispel offers. RULING (implementer): the reach is a read (`perception.NoDice`); where perceiving a friend would take a roll (a Fringe PER roll within 2 m of an Invisible friend) the offer is not made this Phase, since nothing later rolls for it; at an enemy it is left to the menu's gate, which rolls. Standard Range adjustment powers are unchanged (metres, 6E1 p.131). Library: 4 Line Of Sight Aid/Healing/Drain/Dispel powers (batch B item 8's count).
22. **A Move Through's recoil reads Knockdown too** (6E2 p.72; fix round 1, review I2). The attacker takes half the damage he did if the blow did Knockdown or Knockback, the full damage if neither. `velocity_maneuvers` read Knockback alone and gave half whenever the template had Knockback off, so with item 17 every Heroic Move Through cost half; before it, only GRITTY_HEROIC was wrong. It now reads the blow's row: Knockback distance, Knockback's own Knocked Down (BODY - roll = 0), or Knockdown (`wounds.knocked_down_on`). RULING (fix round 1): "did Knockdown" is the man going down; an Impairing hit he keeps his feet against costs the full damage. Changes GRITTY_HEROIC (the corral) and every Heroic fight with a Move Through.
23. **Knockdown moves him** (RULING F12, controller 2026-12-05; 6E2 p.114; fix round 1, review I3). An Impairing hit makes him give 2 m straight away from the attacker, then roll DEX or fall; a Disabling hit puts him down and back 1 m per BODY ROLLED on the dice (the attack's rolled BODY, before defenses and the location) over his starting BODY. The book's example (14 BODY rolled against a 10 BODY man: down, 4 m back) is tests/loop/test_knockdown_moves_him.py. The move is `impact.knockdown_movement`, the forced-movement door Knockback uses (one `MovementResolved`, `move_type="knockdown"`): a wall stops him, an edge drops him (`impact.fall`, its Breakfall and falling damage), no map moves nobody. RULING (fix round 1): Knockdown has no impact damage of its own (6E2 p.114 gives none; p.118's impact is Knockback's), so a wall that stops him hurts neither him nor the wall. Off an edge during the retreat he has fallen and rolls no DEX. The row's `knockdown` (and a wound's `knockdown`) gains `moved` (`distance_m`, `from`, `to`, `wall_id`, `fall`). `wounds.knockdown` now takes `attacker_id`, `body_rolled`, `starting_body`, `template` and returns `(session, payload)`. **The O.K. Corral changes** (GRITTY_HEROIC has Knockdown): Billy Clanton's Impairing hit at T1/S12 backs him 0.85 m into the crates, and from there the fight goes differently: **19 phases, {'Earps': 4}** (was 34, {'Earps': 3}).
24. **A perception roll comes from the fight's dice and is on the log** (RULING F10, controller 2026-12-05; fix round 1, review I4; 6E1 p.242 Fringe, 6E2 p.9 and p.127). The menu's perception gate called `perceive` with no roller, so 1 m from an Invisible man (a Fringe PER roll) or against a Hidden man (the Stealth contest) it drew fresh, unseeded dice: the reviewer's probe built 60 menus from one session and got two (41/19), and the roll that decided the shot was on no row. A bare `except Exception` around it read any fault as "he sees him". Now the loop rolls them at the top of his Phase, with the Phase's roller, beside the Tactics roll (`sight.roll_perception`), and records each as the new audit event `PerceptionRolled` (`combatant_id`, `target_id`, `dice`, `perceived_physical`, `perceived_mental`, `detail`); it holds from the top of the Phase it was made in until his next Phase begins (6E2 p.127): the window opens at his `FightRead` (rolled at the top of every Phase) and NOT at his `PhaseSpent`, so a Held Action used out of turn and a Haymaker landing a Segment later still see the man he found (fix round 2, re-review NEW-1; tests/loop/test_a_found_man_stays_found_until_his_next_phase.py). Menu building stays a pure read: the new `sight.Sight` (`Sight.for_session(session, observer_id)`) replays the recorded dice through `perceive` (`Sight.of`) and draws none. RULINGS (fix round 1): the roll costs no time (6E2 p.127 makes a Nontargeting PER roll a Half Phase Action; these Targeting-Sense rolls the engine always made free); a contest nobody rolled this Phase (he came within 2 m of the Invisible man mid-Phase) is not won by the sense that needed it, while his other senses still count (`perception.NotRolled`, fix round 2, re-review N-M2: the first cut read the whole pair as unperceived, so a man with Radar lost a Sight-Invisible foe 1 m off, and a mind he could see by another sense). Roll-at-resolution (F10's other option) was not taken: 6E2 p.9 prices an unperceived target into the CV a seat weighs BEFORE choosing, and the engine's anti-metagaming rule does not offer a shot at a man he cannot perceive. The gate now also grounds a stat-block observer as 6E2 p.9's normal human (`as_sensing_observer`), as `perception_of` and the CV seam already did, instead of failing open. The page (`brief_detail.sightings`) reads the same `Sight`; its guess from the offers the gate left (`_sighting_from_menu`) is gone. tests/loop/test_perception_rolls_are_seeded_and_recorded.py (60/60 menus from one seed, the roll on the log, replay parity, the `run_phase` seam).
25. **A Standard Range Aid, Healing or Drain at a friend needs him perceived** (RULING F11, controller 2026-12-05; 6E2 p.9; fix round 1, review M5). `adjustment_offers._in_range` gated a Standard Range power by metres alone, so a medic was offered an Aid at an Invisible friend 20 m off, or one behind a wall. Every RANGED adjustment offer (Line Of Sight or Standard Range, friend or foe) now reads the one `sight.Sight.of` the gate reads, with the recorded dice, so an Invisible friend 1 m off is found or not by the roll the loop made (item 21's "not offered, nothing rolls for a friend" is superseded). Touch (No Range) is not gated: 6E2 p.9 penalises HTH at a man he cannot perceive, it does not forbid it. tests/loop/test_an_aid_is_gated_like_the_shot.py.
26. **The row marks a half die among the dice that counted** (fix round 1, review M6). When a DC trim leaves a 1/2d6, the last die kept is read as one (`compute_damage`), and `damage_counted` did not say so. The row gains `damage_counted_half_dice` (the indices read as a 1/2d6, one per Reduced Penetration packet that has one), from the new required `DamageResult.half_dice_at`.
27. **Whether he is Surprised is rolled with the fight's dice and is on the log** (batch D item 1; 6E1 p.242 Fringe, 6E2 p.52 Surprised, 6E2 p.24 no Abort when Surprised, 6E2 p.127 a roll holds until his next Phase). `recording._surprise_for` asked `perception.is_surprised` with no roller, so 1 m from an Invisible attacker the defender's Fringe PER roll drew fresh, unseeded dice every time it was asked (the Abort check and the attack each drew their own): the same seed fought two ways (his DCV halved for Surprise or not) and the roll was on no row. A bare `except Exception` around it read any fault, including every flat stat block, as "not surprised". Now `sight.surprise_roll` rolls it with the fight's dice when the attack is announced (`loop.reactions.react_to_attack`, before the Abort) and again at the attack doors that have the fight's dice (`recording.resolve_attack_in_session`, `lingering`), idempotently, and records it as `PerceptionRolled` (detail `rolled:as_attacked`); a roll he made at the top of his own Phase is read back, not rolled again. `sight.surprised_by` replays it; a roll nobody made is lost by the sense that needed it (as `Sight.of`). RULING (implementer): a flat stat block is 6E2 p.9's normal human here too (`as_sensing_observer`), with no Danger Sense, so an Invisible attacker can Surprise one; it never could. Seam test: the same seed gives the same fight with an Invisible attacker at 1 m, and it replays.
28. **Book text is cited, not quoted** (batch D item 2). Every quoted span of five or more words in the package, tests, examples, docs/gaps.md and this CHANGELOG was matched against the codex text of every book; each one the codex holds word for word (or nearly, where the codex text has a typo) is now a plain-words paraphrase that keeps its book and page, and a citation was added where none was near. Comments, docstrings and printed example text only: no behaviour change. Left as written: HD template data the parsers and tables read (maneuver EFFECT strings, power and modifier option names, a size Complication's text), short engine messages, and Peter's own words and our rulings.
29. **Every attack on a man rolls his Surprise; every owed roll takes the fight's dice or refuses** (batch D fix round 1; 6E2 p.52, 6E1 p.242). A Drain, Aid, Dispel, Flash or Entangle folded its Attack Roll without rolling the target's Surprise PER roll, so 1 m from an Invisible attacker the unmade roll read as lost and he was Surprised every time; the same went for an Area's per-target rolls and an Autofire burst. Every door that folds an attack on a man now goes through `recording.fold_with_surprise`, which rolls it with the fight's dice and records it first (`adjust.attack_roll`, `targeted_effects.effect_attack_roll`, `area_effects._per_target_hit` and `autofire_resolvers._burst_roll` return the session with the roll). The resolution row names the PER dice it read (`surprise_per_dice`, None when nothing was rolled). The roll and its replay go through the one perception path, `sight.Sight` (Flash and Mind Scan locks included). The 19 `roller or session.dice_roller` / `if roller is None: roller = session.dice_roller` fallbacks are gone: the roller is a required argument, and an owed roll with none refuses by name (`fight_dice.owed`); with no dice an owed Knockback and the optional wound Bleeding were skipped silently, and a Grab escape fell back to comparing STR. RULING (implementer, corrected): a fold with no recorded roll reads it as lost (the Fringe did not find him), which only a bare read (a prediction) now sees: every door that resolves an attack rolls first. Book example character names are replaced by role names throughout (controller ruling).
30. **The last perception readers read the recorded roll** (final review I1, M1-M3; 6E2 p.127, 6E2 p.52, 6E1 p.242). A Held Action order's "whoever attacks her" (`threat.last_attacker_perceived`) rolled the Fringe and Stealth contests afresh on a roller it was handed, so it could name a man the menu did not offer, or miss one it did, and its draw sat on the fight's dice on no row; it now reads `sight.Sight` and rolls nothing. The Mental Paralysis offer to free a friend (`entangle_offers._in_reach`) read the actor's own perception through the no-dice door, so a Fringe roll that found an Invisible friend within 2 m was ignored; it reads `sight.Sight` too. The perception window opened only at his `FightRead`, so a man whose Phase ended before it (Stunned or recovering, held by a Presence Attack, surrendered, entranced, coming back on the board, or skipped while down or after an Abort) kept a roll made Phases earlier and could be Surprised on it; a `PhaseSpent` with no `FightRead` of his since the previous one now closes the window (`sight.rolled_perception`). `perception.is_surprised` is the one Surprise answer, read through `Sight.of` (`sight.surprised_by` calls it with the fight's Sight). None of this changes the corral or a suite fight.

### BREAKING
- Batch D fix round 1: `recording.resolve_attack_in_session`, `Grab.escape`, `Encounter.advance_segment`, `Darkness.place`, the Images placement and disbelief rolls and the Nontargeting PER Roll take a REQUIRED `roller` (None only where nothing is owed; an owed roll with none raises `ValueError` naming it). `adjust.attack_roll` and `targeted_effects.effect_attack_roll` return `(session, to_hit)`; `targeted_effects.roll_record(session, actor_id, target_id, to_hit)`. `sight.surprised_by(session, observer, attacker)` drops `attacker_invisible` (read from the fight).
- Batch D fix round 2: the END spend path takes the fight's dice as a REQUIRED `roller` (`endurance.spend_end`, `spend_from`, `pay_end`, `pay_for_movement`, `recording._spend_attack_end`, `upkeep.pay_for_the_phase`, `placement.move_toward`, `off_board.come_back`, `switched_powers.turn_on`): the STUN a man pays for END he lacks (6E2 p.133) is rolled with it, and `CombatSession.dice_roller` is no longer read for it. Owed with none, it raises by name.
- `AttackPower.line_of_sight` is REQUIRED (keyword-only, no default). A recorded fight without it is refused by name (`serialization.from_dict.FightPredates044`). kirby-ai's tests construct `AttackPower` in 8 files and pass it (0.17.0).
- **Requires kirby-cost >= 0.13.1** (`GenericObject.is_ranged`).
- `actions.brace._a_steady_shot(action, *, session, actor_id)`: `session` and `actor_id` are required (RULING F8 asks the STR Minimum).
- A hand-built attack power, or an AttackPower-shaped stub a tactic reads, must state `is_ranged` and `line_of_sight` (and `reach_m` for the reach readers): the readers no longer default them.
- `SlotEffect.attack` is now `SlotEffect.attacks`, a list (a Compound Power slot holds one per attack part); `_slot_contribution` takes a required `in_play`. A snapshot recorded before this is refused like any older one.
- `SlotView.attack` is now `SlotView.attacks`, a tuple, keyword-only and required (every attack the slot makes, in the order written; `()` for a slot that attacks nobody). A snapshot whose slots carry `attack` is refused by name (`FightPredates044`).
- `actions.reach.reaches_at_range(session, attacker, target, attack, *, distance_m)` takes the session (it reads the fight's concealment, Flash and Mind Scan locks) and no `scene`. `perception.NoDice` / `perception.WouldRoll` replace `brief_detail`'s private `_NoDice` / `_WouldRoll`. New: `concealment.perception_of`.
- `enumerate_actions` takes a REQUIRED `sight: sight.Sight` (fix round 1) in place of its `concealment`, `observer_flashed_groups` and `mind_scan_locks` parameters (all three defaulted to nothing). `loop.run` passes `Sight.for_session`; a caller with nothing concealed passes `Sight.unobstructed()`. `adjustment_offers.adjustment_offers` and `dispel_offers` take the same `sight` (batch C item 6's `adjustment_offers.Sight` is gone).
- New event `PerceptionRolled` (audit-only; in the shipped schema).
- `perception.perceive(..., roller)`: `roller` is REQUIRED (keyword-only, no default; batch D item 1). The fresh-dice fallback (`RandomRoller.fresh()`) is gone and `perception` no longer imports `RandomRoller`; `None` raises by name. A read passes `perception.NoDice`. `resolve_move_strike` raises when it consults perception (scene, observer and target given) with no `roller`. New: `sight.surprise_roll`, `sight.surprised_by`.
- `perception.is_surprised(*, observer, attacker, scene, sight)` (final review M3): it takes his `sight.Sight` and rolls nothing; `roller`, `attacker_invisible` and `attacker_hidden` (both defaulted to False) are gone. A caller with no fight passes `Sight.unobstructed()` or the concealment it means.
- `threat.last_attacker_perceived(session, target_id, *, observer_id)` takes NO roller (final review I1): it reads the recorded `sight.Sight`. A caller passing `roller=` gets a TypeError.
- `wounds.knockdown(session, wound, *, attacker_id, body_rolled, starting_body, roller, template)` returns `(session, payload)` (it returned the payload dict alone) and takes the attacker, the BODY rolled, his starting BODY and the template, which Knockdown's movement needs (item 23).
- `state_view(session)` takes NO roller (fix round 2): `perceives` reads the recorded rolls through `sight.Sight`, the menu's door, instead of rolling its own, so a player's fog board agrees with his menu and a contest he has not rolled this Phase is not a find. A caller passing `roller=` gets a TypeError.
- `models.DamageResult.half_dice_at` is REQUIRED (keyword-only); its one constructor is `resolution.damage.compute_damage`.
- `tactics.base.Situation` gains `menu_targets`, REQUIRED and keyword-only (no default): a caller with no menu passes `frozenset()` (batch C item 1).
- `hero_view._build_attack_power(power, *, str_for_augmentation, hero)`: `str_for_augmentation` is required (no default of 0).
- A combatant snapshot records `slot_defenses` (each framework slot's defense items as written, read off the same walk as `defenses`, with `at`, the index in the written list where the walk reads the slot: `hero_view.SlotDefenses`); a snapshot without it is refused like any other older recording. A rebuilt combatant's items for an opened slot go at that place, so his `defense_view` is the live one item for item and in the same order, a slot that wrote no items included (review M1 of batch A: such a slot's items went to the head of the list; order does not change `compute_defense`).
- A two-identity man's `other_identity` record is checked for the same keys as his own views (less `side`, plus `characteristics`, `in_hero_id`, `instant_change`) and refused by name (`ValueError`) when one is missing; it raised a bare `KeyError` (parked minor after R26).
- A Constant attack's landing row carries `aim` and `hit_location_dice`. A fight recorded before 0.44.0 with a Constant attack that hit is refused by name (`KeyError`, "carries no hit location") when its next dose is resolved, as 0.43.0 did for Damage Over Time.

### The O.K. Corral benchmark
Run by the controller on batch A (items 1-3 above): 34 phases, {'Earps': 3} standing, unchanged from 0.43.0. Batch B (items 5-9 above, at 78fb0d21): **34 phases, {'Earps': 3} standing, unchanged** — the longer gun ranges of item 9 change no offer at the corral's distances, and no corral man buys a Ranged Aid or a Resistant Protection without a split. Batch C (items 16-21, at 4e299abb): **34 phases, {'Earps': 3}, unchanged** — the corral runs `GRITTY_HEROIC`, which states its own Knockdown and Knockback. Fix round 1: **19 phases, {'Earps': 4}** from item 23 (Knockdown's movement; GRITTY_HEROIC has Knockdown), unchanged again by items 24-26. The six arsenal-fight seeds still open with the Swordsman's `move_strike` at the Pikeman, parity clean.

### Performance: no cache for the Brace and weapons folds (batch B item 4)
`actions.brace.braced` and `weapons.weapons_in_play` fold the event log each time they are asked. Measured under cProfile over the whole O.K. Corral benchmark (34 phases, 16 men and horses, 7.2 s wall): `braced` 108 calls, under 0.01 s (0.0%); `weapons_in_play` 34 calls, 0.02 s (0.3%); every menu build (`enumerate_actions`) together 0.49 s (7.4%). A cache keyed on the log would save under 0.3% and add a staleness risk to replay parity, so none was added.

### Known limits / not built
- **A recorded perception roll is replayed against where he stands NOW** (RULING, fix round 2, re-review N-M3). `sight.Sight.of` hands this Phase's recorded dice to `perceive` in order, judged against the current positions and concealment. If he moves mid-Phase and the pair's contest changes shape (a Hidden man becomes an Invisible one inside 2 m, or the reverse), a die rolled for one contest is read for the other; if the new shape asks for dice the record does not hold, that sense does not find him this Phase (`perception.NotRolled`). Deterministic and replayable either way; a new roll waits for his next Phase (6E2 p.127: the roll is once a Phase). Cost if wrong: in that rare mid-Phase case a man is found, or not, on a die rolled for a different contest. The clean alternative, re-rolling on the Phase's dice when the shape changes, would add rolls in the middle of a Phase that the book does not grant.
- **A pre-existing gap in `perceive`'s Stealth contest, noted not fixed:** the contest runs once (`"stealth" not in detail`), and a SECOND Sight Group sense of his then counts as perceiving the Hidden man whatever the first contest said (`perception.py`, the hidden-target branch). Only an observer with two Sight Group Targeting Senses is affected.
- **Brace against an object (RULING F1, controller 2026-12-05) is NOT built.** F1 has Brace offered when a ranged attack's only targets are objects, with its +2 OCV against the Range Modifier on the `attack_construct` roll. There is no such roll: `attack_construct` and Rapid Fire at a construct auto-hit (`loop/resolvers._resolve_attack_construct`, `_rapid_fire_at_construct`), the known divergence from 6E2 p.172 (an object of human size is DCV 3, Target Size per 6E2 p.51) documented in `resolution/object_damage.py`. Offered now, a Brace would only halve his DCV. Waiting on a decision: build the object Attack Roll at both object doors first, then F1. **Batch B item 9 BLOCKED (2026-12-05):** an object has no size: kirby-world's `Construct` carries a segment or polygon and a height but no Target Size, so 6E2 p.172's "human-sized is DCV 3, other sizes take the Target Size modifiers" has nothing to read, and reading every object as human-sized would be a default; deriving a size from the geometry, or adding one to `Construct` (a kirby-world release), is a ruling to make first. The Target Size table itself is available (6E2 p.51, and the summary on 6E2 p.43: Large +2 up to Colossal +12, Small -2 down to Insectile -12, "and so on"; an earlier note here that the codex lacked it was wrong, a truncated query). The only blocker is the missing size. Doors to build once it is settled: `loop/resolvers._resolve_attack_construct`, `_rapid_fire_at_construct`, and the Area attack's construct line (`actions/area_attack.py`, which hits what is in the area).

### Downstream
- **kirby-ai 0.17.0 has adopted 0.44.0** (branch `feat/combat-0-44`, 31452ca..dcdf490, then 9070ed8 for item 30; 586 passed with the template, 560 passed and 26 skipped without): pin `kirby-combat>=0.44.0,<0.45.0`; `split.py` reads `SlotEffect.attacks`; `AbortReactor._phase_worth` calls `kirby_combat.range_is_known_for`; `intent.objectives.attack_is_melee` reads `is_ranged`; its `AttackPower`s state `line_of_sight`; and `standing_orders` calls `last_attacker_perceived` with no roller (9070ed8). The bullets below record what each change was for.
- **kirby-ai** (was pinned `kirby-combat>=0.43.0,<0.44.0`): widened its pin (done in 0.17.0). It reads none of the new or changed keys: the snapshot's `slot_defenses`, the one-defense Damage Over Time row's `location`, the Constant landing row's `aim` and `hit_location_dice`, or the Damage Over Time landing row's `found_cover` (checked by grep). A seat pricing a Constant or one-defense Damage Over Time attack by `odds` is unaffected (`odds` never modelled later doses).
- **kirby-ai** `reactions.py` (`AbortReactor._phase_worth`) mirrored the Reduced By Range test as `power.reduced_by_range and distance_m is None`, because it may not import `kirby_combat.resolution`; it switched to `kirby_combat.range_is_known_for`, now on the import surface (batch B item 6; done in 0.17.0).
- **kirby-ai**: a seat that gates or ranks by `range_m` must use `kirby_combat.reaches_at_range` / `ranged_reach_m` (fix round 1): a Line Of Sight attack's `range_m` is 0.0. 0.17.0 reads no `range_m` (its `attack_is_melee` reads `is_ranged`).
- **kirby-ai** `split.py` read `SlotEffect.attack`; 0.17.0 reads `attacks` (a list).
- **kirby-app** `scripts/record-corral-via-engine.py` builds `replace(RAW_HEROIC, use_bleeding_rules=True)` (lines ~143-145), so its recordings change with RULING F5 (Knockdown, not Knockback, item 17) and with Knockdown's movement (item 23): re-record after taking 0.44.0 (review M7).
- **kirby-api** (parked) `tests/combat/test_harness_replay.py` calls `enumerate_actions`; it needs `sight=` when the harness takes 0.44.0.
- **kirby-api** (parked) `kirby/combat/routes.py` (~247) and `tests/combat/test_playback.py` (~231) call `state_view(..., roller=...)`: drop the roller when the harness takes 0.44.0 (BREAKING above). **Krackle** (`krackle-core/src/fog.ts`) draws fog from `perceives`, which is now the menu's answer.
- **kirby-api** is parked; a recorded fight it holds from before 0.44.0 is refused, not upgraded (Peter, 2026-12-03: old fights are disposable).
- **Release order:** kirby-cost 0.13.1 first (branch `fix/ranged-adjustment-range`), then kirby-combat 0.44.0; no kirby-arsenal release is needed.

## 0.43.0 — 2026-12-04

**Money gear items 4-6: hands on the weapon, Brace, Reduced Penetration, Reduced By Range, armor coverage, a weapon's own Reach.** Plan `kirby/docs/superpowers/plans/2026-12-03-money-gear-items-4-6.md`; modern-arsenal spec, rulings of 2026-12-03. Every rule cites its book and page; our own rulings are labelled RULING with who made them. Requires kirby-cost >= 0.13.0 (Compound Power purchases).

### POINTS fights: what changes
Most of this release is MONEY-only. These parts are a weapon's construction, a physical fact or a defect fixed, so they apply in ANY fight, and POINTS fights change:
1. **A held weapon fills a hand** (RULING R5, controller 2026-12-03, on 6E2 p.202 Required Hands). A picked-up or taken weapon is in his hands even when, being a Focus he does not own, it is no use to him (6E1 p.382). A draw into that hand, a further pickup, or a Take he lacks the hands for is not offered, and is refused if played.
2. **Brace is offered** (6E2 p.62): a new Zero Phase `brace` offer for anyone with a Ranged ATTACK he can make without moving. RULING (Peter, 2026-12-04), on 6E2 p.62: an attack is a power that hurts or hampers a target (a Blast, a Killing attack, a Flash, an Entangle, a Drain), read off the existing kind taxonomy (`defences.threatens_a_man`); raising a Barrier and a Ranged Aid or Healing are rolled at range but raise no Brace. A Flash, Entangle or Drain offer carries the build's power and is ranged when the cost engine gives it a range (`actions.adjust.range_m`; mental powers, range LOS, are not). Braced: +2 OCV against Range penalties only, 1/2 DCV. On disk, 32 of the 848 library characters have no ranged `AttackPower` but such a ranged attack power (Drain 14, Entangle 14, Flash 3, Dispel 2; an upper bound, read off the build rather than the menu), and of the corpus PowerLad (Entangle): they are now offered Brace too.
3. **Reduced Penetration splits the BODY** (6E1 p.390): 100 of the on-disk library's loadable characters have it, mostly creatures' bites and claws; none of Ravel, Bokor, PowerLad.
4. **Reduced By Range thins the attack past 8m** (6E1 p.390): 3 of the 848 on-disk library files carry it (two Ranged Killing Attacks, one Telekinesis); none of Ravel, Bokor, PowerLad.
5. **Damage Negation trims a Killing attack by Damage Class** (RULING R16, a defect fix): every Killing attack met by Damage Negation or a climbing DC penalty.
6. **A Push and a Spread meet Damage Negation as rolled** (RULING R13, a defect fix).
7. **A melee attack carries its real reach.** `HeroCombatant.attacks` gave every melee attack `reach_m=0.0`; the `withdraw_when_outmatched` and `throw_something_heavy` tactics took that at face value, so a Stretching character with STR 20+ and 2m+ melee reach was judged unable to reach (13 such characters by the corpus survey in commit 90c7e7ae). A weapon bought with Stretching inside its Compound now reaches further (none in the corpus today).
8. With Impairing wounds on, an Impairing arm wound spoils a held weapon in that arm (6E2 p.113), as it already did a drawn one.
9. **The Hit Location Table is the book's** (6E2 p.111; a pre-existing table defect, Peter 2026-12-04). `tables.HIT_LOCATION_ROLL` read 14 as Vitals and 15 as Thigh; it is now 13 Vitals, 14 Thigh, 15-16 Leg. Every fight that rolls Hit Locations changes: a roll of 14 hits the Thigh (STUNx 2, BODYx 1), not the Vitals; a 15 hits the Leg (STUNx 2, BODYx 1/2), not the Thigh. And the Vitals' BODYx is 2, not 1 1/2 (`tables.HIT_LOCATIONS`), so a Killing hit to the Vitals (a roll of 13, or an aimed shot) does a third more BODY. Every other location's multipliers and aim OCV were already the book's; all ten rows are now pinned in a test. Chest, Stomach and Vitals are now rolls 10-13 (46% of 3d6, was 10-14, 53%). Pinned whole in `tests/test_hit_location_table.py`. Citations that named the table itself now say p.111.
10. **Each point of defense is counted once** (6E1 p.277, 6E2 p.105; pre-existing defects, Peter 2026-12-04). One defect with three parts. (a) A built man's defense Powers (Resistant Protection, Mental, Power and Flash Defense) are on his stat block (`combat_stats`), and `compute_defense` also added them again as `defense_view` items: Resistant Protection's resistant half was doubled and then clamped to the total, so natural PD/ED stopped Killing BODY (6E1 p.17: only resistant defenses do, 6E2 p.103-104); Mental, Power and Flash Defense bought as Powers counted twice in full. The stat block now owns the points (it is what Drains and Aids, Multipower splits and a rebuilt combatant's snapshot act on); an item on it (`DefenseItem.on_sheet`) is read only for its Hardened share, and reads the build's own split (`hero_view.resistant_protection_split`; it was half and half). (b) The stat block walked only the top level of his powers, so a defense bought inside a Compound Power or a List was not on it at all. RULING R24 (controller, 2026-12-04): the stat block and the items read ONE walk (`hero_view.defence_purchases`). (c) PD and ED bought as Powers were counted twice in natural PD/ED: kirby-cost's characteristic total already holds every PD/ED Power HD adds to the total, and the stat block added its levels again. RULING R25 (controller, 2026-12-04): the sheet owns PD/ED points; a PD/ED Power adds only its Resistant share, where each one is counted is read off kirby-cost's own rules (`hero_view.pd_ed_points`: HD's AFFECTS_TOTAL through `contribution_from_purchase`, a held slot through `contribution_from_held_slot`), and a PD/ED framework slot is now totalled by the sheet at the split. Pre-existing on its own: 16 of the 89 library characters with a top-level PD Power read it twice; 0 now. On disk, against 0.42.0's reading, `compute_defense` changes for 593 of the 848 library characters (PD 513, ED 507, Mental 198, Power 166, Flash 83): in 288 natural PD or ED had been counting as resistant, 75 lose a PD/ED Power counted twice, and 7 gain a defense bought inside a Compound or List (e.g. a creature's Resistant PD 6 and ED 6 as one Compound: PD 8 with 0 resistant, now 8 with 6). The corpus, all three: Ravel PD 40 to 35 (5 of it a PD Power read twice), 28 resistant (was 40), ED 38 to 35, 30 resistant (was 38), Mental Defense 40 to 20; Bokor resistant PD and ED 12 to 10 of 12; PowerLad resistant PD 27 to 25 of 27, resistant ED 22 to 20 of 22, Power Defense 40 to 20.
11. **A Hardened PD or ED Power resists Armor Piercing** (6E1 p.149, p.327; pre-existing). Hardened was read only off defense items, and a PD or ED bought as a Power made none, so Armor Piercing halved it: Resistant, Hardened PD 6 over natural PD 2 read 4 with 3 resistant against Armor Piercing, and reads 7 with 6 now. Such a Power is now an on-sheet item carrying only its Hardened share (its points stay the sheet's, RULING R25). On disk, 27 of the library characters have a Hardened PD or ED Power; none of Ravel, Bokor, PowerLad.
12. **An attack rolls the dice it has: no one-die floor** (6E2 p.99, p.100; a pre-existing defect, Peter 2026-12-05). Every attack door floored the whole dice at one, so a 1/2d6 attack drew a whole die AND its half die and resolved as 1 1/2d6, and a 0d6+1 attack drew a die it does not have and resolved as 1d6+1. `reduced_penetration.whole_dice_rolled` now returns the attack's own whole dice: 1/2d6 draws one die (its half die), 0d6+1 draws none and does its pip. The Throw door's own floor went with it. `odds` priced an unsplit 0d6+1 at nothing; it now prices the pip, as the door does. On disk, 106 of the 795 library characters have such an attack (117 attacks: 61 at 1/2d6, 56 pips only; none with no dice at all); of the corpus, Bokor's Digitalis dust (0d6+1) does +1, not 1d6+1. The O.K. Corral is unchanged (34 phases, 3 Earps standing).
13. **A Push adds a Damage Class, not a die** (6E2 p.135 Pushing adds Active Points; 6E2 p.99: a DC is 5 of them, a Killing die 3 DC; a pre-existing defect, Peter 2026-12-05). The Push resolver added one whole die, which is one DC for Normal damage but three for Killing: 1d6 Killing pushed for 5 END rolled 2d6. It now goes through `damage_taken.pushed_power`, which shares the DC ladder `trimmed_power` uses (RULING R16): 1d6K pushed is 1d6+1K, 1d6+1K is 1½d6K, 1½d6K is 2d6K; a Normal attack still gains a die. The Push offer's text states the pushed dice the same way (`1d6+1K instead of 1d6K`); it wrote `2d6 instead of 1d6` and dropped half dice and pips. Every pushed Killing attack changes; a pushed Killing attack with Reduced Penetration splits the pushed DCs (2d6K pushed: 7 DC, 1d6+1 and 1d6). Push citations corrected from p.133 to p.135. The O.K. Corral is unchanged (34 phases, 3 Earps standing).
14. **A Damage Over Time attack hurts where it landed** (RULING, Peter 2026-12-05, in line with R19; 6E1 p.331-332 gives one Attack Roll and then the increments, and says nothing of where they land; 6E2 p.110-111). Every dose rolled a fresh 3d6 Hit Location, so a dart in the leg could hit the head on its next increment while its armor stayed judged at the leg. The landing row now records `aim` and `hit_location_dice`, and every dose resolves at that location (`lingering.landing_location`) and draws no location dice; a recording without them is refused by name. `armor_coverage.landing_rows` and the new location read share one lookup (`lingering.landing_row`). Every Damage Over Time fight draws different dice from here on (no location 3d6 per dose), with or without Hit Locations. Not changed: a Constant attack's later doses still roll their own location; a defense-applies-once Damage Over Time dose (6E1 p.332) never applied a location's multipliers, and still does not. The O.K. Corral is unchanged (34 phases, 3 Earps standing).

### A held weapon has a grip, whoever holds it
RULING (Peter, 2026-11-27; extended to any holder 2026-12-03): a weapon picked up (6E2 p.25) goes into the hands it needs: both for a Two-Handed weapon (Required Hands, 6E2 p.202), else the right if it is free, else the left. With no free hand there is no pickup. RULING R6 (controller, 2026-12-03): a weapon TAKEN (Takeaway or Disarming Throw, 6E2 p.69) goes into the taker's hands by the same rule, its owner included.
- `grips.hand_to_take(free, need)`: the one place the pickup ruling lives (draw, pickup offer, pickup resolution, the log fold). `Weapon.hands` (1 or 2, read off the build's Required Hands); `WeaponsInPlay.free_hands` / `free_hands_of`.
- `grips.grip_of(session, combatant_id, weapon_id)` answers for a weapon he holds of somebody else's, keyed by its namespaced id `"<owner>/<id>"` (`held_gear.held_id`). The owner's own `grip_of` for it stays None while somebody else holds it; when it leaves the holder's hand (dropped, Disarmed, taken) the holder's grip ends. A namespaced id naming no weapon its owner has is refused (`GripsWrong`).
- `wounds.hands_of_power(session, combatant_id, source_id)` (public; was `_hands_of_power`): the hand(s) holding the weapon a power comes from, his own or a held one. `money_gear` reads the grip through it.
- `grips.free_hands` counts held weapons, in any fight. `pick_up_offers` offers no pickup the free hands cannot take, and `_resolve_pick_up_weapon` refuses one played anyway; `martial_resolution.blow` refuses such a Take.
- An owner picking up his own Two-Handed weapon with one hand full no longer gets `both` (two weapons in one hand); there is no pickup.
- An Impairing arm wound spoils a held weapon in that arm: -3 OCV with it (6E2 p.113; `wounds.arm_ocv_delta`), and a man who last fired a held weapon presents that hand.

### STR Minimum follows the hands, the shots and the Brace (6E2 p.201-202), MONEY fights
- Two hands on a One-Handed weapon lower its STR Minimum by 3; one hand on a One-and-a-Half-Handed weapon that adds STR to damage raises it by 2; a One-and-a-Half-Handed weapon used one-handed where STR adds nothing (a gun, or CANNOTADD) is -1 OCV, its minimum unchanged. RULING (controller, 2026-12-03): the -3 applies to any One-Handed weapon, a dagger included (6E2 p.202 lets the GM forbid it for a very small one; not modelled). `grips.required_hands(purchase)` reads `ONE | ONEANDAHALF | TWO` (no modifier is One-Handed); `money_gear.hands_ocv_delta` is folded at the attack door and the Area aim beside the STR Minimum and Familiarity ones.
- A SINGLE shot from an Autofire weapon asks 5 less STR (6E2 p.201). RULING (Peter, 2026-12-03): the listed minimum includes Autofire's +5, so a burst keeps it and one shot takes it off. A MONEY fight refuses to start when an Autofire weapon's listed STR Minimum is under 5 (`StrMinimumInconsistent`; RULING R10, controller 2026-12-03).
- Braced, a Ranged weapon's STR Minimum is 5 less (6E2 p.62, p.201); MONEY-only scope RULING (Peter, 2026-12-03).
- `money_gear.effective_str_minimum(session, *, attacker_id, power, purchase, shots, braced)`: every parameter keyword-only and required (RULING R1, controller 2026-12-03). `str_minimum_deltas` reads `braced` off the log.
- RULING (controller, 2026-12-04), on 6E2 p.62 and p.201-202: the adjusted minimum is never below 0 (two hands and a Brace on a low listed minimum), so it never adds STR to damage beyond his own.
- A money weapon with a STR Minimum or One-and-a-Half Required Hands needs its grip stated (`GripsStated`) in a MONEY fight, else `GripsMissing` (RULING R7, controller 2026-12-03). Other money weapons, and every POINTS fight, are unchanged.

### Brace is a live maneuver (6E2 p.62, p.25)
A Zero Phase Action, offered when he has a Ranged attack on his menu he can make without moving, has not moved this Phase and is not already braced; his Attack Action follows in the same Phase. Braced: +2 OCV good only against Range penalties, cancelling them up to 0 and no further, and 1/2 DCV (6E2 p.62; DCV table p.39), in any fight. RULING (controller, 2026-12-03): the Brace holds until he moves or is Stunned (p.62 names Stunned; moving ends it on our reading of p.62 that bracing means keeping still), so Set and Brace combine. Not offered when every Ranged offer carries a move (Move By, Move Through, a move-and-strike).
- New events `Braced(combatant_id)` and `BraceLost(combatant_id, cause)`, cause `"moved"` or `"stunned"` (additive kinds; no FORMAT change, RULING R2). `actions.brace.braced(session, combatant_id)` folds the rule off the log: it scans after the `Braced` for a move or a Stun (`statuses.stun_lands`, the one Stun SET edge), so a Stun that has worn off still ended it. `record_brace_lost` writes `BraceLost` at every Phase exit, as a record only (RULING R11, controller 2026-12-03). Schema regenerated.
- `Brace.declare` now writes `Braced` (was a generic `ActionDeclared(action_type="brace")` nothing read); `Brace.modifiers_for_pending_attack` is gone (use `braced`).
- `resolution.to_hit.range_penalty_of(attack)`: the one reading of an attack's Range Modifier, used by `resolve_to_hit`, the attack door and the Area aim (`area_attack._aim`), which fold the Brace once. Placing an Image, Darkness field or Barrier at a point (`_placement_range_modifier`) folds it too.

### Reduced Penetration splits the BODY into two packets (6E1 p.390)
A power bought with REDUCEDPENETRATION (`AttackPower.reduced_penetration`, read off the build) has its Damage Classes, STR and any added DCs included, split into two halves, each rolled as its own dice; each half's BODY meets the defenses on its own. STUN comes from the whole roll, with ONE STUN Multiplier for a Killing attack; Knockback from the larger packet. RULING (controller, 2026-12-03): an odd DC count splits ceil/floor, the larger half first. RULING R15 (controller, 2026-12-03), on 6E2 p.101 (a half die is not a DC): a Normal attack splits its whole dice and its 1/2d6 goes with the first, larger packet. With Hit Locations each packet goes through the location's BODY step and the STUN is the summed BODY times the location's STUNx (6E2 p.110). The power's own construction, so in ANY fight.
- `resolution/reduced_penetration.py`: `packets_of(power, full_dice)`, `dice_to_roll(power, full_dice)` (every roller asks it, through `loop.resolvers._with_half_die`), `values_by_packet` (raises if a roll does not cover both packets), `whole_dice_rolled(power)` (the whole dice an attack is rolled with, no floor, item 12; a split attack is rolled as its own packets, so a 1/2d6 bite is +1 and +1 and draws no die). Both packets' dice are recorded in `DiceValues.damage`, first then second (RULING R3, controller 2026-12-03), so replay is identical.
- `DamageResult.packets` (the BODY of each packet; `(body,)` unsplit), `resolution.damage.knockback_body_rolled(damage)` and `body_through(damage, defense)`, `resolution.damage_taken.through_defenses` (the one per-packet reading, Hit Locations included; the attack door and the decision grader `critique` both call it) and `actions.entangle.escape_through`. Defenses are applied per packet at the attack door, Hit Locations, an Entangle escape, a construct's DEF, Self Destruct and a Constant dose; `odds` (`split_rolls`) prices it the same way, a pip-only split (0d6+1) included.
- Damage Over Time whose defenses apply once (6E1 p.332): RULING R14 (controller, 2026-12-03), the two packets draw on ONE shared defense pool, so `defense_absorbed_body` never exceeds the defense.
- The attack row's payload carries `body_packets` (the BODY of each packet before defenses; None on a miss).

### Reduced By Range thins the attack with distance (6E1 p.390)
A power bought with REDUCEDBYRANGE (`AttackPower.reduced_by_range`, read off the build) does full damage to 8m and loses 2 DC per doubling beyond (9-16m -2, 17-32m -4, 33-64m -6). The DCs come off before the dice are rolled, in the same place and manner as Damage Negation's (`damage_taken`), and before Reduced Penetration splits what is left: together they are the book's shotgun. The power's own construction, so in ANY fight. RULING (controller, 2026-12-03): an Area's victim is at his own distance FROM THE SHOOTER (not from the area's centre; the Explosion falloff stays the centre's rule), so `resolve_area_attack_in_session` hands each victim his shooter distance whenever the power is Reduced By Range.
- `resolution/reduced_by_range.py`: `reduced_by_range_dc_loss(distance_m)` and `dc_loss_for(power, distance_m)`, which raises `ValueError` for a Reduced By Range power with no distance (no default).
- **An unknown range is not offered.** `range_is_known_for(power, distance_m)` is the one test: `dc_loss_for` raises exactly when it is False, and `enumerate_actions` withholds a Reduced By Range offer at an enemy whose distance the map cannot give (no Scene, or no position for him) on the same test, so nothing is offered that resolution refuses. Before, a scene-less fight offered the shot and `run_phase` raised a `ValueError`, even with `on_unresolvable="skip"`. Withheld rather than refusing the fight, as a Barrier, Darkness field or Image is offered only where the map has a place for it. In ANY fight.
- **A lingering Reduced By Range attack is refused at fight start.** A Constant (6E1 p.129) or Damage Over Time (6E1 p.331) attack bought with Reduced By Range doses again with no new range, so it raised at its second dose. `check_fight_ready` now refuses the fight before it steps (`check_reduced_by_range`, `ReducedByRangeLingers`, naming the man and the power), in ANY fight. None of the library's 3 Reduced By Range purchases is Constant or Damage Over Time.
- `damage_taken` and `odds.average_through` / `odds.stun_through_pmf` take a REQUIRED keyword `distance_m` (None is accepted only for a power that is not Reduced By Range). `odds.expected` and `chance_to_stun` pass theirs through, so a decision prices the thinning at the range he would shoot from; `expected_area` reads the victim's distance from the shooter off the scene for a Reduced By Range area (and raises with no positions).

### Damage Negation and DC penalties trim by Damage Class (RULINGS R13, R16, controller 2026-12-03)
- **Killing attacks (R16).** Damage Negation (6E1 p.185) and a DC penalty (6E2 p.49) took Damage Classes off a Killing attack by counting a half-die step as a DC (two per d6) and dropping its +1 pips. A Killing d6 is 3 DC, a half die 2 and a pip 1 (6E2 p.98-99), so the trim now goes through kirby-cost's `damage_classes` / `dice_for`, as Reduced Penetration's split does: 2d6+1 less 2 DC is 1 1/2d6 (was 1d6+1), 3d6 less 2 is 2d6+1 (was 2d6), 1 1/2d6 less 2 is 1d6 (was 1/2d6). Normal attacks are unchanged. One function, `damage_taken.trimmed_power`; the audit line prints pips (`2d6+1 → 1½d6`), and a lone half die as `½d6` (`damage_taken.dice_label`; it printed `0½d6`). Tests: `tests/test_damage_reduction_negation.py`.
- **Push and Spread (R13).** The pushed (6E2 p.133) or spread (6E2 p.52) count rides on the power's `damage_dice`, so Damage Negation (6E1 p.185) trims the attack actually rolled. Before, a pushed Damage Class was the first die Negation threw away, and a Spread's trim was taken of the unspread count, so Negation missed it. Spread states its rolled count explicitly. Tests: `tests/loop/test_push_and_spread_carry_their_dice.py`.

### Armor covers what it covers (6E1 p.394, 6E2 p.110), MONEY fights
Partial armor is bought with Requires A Roll (6E1 p.394). In a MONEY fight, a money defense (a defense power in his Equipment) carrying REQUIRESASKILLROLL counts only against the hits it covers. With Hit Locations on for him (6E2 p.110), it counts when the hit landed on a location its owner stated; RULING (Peter, 2026-12-03): coverage is stated at fight start, per fighter, by location name, and kirby-arsenal's armor covers Chest, Stomach and Vitals. RULING (controller, 2026-12-03): a placed shot's location counts the same as a rolled one (6E2 p.111). The location is the body part the shot found: the aim, or the rolled Hit Location, even when the campaign's `allowed_hit_locations` keeps that location's multipliers out of play. With Hit Locations off, its 3d6 roll is made against every attack that hits him, and a roll over its number (the modifier's option, "10" is 10-) means it gives no defense against that attack (6E1 p.394). A defense that does not count is off for that one hit, through the fold a Dispel uses, so both his defense totals and his defense items leave it out; the pure resolver is asked again with the same dice.

RULING R18 (controller, 2026-12-03): coverage is a fact about the object. Coverage must be stated for every rolled money defense whose owner the fight uses Hit Locations for, and, when the fight uses them for anyone, for every one that can change hands (an Accessible Focus, `weapons.money_weapons`): a shield Disarmed off a man judged by roll may be picked up by a man judged by location, and is then judged by its owner's statement.

RULING R19 (controller, 2026-12-03), 6E1 p.394 and p.331-332: a Constant or Damage Over Time attack's armor is judged once, at the hit that lands it, and every later dose keeps that answer and draws no dice: the attack landed on one spot, and a dose is not a new use. A Damage Over Time use is judged where it lands (its row carries `armor`); a dose through the attack door, and a dose against defenses that apply once (6E1 p.332), read that row back (`armor_coverage.landing_rows`), so the once-only defense pool is the armor as it landed. RULING R20 (controller, 2026-12-03), confirming that reading of R19: a rolled defense he did not have on when the attack landed does not count against its doses; a dose's row says so (`reason`).

- New module `kirby_combat.armor_coverage`: `ArmorCoverage(source_id, locations)`, `state_armor_coverage(session, combatant_id, coverage)`, `check_armor_coverage(session, *, template)`, `needing_coverage(session, template)`, `covered(session, defender_id, defense_source_id, *, location, roll)`, `check_aim`, `judge`, `armor_on_hit` (the door's call), `landing_rows`, `dose_target`, `roll_needed`, `worn`, `owned_purchases`. Errors: `ArmorCoverageMissing`, `ArmorCoverageWrong`, `ArmorRollUnreadable`, `GroupedShotAgainstArmor`.
- New event `ArmorCoverageStated(combatant_id, coverage)` (additive kind, no FORMAT change), in the start window beside `WeaponGroupsStated`. It is refused in a POINTS fight, from a man with no rolled money defense, for a defense that is not his, for a location name the Hit Location table does not use (or none), for one defense named twice, and for a statement that leaves one of his out. Whether the fight NEEDS it is asked when it steps, of the template the loop resolves. Schema regenerated.
- `GripsStated`, `WeaponGroupsStated` and `ArmorCoverageStated` share one start-statement check in `apply_event` (start window, a fighter in the fight, once). The messages are unchanged in substance.
- `check_fight_ready` refuses a MONEY fight where coverage is required (R18) and not stated (`ArmorCoverageMissing`, naming the fighter and the armor), and one whose roll is not a number (`ArmorRollUnreadable`; HD's Skill, Characteristic, PER and Attack roll options are not built).
- `DiceValues.armor`: one 3d6 TOTAL per rolled money defense, in source-id order, drawn from the fight's roller only on a hit that lands an attack, with Hit Locations off, against a man wearing such a defense. The attack row's `dice_rolled` gains `armor`, and the row gains `armor`: per defense its id, name, location or roll, the roll needed, and whether it counted (empty when none was judged). A Damage Over Time use's row and each dose's row carry `armor` too. A replay reads the rows and draws nothing.
- A grouped shot (Head Shot, Body Shot and the rest, 6E2 p.111) at a man in rolled money armor with Hit Locations on is refused at the door before it is rolled (`GroupedShotAgainstArmor`): it names no one location. The book's sub-roll for a grouped shot (6E2 p.111-112) is the future fix. Nothing in the loop offers aimed shots today.
- A held money shield protects its holder (0.42.0's line holds; `tests/test_armor_coverage.py::test_held_money_shield_protects_its_holder`), with this limit: only a defense bought with an Accessible Focus (a shield, OAF) can change hands, because Disarm, Take and pickup move Accessible Foci only (`weapons.money_weapons`). Armor bought OIF, as kirby-arsenal's is, never leaves its owner. A held shield with Requires A Roll is judged by its owner's coverage statement (Hit Locations on) or its own roll (off).

### A weapon's own Reach (6E2 p.203, 6E1 p.286)
A weapon longer than Small reaches further than his arm (Medium +1m, Long +2m, Extra Long +3m, 6E2 p.203), bought as Stretching limited to the weapon (6E1 p.286) inside one Compound Power with the attack (6E1 p.121), as kirby-arsenal builds it. RULING (controller, 2026-12-03): it is the weapon's construction, so it applies in ANY fight. RULING (controller, 2026-12-03): Stretching inside a Compound is the weapon's, not the man's: `_base_reach_m` still walks top-level powers only, so `combat_stats().reach_m` (his own Reach, his fist's) is unchanged.
- `hero_view.weapon_reach_m(purchase)`: the STRETCHING levels inside the Compound enclosing `purchase` (found through kirby-cost's `enclosing_purchases`), 0 with no Compound or no STRETCHING. A held weapon's view answers the same, so a picked-up pole reaches for its holder (6E2 p.200): his own base plus the weapon's.
- `actions.reach.attack_reach_m(combatant, attack)` is his own Reach NOW (`combat_stats().reach_m`) plus `attack.weapon_reach_m` (RULING R22, controller 2026-12-04), so a weapon keeps its metres when his own Reach changes mid-fight. It raises `actions.reach.RangedAttackHasNoReach` for a ranged attack (a range, 6E2 p.36, not a Reach, 6E2 p.56).
- An `attack`, a Push and a Spread of a melee attack are offered at THAT attack's reach, and a melee attack on a construct is held to it; the resolver's reach (`loop.resolvers._reach_of`) is the same figure. A move-and-strike closes each attack to its own reach (a pole stops 3m short, a fist 1m), one landing per distinct reach (RULING R21, controller 2026-12-04: an offer carries one attack, so it lands at that attack's reach). The threat picture's `can_reach_me` reads the attack's reach (bare hands: his own). His bare hands, Grab, Trip, Throw, Disarm and barehanded martial maneuvers keep his own reach.
- A maneuver made with a weapon (6E2 p.94, p.101) is offered where the weapon reaches (6E2 p.203, 6E1 p.286): a Martial Strike with a Long pole at 3m. One function, `actions.reach.maneuver_reach_m(combatant, wielded)` (barehanded his own Reach, with a weapon `attack_reach_m` of it), is what `maneuver_offers` gates each form at (it now takes `gate_at(enemy_id, reach_m)` instead of `melee_gate`) and what an FMove's charge stops at; `weapon_maneuver_power` keeps the weapon's `reach_m` and `weapon_reach_m` (the `max(weapon, maneuver)` copy is gone). Of the on-disk library's 848 characters, 16 have a maneuver usable with a weapon and none has a weapon with Reach, so no POINTS fight changes from this today.
- `AttackPower.reach_m` of a melee attack stays his Reach when the view was built plus its weapon's, for display and the tactics' rough "how far can he hurt anybody"; gating and resolution read `attack_reach_m`.
- Fixed: `HeroCombatant.attacks` carried `reach_m=0.0` on every melee attack (its walk never passed the build, so `_build_attack_power`'s no-hero branch ran). Readers that fell back to his own reach on 0.0 (`_reach_of`, Entangle offers, a weapon maneuver) are unchanged; the two tactics that took it at face value change (POINTS change 7 above).
- A rebuilt combatant (no build) reads each recorded attack's `weapon_reach_m`, which the snapshot carries, and his recorded own Reach.

### BREAKING
- `AttackPower.reduced_penetration`, `AttackPower.reduced_by_range` and `AttackPower.weapon_reach_m` are REQUIRED and keyword-only (no defaults): every constructor states them (`weapon_reach_m` is 0.0 with no weapon Reach and for every ranged attack). `DamageResult.packets` is required and keyword-only.
- `AttackPower.is_ranged` is REQUIRED and keyword-only (was `False` by default): every constructor states whether the attack is Ranged (6E2 p.36) or Hand-To-Hand (6E2 p.56). The wall gate in `enumerate_actions` now decides melee by `is_ranged`, the field `attack_reach_m` reads, instead of `range_m`, so it never asks a ranged attack its Reach.
- `DefenseItem.on_sheet` is REQUIRED and keyword-only: whether the item's points are already on the combatant's stat block (a built man's defense Powers, `hero_view.defense_view`) or are added by `compute_defense` (a hand-stated item). A built man's Resistant Protection item now states its points as `pd`/`ed` too (the points it supplies, `rpd`/`red` the resistant part), as a hand-stated item always did. A recorded `DefenseItem` without `on_sheet` raises `FightPredates043`.
- A combatant snapshot records `slot_defence_terms` (each framework slot's share of `defence_terms` as written, read off the same walk); a snapshot without it is refused like any other pre-0.43.0 recording. A rebuilt combatant takes that share out at a split, not his full rung's terms, so a Resistant PD slot HD marks AFFECTS_TOTAL "No" reads the same live and rebuilt.
- `AttackInput.shots_fired` is REQUIRED and keyword-only (RULING R9, controller 2026-12-03): 1 for a single attack, the burst size for Autofire.
- `money_gear.effective_str_minimum` takes required keywords `shots` and `braced` (R1).
- `damage_taken`, `odds.average_through` and `odds.stun_through_pmf` take a required keyword `distance_m`.
- `loop.run.check_fight_ready(session, *, template)` takes the template the loop resolved (`Encounter._resolve_template`), so the start check and the attack door judge armor under the same one. `run_phase` and `run_encounter` pass it.
- `hero_view._build_attack_power` and `hero_view._try_attack` take a REQUIRED keyword `hero` (the build he fights from). `hero=None` is accepted only for a ranged attack; a melee one raises `hero_view.MeleeViewNeedsTheBuild` (not a `ValueError`, so `_try_attack` cannot swallow it) instead of carrying a silent 0.0 Reach.
- `maneuver_offers` takes `gate_at(enemy_id, reach_m)` instead of `melee_gate`.
- `Brace.modifiers_for_pending_attack` is removed; `Brace.declare` writes `Braced`.
- **Old fights are refused, not upgraded** (Peter, 2026-12-03: "you can nuke the old fights"; this overrides ruling R12, which had proposed a stamped upgrade). A recorded `AttackPower` without `reduced_penetration`, `reduced_by_range` or `weapon_reach_m` raises `serialization.from_dict.FightPredates043`, naming the attack and saying the fight predates 0.43.0 and must be re-recorded. Same precedent as a framework slot recorded without its `steps`. Stored fights may be discarded.
- New event kinds `Braced`, `BraceLost`, `ArmorCoverageStated` (additive; no existing kind's FORMAT moved). Schema regenerated.

### Known limits / not built
- Reduced Penetration: 6E1 p.390's split for powers that use the BODY of Normal effect dice (a Flash-type split) is not built; only Normal and Killing damage split, anything else raises naming the power.
- Reduced By Range: a Constant or Damage Over Time attack with it is refused at fight start (`ReducedByRangeLingers`): which range its later doses thin by is not built. Attacks on a construct are not thinned (the construct door reads no distance). The decision grader `critique` grades the luckiest roll at full dice (an upper bound, so it never indicts a shot the range has not already thinned past usefulness). `odds` prices Damage Negation from the untrimmed dice.
- Armor coverage: POINTS fights are unchanged (a POINTS Requires A Roll defense still counts against every hit, as a whole defense, and no roll is drawn). Damage that does not come through the attack door or a lingering dose reads his whole sheet: Knockback impacts and falls, a hazard or zone's damage (`zone_effects`), Self Destruct, a velocity maneuver's damage to the mover; `odds` and `critique` also price the whole armor. Only Requires A Roll is recognised: sectional armor bought with an Activation Roll (6E2 p.112-113) is read as a whole defense. R18's mixed case (an owner judged by roll, the holder of his shield judged by location) needs an NPC the template auto-rolls Hit Locations for, and `HeroCombatant.is_npc` is not yet carried (always False), so built characters in one fight share one mode. Whether coverage is needed is decided at fight start; a fighter added mid-fight is not checked. Each Damage Over Time dose through the door rolls a fresh Hit Location while its armor keeps the landing location (pre-existing).
- `grips.grip_of` raises (`GripsWrong`) only when a held id names a weapon that never came into his hands. Traced: `weapons.accessible_foci` reads the build as bought, and a Dispel does not remove a Focus from it, so only a change of the owner's identity (a weapon bought Only In Hero ID, 6E1 p.388-389) could make a held id stop naming one; not exercised by any test.
- Held weapons: nothing holsters or drops a held weapon, and it does not appear on enemies' "carries" line. A log recorded before 0.43.0 in which a pickup was made with full hands folds to that weapon having no grip.
- RULING R8: the -3 for two hands applies to every One-Handed weapon; 6E2 p.202's GM option to forbid it for a very small weapon is not modelled.
- A Compound Power bought as a Multipower slot is not priced at its split: its parts are read as bought, whatever the split holds (pre-existing; `HeroCombatant._fitted` prices only a slot of a defense or stat kind, and a Compound is neither).
- `odds` prices an Area burst with one shot's STR Minimum (`shots_fired=1`), so a burst's odds can disagree with its resolution in a MONEY fight.

### Resolved from 0.42.0's known limits
- 0.42.0's "two-handed reduction not built" is resolved (STR Minimum follows the hands, above).
- 0.42.0's "A held weapon has no grip, so an arm wound does not spoil it" is resolved: a held weapon, picked up or taken, has a grip. Still open: nothing holsters or drops a held weapon, and it does not appear on enemies' "carries" line.

### The O.K. Corral benchmark (`examples/the_ok_corral.py`, seed 18811026, `TacticChooser`, MONEY)
Run 2026-12-04 against the same builds and kirby-cost 0.13.0, commit by commit.
- 0.42.0 (the `main` merge, `3d2e323d`): `decided: True  winner: Earps  phases: 15`, `standing: {'Earps': 4}`; Billy Clanton STUN -41 BODY -7 DOWN, Frank McLaury STUN -7 BODY -5 DOWN, Wyatt Earp untouched (STUN 26 BODY 12).
- 0.43.0, final: `decided: True  winner: Earps  phases: 34`, `standing: {'Earps': 3}`; Billy Clanton STUN 0 BODY -3 DOWN, Frank McLaury STUN -9 BODY -5 DOWN, Wyatt Earp STUN 14 BODY 8 (hit once, in the Leg), Virgil Earp off the lot (he left the field: up, not standing), every other man and horse untouched.

What moved it, in order:
1. **Tasks 5 and 7** (release candidate `8f1dbdbb`): Billy Clanton STUN -41 BODY -7 to STUN -49 BODY -9; phases 15 and `{'Earps': 4}` unchanged. Doc Holliday's opening 10-gauge shot at Billy (then read as the Vitals) did +8 STUN, +2 BODY. Task 5, single Autofire shot, STR Minimum 5 less (6E2 p.201): Doc's shortfall drops one step, so he fires at OCV 5 (was 4) and 3d6 (was 2 1/2d6, the -1 DC gone). Task 7, Reduced Penetration (6E1 p.390): the 3d6 splits into 1 1/2d6 and 1d6+1, the same three dice reading 3 + 3 BODY (was 4 as 2 1/2d6). Billy is Stunned by the larger hit, so he no longer Aborts to Dodge Wyatt's next shot, which lands with the same dice as before.
2. **The Hit Location Table fix** (POINTS change 9) moves it to the final line. The same opening shot rolls 14 on the location dice ([6, 2, 6]): the old table read the Vitals (STUN 20, BODY 8; Billy Stunned), the book's reads the Thigh (STUN 8, BODY 6). Billy is not Stunned, the next shots miss or land elsewhere, Frank McLaury gets a shot off at Wyatt, and the fight runs 34 Phases instead of 15.
3. **No change** from everything else in the final wave, Brace for attacks only, the Vitals' BODYx 2 (no hit in the final run lands on the Vitals) and each defense point counted once (POINTS change 10; no hit at the corral goes through a defense Power). Reduced By Range takes nothing (inside 8m); no one Braced; no one at the corral wears armor or carries a weapon with Reach.

### Downstream
- **Release order:** kirby-cost 0.13.0 (Compound Power purchases) → kirby-arsenal 0.2.0 → kirby-combat 0.43.0. This package requires `kirby-cost>=0.13.0`, so its CI is red until kirby-cost 0.13.0 is on PyPI. It does not import kirby-arsenal.
- **kirby-ai** (pinned `kirby-combat>=0.41.0,<0.42.0`; must take 0.42.0's changes too): choosers will see a new `brace` kind (a Zero Phase, non-threat offer, in `defences.NON_THREAT_KINDS`); any chooser or test that pins an exact menu must allow it. Its tests build `AttackPower` by hand in 8 files (`tests/`, `tests/sim/arena.py`, `tests/intent/helpers.py`); each must state `reduced_penetration`, `reduced_by_range` and `weapon_reach_m` (0.0 for a hand-stated attack with no weapon Reach), and `is_ranged` where it relied on the old default (2 sites today: `tests/test_style_doctrine.py`, `tests/intent/helpers.py`). `tests/terms.py` states `FightTerms` and must add `gear` (0.42.0). No kirby-ai library code constructs an `AttackPower`.
- **kirby-ai** `kirby_ai/sim/ev.py` prices offers through `odds.expected(distance_m=...)`, which raises for a Reduced By Range power when the distance is None. Enumeration no longer offers such a power at an unknown range, so pricing an offer is safe when the seat reads the same distance the menu did; any other caller must pass a distance or skip the power (`resolution.reduced_by_range.range_is_known_for`). Note `ev.py` turns a distance of 0 into None (`float(d) if d else None`), which raises for a Reduced By Range power at point-blank.
- **kirby-ai** constructs no `DefenseItem` (checked). A seat reading `compute_defense` sees the corrected figures (POINTS change 10), and one reading `combat_stats()` sees defense Powers bought inside a Compound Power, a List or a framework slot that the stat block used to miss.
- **Parked kirby-api:** `kirby/builds/cli.py` builds `AttackInput` and must state `shots_fired` when it moves to 0.43.0.
- **Stored fights:** any fight recorded before 0.43.0 is refused on load (`FightPredates043`); re-record or discard (Peter: they may be discarded).

## 0.42.0 — 2026-12-02

**Money gear in a fight.** Modern-arsenal spec build step 3; a held money weapon works for whoever holds it, with STR Minimum and Weapon Familiarity.

### BREAKING
- `FightTerms.gear` (`GearEconomy.POINTS` or `GearEconomy.MONEY`) is required; no default. Anything that states `FightTerms` must now state `gear`.
- `FightTermsStated` is FORMAT 2. Format-1 rows upgrade on read, stating `gear=points` (money gear did not exist before this release). `gear_economy(session)` reads it.

### Added
- `Weapon.money` and `money_weapons`: an Accessible Focus bought in Equipment, which is what can change hands. In a MONEY fight a held money weapon works for its holder (`held_gear.py`; held ids are namespaced `"{owner}/{id}"`, since builder ids collide across builds). A money weapon's Charges and Clips travel with it, whoever fires it or changes a clip.
- `MoneyAttackSource` and `money_attack_sources`: each top-level Equipment purchase that makes an attack, whatever its Focus (a framework counts once, with its slots). This is the one definition the money RULES read: Weapon Familiarity, STR Minimum, and the fight-start checks. An OIF gun bought in Equipment gets both; binoculars or armor need no group.
- STR Minimum in MONEY fights (`money_gear.py`, 6E2 p201); `check_str_minimums` refuses an unreadable or unstated minimum at fight start. `AttackPower.unaugmented` (appears in snapshots; numbers unchanged).
- `WeaponGroupsStated` / `weapon_groups.py`: -3 OCV without Weapon Familiarity for the weapon (6E2 p200), owner included; `check_weapon_groups` at fight start. A statement must cover every money weapon the fighter has; a partial or empty one is refused, naming what it leaves out. Groups are keyed by the `MoneyAttackSource.source_id`.
- `loop.run.check_fight_ready(session)`: the one readiness check both `run_phase` and `run_encounter` call. It checks the terms, then builds (`MoneyRulesNeedTheBuild`), then STR Minimums, then weapon groups.
- `ending.is_money_fight` (the one predicate the money rules ask) and `ending.predates_gear_economy`. A log with no `FightTermsStated` at all predates money gear, so held-weapon folding and Charges counting replay it as POINTS.
- The corral examples fight for MONEY with weapon groups stated.

- A held money armor or shield protects whoever holds it (Peter, 2026-12-02: "yes"; a money item is an object, 6E2 p.200).

### Fixed
- `GripsStated` now round-trips through `from_dict`.

### Fixed — Charges follow the books (Peter, 2026-12-02: "yes fix it"). POINTS behaviour change
These change POINTS counts where they were wrong. Whose supply a use comes out of is decided by what the Charges are bought on (`charges.charge_pool`):
- **A List's Charges are each item's own.** A List is Hero Designer's grouping of powers that share common modifiers (HD manual p.29), and a common modifier applies to each item. Before, a List's Charges were one supply that firing any item emptied for all. Powers meant to share fuel buy an Endurance Reserve (6E1 p.373). An item's clips and reload time are read off the List's Charges (`charges.charge_carrier`, 6E1 p.371).
- **A Compound Power's part runs dry with the Compound.** A Compound is one power, so a part whose Charges are on the Compound draws on the Compound's supply. Before, the part never ran dry. A Compound bought as a framework slot draws on the reserve.
- **A Dispelled or out-of-identity slot keeps its past uses on its reserve** (6E1 p.403, p.409; p.373 on a Multipower's overall Charges; HD manual p.29 makes Charges the exception to "the item's own modifier wins"). Before, those uses dropped out of the reserve's count while the slot was out of play. Framework reserves (Multipower, VPP, Elemental Control) remain one supply for every slot.
- Where a use is counted (`charges._pools_of`) is read off the build as bought, at any depth, for POINTS and MONEY alike, and agrees with `charge_pool` for every power. `_money_weapon_pools` is gone; the MONEY count reads the same mapping, keyed by (owner, pool). The two strict xfails are now ordinary tests (`tests/test_charges_points_defects_fixed.py`); `tests/test_charges_follow_the_books.py` covers Lists, frameworks and Compounds.
- Charges on any other purchase that encloses one (not a framework, List or Compound Power) raise `TypeError`, naming it, rather than guess.

### Known limits / not built
- A combatant rebuilt from a snapshot has no build, so no money rule can read him. A MONEY fight with one refuses to step (`MoneyRulesNeedTheBuild`, naming him). POINTS fights are unchanged.
- A held weapon has no grip, so an arm wound does not spoil it and nothing holsters it. It also does not appear on enemies' "carries" line.
- A money weapon that comes into play mid-fight (an identity switch) stops the fight: its group was never stated.
- An item whose STR Minimum alias is unreadable cannot be used as money gear, because the fight refuses to start. 19 licensed items are affected.
- 6E2 p201's STR Minimum reduction for a weapon used two-handed is not built.

### Downstream
- kirby-ai `tests/terms.py` states `FightTerms` and must add `gear` when it moves to 0.42.0. The parked kirby-api is untouched.
- Requires kirby-cost >= 0.12.0, which must be released first (then kirby-arsenal, then this).

## 0.41.0 — 2026-11-29

**Gritty Western Hero lethality, and the O.K. Corral fought as it was.** Rulings are Peter's (2026-11-27); each rule cites its page.

### Added — lethality options (all off except in `GRITTY_HEROIC`; every template states each flag)
- Template flags `use_wounding`, `use_impairing_disabling`, `use_knockdown`, `use_critical_hits`, `use_bleeding_rules`, `use_hit_locations`, and template `GRITTY_HEROIC`.
- Critical Hits (6E2 p120). Wounding: EGO Roll or flinch, no offence that Phase (6E2 p110).
- Impairing and Disabling by location, and Knockdown (6E2 p113-115). Not built: the Disabling long-term table, Running halved by a leg wound, the Knockdown retreat.

### Added — weapons and hands
- `kirby_combat.grips`: which hand holds each weapon, stated at fight start (`GripChanged`); a holstered gun is off his attack list.
- `kirby_combat.holster` (draw, holster, drop; Fast Draw) and `kirby_combat.reload` (change Clips, 6E1 p371, p76). Doctrine drops an empty shotgun and draws.

### Added — nerve, sides, horses
- `kirby_combat.nerve`: a PRE Roll when his side breaks; failing, he flees or surrenders (Western Hero p128; 6E2 p139). `NerveRolled` event; `nerve_state` returns `HELD`, `FLED` or `SURRENDERED`.
- Doctrine `abort_or_stand` for the Abort question.
- Neutral sides (`Side.neutral`), Large read off the sheet, standing bodies as cover (6E2 p45), horses that spook (Western Hero p113) and bolt from the fight.

### Added — the Brief
- `Brief.render(extra_drives=...)`; each doctrine line says why; the page says what is in his hands, and each enemy's weapons in sight (OAF only).

### Fixed
- Area attacks: each victim gets his own Hit Location; no firing through your own side.
- With Hit Locations, cover costs no OCV (6E2 p45).
- Complication severity read from `assigned_adders`, where kirby-cost keeps it.
- Telemetry states the corral's fight terms.

### Changed — the O.K. Corral benchmark
- Each man fights as his own named build (`KIRBY_CORRAL_BUILDS`, licensed, never in the repo), Gritty, every grip stated, Doc's 10-gauge, on the lot as it was from the map, with two horses on a neutral side.

## 0.40.0 — 2026-11-27

**The end of a fight: its terms, a question to the GM, and one event in the log.** Two-databases spec §6a; plan `kirby/docs/superpowers/plans/2026-11-24-fight-end.md`.

### Changed — dice state their sides
- Every `roll_dice` call states its sides (`roll_dice(3, 6)`), for kirby-dice 0.2.0, which dropped its `sides=6` default (no-defaults rule). Requires `kirby-dice>=0.2.0`. Test rollers take a required `sides` too. No behaviour change: 4216 passed, 3 xfailed, as before.

### Changed — which attacks a Combat Skill Level reaches is kirby-cost's rule
- `resolution.to_hit._csl_reaches` calls `kirby_cost.engine.csl.reaches`, and `HeroCombatant.csls` reads a level's breadth and words through `breadth_of` and `named_text`, so kirby-cost's workshop limits and this roll read one rule (6E1 72). The copies here (`_CSL_BREADTHS`, `_CSL_GENERIC_ALIASES`, `_csl_named_attacks`, the matching loop) are deleted. **Requires kirby-cost 0.9.0.**
- This engine's readings stay its own: kirby-cost's UNKNOWN (words that cannot say) reads as "does not reach"; an option that is none of HD's six reads as "single"; a hand-built level with breadth "" reads as All Attacks.
- One narrowing: a hand-built `CombatSkillLevel` with a breadth string that is none of the six (and not "") used to be matched as a narrow level; it now reaches nothing. Nothing in this repo, kirby-ai or kirby-api builds one.

### Fixed — first aid at the O.K. Corral (found running it, 2026-11-27)
- **A missed roll no longer undoes a made one.** `encounter.is_stabilized` (was `_is_stabilized`) read the latest attempt, so a second man's fumble set a stabilized man bleeding again. 6E2 p.109 stabilizes "his condition"; only a new wound undoes it.
- **No roll is offered on a man already stable**: the loop passes `enumerate_actions(..., stabilized=)` the stabilized allies, read off the log.
- **No roll is offered on, or chosen for, the dead** (negative starting BODY, 6E2 p.109). Seed 1 had livelocked: three Earps knelt over Wyatt's corpse for ~340 Phases.
- **The roll honours 6E1 57**: a 3 always succeeds, an 18 always fails. Found, not fixed: about a dozen other rolls (perception, impact, rage, images, sense penalties, coordination, self-destruct) still test only `roll <= target`.

### Changed — `stabilize_the_dying` kneels only where it is safe to
JUDGEMENT (Peter, 2026-11-27), not a rule: 6E2 p.109 says a dying man can be stabilized, not when. A fighter stops fighting to do it only when no enemy is standing, or he is in cover from every standing enemy (cover is per shooter, 6E2 p.45), or the man dies at the end of this Turn without help. Before, men bandaged a friend in the open while the other side shot them down; in every corral seed the Earps lost, that was why. Corral, 10 seeds under `TacticChooser`: Earps 7, Cowboys 3 (was 3 and 3 of 6, each Cowboy win with 3-8 Phases of first aid under fire).

### Added — `kirby_combat.ending`
- **`FightTerms(stop, end_mode)`**, stated once as the fight starts with `state_terms(session, terms)`: a new **`FightTermsStated`** row, in the same creation window as `RulingsStated` (that window now admits both). `terms_of(session)` reads it back. `StopKind`: `LAST_SIDE_STANDING`, `FIRST_BLOOD` (over at the first lost STUN, won by the one side nobody hurt, else no winner), `GM_ONLY` (only a call ends it). `EndMode`: `AUTO_STOP` or `ASK`.
- **`ASK`**: when the stop condition holds, the engine appends **`EndProposed`** (`ending`, `winner`) and holds the fight still; `answer_end(session, accept=, gm_id=)` ends it as the GM, or appends **`EndDeclined`** and the fight carries on, and the same (ending, winner) is not proposed again. `open_proposal(session)` reads the open question.
- **`call_fight(session, gm_id=)`**: the GM ends any fight now (`Ending.CALLED`), closing an open question.
- **`ended(session)`**: the `SessionEnded` row, or None.
- **`run_phase`** returns `kind="ended"` once the fight has ended (writing nothing) and `kind="end_question"` while a proposal is open; both with no actor.
- Example: `examples/the_end_of_a_fight.py`.

### Added — every event row says its kind's format
- **`BaseEvent.FORMAT`** (a `ClassVar[int]`, 1 for every kind today) and **`__format__`** on every serialized event: `to_dict` stamps it, the shipped schema pins it per kind (`const`), and `from_dict` walks an older row up through **`session.event_formats.UPGRADES[(kind, format)]`** before building the event. A version per KIND, not one global number: only kinds whose shape changes move. A row newer than the engine, or older with a gap in its chain, raises `UnknownEventFormat`. Rows written before this release carry no stamp and are read as their kind's first format (`UNSTAMPED_ROWS_ARE_FORMAT`), which they are. kirby-api's `payload_jsonb` carries the stamp through unchanged. Two-databases spec §6 R2: the Danger Room replays fights recorded today after event shapes move on.

### Added — replay parity (the Danger Room)
- **`kirby_combat.session.parity`**: `rebuilt(session)` folds a fight from its opening state through its whole log; `divergence(session)` names every place it differs from the fight that ran (vitals, positions, conditions, clock, constructs, walls, status). Empty is parity.
- **`pytest --replay-parity=FILE`** checks parity after every `run_phase` the suite makes and fails the run on any divergence; CI runs it. Tests that set state by hand are marked `@pytest.mark.state_set_by_hand(reason)` (8 today).

### Fixed — a structure brought down stays down in the replay
Found by the first sweep (`the_shootout_we_can_publish`, seed 5): smashed crates left the board in the fight that ran and stood back up in the replay, because `bring_it_down` changed the board in place and no row said so. New event **`StructureBroughtDown`** (`construct_id`, `outcome`: `smashed` / `breached` / `collapsed`, `collapse.Outcome`); `apply_event` changes the board. Same class as the Darkness field and the Force Wall.

### Changed — breaking
- **A fight with no terms refuses to step**: `run_phase` / `run_encounter` raise `FightTermsMissing`. State terms when the fight is created (next to `state_rulings`). There is no default.
- **`until=` is gone** from `run_phase` and `run_encounter`: the stop condition is the fight's own, in its log. A caller-supplied `StopCondition` object is no longer accepted per call; ask for a new `StopKind`.
- **`Roster.decide(condition)`** takes a required condition (it defaulted to `LastSideStanding`).
- **`SessionEnded`** now carries `ending` (an `Ending` value: `decided`, `called`, `stalemate`, `turn_limit`) and `winner` (a side id or None) instead of `reason: str`. Nothing emitted it before this release, so no stored row has the old shape. `apply_event` refuses a second end, and any `EndProposed` / `EndDeclined` the live fight would not have written.
- **`CombatSession.end()` is removed**: `call_fight` (GM) or the fight's terms (engine) end a fight.
- **Guards end or ask**: `run_encounter`'s Turn limit and stalemate now conclude the fight by its terms (`TURN_LIMIT` / `STALEMATE`): an auto-stop fight ends (`complete=True`, no winner); an ask fight is put to the GM (`complete=False`).
- **`EncounterResult.winner`** is read off `SessionEnded`.

### Fixed
- `SessionEnded` existed and nothing emitted it, so no fight's log recorded its end; kirby-api re-asked `Roster.decide(LastSideStanding())` in five places to find out.
- `examples/the_battle_of_four_armies.py`'s FirstBlood crowned the HURT man's side; it now uses `StopKind.FIRST_BLOOD`.

### For consumers (kirby-api, kirby-ai, Krackle)
State terms at fight create; read the end off the log; expose `answer_end` / `call_fight`; random fights state `AUTO_STOP`. kirby-ai's soliloquy reads `SessionEnded.reason`, which is gone. Fights stored before this release have no `FightTermsStated`: finished ones replay unchanged; one still in progress would refuse to step.

## 0.39.0 — 2026-11-15

**GM rulings: what the table has ruled about a body, and what it takes off the menu.**

### Added — rulings, the `RulingsStated` row, and the gate
- **`kirby_combat.rulings`**: `BodyFact` (`no_lungs`, `no_skin`, `no_organs`), `DeliveryRoute` (`breath`, `skin`, `ingestion`) and `CLOSES` (each fact to the route it closes). `Ruling(power_id, fact, sentence)`: a fact about the fighter's body when `power_id` is None (a `BodyFact` value), else the routes one of his powers travels by (a `DeliveryRoute` value, the power named by its HD `ID`). Anything outside the vocabulary, or an empty sentence, raises `ValueError`. A ruling only takes away; it never grants points, powers or defences.
- **`RulingsStated`** (new event, in the shipped schema): one fighter's rulings, appended once as the fight is created (`state_rulings(session, combatant_id, rulings)`). `apply_event` refuses a second for the same fighter and a fighter not in the fight; `state_rulings` also refuses a power ruling naming a power his build does not have. Nothing on the snapshot changes: `rulings_for(session, combatant_id)` reads the log, so a replay applies the same rulings (`()` when none were stated).
- **The gate** (`rulings_gate`, run in `loop.run._situation_for` straight after `across_the_line`): an offer whose power travels by routes is not offered against a target on whom every one of them is closed, by a body fact or by Self-Contained Breathing in the build he is in (6E1 p.247; Only In Hero ID counts only in his Hero identity). One open route and it is offered and resolves as before. A ruling on a Multipower or VPP covers its slots: routes are read off the offer's source power, then up its `parent_id`s, nearest ruling first. `closed_routes(session, combatant_id)` and `routes_of(session, actor_id, action)` answer the two halves.
- **`PhaseSituation.withheld`**: the offers a gate removed, each a `Withheld(action_id, summary, reason)`; empty when nothing was withheld, and carried onto a Held Action's question. Reason text: `Not offered against <target>: <power> needs <routes>; <target> has none of them (GM ruling: "<sentence>"; Self-Contained Breathing)`.
- **The Brief** shows every ruling in the fight verbatim under "GM rulings:" and the withheld reasons under "Not on your menu:", each only when there is one.

### Fixed — Self-Contained Breathing is read off the Adder
`HeroCombatant.has_self_contained_breathing` matched words in the Life Support's name and in an `adders` attribute build objects do not have, so a Life Support bought in Hero Designer with the Self-Contained Breathing Adder (Ravel's) never counted; only one NAMED "Self-Contained Breathing" did. It now reads the `SELFCONTAINEDBREATHING` Adder on `assigned_adders`, in the build in play. **Behaviour change:** such a character is now immune to suffocation zones and stops Choke Hold's NND (6E2 p.86), as the book says.

## 0.38.0 — 2026-11-15

### Changed — Invisibility is on only when it is switched on
`concealment.is_invisible(session, combatant)` (now takes the session) answered from the BUILD: anyone who owned Invisibility was unseen all fight, even with it in an empty Multipower slot. Recorded against Bokor, Ravel's never-used "Active Camoflage" left Bokor offered only Grab and Trip for the whole fight. Invisibility is now on when he turns it on (`turn_invisible`, a Zero Phase Action, once a Phase, 6E2 p.20) and keeps it up (`kept_up`: END each Phase, its slot holding the reserve, down when Stunned/Knocked Out or Recovering), or when it is Persistent and its slot holds the reserve (6E1 p.130). `drop_invisible` turns it off.

### Added — Desolidification
`desolidify` / `drop_desolid`, the same switch (`switched_powers`), kept up the same way. While desolid (6E1 p.192-193; `desolidification.across_the_line`): offers at him are only Mental Powers, Flash, Presence Attacks and anything with Affects Desolidified; his offers at solid targets are only Presence Attacks (RULING) and anything with Affects Physical World; Block does not cross the line (RULING); two desolid men reach each other only as any desolid man is reached (RULING: "similar special effects" is not on a build). Not built: walking through walls, Aborting to Desolidify, shrugging off a Constant attack, Area attacks catching a desolid man by the way.

## 0.37.4 — 2026-11-15

### Fixed — a Grabbed man is not offered Hide
Bokor, held by Ravel beside a wall, was offered "Hide -- break line-of-sight behind cover". The gate asked only whether cover was in reach. RULING: a Grab holds him against the grabber (6E2 p.67-68), and nobody breaks line of sight from the man whose hands are on him, so Hide is not offered while Grabbed.

### Release note
0.37.3 was tagged but never published: its shipped event schema still named 0.37.2, and the release gate refused it. 0.37.4 carries 0.37.3's fix (attack offers state the half die and pip) with the schema regenerated.

## 0.37.3 — 2026-11-15 (not published)

### Fixed — an attack offer states the half die and the pip it rolls
The plain attack offer wrote only `damage_dice`, so a 2½d6 attack was offered as "2d6" and an RKA bought at 0 dice plus a pip as "0d6K", an attack that reads as doing nothing. The resolver always rolled them; only the page the chooser reads was wrong. New `enumeration.dice_label(attack)` writes `2½d6+1K` from the same four fields the roll uses, and the Haymaker offer, which already wrote them, now shares it.

## 0.37.2 — 2026-11-14

**No licensed character names.** Comments, docstrings, tests and examples no longer name licensed Hero Games characters or rulebook example characters; tests use the maintainer's own characters (Ravel, Bokor, PowerLad) or neutral role names. The rules examples are renamed for what they show: `raw_abort_to_dodge`, `raw_blinded_per_opponent`, `raw_multipower_split`, `raw_move_by`, `raw_recover_from_stunned`. No behaviour change.

## 0.37.1 — 2026-11-14

**A Multipower split's words tell its slots apart.**

### Behaviour changes
- **An unnamed framework slot is named by what it is.** `SlotView.name` fell back to the slot's alias ("Blast"), so two unnamed slots of the same power, differing only in their Advantages, had the same name, and their presets ("Blast + remainder") read alike. An unnamed slot is now named with kirby-cost's `slot_words` ("Blast 10d6, Armor Piercing (+1/4)"); a named slot keeps its name. The `name or alias or xmlid` fallback is gone.
- **What a split buys names each slot at its rung.** `split_menu.effect_text` reads "Wall of Wind: Resistant Protection 15 PD/15 ED; Lightning Bolt: Blast 1d6": each slot holding points as "<name>: <rung>", or the label alone when an unnamed slot's label already states its rung, or the rung alone when a slot is named just what it is ("Dial 10"). Slots are joined with "; " (a label carries commas of its own). New `split_menu.slot_words_at(slot, points)`. This reaches preset `effect_text`, the re-split summary ("now Lightning Bolt: Blast 12d6") and `SlotsAllocated.effect_text`.
- **The page lists a preset as `[<answer id>] name → effect`** (was `name: effect`, which read "All in Wind Riding: Wind Riding: Flight 60m").

Requires kirby-cost >=0.8.2.

## 0.37.0 — 2026-11-13

**What a panel and a seat need for a Multipower split: its words, the board at the opening, and whether a move gets him there.**

### Behaviour changes
- **The opening split's seat sees the real board.** `_pose_opening` built its `PhaseSituation` without `distances_m` or `reach_m`, so a seat choosing the split saw `{}` and 1.0 m; both now come from `board_facts`, the one helper `_situation_for` uses too. A seat that weighed distance at the opening now gets a different (the real) answer.
- **`SlotTerms.displays` is a new REQUIRED field**: kirby-cost's words for each rung of `steps` ("" at 0), one apiece; None exactly when `steps` is None (an unpriced view). Anything constructing `SlotTerms` must pass it.
- **`SlotsAllocated.effect_text` is a new REQUIRED property in the event schema** (`schema/events.json`): what the split does, from `split_menu.effect_text` ("nothing switched on" when all are off), set by the resolver for openings and re-splits alike, for the combat log.
- **The page's "reaches him this Phase" now checks the landing.** `brief_detail.reach_lines` named a movement mode whenever the place called the move reachable; it now asks `reach.closes_on`, so a mode that arrives out of reach is not named (6E2 p.56).
- **The page lists each preset by the id that takes it.** The frameworks block printed a re-split's presets by name only, while the offer's bare id is not an answer, so a model seat that copied an id off the page was always refused. Each preset (re-split and, now also, opening: "Presets for the opening split:") is printed as `[<whole answer id>] name: effect`, the id built by `loop.chooser.complete_choice`.

### Added
- **`reach.closes_on(scene, mover_id, target_id, *, mode, budget_m, reach_m, session) -> bool`**: can he, moving `budget_m` by `mode`, END within `reach_m` of that enemy this Phase — `movement_reach`, then `within_reach` on the landing (6E2 p.56). The one copy of the question: **`martial_offers.charge_connects`** (the Move By / Move Through gate, 6E2 p.72) is its Running case, and enumeration's own copy of that gate now calls `charge_connects`. **No geometry is not an answer**: no Scene, or the mover or enemy off it, raises **`reach.NoGeometry`** (a `ValueError`); the menu's gates keep their own "nothing to judge, no gate" contract by checking positions before asking.
- **`HeroCombatant.movement_outside(framework_id)`**: his movement with every slot of that framework left out, opened or not, live or rebuilt from a snapshot (6E1 p.404-406). Before the opening `movement_view` reads the framework's slots as bought, so it cannot say what he has without the split's help. A framework he does not have raises `KeyError`.
- **`loop.chooser.answer_of(offer, action_id)`**: `complete_choice`'s inverse, what an answer names on that offer (for a split, the points over every slot), or ValueError when it does not complete that offer or breaks the rule; a seat reading an answer back does not spell the grammar either.
- **`split_menu.rung_at(slot, points)`** (was the private `_rung`): the rung a slot holding `points` stands on, the highest at or under them (6E1 p.406), so a seat reads what a preset enables (`.effect`) without restating the rule.

## 0.36.0 — 2026-11-13

**Adding damage, by the book (6E2 p.99-101), and a Haymaker that does something.** **Needs kirby-cost 0.8.0** (`Dice`, `damage_classes`, `dice_for`, `add_damage_classes`, and `augment_with_str` taking and returning a `Dice`).

### Fixed — STR on a Killing attack is counted in Damage Classes (6E2 p.99, 6E1 p.137)
kirby-cost counted Killing damage a half die per DC, so a 1d6 HKA with STR 5 was built at 1 1/2d6 (book: 1d6+1) and at STR 10 at 2d6 (book: 1 1/2d6), the Doubling Rule capped a 1d6 HKA at 2 DC of STR instead of 3, and a 1d6+1 knife lost its pip. `_build_attack_power` now hands kirby-cost the whole `Dice` and takes it back. **Every HKA wielder whose STR isn't a multiple of 15 above his dice hits for less than before**, which is what the book says.
- **Deleted:** `maneuver_effects.killing_dice`, a second copy of p.99's Killing column; its callers use `kirby_cost.engine.damage.dice_for`.

### Added — a martial maneuver made with a weapon (6E2 p.94, p.101)
A maneuver HD marks "used with a weapon" was offered and resolved barehanded (56 corpus maneuvers on 16 characters).
- **`MartialManeuverView.weapon_use`** (new, required): `WeaponUse.BAREHANDED`, `EITHER` (HD's flag plus a WEAPON_ELEMENT purchase) or `WEAPON_ONLY` (HD's flag and no Element: a weapon style, he cannot use them with bare hands, p.94). PeterB's ruling: HD's flag is trusted as stated; a build's weapons carry no Weapon Familiarity category to check an Element against.
- **Offers:** one form per hand-to-hand weapon of his own in his hand (`LegalAction._wielded`, id suffix `:with:<power id>`, summary "... 5d6 with his Club"). `WEAPON_ONLY` isn't offered barehanded.
- **`weapon_maneuver_power(weapon, mv, effect, *, velocity_mps)`**: the weapon's dice (its STR already in) plus the maneuver's DCs and velocity DCs, through `add_damage_classes`; the weapon's type, defence and END. p.101's example holds: a Martial Strike takes a 3d6 club to 5d6 and a 1d6 HKA sword to 1 1/2d6. Not built (so not offered) for a maneuver that adds no dice (Killing and NND Strikes, p.101: it is there to tell things apart, not to add), a must-follow-Grab maneuver, a weapon that isn't Normal or Killing, or an Advantaged weapon (its DC rate, p.99, isn't priced yet).
- The row records `wielded_power_id` / `wielded_name`.

### Fixed — Haymaker (6E2 p.70, p.73)
Haymaker cost a Phase and did nothing: its +4 DC and -5 DCV came from `modifiers_for_pending_attack`, which nothing called, and it put the bonus on "the next attack" where p.70 lands the wound-up blow itself at the very end of the next Segment.
- **Offered per attack or Strike** on the menu that +4 DC is a number for (Normal or Killing, no Advantage that reprices its DCs): id `haymaker:<attack id>`, with the judged page's wording carried through. Not while one is pending.
- **`haymaker.declare(session, id, *, attack_action_id, target_id)`** records the attack and the (turn, segment) it lands; **`pending`**, **`dcv_delta`** (-5 while pending, applied beside Dodge in `recording.py`), **`due`**, **`close`**, **`land_due`**, **`can_haymaker`**, **`with_bonus`**.
- **The loop lands it** when nobody is left to act in the Segment, before the clock advances: the same attack off his menu as it stands then, +4 DC. If it's gone from his menu (target out of reach or sight) or he can't act, it's ruined and the row says why.
- **An Abort ruins it** (p.70), in `abort.py`'s one door.
- **Deleted:** the `Haymaker` class's `modifiers_for_pending_attack` and `declare`'s `planned_attack_action_type`.

### Examples
- **`examples/raw_abort_to_dodge.py`** — 6E2 p.24's Abort examples through `run_phase`: The dodger's Segment 6 Dodge, the Abort before his DEX, the Abort from a Held Action, the SPD 4 Block a Segment early, and no Abort after acting.
- **`examples/raw_adding_damage.py`** — 6E2 p.101 (club and sword), p.99 (STR on a 1d6 HKA), p.70 (the Haymaker and the Block that ruins it).

## 0.35.0 — 2026-11-12

**A Multipower's reserve is divided by the man who owns it, in points.** Until now a variable slot "took what the fixed slots left, in build order" (0.34.0's "still open"), a slot's attack ran at full power wherever the points went, and the engine never asked how the reserve was split. Now (6E1 p.404-406) he states the split, and every reader (attacks, movement, defences, characteristics, and every offer read off a source power) reads a slot at the points it holds: as many LEVELS as fit them, none if it holds none. Pricing is kirby-cost's, not this engine's: `kirby_cost.engine.allocation.levels_within`, reached through `HeroCombatant` (`_priced_at`, `_power_at_split`, `_slot_contribution`, `powers_at_split`). **Needs kirby-cost 0.7.0** (`levels_within`, `ladder`, `step_display` with their required `hero`, `NotLadderable`, `characteristic_states(..., slots=...)`, `contribution_from_held_slot`).

- **New event `SlotsAllocated`** (`combatant_id`, `framework_id`, `slot_points`, `opening`). `slot_points` is ABSOLUTE and names every slot of the framework (0 = off). `opening` is True for the split a fight begins with.
- **The split lives on the combatant:** `CombatantState.slot_points` (`{framework_id: {slot_id: points}}`) and `standing_splits` (the player's named, saved splits: `StandingSplit(name, points, standard, position)`). **`active_slot_per_framework` is removed.**
- **Every Multipower opens the fight with a stated split.**
  - Before Segment 12 `run_phase` poses one `opening_split:<framework>:split` offer per Multipower (roster order, then framework order; fixed-only Multipowers too; EC and VPP have no reserve to divide). New menu kind `opening_split`, `PhaseSituation.opening`, `loop.pending_openings`, and `NoOpeningSplit` (a defensive guard: a Segment began with an opening pending).
  - The offer is a `SplitChoice` with nothing in force. "Every slot off" is a legal, stated answer. An opening is not a Phase and not a re-split, so p.410's once-a-Phase is untouched.
  - **No default.** The standard combat set is among the presets and is never applied without an answer.
- **The re-split is one offer per opened Multipower:** `reallocate_slots:<framework>:split`, answered `=<slot>@<points>+<slot>@<points>`; was one offer per whole set of slots (`reallocate_slots:<framework>:<slot,...>`). It carries `presets`: the player's standing splits, "All in <slot>", "Even", "<fixed slot> + remainder", each with what it buys in kirby-cost's words (`step_display`). Fixed-only Multipowers still list whole sets, now with completed split ids.
- **Removed:** `active_slots` and `validate_allocation` (replaced by `validate_split` and the split held on the combatant); `parse_reallocation` (replaced by `framework_id_of` and `split_of_action`, which refuses the retired slot-list id); `damage.scale_variable_slot_dice` and its export from `kirby_combat` (nothing called it; it floored dice proportionally, which is not the book's rule); the Elemental Control and VPP slot-switch offers.
- **`FirstLegalChooser` refuses an opening by name** (`InvalidChoice`, saying so) and passes over the re-split offer of a Multipower with a variable slot (its bare id is no answer). A fixed-only Multipower's whole-set offers are complete ids, so it can still take those, behind the unchanged "don't disarm him" guard. Choosing how a reserve is divided is his, and "the first preset" would be this seat choosing it. **Until kirby-ai ships its `choose_split`, a deterministic seat answers a split from the offer's presets;** `examples/the_ok_corral.py` carries one (`PresetSplitSeat`), which takes the standard combat set if there is one, else the preset buying the most attack dice.
- **Priced vs plain framework views.** `priced_framework_view()` prices every variable slot's rungs (and raises for a variable slot kirby-cost cannot ladder, e.g. Damage Reduction); `framework_view()` is plain and prices nothing. A part share of an unladderable slot is refused (`NotLadderable`); nothing, or its whole cost, is fine.
- **Defences and movement follow the split:** Resistant Protection 15/15 at 9 points is 3/3, Flight 60m at 20 points is 20m, a slot holding nothing gives nothing (6E1 p.406).
- **Offers read off a source power follow the split** (fixed in this release before it shipped; the final review found them reading the build as bought). Mind Control, Mind Scan, Flash, Entangle (physical and mental), Mental Illusions, Telepathy, Aid, Drain, Healing, Dispel, the Teleport escape from an Entangle, Force Wall, Darkness and Images all walk the build through one door, **`HeroCombatant.powers_at_split(xmlids)`** (and `at_split(power)` for a reader that already found one): a slot holding nothing is not offered, a slot holding part of its cost is offered and resolved at the dice its points buy (6E1 p.405: a 6d6 STR Drain that has taken 40 points leaves him only 4d6). Bokor opened with only his Ranged Killing Attack on was offered two Flashes, two Mental Entangles, Aid, Drain and Mind Control out of slots holding 0 points; he is offered none of them now. A Damage Over Time Drain's later increments, a kept-up Darkness or Image's upkeep END and `attack_view` read the slot at the split too (`attack_view` refuses a slot holding nothing by name).
- **Characteristics bought in a slot follow the split** (also fixed before shipping: they were laddered and offered but bought nothing). Ravel's variable "Reinforced String" (+30 STR, 30 AP) is STR 10 at 0, 25 at 15 and 40 at 30; Power Lad's fixed +45 STR slot is STR 40 off and 85 on. kirby-cost composes it (`characteristic_states(..., slots=...)`, fed by `HeroCombatant._held_slots`); a rebuilt combatant shifts his recorded characteristics by the rung his split picks (`SlotEffect.characteristics`, new snapshot field `slot_characteristics`). Before a framework is opened the build reads as written, and HD marks both of these slots `AFFECTS_TOTAL="No"`, so **before this release no characteristic slot in the corpus ever counted**, at any split. PD and ED bought in a slot stay with the defence terms (`defence_terms`), as before.
- **A split names every slot.** For an opened framework, a slot its split does not name raises `KeyError` naming it (`framework.share_of`) in every reader (`_slot_standing`, a rebuilt combatant's `_slot_swaps`, `upkeep.slot_still_allocated`, the Mind Scan lock, the brief), where it was silently read as off. The resolver refuses to open or re-split a framework with a slot that has no HD id of its own (`hero_view.slot_id_is_stable`): its id would be process-local and the split could not be read back.
- **A standing split that no longer fits is named at the opening** too, in the opening offer's words and in the brief, not only once the framework is opened.
- **"<fixed slot> + remainder" shares the rest evenly** (spec §5.3), the same sharing as "Even"; it filled the variable slots in slot order. Merrick's "Wall of Wind + remainder" is now Resistant Protection 15 PD/15 ED, Blast 1d6, Flight 10m (was Blast 3d6).
- **A slot costing nothing can be switched on:** its most is 1 point, its ladder's top rung (`framework.slot_max_points`), in validation and presets alike; it was refused above 0.
- **A Multipower of one fixed slot** is offered its on and off splits (an opening may leave it off, R13); it was offered nothing.
- `Allocation` is read by field name (`.active`), not index; `enumerate_actions` no longer accepts a plain 4-tuple.
- **New RAW alignment page `examples/raw_multipower_split.py`** (6E1 p.406, Merrick): 30/30, 40/20, Protection on with 15 left, 10/40/9, and 30 into Flight 50m with +1/4 Reduced Endurance (24m), each asserted through the real views.
- **Breaking for consumers:**
  - **Old fights and snapshots are not replayable.** A snapshot lacking `standing_splits` is refused by name, and one carrying `active_slot_per_framework` is refused as retired; an event log from before this release has no openings, so a fight cannot be re-run from it.
  - A menu consumer must expect `opening_split` and the new `reallocate_slots` id shape, and a seat must answer both (`complete_choice(offer, points)`).
  - `events.json` gains `SlotsAllocated`; `x-kirby-combat-version` is 0.35.0.
  - A snapshot lacking `slot_characteristics` is refused (recorded before this release).
- **Suite:** 4085 passed, 3 xfailed with `KIRBY_COST_HDT` and `KIRBY_COMBAT_BUILDS` set; without either, 3754 passed, 330 skipped, 2 xfailed. Arithmetic, from `03afd236` (4041 / 3 xfailed with; 3747 / 293 skipped / 2 xfailed without): the final review's fixes added 44 tests and removed none (17 source-power offers, 10 characteristic slots, 9 split-names-every-slot, 4 menu, 3 opening, 1 `attack_view`): 4041 + 44 = 4085 with the env. Without it, 7 of the 44 are synthetic and run (3747 + 7 = 3754) and 37 need the template or the corpus and skip (293 + 37 = 330). 0.34.0 recorded 3902 with the template.

## 0.34.0 — 2026-11-12

**What a man puts on the board lasts exactly as long as the book says.** Darkness, Images and Barriers were each kept by their own rule, and the rules were menu rulings: one field, one Image, one wall at a time; Images never came down at all; a Barrier cost nothing; no Charge was ever spent. Every rule below is cited to its page.

- **New module `upkeep`: the price every maintained power pays, one copy.**
  - A Charge each Phase if it has Charges (6E1 p.369: a Charge usually lasts one Phase; p.403: a Constant Power uses one Charge a Phase).
  - Otherwise its END (p.129-130), read off the sheet (`end_usage`). A 0 END or Charged Darkness was priced from its Active Points.
  - The Framework rule (p.402): a Constant power stops when its slot loses the reserve.
  - Line Of Sight (p.129), and Stunned or Knocked Out as the Segment ends (p.347, 6E2 p.107).
  - `lingering` (Constant attacks) and `standing_areas` (Constant zones, Damage Shields) now pay through it, so they too run on Charges; their two copies of the slot check are gone.
- **New module `kept_up`: Darkness fields and Images share one Constant lifetime.** It replaces `darkness_fields`' upkeep; `darkness_fields` keeps only the field record.
  - At the top of his Phase each thing he keeps pays for itself. p.129, the caster keeps two uses going at "20 END per Phase", and p.188: he may keep several Darkness fields up together as long as he pays END for each.
  - Off at the end of a Segment he is Stunned in; off on a Recovery (6E2 p.131).
  - **Images now do all of this.** Until now an Image cost nothing, was kept up by nothing, and never came down.
- **No count limits.** The one-wall, one-field and one-Image guards are gone. They had no page behind them, and the wall guard looked among the constructs, where a raised wall never is. END, Charges and the reserve limit him.
- **Turning one off is per item:** `drop_darkness:<field>` and the new `drop_image:<image>`, each a Zero Phase Action (6E2 p.20).
- **Using any of the three costs its use:** END off the sheet, or a Charge (p.334), hit or miss. A Force Wall cost nothing. Their placement rolls now take the Range Modifier (6E2 p.40), which none did.
- **A Barrier at Range is placed by an Attack Roll against DCV 3** (6E1 p.172). Within Reach (1m, 6E2 p.40) no roll is made. A miss raises nothing; the END is spent. Once up it stays until destroyed and costs nothing more (p.172: Instant, so END is paid only when the Barrier is made).
- **Offered only when he can use it now:** its slot holds the reserve (p.402: allocate, then turn it on), a Charge is left, and nothing on it changes how it lasts in a way not built. **Not offered:** Uncontrolled (p.354), Continuing Charges (p.371-372), Fuel Charges (p.373), and a Barrier bought "Costs Endurance (to maintain)" (p.172, p.376). None of that last is in the corpus.
- **The chooser sees the reserve.**
  - A `reallocate` offer names its slots, says fixed or variable and what each draws, which slots it switches off, and any Darkness field or Image that goes down with them (p.402). It read "make active: 4417(30pts)".
  - The brief's frameworks show "N of M points in use, K free" and what fixed and variable mean (p.405-406).
- **New event `ChargeSpent`** (`combatant_id`, `power_source_id`, `reason`): a Charge used outside a use's own row (upkeep, or a placement's use). `charges.spent_charges` counts it.
- **Reasons** (`DarknessEnded.reason`, an Image's `image_ended` row, which now carries `reason`) are `upkeep.UpkeepEnd`. New values: `out_of_charges` and `slot_switched_off`. `LingeringEnd` and `StandingEnd` gain `out_of_charges`.
- **Breaking, for importers:**
  - `darkness_fields.DarknessEnd`, `maintain_darkness`, `darkness_at_segment_end` and `after_a_recovery` moved to `upkeep.UpkeepEnd` and `kept_up`.
  - `enumerate_actions(own_decoy_live=)` is now `kept_up_items=`.
  - `decoys.own_decoy_live`, `enumeration.has_live_own_force_wall` and `has_live_own_darkness` are deleted.
  - `Images.dismiss` requires `reason`.
- **Schema change:** a new event kind (`ChargeSpent`) and a new action kind (`drop_image`). `drop_darkness` ids now name the field.
- **Still open:** a variable Multipower slot's split is not chosen; variables take what the fixed slots leave, in build order. `damage.scale_variable_slot_dice` (p.405) is still called by nothing. That is the next release.

## 0.33.4 — 2026-11-11

**A Darkness field is kept up, or it comes down.** 0.33.3 made a field outlive the Phase it was cast in and so made it last the whole fight: nothing ever took one down. Found in a local Tessaly vs D-Soldier fight where both were blinded for good and neither was offered an attack again.

- **New module `darkness_fields`.** 6E1 p.188: Darkness is Constant and lasts as long as he pays its END. At the top of the caster's Phase (6E1 p.130) the field is kept only if the power is still his, he has Line Of Sight to it (6E1 p.129), and he can pay its END; then he pays.
- **Stunned or Knocked Out: off at the end of the Segment** (6E1 p.347, 6E2 p.107), checked against the `stunned` status as the Segment ends, NOT `stunned_or_recovering_for`: a man who has recovered will no longer be Stunned when the Segment ends, so his field stays.
- **A Recovery lets it go** (6E2 p.131: he cannot keep even a Constant Power going).
- **New offer `drop_darkness`**, a Zero Phase Action (6E2 p.20: "turning off a Power"). The one-field-at-a-time guard is kept as a menu ruling (6E1 p.188 allows more, each paid for); dropping it puts the `darkness_zone` offer back.
- **The cast costs its END** (6E1 p.188 "Costs END: yes"), hit or miss. It cost nothing. (A Force Wall's cast still costs nothing; not changed here.)
- **New event `DarknessEnded`** (`construct_ids`, `reason`, `source_combatant`), folded by `apply_event` off the scene. Reasons: `dropped`, `could_not_pay_end`, `lost_line_of_sight`, `owner_stunned_or_out`, `owner_took_a_recovery`, `power_not_on_build`.
- **Schema change:** a new event kind and a new action kind (`drop_darkness`, classified non-threat). Consumers that check event coverage must handle `DarknessEnded`.

## 0.33.3 — 2026-11-11

**A Darkness field stays up after the Phase it is cast in.** Found in a local fight (Tessaly vs 12 henchmen, session 35de6a41): she cast Darkness at 14/30 STUN, and three Segments later the soldiers knocked her out through it.

- `Darkness.place` wrote the zone straight onto `scene.constructs` and logged a `ConstructSpawned`, which `apply_event` keeps as audit only. kirby-api rebuilds the fight from its rows every Phase, so the zone was gone by the next Phase; `rewind_to_sequence` and a Krackle replay never had it at all. The Force Wall's defect (fixed by `BarrierRaised` in 0.22.0), with the same cure.
- **New event `DarknessPlaced`** (one per Sense Group): `construct_id`, `polygon_xy`, `elevation_range_m`, `sense_group`, `creator_immune`, `source_combatant`. `apply_event` folds it onto a new construct list, and is now the only thing that puts a Darkness field on the board. `ConstructSpawned` is still emitted beside it, as before, for Krackle and the narrator.
- The zone no longer carries a timeline segment number in `Construct.segment` (a wall's two-point line); a zone's geometry is its polygon only. Its `created_at_seq` is the `DarknessPlaced` event's own sequence.
- **Schema change:** a new event kind. Consumers that check event coverage (kirby-app's `eventCoverage.test.ts`) must handle `DarknessPlaced` when they pin 0.33.3.

## 0.33.2 — 2026-11-11

**A man Knocked Back into a wall stops on his side of it, not inside it.** Found in the corral recording: Doc's coach gun knocked Billy Claiborne into Fly's gallery, the engine left him exactly on the wall's line, and every sight line to or from him crossed the wall, so nobody saw him and he saw nobody.

- Knockback (and a throw, which shares it) stops `kirby_world.geometry.WALL_FACE_CLEARANCE_M` (1 cm, numerical, not a rule) back along his path, via `short_of_the_wall`. 6E2 p.118: he hits the wall and stops.
- `WallCollision.impact_position` is still the point ON the wall; a man who shatters it continues "through the hole" (p.118) from there, and what he has left past it is `distance_into_wall_m` less the wall's PD + BODY.
- Requires `kirby-world>=0.2.1` (running into a wall stops the same way).

## 0.33.1 — 2026-11-10

**The menu stops overselling: a move says what it buys a shooter, and a Presence Attack the dice it rolls.** Found in a local Blight-vs-UNTIL fight: 0 hits in 7 shots at -4 OCV, never once closing, and three group Presence Attacks.

- **A Half Move states where it ends and the Range Modifier there against now** ("ends 8m from him, Range Modifier 0 there, -4 now (6E2 p.40)"), from `closing_move` + `placement.landing_of` (the resolver's calls) and `tables.range_penalty` (the to-hit roll's). `half_move_offers` now takes the actor. Rerun: Blight Half Moved to close three times, citing the modifier, and won.
- **A Full Move is called one.** The `move` offer said "Half-move ... cuts range penalty next phase"; it is a Full Move, the whole Phase, no attack (6E2 p.26).
- **The brief's "Reaching them" says reach to strike**, so a shooter does not read "none of your movement reaches him" as "you cannot close".
- **A Presence Attack offer states the dice the resolver rolls** (`pre_attacks.landing.stating_the_dice`): PRE/5 less 1d6 in combat (6E2 p.138), less 1d6 for each earlier one at the same man (p.140); the group offer lists each man's dice. It said PRE/5, a die more than any Presence Attack in a fight rolls.
- **`presence_attack_demoralize` is not advised once his last Presence Attack did nothing to anyone** (it waited for two). PeterB: "if he sees a PRE attack doesnt work he's less likely to redo". The offer stays; the doctrine stops recommending it.

No event shape changes.

## 0.33.0 — 2026-11-10

**A disease can be caught: Variable Effect and Damage Over Time Drains reach the menu.** Found when Blight (CV3) never once used his Acute Disease (Drain "any two characteristics at once", Variable Effect, Expanded Effect x2, Damage Over Time 6 increments every 2 Segments, defenses once, Lock Out). Two separate refusals kept it off every menu.

- **Variable Effect (6E1 p.144-145).** An Aid or Drain with Variable Effect bought against "Characteristics" lets its user choose which characteristics each use affects, Expanded Effect's levels saying how many at once. It is offered ONCE per target carrying the choice: new field `LegalAction.choice` (`adjustments.CharacteristicChoice`, `characteristic_choice(power)`, `ADJUSTABLE_CHARACTERISTICS`). "Any two" of 17 is 136 pairs; offering each would be a 1,000-line page. The seat answers `<offer id>=A+B`; `loop.chooser.completion_of` and `validate_choice` hold the answer to the rule (count, distinct, in the domain) and `complete_choice(offer, picked)` writes one. **The bare offer id is not an answer** and raises `InvalidChoice` (which now carries a `note`). `FirstLegalChooser` completes with the first names in sheet order. A special-effect category ("Fire Powers", "Magic") stays unbuilt: no build records a power's special effect.
- **Damage Over Time on a Drain (6E1 p.330-332).** A one-target Damage Over Time Drain is offered (`attack_shapes.offer_is_buildable` refused every one). The use is the Attack Roll; each increment is its own Drain roll, one interval apart, less Power Defense per increment or out of one application of it with "defenses only apply once" (`actions.adjust.drain_dose`). Lock Out bars a second use on the same victim until the first has run. Increments ride the existing Damage Over Time clock (`lingering.fire_due_doses`); `LingeringAttackApplied` gains `adjusts` (the stats each increment drains), so the schema changes. A Constant or Area Damage Over Time Drain stays unoffered.
- **The offer says what it does.** Aid, Drain and Healing offer lines now open with the power's name and, for a Damage Over Time power, state its increments, interval, defense and Lock Out (`adjustment_offers.over_time_text`). The page showed Blight's disease as "1d6 Character Points" beside a 4d6 Killing Attack, and his week-apart Chronic Disease read the same.

- **Penetrating follows 6E1 p.344.** The minimum is one point per Normal Damage BODY on the dice rolled (0 for a 1, 2 for a 6), on a Normal attack's STUN and a Killing attack's BODY, never with an AVAD, and applied after Damage Reduction, which cannot reduce it (p.186, p.188). It was one BODY per die on every attack, before Damage Reduction. `resolution.penetrating.penetrating_minimum` (`PenetratingMinimum`, `normal_body_on`) replaces `penetrating_floor`.

- **`kirby_combat.odds`: what an attack is worth before it is rolled.** `chance_to_hit`, `expected_burst_hits`, `average_through` (`Through`: mean STUN and BODY through his defences), `expected` (`Expected`: chance, hits, STUN, BODY; Autofire per hit), `expected_area`, `block_chance`, and the dice (`sum_pmf`, `chance_of_rolling`, `damage_rolls`). Lifted from kirby-ai's EV seat, which assembled its own damage step and missed the Penetrating minimum. Every damage roll is a real roll through the attack door's own step, proven equal to brute force over all 6^n rolls.
- **His page says what his own last actions did** (`own_record.own_record_lines`, section "What your last actions did:"): his last four actions and what they visibly did, a run of misses on one man ("you have missed Agent 1 4 times running"), and a Presence Attack's effect on each man. Facts, never advice. On a judged page a miss is in words ("missed badly"), since the margin would give away the enemy's DCV; on a man he cannot now perceive, only that the blow connected. Found when Blight missed a dodging agent nine times and repeated Presence Attacks that did nothing (combat-decisions spec, Phase 7's feedback).
- **Two doctrine lines read the fight.** `sustained_fire` applies only when an enemy is behind cover from where he stands, and names that man (`tactics.catalog._filters._enemies_in_cover`, the attack door's own per-pair cover reading); it was advised against men in the open, where "every blocked shot chips the wall" is false. `presence_attack_demoralize` states 6E2 p.138-139's tiers (it said "OCV/DCV drops by 1-3") and the repeat penalty (p.140), and is not advised once his last two Presence Attacks did nothing to anyone (`own_record.own_actions`).
- **`odds.chance_to_stun`** and `odds.stun_through_pmf`: the chance an attack leaves him Stunned (6E2 p.106), one hit at a time or, Coordinated (6E2 p.46), every hit added to what the window already pooled on him this Segment (`coordination.pooled_stun`). Several Penetrating or Armor Piercing attacks that each fall short of CON Stun a man together.
- **`resolution.damage_taken`**: the attack door's damage step (defense, Damage Negation, damage, defences, cover, AVAD, Damage Reduction, Penetrating, halving, STUN for BODY), lifted verbatim out of `actions/base.py` so the resolver and `odds` run one function.
- **The engine reads the fight (6E1 p.93).** At the top of his Phase the loop rolls his Tactics, else his INT Roll, once, and records `FightRead` (new event; schema changes); `PhaseSituation.fight_read` shows it to every seat. kirby-ai rolled this itself, outside the log. **Every Phase now rolls one more 3d6**, so a scripted dice sequence or a replay's dice stream shifts by one roll per Phase.

**Behaviour change:** characters with such powers now use them. A fight recorded before 0.33.0 replays unchanged (the new offers were never chosen in it).

## 0.32.1 — 2026-11-09

**Anything bought inside a Compound Power reaches combat.** Requires **kirby-cost >= 0.6.5** (Compound parts keep their ids through the build doc).

- kirby-cost keeps a purchase's parts in three lists: a framework's slots in `sub_powers`, a List's contents in `objects`, a Compound Power's parts in `powers`. Nine walks read one list, so a Compound Power's attacks, defences, senses and mental powers were invisible, and `_find` could not resolve a chosen part. The corpus a government agent and a cult agent carry their blasters that way and fought unarmed; 353 local characters carry a Compound Power. `kirby_combat.parts.parts_of` (and `PART_LISTS`) is now the one place that knows the three lists, and a ratchet test fails on any new single-list walk.
- `actions.autofire.burst_hits_on(to_hit, shots)`: 6E2 p.44's Autofire count read off a `ToHitResult`, including 6E2 p.37's natural 3. The burst resolver delegates to it; kirby-ai's EV seat reads it to price a burst.

**Behaviour change:** characters with Compound Power attacks now attack with them, and their Compound Power defences now defend. A replay of a fight recorded before 0.32.1 rebuilds those characters with the extra powers.

## 0.32.0 — 2026-11-02

**Squad tactics: a man reads what can hurt him, where cover is, and his squad leader's orders** (squad tactics spec `kirby/docs/superpowers/specs/2026-11-02-squad-tactics-design.md`). Requires **kirby-world >= 0.2.0** and **kirby-terrain >= 0.4.0**. Worked example: `examples/a_squad_takes_cover.py`.

- **Defences and the threat picture.** `Defence` (enum) and `answers_to(view, kind=)` say what answers a threat; `threat_picture(situation)` returns a `ThreatPicture` of `ThreatLine`s (one per power an enemy has been seen using: whether it reaches him, an area's size, how many squadmates one use would catch, what answers it), `i_can_reach` (the perceived enemies his own attacks, or bare hands, reach now) and his best cover; `powers_seen(session, enemy_id)` is the judged list it reads. Cover now comes through `kirby_world.cover.cover_spots`.
- **Dive for Cover is an area Abort** (6E2 p.25, p.87): `Reaction.DIVE_FOR_COVER`, `area_defenders`, `dive_destination`, `dive_mode`; event `DivedForCover`.
- **Squads and orders.** The GM declares squads (`HeroCombatant.squad`; `Squad`, `squads_of`). The engine names each leader from the builds (`leader_of`, event `SquadLeaderNamed`). At the top of his own Phase the leader's seat is asked `give_orders(page)` (`OrdersChooser`, `OrdersPage`) and answers `SquadOrders` of `FireTeam`s with a `TeamTask` each, or `KEEP_ORDERS` (`KeepOrders`); `validate_orders` refuses the rest (`InvalidOrders`) and the engine records `SquadOrdersGiven`. Giving orders is a Zero Phase RULING (6E2 p.25). A man reads his order with `orders_for` and `order_fit` says whether an offer carries it out; an order is a fact on his page, never a cut of his menu. The brief gains "What can hurt you", "Cover" and "Your orders" sections and the suffix " (carries out your orders)".
- **Self-destruct.** A `self_destruct` offer, its resolver and event `SelfDestructRolled`; `morale.casualty_fraction`.

**Breaking changes**

- `react_to_attack(..., *, roller)` requires `roller`.
- Dodge, Block and Roll With The Punch are no longer offered against an area attack rolled at its target point (6E1 p.321: DCV 3). A ranged Surface is the exception: it is rolled against his own DCV (6E1 p.323), so it keeps the single-target menu and defence row (`area_attack.rolled_against_the_point`).
- `Squad.side` is a `Side`, and `leader_of(session, squad_name, side)` takes the `Side`; a string side raises `TypeError`. The events still carry `side.id`.
- Dive for Cover's failure follows RAW (6E2 p.87): he is left in the air at his start with no change to DCV, takes 1d6 less Knockback, and lands prone at his next Phase.
- `arena_for` and `generate_arena` require a `generator` (kirby-world 0.2.0).
- A squad leader's chooser needs `give_orders`. `FirstLegalChooser` and `TacticChooser` answer `KEEP_ORDERS`; a seat with no `give_orders` still runs every fight that declares no squads.
- The furnishing `move_to_cover` offer id changed from `<id>#edgeN` to `<id>`.
- `events_involving` now also finds names inside lists of dicts in a payload, and `leader_id` is a naming key.

**New events:** `DivedForCover`, `SquadLeaderNamed`, `SquadOrdersGiven`, `SelfDestructRolled` (schema regenerated).

**Known gaps**

- Enumeration does not gate a ranged attack's maximum range, though the threat picture does.
- The self-destruct's "at or under 0 STUN" capture clause is not built: an unconscious man takes no action.
- A dive pays no END.
- A cover spot that hides him from every enemy (pure hiding) is never offered: the menu keeps only cover he can shoot from (ledger R20).
- The Abort reactor weighs an incoming single-target attack at 1, not 1/men she can reach; the 1/N weight is for his own Phase only (ledger R27).
- An attack made from a Held Action never reaches `react_to_attack`, so it offers no Dodge or Dive for Cover. This predates squads, but HOLD orders make Held Actions more common.

## 0.31.0 — 2026-11-02

Three findings from a local Tessaly fight. Requires **kirby-cost >= 0.6.4** (the build doc keeps a custom modifier's name).

- **A Self Only power is never fired at anyone else.** HD's custom advantage or limitation is XMLID="MODIFIER", and its name is its meaning. The robot villain's Self Destruct System is "RKA 8d6; 1 Charge which Never Recovers, Self Only, No Range": the engine read no custom limitation, offered it as an attack, and the robot put 57 STUN into Tessaly with it and kept fighting. New `power_modifiers.CustomLimitation` (the names the engine reads, matched whole, case aside; RULING in its docstring) and `custom_limitations_of(power)`; `AttackPower.self_only`. A Self Only attack is unbuilt (`unbuilt_reasons`), so not offered: when a robot sets it off (to avoid capture, or when it judges the squad is lost; Peter, 2026-11-02) is not built yet. Tests: `tests/test_self_only_is_not_an_attack.py`, `tests/loop/test_offered_means_resolves.py`.
- **Every STUN/BODY/END change names who caused it.** New field `VitalsChanged.caused_by` (schema regenerated): the attacker for a hit and for the knockback, fall or collapse it brings; the man himself for a cost he paid (END, STUN for END, a Side Effect, recoil); None for a hazard or a fading adjustment. **Breaking:** `record_vitals_change`, `impact.impact_damage`, `impact.fall`, `impact.keep_footing`, `collapse.bring_it_down` and `actions.recording._apply_damage` require `caused_by=`. Tests: `tests/loop/test_the_record_says_who_did_it.py`.
- **`events_involving(session, combatant_id)`** (import surface): the rows of the record that concern one fighter, as actor, target or cause; the acting order and other rows that merely list everyone are left out. Raises KeyError for a combatant the fight does not have. Module `session/involvement.py`; tests `tests/loop/test_events_involving.py`.

## 0.30.0 — 2026-11-01

**The judged page: a fighter's page describes an enemy as she can judge him, not by his sheet** (Peter: facts are "what she can reasonably judge… what she can judge herself in context"). Spec `kirby/docs/superpowers/specs/2026-11-01-combat-decisions-design.md`, Phase 3a. Module `kirby_combat/judgement.py`; tests `tests/test_page_knowledge.py`, `tests/test_judgement.py`, `tests/loop/test_the_page_judges_enemies.py`.

- **New required template switch `page_knowledge: PageKnowledge`** (`JUDGED` | `SHEET`, no default). Every named template is `JUDGED`; `SHEET` stays for benchmarks and tests that want the full sheet. Serialised by value, like `TieRule`.
- **Under `JUDGED`, each enemy she perceives reads as:** how hurt he looks (`classify_health`); the powers he has used this fight (first-use order, capped at `MAX_SEEN`); how each hit on him visibly landed (staggered, dropped, knocked back, went down, or kept fighting; capped at `MAX_HITS_LISTED`, most recent kept); plain features (a mook only under the mook rules, a machine when his build has Automaton, down); his distance; "has not acted yet" on Turn 1. An enemy she cannot perceive keeps the one line he had; one reached only by a mind lock reads "his mind is in reach". RULINGS in the module docstring: seen powers count every use while he is perceived now (the log does not record who saw what); no STUN or BODY numbers; flying is omitted because the engine tracks no current movement mode.
- **Gone from a judged page:** the matchup estimate (STUN through his defences), the attacker's exact OCV on the Abort page, and his DCV and the to-hit number in attack offers (`LegalAction.judged_summary`; read through `Brief.offer_summary(action)`, which every consumer that shows an offer to a seat should use). Allies and the actor keep the full sheet. A `SHEET` page is byte-identical to 0.29.2 (golden test).
- **One predicate:** `brief_detail.page_is_judged(situation)`. **Breaking:** a Brief whose situation has enemies and no session now raises, naming what to pass, instead of guessing which page to draw.
- **Behaviour change:** every named template's model page changes; recordings replay to the same events, but what a seat reads, and so what it chooses, differs.

## 0.29.2 — 2026-11-01

- **A man's skill rolls are his own.** kirby-cost works a skill's roll out lazily against one global active hero, and `LoadedHero` tells multi-hero consumers to set it before reading. `HeroCombatant.skill_rolls` did not, so in a fight every DEX- or INT-based skill (Stealth against PER, Paramedics, Acrobatics, Breakfall, Teamwork, Tactics) rolled off the characteristics of whoever was built last. It now reads them with its own build active and restores the previous one. Found on prod (fight a2caf042): every agent's Teamwork came out 11- where his sheet says 12- or 13-. Test `tests/test_skill_rolls_are_his_own.py`. **Behaviour change:** multi-character fights replay differently wherever a skill roll was made.

## 0.29.1 — 2026-11-01

- **The Coordinate roll is the one on the character sheet.** `coordination.roll_profile` worked Teamwork out as 9 + DEX/5 (and Tactics as 9 + INT/5) from whether the skill was present at all, so a Familiarity, "an 8- roll" (6E1 p.62), coordinated as the full skill, and levels bought in the skill (+1 for 2 points, 6E1 p.63) never reached the roll. It now reads `skill_roll_value`, the cost engine's computed roll that perception and Paramedics already use. Found on prod: the Cloned Soldier's Teamwork Familiarity rolled 12-. Tests `tests/test_teamwork_roll_from_the_sheet.py`. **Behaviour change:** fights with a Teamwork Familiarity or bought levels replay differently.

## 0.29.0 — 2026-10-31

**Coordinated attacks work, and gangs get the Multiple Attacker Bonus** (Peter: "build them both. thats where it gets interesting"). Tests `tests/loop/test_coordinated_attacks.py`.

- **A man who joins a Coordinated attack now makes the attack he joined with** (6E2 p.46). Joining was an Attack Action, which ends the Phase (6E2 p.20), so nobody who joined ever attacked: `coordination.pooled_stun` was always empty and the offer was a Teamwork roll for nothing. RULING: the Teamwork roll is a Skill Roll, and "making most ... Skill Rolls" is a Half Phase (6E2 p.20). `coordinate` is offered once a Segment and only as the first half of a Phase, so an attack is left to follow it. **Behaviour change:** recordings that coordinated replay differently.
- **6E2 p.51's Multiple Attacker Bonus**, an optional rule on a new required template switch `use_multiple_attacker_bonus`: against attackers who Coordinate, the defender is -1 DCV per attacker after the first, down to 1/2 DCV (rounded in his favour), applied at the one door every attack takes (`actions/recording._fold_session_cvs`, via `coordination.multiple_attacker_dcv_delta`). Defense Maneuver II spares him against attackers he can perceive, III and IV against all (6E1 p.76); I does not. RULING: the book's coordinated blows land together and this loop's do not, so the bonus counts the men who have joined so far this Segment. Not built: the defender who ignores some attackers to concentrate on one, and the MCV bonus for Coordinated Mental Powers.
- **Templates:** the bonus is off in the RAW and cinematic templates; the page calls it "particularly inappropriate" where heroes cut through crowds. Two new named templates turn it on (Peter's choice): `6e-superheroic-cinematic-gang` and `6e-heroic-cinematic-gang` (`CINEMATIC_SUPERHEROIC_GANG`, `CINEMATIC_HEROIC_GANG`), the cinematic templates plus the bonus.
- **The coordinate offer says what it buys**: the STUN pool and, where the campaign uses it, the DCV bonus. A model seat never chose the old wording (prod fight a7efcb02: 0 of 71 declarations).

## 0.28.1 — 2026-10-31

- **Cinematic templates** (Peter's choice of how a table turns the minor-NPC rules on, until GM-editable templates): `6e-superheroic-cinematic` and `6e-heroic-cinematic` (`CINEMATIC_SUPERHEROIC`, `CINEMATIC_HEROIC`) are the RAW templates with all three of 6E2 p.121-122's rules on. Nothing else changes.

## 0.28.0 — 2026-10-31

**Minor NPCs: 6E2 p.121-122's rules for making extras fall like extras** (Peter: "build the mook rules"). Optional rules, for minor NPCs only; important foes fight just as player characters do. Module `kirby_combat/mooks.py`; tests `tests/loop/test_mooks.py`.

- **Who:** `HeroCombatant.minor_hits` (and `synthetic_combatant(minor_hits=)`): None for everybody else; a number marks a minor NPC and is how many hits kill him (1 = a one-hit wonder). Set by whoever seats the fight; carried by snapshots.
- **Which rules:** three required `CombatTemplate` switches, off in both RAW templates (they are optional): `minor_dead_at_zero_body` (a minor foe at 0 BODY drops dead (6E2 p.122)), `minor_stunned_is_dead` (whenever a Normal or Killing Damage attack would Stun a minor NPC, he is dead instead (6E2 p.122)), `minor_hit_counting` (dead after `minor_hits` successful Attack Rolls, a roll made by N or more counting as N).
- **Breaking:** they replace `one_hit_wonder_enabled` / `one_hit_wonder_pct`, which nothing read and which described a STUN threshold the book does not have.
- **New event kind `MinorFoeKilled`** (`combatant_id`, `rule`, `cause_event_id`), written at the end of the Phase a rule fires (`loop/run.py`), folded onto `HeroCombatState.dead_by_minor_rule` (read by `is_down`) and read by `statuses._is_dead`, so the DEAD reaches the log as a status change that Phase.
- RULINGS: only Normal and Killing damage attacks count; under hit counting STUN and BODY still roll and fold (the book keeps the dice rolling to hide what he is doing (6E2 p.122)), so a mook can still be knocked out; the "especially good damage roll counts as 1 or 2 more" option is the GM's and is not applied.

Measured (local sweep, synthetic): three heroes against 20 one- and two-hit agents, 3 Turns, 1.1s; against 60 and 120, about 5s each.

## 0.27.1 — 2026-10-31

- **Fixed: cover nobody could take was offered.** The menu kept a covered spot off the menu only when another man stood within 0.5m of it (`enumeration._SAME_SPACE_M`), while 0.27.0's moves stop `placement.PERSONAL_SPACE_M` (1m) short of anybody. A spot 0.5-1m from a man was offered, the move stopped short of it, he was still worse off than the spot, and he was offered it again every half Phase: at the O.K. Corral (seed 59) 20 of 24 cover moves went nowhere and the fight ran to 279 events. The offer now uses the move's own distance; the corral is 139 events and no move-kind action goes nowhere. Test: `tests/loop/test_cover_is_not_offered_inside_a_man.py`.

## 0.27.0 — 2026-10-31

**Two men do not end a move on one spot** (Peter's ruling, 2026-10-31, from 6E2 p.56 and p.31). The book has no general rule against sharing a space, but never puts two bodies at one point: Hand-To-Hand Combat is between characters within Reach of each other, Reach being "1 meter around himself", so men in contact (grappling included) stand up to a metre apart; and a Teleport's safety system puts a man in the nearest space to the target point he fits into (6E2 p.31). Tests: `tests/loop/test_no_two_men_in_one_place.py`, `tests/loop/test_off_the_board.py`.

- A move toward a man (`move`, `half_move`) stops within the mover's Reach of him. It used his position as the destination and ended on him, as `move_strike` already did not.
- `placement.move_toward` never lands within `PERSONAL_SPACE_M` (1m, base Reach) of another combatant: a crowded landing is pulled back along the path to the space's edge, and the move is asked again to there. A man already inside someone's space stays put rather than moving closer.
- Fixed: `resolvers._stop_at_reach` and `enumeration._point_within_reach` returned the TARGET's point when the mover was already within reach, so the "move" walked him onto the man. They return the mover's own position.
- Coming back onto the board (`off_board.come_back`): he can see the board from off it (Peter), so when somebody stands where he crossed he comes back to the nearest spot inside the map that nobody does. **New event kind `ReturnedToTheBoard`** (`combatant_id`, `at`, `mode`), log-only, written when he arrives: the crossing point alone no longer says where he is.

Not built, noted: a BLIND Teleport (to a point he cannot perceive) onto an occupied point is 6E2 p.31's mishap, with damage (Peter: "unless it's a really unlucky blind teleport"); nothing in the engine teleports blind yet.

## 0.26.0 — 2026-10-30

**Behaviour changes** every fight with these powers sees. Measured against every attack in the local character library (2,585): 2,356 already agreed with Hero Designer's END column; now all do.

- **An attack built from a character costs the END its sheet says.** `AttackPower.end_per_use` carries the cost engine's `end_usage` (Hero Designer's END column) and `endurance.end_cost` reads it, as movement has since 0.24.0. The engine recomputed END from Active Points and knew Reduced Endurance only as "on", so **every ½ END power cost nothing** (186 attacks; 6E1 p.347: 1 END per 20 Active Points, the Advantage excluded). Charges that also Cost Endurance now pay it (2). An attack stated by hand (synthetic fighters, martial maneuvers) still prices from its stated Active Points. Tests: `tests/test_attack_end_from_the_build.py`.
- **A Multipower's Charges are one supply for every slot** (6E1 p.409: the Charges are shared by all the slots together; p.403: those slots "do not cost END"). `charges.charge_pool`, `AttackPower.charge_pool`; `spent_charges` counts by pool. The slots of a charged Multipower had no Charges at all and fired without limit while paying full END (42 slots).
- **Noncombat movement is x2**, doubled per Improved Noncombat level along 6E1 p.450's table (x125 at six levels, not x128): `hero_view.noncombat_multiple`. It was an uncited x4 (running, leaping, flight, swimming) / x1 (teleportation, tunneling) table, and Improved Noncombat was not read. 6E1 p.157, p.159, p.302. 165 of 167 adders in the local library agree; the other two, from an older Hero Designer, say x128. RULING: climbing (a Skill) has no noncombat rate.
- **Breaking:** the dead `MovementAction` family (`kirby_combat.actions.movement.{base,running,leaping,flight,swimming,teleportation,tunneling}`) is deleted: unused since the loop moved people through `placement.move_toward`, with a non-6E END rule. Every job it had has a live home (see `actions/movement/__init__.py`); its one live claim, `from_pos` on the movement row, is now tested through `move_toward`.

Flagged, not changed: nothing checks whether a destination is occupied by another combatant (a man closing on an enemy lands on his point; so does one coming back onto the board). It needs a rules call.

## 0.25.0 — 2026-10-30

**No default combat template, anywhere** (Peter's no-defaults rule). Which optional rules a fight plays by is the campaign's decision; a default was the engine making it silently. Found the hard way: an Encounter with no template ran under `DEFAULT_TEMPLATE` (Superheroic) whatever its fights were created with, so a heroic sweep charged no END (2026-10-29). Tests: `tests/test_no_default_template.py`. The event schema does not change (templates are not in it).

**Breaking:**
- `CombatTemplate` has no field defaults: every switch is stated by whoever builds one (`dataclasses.replace(RAW_SUPERHEROIC, ...)` for a variant). It is now **frozen**: one template is shared by every campaign and fight that names it, and a change made in place was a change to all of them. `allowed_hit_locations` is a tuple.
- `DEFAULT_TEMPLATE` is gone. So is `CombatTemplate.custom_rules`, an untyped dict nothing read: a house rule is a named field the engine reads, or it is not a rule.
- `Campaign.template` is required (it defaulted to a deep copy of `DEFAULT_TEMPLATE`).
- `Encounter` resolves its template from a Campaign, else its own `template`, else the one template its fights were created with. Fights under different templates, an Encounter template that contradicts a fight's, or nothing to read at all, **raise**. An Encounter with no fights needs no template to advance.
- `compute_knockback(body, dice, *, kb_resistance_m, template, impact_target=None)`: `knockback_multiplier` is read off the template (it was a second argument beside it, and every caller passed `template.knockback_multiplier`); `kb_resistance_m` and `template` are required.
- `effect_for(location, *, template)`, `uses_hit_locations(template, target)` and `endurance.tracks_endurance(template, combatant)` take a template, never None (None used to mean "no restriction", "no hit locations" and "count END").
- `critique` grades a shot under the situation's own fight's template, so a `PhaseSituation` it grades must carry its `session`; it was graded under `DEFAULT_TEMPLATE`.

Flagged, not changed: `one_hit_wonder_enabled` / `one_hit_wonder_pct` are read by nothing, so switching One-Hit Wonder on does nothing. They are required like every other field until the rule is built or the switch is dropped.

## 0.24.1 — 2026-10-30

- **Out of END, he pays in STUN** (6E2 p.133: a man out of END who still wants to act may spend STUN as END: 1d6 STUN Only damage, with no defense, for every 2 END or part of 2; END never goes below 0). `endurance.spend_end` spends what he has, then rolls the rest off the session's dice as STUN (`VitalsChanged` reason `stun_for_end`); he is Knocked Out when it takes him to 0, as any STUN loss does. It used to clamp at 0 and charge nothing more, so a man out of END attacked for free for the rest of the fight: found when kirby-api moved to 0.24.0, where most seeded random fights ran to the turn cap (Bullet emptied his END in Turn 10 and kept blasting every Phase). An Endurance Reserve still never pays in STUN (6E1 p.208). A session with no `dice_roller` that owes STUN raises. Seam tests: `tests/loop/test_stun_for_end.py`. No new event kind; the schema changes only its version.

## 0.24.0 — 2026-10-30

Movement and END. **Behaviour changes** for every consumer: superheroic fights now spend END on attacks, movement, Pushes and Constant powers; every move costs END; fliers and teleporters actually move; a man knocked off the map comes back instead of leaving. Requires **kirby-cost >= 0.6.3** (the build doc says which powers run off an Endurance Reserve). Two new event kinds, `ForcedOffTheBoard` and `EnduranceReserveChanged` (schema regenerated; Krackle needs folds for both). **Breaking:** `MovementCapability.end_per_10m` → `end_cost`; `placement.move_toward` requires `template=`; `recording._spend_attack_end` requires `power=`.

- **Knocked off the board, and coming back** (Peter's ruling, 2026-10-29). Knockback, a Throw or a shove past the map's edge used to put a man out of the fight for good (`Roster.has_left`), after a fall to the bounds' floor that nobody took (4 of 6 demo seeds). New module `off_board.py`; new event kind `ForcedOffTheBoard` (schema regenerated). Seam tests: `tests/loop/test_off_the_board.py`.
  - Beyond the edge the ground goes on at the height where he crossed it, so there is no phantom fall. A real one (off a roof at the edge) still lands him.
  - He comes back to the point where he crossed, at COMBAT speed (6E2 p.25-26). Getting up first takes half of his first Phase (6E2 p.116).
  - He uses the mode that gets him back in the fewest Phases, of running, leaping, flight and teleportation. A tie goes to the cheaper trip in END, then to that order. The trip back pays END like any move (6E1 p.158), from the pool the mode draws on; a mode an empty Endurance Reserve runs is not a way back. A man in the air flies or teleports.
  - `ForcedOffTheBoard` records the exit point, distance, mode, metres per Phase, Phases and the Turn/Segment he is due back. His Phases are spent moving him back, with no menu. Each one is worked out again, so a Stun delays him. A return using half his movement or less leaves him a Half Phase to act from the edge (6E2 p.26).
  - While he is off the board he is no target, ally or patient (`Roster.on_the_board`). He has not left (`Roster.is_off_board`), so his side is not beaten. A man with no way back has left, and walking off is still leaving.
- **Endurance Reserves** (6E1 p.207-208). 61 of 989 corpus characters own one (power packs, fuel tanks) and combat never read it: every power paid from the character. New event kind `EnduranceReserveChanged` (schema regenerated); `HeroCombatant.reserves()` / `models.EnduranceReserve`; `AttackPower.uses_end_reserve`, `MovementCapability.uses_end_reserve`; snapshots carry `reserves`. Seam tests: `tests/loop/test_endurance_reserves.py`.
  - A power bought to draw on a Reserve (HD's USE_END_RESERVE) is paid from it and never from him; every other spend is his. One door, `endurance.pay_end` (`spend_from` for Pushes, which are always paid, from the pushed power's pool). `_spend_attack_end` now requires `power=`; STR and EGO escapes pass None (his own END).
  - An empty battery runs nothing: a reserve power the Reserve cannot pay for is not offered (STUN cannot stand in for Endurance Reserve END (6E1 p.207)). RULING: a reserve-powered movement mode is offered only while the Reserve can pay for a full move. Lingering and Constant powers stop when their pool cannot pay.
  - It Recovers its REC at the Post-Segment 12 Recovery, up to its storage, even with its owner Knocked Out. Extra Time on the REC slows it to its Time Chart step (a 1 Day REC never Recovers in a fight). RULING: Limited Recovery never Recovers in a fight. Free-text custom Limitations are not read for timing.
  - RULING on the book letting him pick any Reserve (6E1 p.207): with two Reserves he draws on the fullest.
  - `StatBlockCombatant.reserves()` is empty: a stat block is not a build.
  - Needs kirby-cost with USE_END_RESERVE in the build doc (kirby-cost #2): a doc from an earlier kirby-cost says no power draws on a Reserve.

- **Superheroic counts END** (Peter's ruling, 2026-10-29). `RAW_SUPERHEROIC` (`6e-superheroic`, the template every fight used) shipped `manage_endurance=False` as "END optional", so nobody ever paid END for anything. 6E2 p.133: in Superheroic games many characters pay END just to keep their Powers up, so END matters a great deal. Both flags are now True, for player characters and NPCs. A table that hand-waves END says so with its own template. **Behaviour change** for every consumer: attacks, movement, Pushes and Constant powers now spend END in superheroic fights.
- **Moving costs END** (6E1 p.158). Nothing in the loop charged it: closing, repositioning, the Half Move, move-and-strike, Move By/Through and climbing all went through `placement.move_toward`, which took no END; only a Push's extra was ever paid. Seam tests: `tests/loop/test_movement_costs_end.py`.
  - A full move costs 1 END per 10 Active Points of the movement, free Running 12m included. A movement power's figure is the cost engine's own END column (`end_usage`: Reduced Endurance ½/0, Increased Endurance Cost and Charges already in it). Running and Leaping bought as characteristics price their metres at the template's rate (Running 1 point/m, Leaping 1 per 2m). The book's sheets agree: Running 14m and Leaping 8m are each 1 END (6E2 p.180).
  - A part move pays its share (half the power's END for a Half Move), rounded as 6E1 p.132 rounds END, at least 1. Metres past a full move are a Push and are paid by the Push.
  - Charged only where the campaign counts END (`manage_endurance`), as attacks are. `tracks_endurance` and the clamped, logged `spend_end` moved to `endurance.py` (lift and shift from `recording.py` / `resolvers.py`).
  - RULING: Climbing costs no END (a Skill; the book prints none).
  - **Breaking:** `MovementCapability.end_per_10m` is replaced by `end_cost` (a full move's END). The old table (2 per 10m for Teleportation, Leaping priced as Running) was not 6E and nothing read it. `move_toward` now requires `template=`.
  - **Fixed: fliers never flew.** `resolvers._move_capacity` read the mode as a characteristic (`characteristic_value("FLIGHT")`), 0 for Flight, Teleportation, Swimming and Tunneling, which are powers; every full or half move by them went 0m while the menu kept offering it. It now reads `movement_view`, the view the offer comes from.
  - **Fixed:** Running or Leaping never bought up is absent from the .hdc (kirby-cost seeds the base from the template), and pricing its END raised. Its rate now comes from the same template (`HDTTemplateProvider`).
  - **Fixed:** `move`, `move_to_cover` and `disengage` left their own `MovementResolved` (and now the END row) out of `ResolvedAction.events`, the defect `_reposition` had already fixed for itself. `run_phase`'s events, read off the log, were unaffected.

## 0.23.0 — 2026-10-28

- **Knockback, throws, climbing and Adjustment: the pieces #10 and #13 left unbuilt** (follow-up K2b). New action kind `roll_with_punch`. `AdjustmentApplied` gains `fade_interval_turns` and `AdjustmentFaded` gains `adjustment_id`, both defaulted, so rows written before them replay as before (schema regenerated). Seam tests: `tests/loop/test_knockback_throw_climb_extras.py`, `tests/loop/test_adjustment_extras.py`.
  - Knockback: a man knocked into a wall he shatters flies on through it. A wall that holds still takes the impact, and he takes half the metres of the whole knockback. Double Knockback doubles the BODY before the roll. Does Knockback lets an attack that does no BODY knock him back (not yet on a Mental Blast, which moves nobody). Underwater adds a die, and so does Clinging unless it was bought unable to resist knockback.
  - **Roll With The Punch** (`actions/reactive/roll_with_punch.py`): he takes half, the knockback roll loses a die, and it costs nothing when the blow misses.
  - Throws (`throw_effects.py`): the thrower acts first when their next Phases share a Segment; otherwise the priority lapses. Acrobatics at -3 keeps his feet, and the fall alone can Stun him.
  - Climbing (`climbing_state.py`): a difficult face is ½ DCV and an easy one -1 DCV. A Climbing roll sheds the penalties. From a difficult face his attacks lose 2 DCs, and knockback takes him off the wall. A long fall is read off the velocity, not capped.
  - A Furnishing's face is the Furnishing: knocked into a wagon, he meets its PD + BODY and the wagon takes the damage, not one plank. Through it, he passes its far side too. Each wall impact on the way is checked for Stun on its own (6E2 p.105).
  - **Fixed (pre-existing on main):** a Furnishing brought down by any attack stayed on the board, its edges still blocking movement and giving cover. `collapse._off_the_board` now removes the Furnishing and its faces.
  - Adjustment: two Drains, or two Aids, on one stat fade separately (6E1 p.139). Delayed Return Rate fades on its own clock (6E1 p.142). Healing heals a Drained characteristic and it stays healed (6E1 p.234), and it is offered when a Drain is his only loss.
  - Area Drain hits everyone in the Area with one roll (6E1 p.143). Area Mind Control gives one order and makes one Effect Roll, OMCV against DMCV 3 (6E1 p.154), and each victim meets a Mental Paralysis's Mental Defense as well (6E1 p.219). Not offered: an Explosion Drain, or a Constant, Damage Over Time, Surface or Any Area Drain or Mind Control.

- **The seat is told how much of the Phase is left** (`PhaseSituation.halves_left`, 6E2 p.20). Since the Half Phase economy the same Phase comes back after a Half Phase Action with the menu cut, and nothing told the seat why. A derived property over `action_time` (nothing stored, so nothing to drift): own Phase 2 then 1 (1 all along for a very impressed man, 6E2 p.139); a Held Action question 1 when he Holds only the second half (6E2 p.22), else 2; an Abort question None (it costs his NEXT Phase, 6E2 p.24); no fight behind the situation raises. The Brief says it: "This is the second half of your Phase: you have taken a Half Phase Action (half move) ..." and, for a held half, "What you Hold is only a Half Phase". Seam test: `tests/loop/test_the_page_says_which_half.py`.
- **A Phase in halves: the Half Phase action economy** (follow-up K2a; 6E2 p.20-26). New module `action_time.py`; new event kinds `PhaseTimeUsed` and `ConcentrationBegan`; `EntangleApplied` gains `transparency` and `both_take_damage` (schema regenerated). New action kinds `half_move`, `snap_out_of_rage`, `attack_entangle`. Seam tests: `tests/loop/test_half_phase_economy.py`.
  - The loop gave one action a Phase. Every kind is now priced in `action_time.KIND_TIMES` (No Time, Zero, Half, Attack Action, Full, Hold, Break-out), each with its page. `time_of` raises on a kind nobody priced, and a test holds the table to the resolver registry. After an Action that leaves the Phase his, `run_phase` writes `PhaseTimeUsed` and does not spend the slot. The next `run_phase` hands him the same Phase, and `rest_of_phase` cuts the menu to what fits: after one Half Phase Action, no Full Phase Action. One declaration per `run_phase` call, as before.
  - Unified: the four hand-written Zero Phase exits (Instant Change, reallocation, Damage Shield, Presence Attack) and the very-impressed limit (6E2 p.139: one Half Phase instead of two) are the same fold. `phase_already_begun` reads `PhaseTimeUsed` too, so Breakout and rage rolls are not owed twice. `in_the_phase.HALF_PHASE_EXCLUDED` / `limit_to_half_phase` are gone; `action_time.FULL_PHASE_KINDS` replaces the table.
  - Half Phase now: `half_move` (new: one per Full Move offered, half the distance, 6E2 p.26), `stand_up` (6E2 p.25), `pick_up_weapon`, `pickup` (ruling), `move_to_cover`, `hide` and the interaction skills (6E2 p.20 "most ... Skill Rolls"), `escape_teleport` (ruling).
  - A Hold after a Half Phase Action holds a Half Phase (6E2 p.22). Released out of turn, its menu is only what fits in a half.
  - Break-outs are priced by 6E2 p.126. An Entangle broken by twice its BODY takes no time; by its BODY, a Half Phase is left; short of it, the Phase ends. A Grab broken by twice the Grabber's BODY takes no time; otherwise the Phase ends. `EntangleResult.action_regained` and the Grab escape's payload `outcome` record it.
  - **Correction to the brief:** Casual STR is a **Zero** Phase Action (6E2 p.25 "Use STR or a power Casually: 0 Phase"), not a Half Phase one. It is once a Segment (6E1 p.134). 6E2 p.66 makes it a Half Phase only when Contortionist or movement bonuses are added, which nothing here adds.
- **Concentration** (6E1 p.374-375). `power_modifiers.concentration_of` reads HALF/ZERO, OBLIVIOUS and CONTINUOUSCONCENTRATION onto `AttackPower.concentration`. Using such a power writes `ConcentrationBegan`. While he concentrates (it lasts to the first Segment after this one that holds a Phase of his, and is broken sooner if he takes STUN or BODY damage), `concentration.concentrating` folds ½ or 0 DCV into `cv_modifiers`, and `reactions.may_abort` refuses him ("nor may he Dodge"). No Concentration power is offered in a Phase whose first half moved him (may move no more than 2m a Phase (6E1 p.374)). Rulings: damage always breaks it (the EGO Roll is GM discretion, not taken). Throughout on an Instant power is the one-Phase kind. Throughout on a Constant power is not built, so it is not offered.
- **Entangle loose ends** (6E1 p.217-221).
  - `EntangleApplied` records Takes No Damage From Attacks (`entangle.Transparency`: none / limited / all / str_only, read off TAKESNODAMAGE) and Both Take Damage. The +1 STR-only level removes `escape_attack` (and a paralysis's Mental Blast escape). `Entangle.apply` / `apply_mental_paralysis` now require them.
  - Escaping costs END: 1 per 10 STR used, half Casually (6E1 p.43, p.134), for Entangles and Grabs; EGO escapes 1 per 10 EGO (6E1 p.219). Not built: p.43's "once per Phase" for STR END.
  - `attack_entangle`: a friend targets the Entangle, not the man (6E1 p.218): -3 OCV against DCV 0, BODY against its PD/ED. A Mental Paralysis is hit by a Mental Blast against DMCV 3, BODY counted as Normal against its MD (p.219). **Correction to the brief:** the book gives a physical Entangle DCV 0 at -3 OCV, not DCV 3. Not offered against transparent or Both Take Damage Entangles (the overflow onto the man inside is not built) or STR-only ones (p.221). Ruling: offered for allies only.
  - A Mental Paralysis's MD adds to its victim's against every mental attack (p.219: it also guards the man held in it against mental attack).
- **Rage loose ends** (6E1 p.424). Ruling: an Enraged man "mindlessly attacks", so he is not offered `hold`. He is not offered Concentration powers (p.424). `snap_out_of_rage` is a Half Phase Action for an ally: the raging man rolls to recover (`RecoveryOccasion.SNAPPED_OUT`), and that counts as his attempt for the Turn's free Post-Segment 12 roll.
- **Prone** was already applied outside cover (`cv_modifiers._ground_cv_modifiers`, 6E2 p.129: ½ DCV against a standing attacker, -2 OCV). A seam test now proves it reaches the attack roll.

- **A target may Abort against Autofire, Flash and Entangle** (6E2 p.24). Since #22 a burst and a spray roll at the attack door, and a one-target Flash or Entangle rolls to hit (6E1 p.228, p.217) through the same CV fold a Dodge is read at, so `autofire`, `autofire_spray`, `flash` and `entangle` join `REACTABLE_KINDS`. **Every man an attack is announced against is asked** (`defenders_of`): a spray carries no single `target_id`, and a Sweep or Multiple Attack asked only its first man. `react_to_attack` now returns `(session, [(defender, reaction), ...])`. Seam test: `tests/loop/test_abort_against_autofire_flash_entangle.py`.
- **The facts a player's Held Action order needs** (Peter, 2026-10-27: an order names its action by power or maneuver plus a target rule). `threat.last_attacker_of(session, target_id)`: the last combatant whose attack roll was made against him, attributed as `harm_witnessed` attributes harm; and `threat.last_attacker_perceived(session, target_id, observer_id=, roller=)`, the same IF the observer perceives him now at the menu's own gate (`concealment.perceives` plus the Mind Scan locks), else None, never an earlier attacker he did see (perception governs combat). `loop.reactions.nameable_powers(combatant)`: the sheet's names an order may name, a superset of every `LegalAction.power_name` the menu carries; the standard maneuver names and the Interaction Skill table are lifted to `enumeration` constants (same values, same sites) so both read one list. Tests: `tests/loop/test_who_attacked_him.py`, `tests/loop/test_nameable_powers.py` (Ravel, Bokor, PowerLad at melee and range).
- **The Abort question says what is coming** (`OutOfTurn.attack`, a new `IncomingAttack`). A seat answering "he is attacking you, do you Abort?" from a player's standing order ("Dodge any Killing attack", "Block his punches") has to test two rules about the attack: is it hand-to-hand (6E2 p.59, the test that puts Block on the menu) and does it do Killing Damage (6E1 p.98). `IncomingAttack` carries `attacker_id`, `action_id`, `kind`, `power_name`, `summary`, `hand_to_hand` (the same `_is_hth` `reaction_menu` uses, so it can never disagree with the menu) and `killing` (the damage family of the offer's power or maneuver; an offer with neither, such as Trip, Disarm, Push or a thrown object, is not killing). `OutOfTurn.attack` is required, with no default, and is None exactly when `incoming` is (the Held Action question). No new event kind, no change to the menu or to any outcome. Seam test: `tests/loop/test_the_incoming_attack_is_described.py`.
- **The Abort offers name the attacker** ("Don't Abort: take Dravik's attack...", "Abort to Block: roll OCV+0 against Dravik's OCV"). They printed his combatant id, which in a kirby-api fight is a uuid, beside a Brief that names him. A player now reads these offers as his question. Same seam test file.
- **Offered means resolvable, and Autofire is built** (follow-up K1). No new event kinds; two new action kinds, `autofire` and `autofire_spray`. Seam tests: `tests/loop/test_offered_means_resolves.py`, `tests/loop/test_autofire_bursts.py`.
  - `force_wall` was offered with no power on the offer and with nowhere to put it, so every one raised (99 of 99 in a 20-fight sweep). It is now offered with its power, and only when the caster and an enemy are both on the map (`placing.has_a_place_near_an_enemy`, the resolver's own question). `darkness_zone` and `image_decoy` place the same way and now ask the same.
  - `rapid_fire` / `attack_construct` held at a wall that came down before the Held Action went off (6E2 p.22) raised. Ruling: the shots go into the rubble and nothing is damaged (`constructs.already_destroyed`). An id the fight never hit still raises.
  - A one-target Flash and Entangle now make their Attack Roll (6E1 p.228, p.217) through `adjust.attack_roll`, folded by `_fold_session_cvs` like every other roll. A miss records `hit: false` and rolls no effect dice. Flash counts Normal Damage BODY instead of summing pips (a 6d6 Flash averaged about 21 Segments; the book's count gives about 7). The Area versions from #21 already rolled and counted this way.
  - **Autofire** (6E1 p.329; 6E2 p.44-45). It was never read: 62 corpus attack views carry it. `power_modifiers.autofire_of` reads the shots (TWO/THREE/FIVE, and FIVE's DOUBLE adder at x2 per level). `autofire` fires the whole burst at one man: one Attack Roll, one hit plus one per 2 points of margin, at most the shots fired. Each hit goes through the attack door on its own, against defenses and for the Stunned check (6E2 p.44). END and Charges are paid for every shot fired (6E1 p.329; `charges.spent_charges` reads `shots_fired`). Knockback is rolled once, from the largest hit's BODY plus 1 per other hit (6E1 p.329, which agrees with 6E2 p.116), and that hit is applied last. `autofire_spray` puts one shot on each man along a line. Each man gets his own roll at the whole line's -1 OCV per 2m. The burst needs a shot per 2m of line and at least one per man. A miss does not stop the rest.
  - Autofire Areas (10 corpus views) are no longer refused. At one target point the roll decides how many landings happen. Each landing is an Area use with its own damage roll; a total miss scatters once (6E2 p.45). `area_attack.area_use` takes the burst's roll through `AttackInput.fixed_to_hit`.
  - Corrected: `actions/autofire.resolve_autofire_multi_target` charged each man only the line up to him. The page charges the whole line on every roll.
  - Autofire powers are no longer offered as Rapid Fire, Multiple Attack or Sweep (6E2 p.77: not without Rapid Autofire, which is not modelled). One shot of an Autofire power is still the plain `attack` (6E1 p.329: "even just one shot").
  - Rulings: the menu offers the full burst (the power's shots, cut to the Charges left) and the single shot, not each count in between. A spray line runs nearest-first from the shooter. A part of a 2m area at the end of the line takes a shot.
  - Still not offered: an Autofire Area sprayed over several points, hand-to-hand Autofire (6E2 p.59's one Block roll against several hits), Autofire at objects, and Autofire Constant or Damage Over Time (6E2 p.44). Shaped powers at constructs stay unoffered: the construct door makes no Attack Roll (6E2 p.172's DCV 3 is the documented divergence).
  - Open for the owner of `loop/reactions.py`: `autofire`, `autofire_spray`, `flash` and `entangle` all reach a DCV-folded roll now, but they are not in `REACTABLE_KINDS`, so a target is not asked whether he Aborts to a Dodge against them.

- **Standing areas: Constant and Damage Over Time Areas, auras and Damage Shields** (follow-up I to Batch C). New module `standing_areas.py`; new event kinds `StandingAreaEstablished` / `StandingAreaEnded` (schema regenerated). New action kind `raise_damage_shield` (Zero Phase).
  - A Constant Area stays where it landed (6E1 p.129): the owner pays END at his Phase start and everyone in it takes the dose; whoever walks into it takes it in that Segment, once per the owner's Phase; it ends on no END, lost Line Of Sight to its point, the owner Stunned/KO'd (6E1 p.347), the slot switched off, or a Recovery (6E2 p.131). Selective zones roll for a newcomer and Nonselective ones roll every Phase (6E1 p.326). A No Range zone moves with its owner and catches what it sweeps (6E1 p.326).
  - A Damage Over Time Area does nothing on the use, then doses everyone in it on its own clock, and entrants on entry (6E1 p.331-332).
  - Damage Shields (Constant personal Surface, 6E1 p.323-324) hurt whoever lands a HTH blow or a Grab on the wearer and whoever he hits or Grabs, and a man he holds on each of his Phases. Persistent shields and Persistent No Range auras are up from the first Segment (6E1 p.130) and never offered as attacks. A ranged Surface is rolled at the target's own DCV, maintained as a Constant attack, and burns anyone who touches him.
  - No Range is read at last (`NORANGE`, 6E1 p.131): such powers are HTH range, and a No Range Area is offered against any enemy inside it.
  - Killing Explosions lose a die per 6m (6E1 p.325, first method). Environment-only Side Effects happen and hurt nobody (6E1 p.396). Area Flash and Area Entangle hit everyone in the area from one roll (`actions/area_effects.py`; 6E1 p.220, p.228, p.326).
  - Multiple Attack, Rapid Fire and Sweep may use shaped powers (6E2 p.76); Spread may not (6E1 p.321). The shape filter now reads build powers too, so Area/Constant/DoT Drains, Transforms and Mind Control are no longer offered as one-target powers.
  - Corrected: a second use of a Constant power is a second maintained effect (6E1 p.129), not a replacement. Recovery: none while holding breath (6E2 p.132), and STUN lost to a running Damage Over Time is held back (6E1 p.333). Status hazard zones apply Prone; any other status is recorded as changing nothing.
  - Still not offered: Uncontrolled (6E1 p.354), Autofire Areas, Any Area, Mobile, Hole In The Middle, Constant plus DoT, DoT Surfaces, Mental Surfaces and mental Areas, recipient-only Side Effects, Constant/DoT Flash or Entangle, shaped Drain/Aid/Transform, shaped powers at constructs.
- **Reallocating a Multipower is a Zero Phase Action, once a Phase** (6E1 p.410). Until now it spent the whole Phase, so a man who switched slots never fired the slot he switched to. In kirby-api's benchmark fight a first-offer seat had Bullet reallocate every Phase from Turn 4 until the cap, and the fight never ended. The Phase now stays his (as after a No-Time Presence Attack or an Instant Change), and the reallocate offer leaves the menu for the rest of it (`framework.reallocated_this_phase`). No new event kind. Seam test: `tests/loop/test_reallocate_is_zero_phase.py`.
- **Weapons are tracked, and a Disarm takes one.** An Accessible Focus (OAF/IAF, 6E1 p.379) is a thing in a hand (`kirby_combat.weapons`): Bokor's Mojo Hand, Mindwright's OAF Multipower pistol. A Disarm is offered per weapon in the target's hand, rolls 6E2 p.62's STR contest (the attacker wins ties), and knocks the weapon 1d6+1m along the line of the blow. Takeaway wrenches it into the attacker's hand (6E2 p.69; 6E1 p.379, "more BODY" to win). Anyone within reach or a Half Move can pick it up (`pick_up_weapon`, 6E2 p.25 and p.62). A weapon out of its owner's hand is off his sheet for every reader, through the fold a Dispel uses, which now also reaches a slot inside a framework. Ruling: in somebody else's hand it is no use to him (6E1 p.382; HD records no Personal/Universal choice). **New event kind: `WeaponMoved`** (where it ended up, absolute); `schema/events.json` regenerated. A Disarm against a man holding nothing is no longer offered.
- **The martial maneuvers PR #5 stopped offering are built** (`actions/martial_resolution.py`, `martial_fmove.py`, `martial_offers.py`):
  - FMove (Flying Tackle, Passing Strike/Throw/Disarm, Charge, Flying Grab, Sacrifice Lunge): the Move By / Move Through charge (6E2 p.72) around the maneuver's own blow, +1 DC per full 10m of velocity (6E2 p.101). Rulings: the maneuver's CVs replace Move By's, there is no recoil, and a Grab or "You Fall" stops where it hit.
  - Must Follow Block (Counterstrike): offered only in his next Phase after a successful Block of that attacker (6E2 p.59-60, `reactive.blocking.block_follow_ups`).
  - Must Follow Grab: Crush is the later-Phase Squeeze and Grappling Throw is a Throw of the man he holds (6E2 p.64). Ruling: a Grappling Throw ends the hold.
  - Takeaway and Disarming Throw; Shove (6E2 p.81, 1m per 5 STR, damage only from a wall); Martial Flash against its INPUT Sense Group (6E1 p.228); a Grab that also does damage, as the same-Segment Squeeze (6E2 p.64); a free-text "+10 STR" that matches the costed DCs.
  - Martial Escape adds its STR to a full Grab break-out (6E2 p.94). Grappling Block takes hold and Defensive Throw throws when the Block succeeds.
  - Choke Hold's NND is stopped by Life Support (Self-Contained Breathing) (6E2 p.86).
  - A maneuver's Attack Roll now takes the Grab's CV (6E2 p.64-66), as the plain attack does.
  - Still refused, so not offered: Bind (no 6E core mechanic), Joint Break's Disable (optional Hit Location rules, 6E2 p.111-113), a Strike with damage type NONE (HD: no damage), and hand-written STR or dice figures HD never costed. Reversal's grab-after-escape is not read.
- **A held man may always struggle.** The perception gate dropped a Grab's escape whenever the grabber was Invisible, so a man held by Ravel was offered no way out. Escape kinds no longer pass that gate.
- `MartialManeuverView` gains `hd_defense` and `sense_input` (HD's DEFENSE and INPUT). Seam tests: `tests/loop/test_maneuvers_complete.py`.

## 0.22.1 — 2026-10-27

**Four findings from kirby-app's 0.22.0 demo recording (Dravik vs HARLOW), two of them defects.**
Each one is pinned by a seam test through `run_phase`.

- **BODY that gets through costs STUN** (6E2 p.105: each point of BODY that gets through his
  defenses costs him a point of STUN as well). Nothing applied this floor. A killing attack against a man
  with no resistant defense took his BODY and left his STUN alone: in the demo, HARLOW (ED 35,
  rED 0) went to -1 BODY having lost 1 STUN. `resolution.damage.stun_for_body_taken` is now
  applied last at every door that subtracts defenses: the attack pipeline (`actions/base.py`),
  lingering doses, impact/fall damage, and collapse. The payload's `stun_dealt` and
  `VitalsChanged` always agreed with each other; both were below the rule.
  `test_dr_50_normal_does_not_apply_to_killing` had asserted the defect (STUN 0 with 4 BODY
  through) and is corrected.
- **A repeated Presence Attack rolls a die less each time** (6E2 p.140: one die less on the
  second, two less on the third, and so on), counted per target from the fight's log
  (`pre_attacks.landing.repeats_against`), so a group roll is judged on each target's own dice.
  A shout down to 0d6 is no longer offered (`without_spent_shouts`), since it can affect nobody.
  HARLOW rolled 4d6 in all eight Phases; the repeats now fall 4, 3, 2, 1 and then the offer is
  gone. His eight "no effect" results were correct (every total was under Dravik's PRE 20; 6E2
  p.139). The one-free-Presence-Attack-a-Phase ruling already stopped a chooser from spending a
  Phase on shouts alone; that is now pinned too.
- **Not defects, now pinned:** HARLOW's "Abort to Dodge" right after his own action was a Dodge
  taken in his own Phase, after a No-Time Presence Attack (6E2 p.20, p.25, p.56). The engine
  records every Dodge through the Abort door, so the row is `AbortDeclared`, but the Phase it
  gives up is that Phase (T1 S12). So acting again at T2 S3 was right, and the +3 DCV ran until
  then. The Abort question out of turn is still asked only of a man with an attack coming at
  him. The demo's run of Holds is the recorder's first-offer chooser, not the engine.

## 0.22.0 — 2026-10-27

**The lift-and-shift the harness refactor skipped.** kirby-api's `70ad60f`
(2026-09-17) deleted the 12,970-line combat driver, saying each rule "has a home elsewhere", and
never checked them one by one. This release ports what was lost into the live path. Each item has a
seam test through `run_phase` / `resolve_chosen`, and each is checked against the book: where
the driver was wrong it is corrected (noted per item), not copied.

- Martial-arts maneuvers resolve (#5).
- Mental Illusions, Mental Paralysis, the physical Entangle loop, and Rapid Fire at constructs (#6).
- Presence Attacks land, take No Time, and impress; Enraged/Berserk (#7).
- Defender Abort, Block, Held Actions, Hide breaking, and Image decoys (#8).
- The Brief carries the combatant detail again (#9).
- Knockback, falls, footing, throws, climbing, and standing up (#10).
- Area Of Effect, Constant, Damage Over Time, hazard zones, Move By/Through, Side Effects, and Increased END (#12).
- Aid, Drain, Healing, Dispel, Lockout, the Force Wall event, and half dice (#13).
- Flash recovery and the Flash menu gate, DR/DN by class, the alternate identity, and the out-of-turn Brief (#14).
- kirby-world >=0.1.1, where long falls take the velocity at impact (#11).

New event kinds:
- `PresenceYielded`, `RageRolled`, `RageTargeted`;
- `LingeringAttackApplied`, `LingeringAttackEnded`;
- `BarrierRaised`, `PowerDispelled`, `PowerRestarted`;
- `IdentityChanged`.

New action kinds: 67 in all. The details per PR follow.


**Flash, Damage Reduction class, and the Hero ID flip (the lift-and-shift port, batch H).**
- **A Flash ends.** Nothing called `Flash.recover`, so a Flashed man was blind
  for the rest of the fight. 6E1 p.228 counts a Flash in Segments, starting in
  the Segment it lands, so `Encounter.advance_segment` now winds
  `Flash.tick_all` on both branches beside the Presence clock: a 3-Segment
  Flash in Segment 12 blinds through 12, 1 and 2 and is gone in 3. The
  module docstring's "1 segment recovers per phase" was wrong and is corrected.
- **A second Flash on a Flashed Sense Group has no further effect** (6E1
  p.228). `Flash.is_flashed` overwrote with the second count and
  `effects.flash_state` added it (citing a "6E2 §Flash" that says no such
  thing); both now keep the first until it wears off.
- **The Flash narrows the menu.** `run_phase` now passes
  `observer_flashed_groups` to `enumerate_actions`, so a Sight-Flashed man is
  offered only adjacent HtH against an opponent he cannot perceive (6E2 p.9,
  p.127).
- **Damage Reduction and Damage Negation stop only their class.** Both read
  `power.input_value` (the api column) where a loaded power carries `input`,
  so every one applied to every attack: Ravel's Physical and Energy DR halved
  Mental Blasts. DR's class is the INPUT, or Mental on HD's `LVLnnMENTAL`
  options; an unknown class raises. Damage Negation is one `DefenseItem` per
  PHYSICAL / ENERGY / MENTAL Adder with its own DCs (it took DCs from OPTIONID
  digits DN does not have), Resistant unless it carries NONRESISTANT (6E1
  p.185). NAKEDMODIFIER's "for X PD/ED" read the same wrong field. The Brief
  says "vs Physical attacks" rather than "vs any class".
- **Only In Alternate Identity respects the identity** (6E1 p.388). New
  `kirby_combat/identity.py`: `build_in_play(combatant)` is the build as it
  stands in his identity, and every reader of purchases goes through it ---
  attacks, defenses, the power-derived defenses and reach in `combat_stats`,
  movement, senses, maneuvers, frameworks, skills/CSLs, mentalist status,
  the menu's power offers (Flash, Darkness, Images, Force Wall, Aid, Drain,
  Healing, Dispel ...), Invisibility and Danger Sense in perception,
  coordination's skills, and Dispel's targets. A civilian Ravel has no String
  Storm, no Force Field, no DR and no Flight.
- **Changing identity is an action.** New kinds `change_identity` (Full
  Phase, 6E1 p.389; excluded from a Half Phase) and `change_identity_instant`
  (Zero Phase, Instant Change, 6E1 p.272/p.281/p.307: the Phase goes on, once
  per Phase). Offered both ways to a character with an OIHID purchase.
  **New event kind `IdentityChanged`** (`combatant_id`, `in_hero_id` absolute,
  `zero_phase`), folded by `apply_event` onto `state.in_hero_id`;
  `schema/events.json` regenerated.
- **A snapshot records both identities.** `CombatantSnapshot` gains
  `in_hero_id` and `other_identity` (`IdentityRecord`: the other identity's
  views, its characteristics and whether the change is instant); `to_dict`
  writes `other_identity` (null for one identity), so a combatant rebuilt from
  a snapshot changes costume the way the live one did. A recording made
  before this has one identity and is not offered the change.
- **Out-of-turn pages say so.** The Brief a chooser reads for an Abort names
  the incoming attack (attacker, power, kind, OCV/OMCV, whether he can
  perceive the attacker) and what the Abort costs (his next Phase, or his
  Held Action, 6E2 p.23-24); for a Held Action it says whose Phase is starting
  and what he is holding for (6E2 p.22).

**Adjustment powers and loose ends (the lift-and-shift port, batch E).**
- **Aid, Drain and Healing change the stat they are bought against.** Every
  Adjustment was recorded as `stat="STUN"` and divided by 5; Aid and Healing
  were offered with no target and applied to the user; Drain rolled no Attack
  Roll; Healing healed nobody. Now (6E1 p.137-143, p.169, p.197, p.234):
  - `AdjustmentApplied.delta` is **Character Points** and the row carries the
    target's `cost_per_point` (new field, read off his build's LVLCOST/LVLVAL);
    whole increments only (p.140); half effect on CON, DCV, DMCV, PD, ED, REC,
    END, BODY, STUN (p.143); Aid stops at its maximum effect (p.169); Drain on
    an Attack Roll, less Power Defense (p.197); a power's dice by its Active
    Points per die (p.139). Rows written before have `cost_per_point=0` and
    change nothing, as they never did.
  - `apply_event` projects the fold onto `state.drains` / `state.aids` / new
    `state.adjusted_dice`, so **every** reader of the stat sees it: CV, the
    Stunning check, SPD, STR damage, PD/ED, a power's dice. The CV-path overlay
    is removed (it would double count). The fade now runs in Character Points:
    -3 DCV comes back a point a Turn, not all at once.
  - STUN/BODY/END: the current value moves with the maximum (p.138); returning
    Drain points come back to both, a fading Aid cuts back to the new maximum.
  - Healing restores BODY/STUN/END up to full, half effect, never fades, and a
    repeat heals only the margin over earlier rolls (p.234); Simplified Healing
    (p.236); Healing BODY stops Bleeding.
  - Offers name their target: the actor and each ally within reach (No Range),
    enemies within Drain's 10m x Base Points. **Not offered:** inputs naming a
    special-effect group, a ratio split without Expanded Effect, Healing of a
    Drained characteristic, Healing on someone who has lost nothing.
- **Dispel** turns the named power off (6E1 p.195): Attack Roll, dice less
  Power Defense must exceed its Active Points (doubled per Difficult To Dispel,
  p.335; the driver dispelled on a tie). New events **`PowerDispelled`** /
  **`PowerRestarted`**; the off set is folded into the target's build, and
  `run_phase` restarts it as a Zero Phase Action at his next Phase he can act
  in (6E2 p.20). Group inputs, characteristics and snapshot-rebuilt targets are
  not offered.
- **Lockout** (6E1 p.388): `run_phase` passes `blocked_lockout_ids`; a framework
  slot bought with Lockout shuts its siblings out while a continuing effect it
  established holds, or in the Segment it fired. `AttackPower.lockout` (new).
- **Force Wall** is a new **`BarrierRaised`** event folded onto the scene; it
  was appended to `scene.walls` in place, so replays and rewinds had no wall.
- **Half dice** (6E2 p.100): a ½d6 is the face halved and rounded UP (was
  down) and does 1 BODY on 4-6 (was 5-6); a killing ½d6 adds 1-3 BODY. Every
  attack site rolled one die too few for a half-die attack (the half die was
  never rolled, so the last whole die was read as it); `_with_half_die` fixes
  all of them.

**Attack shapes resolve: Area Of Effect, Constant, Damage Over Time, Move
By / Move Through, hazard zones, Side Effects, Increased END.** Ported from
the deleted api driver (kirby-api 70ad60f) into the live path and corrected
against the book. New modules: `power_modifiers.py` (reads the modifiers off
the build into `AttackPower.area` / `.constant` / `.damage_over_time` /
`.side_effects` / `.increased_end`), `actions/area_attack.py`,
`lingering.py`, `zone_effects.py`, `actions/velocity_maneuvers.py`,
`attack_shapes.py` (the offer filter). New event kinds:
`LingeringAttackApplied`, `LingeringAttackEnded`.
- **Area Of Effect** (6E1 p.321-326, 6E2 p.42): one Attack Roll against the
  target point (DCV 3, or 0 within 2m / No Range), Range Modifier to the
  point, one damage roll for every character AND destructible construct in
  the Radius / Cone / Line, friend or foe, the attacker too when it is
  centred on him (unless Personal Immunity). A miss scatters 2m per point
  (max half the distance, d6 direction). Explosion drops the largest die per
  2m past the first 2m; Selective / Nonselective roll again per target;
  Accurate hits one. One use = one Charge, one END. The driver hit every
  living enemy on the map, each with his own roll, at Multiple Attack's -2
  OCV steps --- corrected.
- **Constant** (6E1 p.129-130, p.347): a hit is maintained; at the start of
  each of the attacker's Phases he pays the END and the target takes the
  damage again, no Attack Roll and no Action, until he cannot pay, is
  Stunned/KO'd, loses LOS, switches the slot off, or uses it again.
- **Damage Over Time** (6E1 p.330-333): the hit does no damage; doses fall
  due on their own clock at the top of each Segment, through the full damage
  pipeline (AVAD/NND included); Lock Out takes the offer away while it runs;
  "defenses only apply once" spends one defense pool across the doses
  (p.332's acid example). The driver's CON "shake-off" (it cited 6E1 p.102)
  is in no book and is not ported.
- **Hazard zones** (`resolve_construct_effect` finally has a caller): fire
  every Segment as an automatic-hit attack; drowning per 6E2 p.132-133 (1
  END a Phase at SPD 2+, then 1d6 STUN as END, then -1 BODY a Phase), not
  the old flat 1 BODY a Segment.
- **Move By / Move Through** (6E2 p.72-74): the charge runs (refused if it
  cannot end in contact), the Attack Roll is made at the maneuver's OCV, the
  DCV holds until his next Phase, the target takes the damage and Knockback,
  and the attacker takes 1/3 (By) or 1/2, full with no Knockback (Through), of
  the ROLLED damage against his own defenses. Move By finishes its Full Move
  past the target. Halved STR keeps its half die (`strike_dice`). The offer
  gate for Move By is now a Full Move (6E2 p.72).
- **Side Effects** (6E1 p.395-397): on a failed Activation Roll, or every use
  if "always occurs"; sized by the table, applied as Normal Damage at 5 AP a
  die with no defenses (labelled ruling, from p.397's example (the wizard)).
- **Increased Endurance Cost** (6E1 p.376): END x the bought multiple; the
  driver charged x2 whatever the build said.
- **Not offered any more** (cannot be built faithfully): Surface / Any Area /
  Mobile / Autofire / Hole In The Middle Areas; Constant or Damage Over Time
  Areas (standing zones); Explosion on a non-Normal attack; Constant + DoT
  together; environment-only, recipient-only, after-use, specific-act and
  predefined-damage Side Effects; circumstantial Increased END; a shaped power
  on any kind other than attack / strike / push / move_strike /
  reposition_strike (so not as Rapid Fire, Sweep, Spread, Multiple Attack,
  Haymaker or `attack_construct`, and not as Flash, Entangle or the mental
  kinds).

**Bodies move: Knockback, falls, footing, Throws, climbing and getting up.**
Ported from the deleted api driver into the live path (batch B of the
2026-09-17 lift-and-shift sweep) and checked against the book. A new action
kind, `stand_up`; no new event kinds (moves are `MovementResolved` with
`move_type` "knockback"/"fall"/"thrown", impact damage is `VitalsChanged` with
`reason` "knockback"/"falling", who went down is the attack row's
`statuses.FELL`). New fields: `AttackPower.no_knockback` (HD's NOKB, 6E1
p.147), `AttackInput.damage_taken_factor`, `AttackResult.knockback_owed`,
`KnockbackResult.knocked_down`, `WallCollision.pd`/`.body`;
`enumerate_actions(prone=)`.
- **Knockback is applied** (`kirby_combat.impact`, called from
  `recording.resolve_attack_in_session`): the 2d6 roll is made at the door
  (+1d6 Killing, +1d6 martial maneuver, -1d6 target in the air, -1d6 zero
  gravity, 6E2 p.117); he travels away from the attacker; into a wall he
  stops and takes 1d6 per 2m capped at its PD + BODY; off an edge he falls
  and takes falling damage instead of the ground impact (RULING); in the air
  he takes nothing (p.118); otherwise 1d6 per 4m, which Breakfall at -1 per
  4m avoids (p.119); a 0 result Knocks him Down (p.116). He ends Prone. KO
  blow's Knockback does 2x STUN (p.108).
- **Knockback used BODY dealt and an empty pool** (`actions/base.py`): it
  now uses BODY rolled (6E2 p.116) and nothing when no pool was rolled,
  instead of BODY x 2m on every hit.
- **`compute_impact_damage_dice` had 6E2 p.118 inverted** (a small
  Knockback passed through a wall, a large one stopped). Corrected; the
  book's Wardrake example is the test.
- **Falls** (`impact.fall`): 1d6 per full 2m (6E2 p.142) with Breakfall
  halving, or nothing when made by half (6E1 p.68).
- **Footing**: a man hit on a precarious surface rolls DEX or Acrobatics or
  falls (GM RULING, ported); a narrow surface is -2 DCV (6E2 p.39).
- **Prone bites and clears**: 1/2 DCV against anybody standing, -2 OCV
  attacking from the ground (6E2 p.51, p.129); `stand_up` (Half Phase, takes
  the Phase here -- no Half Phase economy) and a Breakfall Zero Phase
  stand-up at the top of his Phase (6E1 p.68).
- **Throwing a grabbed man** (`resolvers._throw_grabbed`): an Attack Roll
  (6E2 p.64; the driver auto-hit), STR damage capped by a wall's PD + BODY,
  Breakfall halves it (p.85), a Standing Throw's distance from p.83's table,
  he lands prone and can fall, and the Grab ends hit or miss. Before, it
  rolled 1d6 at him as an object and left him held.
- **Climbing moves** (`resolvers._climb`): a Climbing roll on a difficult
  face, none on an ordinary one (the driver made the skilled roll for a
  ladder), the move up the face, and a fall on a miss by 5+ (RULING, 6E1
  p.70). `climb_fast` is offered only with the Skill.
- **Not built**: a shattered wall letting him "continue through the hole";
  the wall's own damage; Autofire/Multiple Attack KB aggregation (each hit
  rolls its own); Double Knockback, Does Knockback; Rolled With The Punch,
  underwater, Clinging; the Thrower acting first; climbing CV penalties.

**Presence Attacks land, take No Time, and are felt.** Ported from the
deleted api driver and checked against the book.
- A chosen `presence_attack` / `presence_attack_group` is now APPLIED
  (`PresenceEffects.apply`, via the new `pre_attacks/landing.py`), so
  `can_act`, the half/zero DCV and the rules below read it. Dice are PRE/5
  with "In combat -1d6" (6E2 p.137-138); a Stunned target is immune
  (6E2 p.106). The driver's invented bonus dice (outnumbering, a PRE ratio,
  a recent takedown) are not on 6E2 p.138's table and were not ported.
- **No Time** (6E2 p.25, p.20): a Presence Attack does not spend the Phase;
  the next `run_phase` hands the same man the same Phase. RULING: one per
  Phase (the book says as many times as he likes).
- **Impressed** (6E2 p.139): at his next Phase the target steps behind the
  attacker if the attacker still has a Phase this Segment (`PresenceYielded`).
  **Very impressed**: that Phase is a Half Phase Action only
  (`pre_attacks/in_the_phase.HALF_PHASE_EXCLUDED`, each kind cited).
- **PRE Defense corrected.** `resolve_presence_attack(target_pre_defense=)`
  used to subtract dice 1-for-1, which is not a 6E rule; it now raises the PRE
  the roll is judged against (6E2 p.137; 6E1 p.180 "Presence Defense" is
  "+20 PRE, Only To Protect Against Presence Attacks"). `PresenceAttackResult`
  gains `resisting_pre`; `effective_dice` is now every die rolled.

**Enraged / Berserk roll and bite** (`kirby_combat/rage.py`, 6E1 p.424-425).
The go roll is made every Phase the character's own circumstance holds; the
engine reads three circumstance classes it can observe (in combat, he took
BODY, he was attacked) and leaves every other text to the GM. Raging, he
fights only his target (Berserk: the nearest combatant, friend or foe),
helps nobody, and has no Dodge, Block, Hide, Disengage, cover move, defensive
reposition or Abort. He rolls to recover when his target is down, when he is
out of END, and free in Post-Segment 12 if he has not tried that Turn. The
driver rolled to go on any wound whatever the sheet said, rolled to recover
every Phase, and defaulted missing rolls to 11-; all three are corrected.

**Schema change: needs a MINOR bump.** New event kinds `PresenceYielded`,
`RageRolled`, `RageTargeted` (`schema/events.json` regenerated).

**The Brief carries what the deleted page carried.** The consumer-side page
builder removed in the 2026-09-17 harness refactor showed far more than the
engine's Brief kept (STUN, BODY, END, OCV, DCV, role, DOWN). Ported into
`kirby_combat/brief_detail.py`, each section reading the fold or view the
rules already use:
- **Per perceived combatant** (actor, allies, enemies): SPD, PD/rPD, ED/rED,
  PRE (6E2 p.138), EGO, OMCV/DMCV, MD, INT; the health rung from
  `health.classify_health` and the visible statuses from `statuses_for`
  (Stunned 6E2 p.106, recovering p.107, prone, grabbed, aborted, knocked out,
  dead); physical Entangle (6E1 p.217) and, to its victim only, Mental
  Paralysis (6E1 p.219); Drains and Aids; an active Presence Attack; held
  actions; attacks taken this Turn; Damage Reduction / Negation; Trigger and
  Limited Power texts; the identity a character with Only In Alternate
  Identity purchases is in (6E1 p.388); powers by their authored names
  (capped at 8); and, for allies and enemies, their complications.
- **Perception governs the page as it governs the menu.** An enemy (or ally)
  the actor cannot perceive is named and nothing more. The page never rolls:
  where `perceive` would need a Fringe or Stealth roll, it reads the menu the
  gate already built. "What you perceive" carries the mental-lock line (a
  mind in reach through a Mind Scan lock, 6E1 p.265) and the unperceived line.
  Mind Control and Mental Illusion on another man show only to their caster
  (Mental Powers are invisible by default, 6E1 p.151).
- **The victim's Mind Control order** (spare / withdraw / turn, 6E1 p.256),
  and what it does to his menu. RULING: the page is the player's, so the
  order is told as a GM tells the player (the character himself does not know,
  6E1 p.255), and he still chooses how (6E1 p.258). CORRECTION: the old page
  told its reader to act as the controller ("YOUR PUPPET ... you may target
  either side"); the engine since 0.21 gives the victim his own chooser, so
  that instruction is not ported.
- **Warnings**: Flashed, per Sense Group with Segments left (6E1 p.228, 6E2
  p.9); deep water a man who can neither swim nor do without air is in or
  within 10 m of (the same immunity test `resolve_construct_effect` makes).
- **Reaching them**: per perceived enemy, within reach (6E2 p.56, via
  `within_reach`), a half-move of Running away, or neither --- then elevation
  and which movement modes `movement_reach` says get there this Phase.
- **The matchup**: the old kite/outmuscle asymmetries as numbers only (SPD,
  average STUN through the worst defense, share of the STUN track). The old
  page's advice ("do NOT trade blows", "close and trade") is not ported: it is
  judgement, and belongs to a chooser.
- **Frameworks**: reserve or pool, each slot's Active Points, fixed or
  variable, switched on in this fight, and an attack slot's own dice --- the
  old page's AP/5 "dice" was only ever right for a Blast --- with an NND's
  defense (6E1 p.328). Switching and rebuilding are named only when offered.
- **Reading order**: the page lists `PhaseSituation.ordered_menu` (scenery
  last), the order both shipped choosers already read. `Brief.menu` follows.
No new event kinds, no schema change.

**Acting out of turn, Blocks that stop blows, Hides that end, Images that draw
fire.** Ported from the deleted api driver (`_maybe_abort`, `_resolve_block`,
`_resolve_release_held`, `_break_hide_on_attack`, `_decoy_targets_for`,
`_resolve_attack_decoy`) onto the live path, and checked against the book:
- **The out-of-turn Abort** (`loop/reactions.py`): when a man is attacked,
  `run_phase` asks HIS chooser, before anything is rolled, whether he Aborts to
  Dodge or (against hand-to-hand) Block (6E2 p.24). The first offer is always
  `no_abort`, so a first-legal chooser behaves as before. Refused while down,
  inside an Abort's lockout, Stunned (6E2 p.106), after using his Phase this
  Segment, or Surprised (6E2 p.24). A man Holding an Action Aborts with it and
  loses no further Phase (6E2 p.24, `mark_aborting_with_held`). The driver
  gated the Abort on an INT Roll and decided it with an expected-damage
  picker; neither is a rule, so both are gone and the chooser decides.
- **A Block stops the blow** (`actions/reactive/blocking.py`): a standing
  Block is rolled at the attack door against the attacker's OCV as modified by
  the attack (6E2 p.59); a success records the attack as `blocked` with no
  damage and no Knockback, the attacker still paying END. Hand-to-hand only,
  not against an attacker he cannot perceive, further Blocks at a cumulative
  -2, none after a miss (6E2 p.60). The own-Phase `block` resolver now
  declares the Block instead of rolling a contest against nothing.
- **Martial Dodge and Martial Block feed the plain maneuvers**
  (`actions/reactive/martial.py`): +5 DCV for a Martial Dodge, OCV +2 on the
  Block roll and +2 DCV for a Martial Block (6E2 p.93). Block's DCV is general
  (6E2 p.59) and folded at the CV door. Corrects the driver, which put a Martial
  Block's DCV into the Block roll.
- **Held Actions are used** (`loop/reactions.py`): before every Phase, anyone
  Holding is asked (out of turn) whether he acts first; his choices are his
  ordinary menu. A contested DEX Roll decides who goes first (6E2 p.22;
  RULING: a tie goes to the man whose Phase it is); a defensive Action goes
  first without a roll. A Held Action lapses when the holder's next Phase
  Segment begins (6E2 p.22), through the existing
  `HeldAction.expire_for_combatant_next_phase`.
- **Hide ends when the hider attacks** (`concealment.break_hide`,
  `REVEALING_KINDS`): RULING, recorded in code, grounded in 6E2 p.52 and 6E1
  p.127. The attack out of hiding is still Surprised; the break is recorded
  after it.
- **Images draw fire** (`actions/decoys.py`): an enemy's standing Image that a
  man still believes is offered to him as a target; shooting it spends the
  attack on nothing and he rolls to see through it (6E1 p.238-239). A caster
  with an Image standing is not offered another.
- `PhaseSituation.out_of_turn` (`OutOfTurn`, `OutOfTurnReason`) tells a
  chooser why it is being asked outside the actor's Phase. A chooser that
  calls a model is now asked once more per attack on a man who may Abort.
- With the Presence/Rage line: the Rage and very-impressed narrowings bind a
  holder's menu too (all menu narrowing is in `run._situation_for`); a raging
  man is not offered an Abort (6E1 p.424-425, 6E2 p.23); a No-Time Presence
  Attack made from a Hold does not use the Held Action (6E2 p.25), and the
  one-free-PA window (`in_the_phase._in_this_phase`) is bounded by the
  Segment so it does not leak into his next Phase.
- No new event kinds. New `ActionResolved` payload kinds: `hide_broken`; an
  attack payload may carry `blocked: true`.

**Martial maneuvers resolve.** Every `maneuver` the menu offered raised
`UnresolvableAction` (a 500 on kirby-api's `/run`): the resolver looked the
offer's `power_xmlid="MANEUVER"` up in the static table and refused it, and
for a table id it only declared modifiers nothing read. A maneuver is now the
attack itself, resolved in the Phase it is chosen, ported from the deleted api
driver's `_resolve_maneuver` and corrected against the book:
- **OCV** on its own Attack Roll; **DCV until the actor's next Phase**
  (6E2 p.68), folded at the one CV door (`recording._fold_session_cvs`, via
  `martial_arts.maneuver_dcv_delta`). The driver recorded the DCV and applied
  it to nothing.
- **Damage** (`actions/maneuver_effects.py`): STR + DCs as Normal Damage
  (6E2 p.93, p.101); Killing Strike at 3 DC per die with STR added as to an
  HKA (6E2 p.93, p.99; 6E1 p.244); NND at 1/2d6 per DC, no STR, STUN only,
  defense Resistant PD / rigid armour (6E2 p.94, p.99, p.101). Extra DCs add
  to every maneuver (+5 STR to a STR-bonus one, 6E2 p.94). END is the STR's
  only (6E2 p.93).
- **Effects**: Target Falls / You Fall set Prone (6E2 p.94; new `statuses.FELL`
  payload key); Grab maneuvers write the Grab row `Grab.is_grabbed` folds, and
  a Martial Grab's holding STR reaches the escape contest
  (`Grab.holding_str_bonus`, 6E2 p.94); Martial Disarm rolls like Disarm and
  records its contest STR.
- **Not offered any more** — HD elements with no faithful rule here: FMove,
  Must Follow Block/Grab, Crush, Bind, Shove, Grab Weapon, Disable, Flash,
  Grab + Normal/Killing damage, free-text STR, custom maneuvers whose damage
  type is NONE.
- `MartialManeuverView.damage_type` is now the decoded family
  (`ManeuverDamage`, a str Enum: Killing Strike reads `killing`, Nerve Strike
  `nnd`), and `dc_bonus` includes Extra DCs. `LegalAction._maneuver_view` is new.
**Schema change: needs a MINOR bump (0.22.0).** `EntangleApplied` gains
`mental_paralysis` and `entangle_md`, `EntangleEscape` gains
`mental_paralysis` (`schema/events.json` regenerated). A new action kind,
`escape_ego`. No new event kinds.

**Rapid Fire at a construct resolves.** Offered as `rapid_fire:<wall>:…:3`
and refused by its resolver (it looked the wall up among the combatants):
34–46 skipped Phases per 20 random fights, now 0. Each shot rolls its own BODY
and the object's defense comes off each (6E2 p.172,
`apply_autofire_to_construct`), the damage folds into
`constructs.damage_by_object`, and a destroyed wall collapses. The to-hit stays
the single shot's (auto-hit, the documented 6E2 p.172 DCV 3 divergence), so
the two doors cannot disagree.

**Mental Illusions change what the victim does** (6E1 p.250–253). The illusion
is named before the roll, one offer per (target × illusion × power) in
`LegalAction.order`, from `mental.mental_illusion.ILLUSIONS`:
`friends_as_foes` EGO+10, `vanish` EGO+10, `phantom_attack` EGO+20,
`peaceful_meadow` EGO+20, `phantom_wound` EGO+30, `lost_in_illusion` EGO+30.
`resolve_mental_illusion` takes `illusion=` and `power_active_points=`
(required). An established illusion is a continuing effect with Breakout Rolls
(`mental/continuing.py`), believed from the first failed one: the illusionist
vanishes from his enemies, his friends join them, he has no enemies, or he
stands still at ½ DCV (`PhaseSpent(reason="entranced")`). A harmful illusion
strikes once at that first failed roll: min(Effect Roll, power AP)/5 d6 Normal
Damage against ED, STUN only or STUN and BODY, recorded as `VitalsChanged` and
an `ActionResolved` of kind `mental_illusion_damage`.

**Mental Entangle is a real Entangle: Mental Paralysis** (6E1 p.219). BODY is
the Normal Damage count of the dice (6E1 p.217), the target's Mental Defense
takes nothing off it, and it has one point of Resistant Mental Defense per die.
It binds through `Entangle.apply_mental_paralysis`: DCV 0, and the menu is the
escape ladder — `escape_ego` (1d6 per 5 EGO) or the victim's own Mental Blast,
both against its MD. No STR, physical attack or Teleport escape. It never
stacks with a physical Entangle. `mental.mental_entangle` is rewritten
(`roll_mental_paralysis`); the old `apply_mental_entangle` /
`attempt_mental_escape` encoded rules the book does not have and are gone.

**The physical Entangle binds in the loop, too.** `run_phase` never passed
`physical_entangle`, so an Entangled man had his whole menu, and nothing put
him at DCV 0. Both are wired now (`_entangle_holds`, a new CV source). The
escape resolvers counted pips as BODY and soaked nothing. They now count
Normal Damage BODY less the Entangle's PD/ED (6E1 p.218), and a Casual STR
attempt uses half STR. An Entangle's own BODY is the counted BODY, with 1 PD/1
ED per die (6E1 p.217). Before, it was the pip sum, used for BODY, PD and ED.

Still open: `EntangleApplied` does not record Takes No Damage From Attacks, so
a physical Entangle bought with it is still offered `escape_attack`. Casual
escapes still cost the Phase (one action per Phase in the loop). The END for a
breakout is not charged. `mental.attempt_disbelief` (a per-Phase roll at
−margin) is not the RAW route and has no caller.

## 0.21.0 — 2026-10-26

Prod fight 33bf8bee (five villains, a generated map) showed a mentalist whose
powers never missed, whose Mind Control changed nothing, who was offered mental
attacks on four enemies he could not see, and who never flew; fighters who
chose to close and strike and stood still; and Stunned fighters who acted.
Spec: `kirby/docs/superpowers/specs/2026-10-26-mental-combat-design.md`.

**Mental combat.**
- Every Mental Power makes an **MCV Attack Roll** first (6E1 p.150), through
  one door (`mental/attack_roll.py`) on the folded OMCV/DMCV — a Stunned mind
  is at half DMCV (6E2 p.106). A miss rolls no Effect Roll.
- **Mental Defense comes off** the Mind Control, Telepathy and Mental Illusion
  Effect Rolls (6E1 p.151, p.255). Their results carry `effect_rolled` (the
  dice) and `effect_total` (after MD).
- **Mind Control carries an order.** `LegalAction.order` (new) is one of
  `mental.mind_control.ORDERS`: `spare` EGO+10, `withdraw` EGO+20, `turn`
  EGO+30, each from 6E1 p.256's own combat example; `resolve_mind_control`
  takes `order=` (required) and reports `required_total` / `established` /
  `breakout_modifier`. An established order is a **continuing effect**
  (`mental/continuing.py`): the target makes one **Breakout Roll** at the top
  of his first Phase (6E1 p.151), then rolls again only on the Time Chart
  (+1 after a Turn, +2 after a Minute, p.152); failing it, he obeys — `spare`
  removes the controller's side from his enemies, `turn` makes his own side
  his enemies, `withdraw` cuts his menu to non-hostile kinds.
- **Mind Scan is a lock, not a sense you own.** New kind `mind_scan`: an MCV
  Attack Roll at the Mind Scan Modifiers Table penalty, then an Effect Roll for
  a lock-on (6E1 p.263-266). `perceive(..., mind_scan_locked=)` gives mental
  line of sight only through a lock (two-way, p.265); the lock breaks on a
  Breakout, when the scanner goes down or switches the Multipower slot off.
  Mind Control through a lock alone needs the TELEPATHIC Advantage (p.266).
- New event **`BreakoutRolled`**; `cv_modifiers.effective_omcv_for`.

**Rolls.** 3 always hits and 18 always misses on both to-hits (6E2 p.37); a
Breakout Roll of 3 always succeeds (6E1 p.57).

**Movement.** `run_phase` now passes the actor's `movement_view()` to
enumeration. It never had, so the movement block — every mode a character owns
through `movement_reach`, and the only `move_strike` that checks the path —
never ran in a real fight: a flier was offered a run. `move_strike` is offered
only from that block (the straight-line offers from the attack, maneuver and
bare-STR blocks are gone), one per melee attack plus the bare-handed Strike,
carrying its attack and the landing it checked (`reposition_dest`). A step
toward an enemy is offered when it gets closer, not only when it arrives. A
move whose strike could not follow reports its `MovementResolved`.

**Stunned.** A Stunned or recovering man spends his next Phase recovering
(6E2 p.106-107), recorded as `PhaseSpent(reason="stunned")` — which the Stun
folds read, so a man Stunned before his DEX in the same Segment loses that
Phase and only that one.

**Not done, and named:** Mental Illusion and Mental Entangle still change
nothing after the roll; Psychological Complication modifiers to Mind Control;
the `maneuver` resolver only declares (real offers carry `power_xmlid
"MANEUVER"` and raise `UnresolvableAction`), and `modifiers_for_pending_attack`
has no reader; `rapid_fire` is offered at constructs its resolver refuses.

## 0.20.2 — 2026-10-26

**Trip and Disarm roll with the character's bare-handed Strike.** Both are
STR maneuvers (6E2 p.58's maneuver table; p.62: a Disarm is made with an Attack
Roll), and enumeration offers them to anyone with STR 5+.
The resolver instead borrowed the first entry of `actor.attacks`, so:

- a fighter with no attack powers raised `UnresolvableAction` for a Disarm or
  Trip the menu had just offered him (prod fight 075ba1ca, 2026-10-26: the
  whole `/run` answered 500), and
- a fighter whose only power was a blast rolled the maneuver through the blast.

`_maneuver_attack` now takes the power from its caller (`power=` is
required): Trip and Disarm pass `str_strike_view()`, Spread passes the power
on its offer as before. `StatBlockCombatant` gains `str_strike_view()` (STR
through kirby-cost's `strike_dice`, base 1 m reach), so stat blocks can roll
them too — and enumeration, which already asked every combatant for that view
and swallowed the AttributeError, now offers a stat block its bare-handed
Strike. `BASE_REACH_M` moves to `kirby_combat.models` so both combatant types
share the one value.

Disarm's STR Versus STR contest (p.62) is still not rolled: the engine tracks
no weapons to knock loose, as before.

## 0.20.1 — 2026-10-20

**The event registry is on the front door.** `BaseEvent` (was the private
`_BaseEvent`) and `EVENT_KINDS` are exported from `kirby_combat`. kirby-api
imported the private class to learn the base fields and walked
`session.events` itself to find the kinds, so it had to pin this engine
EXACTLY and was still on 0.18.5 while 0.19.0 and 0.20.0 shipped their fixes.
With the names public a consumer can take a compatible range.

The private name is removed, not aliased. Nothing in a consumer's history
breaks: the only one that reached it pins `==0.18.5`.

No behaviour change; the shipped schema differs only in its version stamp.

## 0.20.0 — 2026-10-03

**Places move to their own package: kirby-world.** `Scene`, `World` and the
geometry inside them (surfaces, walls, furnishings, hazards, constructs,
cover, falling, visibility, movement reachability, arena generation) now
live in `kirby-world` 0.1.0, a new dependency that imports nothing of the
fight. A house with five people in it no longer needs a combat engine.

*No behaviour change.* The suite is the same 2,796 tests with the same
result, unmodified except two architecture guards that had to name the new
file locations, and nine scripted example fights produce byte-identical
output before and after.

*Nothing for a consumer to change.* `kirby_combat.scene` and
`kirby_combat.world` are PERMANENT re-exports, not deprecated: the pure
modules are the very same module objects as kirby-world's, and the two
functions that took a fight's `session` keep their signatures here.

*What stayed in the fight, and why.*

- `kirby_combat.reach.movement_reach(..., session=)` — whether the mover
  may move at all (Stunned or recovering, 6E2 p.106) is a rule about him;
  it is asked here and passed to the world as `mover_can_move`.
- `kirby_combat.constructs.constructs_in(scene, session)` — what a fight has
  done to a building is folded from its event log (one fold,
  `damage_by_object`; `damage_taken` reads it) and passed as `damage=`.
- `kirby_combat.placement` (committing a move) and
  `kirby_combat.construct_effects` (a hazard's effect on the person in it)
  moved up out of `scene/`; the old paths still import.

New code should import places from `kirby_world` directly.

## 0.19.0 — 2026-10-01

**Eight defects from an outside review, all under a green suite.** Codex
reviewed this engine on 2026-09-23 and every finding held up. Most were
something computed correctly and delivered to nobody, or a duplicate input
that the resolution path read from the wrong place.

*Behaviour changes a consumer will see.*

- **An Abort spends one Phase, and it ends** (6E2 p.24, "How to Abort an
  Action"). `aborted_this_phase` was a one-way latch: one Dodge kept its
  +3 DCV for the rest of the fight, locked the man out of aborting again,
  and never took the Phase he gave up. Now the lockout lasts until the
  aborted Phase has passed, the bonus lasts until his next Phase after
  that, and the aborted Phase is forfeit (`PhaseSpent(reason="aborted")`).
  Fights in which anyone dodges or blocks will play out differently.
  `AbortDeclared` carries four new fields (`aborted_turn`,
  `aborted_segment`, `bonus_until_turn`, `bonus_until_segment`);
  `Timeline.aborts` replaces the stored set, and `aborted_this_phase` is
  now a read-only property derived from it.
- **A saved `CombatSession` restores.** `from_dict(to_dict(session))`
  raised `unknown type 'CombatTemplate'`. Restoring also brought back
  every timestamp as a str, and nested frozensets and bare tuples as
  lists; all three now come back as what went out.
  `CombatSession.dice_roller` is **no longer written to the wire**. It
  went out with no seed and no state, so it could only have come back as
  a lie. Whoever resumes a fight supplies the dice.
- **`run_phase` and `run_encounter` refuse an Encounter holding more than
  one session.** They used to keep the first fight and silently delete
  the rest.

*Resolution fixes.*

- A Sweep strikes only the enemies it offered (`LegalAction.target_ids`),
  and every shot of a Multiple Attack pays its range modifier.
- Every action resolves under the caller's `CombatTemplate` and rolls the
  caller's dice. Four resolvers read the session's copy instead.
- Hide is offered next to a `Surface`. A tuple-vs-flat-list misread
  raised inside a bare `except` and became "no cover". Adjacency is now
  measured to the nearest part of a wall or surface, not its midpoint or
  centroid.

## 0.18.5 — 2026-09-18

**Positions and statuses are in the log, and the one-writer gate covers
them.** Task A7 made a fighter's vitals fold only through `apply_event`.
Two fields were left outside it, and Krackle's checkpoint gate — a replay
of recorded fights against this engine's own `state?at` — measured both.

*Where a man stands.* `apply_event` treated `MovementResolved` as
log-only while `scene/placement.py::commit_move` wrote the landing onto
`scene.combatant_positions` in place beside it. A session rebuilt from
its rows — and therefore `state_view` and `rewind_to_sequence` — put
every fighter at his starting placement for ever: all fourteen
checkpoints of a recorded fight had Wyatt at (3.1, 3.7) although he moved
at sequence 7. `apply_event` folds the row now and `commit_move` writes
nothing, so the live path and the replayed path move a man in the same
one place. `rewind_to_sequence` seeded its fresh session from the
FINISHED Scene, which is the same defect from the other end — a rewind to
sequence 1 showed the fight's last placement — so `CombatSession` carries
`initial_scene`, the board as the fight found it, exactly as it already
carried `initial_combatants`.

*What condition he is in.* Nothing in this engine ever emitted a
`StatusEffectsChanged`: its only door,
`status_emission.apply_event_with_deltas`, had no caller anywhere, and
`StatusChanged` had no producer at all. Knocked out, stunned, prone,
held, entangled, flashed — none of it reached the log, so a viewer
reading the rows could not know a man had gone down.
`status_emission.record_status_changes` is the one emitter now: it diffs
the RULE (`statuses.statuses_for`) against the RECORD
(`CombatSession.statuses`, folded by `apply_event` out of these rows) and
writes down what moved. `run_phase` — this engine's one step door —
calls it on every exit, so the rows are among the events a Phase hands
back. `session/state_view.py` reads the folded record rather than
deriving a second answer.

*The gate.* `tests/session/test_apply_is_the_only_writer.py` (renamed
from `..._of_vitals.py`) walks the engine by AST for two more properties:
nothing outside the fold decides where a combatant is standing, and
nothing outside it writes `CombatSession.statuses`. The placement gate is
keyed PER ROUTE rather than per file — mutating a position map, calling
`place_combatant`, building a board with `replace(..., combatant_positions=)`,
and installing one with `replace(..., scene=)` are four separate
allow-lists — so a module that may bring a wall down is not thereby
allowed to move a fighter. Both gates carry their own negative controls
and assert their allow-lists whole.

**Wire changes.**

* `MovementResolved.from_pos` and `.to_pos` now carry `facing` alongside
  `x`/`y`/`z` — the four numbers `scene.Position` holds. Facing was
  dropped on the wire, so a replay could put a man on the right spot
  pointing the wrong way, which a board draws.
* `StatusChanged` is **deleted**. It was a scalar `from_status`/
  `to_status` pair standing beside `StatusEffectsChanged` with no
  producer anywhere in the engine and exactly one consumer — Prone's
  clear edge in `statuses._is_prone`, which now reads `PRONE` in a
  `StatusEffectsChanged.removed`. A combatant getting to his feet is
  still a consumer's explicit act. The event union is 29 kinds, and
  `kirby_combat/schema/events.json` is regenerated.
* `CombatSession` gains `initial_scene` and `statuses`. A session built
  with events already on it, a Scene, and no `initial_scene` raises —
  the same refusal `initial_combatants` already makes, for the same
  reason.
* `Scene` gains `snapshot()` (the board as it stands, positions copied)
  and `with_position()` (the what-if board). `move_strike` and `Images`
  both built an altered board themselves — one through
  `dataclasses.replace`, one through a hand-rolled `__slots__` proxy —
  and now ask the Scene, which is where the position map lives.
* `status_emission.apply_event_with_deltas` is **deleted** and replaced
  by `record_status_changes`. The pure diff `status_deltas` is unchanged.

## 0.18.4 — 2026-09-18

**The scene is in the published schema.** A viewer that renders a fight's
map has always hand-written its geometry types against `to_dict(scene)`'s
shape, and it drifted in five places: `Wall.segment` read as `start`/`end`
rather than two `Position` objects, a polygon read as flat coordinates
rather than `[x, y]` pairs, `elevation_range_m` missed entirely, a
hazard's `effect` read as a scalar rather than the object it is, and
`ambient.light_level` missed too. `serialization.json_schema()` now walks
`Scene` the same way it already walks `SessionStateView` — `Wall`,
`Surface`, `Hazard`, `HazardEffect`, `Furnishing`, `Construct`,
`ConstructEffect`, `AmbientConditions`, `SceneBounds` and `Position` all
get `$defs`, derived from `scene/` as authored, not retyped by hand.
`Scene.encounter` is the one field walked out on purpose — it types as
the full internal fight (`Encounter.sessions: list[CombatSession]`) that
`SessionStateView` already publishes as its own flat projection, and
walking it here would grow a second, un-flattened copy of that same
graph. Added to `FREE_FORM_PAYLOADS` for that reason, next to the four
`Any` payload bags it now sits beside.

## 0.18.3 — 2026-09-18

State view carries `spd`/`dex` (and `max_*`) as build facts. Krackle's SPD
ribbon and DEX ordering need SPD and DEX; they are bought-on-the-sheet build
facts, like `invisible`, not folds of the log — so `CombatantStateView` now
carries `spd: int` and `dex: int`, read through `combat_stats()`, the one
door every characteristic already goes through. `max_stun`/`max_body`/
`max_end` were checked and were already there, read the same way. No default:
a combatant with no SPD raises, same as every other characteristic.

## 0.18.2 — 2026-09-18

**A viewer generates its event types from the engine, and checks its fold
against the engine's.** A consumer that renders these fights has always
hand-written the event shapes, which is a copy of a contract nothing checks —
the same defect this package's own type registry had when six of twenty-eight
events could be written and never read back. `serialization.json_schema()`
walks `EVENT_CLASSES`, which is `get_args(CombatEvent)` — the union itself,
and the same derivation the registry and the round-trip gate read — and emits
a 2020-12 JSON Schema document: a top-level `oneOf` over one `$def` per event
kind, each pinning `kind` to a `const`, so a generator on the other side turns
it into a union an exhaustive switch narrows. It describes the WIRE `to_dict`
writes, not the Python behind it: `__type__` on every object, an ISO
`date-time` string for a `datetime`, an array for a tuple or a set. A field
whose type has no JSON Schema meaning RAISES rather than being skipped — a
field quietly left out is a field the consumer discovers is missing by reading
it off a real row.

**The state a viewer checks itself against.** `state_view(session)` publishes
the shape `rewind_to_sequence` exposes: the clock, the status, the last
sequence on the log, whose Phase is next, and for each fighter his vitals,
where he stands and which way he faces, what condition he is in, whether his
build carries Invisibility, and who he can perceive. NOTHING ON IT IS A NEW
RULE. Every field is read through a door this engine already had —
`classify_health`, `is_down`, `Side.of`, `position_of`, `statuses_for`,
`concealment.is_invisible`, `concealment.perceives` and `next_actor_id` — so a
viewer's fold can be compared against the engine's field by field instead of
trusted. In particular a viewer's fog is now the engine's own answer rather
than the viewer's opinion about who sees whom, which used to fail OPEN and
show everyone.

**`perceives` goes through `concealment.perceives`, which is the one door.**
That function is documented as the one place the log's hiding and the build's
Invisibility are handed to `perception.perceive` together, "so callers do not
each assemble the arguments and each forget a different one" — and it now
carries the observer's Flash and the normal-human grounding for a flat stat
block as well, which a caller reaching it still had to remember on its own.
`sense_penalties.cannot_perceive` reaches `perceive` without the concealment
arguments at all, so it does not fold Invisibility even partly: the power is
skipped entirely. A view built on it would have published an Invisible fighter
as seen by every enemy on the board while claiming to be the engine's answer.
So what `perceives` folds, exactly: a Flash on the observer's Sense Group, a
Darkness field on the ray, the target's Invisibility, a Hidden target's
opposed Stealth contest, and the walls. It is NOT always a read — `perceive`
rolls for an Invisible target's Fringe within 2 m and for a Hidden target's
Stealth contest, and those two pair kinds are a roll rather than a projection.
Invisibility is not side-aware in 6E and is not made so here: an ally is as
blind to it as an enemy.

**Being unseen is published PAIRWISE and nowhere else.** `perceives` is per
observer, which is the granularity the engine's own Hide contest resolves at —
"being unseen is not a property of the hider: one enemy may lose you while
another keeps you in view". There is deliberately no flattened `hidden` flag
beside it: a global "unseen by somebody" would answer the same question at a
second granularity and a consumer could not recover the pairwise truth. What
IS published per combatant is `invisible`, the build fact, which is true of
the character rather than of a pair.

**`state_view(session, *, roller)` — the roller is required and has no
default, because this is a playback surface.** Two reads of the same sequence
must agree, and `perceive` builds its own `RandomRoller` when handed none, so a
view that seeded itself would answer differently every call for the two rolled
pair kinds and a replay would not replay. The caller supplies the roller —
derived from the sequence it is asking about, if it wants the same board
twice — and a caller that has not thought about it gets a `TypeError` rather
than a silent reseed. `concealment.perceives` takes the roller through for the
same reason and likewise defaults nothing.

A combatant who is not on the map reads `position: None`, never the origin,
which would put an absent man adjacent to whoever stands at (0, 0, 0).

The derived document is committed and shipped: `kirby_combat/schema/events.json`
is carried in the wheel, `python -m kirby_combat.schema` prints it, and
`tests/serialization/test_json_schema.py` fails if the file and the derivation
disagree in shape. The version stamped on the document is checked against
`pyproject.toml`'s `[project] version` rather than against the environment
that generated it — an artefact derived from a stale editable install carries
the wrong version, and comparing it against that same environment would agree
whenever both were wrong. `scripts/check_release.py` repeats the check against
the built wheel, at the last door before publication. The document's `$id` is
a URN, not a URL: a standalone library does not name a deployment host it
knows nothing about. `json_schema`, `state_view`, `SessionStateView`, `CombatantStateView`
and `PositionView` are on the import surface, demonstrated by
`examples/the_schema_a_viewer_generates_from.py`.

**THIS RELEASE IS THE SCHEMA AND THE STATE VIEW, AND NOTHING ELSE.** The
harness follow-ons under discussion — a situation on `PhaseResult`, the
session-ended event's shape, a public event base class and a progress
predicate — are deliberately NOT here; they are a separate release, so nothing
downstream waits on them.

## 0.18.1 — 2026-09-17

**A round-tripped combatant can fight.** `serialization/to_dict` projects a
`HeroCombatant` to a flat snapshot and `from_dict` rebuilds it around a stub
hero with no powers, no skills, no martial arts and no equipment — and every
view on `HeroCombatant` is derived from exactly those. `attacks` walks
`hero.powers` and `hero.equipment`; `csls` walks `hero.skills`;
`defense_view`, `senses`, `movement_view`, `maneuver_view`, `framework_view`,
`is_mentalist`, `has_combat_sense`, `has_self_contained_breathing` and
`skill_roll_value` each walk one of them. So a rebuilt combatant reported
NOTHING through any of them: measured on the kirby-api harness, Dravik's three
RKAs went in and none came back, and a rebuilt fight did no damage. It also
came back on no side — `side` was never written to the wire at all, so a
rebuilt roster was a free-for-all in which the two men who had been allies now
had to kill each other.

The code meant to prevent this assigned `_snapshot_override_attacks` and
`_snapshot_override_defenses`, which nothing in the engine ever read, and
monkeypatched `combat_stats` onto the instance, which `dataclasses.replace`
drops — so a rebuilt combatant also lost its resistant defenses the first time
it spent a point of END.

Replaced with ONE door: `hero_view.CombatantSnapshot` holds every derived
view, `CombatantSnapshot.of(live)` records them off a live combatant, and each
view returns the recorded value when a snapshot is present. The resolvers are
untouched and unaware — they go on reading `c.attacks`, `c.csls`, `c.senses()`
and see the same values either way. Everything hanging off `state` stays live:
STUN, BODY, END, statuses, and Drains and Aids on characteristics, which
`combat_stats` goes on applying. `skill_roll_value` now reads a new
`skill_rolls()`; `can_swim` now reads a new `swimming_m()`, so the
`cannot_swim` status stays live on a rebuilt man rather than being frozen into
the verdict.

**BREAKING (wire format).** A combatant snapshot must now carry its views.
`from_dict` raises `ValueError` naming the missing keys on a snapshot recorded
by 0.18.0 or earlier, rather than rebuilding a man who does nothing — an empty
`attacks` list is a legal combatant, which is why nothing complained. Re-record
such a combatant from the canonical character with `HeroCombatant.from_build`.

**`PresenceActionLost` can be read back off the wire.** It is a `_BaseEvent`
subclass that `pre_attacks/presence_effects.py` emits and `apply_event` folds,
and it was absent from the `CombatEvent` union — so the registry `from_dict`
derives from the union never knew the name, and a fight in which a Presence
Attack cost a man his Phase could be written and never read back
(`unknown type 'PresenceActionLost'`). Same shape as the six `VitalsChanged`
was in, one level up: `EVENT_CLASSES` guards the registry against the union
and could not guard the union against the classes. The round-trip gate now
DERIVES its set as every `_BaseEvent` subclass the events module declares, so
the union, the registry and the folder cannot disagree again.

Fixture fix, found by the new gate: `_SyntheticCombatant` shadowed the
`defenses` property while the base `defenses` *is* `defense_view()`, so a
synthetic combatant answered `[Vest]` through one door and `[]` through the
other. It overrides `defense_view` now.

Known, and left as a strict xfail rather than papered over:
`enumeration.enumerate_actions` reaches past the combatant's public surface
into `actor.hero` at 21 sites (it says so in its own comment), so a rebuilt
corpus character's menu loses the actions read straight off HEALING and AID
powers — for which no view on `HeroCombatant` exists. The combatant itself
round-trips; this is a second door in the enumerator.

## 0.18.0 — 2026-09-17

**Mental Defense applies to mental attacks.** `resolution/defense.py`'s
`_DEFENSE_MAP` had `"md"` and no `"mental"`, while `hero_view` returns
`"mental"` for any power whose build says `DEFENSE="MENTAL"` — so every mental
attack fell through to the unknown-type branch, which returned a
`DefenseProfile` of all zeroes, and a Mental Blast took full damage against any
Mental Defense at all. Both spellings now resolve to the target's MD (6E2's
Mental Combat; Mental Defense still does not apply against physical or energy
attacks, which is why it is its own row). An unrecognised `defense_type` now
RAISES instead of silently applying no defense: an all-zero profile with a line
in the audit is how this defect survived with no test failing.

`CombatSession` built with events already on it and no `initial_combatants`
raises. The combatants such a session holds are the men the fight *left*, and
`rewind_to_sequence` replays into the men it *found* — inferring one from the
other is a guess that silently makes every later rewind return a session more
hurt than the fight ever got. A session with an empty log still infers: it has
not been in a fight.

**`PhaseResult.events` is every event the call wrote.** It was assembled from
the sub-calls — the skips, the resolver's events, the spend — and the clock's
events were not among them: `ActingOrderResolved` (from `Encounter.run_segment`),
`SegmentAdvanced` (from `advance_segment`) and the free Post-Segment 12
`RecoveryTaken` all went into the log and none came back. A consumer persists
what it is handed, so its own log had holes; measured over eight Phases, four
steps lost events outright, one returned three of its nine, and replaying what
had been persisted raised `event sequence mismatch: expected 2, got 3` on the
second step. `run_phase` records the log length at entry and returns the tail at
exit — one measurement, not a second account of the Phase that can disagree with
the record.

**A Block's "acts first" is in the record.** 6E2 p.60's priority — a successful
blocker acts before that attacker in the next Segment they share, whether or not
the attacker attacks him again — was carried on `Encounter.acts_first`, a
field, and by no event at all. It was the last piece of fight state a consumer
could not rebuild: rehydrating the Encounter from a session's own timeline
between steps left the mapping empty, so the blocker won his Block in the live
fight and lost his priority in the replayed one. `BlockPriorityGained` now
carries it, `apply_event` folds it onto `Timeline.block_priority`, and
`Encounter.run_segment` reads it from there (`Encounter.acts_first` remains an
explicit override, merged on top; `carried_block_priority()` is the one
reading). The SPEND needs no event: an `ActingOrderResolved` containing both men
*is* the shared Segment the rule names, so `apply_event` drops the entry when it
applies that order.

**No row is edited after it is applied.** The Trip resolver (6E2 p.67) ran its
attack through `apply_event` and then `dataclasses.replace`d the payload on
`event_log[-1]` to stamp `kind="trip"`, the house-rule Acrobatics save and
`is_prone_after`. A consumer that persists rows as they are emitted stored the
row *before* that edit, `statuses._is_prone` folds exactly those keys, and the
replayed fight had a man standing whom the live fight had prone.
`resolve_attack_in_session` takes a `payload_extras` callback — called with the
finished `AttackResult`, merged into the payload *before* the `ActionResolved`
is built — so a maneuver labels its own row without ever reaching back into the
log. A test walks the engine by AST and fails on any index-assignment into an
event log or any `replace(..., event_log=...)` outside `session/apply.py` and
`session/rewind.py`; it flags the old resolver verbatim.

**Every event deserialises, because the union says so.** `from_dict`'s type
registry and `tests/serialization/test_roundtrip.py`'s coverage gate each kept a
hand-written list of event classes, and both went stale together: six of the
twenty-eight — `VitalsChanged`, `BleedingSuffered`, `PresenceApplied`,
`PresenceFaded`, `ConstructDamaged`, `ConstructSpawned` — were unregistered, so
`from_dict(to_dict(e))` raised `TypeError: unknown type` on the row that now
carries every point of STUN, BODY and END. A consumer persisting rows as JSON
could not replay one point of damage. Both now read
`kirby_combat.session.events.EVENT_CLASSES`, which is `get_args(CombatEvent)`;
the gate is parametrised over it and compares field by field, with a negative
control that a class outside the union does not round-trip.
`EVENT_KINDS` maps a `kind` string to its class. One real bug fell out of the
derived gate: a `tuple[int, ...]` field (`BleedingSuffered.dice`, 6E2 p.115)
came back as a list.

**One door steps a fight.** `run_phase` now takes the `Encounter` and owns the
clock as well as the Phase:

```python
run_phase(encounter, chooser, *, roller,
          on_unresolvable="raise", campaign=None, until=None) -> PhaseResult
```

It resolves the Segment's acting order when the fight is carrying none, and
when the order is spent it advances the Segment (and the Turn, and with it 6E2
p.131's free Post-Segment 12 Recovery, p.109's bleeding, the Adjustment fade
and `SegmentAdvanced`) until it finds a Segment somebody can act in. The
template is resolved from the Encounter and the campaign, so the `template=`
argument is gone; `roller` serves both the resolvers and 6E2 p.21's
zero-argument tie-break. `PhaseResult.encounter` carries the fight forward and
`PhaseResult.session` is a view of it.

`actor_id is None` now means ONE thing: the fight is decided by `until`
(default: last side standing), and nothing further is emitted. It used to also
mean "this Segment is spent, advance it yourself" — so a consumer stepping a
fight one Phase at a time could not finish one, and `run_encounter` held a
second copy of the advance. `run_encounter` is now a loop over `run_phase`
plus the guards a driver owns (`max_turns`, the stalemate counter, the
verdict); a test reads its body by AST to keep it that way. A whole Turn with
no actor and no verdict raises rather than returning quietly.

The stalemate counter now reads the AMOUNT on a `VitalsChanged` /
`RecoveryTaken` / `BleedingSuffered` rather than the kind alone: a man at full
STUN takes a free Recovery of nothing every Turn, and once the advance moved
inside `run_phase` that was resetting the counter every twelve Segments.

**The log rebuilds the fight.** `apply_event` is now the ONLY writer of a
combatant's STUN, BODY and END. Every resolver used to change the combatant
beside the event that described the change — an attack folded its damage onto
`session.combatants` and logged an `ActionResolved` whose payload was a
free-form dict; the END an attack, a move or a Push cost was taken off the
fighter and logged nowhere at all — so a consumer that persists the rows and
rebuilds the fight by replaying them rebuilt a fight in which nobody had been
hit. Measured: two Phases in, a fighter stood at 27 STUN in the fight that ran
and 50 in the fight replayed from its log.

`VitalsChanged(combatant_id, stun, body, end, reason)` is the new typed event
for damage and for an END spend; the deltas are signed and are deltas, not
resulting values. `RecoveryTaken` (6E2 p.130, p.131) and `BleedingSuffered`
(6E2 p.109, p.115) keep their names and their typed fields and are folded by
the same dispatcher — no fold parses a free-form dict. A change addressed to a
combatant the session does not know raises rather than passing in silence, and
an unknown event kind still raises. `vitals.record_vitals_change` is the one
emitter; `vitals.apply_vitals_delta` is now called by `apply_event` alone, and
a test walks the engine by AST to keep it that way.

`CombatSession.initial_combatants` records the men as the fight found them.
`rewind_to_sequence` replays into those rather than into the current
combatants: with a real fold there is no inverse to walk back to, and seeding
a rewind with the men as the fight LEFT them would replay its damage on top of
itself.

**The loop is in the log.** The two decisions the turn loop made in memory and
told nobody about now reach the record: `ActingOrderResolved` (who acts, in
what order, in which Segment — emitted by `Encounter.run_segment`, the one
place an order is resolved) and `PhaseSpent` (a slot consumed — emitted
wherever the loop spends one, including `next_actor_id`'s skip, which moved to
`resolve_next_actor` — asking whose Phase it is no longer changes the fight). The order carries the
declared intents that produced it (6E1 p.116(c)'s Lightning Reflexes election is
enforced off them) and a spend carries a `reason` — `"acted"`, or `"down"` /
`"left"` for a slot its owner was in no condition to use, which the loop used to
consume in silence. `apply_event` restores the acting order, the intents and the
spent flags from them, so a fight rebuilt by replaying its log alone stands where
the original stood, picks the same man to act, and refuses the same
declarations. Before this, a
consumer that persisted only the events could rehydrate a fight and find
nobody able to act.

**One door for health.** `classify_health(combatant) -> "healthy" | "wounded" |
"critical"` (exported from `kirby_combat`) is now the single statement of the
engine's own judgement about how badly hurt a fighter is — half STUN is
wounded, a quarter or any BODY at zero is critical, the same rung the Recover
offer reads. The two tactics that gated on it (`take_cover_when_hurt`,
`reposition_when_spotted`) each held a private copy of the arithmetic; both
copies and their constants are gone. Three more have followed them:
`enumerate_actions`' Recover offer (which alone was written as
`current_stun < max_stun // 2`, so at an odd STUN total it really did disagree
with the percentage the tactics read — 22 of 45 was "wounded" to one and
"healthy" to the other; it asks `health.stun_percent` now and stays on the STUN
rung specifically, because the full ladder also calls a man at 0 BODY critical
and 6E2 p.130 prices a Recovery in STUN and END),
`stand_and_take_it`'s `_STUN_HEALTHY_PCT`, and the
percentage the two hurt-tactics printed in their rationale, which is now
`health.stun_percent` — the number the ladder itself is cut from.

**`Brief.render(..., extra_doctrine=())`.** A caller's own advice for this
fight is appended after the engine's lines, under the same
"What your doctrine says, best first:" heading and at the same indent, and is
governed by exactly the same one-way suppression (`KIRBY_BRIEF_NO_DOCTRINE`, or
`doctrine=False`, removes the extras too). With extras and no doctrine of its
own, the section opens with the extras alone. Nothing else on the page changes.

`CombatTemplate.by_name(name)` resolves a stored template name
(`"6e-superheroic"`, `"6e-heroic"`) and raises `KeyError` naming the known
ones. No default argument: a fight whose rules were lost must not quietly be
run under someone else's.

## 0.17.0 — 2026-09-17

131 commits since 0.16.0 (2026-09-07 to 2026-09-13): 59 features, 62 fixes.
Highlights, from the commit subjects:

- feat: firing into melee — the held man can take the bullet
- feat: a Grab costs both men their DCV
- feat: a grabbed man can struggle — the grapple chain closes
- feat: tactics can measure reach; grappling; a Grab that led nowhere
- feat: doctrine can disarm — and a prop that cost six action kinds
- feat: doctrine stops letting men bleed to death
- feat: a scene can say what may be picked up
- feat: futility grades an attack on TERRAIN too
- feat: grade the decision, not just count it
- feat: the doctrine hint is the caller's call, not a global
- feat: a baseline records WHICH PAGE it measured
- feat: the Brief says what SHAPE the enemy is in

**Breaking:** `refactor!: the engine takes a build, never a file`.

`Brief.render(*, doctrine=...)`: the doctrine-hint section is the caller's call
(kirby-ai 0.2.x depends on this).

## 0.16.0 — 2026-09-07

**The engine can execute what it offers.** Resolvable action kinds go from
**4 to 45 of 51** — and the fights that ran before this release were wrong
in two ways nobody could see.

### Fixed

**The loop never read the Scene, so melee was never gated.** `CombatSession`
has always carried a `scene`, and `run_phase` called `enumerate_actions`
with `has_scene` defaulting to False — so `_melee_gate` returned "direct"
for every enemy and a fight offered strike, grab, disarm and trip
UNCONDITIONALLY. Combatants could punch each other from across the map.
Measured on two fighters and one map: 15 kinds in the void, melee gone at
20m, melee back at 1m.

**Nothing ever wrote a position, so a fight on a map was frozen.**
`movement_reach` decided moves completely — clamped by walls, surfaces and
capacity, with any fall — and `MovementAction.resolve` built its
`MovementResolved` with `from_pos` and `to_pos` **both hardcoded to None**.
`scene.combatant_positions` was read by the range gate, line of sight,
cover and Images placement, and written nowhere outside a test fixture.
Everyone attacked from where they started, forever.

These two hid each other: melee was ungated *and* nobody could close the
distance. Neither raised, because a stationary fight offering illegal melee
is still a valid fight — the same shape as every other defect this
carve-out has surfaced.

**`advance_segment` left a stale acting order behind**, `has_acted` flags
and all, so a Segment 3 order still described Segment 6.

### Added

`kirby_combat.scene.placement` — `commit_move`, `move_toward`,
`position_of`. Its own module on purpose: deciding where someone can go is
a rule, recording that they went there is a different one, and folding the
second into `movement_reach` would make a pure "could I get there?" query
mutate the world.

**41 newly reachable action kinds.** The rules were already written, tested
and correct; what was missing was a caller. `actions/images.py` — 480 lines
— had exactly one importer, its own test file. The engine states the mental
Attack Roll once; the parked driver wrote it out at four separate lines.
Every one of those suites was green the whole time, which is why
`registered_kinds()` is pinned by a test: only that number can tell the
difference between a rule that works and a rule that is reached.

`loop/registry.py` splits into mechanism (the decorator, the dispatch, the
raise) and `loop/resolvers.py` (the work), since the resolver list is what
grows and the dispatch should not.

`perception.images_groups` joins `flash_groups` and `darkness_groups` as
the third occupant of one shape.

### Known limits, stated

- **`AdjustmentFaded` has no emitter anywhere in the engine.** The class
  exists, `apply_event` passes it, `session/effects.py` folds it, and
  nothing constructs one — so an Aid or Drain never fades, where 6E says
  both should at 5 AP per Turn. This predates the wiring; wiring made it
  reachable, which is the first step to fixing it.
- **6 kinds remain unwired, and none is wiring.** `disarm`, `trip` and
  `spread` have no engine rule at all; `coordinate`, `reallocate` and
  `reconfigure_vpp` need machinery that does not exist yet.
- The count is **51**, not 52. `debris` is a Construct kind, not a
  LegalAction kind; an earlier regex over-counted and an AST walk settled
  it.

## 0.15.0 — 2026-09-06

**A Phase can be written down.** The third and last gap between the engine
and a fight it can run alone — damage application and the turn loop closed
the first two in 0.14.0.

### Added

`kirby_combat.Brief` and `kirby_combat.CombatantLine`, with
`PhaseSituation.brief()` as the entry point. A written description of one
Phase: who is acting, what shape they are in, who is standing where, and
what they may legally do.

The equivalent builder in the parked wrapper is 160-odd lines that —
measured 2026-09-06 — touch the database **zero** times. It was already a
pure function of engine state; only its location was wrong.

Two other homes were considered and rejected. `kirby-ai` looked obvious and
is wrong by its own charter: it owns the network hop and the policy around
it, explicitly not content, rules or rows. A module of its own would hold
one class with no second occupant. The engine, meanwhile, already renders
itself to text and always has — `LegalAction.summary` is a readable label
and `Tactic.narrative_summary` is "the one-liner shown to whatever picks
one". A Brief is those, gathered into a page.

It names nothing about what might read it, and `tests/test_vocabulary.py`
enforces that. Same seam as `Chooser`: the engine asks, and never learns
what answered.

Each offer is listed as `[action_id] summary`. The summary is for the
reader; the bracketed token is the contract, and is exactly what
`validate_choice` checks. Enemy numbers are shown as freely as the actor's,
deliberately — the anti-metagaming line in this system is drawn by
PERCEPTION, not by hiding stat blocks from whoever is choosing.

A Brief reads state and changes none.

## 0.14.0 — 2026-09-06

**The engine can run a fight.** Damage lands, the turn loop lives here, and
sides are objects.

### Added

`kirby_combat.loop` — the turn loop (sub-project D of the driver carve-out).
Whose Phase it is (6E2 p.18), who acts first (6E2 p.19-21), when the Turn
wraps and the free Post-Segment 12 Recovery fires (6E2 p.131), and when the
fight is decided (6E1 p.421) are all rules, and every one of them lived in a
web service's driver until now — 258 lines of database-bound "whose Phase is
it" and 38 more of SQL-backed "is it over".

- `Chooser` — the one thing the engine does not decide. `FirstLegalChooser`
  (deterministic, makes the loop testable) and `TacticChooser` (picks by
  `classify_role` and `tactics_for`). A pick outside the menu raises at the
  seat.
- A resolver registry. **52 action kinds are enumerable; 4 are resolvable.**
  An unregistered kind RAISES rather than skipping silently, and
  `registered_kinds()` is pinned by a test — so each resolver that migrates
  out of the parked driver moves a number rather than disappearing into a
  silence. `on_unresolvable="skip"` records the kind; a skip is never
  invisible.
- `run_phase` / `run_encounter`, with `until=` to replace last-side-standing
  and a `max_turns` guard that reports rather than loops.

`kirby_combat.Side` and `kirby_combat.Roster`. A side is an object: `Side.named`
folds case and spacing into one identity, so `"Golden"` and `"golden"` are one
army **by construction** rather than by validation — as strings they made a
fifth army in a four-army battle, changing who won, with nothing to look at.
`side=None` means a side of one, so an N-way free-for-all works under the same
rule as a team battle. `Roster` replaces four module-level helpers that all
took the same session; `Verdict` replaces a `(bool, Side | None)` tuple.

`kirby_combat.apply_vitals_delta` — one fold for every STUN/BODY/END change.

`side` on both combatant shapes.

### Fixed

**`resolve_attack_in_session` now applies its damage.** It computed
`stun_dealt`, recorded it on the event log, and left `current_stun` untouched,
so every consumer subtracted by hand — the parked driver at 15 separate call
sites, none clamping, none handling both combatant shapes. A fight could
resolve one exchange and then repeat it forever against a target that never
got hurt. Nothing is clamped: `is_ko` is `current_stun <= 0`, and 6E reads how
far below zero a character went.

**`advance_segment` left a stale acting order behind.** Each `ActingSlot`
carries the Segment it was resolved for and nothing cleared the list, so a
Segment 3 order — `has_acted` flags and all — still described Segment 6.
Nothing caught it because nothing consumed `acting_order` in a loop; the
driver tracked its cursor in the database. `apply_event` now clears it on
`SegmentAdvanced`.

**`enumerate_actions` crashed with a bare `AttributeError` on a
`StatBlockCombatant`.** It reads `actor.hero` at 21 sites, so it needs a
build-backed combatant — but a stat block is a first-class participant
everywhere else (vehicles and objects subclass it; `resolve_attack` takes
either shape). It now raises a `TypeError` naming the limitation at the
boundary. Widening enumeration to flat stat blocks is real work and is not
smuggled in behind a `getattr` default that would return a shorter menu.

### Removed

`kirby_combat.loop.sides` — replaced by `kirby_combat.roster`.

## 0.11.0 — 2026-09-05

**The Objects Table has one home, and it is not here.** Requires
`kirby-terrain>=0.1.0`.

### Changed

`kirby_combat.breakables.object_table` is DELETED. `OBJECT_DURABILITY` and
`ObjectDurability` are still importable from `kirby_combat` exactly as before —
they are now re-exported from `kirby-terrain`, the dependency-free leaf that
owns what terrain IS.

**Migration: none for supported callers.** `from kirby_combat import
OBJECT_DURABILITY` is unchanged. Only the deep path
`kirby_combat.breakables.object_table` is gone, and `tests/test_import_surface.py`
has always said anything outside `__all__` is internal.

The table was added here on 2026-09-04 and moved out a day later, which is
worth explaining rather than hiding: it belongs beside the geometry and object
model that describe terrain, not inside the engine that fights on it. A
transcribed rulebook table with two homes is exactly the drift this codebase
has a history of — "5 STR to the die" once lived in three places across two
repositories, agreeing only by luck.

`tests/breakables/test_object_table.py` no longer tests the table's contents;
kirby-terrain's suite pins all 18 rows against the book. It now tests IDENTITY —
that this package's name and kirby-terrain's name are the same object — plus a
guard that fails if a second definition ever reappears here.

## 0.10.0 — 2026-09-04

**The dice moved out.** `kirby_combat.dice` is gone; the roller now ships as
the standalone [`kirby-dice`](https://github.com/pdbethke/kirby-dice) package,
item 6 of the carve-out program. Requires `kirby-dice>=0.1.0`.

### Removed — BREAKING

`kirby_combat.dice` no longer exists, and `DiceRoller`, `RandomRoller` and
`FakeRoller` are no longer re-exported from `kirby_combat`.

**Migration:** `from kirby_combat.dice import RandomRoller` becomes
`from kirby_dice import RandomRoller`. Nothing else changes — same classes,
same behaviour.

There is deliberately **no compatibility shim**. A re-export would leave two
names for one thing, and a consumer that kept using the old one would go on
depending on this package for something it no longer owns.

The extraction is not about size — the package is under 100 lines. It is
about what a dice module is for. Bill Bame's attribution, missing entirely
until 2026-08-28, now has a module of its own and a release guard that fails
the build if it ever stops shipping. And "here is the RNG, here are its
fairness tests, here is the seed" is something a standalone package can be
and a private helper inside a combat engine cannot.

### Removed — BREAKING, and unrelated to the move

`roll_half_die()` is gone from `DiceRoller`, `RandomRoller` and `FakeRoller`,
along with `FakeRoller(half_die_results=...)`.

It had **no callers anywhere** — not in this package, not in kirby-api. Half
dice are, and always were, resolved elsewhere: the caller rolls one extra whole
d6 and `resolution/damage.py` reads the last value of the batch, converting it
to `STUN += raw // 2` and `BODY += 1 if raw >= 5`. The two definitions did not
agree — `roll_half_die` mapped 1-2 to 1, 3-4 to 2, 5-6 to 3, a different
distribution entirely — so anyone who reached for the obvious-looking API would
have silently changed damage. This is exactly the second-copy-of-the-arithmetic
problem `tests/test_dice_have_one_source.py` exists to prevent; it slipped
through because the duplicate lived inside the dice package rather than being
compared against kirby-cost.

Nothing to migrate: no caller existed. The live path is unchanged.

### Added

`RandomRoller.seed` — the seed the roller rolls from, always a real number.

An unseeded `RandomRoller()` used to draw from OS entropy, so the seed never
existed as a value and a fight could not be replayed once fought. It now
chooses its own seed with `secrets.randbits(64)` (unguessable, so recordable
does not mean predictable) and hands it back. Record `roller.seed` alongside a
fight and `RandomRoller(seed=<recorded>)` reproduces it die for die.

`tests/test_dice_fairness.py` — 20 seeded, deterministic tests the roller has
never had: chi-square uniformity over 60,000 rolls, independence of consecutive
rolls across all 36 ordered pairs, mean within five sigma of 3.5, range and
face coverage, and the seed-replay property above. Two of them guard the
guards: a loaded die must trip the uniformity assertion, and unseeded rollers
must not all share one seed.

The dice package went from 82% to **100%** coverage before moving out;
`roller.py` was the worst-covered file in the engine at 71%, and the gap was
entirely the dead method. All of that work — the fairness suite, the seed,
the 100% — travelled with the package to kirby-dice 0.1.0.

Suite here: 1404 passed (the 28 dice tests now live in kirby-dice).

## 0.9.0 — 2026-09-02

**Combat now fights the character on the sheet.** It read the CHARACTERISTICS
section alone, so every characteristic bought as a POWER was invisible to it.
Requires kirby-cost >= 0.6.0.

### Changed — this moves numbers, for 325 of 794 corpus characters

`combat_stats()` reads the TEMPORAL characteristic (base plus whatever is
currently applying) instead of the base sheet value. Measured across the whole
corpus, main vs this release:

| | characters |
|---|---|
| identical | 469 |
| changed | 325 |
| unexplained | **0** |

Of the 325: **319** buy a characteristic as a power that HD counts toward the
total (`AFFECTS_TOTAL="Yes"`) — Harlow fought at PD 15 where his sheet says 35
— and **6** carry purchases limited to their Hero identity (6E1 p.386), which
combat had been ignoring entirely. A CV1 hero fought as a civilian: DEX 10
instead of 25, SPD 2 instead of 6. Ravel goes from SPD 2 to SPD 5.

Every mover was classified; none is unaccounted for. A character with no
characteristic-granting powers and no conditional purchases is byte-identical.

### Added
- **Identity is combat state.** `HeroCombatState.in_hero_id` (default True — a
  character in a fight is in costume unless someone says otherwise), on the
  wire in both directions, so a recorded fight knows which identity it was
  fought in.
- **Pushing** (6E2 p135-136), as a temporal contribution: 1 END per Character
  Point Pushed. It needed nothing beyond declaring a `Contribution`, which is
  what the design was meant to demonstrate.
- Drains and Aids are `Contribution`s weighed in the same list as a
  character's own purchases, rather than deltas subtracted afterwards.

### Fixed
- **A slot fights with the modifiers its pool carries.** `_has_modifier` /
  `_modifier_levels` were a flat scan doing neither recursion into containers
  nor inheritance from an enclosing purchase, so ARMORPIERCING, PENETRATING,
  HARDENED, IMPENETRABLE and DOESBODY were all under-reported for any power
  inside a Power Framework. Both now delegate to `kirby_cost.model.modifiers`.
- **A Drain is applied once across a snapshot round trip.** The snapshot
  recorded already-drained stats alongside the drains dict, and rehydration
  applied them again: Ravel read DEX 15 live and 11 after a round trip. Since
  replay folds forward from a captured snapshot, every recorded fight
  containing a Drain replayed with wrong numbers. Snapshots written before this
  release still replay — the pre-adjustment value is reconstructed by adding
  the recorded adjustment back.
- **rPD/rED track CURRENT PD/ED** rather than a frozen quantity of points
  (6E1 p149: an Advantage bought for a character's PD or ED applies to that PD
  or ED). An Aid on PD now raises rPD; the purchased ceiling still binds.

### Performance
- `combat_stats()` prices the stat block from ONE walk of the purchases instead
  of one per characteristic: **1.53 ms → 0.138 ms**, and 3.00 → 0.281 ms with a
  Drain active. Nothing is cached — Drains, Aids and identity flips have to
  compose live — the walk is simply paid once.

## 0.8.1 — 2026-08-31

### Fixed
- **`resolve_move_strike` no longer loses every leap-strike onto an elevated
  target to a fall.** The composite aims the close at a point one Reach short
  of the target; when the target stands on a rooftop that point hangs in the
  air beside the roof. The mid-air retry that exists precisely for this case
  — re-running the close at the target's own, supported square — was gated on
  the short-of attempt having been REFUSED or landed out of reach. A leap to
  that mid-air point is neither: it is within both the horizontal and the
  vertical capacity and it does arrive in reach, so `movement_reach` reports
  it reachable and simply attaches a fall. The retry therefore never fired,
  the phase was spent falling, and `reason="fell"` came back instead of a
  `StrikePlan`. The retry now fires whenever the short-of attempt was not
  clean — refused, short, OR fallen — since falling is what an unsupported
  destination looks like from outside `movement_reach`. This restores the
  pre-migration kirby-api behaviour, which retried when the point one metre
  short was unsupported.
- **A retry is a rescue, never a replacement.** The retried close is adopted
  only when it is itself clean (reachable, no fall, arrives in reach); a
  retry that is refused, lands short, or falls in turn leaves the original
  outcome standing. So no actor collects a strike it did not earn, and a
  genuine fall that no retry can lift is still reported as `reason="fell"`
  with `fell=True`, from the landing its own close produced.

## 0.8.0 — 2026-08-31

The reach rule as a first-class engine surface, and the close-and-strike
composite that consumes it.

### Changed
- **BEHAVIOUR CHANGE — base Hand-To-Hand Reach corrected from 2m to 1m
  (6E2 p56, 6E2 p40, 6E1 p231).** 6E2 p56 sets a character's base Reach at
  one metre, not two; 6E2 p40's Range Modifier table and 6E1 p231 corroborate
  the same boundary. Any consumer that measured HTH range against the old 2m
  figure — including anything that inferred adjacency from distance — will
  see melee reach halved after this upgrade. `hero_view._base_reach_m`
  still adds 1m per level of Stretching on top of the corrected base.

### Added
- **The reach rule as an engine surface (`kirby_combat/actions/reach.py`,
  6E2 p56).** `within_reach(distance_m, reach_m)` applies the rule to a
  measured distance and returns a `ReachVerdict` — `in_reach`, `distance_m`,
  `reach_m`, and `shortfall_m` — rather than a bare bool, so a failed close
  can say how short it fell instead of failing silently. 6E2 p36 gives the
  same boundary from the other side (combat outside Reach is Ranged Combat);
  6E2 p40's Range Modifier table gives the reach band its own row.
- **Close-and-strike composite (`kirby_combat/actions/move_strike.py`,
  6E2 p56).** `resolve_move_strike(...)` returns a `MoveStrikeOutcome` built
  from a `StrikePlan`, and settles, in order: (1) the close, resolved through
  the scene-aware `movement_reach` path so per-mode legality holds (running
  is same-elevation only, leaping has a vertical capacity, flight is free
  3D, and an illegal or over-long move clamps short rather than failing
  loudly); (2) the reach rule from this release, applied at the LANDING
  position rather than the position the action was chosen from — the check
  whose earlier absence let a martial throw resolve between combatants six
  metres apart in elevation; (3) refusal of a free strike when the close
  itself was refused (an unmodelled mode, a mode that cannot operate here, a
  Stunned combatant); (4) perception, gated at the landing position too, so
  an attacker who closed but still cannot perceive the target strikes blind
  per 6E2 p9/p127 rather than at full CV. With `scene=None` the close falls
  back to a straight line clamped to the movement budget and `mode` is
  ignored — no elevation, walls, or support are modelled in that path; only
  the reach rule still bites.

## 0.7.0 — 2026-08-28

The sense-affecting family, Presence Attack consequences, and a front door.

### Added
- **Inability to sense an opponent (6E2 p.9 / p.127)** — the CV penalty is
  now real, and it is PER-OPPONENT. `cv_modifiers` grew a second seam for
  opponent-dependent conditions plus an additive `*_delta` channel, because
  6E2 p.9's mitigated case is a flat -1 DCV that no factor can express.
  `effective_dcv/ocv/dmcv_for` take optional `against=` / `combat_type=`;
  omitting them returns exactly the previous behaviour.
- **`kirby_combat/sense_penalties.py`** — owns that rule, the
  Targeting/Nontargeting distinction, and the Nontargeting PER Roll that
  mitigates it (a Half Phase Action, expiring at the holder's next Phase via
  a driver call, following `HeldAction`'s precedent).
- **Darkness (`actions/darkness.py`, 6E1 p.188)** — an Attack Roll against
  DCV 3 places a field that is impenetrable, not merely harder to see
  through; Nightvision does not help. Converges on the same CV predicate as
  Flash rather than reimplementing it. One zone per Sense Group.
- **Images (`actions/images.py`, 6E1 p.238-239)** — placement at DCV 3,
  Line-Of-Sight perception, and disbelief tracked PER OBSERVER. A spotted
  Image does not disappear. Built by composing existing primitives against a
  point, so a Sight Image is correctly imperceptible inside a Sight Darkness
  with no special case.
- **Presence Attack consequences (6E2 p.138-139)** — a landed PA now costs
  the target something. Five tiers with `yields` / `half_phase` /
  `no_action` / DCV factor, held forward via `PresenceApplied` /
  `PresenceFaded` and folded in `session/effects.py`. `IN_COMBAT_DICE_MODIFIER`
  and `STUNNED_IMMUNE_REASON` moved in from a consumer.
- **A public API.** `__all__` went from 3 names to 80, covering the whole
  measured consumer surface, pinned by `tests/test_public_api.py`. Purely
  additive: every deep import path still works.
- **`examples/raw_blinded_per_opponent.py`** — 6E2 p.9's worked example, asserted.
- Attribution for **Bill Bame**, whose work the dice roller is based on in
  part. It was missing entirely.

### Fixed
- `Flash.modifiers` reported a blinded character after a Flash to ANY Sense
  Group, including Hearing. 6E2 p.9 counts only TARGETING Senses. Superseded
  rather than deleted; the new predicate reads the character's real senses.
- Presence Attack durations were 12/24/36/48/60 segments, preserving only
  the book's ordering. 6E2 p.18 gives a Turn as 12 seconds and 12 Segments,
  so they convert exactly: 12/60/300/1200/3600 — up to 60x longer.
- `perception.per_roll_target` raised `AttributeError` for any
  `StatBlockCombatant`, having read `observer.hero` unconditionally.
- The inability-to-sense rule silently did nothing for `StatBlockCombatant`,
  which has no `senses()` — i.e. for every example script and much of the
  suite. Now falls back to 6E2 p.9's normal human.
- `_fold_cv_factors`'s "a 0.0 factor applies last" branch had no producer and
  was untested by construction. It now has two.

### Notes
- **0.4.0, 0.5.0 and 0.6.0 have no entries in this file.** They shipped
  without them; the gap is recorded rather than reconstructed from memory.
  0.6.0 was published by local twine rather than by tag, so the `v0.6.0` tag
  does not mark its contents.


## 0.3.0 — 2026-04-25

Phase 2 Plan 2 (engine advanced). Tier-4 parallel systems for mental
combat, vehicles, mass combat, breakables, presence attacks, GM tooling
engine layer, and full session serialization round-trip.

### Added
- Mental combat pipeline (OMCV vs DMCV, no range/LoS gating per 6E1 p105)
- Mind Control with degree ladder (ego_push / simple / contrary / violent)
  and EGO Roll breakout per 6E1 p101
- Telepathy with degree ladder (surface_thoughts / specific_memories /
  deep_thoughts / subconscious) and mental-awareness gating per 6E1 p116
- Mental Illusion with degree ladder + disbelief mechanics per 6E1 p109
- Mental Blast (STUN-only, vs Mental Defense, no BODY/KB) per 6E1 p105
- Mental Entangle (Works Against EGO + Mental Paralysis variant)
  with EGO-based escape
- Vehicles (Combatant subtype, HDC-shaped) with size, movement_inches,
  passengers, capacity-by-size table
- Passenger mechanics: cover from vehicle, firing ports, shared fate on
  vehicle destruction, rescue from crashed vehicle
- Ramming (extreme move-through): DC = round(SIZE * v / 12); +1 DC at
  >60 m/seg; attacker takes half DC self-damage per 6E Vehicles p33
- Driving rolls and maneuvers (STRAIGHT/SHARP_TURN/SWERVE/BOOTLEG_TURN/
  BARREL_ROLL); terrain and velocity modifiers
- Mass combat: Unit (pack-of-N), morale ladder
  (FRESH/STEADY/SHAKEN/ROUTING/BROKEN), aggregate damage / count loss,
  25%-casualty morale check
- Aggregate resolution: attack_vs_unit, aoe_vs_unit, attack_vs_individual,
  unit_attack_dc_bonus
- Breakables: ObjectCombatant with material defaults
  (paper/glass/wood/stone/metal/steel/concrete) and hdc_source_xml field
- Structure integrity cascade: load-bearing destruction propagates via
  StructuralGraph; combatants on collapsed surfaces flagged for falling
- Presence attacks: PRE/5 base dice + situational bonus, less PRE Defense;
  effects ladder (no_effect / hesitation / impressed / fear / cower)
  per 6E2 p139
- GM tooling engine layer:
  - Tier 1 overrides (stun adjust, status apply) — no justification
  - Tier 2 overrides (dice override, retroactive abort) — justification REQUIRED
  - Tier 3 overrides (spawn/despawn, scene mutation) — justification REQUIRED
- GM attack-on-behalf-of mechanics (NPC actions or absent-PC actions
  authored by the GM, flowing through normal pipeline)
- Combatant spawn/despawn mid-session via Tier 3 GMOverride; spawning in
  an active segment skips the immediate phase
- Serialization: to_dict (JSON-safe with __type__ discriminator) and
  from_dict (type-dispatched, subclass-preserving) with round-trip parity
  tests (representative events, every CombatEvent subclass, hypothesis
  property test on Combatant, complex Scene, Vehicle with passengers,
  Unit with morale Enum)

### HDC round-trip compatibility
- Vehicle, ObjectCombatant carry HDC-source-preserving fields for Plan 3
  import/export. Vehicle's field shape mirrors HDC vehicle XML (NAME,
  SIZE, BODY, DEF, PD, ED, STUN, SPD, DEX, STR, MOVEMENT).

### Fixed
- `from_dict` now skips `init=False` fields (events have init=False `kind`
  Literal) and resolves forward-ref string field types via the type
  registry (handles `Unit.morale -> UnitMorale` enum coercion).

### Tests
- 569 passing (up from 450 at end of Plan 1)
- 96% line coverage across `kirby_combat/`
- All new subsystems >85% (most >93%)

## 0.2.0 — 2026-04-25

Phase 2 Plan 1 (engine foundation). RAW-verified against the Codex 6E
corpus; see `feat:` and `fix:` commits for per-rule citations.

### Added
- `CombatSession` state machine with per-action event log and rewind
- `DiceRoller` protocol + `RandomRoller` (default) + `FakeRoller` (tests)
- SPD chart + Timeline with DEX/EGO-tiebroken acting order
- Reactive defenses: Dodge, Block, Abort
- Tactical modifiers: Haymaker, Set, Brace, Dive for Cover, Pulling Punch, Held Action
- Movement base + Running, Leaping, Flight, Swimming, Teleportation, Tunneling
- Move-By, Move-Through, Grab, Throw
- Multiple Attack, Sweep, Rapid Fire, Autofire, Area of Effect
- Scene data model (3D geometry, terrain, walls, hazards)
- Falling with support check, 1d6/2m formula, landing on intermediate surfaces
- Cover resolution from walls + surfaces
- Line-of-sight gating for ranged attacks (with Indirect carve-out)
- Hazard triggers and environmental events
- Recovery (Phase 12, post-12, Full Recovery)
- Adjustment powers: Aid, Drain, Transfer, Suppress, Absorption with fade
- Entangle + casual/full STR escape
- Flash + per-phase sense-group recovery
- Persistent-effect derivation in `session/effects.py` (Adjustment / Entangle / Flash)
- Martial Arts with the 6E maneuver table (16 entries from 6E2 p93)
- Trigger power activation (event predicate + charges + recharge)
- Held Action release polish (predicate-driven release, in-place resolution, next-phase expiry)
- AoE + Scene integration (wall-blocking, Indirect bypass, hazard-along-path triggers)

### Changed
- Dice rolling: engine now rolls by default via `DiceRoller` protocol;
  tests inject `FakeRoller`. Reverses Phase 1 Decision #4.

### Fixed (RAW alignment per Codex audit, 2026-04-25)
- Killing Attack STUN multiplier corrected from 1d6 to ½d6 per 6E2 p100
- Knockback formula rewritten per 6E2 p116-118 (2d6 vs BODY, KB resistance
  on meters, surface-aware impact damage)
- Move-By damage uses (STR/2) + (vel/10)d6 per 6E2 p72
- Move-By/Through attacker self-damage fractions (1/3, 1/2, full) per 6E2 p72
- Block resolves vs attacker's OCV (not opposed margin) per 6E2 p59
- Autofire: single-target one-roll-margin/2-hits + multi-target line penalty
  per 6E2 p44
- Grab requires Attack Roll at -1 OCV per 6E2 p67
- Pulling A Punch: -1 OCV per 5 DCs pulled, halves BODY only per 6E2 p89
- Throw distance via 6E1 STR/THROWING TABLE
- Dive for Cover: ½ DCV prone at destination per 6E2 p87, with -1/2m
  distance penalty
- Brace: +2 OCV that only offsets Range Modifier per 6E2 p62
- Body Shot OCV penalty -1 per 6E1 p465
- Cover OCV mapping per 6E2 p45 §BEHIND COVER MODIFIERS (6 buckets)
- Flash Ranged attacks at 0 OCV per 6E2 p127
- Move-Through OCV divisor /10 in 6E (was 5E /5)
- Entangle modifiers: 0 DCV / ½ OCV per Dorman/6E2 (not -2 each)

### Tests
- 450 passing (up from 107 at end of Phase 1)
- 96% coverage on `session/`, `scene/`, `resolution/` combined

### Unchanged
- Phase 1 attack pipeline (to-hit, damage, defense, knockback, status). The
  107 Phase-1 tests remain green throughout the Phase 2 work.

## 0.1.0 — Phase 1
Initial attack resolution engine.
