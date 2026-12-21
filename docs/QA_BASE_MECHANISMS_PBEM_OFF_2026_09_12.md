# Base-mechanism QA after disabling PBEM

Status: this bounded repair batch is deployed and live-verified. This is not release qualification or completion of the 158-item player-life inventory.

## Live MyGPT evidence

Isolated campaign: `codex_social_qa_2026_09_12_b`; character: `codex_social_qa_b__character_start`. Existing save was retained. PBEM policy was reported disabled; public action boundary remained enabled.

1. **PASS — discover, perform and verify paid work.** `work_offers` exposed the local 480-minute / 1 gp posting. `work_shift` completed it and paid automatically. Revision 23→26; clock 1492-01-01 16:48→1492-01-02 00:48 UTC; balance 72.8821635→73.8821635 gp. `get_work_shift` confirmed completed/paid with no additional time or revision. No separate payment claim was invented. Independent read-only DB inspection confirmed revision/time and the employment payment event.
2. **PASS — item gift transfer and separate dialogue time.** One Travel Provisions unit was given to local Hesta. Actor inventory 2→1; gift took one minute, revision 26→28. Subsequent dialogue took five minutes, revision 28→30. Recipient post-inventory was 3 units; recipient pre-inventory was not independently captured.
3. **FIXED AND LIVE-RETESTED — persistent social consequence.** Hesta→Mara relationship stayed zero after the first gift and dialogue. The repaired existing-gift path now returns `outcome=appreciated`, `relationship_effect=warmer`; a new one-unit gift changed Mara's provisions 1→0 and persisted Hesta→Mara affection 0→1. Gift time 00:54→00:55, revision 30→32; subsequent dialogue 00:55→01:00, revision 32→34. Independent read-only DB inspection confirmed the directed relationship row. This is gratitude, not recruitment, romance, friendship status, or a full social simulation.
4. **FIXED AND LIVE-RETESTED — combat wait partial mutation.** An isolated regression demonstrated a positive wait creating a completed activity and advancing five minutes before `ACTION_TIME_LEDGER_MISMATCH`, leaving combat active. The ActivityKernel now rejects a participating character's positive wait before mutation, independently of PBEM. In the real combat QA save, one five-minute wait returned `ACTIVITY_WAIT_NOT_ALLOWED_IN_COMBAT`, stage `feasibility`, with revision 15→15, clock unchanged at 1492-01-01 08:00 UTC, HP 10/12, positions unchanged and round 4 still Tarin's turn. Independent DB read confirmed clock/revision/combat state. Zero-minute cancellation and matching historical activity replay remain available; unrelated actors' combat does not block waiting.

Story-first prose and a following options list were present for the job result. Images were not exercised in this batch.

## Isolated checks

Parent independently reran `tests/test_pbem_off_gameplay_chains.py`: **4 passed in 13.41 seconds**. Coverage: public dialogue → timed movement → quote/purchase → wait → reopened context; server-derived skill check; unavailable target rejection; public-only capability catalog.

## Scope and tools

The existing graph was read as a navigation aid, not runtime evidence. Its CLI failed with a local launcher error, so bounded graph adjacency was inspected directly. Source was checked for each implementation decision. Repository Librarian doctor reported `LIB-CATALOG-EMPTY`; no authenticated repository-wide completeness claim is made.

House/property workflows, wildlife/foraging, broad relationship/organization actions, and image qualification remain separate unfinished work; they are not marked passed by this report.

## Implemented mechanics and limits

- Activity guard runs in the provider's write transaction before activity creation or world advance. The canonical wait schema documents the combat restriction.
- Gift transfer, directed relationship update and relationship event share the existing transaction/revision. Gratitude adds one affection point at most once per NPC/player pair per 24 world-hours, capped at 100. An affection value at or below -25 remains guarded; it does not block the existing item transfer. Existing trust/fear/respect and notes are preserved.
- This is a gesture-based effect, not value-scaled. Fractional gifts can receive the same once-daily effect; balance against low-cost daily gifting is a known design limitation, not a claim of exploit-proof social simulation.
- Parent independent combined gift/combat test run: **14 passed in 19.27 seconds**, including injected rollback, replay, cooldown, unavailable targets, no-write combat rejection, and unrelated-combat scope. The earlier four gameplay-chain checks are separate; no broad suite is claimed.
- Deployed only `activities.py`, `player_interactions.py` and `action_contracts.py` into the installed copy. Code/database backups retained under workspace `deliverables/live_base_mechanisms_01`; no campaign repairs/resets, integrity OK, zero foreign-key violations. Restart authenticated successfully with the unchanged connection key. Live capabilities still report PBEM disabled.

## Final checks

- Parent ran the final focused set together: `python -m pytest tests/test_pbem_off_gameplay_chains.py tests/test_player_gift_relationship.py tests/test_pbem_off_combat_invariants.py -q` → **18 passed in 31.27 seconds**. This includes fresh-WorldEngine persistence checks, not just an in-memory context refresh.
- MyGPT replayed the exact repaired gift request and original key. Original/replayed ID: `turn_pbem22_a270a14ef13dfa57c7142a0f`; `idempotent_replay=true`. Current invocation revision 34→34, clock 01:00→01:00; provisions remained zero, affection remained one, and only one gift-gratitude event appeared. Historical gift receipt values were not mistaken for new mutation.
- Live browser conversations remain available for continuing QA. No new save, reset, production campaign mutation, broad suite, stress qualification, or qualified release ZIP is claimed by this batch.
