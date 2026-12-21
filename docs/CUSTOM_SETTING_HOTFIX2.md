# World Engine 5.7.0 — CUSTOM SETTING HOTFIX2

## Changes

Public New Game accepts original and named personal fan-fiction settings without
a prebuilt geography pack, supplied hash, license declaration or research gate.
`spatial_mode=custom`, `original`, and the older `canonical` spelling all build
generated campaign geography. Stored map provenance remains `original`; this
does not label generated coordinates as a verified published map. Optional
low-level import of an existing canonical data pack retains integrity checks,
but is not required or invoked by public bootstrap.

ChatGPT can now provide `campaign_setup.setting` with ordered `locations`,
`factions` and `npcs` lists. Each entry contains `name` and optional `description`.
Counts must fit `campaign_setup.config`; unspecified entries are generated. The
first location is the starting location. Existing generation supplies connected
terrain, IDs, mechanics and references; names feed its markets and quests.
This is not an implementation of every special power or rule in a named setting.

The active GPT instructions no longer demand a pack or force a different setting.
The existing schema-refresh guard now rejects exports missing custom-setting or
autonomous-item fields. The packaged Action schemas include the new brief.
The original HOTFIX1 already exposed `enable_autonomous_items`; a connected GPT
rejecting it is inconsistent with that packaged schema, not evidence that the
current model lacks the field.

Bootstrap validation/dry-run failures return bounded structured field paths and
failed check names without private values, raw reports, or tracebacks. A failed
world is not promoted. The user's exact failed Naruto seed/brief was unavailable;
the reported failure was not assumed to be caused by its setting name.

Identical setup retries reuse the campaign. Changed setting content or item-policy
choice is rejected rather than silently ignored or used to overwrite a save.
Existing campaign/save identities and data remain protected.

This full patch also includes the prior cold-start Pydantic import repair and
the request-local route/weather reuse and map-identity consistency improvements
described in `BACKEND_MAP_ENVIRONMENT_UPDATE.md`. No graphics or new dependency.

## Use

Extract the full ZIP into a new folder and run `START_WORLD_ENGINE.bat`. Keep your
existing saves. Use Companion's Play in ChatGPT setup to copy/import its refreshed
Action schema and current instructions into your Custom GPT, save that GPT, then
start a new chat. A backend update cannot replace a schema already imported into
an open ChatGPT session.

Use the existing empty Naruto save returned by the campaign list; do not delete
it or guess a replacement ID. A failed, unpromoted bootstrap can be retried in
that slot. If a save already became playable, Continue it instead of overwriting
it with a different setup.

## Verification boundary

Targeted source and clean-extracted artifact results, hashes and logs accompany
the ZIP in `CUSTOM_SETTING_HOTFIX2_HANDOFF.json`. These are focused patch checks,
not a new full-suite qualification. The HTTP lifecycle test covers Naruto New
Game, first scene, replay, changed-input rejection and save reopen on isolated
data. Windows double-click, dependency download, GUI, tunnel services and the
live ChatGPT account connection are not covered by those tests.
