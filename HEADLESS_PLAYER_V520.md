# World Engine 5.2.0 headless player

World Engine 5.2.0 retains the 5.1.1 process-oriented headless adapter and adds a standardized server-authored action-time contract. A human operator, Codex, or another LLM controller may create a disposable generated campaign, read one bounded JSON observation, submit player text plus normalized intents, and repeat without browser or desktop access.

The boundary remains split:

- `new` is controller/setup authority. It creates the explicit session directory, generates and validates a deterministic WEGEN-2.0 world, promotes it, and plants private confidentiality canaries.
- `observe` and `act` are confined player authority. They expose a closed player projection and positive intent allowlist, never raw SQLite, files, world truth, NPC cognition, authoring/admin methods, context packets, or private validation.

## Quick start

Use the package interpreter when available. The session path is always explicit.

```powershell
.\.venv\Scripts\python.exe scripts\headless_player_v511.py new `
  --session-dir C:\Temp\world-engine-headless-demo `
  --seed my-demo-world
```

Then submit the observed revision, a fresh idempotency key, player text, and one to 20 normalized intents:

```powershell
.\.venv\Scripts\python.exe scripts\headless_player_v511.py act `
  --session-dir C:\Temp\world-engine-headless-demo `
  --text "I follow the road toward the next settlement." `
  --intent-json '{"type":"move","parameters":{"destination":"headless__location_02"},"estimated_minutes":90}' `
  --expected-revision REVISION `
  --idempotency-key player-turn-001
```

Read current state without consuming world time:

```powershell
.\.venv\Scripts\python.exe scripts\headless_player_v511.py observe `
  --session-dir C:\Temp\world-engine-headless-demo
```

Retrying the identical action with the same key returns its receipt without applying it twice. Reusing a key for a different request is rejected. A stale revision fails with `REVISION_CONFLICT`; observe again before choosing a new action.

## Time policy contract

Every response advertises `allowed_intents.time_policy`. The intent-level field is `estimated_minutes`, an optional integer routing estimate. Omit it to accept the server baseline. Values outside the advertised action or route bounds reject before mutation.

- Checks default to 5 minutes (1..60), dialogue/interact to 5 (1..30), environment changes to 10 (1..60), buy/sell to 10 (2..120), and `rules.resolve_activity` to 1 (1..60).
- `advance_time` requires `parameters.minutes` from 0..1,440 and always simulates. Player weather, season, or simulation overrides are ignored.
- Rest is kernel-owned: short rest is 60 minutes and long rest is 480 minutes. Do not send `estimated_minutes`; the router verifies the kernel advanced exactly once.
- Read-only inspection and non-mutating capability variants take zero canonical world time.
- In active combat, the round clock owns time. Automatic world-time charges are suppressed; waiting and world travel are denied.

Travel uses the authoritative location graph, not model-authored distance. The default is `ceil(sum(canonical travel_hours) * 60)`, including every hop in a multi-hop route. A supplied estimate must be within the advertised 0.5x..1.5x route band. Ordered moves plan from their canonical intermediate locations; if an earlier optional/dependent move is skipped, a later independent route is recalculated from actual state.

The whole turn is bounded to 20 intents and 43,200 planned minutes (30 days). Exceeding either limit rejects the turn before player mutation. The 30-day aggregate cap does not enlarge the explicit-wait cap.

## Success, failure, and simulation

Automatic elapsed time is applied only after the associated capability returns and always calls the canonical simulation path. A completed mechanical attempt consumes its planned time even when its roll/outcome is unsuccessful. PBEM-rejected actions, dependency/success-condition skips, or actions that raise before completion consume no automatic time. The public ledger reports planned and applied minutes, basis, status, before/after world time, aggregate totals, and any recovery requirement.

## Partial-commit recovery

Action mutation and automatic world-time advancement cannot be one SQLite transaction across every existing capability. The router therefore persists checkpoints around the seam:

1. `action_committed_time_pending` means the action result exists and the time charge has not yet been verified.
2. `time_committed_verification_pending` means world time advanced but final ledger verification may not have completed.
3. `intent_complete` means the step ledger is finalized.

If action mutation commits but the time charge fails, the response is `partial_failed` / `failed_time_commit`, reports `ACTION_TIME_COMMIT_FAILED`, and includes `ACTION_TIME_ADMIN_REPAIR_REQUIRED` with `minutes_remaining` and the plan digest. Exact retries are returned with `retry_blocked`; they are never re-executed automatically.

If a persisted turn is still pending after interruption, the adapter returns `pending_recovery` with `PENDING_TURN_RECONCILIATION_REQUIRED`. The operator must inspect the persisted checkpoint, action result/state, world-time delta, and plan digest, then reconcile the record administratively. Never tell a player model to invent or repeat the missing charge.

## Capability and confidentiality boundary

Give an untrusted player model only the `observe`/`act` broker for one fixed session directory. Do not grant imports, SQLite, general filesystem access, or `new`. The adapter is a disclosure/capability boundary, not an OS sandbox; use a container or OS sandbox if the model could otherwise read the session database.

Output remains one JSON object capped at 64,000 characters, projected through an allowlist, scanned for private canaries, revision-bound, idempotent, and serialized with a cross-process lock.

## Qualification status

The focused action-time tests live in `tests/test_v520_action_time.py`. Final 5.2.0 source-suite and clean-extracted package evidence are **pending** and must be recorded by `scripts/package_v520.py`; this guide makes no final pass-count or artifact-hash claim.
