# World Engine 5.2.0 changelog

## Purpose

5.2.0 is a product release over the accepted 5.1.1 line. It adds server-authored variable action time and replaces the Companion's mode-oriented shell with one central Session experience. SQLite remains schema **24**, the desktop projection remains **WE-DESKTOP-5.1.0**, WEGEN remains **WEGEN-2.0**, and the five public GPT Actions remain unchanged.

## Player action time

- Confined player intents may carry an optional integer `estimated_minutes`; omission selects the server baseline.
- Travel time comes from the authoritative location-link graph. A single travel intent may traverse multiple canonical hops, and estimates are accepted only inside the advertised route band.
- Automatic elapsed-time charges simulate the world. Explicit waits and rests remain kernel-owned and are not charged twice.
- Read-only inspection consumes no canonical world time. Active combat uses its round clock and blocks waiting or world travel.
- Failed mechanical attempts consume their planned time; rejected, dependency-skipped, or raised actions do not.
- One turn remains limited to 20 intents and 43,200 aggregate minutes (30 days). Explicit player waits remain limited to 1,440 minutes.
- Action and elapsed-time commits are checkpointed. An interrupted or partial commit is not automatically replayed; the receipt requires operator reconciliation.

## Companion shell

- Product identity is **World Engine 5.2.0 Companion**.
- The default center is the continuous `session-feed`; Map, Character, Journal, Settings, and Forge are overlays rather than competing play modes.
- Dialogue and combat are contextual content within the Session, not navigation destinations.
- Character state is available on demand instead of occupying the persistent Context drawer; that drawer stays focused on the current place, nearby people, and active quests.
- The scene header and map use deterministic local canvas art. Labelled map locations and links remain the only canonical geography; contours, texture, and colour are explicitly decorative.
- Music moved into Settings and is generated offline through a gesture-created Web Audio score with pad, bass, melody, rhythm, adaptive scene profiles, volume, diagnostics, and clean pause/teardown.
- GPT setup moved into Settings. Its closed actions diagnose, copy the bounded HTTPS public URL, or copy the canonical generated Action schema; the API key and arbitrary clipboard text are not bridge exports.
- Forge is a responsive, internally scrolling dialog with a returned-status Stage → Validate → Dry run → Promote sequence and explicit promotion confirmation.
- The bridge remains an allowlisted local surface. The UI does not receive hidden facts, raw NPC cognition, credentials, arbitrary files, or direct engine mutation authority.

## Context-capacity qualification boundary

`benchmarks/WORLD_ENGINE_V511_PATCH2_CONTEXT_CAPACITY.json` qualifies deterministic compilation, exact character accounting, player confidentiality, positive public canaries, and full authorized candidate fit at a 60,000-character budget. It does **not** measure LLM prose quality, subjective story quality, or hosted-model recall. The receipt name is retained because it was produced on the 5.1.1 patch line and is packaged as evidence for the unchanged context compiler.

## Verification status

Release evidence is **PENDING**. No final source-suite result, clean-extracted result, package hash, or handoff pass is claimed by this document. `scripts/package_v520.py` is the authority that must run source verification, build the full Windows ZIP, verify its exact membership, and repeat verification from a clean extraction before emitting final evidence.
