# World Engine 5.5.2 — Release QA and Stress Report

## Outcome before packaging

| Gate | Observed result |
| --- | --- |
| Inherited full suite before the new patch | 989 passed, 46 subtests passed |
| Full source suite after final scheduler correction | 994 passed, 46 subtests passed |
| Affected agency/environment suites plus new fairness tests | 40 passed, 7 subtests passed |
| High-risk integration selection | 165 passed, 26 subtests passed |
| Public three-world/three-character lifecycle | 1 passed |
| Seven/thirty-day full-stack equivalence | 1 passed for both horizons |
| Fixed guard-seed week qualification, three repetitions | 75/75 checks each |
| Fixed guard-seed month qualification, three repetitions | 75/75 checks each |
| Final package-seed month qualification, three repetitions | 76/76 checks each |
| Courier month qualification | 76 checks passed |
| Herbalist month qualification | 74 checks passed |
| Social/courier week qualification | 75 checks passed |

The final source and clean-extracted ZIP suites are intentionally not pre-claimed here. Their exact outputs and hashes are emitted by `WORLD_ENGINE_V552_HANDOFF.json` during packaging.

## One-week and one-month simulations

The headless players created deterministic original worlds, selected generated level-one characters, opened actor-scoped context, used public dialogue, travel, market, rest, quest, environment, and time-advance paths, then reopened persistent state and checked secrecy and integrity. Tested backgrounds included courier, caravan guard, dockhand, and herbalist.

The failed guard run was reproduced three times. The apparent quest failure came from the tester mixing objectives from two valid quests. After the driver was corrected, the exact selected quest completed over its authoritative multi-hop route.

The full-stack seven- and thirty-day test advanced the same initial state both in one block and in daily chunks. Simulation tallies and qualifying durable state matched; inventories and population cohorts stayed finite and non-negative; `PRAGMA integrity_check` returned `ok`; and `PRAGMA foreign_key_check` returned no rows.

Measured local run characteristics:

| Horizon/mode | Wall time | Peak traced memory | Database size |
| --- | ---: | ---: | ---: |
| 7 days, one block | 1.033 s | 0.274 MiB | 2.266 MiB |
| 7 days, daily chunks | 1.017 s | 0.143 MiB | 2.273 MiB |
| 30 days, one block | 2.974 s | 0.386 MiB | 2.297 MiB |
| 30 days, daily chunks | 4.198 s | 0.272 MiB | 3.070 MiB |

## Extreme and lifecycle tests

- A 270-NPC location exceeds both scheduler caps. After all 270 environment targets were materialized, later hourly boundaries still processed exactly 200 actors; consecutive fair windows covered every NPC.
- Pre-1970 fantasy dates exercised the environment rotation without Unix-timestamp assumptions.
- Three save slots created three different worlds and active characters through public `new_game`, `bootstrap`, `campaigns`, and `resume` operations. Exact returned `next_request` values opened context, actions advanced only the selected world, and actor identities did not cross saves.
- Repeated database reopen, replay, idempotency, confidentiality canaries, negative/non-finite quantity scans, and integrity/foreign-key checks were included in the selected suites.

## QA method

The sequence follows model-based/state-machine principles: perform operations, assert invariants after each transition, and compare alternate operation partitions. Hypothesis documents this as rule-based stateful testing. SQLite explicitly requires `foreign_key_check` in addition to `integrity_check`; both are used. Failure paths were reproduced before repair, and the high-risk selection was rerun after integration.

References: [Hypothesis stateful testing](https://hypothesis.readthedocs.io/en/latest/stateful.html), [SQLite PRAGMA checks](https://www.sqlite.org/pragma.html), [OWASP API testing](https://wstg.owasp.org/latest/4-Web_Application_Security_Testing/12-API_Testing/), [Microsoft reliability guidance](https://learn.microsoft.com/en-us/azure/reliability/overview).

## Release limits

This is a simulation/orchestration engine, not feature parity with specialist commercial games. It does not yet have physical building instances and parcels, autonomous city morphology, dynasties/succession, deep culture/religion/technology diffusion, detailed anatomy, or formal eras and victory conditions. Live private GPT configuration, Windows UI/audio, tunnel providers, and native image generation require physical-system qualification.
