# World Engine 5.4.0 — Bug and Design Repair Report

## Executive result

The release fixes the campaign lifecycle dead-end that trapped the player in an old `default` test world and adds normal New Game/Continue/save-slot behavior. The same headless acceptance run found and closed three adjacent player-surface mismatches: economy/population were implemented but blocked by the HTTP allowlist, per-action time estimates were implemented but absent from the Action schema, and generated characters had no discoverable legal combat activity.

## Confirmed defects and repairs

1. **Automated tests could write to the live player store.** `app.py` created `default` at import time, and pytest could import it before a test module replaced the database path. The import-time mutation is removed. Root `conftest.py` binds all tests to a disposable store before collection, and package child processes override every persistent-data route.
2. **No game-style save lifecycle.** Bootstrap correctly refused to overwrite an occupied campaign, but no safe recovery path existed. Schema stage 25 introduces separate save metadata, atomic New Game, active selection, resume, and reversible archive/restore.
3. **Backend and GPT Action lifecycle disagreed.** The backend understood campaign identity while the public request schema lacked New Game, campaign listing, and resume. These are now special `resolveTurn` modes with strict field validation.
4. **Economy and population were unreachable through GPT Actions.** TurnRouter and PBEM already contained reviewed actor-bound implementations, but `app.py` omitted them. The API now mirrors the existing safe capability and alias sets.
5. **Action-time estimates were dropped by Pydantic.** The engine accepted and bounded intent-level `estimated_minutes`, but `TurnIntentRequest` did not declare it. The field is now a strict integer in the portable schema; invalid booleans, strings, floats, and oversized values fail before mutation.
6. **Generated level-1 characters could not legally attack.** PBEM intentionally rejects caller-authored attack bonuses and damage expressions, but WEGEN-2.0 installed no owned combat activity. Promotion now installs a modest deterministic Basic Strike in the existing transaction.
7. **Owned activities were not discoverable.** `get_actor_rules` returned grants but not the activities they enabled. It now projects enabled activities joined only through the controlled actor's owned rule objects.
8. **Bootstrap could bypass New Game.** A public bootstrap without `save_slot_id` could recreate an arbitrary or legacy `default` campaign before attaching metadata. Public bootstrap now requires the empty slot returned by New Game and rejects a missing slot before mutation.
9. **An idempotent New Game retry could leave the wrong slot active.** Replaying a successful request returned the original slot but did not reselect it after another save had become active. A replay with `activate=True` now atomically reselects its active, non-archived slot.
10. **Release verification could import outside a clean extraction.** The v5.4 packager now removes `PYTHONPATH` and `PYTHONHOME`, disables the user site, verifies import paths are beneath the tree under test, requires pywebview to import, and runs a real 30-day headless game qualification against both source and extracted trees.
11. **Stale historical tests hid the v25 migration boundary.** Migration and concurrency fixtures now remove, reinstall, and verify all three save-slot tables and use the current schema constant. Historical 5.3 verifiers remain immutable and their tests distinguish expected release-identity drift from preserved behavior.

## Design decisions

- Worlds, characters, and saves remain distinct. A save binds one campaign timeline to one active character without deleting other worlds.
- ChatGPT still creates world content through validated staged generation. Companion New Game allocates storage; it does not invent a world.
- Public player attempts remain separate from direct consequence writers. The repair did not expose raw resource, quest, relationship, progression, or legacy attack authority.
- Save deletion was intentionally not exposed. Archive/restore provides recovery without destructive remote administration.
- Basic Strike is engine-owned adventurer training, not a fabricated inventory weapon.
- The packaged bearer and active-slot selection are intentionally single-local-player. This is not a multi-tenant save service and must not be shared among unrelated users.

## Verification boundary

Automated evidence covers isolated HTTP play, persistence/restart, schema/integrity, public confidentiality canaries, save separation, action authority, and a one-year deterministic world-kernel run. Live ChatGPT configuration, Windows double-click behavior, tunnels, physical audio, native images, and graphical pywebview behavior remain machine/account boundaries and are not reported as passed.
