# World Engine 5.3.1 — Build Report

This is a complete Windows package based on World Engine 5.3.0 ChatGPT First Play. Gameplay, the five public GPT Actions, campaign bootstrap, Companion setup, procedural systems, and schema 24 are retained. The patch is confined to startup recovery, release identity, and the verification lane.

The authoritative package builder is `scripts/package_v531.py`. It refuses dirty inputs, verifies source, hashes critical startup files, builds the ZIP, extracts it into a clean temporary directory, repeats verification, and emits `WORLD_ENGINE_V531_HANDOFF.json` only when all gates pass.

