# Checklist 113–132 civic/civilization reconciliation

This is a current-source, conjunct-by-conjunct reconciliation. It does not
change the master checklist. A row is not called complete when only some of its
verbs are exercised. Rows 124–132 describe autonomous settlement/civilization
simulation, so those rows do **not** require a direct player command unless the
wording itself says that the player chooses or directs the action.

## New controlled-character cascade

[`test_public_association_donations_feed_autonomous_capacity_migration_and_development`](../tests/test_checklist_civic_cascades.py#L348)
uses the registered public turn surface for every claimed player mutation:

1. The controlled character forms a public association, invites a willing local
   NPC, creates and assigns a ranked role, configures bounded resource policy,
   contributes 10 gp and two timber, and reads the resulting shared treasury and
   item store.
2. `player.organization_civic.interact` plans a money donation with no change to
   campaign time/revision, balances, inventories, projects, or command receipts.
   Executing the public money and item donations moves the association's actual
   assets into the association's server-derived, locally controlled settlement.
3. Transfers conserve the tracked 20 gp/four timber: after contributions the
   association owns 10 gp/two timber, and after civic donation the association
   owns zero while the settlement owns exactly 10 gp/two timber.
4. Reopening and repeating the same public civic execution key returns the same
   steps with `idempotent_replay=true` and causes no ledger, time, project, or
   receipt change.
5. A narrow three-day autonomous advance uses those donated assets through the
   existing municipal-budget commitment machinery. Exactly one housing project
   and one research project complete; currency and material commitments are
   consumed and labor commitments are released. This is ordinary project
   spending, not a conservation failure: the final decrease is exactly the
   combined project cost (10 gp/two timber).
6. The housing completion creates one active +10 housing-capacity contribution.
   Population then migrates from the overcrowded linked origin to the expanded
   town while the two-settlement population remains exactly 30.
7. The completed research is adopted once and changes the real workshop rate
   from one to two batches/day. A second reopen retains both completed projects,
   capacity and the single adoption, with a clean foreign-key check.

The fixture authoritatively seeds geography, government control, population,
civilization scopes, blueprints/programs and a producer. Those setup writes are
not evidence that a player can author civic policy, control, settlement plans,
or research programs. The evidence is instead the public character's bounded
association/resource/civic actions and their durable downstream use by the
already-existing autonomous mechanisms.

[`test_ranked_officer_does_not_replace_founder_resource_authority_until_step_down`](../tests/test_checklist_civic_cascades.py#L584)
also fixes the authority interpretation used by this evidence. Creating a
rank-99 officer does not silently depose the designated founder or grant the
officer leader-only resource policy authority. The founder's public policy
mutation succeeds. After an explicit public `step_down`, the former founder's
same request is hidden at the public boundary as
`ACTION_REFERENCE_NOT_AVAILABLE`, while a direct domain
check proves the designated NPC successor now owns canonical authority. That
last direct NPC call is kernel-level authority evidence only, not proof of an
NPC-controlled or player-bypass public action.

## Numbered findings

| Item | Current finding | Precisely proved | Still missing or not claimed |
|---:|---|---|---|
| 113 | **Supported** | Public controlled-character `form`, eligible local-public `join`, `leave`, and bounded `disband` persist and survive reopen ([existing public lifecycle test](../tests/test_player_organizations.py#L394)). | This does not make administrative faction editing public. |
| 114 | **Partial** | Public invitation evaluates a local NPC's independent willingness/relationship and records acceptance or refusal ([recruitment test](../tests/test_player_organizations.py#L360)); the new cascade uses an actually willing NPC. | No dues, wage, reward, or other recruitment incentive contract is demonstrated. |
| 115 | **Supported for explicit succession** | Public role creation/assignment, rank, rules, leadership checks and explicit `step_down` are durable ([role/rule test](../tests/test_player_organizations.py#L438), [step-down test](../tests/test_player_organizations.py#L484)). The new authority regression proves rank alone is not succession, then proves old-leader denial and genuine successor authority after `step_down`. | Automatic death/incapacity succession is not exercised by this new test, so it is not added as evidence here. |
| 116 | **Partial; stale ledger corrected** | Public contributions populate real shared association money/items; public civic donations spend those same holdings; status, transfer conservation, plan purity, replay and reopen are tested end to end. This replaces the stale claim that no public donation/shared-fund action exists. | Periodic dues and acquisition/management of organization premises remain unproved. |
| 117 | **Missing** | No new evidence. | No public organization meeting, ceremony, performance, or festival flow is exercised. |
| 118 | **Partial** | Organization objectives are persisted, and configured civilization scopes can autonomously pursue funded collective projects. | No public delegation of a specific organization job/member task is proved, and the fixture-authored civic scopes are not presented as organization orders. |
| 119 | **Partial** | Existing society scheduling can causally form and dissolve qualifying guild organizations ([society tests](../tests/test_civilization_society.py#L442), [dissolution test](../tests/test_civilization_society.py#L780)). | No player-experienced schism or organization rivalry is demonstrated; ordinary formation/dissolution is not relabeled as either. |
| 120 | **Missing as a player capability** | Polity/government authority and lawful successor records exist internally ([polity succession test](../tests/test_civilization_polities.py#L267)). | No controlled-character path to gain citizenship, office, patronage, or political influence is proved. |
| 121 | **Partial; public-works funding now proved** | The public character moves actual association money/materials into a civic ledger; autonomous municipal commitments then consume them to complete a physical housing service. Existing tests separately qualify public provider registration and civic-ledger/project compatibility ([provider test](../tests/test_player_organization_civics.py#L112), [commitment-ledger test](../tests/test_player_organization_civics.py#L166)). | Petitioning, campaigning, legislating and public administration are not exercised. Donation does not grant authority to choose the fixture-authored project. |
| 122 | **Missing as a player capability** | Internal diplomacy/peace machinery is outside this cascade. | No controlled-character negotiation of treaties, borders, access, alliances, or peace is proved. |
| 123 | **Missing as a player capability** | Internal control, polity and war records are not treated as player authorization. | No controlled-character rebellion, defection, independence, or government-support action is proved. |
| 124 | **Autonomous mechanism supported** | Existing expansion evidence proves a pure bounded proposal and elapsed founding that requires an eligible real site, withdraws real source population, consumes exact money/supplies/labor, creates the new location, and conserves transferred assets ([expansion completion test](../tests/test_civilization_expansion.py#L167)). | This is configured autonomous simulation, not a player-selected colony. “Land” is evidenced as eligible/reserved spatial site, not a purchasable land-title item. |
| 125 | **Autonomous mechanism supported by combined evidence** | The new cascade proves funded housing/service capacity and changed production. Existing settlement-planning tests cover other service-pressure construction ([settlement test](../tests/test_civilization_settlement_planning.py#L218)); infrastructure tests prove funded route construction and durable route ownership ([infrastructure completion test](../tests/test_civilization_infrastructure.py#L297)). | The player funds but does not directly select the fixture-authored blueprint/research. No claim is made that every service or infrastructure subtype exists. |
| 126 | **Autonomous mechanism supported** | The new cascade proves capacity attracts migrants, relieves a linked overcrowded origin, and conserves total population. Existing population tests independently prove link/pull requirements, destination-capacity caps and food/housing/water shortage pressure ([migration test](../tests/test_v470_population.py#L264), [capacity test](../tests/test_v470_population.py#L280), [shortage test](../tests/test_v470_population.py#L288)). | Catastrophic demographic collapse is not claimed; “depopulation” here is measured out-migration from the origin. |
| 127 | **Autonomous mechanism supported by combined evidence** | The new cascade proves funded technology research, once-only adoption and real production specialization (one to two batches/day). Existing society formation supplies a distinct institution/guild mechanism. | These are configured autonomous choices; there is no controlled-character technology or specialization selector. |
| 128 | **Partial autonomous mechanism** | Existing polity founding creates a constituent government without falsely creating new sovereignty ([polity founding test](../tests/test_civilization_polities.py#L114)). | Dependencies and rival-power formation are not proved, so this conjunctive row is not complete. |
| 129 | **Partial autonomous/domain mechanism** | Existing politics tests prove resource-backed mobilization and route/supply-backed force deployment ([mobilization test](../tests/test_civilization_polities.py#L312), [deployment test](../tests/test_civilization_polities.py#L366)). | The full recruit/equip/pay/supply chain for both armies **and crews** is not demonstrated as one autonomous scenario. |
| 130 | **Partial autonomous/domain mechanism** | Existing elapsed warfare tests prove real-arrival raids, deployed defense, loss conservation, and an autonomous scheduler chain through control ([raid timing test](../tests/test_civilization_warfare.py#L283), [defense test](../tests/test_civilization_warfare.py#L397), [scheduler test](../tests/test_civilization_warfare.py#L700)). | A distinct siege mechanic and a multi-operation campaign are not proved; a raid is not relabeled as either. |
| 131 | **Partial autonomous/domain mechanism** | Existing warfare evidence covers supply-sensitive deployment, conserved force/cohort/commitment losses, and occupation/control outcome. | No explicit supply-line disruption or desertion mechanic is proved, so occupation alone cannot complete the row. |
| 132 | **Partial autonomous observation** | Durable construction/development and autonomous organization formation/dissolution demonstrate some rise/decline state change that survives scheduling/reopen. | No conflict-damage-to-reconstruction causal scenario is proved, and ordinary dissolution is not sufficient evidence for a general civilization rise/decline lifecycle. |

## Resulting checklist movement

The strongest fair upgrades are item 116 (public donations and shared
money/items are real), item 121's **fund public works** subpart, and the
autonomous evidence for items 125–127. Items 113 and explicit item-115
succession remain well supported. Items with untested conjuncts remain partial
or missing; this document deliberately does not convert those partials into
whole-row checkmarks.
