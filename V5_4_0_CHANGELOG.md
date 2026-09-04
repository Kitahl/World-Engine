# World Engine 5.4.0 — Save Slots and Headless Qualification

## Player flow

- Added separate, persistent save slots with Continue, New Game, Campaigns, select, archive, and restore behavior.
- Added `campaigns`, `new_game`, and `resume` modes to the existing `resolveTurn` GPT Action; the public Action count remains five.
- New Game creates an empty isolated campaign timeline. Bootstrap creates the world and level-1 character inside that selected slot. Resume returns the bound character after restart.
- Removed import-time creation of the shared `default` campaign.
- Added top-level Companion controls and a closed local bridge for save selection and reversible archive/restore.

## Playability repairs

- Exposed the existing reviewed `economy.interact` and `population.inspect` player paths through the HTTP turn allowlist.
- Exposed strict intent-level `estimated_minutes` in the GPT Action schema. Omission still uses the server baseline; capability-specific bounds remain authoritative.
- Generated starting characters now receive deterministic Basic Adventurer Training and an owned Basic Strike (`1d4` bludgeoning, STR/proficiency, one-cell single target).
- `get_actor_rules` now returns only enabled activities attached to the controlled actor's owned rule objects, allowing ChatGPT to discover legal action IDs without seeing unowned mechanics.

## Persistence and safety

- SQLite schema is now stage 25 with `save_slots`, `save_slot_selection`, and `save_slot_create_requests`.
- New Game allocation, campaign creation, active selection, and retry receipt are atomic.
- Save creation is idempotent; reusing a retry key for different input fails closed.
- Archive is reversible. No destructive delete/reset Action was added.
- Pytest collection, OpenAPI export, release verification, and packaging run against disposable data roots so automated work cannot seed the live player database.

## Qualification

- Added an authenticated headless life driver covering New Game, bootstrap, resume, safe context, dialogue, environment, economy, population, checks, action time, travel, combat, rest, quests, authority-denial probes, a second save, archive/restore, and fresh-process resume.
- Added one independent one-year world simulation copy with SQLite integrity, foreign-key, finite projection, and expanded numeric-invariant checks.
- Headless qualification does not claim graphical pywebview behavior, physical audio output, live tunnels, native image generation, or live ChatGPT prose quality.

## Compatibility

- Existing campaigns remain present after the additive schema migration and are not silently adopted into a save slot.
- Historical instruction, package, and verifier files remain included for provenance. `CUSTOM_GPT_INSTRUCTIONS_V540.txt` is the active GPT setup contract.
