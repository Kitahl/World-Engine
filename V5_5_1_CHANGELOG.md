# World Engine 5.5.1

This patch fixes ChatGPT contract drift at the save-to-play boundary without changing schema 26 or expanding the five public Actions.

- Ready `bootstrap` and `resume` responses now include an exact, schema-valid `next_request` for actor-scoped `context_only`.
- The GPT instructions treat the connected Action schema as request-syntax authority and validate modes, fields, enum values, and formats before calls.
- Bootstrap immediately opens context and never requires a redundant `resume`.
- A same-chat successful bootstrap can supply the authoritative campaign and actor for its immediate context read.
- Scene opening is explicitly non-mutating context, not an invented `inspect`, `scene`, or `narrative` capability.
- Mutation planning requires the actor/state capability manifest and forbids guessed capability IDs.
- Bootstrap namespaces are normalized to the documented lowercase underscore format before calls.
- The Companion's schema gate now requires all eight `resolveTurn` modes and rejects the stale five-mode schema reported in the field.
- The setup screen explicitly tells the player to replace the old schema, verify `resume` is present, and click Update.

World generation, maps, saves, rules, simulation, and database schema remain compatible with 5.5.0.
