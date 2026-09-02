# World Engine 5.2.0 build report

**Release:** 5.2.0  
**Database schema:** 24 (unchanged)  
**Desktop projection:** WE-DESKTOP-5.1.0 (unchanged)  
**Package target:** `world_engine_v5_2_0_SESSION_ACTION_TIME_WINDOWS_FULL.zip`

## Implemented scope

The release integrates two bounded changes: server-authored elapsed time for confined player turns, and a Companion shell centered on one continuous Session feed. The timing policy publishes baselines, accepts bounded integer estimates, resolves travel from canonical multi-hop routes, advances simulation exactly once, and records an applied/skipped/recovery ledger. The UI presents Map, Character, Journal, Settings, and Forge as overlays while dialogue and combat remain Session context.

The public boundaries do not move: schema 24, five GPT Actions, WEGEN-2.0, and `WE-DESKTOP-5.1.0` are retained. The Companion bridge remains allowlisted; UI layout changes do not grant filesystem, database, credential, hidden-state, or arbitrary method access.

## Desktop design and hardening

- One central Session chronicle replaces subsystem tabs. Dialogue is narration in that chronicle and Combat appears inline only while the authoritative projection reports an encounter.
- Map, Character, Journal, Settings, and Forge are modal workspaces. Character is not repeated in the persistent Context drawer.
- Scene and map art are deterministic, local, and decorative. The SVG overlay continues to label only projected known locations and canonical links.
- Settings owns offline procedural music, GPT Actions setup, and the Forge entry. The music engine schedules distinct pad, bass, melody, and rhythm voices only after an explicit Play gesture.
- GPT setup exposes three fixed actions: diagnose, copy the bounded public URL, and copy the canonical generated Action schema. A >20 KB regression proves the real schema no longer hits the former 12 KB choice-text limit. The arbitrary Python `copy_text` bridge and any API-key copy action are absent.
- Forge scales from the 760×560 minimum through the 1320×840 desktop and scrolls internally without hiding its gate controls.

A bounded Windows WebView2 probe opened Settings with a trusted click, observed six scheduled voices in a running AudioContext, paused to a suspended state, and verified window/server cleanup. Disposable 1320×840 screenshots were also inspected. These development probes do not replace the final source and clean-extract package gates or prove physical speaker output.

## Recovery model

Each action-time plan is digested before execution. Checkpoints distinguish action committed/time pending, time committed/verification pending, and completed intent states. If action mutation succeeds but its automatic time charge fails, the turn reports `partial_failed`, blocks idempotent re-execution, and emits `ACTION_TIME_ADMIN_REPAIR_REQUIRED` with the remaining minutes. A pre-existing pending turn returns `PENDING_TURN_RECONCILIATION_REQUIRED`; the operator must compare persisted action state, world time, the plan digest, and the checkpoint before repairing or closing the record.

## Context receipt

The packaged 5.1.1 patch-2 context receipt supports only these claims: compiler capacity, candidate/character coverage, determinism, exact character accounting, confidentiality canaries, and measured compile latency. Its qualified 60,000-character cases fit all authorized candidates and exclude private player canaries. It does not establish prose quality, story quality, or hosted-model recall.

## Verification ledger

| Gate | Status |
| --- | --- |
| Focused release contract tests | **PENDING final coordinated run** |
| Full source pytest suite | **PENDING** |
| Static five-Action audit | **PENDING** |
| v5.2 release verifier | **PENDING** |
| Narrative audit | **PENDING** |
| Windows ZIP membership and duplicate-path audit | **PENDING** |
| Clean-extracted full verification | **PENDING** |
| Final commit, critical-file hashes, and ZIP SHA-256 | **PENDING** |

The earlier development baseline is not substituted for these release gates. Final evidence belongs only in `WORLD_ENGINE_V520_HANDOFF.json` emitted from a clean, stable worktree by `scripts/package_v520.py`.
