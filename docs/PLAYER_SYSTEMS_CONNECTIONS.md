# Business, farming, companions and crime: player connections

Source integration, 2026-09-13. Contract `WE-ACTION-CONTRACT-2.3`, schema 32.
No new HTTP/GPT Action endpoint was added. The existing public turn registry
generates discovery, typed validation and dispatch for the new capabilities.

## What a player can now do

| System | Real public path | Existing backend reused | Limit |
|---|---|---|---|
| Business | Discover/status/supervise an owned local producer | Economy producers, scheduled recipe transforms, owner inventory and transaction receipts | No business purchase, customer simulation, staffing or invented revenue. The interval may produce zero output. |
| Farming | Inspect/work an explicitly opted-in owned local extractor for 60 minutes | Resource stocks, regeneration, existing extractor scheduler and world clock | No crop planting/stages, livestock or weather-dependent yield. Current weather is display-only. |
| Companions | Discover a willing NPC's offer, recruit, follow direct accessible routes, dismiss/resume | Existing NPC state, owner balances, route/access checks and transactional actor movement | New consent/receipt tables were necessary: no follow backend existed. Max four active/paused agreements; no combat allies, supply sharing, wages or independent speed parity. |
| Crime | Surrender, negotiate a server offer, pay an accepted evidence-qualified settlement and leave that case's custody | Existing justice adjudication, restitution, custody and payment ledgers | Failed negotiation does not convict. Insufficient funds do not close the case. Other custody cases remain active. No automatic court/sentencing AI is claimed. |

Business/farm operation advances the normal simulation exactly once. It does
not invoke an extra manual production transform after scheduled production.
Players cannot create producers, ownership, crop stocks or consenting NPCs by
putting new fields in these actions. Setting authoring supplies actual resources
and offers; the adapter only acts on engine-approved records.

## Defects caught during integration

- Avoided double production from calling a manual recipe after the same interval
  had already advanced the autonomous producer.
- Moved farming receipt-schema creation to engine startup; action-time
  `executescript` could otherwise break transaction atomicity.
- Companion recruitment filters hidden/nonpublic NPCs; following checks custody,
  live consent, presence and the same direct accessible edge instead of teleporting.
- Accepted public settlement used to require an unexposed admin adjudication;
  evidence-qualified server settlements are now payable through public comply.
- Paying restitution previously left surrender custody active; release now
  affects only that paid case, not another pending case.

## Verification

- Root public contract/error/movement/justice integration: **153 passed**, one
  existing Starlette/httpx deprecation warning.
- Root new business/farming/companion/settlement scenarios together: **19 passed**.
- Final isolated settlement regression: **4 passed in 23.98 seconds**, including
  failed negotiation, insufficient funds, and multiple custody cases. This
  overlaps the settlement case in the 19-test run; counts are not additive.
- OpenAPI exports regenerated using the exporter’s disposable database.

These are isolated source tests, not a live MyGPT or Windows launcher run.
The full suite and extracted release ZIP remain unqualified. No player save was
reset or used as a test fixture.
