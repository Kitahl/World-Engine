# Setting Rules Setup Bridge — 2026-09-15

## Decision

Do **not** bind the stock generated character to a class merely from
`player_concept`, `magic`, a setting name, or a caller-supplied XP/level/power
document. The current public advancement adapter is correctly fail-closed; the
missing prerequisite is authored setting-rules content, not another progression
mechanic.

The smallest safe bridge is a validated, trusted **setting Rules pack import in
the bootstrap authoring transaction**, followed by an exact binding to a class
track declared by that pack. A class selector by itself is not a stock-new-game
fix: this repository currently ships no complete class track for it to select.
Teaching remains a separate content path and must only materialize offerings
whose educator, location, object, time, and price are authored and verifiable.

Root scope clarification: this must NOT become another required canonical,
hash-pinned setting gate. Any custom/fan-fiction world must retain ordinary
bootstrap/play without a registered mechanics pack. The optional pack is typed
mechanical content accepted through the trusted setup/authoring transaction,
including newly authored setting content, not a compulsory external database
or curated setting allowlist. A digest binds what was staged to what is promoted;
it is not evidence that a setting is official, licensed, canonical or correct.
Gameplay callers still cannot grant themselves levels or edit mechanics after
setup through ordinary player actions.

No source code was changed for this investigation.

## Evidence boundary

Repository Librarian `doctor` returned `OK` at commit
`542963cb10494e1694af03861b35594365df84a4`. The context snapshot is
`sha256:09877c0fc9dc1d8db71a366caaee6b6b8836bf532a90d708122bfd9b507e1268`.
Relevant catalog entities were
`librarian:system:world-engine/runtime-action-routing` and
`librarian:system:world-engine/living-simulation`; both are coarse catalog
references with `authority_class: NONE`, not proof of dirty-source behavior.

The existing Graphify graph was queried to locate candidate seams. It is older
than the current uncommitted source, so every statement below was checked in the
live files. No database/save, credential, endpoint, or tunnel was accessed.

## What exists now

### Default generated character

