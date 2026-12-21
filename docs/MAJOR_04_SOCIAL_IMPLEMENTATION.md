# Major 04 — NPC and social-life implementation ledger

Status: **bounded source delta implemented and disposable-DB qualified; the social-life category is not claimed complete**.

## Implemented source delta

- A committed local `player.social.interact` attempt now records one closed, bounded entry in the NPC's existing `memory_json` list in the same transaction as its directed relationship change and private event. No second memory store is introduced, and free-form topic text is not used as autonomy authority.
- Companion offers retain their existing version-1 behavior by default. Autonomous refusal/withdrawal exists only for an exact author-opted-in version-2 offer with a version-1 consent policy.
- The accepted policy is snapshotted on the companion contract. Later authoring edits do not silently retrofit an existing agreement, and legacy contracts have no scheduled autonomy review. Review intervals must be whole multiples of 24 hours (24–720) because the existing NPC-life owner runs on canonical daily boundaries.
- The fixed `relationship_need_memory_v1` evaluation reads the NPC-to-character relationship, persisted social/belonging/safety needs, and only closed social-memory markers. Authors choose bounded join/stay thresholds and review cadence; callers never submit a score or decision.
- Recruitment validates current NPC willingness before and after provider-owned elapsed time. Public options expose the authored terms and, when relevant, only a coarse reason band—not raw needs, relationship values, memories, or the private score.
- The existing elapsed-world NPC-life boundary reviews only opted-in accepted contracts. It revalidates the exact contract and living actors, skips combat, and can let the NPC withdraw consent without requiring or compelling a player action.
- Withdrawal releases only the exact paid duty linked through that companion agreement, if still active. It neither cancels unrelated NPC jobs nor transfers/deletes funds, assets, supplies, combat control, or faction authority.

## Trusted authoring seam

Legacy/default offer (unchanged):

```json
{"version":1,"willing":true,"fee":0,"currency_key":"coin"}
```

Explicit autonomy opt-in:

```json
{
  "version": 2,
  "willing": true,
  "fee": 0,
  "currency_key": "coin",
  "autonomy_policy": {
    "version": 1,
    "review_interval_hours": 24,
    "join_min_score": -20,
    "stay_min_score": -40
  }
}
```

The thresholds above are illustrative content, not mandatory defaults. Invalid, extra-keyed, unsupported policy versions, or non-daily review intervals do not become offers.

## Exact remaining social scope

This delta supplies dynamic companion consent consequences; it does not establish a general friendship, rivalry, enmity, romance, marriage, household, dependent, or family lifecycle. The current checklist's broader gaps also remain: negotiated agreements and social debts, letters/messages, jokes and full reconciliation, mentorship/betrayal loops, NPC-initiated requests beyond this withdrawal boundary, employer dismissal, group social scenes, and generalized multi-actor party tactics. Existing dialogue, relationship, agency, memory, employment, organization, and companion systems remain their domain owners and are not reimplemented here.

Focused evidence: `tests/test_companion_autonomy_integration.py` passed against a disposable database. It verifies public version-2 recruitment and policy snapshotting, canonical social-memory writes from public interactions, read-only status behavior, daily-scheduler activation in a campaign with no paid jobs or civilization runtime, and a due NPC withdrawal with a coarse reason band. This is not a live-save, browser, full-suite, compile, lint, or general social-life qualification.
