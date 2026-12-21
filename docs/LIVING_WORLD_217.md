# Living world controls, contract 2.17

Work against 542963cb and the local adapters. Use existing saves without granting new authority.

- [x] Animal response. An eligible individual retreats along a public link. Its new location persists.
- [x] Habitat. Damage suspends regeneration. Restoration reinstates the configured daily rate. The stock rule applies seasonality.
- [x] Field exposure. Blight reduces harvest across reopen and replay. Late harvest loses yield in the field.
- [x] Diplomacy. A leader can decide incoming payment and peace proposals. Verify the obligation and end of war.
- [x] Legislation. A local ruler can enact an offered restitution cap. Justice rejects a higher award.
- [x] Business. A market owner can change both multipliers. A subsequent customer trade uses the new quote.

Evidence lives in test_wildlife_behavior.py, test_farming_hazards.py, test_civic_policy.py and test_business_management.py. The checks above cover these specific actions only. See the master checklist for the full scope.

## Authoring and limits

The new desktop starter stock includes wilderness_habitat_regen_per_day. Existing worlds need a public aggregate resource with a matching regeneration rule and that positive baseline rate. Individual wildlife needs wilderness_creature and wilderness_retreat_location in its stats, plus a reachable public refuge within ten minutes.

Economy samples managed fields hourly. A warm, humid hour models pest pressure directly. This is a gameplay assumption. Severe storms, temperature extremes, fire, flood, blight and drought can reduce yield. Spoilage starts 24 hours after maturity. Loss stops at a 5% harvestable reserve. Stored inventory does not decay through this rule.

Market controls require an active local market owned by the selected character. A workshop alone does not grant them. The civic menu requires lawful local leadership and an eligible proposal. A restitution bill uses civic_legislation on the polity profile. See the fixtures for complete examples.

## Open

Build 13, Windows 217b, passed a fresh extraction and WorldEngineBridge.exe --isolated-smoke with two disposable slots, habitat changes, procurement, planting, hunting, cooking, movement and bridge replay. The source test batches overlap. 197 desktop and contract checks passed, followed by 188 checks including the storm case and a contract rerun. Separate runs passed 10 crop, 10 business, 3 wildlife and 2 policy checks. The build logged a missing tzdata import and the bridge logged an unresolved lifespan annotation. The live ChatGPT Desktop host, other machines and the full regression suite remain unverified.

Autonomous animal life cycles, fighting or evading wildlife, general service businesses, petitions, campaigns, counteroffers, border changes and alliances remain open. Contract 2.17 does not retrofit missing scenario content into saves.
