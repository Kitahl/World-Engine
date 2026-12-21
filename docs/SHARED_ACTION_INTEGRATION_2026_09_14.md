# Shared action integration — working-source handoff

Contract: `WE-ACTION-CONTRACT-2.5`. Database schema remains 32.
This is a source integration, not a released ZIP or live MyGPT qualification.

## Root cause and smallest shared fixes

The canonical registry already connected contracts, reference resolvers, domain
execution, time quotes and context projectors. Replacing it would create another
parallel interface. The remaining seams repaired here were:

1. **Budget-dependent discovery.** With the normal 14,000-character context
   budget, the minimal actor fixture omitted crafting, construction and
   institutions panels, among others. Those systems existed but ordinary context
   had no durable entry list. Public character turns now carry
   `action_discovery.entries`: 19 validated read requests across all 16 registered
   providers. It is independent of optional WARM panels, uses the existing entry
   conventions, and survives the closed narrative-enforce projection. No full
   domain data, hidden IDs, arbitrary parameters or new public endpoint.
2. **Discovery/execution disagreement.** Suggestions could advertise disabled
   campaign capabilities. `available_public_capabilities_db` now supplies the
   catalog filter, proposal filter and registered context-projector filter from
   the existing canonical public contract and saved enablement overrides.
   The read helper does not seed or mutate manifests. Newly registered defaults
   retain the same enabled behavior as the existing seeder.
3. **Visibility drift.** Shared SQL/Python visibility predicates now serve
   social, organizations, ordinary interactions, knowledge, companions,
   discovery, action references and proposal target lists. Lists filter before
   LIMIT; exact-reference paths agree. Locality, life state, control and domain
   feasibility remain their owners' checks. Explicit Unicode whitespace
   normalization is identical in both predicates.
4. **Recovery switch outside the registry.** Crafting, survival, justice and
   social now declare their existing durable receipt verifier in their provider
   descriptor. Router-owned time requires this hook at registration. The router
   derives the execution key and checks the registered verifier; it never reruns
   a provider to prove a commit. Provider-owned atomic time paths are unchanged.
5. **Stale replay menu.** Replayed public receipts refresh only their discovery
   list against current availability. Historical outcomes/context, persistent
   receipts, costs and world state are not rewritten or executed again.

PBEM's optional policy remains off. Canonical public actor, reference, resource,
revision and anti-forgery protections remain on. Entry availability is not a
claim that an actor may perform every operation, or that missing world content
exists. The LLM uses an entry to obtain authoritative domain options.

## Evidence

Two new regressions first failed on the old path: disabled capabilities were
suggested, and unresolved dialogue choices exposed hidden NPC names. Both pass
after the shared filters. Independent review then reproduced the stale replay
menu and SQL/Python whitespace disagreement; both received regressions and fixes.

Root runs before the final integration batch:

- Proposal + local HTTP + catalog: 14 passed, 22.07 seconds.
- Discovery + registry + recovery + proposals + catalog + instructions:
  33 passed, 41.23 seconds.
- Real local HTTP narrative pipeline: 2 passed, 5.36 seconds, with mode off and
  enforce. Both returned the discovery list and preserved clock/revision.
- Independent Sol recovery review: 24 SQLite guard probes across four providers,
  including wrong campaign, actor, key, action and absent receipt. Combined
  recovery/registry review: 36 passed, 20.08 seconds.

Measured complete HTTP response sizes in the minimal fixture (not a maximum):

| Response | UTF-8 bytes |
| --- | ---: |
| Whole turn, narrative off | 30,038 |
| Whole turn, narrative enforce | 11,723 |
| Compact discovery object | 1,622 |
| Complete capability catalog, including schemas | 103,317 |

These measurements do not assert an LLM context limit, story-quality guarantee,
or general simulation throughput. Test batches overlap and must not be summed.
An existing Starlette/httpx deprecation warning remains.

Final root integration batch: **243 passed in 71.33 seconds**, one existing
warning. It covers shared visibility, proposals, compact discovery, real local
HTTP, catalog, all four receipt-verifier guards, crash recovery, registry
validation, instruction size, structured errors and canonical action contracts.
This is a focused batch, not the complete repository suite.

Both OpenAPI templates were regenerated with the exporter's disposable database;
GPT instructions were updated together and remain within the builder size gate.
No player saves were used, reset or migrated for this work.

## Tooling and remaining scope

Librarian doctor passed: 11 entities, zero findings; committed identity
`542963cb10494e1694af03861b35594365df84a4`, catalog
`sha256:8f263c8fc2a115344d3fc17d5e8e33006d72245430783fa17b7245fa1cc24db4`.
`librarian:system:world-engine/runtime-action-routing` and its living-simulation
and presentation relationships were navigation aids, not certification of dirty
working files. The September 6 graph was likewise navigation only, with current
source read before changes. Sol/Terra handled distinct implementation and review
boundaries under root integration.

The checklist remains **22 VERIFIED, 93 PARTIAL, 43 MISSING**. This wave improves
shared access to existing systems, not the completeness of every system. No
extra boxes are earned for an empty options response. Business acquisition and
staffing, planting/livestock, companion task/combat behavior, and other incomplete
domain workflows still require their own existing-backend integration or missing
mechanics. Continue from the numbered evidence ledgers, not by rebuilding engines.

No complete source-suite or freshly extracted ZIP gate ran in this wave. Actual
MyGPT, Windows double-click/service behavior and live tunnel connectivity remain
unverified here. The previous live MyGPT attempt reported an offline ngrok
endpoint; these local HTTP tests do not repair or qualify that external boundary.
