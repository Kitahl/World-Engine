# PBEM disabled, code retained

The PBEM policy is disabled by default. Its implementation in `world_engine/pbem.py` was not deleted. Companion **Settings → PBEM compatibility** provides the normal persistent on/off control and applies it to the next public turn without restarting. `WORLD_ENGINE_PBEM_ENABLED` supplies a deployment default only until a user preference has been saved.

The existing `enforce_pbem` internal argument remains the historical public-boundary identifier so persisted execute IDs do not change. Actual policy execution now has a separate `pbem_policy_enabled` flag. Authentication, canonical schemas, reference resolution, active-save character ownership, authoritative mechanics, transaction/replay safeguards and action-time accounting remain enabled.

Disabling policy does not implement missing gameplay capabilities or expose internal administrative mutations. The switch is local operator configuration, not a public GPT Action parameter.

## Verification and deployment

- Parent independently ran `tests/test_pbem_disabled_policy.py`: 5 passed in 11.93 seconds.
- Tests cover policy non-invocation, timed movement, invalid references, actor ownership and legacy replay without duplicate mutation.
- Applied three runtime files to the existing installed 5.7.0 copy: `app.py`, `world_engine/turn_router.py`, `world_engine/public_projection.py`.
- Backed up installed files and database before deployment; no campaign repair or reset performed. Database integrity OK, zero foreign-key violations, checked campaign time unchanged.
- Restarted the verified backend using its existing interpreter and key; authenticated localhost status returned 200.
- Live public capabilities returned `pbem.enforced=false`, `public_boundary_enforced=true`, `catalog_scope=public_player`.

No broad regression suite or release ZIP qualification is claimed for this focused change. Historical replay receipts retain their original policy status; `pbem_policy_current` reports the current configuration separately.
