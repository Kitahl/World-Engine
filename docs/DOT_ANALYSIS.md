# World Engine | Engineering assessment for Dot

17 December 2026 · Static analysis of the local 5.7 working tree and December task records

## Decision

Keep the 5.7 simulation. Port the player connection from the Desktop Candidate. Keep the Harbor story as a small independent example with an explicit ending. A fresh client that supports only a move and a check can make the other mechanics seem absent. Conversely, finding a simulation kernel cannot prove that a player can use it. The most valuable first change is one shared player service that connects the existing discovery, validation, execution, receipts and presentation paths to Desktop.

Use the [handoff](DOT_HANDOFF.md) for the source locations and [checklist index](DOT_CHECKLIST_INDEX.md) for individual requirements. The index is historical. 29 of 158 requirements have a recorded pass within their original scope. It would be misleading to call that a percentage of the game implemented.

## What fails at which boundary

| Observation | Evidence | Decision |
|---|---|---|
| The December prototype cannot express the whole game | The linked replacement build's stdio_server.py command defines STAGE_PROPERTIES with move/check and a three-field parameters limit. The recovered source registers 19 providers in world_engine/public_action_providers.py:789–809 plus explicit capabilities in public_turn_contract.py:5–28. | Fetch the current catalog and actor options. Keep an explicit supported subset until each mapping is sound. Expanding the schema alone cannot implement animals, family life or economic obligations. |
| The older checklist understates registration | PLAYER_LIFE_MASTER_CHECKLIST.md:383–386 describes five adapters as future consolidation. public_action_providers.py:14–20 already imports them from legacy_life_action_providers.py and the registry includes them. | Trace the existing housing, jobs/institutions, organizations, possessions and wilderness providers before creating anything. Check whether missing options come from content, visibility, authorization or absent mechanics. |
| Saved contract exports disagree with source | app.py:86, action_contracts.py:28 and the two current GPT instruction files say 2.15. Both checkout OpenAPI files at line 7 say 2.14. | Fix the generation path once from the authoritative contract. Use scripts/export_openapi.py for the old public schema and check how the permanent copy is produced. Do not edit version labels by hand. This discrepancy does not establish the cause of a particular past rejection. |
| The existing MCP server has operator powers | mcp_server.py:1–28 and its attack, authoring, hidden-state and event tools. | Keep it outside the player plugin. An embedded client must apply the public owner, actor, reference and projection rules even on one PC. |
| A state query can update play metadata | app.py:2278 calls resume with touch=True. save_slots.py:473–503 selects explicit slots and conditionally touches timestamps. | Use get_active_slot for reads. Treat switching and continuing as player actions. Passing touch=False alone still selects an explicit slot. |
| A result can commit before prose fails | app.py:2939–2976 resolves the turn and may record play before narrative composition at 3027–3057. An enforce-mode failure can return an error after a commit. | Recover the original ledger entry and present its safe result again. Do not issue another move or charge. Keep rejected, unknown, pending and partial outcomes distinct. |
| Some paths can return more than a player should see | public_projection.py:123 onward filters an enabled enforce packet. The fallback copies the result. turn_router.py:4390 onward refreshes discovery on replay. | Require an explicit player allowlist on Desktop for both live and replay results, including errors. Never forward raw context, secret facts or internal diagnostics. Keep current options separate from the historical receipt. |

The PBEM flag needs special care. app.py:2959–2962 keeps public admission on and passes a second policy flag. turn_router.py:4264 and 4558 instantiate the optional policy only when enabled. Preserve that split. Removing public validation to reduce rejections would also remove protections the client depends on. No live settings were inspected.

## Three likely defects in the latest code

Sol traced the branches independently. I inspected the controlling conditions. These are source findings. None was reproduced in a running game during this review. The cases below are proposed for later authorization.

### 1. Combat can roll back when the last available target falls

An unstable character at zero HP is still alive under rules.py:1547–1560. engine.py:3037–3054 can leave combat active. npc_combat.py:355–384 excludes every zero-HP target. With no other capable ally, the next hostile NPC returns an unsupported result at 421–427. engine.py:3124–3134 rejects that transition. A manual death save may still be available. The sharper case occurs when one opponent downs the player and a second acts before the next player turn, all within the same transaction.

