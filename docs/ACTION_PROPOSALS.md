# Action proposals

Action proposals are a read-only aid for canonical public player turns. A
`mode="plan"` request with an empty `intents` array and a controlled character
returns an `action_proposals` object alongside the ordinary context packet. The
router never copies a proposal into `intents` and never executes it.

The proposal builder recognizes a deliberately closed vocabulary: movement,
dialogue, investigation affordances, local-market browsing, owned equipment,
local population, and look-around requests. It is not general natural-language
understanding. Unknown verbs produce no action candidate and recommend reading
the current context. “Look around” is likewise a context read, not a visual or
gameplay action.

Version `WE-ACTION-PROPOSALS-1.3` also derives a separate bounded
`discovery_actions` list from every registered provider's executable Pydantic
contract. Providers may declare one or more semantically meaningful zero-input
read entries; the registry verifies each declaration against the executable
contract. Providers without a declaration use the first conventional
`options`, `journal`, `status`, or `members` entry. This makes newly registered
player systems discoverable without adding another hand-maintained verb family,
and a crowded scene cannot consume this list's capacity. These entries are contract-validated
but deliberately do not run provider resolvers during proposal construction;
the controlled active actor has already been checked, there are no target fields,
and the normal action pipeline performs current-state validation when selected.

Each candidate contains only a label, a canonical public capability, and its
parameters. Parameters pass the executable action schema and the existing
actor-scoped reference resolver before they are returned. Sources are bounded
to the controlled character's public local scene: selectable exits, living local
NPCs, public Agency affordances, active public local markets, that character's
equipment, and registered zero-input discovery entries. Proposal construction does not write observations,
audits, receipts, permissions, inventory, time, or world state. Normal PBEM and
provider commitment checks still apply if PBEM is explicitly enabled; canonical
schema, reference, authorization, feasibility and commitment checks always apply.

When a supported family lacks a named target, `missing_inputs` supplies bounded
local choices. When the supplied words match more than one local target,
`ambiguous_targets` contains only those matches. Hidden, foreign, missing, stale,
or structurally invalid references never become candidates. The builder does
not invent topics, people, identifiers, mechanics, or target selections.

Player text is limited to 500 characters and proposals to 16 candidates (the
router requests the default eight). Longer plan text is not truncated: the
router returns `ACTION_PROPOSAL_TEXT_TOO_LONG` with
`shorten_player_text_and_replan` recovery and no candidates. Local choice and
equipment scans carry explicit truncation metadata and fail closed if the local
active-combat scan exceeds its bound.

## Named searches and desktop receipts

For people, active public markets and accessible exits, the engine matches names before applying the 24-choice display limit. It can scan more than 24 local rows. Two matches require clarification even with a candidate limit of one. A dialogue topic after “about” does not issue a second command. The caller must still supply a verb and enough information to identify the target.

For a filtered public search use `player.discovery.interact` with `{"action":"actions","capability_id":"npc.dialogue.context","query":"speak with Zora Bell","limit":1}`. HTTP exposes the suggestions in `action_proposals`. A locally approved desktop search exposes bounded `candidates` and `ambiguous_targets` in the receipt. Recheck the current binding before staging a separate action. Other providers retain their own limits.

## C2 evidence and next generation checks

### Desktop language and approval on contract 2.26

In a disposable Town Square session I sent natural requests to the local stdio server, inspected the returned choices, then used the local session to approve or decline. The first pass exposed an empty result for “go to North Gate” even though “walk to North Gate” worked. The [ranker](../world_engine/choice_discovery.py) now matches the visible destination independently of the quoted fare and minutes. [Movement regression](../tests/test_c2_visible_labels.py) and [quantity safeguards](../tests/test_choice_discovery.py) cover the distinction.

| Request | Server result after the repair | Clock and state |
|---|---|---|
| Go to sleep | Two rest choices. Staged and declined the short rest. | Midnight, 3 HP |
| Could I take a long rest? | One choice. Approved. | 08:00, 10 HP |
| Speak with Mira | One local speaker. Approved. | 08:05, conversation completed |
| Go to North Gate | Walk 60, cautious 75 or run 45 minutes. | No time charged for searching |
| Walk to North Gate | One walk choice. Approved. | 09:05, North Gate |
| Speak with Mira | No local match. | Still 09:05 |

The repeated conversation produced 25 complete response frames totaling 106,282 bytes. The largest was 18,995 bytes. This includes connection setup, tool definitions, plain and schema-bearing searches, staging, pending receipts and resolved receipts. It measures transport bytes, including duplicate text and structured content. It does not measure tokens, response quality, autonomous action or an installed ChatGPT conversation.

