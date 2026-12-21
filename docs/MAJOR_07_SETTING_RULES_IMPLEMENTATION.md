# Major 07 — Optional setting Rules implementation ledger

Status: **bounded importer and central authoring hookup source-integrated and disposable-DB qualified with explicit authored content; no bundled setting pack is claimed**.

## Implemented source path

`world_engine.setting_rules_setup` provides:

- `SETTING_RULES_SETUP_VERSION = "WE-SETTING-RULES-SETUP-1.0"`;
- `normalize_setting_rules_setup(raw)`, a pure, exact-shape content-graph validator;
- `register_setting_rules_setup_db(engine, db, campaign_id, raw, *, revision, world_time)`, an outer-transaction registrar that neither installs schema nor commits.

The optional setup declares bounded Rules objects, their activities, class tracks, complete advancement rows, explicit character-track bindings, explicit educator grants, and exact live teaching offerings. Every authored content/class ID must use the `setup_id.` prefix. When embedded in generated content, the setup ID itself should use that payload's `generated_namespace__` prefix, so all child IDs also satisfy the existing generated-content namespace rule.

Validation completes before the first mutation. It rejects malformed booleans/numbers, duplicate or cross-domain IDs, missing references, incomplete level coverage, incompatible actor Rules versions, non-level-1 or pending/conflicting progression bindings, incapable educators, location/faction mismatches, invalid knowledge/waiver bindings, and content collisions. A zero-price lesson must include an explicit complete authored waiver because canonical Training does not treat zero as implicit permission.

Installation delegates to the existing transaction-bound owners:

- `RulesKernel.define_object_db` and `define_activity_db` for mechanics definitions;
- `RulesKernel.define_advancement_db` for levels 2 through each track's declared supported maximum;
- `RulesKernel.grant_object_db(..., preserve_existing=True)` for explicit level-1 starter and educator ownership;
- `TrainingKernel._save_offering_db` for live educator/location/time/price-authorized teaching.

The importer may bind only `character_progression.class_id` for an existing living level-1 character with no pending entitlement. Fresh authoring may not yet have a progression row; after all other preflight checks succeed, the importer uses `WorldSystemsKernel._progression_db` to initialize that missing row at the owner's level-1 XP floor, then verifies it is neutral before binding. Existing progression rows are never reinitialized. Mode, XP, milestone count, level, and pending state are otherwise preserved. The importer never grants XP, creates a pending level, applies an advancement, invents a class from prose, or exposes raw mechanics to a gameplay caller.

An absent actor-specific Rules profile inherits the campaign Rules configuration through `RulesKernel._profile_db`; its read-only fallback is 2024. Therefore a 2014 setup requires the campaign/profile authority to be configured for 2014 before registration rather than treating profile absence as a special exception.

## Optionality and replay

No setting setup means no changes: classless bootstrap/custom worlds continue to use the existing neutral baseline. This repository still contains no mandatory or bundled class dataset.

The registrar computes a digest over normalized authored content and stores it only as setup provenance. The digest supports collision rejection and idempotent replay; it does not claim the content is official, canonical, licensed, balanced, or correct. Existing rows with different provenance are never overwritten, and existing actor-object ownership is never re-granted or replaced.

## Central integration requirements

The root authoring integration now fulfills these requirements:

1. admit an optional bounded `setting_rules_setups` section and call the pure normalizer during validation;
2. for generated payloads, require each `setup_id` to start with `generated_namespace__`;
3. call the registrar inside the existing promotion transaction only after the campaign, character, NPC, location, faction, and knowledge rows exist and WorldSystems/Rules/Training schemas are installed; an individual fresh character progression row may still be absent and will be owner-initialized;
4. include the section in authoring counts and the existing full-payload staged-content digest and replay identity;
5. omit the call entirely when the section is absent.

The new section is capped at one setup. Validation additionally checks campaign/
batch references and actor canon locks. Registration runs at the end of record
promotion, after generated NPC and character starter mechanics. The existing
progression owner initializes a missing level-1 progression row without changing
existing saves or awarding extra XP.

## Exact remaining scope

No authored setting Rules pack or default class track is supplied here. The importer also does not add public XP awards, free levels, class selection during play, multiclassing, subclass/feature choices, spell preparation, retraining, respecialization, or a general mechanics editor. Existing progression eligibility, advancement application, activity execution, teaching settlement, and public action authority remain with their current domain owners.

Focused evidence: `tests/test_setting_rules_setup_integration.py` passed against a disposable generated world. It verifies generated authoring validation, a one-day scratch dry run, real promotion, owner-initialized neutral level-1 progression, track binding, starter and educator grants, public execution of an authored activity, public waived teaching plus elapsed completion, an earned 300-XP pending entitlement, and public application of the authored level-2 advancement. This fixture is deliberately tiny and fictional; it is not a bundled class dataset or evidence for the broader features listed above. No live save, browser, full suite, compile, lint, balance review, or complete setting play qualification was run.
