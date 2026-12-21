# People, parties and local interactions

[Master checklist](PLAYER_LIFE_MASTER_CHECKLIST.md) · [Exact inputs](ACTION_CONTROLLER_INDEX.md) · [Desktop evidence](DESKTOP_ACCESS_226.md) · [Event and receipt examples](DESKTOP_OPERATION_TRACE_226.md)

These developer notes cover 62 operations in eight families. For a row with several commands, prefix the command with the family and a colon. The contract controls optional fields, limits and variants. Durations are in game minutes. A zero-minute action can still change persistent state.

## Controllers

The eligible player actor is the character controlled in the selected campaign. Use current public identifiers. A label alone grants no authority. The [reference resolver](../world_engine/action_references.py), [providers](../world_engine/public_action_providers.py) and [router](../world_engine/turn_router.py) handle the submitted command. The domain checks current eligibility. The [time rules](../world_engine/action_time.py) and provider determine who advances the clock.

| Path | Read and suggest | Stage and approve | Execute |
|---|---|---|---|
| Local desktop | Read current options and filter or select offline. | A local choice can be played locally. A pending bridge proposal requires a local decision. | [PlayerSession](../standalone_player.py) applies the turn through the server and returns the receipt. |
| Desktop LLM | A connected model can interpret language and ask the [bridge](../plugins/world-engine-desktop/stdio_server.py) for current options. | The bridge can submit a pending choice. It cannot grant approval. | The model can retrieve a receipt. Only the server can commit effects. Model interpretation and prose require a connected model. |
| Public HTTP | Request the scoped context or capabilities. A client can suggest an intent offline. | A plan checks the candidate. HTTP does not use the desktop inbox for approval. | Authenticated execution runs a public turn. Check the [observed controller](C12_RUNTIME_ACTIONS.md) before assuming a given HTTP route was exercised. |
| Autonomous | The simulation can react to outcomes without a model. | No general permission to act as the player or approve private proposals. | An NPC role, a mechanism operator and a player action are distinct. Direct autonomous invocation of these player commands is unknown unless an operator is traced separately. |

## Local opportunities and speech

