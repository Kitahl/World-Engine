# Living-world expansion continuation

Date: 2026-09-06. Working target: next feature update after 5.7.0 CUSTOM SETTING
HOTFIX2. This is an implementation ledger, not a release-complete claim.

## Recovered authority and corrections

Continue `AUTONOMOUS_CIVILIZATION_BUILD_PLAN.md` and
`AUTONOMOUS_ITEM_MANAGEMENT_PLAN.md`, reconciled with
`CIVILIZATION_SCOPE_EVIDENCE_V570.md` and the current source. Their earlier
"qualification pending" text is historical: HOTFIX2 has a retained source and
clean-extracted focused qualification, while its baseline had separate full-suite
results. No old result qualifies the new feature changes in this ledger.

The initial development-HEAD Librarian catalog was empty. At the user's request,
a separate local snapshot of the delivered HOTFIX2 ZIP now has a validated
91-entity catalog and core index. Its commit is
`be390c9db5a33a5142ea38567db7a1de574d6cfe`; catalog digest is
`sha256:a6288d25d2f2e3f09aaa38add85e4dade1959c0c639cfbec117442b1ce90e055`.
Catalog module lookup works; optional Zoekt source search is unavailable.
That snapshot does not contain this unfinished expansion. No development branch
was committed or reset to create it. Direct source inspection and bounded AST
graphs remain necessary for current changes, and neither establishes runtime
correctness by itself.

The old geography-pack gate is superseded: custom fan-fiction settings require no
pack, hash, license declaration or research. Optional import integrity checks are
not a prerequisite for custom New Game. Keep HOTFIX2's setup/schema/save repairs.

## Existing features — extend, do not rebuild

Scheduled NPC goals and item consumption, procurement/shipments, equipment and
maintenance, funded settlement building, guilds, research/adoption, demographics,
migration, culture contact, and war/territory owner primitives already exist.
The missing work is additional decisions and their physical completion paths,
not another simulation engine or a second inventory/territory ledger.

## Remaining work and build order

| Lane | Required completed behavior | Current status |
| --- | --- | --- |
| A: Infrastructure | A real authority observes transport need, funds/reserves work, and completes roads/tunnels over time. Completion updates the same routes consumed by movement/logistics; cancellation and loss of authority preserve conservation. | Partial: funded roads between existing places now complete through all route owners; tunnels and new settlement geography remain open. |
| B: Polities and strategy | Eligible members and actual territorial control support an operational government; leadership/lifecycle have consequences. Military decisions use funded forces and existing war/deployment/raid/peace owners. | Partial: founding, current leadership and authored strategic adapters integrated. New-game defaults found governments; autonomous warfare outcomes remain open. |
| C: Item strategy | Due actors/institutions choose supported use, maintenance, procurement, crafting and stock placement using actual needs, inventories, recipes and authority. No free goods, instant transport or player takeover. | Partial: recurring stock-target production now uses Economy and normal scheduling; generated stations and input restock are installed. General storage/manual crafting/faction loadouts remain open. |
| D: Geographic settlement expansion | Found new persistent settlement locations and annex valid land without replacing an established atlas. Population, routes, food, water, work and services must connect to the new site. | Pending incremental atlas/ownership contract; a renamed existing location does not satisfy this. |
| E: Knowledge/invention | Setting-defined prerequisites, work and experimental outcomes can produce new supported capabilities and diffuse through actual contact. | Existing research retained; open-ended invention remains pending. |
| F: Broader item/creature support | Compatible creature actions, faction loadouts and storage/crafting strategies; optional explicit player delegation remains separate. | Profiles/primitives already exist; behavior completion tracked per implemented operation. |
| G: Scale and delivery | Bounded due work, long-vs-chunk/reopen parity, causal week/month checks, public observation, optional old-save activation, final artifact qualification. | Combined targeted checkpoint passed 48 tests including week/month scenarios; subsequent lifecycle amendment passed its independent regression and 25 affected checks. Release-checker approval and full artifact qualification remain pending. |

## Shared integration contract

Root owns overall integration, public bootstrap compatibility, migration
decisions and independent verification. Explicit Sol-high ownership covers
infrastructure/polity adapters and narrow domain-owner hooks; item strategy and
its engine/scheduler hooks; and versioned civilization/item new-game defaults.
Workers obtain approval before changing another lane's files.

- Prefer existing civilization scope generations, due times and receipts.
- Keep existing domain enums/schema where exclusive policy adapters suffice.
  Infrastructure can use a settlement scope with an `infrastructure` policy;
  polity strategy can use a strategy scope with a `polity` policy. Legacy policies
  must follow their unchanged adapters. Ambiguous combined policies are errors.
- Proposals are bounded, deterministic, read-only and contain exactly the
  coordinator's candidate fields. Recheck current authority/resources at execution.
- Politics owns timed projects, treasury commitments, control and military state.
  Economy owns stock/money/shipments and production. Spatial owners control atlas
  identity/topology; operators cannot award arbitrary travel-time improvements.
- No worker commits independently, advances another clock, publishes private
  diagnostics as narrative, or mutates a real player save in a fixture.
- Generated-new-game activation must use explicit assumptions and versioned
  defaults. Opening old saves does not silently seed policies or rebuild geography.
- Generality means reusable contracts over setting data, not arbitrary unvalidated
  effects, fabricated resources, or a claim to understand every fictional mechanic.

## Acceptance needed before any feature is marked done

Positive normal-scheduler execution and an observable domain consequence;
insufficient resources/invalid authority denial; replay and interrupted/reopened
work; no cross-campaign or player-character mutation; bounded processing; paired
chunked and whole advances where completion creates later due work. Independent
review attacks these boundaries. Do not sum overlapping test counts or equate
passing one configured fixture with completing the full feature roadmap.

## Current integration checkpoint (source frozen; not a release)

- Schema 30 adds only the item production-policy table and feature declaration;
  schema installation does not activate policies in existing saves.
- Profile 1.1 defaults are connected to normal promotion. Literal 1.0
  inputs remain supported without silently upgrading their generated behavior.
- Public bootstrap now uses the profile factory instead of a hardcoded item
  version. Idempotent retry uses the original promoted profile; a changed item
  enable/disable request remains a conflict.
- Production controls existing Economy producers and real recipe inventories;
  this is explicitly an unattended producer-clock station, not exclusive manual
  NPC crafting labor. Scope, effective-time settlement and backlog budgets are
  verified by the retained targeted scheduler tests.
- Infrastructure materializes roads between existing atlas places. Tunnels and
  new-settlement atlas expansion remain separate open work.
- Road completion tolerates a closed business in a surviving constructed building;
  completed-project receipts and exact physical tiles establish occupancy, not
  mutable service activity. The final independent regression passed.
- Polity decisions reuse Organization and Politics. Membership, succession,
  control and resource checks must remain coherent; writable descriptive labels
  alone are not authority. Autonomous battle outcomes are not invented.
- Bastion Hermes executed governed capability discovery through Sol. Native
  verification attempts did not produce a receipt; its canonical task remains
  UNRESOLVED/UNKNOWN. Direct engine verification is reported independently.

This ledger is not a release claim. Retain raw final qualification separately
from earlier worker tests and known-red review reproductions.
