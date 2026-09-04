# World Engine 5.4.0 save-slot contract

## Product model

A save slot is the familiar player-facing name for one persistent campaign
timeline.  World Engine already autosaves every authoritative mutation to
SQLite; a slot therefore stores identity and selection metadata rather than a
second copy of the world.

`save slot -> campaign timeline + active player character`

The supported ordinary flow is:

1. **Continue** resumes the active ready slot.
2. **New Game** creates and selects a new empty slot without touching existing
   campaigns.
3. ChatGPT supplies the creative brief and bootstraps the selected empty slot.
4. Every accepted turn is autosaved. Closing and reopening the program resumes
   the same campaign, character, world time, and revision.
5. **Campaigns** lists and switches slots. **Archive** hides a slot reversibly.

## Compatibility and deployment rules

- The five Custom GPT Action operation IDs do not change. Campaign lifecycle is
  expressed through `resolveTurn` modes, never gameplay capability intents.
- `bootstrap` remains a `resolveTurn` mode, but the public call must carry the
  empty `save_slot_id` returned by **New Game**. It cannot silently recreate or
  overwrite a legacy `default` campaign.
- User-facing names are normalized server-side into collision-free internal
  IDs. Players do not need to understand ID or namespace restrictions.
- The local Companion may create, select, and archive slots through a narrow
  bridge. It does not expose SQL, paths, credentials, generic dispatch, or raw
  engine objects.
- Archive is reversible metadata. Physical deletion/reset is intentionally not
  exposed through the Custom GPT Action.
- Legacy campaign rows are not blindly promoted into visible slots because old
  test data may exist. A known campaign can be adopted explicitly.
- The packaged Companion is a single-local-player controller protected by one
  private bearer key. Save selection is intentionally global to that local
  installation; the endpoint is not a multi-tenant save service and must not be
  shared among unrelated users.

## Verification contract

The release gate must prove on a disposable data root:

- create -> list -> select -> bootstrap -> play -> close -> reopen -> resume;
- a second slot is isolated from the first and switching is stable;
- archive is reversible and cannot erase campaign state;
- generated starter character is level 1;
- retries do not duplicate state;
- a one-year simulation copy keeps SQLite and numeric invariants valid;
- the user's persistent World Engine database is not opened or changed by the
  test suite or qualification run.

Windows GUI rendering, live tunnel connectivity, and the user's private
ChatGPT/GPT Builder configuration remain separate boundary checks and may not
be reported as passed by a headless run.
