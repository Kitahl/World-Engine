# World Engine 5.7 · Desktop first

See [Production, living world and civilization](PRODUCTION_LIVING_CIVILIZATION_CHECKLIST.md) for the current 2.16 work. The ZIP hash and counts below apply to the earlier desktop build.

Goal — one real player in a disposable campaign can take one approved action, see the result in the desktop chat, and pick up the same save. A response from a script alone cannot show that the desktop client loaded the plugin.

1. [x] Confirm the actual Windows build, plugin, host and working tree. Identify the first missing handoff.
2. [x] Bind both processes to a disposable profile. Verify isolation before any client request.
3. [ ] Use a real local ChatGPT Desktop thread to read the scene, stage one action, approve locally, retrieve its receipt and resume. Record which steps actually ran.
4. [ ] Fix desktop blockers and recheck against an extracted build. Preserve the original files.
5. [x] Resume the major systems queue with the existing housing and construction contracts. Trace offer, quote, funding, work, completion and occupancy.
6. [ ] Extend production and living-world actions through existing providers. Check time, inventory, consent, visibility and replay.
7. [ ] Reconcile results with DOT_CHECKLIST_INDEX.md, package player and source, and list unresolved checks separately.

For each step, compare what the player sees to what the provider actually committed. A stale or wrong-slot approval must cause zero changes. A repeated valid approval must return the original receipt.

## Evidence and next steps

The working copy is based on 542963cb10494e1694af03861b35594365df84a4 plus local implementation. Use PLAYER_SOURCE_FILES.txt for the selected source. The Windows player ZIP SHA-256 is b0108f3d977cdbb54fd6e218f2032e7ab4231086995b5ed5477b05c74a05d25f.

Desktop host control was blocked by product policy. The connector exposed no local World Engine project. A separate test used scripts/create_desktop_trial.py to generate an isolated marketplace and profile, then ran the packaged bridge using its configured path and profile. Ari moved into Gloam Watch Lodging at revision 2. The original receipt and duplicate approval agreed. The Character tab now displays the campaign and revision to compare with a live chat. No install or account changes occurred.

Rows 74, 75, 77 and 78 use existing player_housing and player_construction rights. Three tests in tests/test_standalone_building.py cover the scoped actions, funding and occupancy. Remaining work includes renovation, furnishings and broader site acquisition. Rows 58 and 80 use standalone_production.py for priced input deficits and output offers. The local player test follows a purchase, drinking, planting, a one-unit refill and irrigation. It does not prove a full seasonal cycle.

Next trace the harvest through sale, payroll and overhead. Resume ecology, political and social consequences, combat, travel, progression and persistence using MAJOR_SYSTEMS_IMPLEMENTATION_QUEUE_2026_09_16.md. The 29 verified, 91 partial and 38 missing counts are the historical audit. Do not promote rows on the strength of menu code. Live Desktop, a second PC, legacy save import, and full regression and release qualification remain open.
