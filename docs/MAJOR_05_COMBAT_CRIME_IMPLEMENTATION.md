# Major 05 — Combat, Crime, and Consequences

Implementation and focused qualification note, 2026-09-16. The narrow canonical
damage-to-allegation seam is qualified with disposable databases; general combat
lawfulness and the broader combat/crime category are not claimed complete.

## Largest missing connection

Canonical Rules damage already persists NPC HP and death, and the existing
`crimes` ledger, witness/report flow, Justice intake, and player Justice case
workflow already exist. The missing connection was an authorized and lawful way
to classify a particular persisted combat outcome as an allegation. Damage alone
cannot supply that classification: lawful combat and self-defense would otherwise
become crimes.

## Implemented in `world_engine/justice.py`

- Added `justice_violence_reporting_policies`, installed by the existing
  `JusticeKernel.install_schema_db` path. Existing saves have no row and therefore
  remain default-off.
- Added the trusted-only
  `configure_violence_reporting_policy` Justice operation. Its exact policy must
  explicitly enable reporting and select protected NPCs by ID, faction, or the
  explicit `protect_all_npcs` switch. NPC and faction exclusion lists always win.
  Severity and evidence confidence are authored policy values, not player input.
- Added `record_combat_outcome_db`, a transaction-local adapter from one canonical
  Rules damage receipt to the existing `crimes` ledger. It accepts only an
  authenticated public character actor, an NPC victim, positive applied damage,
  persisted matching HP/death state, a closed server source kind, and a protected
  victim in the actor's jurisdiction.
- A surviving victim may witness their own assault. Other witnesses must be
  living, co-located actors explicitly listed as participants in the same combat.
  Mere location co-presence is never converted into a witness.
- A surviving victim produces `assault`; a newly persisted NPC death produces
  `homicide`. Each individual damage outcome gets a hash-stable crime ID. Exact
  replay returns the existing allegation; conflicting reuse fails closed. A later
  lethal outcome has a different revision/outcome identity and cannot overwrite
  the earlier nonlethal allegation.
- If the jurisdiction also has the existing general Justice policy, the adapter
  attempts the existing single-crime intake. That may open an allegation/case when
  the existing witness and evidence thresholds are met. It does not establish
  guilt, arrest anyone, adjudicate, sentence, or apply custody.
- Public/result metadata contains only the crime ID, offense, severity, fatal flag,
  and replay flag. Witness identities, detection state, and policy internals remain
  in authoritative storage.

## Root-owned Rules wiring (source integrated)

The safe authority source is only `RulesKernel.resolve_activity`, where the
existing `public_actor_kind` / `public_actor_id` validation has already proved
that the controlled public character is the activity actor. It now passes a
private `public_damage_source` mapping into `_apply_damage_db` only for the three
canonical damage calls made for that validated activity. Nested/reaction damage
and all other internal callers omit the mapping.

Use `enumerate(resolved_targets)` so the source identity distinguishes every
individual target outcome, including multi-target activities. A bounded source ID
that cannot exceed engine identifier limits is:

```python
outcome_source_id = "activity-outcome:" + hashlib.sha256(
    f"{activity_id}\x00{revision}\x00{target_index}\x00{target_kind}\x00{target_id}".encode("utf-8")
).hexdigest()
```

The activity supplies that private mapping only for its validated public actor;
the damage helper additionally requires a living NPC with positive original HP
and positive applied damage before invoking Justice. The combined guards are:

- `public_actor_kind == actor_kind == "character"`;
- `public_actor_id == actor_id`;
- `target_kind == "npc"`;
- the canonical damage receipt has positive `applied_total`.

The mapping carries the source ID above and validated public actor identity.
The helper supplies its actual victim and the fixed `source_kind="rule_activity"`.
`_apply_damage_db` now calls the
adapter after HP/death/concentration persistence but immediately before firing
`after_damage` and `on_death` reactions. At that point its exact damage receipt and
the persisted NPC state agree; a later reaction may canonically heal or revive the
victim without invalidating or rolling back the earlier damage-time allegation.
It returns the adapter result as `justice_allegation` in the damage receipt so the
outer target result and existing `rule_activity` event serialize it normally.

The Justice adapter checks an absent/disabled/nonmatching reporting policy before
interpreting the receipt or requiring a post-damage state. Thus existing opt-out
saves remain a strict no-op even if later reactions legitimately change HP or
status. An admitted NPC receipt must start above zero HP; fatal classification
requires that this damage transition persisted zero HP and death at the hook.

Do not hook arbitrary internal Rules resolutions, NPC retaliation, or
`WorldEngine.resolve_attack`. The legacy `rules.attack` router branch is not in
the canonical action-contract type set and is removed by
`LEGACY_UNSAFE_PUBLIC_CAPABILITIES`; it is therefore not an authenticated live
public attacker seam. It remains unchanged rather than being mislabeled as a
public vulnerability or used as authority evidence.

## Exact limitations still remaining

- No general lawfulness, self-defense, mutual-duel consent, wartime authority,
  protected-class inheritance, or faction-hostility classifier exists. Trusted
  authors must configure the narrow reporting policy; unconfigured violence stays
  legally neutral.
- The public combat contract is still a character/NPC duel. This work does not add
  multi-party tactics, wildlife behavior, maneuvers, pathfinding, corpse search,
  loot, rescue, possessions transfer, combat-round world-time accrual, or a new
  rules engine.
- A homicide in a two-party duel has no living witness unless another actor was
  explicitly a combat participant. Physical evidence is recorded, but existing
  intake still requires its own detection/report threshold.
- Existing report, investigation, bounty, surrender, settlement, custody, and
  sentence mechanics are reused unchanged and are not newly qualified here.

## Qualification evidence

`tests/test_major_system_base_connections.py` proves that validated public Rules
damage remains legally neutral when no reporting policy exists, that a trusted
protect-all policy creates one assault allegation and one existing Justice case
for a surviving protected victim, and that an explicit NPC exclusion wins over
protect-all. The focused file passed `7 passed in 12.96s`.

Existing public Rules authority and canonical crime-intake coverage passed
`20 passed in 28.07s` for
`tests/test_public_rule_authority.py tests/test_justice_crime_intake.py`.
These runs used only pytest temporary databases; they did not mutate a live save
or exercise a server, tunnel, browser, or MyGPT client.

## Remaining regression cases

Still unqualified here: disabled-policy rows; protected/excluded faction
precedence; no-arbitrary-local-witness proofs beyond the surviving victim case;
unwitnessed and explicitly witnessed homicide; non-damaging and cancelled
outcomes; internal/NPC activity exclusion; multi-target uniqueness; exact helper
replay; nonlethal-then-lethal separation; evidence-threshold variants;
transaction rollback on collision; reopen persistence; existing-save migration;
and cross-campaign isolation.
