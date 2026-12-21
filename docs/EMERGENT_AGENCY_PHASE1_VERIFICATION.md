# Phase 1 Agency activation — implementation and verification

Date: 2026-09-04. Baseline: 5.5.2, commit `46d44adfd4621c0cf701487ccbd99c3cd4e7e393`, schema 26. This is a working-tree development patch, not a new packaged release.

## Outcome

The first implementation slice connects existing structured NPC goals to the existing bounded planner and MOP executor during normal simulation. It does not implement the entire Emergent World manual. The integration decisions, corrected phase order, and explicit unfinished work are recorded in:

- `EMERGENT_LIFE_UPDATE_PLAN.md`
- `docs/EMERGENT_WORLD_GUIDANCE_RECONCILIATION.md`
- `docs/EMERGENT_LIFE_DOMAIN_CONTRACTS.md`
- `docs/EMERGENT_LIFE_GAP_LEDGER.md`

Only `world_engine/agency.py` and `world_engine/simulation.py` change production behavior. Two new test modules cover the slice. No dependency, public Action, save schema, startup, UI, or release-version file was changed.

## Implemented behavior

- Living NPCs with positive HP and an existing active goal can acquire an initial plan automatically. Player characters do not acquire autonomous plans.
- One initial planning attempt and at most one actual plan step per actor per boundary; the existing 256-actor scheduling cap remains.
- Candidate selection decodes at most 32 goals, prioritizing never/least-recently attempted goals, then authored priority and ID. Fairness prevents a permanently hidden 33rd goal.
- Unreachable goals remain active with private reasons and retry intervals of 1, 2, 4, then at most 7 days. Planning-relevant changes permit early retry when examined; unrelated actions/events do not continuously reset backoff.
- Activation metadata preserves unrelated goal metadata. Malformed legacy activation values are covered by regressions.
- Scheduler-created/replanned timestamps use the actual simulation boundary, not the final catch-up time.
- Empty already-satisfied plans settle without claiming a domain step. Terminal old plan digests do not masquerade as newly active plans.
- Simulation counters expose actual plans created, attempts, blocked attempts, and deferrals. Private goal/planning details are not added to public packets.

## Verification status

Final full-source run: **1,011 tests passed, 46 subtests passed, zero failures/errors/skips**, in **979.37 seconds (16 minutes 19 seconds)**. The one warning is a Starlette TestClient/httpx deprecation warning; no dependency was changed as part of this business-logic patch.

Machine-readable evidence: [full-source JUnit result](C:/Users/tombl/Documents/Codex/2026-08-30/we-a/reviews/emergent_life_v1/agency_phase1_source_suite.xml). It contains 1,057 case entries (1,011 tests + 46 subtests), independently checked after process completion. SHA-256: `dada66ec017127a0c49a53b67ce2354375bb0226868bb735d537b81c1b783bf1`.

| Gate, verified from completed evidence | Result |
|---|---|
| New Agency unit cases | 8 passed |
| New independent Agency integration cases | 9 passed |
| Existing full-stack stress module | 7 passed |
| Existing ChatGPT contract-handoff module | 5 passed |
| Existing release lifecycle stress case | Passed |
| Python compilation of changed production/test modules | Passed |
| Static public Action allowlist audit | Five exact operations; passed |
| Reused compatibility verifier | Identity, OpenAPI, runtime/spatial persistence, test-store isolation all passed |

The week/month whole-versus-daily full-stack case completed in 13.165 seconds including its fixture work. The new seven-day Agency equivalence case completed in 4.516 seconds. These timings describe these bounded fixtures only, not arbitrary populated worlds or LLM narration throughput.

Commands use the project's `.venv/Scripts/python.exe` and disposable test databases:

```text
python -m pytest -q -p no:cacheprovider --junitxml=../../reviews/emergent_life_v1/agency_phase1_source_suite.xml
python scripts/static_openapi_surface_audit.py
python scripts/release_verify_v550.py --output-dir ../../reviews/emergent_life_v1/agency_phase1_compatibility
```

The static public Action audit passed: five exact allowlisted operations, no missing/extra/duplicate IDs, checked-in schema IDs match. This static result alone is not a live GPT connectivity test.

The reused compatibility verifier is intentionally still versioned 5.5.2 because release identity was not bumped. Its [summary](C:/Users/tombl/Documents/Codex/2026-08-30/we-a/reviews/emergent_life_v1/agency_phase1_compatibility/WORLD_ENGINE_V552_RELEASE_AUDIT.json) confirms no unresolved OpenAPI references, the eight supported turn modes including bootstrap/campaigns/new_game/resume, schema 26, one persisted atlas/three places/two routes/three local maps, and clean SQLite integrity. This is compatibility evidence for the development patch, not a new release certification.

Independent Sol review added nine integration cases, complemented by eight implementer unit cases. The tests check a generated/promoted NPC's actual MOP receipt and durable effect, player exclusion, dead/zero-HP initial exclusion, one-step and replay limits, blocked-goal recovery, rank-33 fairness, seven-day whole/daily equivalence, campaign isolation, and private diagnostics. Independent review found the zero-HP, irrelevant-opportunity, and capped-goal-starvation defects before the final run.

Existing full-stack seven/thirty-day tests compare whole-period and daily advancement, normalized durable cascade state, nonnegative finite inventory/population, SQLite integrity/foreign keys, and bounded runtime/memory/database size. These are configured headless scheduler scenarios, not a free-form LLM life narrative or proof of as-yet-unbuilt civilization features.

### Superseded runs

An early selected run used the ambient Python installation, which lacked Mapwright: 25 passed and two bootstrap checks failed for that environment reason. Repeating the selection with the project virtual environment passed all 27. An initial full-suite run was deliberately interrupted after the fairness correction landed; it is not counted as a completed verification. The final result must come from the fresh full-source run above.

## Frozen source hashes

SHA-256 of files at the start of final verification:

| File | SHA-256 |
|---|---|
| `world_engine/agency.py` | `b7d8a0401bb9dd096051d73b65fd40b8e4523ba1985fcd3f5daafb8083f0066e` |
| `world_engine/simulation.py` | `ece612ce646b9123b8de8a5ed968ca35e682e142aedfe7b6f6d556c6fea78cd7` |
| `tests/test_emergent_agency_unit.py` | `52e2e84c60067012bfed5443c09ea3906f77b04228bbb742ca1c74aac8a0ba46` |
| `tests/test_emergent_agency_integration.py` | `d620fbf44e1e74b480d091a59a374d1a6006ce7bca5a4584efeec6aaee158585` |

## Limits and next gate

Still open: goal synthesis, dynamic-provider failure isolation, preexisting-plan incapacity handling, elapsed paid work/journeys, operational organizations, demographic reconciliation, incremental construction, condition-generated missions, player observation provenance, and interruption/resume of long activities. See the gap ledger for the precise boundary of each claim.

No new ZIP was produced, no player campaign was created/reset/deleted, and no live deployment was changed. Source tests do not establish fresh graphical Windows interaction or live ChatGPT/ngrok connectivity. Release packaging and clean-extracted qualification are later gates.

Process assurance used the Infinity Gauntlet refresh/boundary/self checks and verification-discipline/multi-agent review gates: pin current source rather than stale donor schema; separate implementation from independent tests; test real mutations and counterexamples; keep incomplete features visible. Optional external Hermes/Gauntlet services were not run or counted as evidence.