**Repair** — Let Rules distinguish a valid downed party from corrupt positions, missing actions or invalid sides. Use a bounded server decision for this condition and preserve the death-save schedule. Keep rollback for malformed combat. Compare a lone unstable player against the same encounter with one capable companion and again with a missing position. Require the first hit to persist exactly once, the companion to remain a valid target, and broken data to be rejected.

### 2. An expired political condition can veto a death

political_succession.py:247–275 selects candidates without the control and event-time conditions used by organization_offices.py:506–525. A single candidate leads to offered at political_succession.py:339–357 and offer creation at 395–400. The latter can raise after the faction lost territorial control. This call is inside the death transaction through organizations.py:2895–2901 and engine.py:1714–1737.

**Repair** — Share one eligibility predicate between candidate enumeration and final creation. Before selecting contested or offered, exclude invalid candidates. Resolve expected loss of eligibility to a legitimate vacancy with no office grant. Propagate unrelated storage failures. Hold the death constant and change only territorial control. The death and release of obligations should persist in both cases. Only the eligible case should generate a private offer.

### 3. Payroll failure can erase a due overhead period

business_operating_costs.py:306–323 records zero pending periods for payroll failure before calculating due overhead. Recovery at 556–573 bypasses overhead for this failure code. At 627–640 it can advance the settlement clock to now and resume production. A complete unpaid period that already fell due at the pause can therefore disappear.

**Repair** — Track matured overhead independently from the payroll block. Preserve the period cursor through pauses and capped catch-up. NPC life remains the sole wage writer. Example with a 24-hour period and 10 coins due at hour 24, payroll fails at hour 24 and clears at hour 30. The initial 10 coins must remain due or transfer once to the payee. Compare against failure at hour 23 and a payroll-only policy. Do not invent costs for paused time. Reopen and retry must conserve all balances.

## A practical definition of working

For each requirement record the first missing link. A visible exit without a legal route is a travel issue. A legal route absent from the menu is a discovery issue. A move present in the ledger with an error on screen is a delivery issue. A convincing story with no state change proves none of them.

A useful first campaign is a farm worker who delivers goods, spends wages and returns after a storm. Check the same item quantity at origin, in transit and at arrival. Check the same wage in both wallets. Ask a merchant who witnessed the event and a remote NPC who did not. Advance the world elsewhere, reopen, and compare the farm, weather and news. A second run with the road closed should change travel or supply without granting a free delivery. For a villain campaign, use the same property, recruitment, treasury, witness and opposition systems. This exposes whether a supposedly general system only works in a scripted story.

For visuals, persist viewpoint, pose, visible entity IDs, reference images and the local state changes that affect them. Return to the same door from the same position after a full turn, a trip away and a reopen. Change the door, then change the weather. Unaffected landmarks should stay recognizable. Camera rotation alone must not advance time. A road click should preview an authorized route. Rendering must never add an exit or item. Existing visual profiles and image cues are useful inputs. The December tasks do not establish this full loop.

## Research applied

- [τ-bench, Yao et al.](https://arxiv.org/abs/2406.12045) evaluates tool-using agents by final database state and reliability across repeated trials. Apply that method to balances, locations, knowledge and replay. Report consistent successes across independent attempts separately from a single success.
- [Generative Agents, Park et al.](https://arxiv.org/abs/2304.03442) connects observation, memory and planning. Use its separation to ask whether NPCs can act on learned information later. World Engine already has agency, knowledge and planning. Start with those owners. The paper does not establish that this game needs an LLM per resident.
- [MCP tools specification](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) supports explicit access controls, input validation and user control. The local approval console is a practical choice for the first integration. A polished client can put review in the same game window.

## Evidence scope

Librarian doctor reported OK for 11 catalog entities at 542963cb10494e1694af03861b35594365df84a4. Logical snapshot sha256:09877c0fc9dc1d8db71a366caaee6b6b8836bf532a90d708122bfd9b507e1268. The entry librarian:system:world-engine/runtime-action-routing identifies the backbone. Semantic coverage was NOT_MEASURED. The catalog misses working changes. This analysis used direct local source and the two linked task records. A local citation search returned no exact World Engine results. Prior tests, the historical deployment and the December demo do not certify the recovered files.
