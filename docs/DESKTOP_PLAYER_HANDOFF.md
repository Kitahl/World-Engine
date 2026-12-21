# Windows 5.7 Player migration

This update supersedes the migration plan in DOT_HANDOFF.md for the standalone client only. Keep the historical audit in DOT_CHECKLIST_INDEX.md unchanged. The source ZIP includes the pinned SQLite DLL, sanitized example OpenAPI templates and a separate PLAYER_SOURCE_FILES.txt. The older DOT_SOURCE_FILES.txt describes the pre-migration selection.

## Player path

Use START_HERE.md for players. The frozen bundle contains the Windows x64 runtime and a repo marketplace, with no dependency installer required. For development use START_PLAYER.bat at source root and optionally INSTALL_CHATGPT_PLUGIN.bat. A clean developer build needs Python 3.13 x64 with Tk, the dependencies in requirements-desktop-mcp.txt, and PyInstaller. Use a new work and output folder for each build.

```powershell
python -m PyInstaller --distpath build/player/plugins --workpath build/freezer player_windows.spec
python scripts/package_local_player.py build/player WorldEnginePlayer.zip
```

Use a dedicated build environment because the helper also copies library notices. The frozen MCP command comes from standalone_package/mcp.json. The source MCP command uses the checkout registration and Python. Both read only the selected player view and approve nothing.

- standalone_player.py owns the profile, selection and local approval. Only the GUI controller initializes app.py. It calls the existing public controller in-process. No tunnel, server or remote account is created.
- standalone_window.py owns display and manual exchange. The Character tab and player view use the controlled character's actual inventory and needs. A deterministic scene is available offline. ChatGPT handles natural narration in its own local thread.
- standalone_options.py and standalone_party.py translate current provider choices. Costs, inventory, authority and elapsed time stay in the simulation. New worlds with a survival profile and generated fresh water share one water stock for irrigation and hydration. Version 1.0 saves keep their existing authored effects.
- The inbox and campaigns live in separate files. Approval is revision-bound. Switching slots invalidates pending actions. Past receipts are available when that slot and actor are selected again. An interrupted write without a terminal ledger entry requires reconciliation. Do not automatically repeat it.

## Disposition

The 26 focused source checks covered the Sol changes to downed-party resolution, eligible government succession and operating cost recovery. The later workshop visibility change reuses the existing freight location predicate. No public visibility expansion for NPCs or factions. See tests/test_dot_mechanics.py, standalone_smoke.py and standalone_bridge_check.py. Only run with isolated test profiles. The frozen bridge accepts --isolated-smoke to create a disposable profile and check multiple actions, MCP pipes and save selection.

Open gates include a real local ChatGPT Desktop conversation, another clean Windows PC, full source and extracted regression suites, interrupted-process recovery, performance and an explicit import path for existing Companion saves. The app is unsigned. The package build reported an optional tzdata import warning and MCP reported a settings lifespan annotation warning. No graphics or automatic scene images are included.

## Resume development

Use docs/MAJOR_SYSTEMS_IMPLEMENTATION_QUEUE_2026_09_16.md and the 158-row index. Prioritize real player paths through existing domain owners. Next, connect construction and housing quote IDs, prerequisites and start/work/occupy options. Finish the production chain through harvest, sale, labor and overhead. Qualify the companion combat path in a populated scene. Then follow the remaining eight-system notes. Preserve the earlier checklist unless an entire requirement has direct evidence. Keep the original archives, any running services and existing saves separate.