- Public bootstrap is the explicit generate → stage → validate → dry-run →
  promote chain in [`app.py`](../app.py#L2614). Its request accepts setting prose,
  a character concept, and ancestry, but no trusted mechanics/pack selector in
  [`CampaignBootstrapRequest`](../app.py#L865).
- The generator writes a level-1 character with
  `notes.mechanical_baseline = "classless"`; concept and ancestry remain identity
  notes, not Rules authority ([`procedural.py`](../world_engine/procedural.py#L1263)).
- Character creation initializes `character_progression` in XP mode at the
  level floor with `class_id = NULL`, `pending_level = NULL`, and no milestone
  ([`engine.py`](../world_engine/engine.py#L1570)).
- Promotion installs one deterministic, actor-owned Rules object, **Basic
  Adventurer Training**, and one activity, **Basic Strike**
  ([`rules.py`](../world_engine/rules.py#L243), called from
  [`authoring.py`](../world_engine/authoring.py#L2837)). This is a neutral combat
  baseline, not a class track. It creates no `rule_advancements` rows.

### Existing progression plumbing

- `RulesKernel.define_object`, `define_activity`, `grant_object_db`, and
  `define_advancement` already own the campaign-local Rules tables
  ([`rules.py`](../world_engine/rules.py#L698),
  [`rules.py`](../world_engine/rules.py#L719),
  [`rules.py`](../world_engine/rules.py#L763),
  [`rules.py`](../world_engine/rules.py#L888)).
- `rule_advancements` is keyed by campaign and authored class/level/rules
  version. Advancement grants may reference existing Rules objects and define
  bounded resources ([`rules.py`](../world_engine/rules.py#L183)).
- `WorldSystemsKernel` already computes XP thresholds, records earned pending
  levels, and stores a progression `class_id`; `set_progression` is a trusted
  mutation, not a public setup contract
  ([`world_systems.py`](../world_engine/world_systems.py#L393)).
- `PlayerAdvancementKernel` derives the exact next level, class, pending
  entitlement, active rules version, grants, resources, and activities. It
  returns `progression_class_not_configured` or `advancement_not_authored`
  rather than inventing an outcome ([`player_advancement.py`](../world_engine/player_advancement.py#L334)).
  `advance` accepts no caller-provided class, level, XP, grant, resource, or
  activity ([`player_advancement.py`](../world_engine/player_advancement.py#L719)).
- `RulesKernel.apply_advancement_db` requires exactly current level + 1, an
  earned pending entitlement, class consistency, and compatible authored rows
  before it mutates anything ([`rules.py`](../world_engine/rules.py#L2173)).
- Optional institution mission metadata can award an authored integer XP amount
  once on successful canonical settlement. It snapshots eligibility and ignores
  XP if the character later uses milestone mode
  ([`mission_progression_rewards.py`](../world_engine/mission_progression_rewards.py#L13)).
  This is an earning path, not setup content.

### Existing teaching plumbing

- `TrainingKernel._save_offering_db` already takes exact authored inputs:
  `educator_id`, `location_id`, `rule_object_id`, required/session minutes,
  currency, price, optional provider faction/knowledge fact, and an explicit
  waiver policy ([`training.py`](../world_engine/training.py#L381)).
- It verifies that the live educator is at the location, the optional faction
  backs that educator, the Rules object exists, and the educator already owns
  the object ([`training.py`](../world_engine/training.py#L323)).
- Completion atomically settles reserved payment and uses
  `RulesKernel.grant_object_db(..., source="institution_teaching")`; it does not
  award XP or choose a class ([`training.py`](../world_engine/training.py#L1170)).
- Public institution actions only discover/start/cancel/get already-authored
  offerings. They do not author them ([`public_institutions.py`](../world_engine/public_institutions.py#L35)).

## What is actually missing

1. **No production class track is shipped or installed by bootstrap.** The only
   source call to `define_advancement` is the method/dispatch itself. The
   `fighter` level-6 example in `tests/test_rules_kernel.py` is a test fixture,
   not product data.
2. **The bundled demo is not a pack suitable for bootstrap.**
   [`scripts/seed_rules_demo.py`](../scripts/seed_rules_demo.py#L1) installs three
   original demo objects/activities and a reaction into a chosen campaign. It
   defines no class advancement and no teaching offering, and grants its objects
   directly to a hard-coded demo player.
3. **There is no Rules-pack registry, manifest schema, digest-bound loader, or
   transactional pack importer.** The hidden operator `/api/rules/admin` surface
   can issue individual trusted Rules operations, but that is not an atomic
   setting package ([`app.py`](../app.py#L457), [`app.py`](../app.py#L1653)).
4. **Authoring `rules` are simulation rules, not RulesKernel mechanics.** The
   generated allowlist admits `rules`, but promotion writes those rows to
   `sim_rules` ([`authoring.py`](../world_engine/authoring.py#L168),
   [`authoring.py`](../world_engine/authoring.py#L2861)). It does not admit or
   promote `rule_objects`, `rule_activities`, `rule_advancements`, Rules grants,
   or teaching offerings. Generated payloads reject unsupported sections
   ([`authoring.py`](../world_engine/authoring.py#L917)).
5. **There is no production teaching content.** No non-test caller invokes
   `TrainingKernel.save_offering`. Generated service providers are limited to
   market/lodging roles; there is no deterministic educator/mentor role to bind.
6. **A training “definition” is not a separate reusable entity today.** The
   current durable entity is a concrete campaign offering tied to a live NPC and
   location. Therefore a pack cannot safely say “choose the first NPC as teacher”
   or synthesize default time/price/waiver terms.
7. **Level-1 class semantics are not represented by advancement application.**
   `apply_advancement_db` advances only to current + 1. A pack that wants the
   starting character to own level-1 class objects must declare an explicit
   starter grant set; class binding alone must not imply or fabricate it.

## Smallest safe implementation proposal

### 1. Add one trusted, declarative setting-Rules pack boundary

Add a small module such as `world_engine/setting_rules_setup.py` with a closed
normalizer and transaction-bound installer. Do not accept raw mechanics through
the public turn request. `campaign_setup` may carry only exact registered IDs,
for example:

```json
{
  "setting_rules_pack_id": "owner-authored-pack-id",
  "progression_track_id": "pack-declared-class-id"
}
```

`setting_rules_pack_id` must resolve to server-installed, owner-reviewed content
with a stable digest. `progression_track_id` must be a member of that manifest;
it must never be inferred from `player_concept`, setting names, NPC descriptions,
or `magic` prose. If no pack is selected, current classless behavior is preserved.

Minimum manifest content:

- pack ID, schema version, digest, and compatible Rules version(s);
- Rules objects and activities;
- complete advancement rows for each exposed track, including an explicit
  policy for level-1 starter grants (possibly empty);
- optional teaching-offering templates only when every semantic input is
  explicit: owned object, educator binding, location binding, duration, price,
  currency, faction/knowledge requirements, and waiver policy.

The first accepted pack must be authored separately. The current repository has
no dataset that can honestly fill this manifest.

### 2. Import inside the existing authoring transaction

Thread only the two IDs and resolved pack digest through:

- `CampaignBootstrapRequest`, `_existing_bootstrap_result`, request digest, and
  `_BOOTSTRAP_VALIDATION_ROOTS` in `app.py`;
- `WorldEngine.generate_world` / `stage_generated_world` in `engine.py`;
- `ProceduralWorldGenerator.generate` in `procedural.py`, recording the exact
  pack/track/digest in `_generation` and the world bible;
- `AuthoringKernel` validation, dry-run, and `_promote_payload_db` in
  `authoring.py`.

The installer must operate on the caller's existing `db` connection. The current
public `define_object`, `define_activity`, and `define_advancement` methods each
open their own write transaction, so factor transaction-bound DB variants (as
already exists for `grant_object_db`) rather than calling those wrappers from
promotion.

Recommended promotion order in the same transaction:

1. resolve and digest-check the registered pack;
2. install/validate Rules config, objects, activities, and advancements;
3. create the generated character/NPC/location rows using the existing path;
4. validate the selected track against the active Rules version;
5. bind only the generated starting character's `character_progression.class_id`;
6. apply only pack-declared level-1 starter grants, using
   `RulesKernel.grant_object_db` with pack/digest provenance;
7. materialize teaching offerings only when the pack's exact live educator and
   location bindings validate through `TrainingKernel._save_offering_db`;
8. commit with the existing authoring promotion or roll the whole bootstrap back.

### 3. Validation gates (no fallback generation)

Reject before promotion if any of these fail:

- pack ID/digest/schema is unknown or mismatched;
- requested track is not declared by the selected pack;
- active Rules version is incompatible;
- exposed track coverage is incomplete for the pack's declared supported level
  range, or an advancement references a missing Rules object;
- a starter grant is not an installed object declared by the selected track;
- a teaching offering lacks exact duration/price/currency/educator/location data;
- educator is absent, dead/incapable, in another location, not backed by the
  declared faction, or does not own the taught object;
- deterministic IDs collide with non-identical campaign rows;
- an idempotent bootstrap replay selects a different pack, track, or digest.

There must be no fallback class, no nearest-name match, no “first NPC” educator,
no default XP award, no automatic level change, and no generated powers.

### 4. Preserve existing progression authority

Setup may bind a pack-authored class and pack-authored level-1 grants. It must
leave the character at level 1, retain the existing XP floor, and leave
`pending_level = NULL`. Thereafter:

- XP comes from existing earned/reward paths such as canonical mission
  settlement;
- eligibility remains `WorldSystemsKernel` authority;
- the exact next level remains `PlayerAdvancementKernel` authority;
- grants/resources/activities remain `RulesKernel.apply_advancement_db`
  authority;
- teaching grants only the exact authored object in the offering and remains
  distinct from class advancement.

## Bounded ownership / likely files

The bridge can remain narrow if one implementer owns only:

- new `world_engine/setting_rules_setup.py` (manifest validation/import/binding);
- `world_engine/rules.py` only to factor DB-bound definitions from existing
  wrappers;
- `world_engine/authoring.py` for pack validation/dry-run/promotion;
- the `app.py` → `engine.py` → `procedural.py` setup/digest plumbing.

`world_engine/player_advancement.py`,
`world_engine/mission_progression_rewards.py`, and
`world_engine/training.py` should not gain a second XP/level/power system. The
training file needs no change unless a public wrapper for transaction-bound
offering import is desired; its existing `_save_offering_db` is the authority.

## Root choice required before implementation

Choose and author the first real setting-Rules pack (including its level-1 grant
policy and supported level coverage), or explicitly preserve stock classless
bootstrap. Without that content decision, implementation can build only an empty
importer/selector and the default player will still report
`progression_class_not_configured` / `advancement_not_authored` after earning XP.
That is not a completed progression bridge.
