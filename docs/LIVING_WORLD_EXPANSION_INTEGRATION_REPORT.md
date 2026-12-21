# Living-world expansion integration checkpoint

Date: 2026-09-06. Development source after CUSTOM SETTING HOTFIX2; not a qualified release ZIP.

## Implemented

- **Infrastructure:** authority-scoped road proposals, exact currency/material/labor commitments, elapsed Politics projects and transactional completion into spatial routes, movement links and Economy routes. Existing atlas places are reused; no terrain regeneration or invented travel distances.
- **Polities:** eligible existing factions can establish governments through Organization. Strategic adapters use existing Politics mobilization, deployment, lawful-war and raid-planning operations. Current leadership and government-role membership govern authority; original founders need not stay alive or local forever.
- **Item production:** schema 30 installs bounded, persistent stock-target policies for explicitly authored NPC-owned producers. Economy owns recipe inputs/outputs and effective-time rate changes. Normal simulation schedules decisions; unrelated producers are not settled by a targeted rate change.
- **New games:** civilization/item profile 1.1 activates supported behavior during normal validated promotion. Provisioning stations are bounded to eligible inhabited places, and their initial ingredients are debited from existing local stock. Local-market input-restock policies spend only available canonical funds at execution.
- **Save compatibility:** literal profile 1.0 inputs stay supported. Opening an existing or unprofiled save adds schema support, not new autonomous policies. Public bootstrap retries preserve the original promoted profile rather than silently upgrading it. Changing the item enable/disable choice remains a conflict.

No new public endpoint, caller-authored damage authority, geography-pack prerequisite, second inventory ledger or second simulation clock was added.

## Concrete scenario outcomes

The representative generated scenario uses seed `probe`, three locations, two factions, four NPCs per faction, six resources and one quest. Generation, validation, one-day dry run and promotion use production entrypoints.

At the first day boundary, the test observes a real active road project with positive reserved currency, inventory and labor; an active polity with constituent memberships; and started item production. By day 30, the road project is completed and one new `civroad:` spatial route exists, alongside normal settlement construction. Foreign-key checks remain clean.

Other tests cover one-week and one-month generated civilization advances, public custom-setting setup, save-slot resume, old-profile retry, successor leadership, resource denial, rollback and replay. These are automated engine scenarios, **not an LLM-narrated playthrough** or a claim to test every game system.

## Defects caught during integration

- A targeted production-rate change could settle unrelated producers; settlement is now scoped to the managed producer.
- The public bootstrap path hardcoded item profile 1.0; it now uses the current factory while preserving older retries.
- New treasury preparation needed actual authored territorial authority, not merely a leader residing in a settlement; funding is now control-bound and conserved.
- Infrastructure commitments needed exact identity, amounts and untouched escrow state, rather than merely three positive reserved rows.
- Government-role labels needed current canonical leadership/membership checks, without freezing authority to original founders.
- Incremental road validation incorrectly reused initial empty-development-site assumptions after legitimate construction. Completed construction provenance distinguishes real occupancy from forged map changes.
- A further lifecycle probe confirmed that a closed business can leave its building physically intact. Spatial validation now checks the completed-project receipt and exact surviving physical-tile binding, not mutable business activity/operator state. Missing, destroyed or mismatched construction remains rejected.

## Retained verification evidence

Workspace-relative evidence paths below refer to `deliverables/` beside the `work/` folder, not an upstream CI service.

| Run | Result | Evidence |
| --- | --- | --- |
| Independent item integration and adjacent policies/logistics/maintenance | 32 passed, 41.12 seconds | `deliverables/living_expansion_root_01/item_independent` |
| Public bootstrap, custom settings and dependency-free startup imports | 28 passed, 42.24 seconds; one upstream Starlette deprecation warning | `deliverables/living_expansion_root_01/bootstrap_integration` |
| Combined runtime, profile compatibility, government/road/item behavior, week/month scenarios | 48 passed, 140.47 seconds; one upstream Starlette deprecation warning | `deliverables/living_expansion_root_01/combined_runtime` |
| Independent infrastructure/polity owner and adjacent legacy checks | 51 passed | `deliverables/civ_integration_review_02/final_owned_legacy` |
| Final closed-business/road-completion regression, independently rerun | 1 passed, 56.74 seconds | `deliverables/living_expansion_root_01/lifecycle_final` |
| Final lifecycle amendment affected integration checks | 25 passed, 97.78 seconds | `deliverables/civ_integration_review_02/closed_service_affected2` |

These suites overlap; do not add their counts into a unique-test total. The 48-test checkpoint preceded the final lifecycle amendment and was bound to unchanged hashes for 12 selected core files in `deliverables/living_expansion_root_01/graph_final/snapshot.json`. The final source snapshot is `deliverables/living_expansion_root_01/graph_lifecycle_final/snapshot.json`: 13 selected files, 817 nodes, 2,975 edges, zero semantic LLM calls. Its spatial hash is `54b1f59deda785ac41d0ef3f29529774c62c793d407799e1668470d9631bdef8`, matching the frozen lifecycle fix. Structural graphs are not proof of runtime behavior; retain the separate test receipts above.

The schema-30 verifier alignment passed its affected tests. One release identity gate remains blocked: it still requires exactly 7,995 instruction bytes, while current HOTFIX2 instructions measure 7,980. Changing that gate requires the user's requested approval; it has not been bypassed. The existing 8,000-byte limit, active-version checks and source-manifest integrity remain in scope.

Bastion Hermes ran through the governed Sol host and executed native capability discovery. Its verification adapter attempts produced no engineering receipt. Canonical task `task-07944dea03b94727` remains UNRESOLVED/UNKNOWN; this is reported separately from direct engine test evidence.

## Remaining scope and release boundaries

- Roads currently connect existing places. Tunnels, new settlement creation/annexation and incremental founding geography remain unfinished.
- Generated polity defaults enable government founding, not automatic warfare. Military decisions require explicit authored policy/resources; autonomous battle resolution is not invented.
- Producer-clock stations are unattended processes, not exclusive manual NPC crafting labor. An already-started interval can settle at the next boundary before an unavailable actor's controller stops further work.
- Arbitrary creature behavior, faction combat loadouts, general storage strategy, explicit player delegation and open-ended invention are not completed by this checkpoint.
- No full-source-suite rerun or clean-extracted feature-release qualification is claimed. Live Windows double-click startup, GUI, tunnels and ChatGPT service connectivity remain unverified for this development update.
- True multi-process concurrent mutation remains unverified; transactional rollback and scheduler chunking were exercised in-process.
- Existing player saves were not edited by the test fixtures. No new release ZIP was published or substituted for the last delivered HOTFIX2 artifact.

Next: resolve the release-checker approval and update strict package inventory for the new modules/tests before release qualification. Continue unfinished expansion lanes from the continuation ledger rather than rebuilding already implemented systems.
