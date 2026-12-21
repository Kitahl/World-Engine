# Tool setup status — 2026-09-16

Scope: bounded local discovery for World Engine. No provider/model request, network request, source upload, profile mutation, credential change, dependency installation, service launch, compilation, linting, test, or game run was performed.

## Results

| Component | Location / version | Enabled mechanism | Probe performed | Result | Blocker / boundary |
| --- | --- | --- | --- | --- | --- |
| Governed Bastion Hermes | The-Gauntlet `e338a2d564e65dd31b84876c89b421e0f8bf8233`; cached plugin `0.3.0+codex.20260905165744` | `hermes_gauntlet.py` routes through `gauntlet_host.cli run --profile governed` | `doctor --root <Gauntlet> --project-root <World-Engine> --json`; `start --help`; documented `--dry-run` | VERIFIED_BY_PROBE | Host implementation and pinned vendor Hermes (`v2026.8.27`) are present. The bounded dry-run produced the exact command line only; it did not create a task or start a model. |
| World Engine project binding | `C:\\Users\\tombl\\Documents\\Codex\\2026-08-30\\we-a\\work\\World-Engine` | Separate `--project-root`, with Gauntlet supplied as `--root` | Dry-run command resolution | VERIFIED_BY_PROBE | Correctly separated from the Gauntlet checkout. No immutable task binding exists yet because no governed task was started. |
| Provider configuration | Saved governed configuration: `gpt-5.6-sol` / `openai-codex` | Saved config and auth hint | Helper doctor | CONFIGURED_UNVERIFIED | `credential_status=PRESENT_UNVERIFIED`, `provider_probe_status=NOT_RUN`. A credential hint is not a successful provider login or call. Smallest next action: an operator-approved bounded governed task/probe. |
| Native suite / `gauntlet_execute` | Governed host | Available only inside a governed task | Dry-run only | AVAILABLE | Capability discovery and native receipts require an actual governed turn. That was intentionally not started. |
| Bastion-internal MCP | Governed profile | None configured | Helper doctor | UNAVAILABLE | `mcp_status=NOT_CONFIGURED`; no server discovery or connection was attempted inside Bastion. This is distinct from Codex's working Librarian connection below. |
| Repository Librarian native MCP | World Engine authenticated catalog | Codex `mcp__repository_librarian_world_engine` | Actual `get_context_bundle` call | VERIFIED_BY_PROBE | Returned World Engine repository ID, checked commit `542963cb10494e1694af03861b35594365df84a4` and snapshot `09877c0f...`; coarse catalog is not dirty-source runtime qualification. |
| Progressive tool search | Governed profile | Optional dependency | Helper doctor | UNAVAILABLE | `progressive_tool_search_dependency=UNAVAILABLE`. |
| Counterform / FOIL host route | Helper `foil` command and ordinary governed-turn integration | Task-bound adaptation through the governed host | `foil --help` | AVAILABLE | An explicit adaptation obligation requires starting a FOIL task; no task or obligation was created. |
| Local FOIL calibration status | `The-Gauntlet\\tools\\foil_calibration.py` | Read-only `status` command | `foil_calibration.py status` | VERIFIED_BY_PROBE | Status is `NOT_STARTED`; every evidence-coverage gate is zero. The command emitted maturity metadata only; profile contents were neither read nor altered. `start`, `next`, and `record` remain intentionally unused. |
| Existing World Engine graph | `graphify-out\\graph.json` | Installed `graphify` CLI | Bounded `graphify query` against the existing graph, `--budget 80` | VERIFIED_BY_PROBE | Query completed (187 candidate nodes; response intentionally truncated to six by budget). No graph rebuild, update, export, or source scan was performed. CLI is `0.9.32`; local Graphify skill reports `0.9.11`, so operational guidance and executable are version-skewed. |

## Exact bounded commands used

```text
python hermes_gauntlet.py doctor --root <Gauntlet> --project-root <World-Engine> --json
python hermes_gauntlet.py start --root <Gauntlet> --project-root <World-Engine> --dry-run --max-iterations 3 --max-api-calls 4 --prompt <capability-only prompt>
python hermes_gauntlet.py foil --help
python tools/foil_calibration.py --help
python tools/foil_calibration.py status
graphify query "What World Engine components are represented in this graph?" --budget 80
```

## Smallest remaining action

If an actual governed task is desired, obtain operator approval for one bounded `start` call using the already verified `--root` and `--project-root` pair. It should first request `gauntlet_execute` capability discovery, then report native receipts. It must not be presented as a provider verification until the provider call itself succeeds.

No setup mutation is required for the discoveries above. MCP and progressive tool search need separate explicit configuration/install authority; neither is implied by this report.

Root follow-up: local FOIL instructions are loaded and used to distinguish tool
availability from verified execution and implementation from checklist completion.
No profile traits were inferred or written. Calibration NOT_STARTED is the
calibration command's result, not proof that the FOIL code is absent. A live
governed Bastion/Counterform task remains unverified. The user was asked whether
broader automatic World Engine context transmission is approved beyond the
previously approved bounded excerpts; native workers continue independently.