The [master checklist](PLAYER_LIFE_MASTER_CHECKLIST.md#c2--make-the-same-choices-usable-by-the-llm-and-desktop) tracks the scope. The isolated `c2-discovery` run `20261220T070957Z_e3f54862` passed 21 checks across seven test files with no skips, failures, errors or changed inputs. The earlier run skipped one MCP test. The rerun used the existing MCP 1.28.1 package. Tests emitted HTTP client deprecation and JUnit property warnings. The XML included the HTTP byte counts.

Librarian entity `librarian:system:world-engine/runtime-action-routing` covers Git revision `542963cb10494e1694af03861b35594365df84a4`, snapshot `09877c0fc9dc1d8db71a366caaee6b6b8836bf532a90d708122bfd9b507e1268`. The working files include later edits. The local report at `reports/checklist_runs/20261220T070957Z_e3f54862/report.json` records input hashes. Regenerate evidence after code changes.

| Scenario | Full response sizes in bytes | Observation |
|---|---|---|
| HTTP catalog | 12,917 compact, 13,819 selected | Discovery and market schemas matched the input contracts. |
| HTTP named targets | 12,420 named stall, 12,416 named NPC, 12,436 duplicate NPC | Names worked beyond the first page. Two matching residents yielded a choice. Private, foreign and absent markets gave equivalent rejections after excluding request-specific identities and hashes. |
| HTTP combat | 957 resume, 10,201 selected, 12,401 discovery, 12,978 execution | Only execution advanced the duel. |
| HTTP harvest | 11,946 harvest, 11,978 replay, 11,785 stale, 11,944 refresh | Three berries moved once. One hour elapsed. A fresh stale request returned a stock error and a recovery step. |
| Desktop workshop | 37,046 scene, 52,128 scene with schema, 1,635 receipt | Separate instrumented run of `test_c2_desktop_bridge.py` with output capture disabled. Sizes include complete JSON-RPC frames. The eight replies totaled 131,788 bytes. |

The HTTP cases used the in-process app with narrative enforcement and PBEM off. The desktop test drove the stdio server through pipes. These observations do not establish a model's interpretation, client rendering, packaged behavior or latency on other machines. Keep the live conversation check open.

### C3 workshop prerequisites

The [standard desktop start](../standalone_player.py) enables the starter business offer. A [custom setup](../app.py) defaults the flag off. [Profile selection](../world_engine/business_setup.py) distinguishes the original sale, overhead, commission and current restocking versions. [Generation](../world_engine/procedural.py) calls [commission setup](../world_engine/commission_setup.py) for versions 3 and 4 before hashing. Version 4 additionally attempts supply links. The ability to buy a workshop and the ability to place an order have separate requirements.

Before expecting a two-tool order, trace the town-owned producer and its active public gold market, an open positive-duration delivery link, at least two ore and two timber, four gold for wages and eight gold for the customer. The worker must be an eligible living, visible local person. An explicit refusal excludes that worker. A return route, public supplier and listed inputs are additional supply requirements. These checks explain why an offer can be absent. They do not prove every seed can generate one.

See the [setting crosswalk and site comparisons](C3_SETTING_REQUIREMENTS.md) for normal desktop creation, explicit opt-in, unsupported geography, a disposable older save and the two-seed remote journeys. Confirm the actual employer, remaining inputs and open route when the player acts.

## Discovering equipment actions

The public context compiler exposes `equipment:character:<actor_id>` only in
that controlled character's private ENTITY scope. It comes from
`EquipmentKernel.snapshot_db(..., limit=16)` and contains canonical operation
rules plus currently owned, compatible item options. Equipped-unit detail is
not repeated there because the mandatory actor sheet already carries its
bounded `equipment.units` summary. The equipment item is optional WARM context
for ordinary reads; requesting `equipment.interact` promotes it to mandatory
HOT context. Mandatory equipment context is exact: if it cannot fit the caller's
context budget, compilation returns `CONTEXT_BUDGET_UNSAT` instead of truncating
the structure.

The headless player's `allowed_intents` discovery object publishes the current
public `catalog_hash` and identifies its `catalog_scope`. Clients may echo that
value as `expected_catalog_hash` on `act` (or with
`--expected-catalog-hash`) so the engine rejects stale action contracts before
execution. The existing headless observation continues to expose its bounded
player-owned gear snapshot; neither discovery path exposes NPC loadout policies
or global equipment internals.