| ID | Actor, target and prerequisites | Owner and consequence |
|---|---|---|
| `agency.affordance.execute` | Current actor's offered `affordance_id`. Requote against the world. | [AgencyKernel](../world_engine/agency.py#L1939) delegates to the mechanism executor. The operator owns inputs and time. The observed 120 minutes belong to one example. Check the mechanism receipt for effects and any discovery. |
| `npc.dialogue.context` | Visible living local `npc_id`, optional topic. The public router checks locality again before recording the conversation. | [Dialogue branch](../world_engine/turn_router.py#L3395) requests a narrative plan and writes `npc_interaction`. Five minutes in the sample. A conversation does not authorize the listener to give away an item or accept a contract. |

## Observation and knowledge

| Family | Commands and visible inputs | Result and consumer |
|---|---|---|
| [player.discovery.interact](../world_engine/player_discovery.py) | `options`, `journal`, `actions`. The last accepts capability, query and limit filters. | Actor-local read, zero. The journal and menu consume discoveries. The actions list is a suggestion. |
| Same | `search` 10, `listen` 5. Use the current place. `inspect` and `read` require the offered `target_id` and take zero. | The discovery kernel resolves observations and may write `player_discovery`, journal entries or learning. No finding is a possible outcome. |
| [player.knowledge.interact](../world_engine/player_knowledge.py#L328) | `options`, `journal`. Only the actor's beliefs and uncertainty. | Zero. Knowledge choices use prior beliefs, with no disclosure of canonical facts. |
| Same | `tell`, `share_secret`, `spread_rumor`, `lie`, `contradict`. Supply the eligible `fact_id` and a local `npc_id`. The speech channel must be offered for that belief and transfer history. | Five. The transfer records the statement and channel. The receiver's belief and subsequent conversation can change. Consult `information_transfer`. A statement is not proof of a world fact. |

## Party

[player.companions.interact](../world_engine/player_companions.py#L1256) owns agreements and duties. Use the offered NPC for all named actions. [Party logistics](../world_engine/party_logistics.py) governs terms and supplies.

| Commands | Eligibility and time | Persistent effects and consumers |
|---|---|---|
| `options`, `status`, `duty_options` | Zero. Duty choices require a specific companion. | Read eligible recruits, agreements or duties. No hiring or equipment change. |
| `recruit`, `dismiss` | Accepted local terms and required funds for recruitment, five. Existing party agreement for dismissal, zero. | Party membership changes. Party and travel projections use the result. |
| `accept_duty`, `end_duty` | A willing companion and offered `job_id` to start, five. Current duty to end, zero. | Duty records feed staffing and party availability. |
| `accept_combat_role`, `end_combat_role` | Eligible agreement, five to accept and zero to end. | Combat roles affect eligible participants. A party member alone does not supply attack authority. |
| `negotiate_terms`, `share_supply`, `return_supply` | Five. Use an offered `term_id` or valid `item_id` and `qty` held by the correct party. | Terms or holdings change. The logistics receipt records the result. Future sharing uses the new stock. |

## Physical interactions and crime

[player.interact](../world_engine/player_interactions.py#L33) handles the following actions. Public object commands use a visible, reachable `object_id` and a currently supported operation. The interaction reach limit is three metres.

| Commands | Inputs and time | Result and consumer |
|---|---|---|
| `options`, `inspect` | Zero. Inspect needs an object. | Read offers or object details. |
| `open`, `close`, `carry`, `activate`, `push`, `pull`, `place` | One. Supply direction for pushing or pulling and an available item for placement. | Object state, placement or inventory can change. Check `scene_object_interaction` and refresh nearby options. |
| `gift` | Local NPC and available item with optional quantity. One. | Transfer stock. Gratitude is directional, subject to guarded attitude and a 24-hour cooldown. Property claims have separate rules. |
| `sneak`, `pickpocket` | Local eligible NPC. One. | Detection and transfer depend on the server. A detected attempt can feed crime records. |
| `report_crime`, `investigate_crime`, `claim_bounty`, `surrender_crime` | Eligible `crime_id`. Five except investigation, which takes 30. | Case status, evidence and a funded reward depend on the crime owner. A report is distinct from a conviction. |
| `rent_lodging` | Current `service_id`, capacity and available payment. The service quotes duration up to 1,440. | Payment and reservation feed lodging availability. The sample lasted 60. |

[player.justice.interact](../world_engine/player_justice.py#L63) checks the character's current case and restrictions. `options` and `status` read them at zero cost. The other commands use `case_id`. The justice kernel resolves the outcome. Check `justice_action` and refresh the restriction before attempting travel.

| Command | Case guard | Time |
|---|---|---|
| `surrender` | Open or fugitive | 5 |
| `comply` | Adjudicated, disposition still unapplied | 5 |
| `negotiate` | Open, surrendered or arrested | 10 |
| `attempt_escape` | In custody for this case | 5 |
| `attempt_conceal` | Open or fugitive and outside custody for this case | 5 |

## Social and household

[player.social.interact](../world_engine/player_social.py#L311) returns `options` at zero. Every social attempt requires an eligible NPC. The [household rules](../world_engine/households.py) check consent, status and existing relationships. The household record and active save determine who can continue.

| Commands | Inputs and time | Result and consumer |
|---|---|---|
| `attempt` | NPC and approach, optional topic or offered terms. Five. | A social check can lead to authored help, directions or barter. Consult `player_social_attempt`. |
| `court`, `marry`, `separate`, `form_household` | NPC and current eligibility for that relationship step. Five. | Accepted changes affect household status and later options. Check `player_household`. |
| `accept_dependent`, `support_dependent` | Eligible dependent, existing relationship and required support resources where applicable. Five. | Household obligations and support change. |
| `retire`, `continue_successor` | Offered `successor_id` and a valid retirement or death handoff. Zero. | Bind the successor, refresh the active character and keep the prior character's pending requests and receipts private. |

The linked trace records one observed execution for each ID. Different terms, concealed targets, delayed consumers, conflicting claims and autonomous behavior need their own evidence.
