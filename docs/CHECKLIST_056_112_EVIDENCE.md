# Checklist 056–112 evidence

Audit date: 2026-09-13. Scope: the public controlled-character turn contract
only. This audit does not treat trusted/admin providers, PBEM policy, or an
internal table as player capability. `VERIFIED` means an automated scenario
entered through `resolve_turn(..., enforce_pbem=True)`, made the listed
consequence durable, and checked its result. `PARTIAL` means at least one
material part is proven but the entire conjunctive checklist row is not.
`MISSING` means no player-facing contract/provider chain was found.

The Repository Librarian doctor was clean for commit
`542963cb10494e1694af03861b35594365df84a4`; its current routing catalog names
`librarian:system:world-engine/runtime-action-routing` and
`librarian:workflow:world-engine/release-qa` as the relevant catalog entries.
The catalog is boundary evidence, not runtime qualification.

## Result

| Status | Count |
|---|---:|
| VERIFIED | 32 |
| PARTIAL | 18 |
| MISSING | 7 |
| Total | 57 |

| # | Status | Public path and persisted consequence / exact limitation |
|---:|---|---|
| 56 | VERIFIED (E056) | `economy.interact` supports browse/quote/buy/sell and now server-quoted `barter`; `test_public_market_barter.py` proves a fractional 3 apples for 1.5 bread exchange, real inventory/currency movement, `economy_transactions` receipt, event, 10-minute time, replay safety, and unavailable-offer rollback. |
| 57 | VERIFIED (E057) | Public workshop acquisition and operation are proven by E058. test_business_management.py verifies market-wide repricing and later purchases and sales. Staffing and overhead have separate checks. test_business_services.py covers a character-owned inn, paid rentals and replay. |
| 58 | VERIFIED (E058) | tests/test_starter_workshop_loop.py uses public controlled turns to buy the generated 25 gp workshop and grain, resume and operate it, verify real output, enable overhead, settle a 1 gp transfer exactly once across replay, and sell two provisions for credited revenue. |
| 59 | VERIFIED | test_finance_223.py exercises fixed local credit, lending, collection, one tax and insolvency recovery via paid shifts. test_player_possessions_public.py covers storage rent. |
| 60 | VERIFIED (E060) | Public possessions options/dispatch/shipment_status provide fractional goods and paid freight, delayed delivery/loss, ownership, replay and reopen. The new-game paid-depot bridge is now independently verified: existing shipping 6 passed and generated authoring/HTTP rental-to-retrieval 4 passed on 2026-09-15. Discovery exposes named rental requirements; leases cover actual hourly settlement rather than only physical ETA; offers/receipts/status agree on timing. No runtime fixture injection is needed for the generated route. test_business_routes.py verifies acceptance of an offered route, payment, pause, delivery and mill consumption. |
| 61 | VERIFIED | 2.26 tests/test_commission_competition.py, test_commission_restock.py and test_workshop_supply_limits.py. Public purchases compete with an active order. At unchanged zero stock unmet consumption raises prices. Only a live shortage causes a funded town order, arrival restores production. Covers demand pressure and an order for inputs, not changes to baseline daily consumption. |
| 62 | VERIFIED (E062) | Public options/observe discovers finite local resource targets and public forage transfers real stock into inventory with time/replay controls (`tests/test_player_wilderness.py`). The generic item path covers herbs/fuel without setting-specific resource classes. |
| 63 | PARTIAL | `player.wilderness.interact` exposes `hunt`, `fish`, and `trap` only for actor-observed finite resource nodes that explicitly advertise the method. Focused tests prove real tools/permissions, fixed time, stock/inventory conservation, replay, post-time revalidation, and that a visible wildlife NPC is not silently treated as prey. Animal populations, tracking, prey behavior, and creature drops remain absent. |
| 64 | VERIFIED (E064) | Public generic harvest supports log/mine/quarry/excavate only when the observed node advertises the method and its permission/tool/labor requirements; successful harvest persists finite stock/inventory/event/time/replay (`tests/test_player_wilderness.py`). |
| 65 | VERIFIED (E065) | The same public harvest witness proves node depletion and stored regeneration state/reopen behavior (`tests/test_player_wilderness.py`). |
| 66 | VERIFIED | 2.26 tests/test_material_chain.py. Public logging, loaded walk to a private mill warehouse, deposit, reopen, withdrawal and station-gated processing of two timbers into four boards. Blocked remote storage and inaccessible inputs. Configured scene. |
| 67 | VERIFIED (E067) | `test_player_recipe_learning.py` proves actor-specific recipe knowledge from public reading and teaching in the existing Rules ledger, replay/reopen, and fail-closed stale gates. Its combined book-to-craft scenario rejects missing station and functional tool unit, then consumes ingredients and exactly 15 minutes. Root: 4 passed on 2026-09-14. Existing six-profile prerequisite tests cover workshops/tools/qualifications. |
| 68 | VERIFIED (E068) | All six food/medicine/clothing/tool/furniture/weapon profiles execute through public turns in `test_player_crafting_prerequisites.py`, consuming real ingredients, preserving tools, charging exactly 15 minutes and replaying without duplicate effects after reopen. Station/tool/qualification absence and equipment-bound inputs are tested separately. This is deterministic crafting, not quality/failure/waste. |
| 69 | VERIFIED | 2.24 tests/test_craft_grades_224.py. Graded craft through /api/turn spends ingredients and four hours once. Forced samples produce only scrap, standard or fine inventory. Replay and reopen preserve output. Authored recipes only. |
| 70 | PARTIAL | Public equipment repair exists for authored service profiles; modification/salvage/dismantle/recycling are absent. |
| 71 | VERIFIED | 2.25 tests/test_commission_delivery.py, test_commission_blockers.py and test_commission_authored.py. A local customer places one order, supervises two paid batches from existing stock, ships, travels and pays the balance on pickup. Replay and reopen preserve amounts. Only eligible configured workshops and direct freight. No unattended sourcing or exclusive reservation. |
| 72 | PARTIAL | `player.housing.interact` uses an existing character development right, but does not buy/rent/inherit/claim land. |
| 73 | PARTIAL | Housing quote/start validates a specific right and blueprint; it is not a general terrain/space/environment suitability inspection. |
| 74 | VERIFIED (pre-existing) | The checklist’s existing MyGPT evidence plus `tests/test_player_housing.py` cover player-owned material/labor/time construction and persisted receipt. |
| 75 | VERIFIED (E075) | `player.construction.interact` quotes, starts and works four authored facility categories: workshop, shop, storage and public facility. `test_public_workshop_crafting_chain.py::test_publicly_build_four_facility_types_with_real_cost_and_interior` proves actual currency/material costs, completion, persisted service/interior, reopen and public movement inside for all four. This row requires building them, not all downstream business operations. Root reran the full test file on 2026-09-14. |
| 76 | MISSING | No public road/bridge/well/wall/irrigation/tunnel construction contract. |
| 77 | VERIFIED (E077) | Public housing work is resumable and interruption-aware; test_construction_management.py confirms owner pause and resume, repair, renovation and expansion with quoted costs on eligible structures. |
| 78 | PARTIAL | A completed property can be occupied/vacated, entered through the canonical route graph and used for private item storage. Furnishing and broader room/building operations remain absent. |
| 79 | MISSING | No public sale/lease/abandon/demolish/inheritance property lifecycle. |
| 80 | VERIFIED (E080) | test_seasonal_crop.py uses public field preparation, planting, irrigation and timed harvest. Winter growth stayed fixed across spring and reopen. A zero rate blocked planting before seed or time was spent. Weather damage remains separate. |
| 81 | VERIFIED (E081) | test_farming_hazards.py covers blight, severe weather, warm humid pest pressure and delayed harvest spoilage through public turns. Applies to crops in the field only. |
| 82 | VERIFIED (E082) | test_animal_husbandry.py proves feeding, pasture assignment, training and birth with ownership. |
| 83 | VERIFIED (E083) | test_animal_husbandry.py proves fodder transfer, grazing and milk collection without duplicate grants. |
| 84 | VERIFIED (E084) | test_wildlife_behavior.py confirms observation changes after an animal retreats. test_ecology_observation.py covers real stock and individual sightings. Contract 2.8: `observe_wildlife` records actor-private historical sightings of local, living, explicitly visible wildlife in the existing knowledge journal. Public/reopen/replay/rollback and visibility checks pass; options/planning remain read-only. Ecology/migration remain outside this bridge. See `CHECKLIST_AUTOMATION_HANDOFF_2026_09_14.md`. |
| 85 | VERIFIED (E085) | test_wildlife_ecology.py covers daily feeding, territorial patrol, nesting and migration over actual links. |
| 86 | VERIFIED (E086) | test_wildlife_ecology.py covers aggregate prey depletion and competition for one food unit. |
| 87 | VERIFIED (E087) | test_wildlife_behavior.py confirms approach and retreat. test_wildlife_encounter.py verifies an authored attack and persisted HP loss. No separate evasion verb. |
| 88 | VERIFIED (E088) | test_animal_husbandry.py proves handling, ownership and exclusion of unmarked or concealed animals. |
| 89 | VERIFIED | 2.24 tests/test_succession_flora_223.py. Public observation of a configured patch after daily advances, replay and reopening shows seedlings, saplings and adults. Woodland when 2 × adults ≥ capacity, otherwise scrub when 3 × (adults + saplings) ≥ capacity. No stock creation or cross-patch dispersal. |
| 90 | VERIFIED (E090) | test_wildlife_behavior.py confirms suspended stock recovery, restored daily growth, observation and replay after reopening. Requires an eligible habitat and stock rule. |
| 91 | VERIFIED (E091) | test_ecology_observation.py reports one visible otter alongside 3.5 units of trout. After a day and reopen, replay preserved the old reading and fresh observation reported 5.5. Private, foreign and remote stocks stayed hidden. |
| 92 | VERIFIED (E092) | tests/test_standalone_wait.py observes finite wild mint growing from 2 to 5 over an approved 1440-minute wait. Read-only inspection, hidden and remote exclusions, reopen, replay and character isolation passed. No wildlife migration claim. |
| 93 | PARTIAL | `player.interact:sneak` is a local, rolled stealth action; hide/trespass/disguise and a full evasion loop are absent. |
| 94 | PARTIAL | `player.interact:pickpocket` moves an actual unknown asset or records detected theft (`tests/test_public_player_interaction_loop.py`); burglary and recovery of stolen property are absent. |
| 95 | MISSING | No public lock/security bypass contract. |
| 96 | MISSING | No public smuggling/fraud/forgery/sabotage contract. |
| 97 | PARTIAL | Public authored combat activities can damage and persist combat outcomes, but no end-to-end player homicide/assault consequence contract is qualified. |
| 98 | VERIFIED (E098) | A detected public pickpocket persists crime evidence and a witness; a local recorded character witness can discover only that crime and use `player.interact:report_crime`, which persists report status/receipt/event/time and replays after reopen (`tests/test_public_crime_reporting.py`). |
| 99 | VERIFIED (E099) | A local reported crime with authoritative evidence may be investigated once by the player; it persists the investigator and discloses only the recorded suspect. The investigator can then claim the real bounty from the jurisdiction balance, with event/time/reopen replay proof (`tests/test_public_crime_reporting.py`). |
| 100 | PARTIAL | Public surrender/negotiation now leads to evidence-qualified server restitution, public payment and case-specific custody release. Full court/arrest/sentencing autonomy is not complete. |
| 101 | PARTIAL | A public combatant can withdraw only from an edge with no adjacent capable foe, and a locally reported self-offense can be surrendered into persistent case state (`tests/test_public_npc_combat.py`, `tests/test_public_crime_reporting.py`); concealment/negotiated resolution are absent. |
| 102 | PARTIAL | Public local duels can start and legally withdraw; joining, general avoidance, and broader escape are not exposed. |
| 103 | VERIFIED (E103) | `rules.generic:resolve_activity` resolves an owned, authored basic strike in public combat with server roll/cost/targeting and durable rules/combat effects (`tests/test_live_qa_combat_boundaries.py`). |
| 104 | PARTIAL | Public contiguous combat movement uses persistent positions; pursuit, cover use, and terrain exploitation are not qualified together. |
| 105 | PARTIAL | The authored activity kernel can model rule-permitted effects, but no public contract/test qualifies the listed grapple/restraint/shove/disarm/incapacitation set. |
| 106 | VERIFIED | test_party_encounter.py uses a desktop choice to start with two opponents. The server adds a separately consenting ally. All four take damaging turns. Reopen preserves HP and replay cannot duplicate the round. |
| 107 | PARTIAL | Legal withdrawal is proven; morale/surrender/pursuit are not public mechanisms. |
| 108 | PARTIAL | Rules own death saves/rest/healing and combat terminal state, but rescue/aftermath/possessions are not a qualified public chain. |
| 109 | PARTIAL | Public companion offers/recruit/dismiss use explicit NPC willingness, real joining fees and persisted contracts. Specialist/guard combat duties remain incomplete. |
| 110 | VERIFIED | `test_party_logistics.py` plans exact authored terms, pays an upfront wage once and settles 25% of an actual local sale. An excessive combined share and an excluded duty fail. `test_player_companion_duties.py` checks consent, reservation, paid work, replay and reopening. Negotiation selects authored offers. |
| 111 | VERIFIED | `test_party_logistics.py` moves bread from the player to a companion, travels together, reopens and retrieves only entrusted stock. `test_player_companion_duties.py` assigns an eligible paid shift, pauses following and pays once after elapsed time. Arbitrary tactical orders remain outside this scope. |
| 112 | VERIFIED | `test_party_logistics.py` distinguishes refusal for low willingness or pay from acceptance. Repeated public insults strain loyalty. An elapsed consent review ends following. Matched cases show an opted-in betrayal forfeits the entrusted unit while ordinary withdrawal leaves it retrievable. Both preserve the NPC's own stock. |

## E056 contract and safety gates

The addition is a base market mechanism, not setting content: `barter` accepts
only a public local market’s two listed item IDs and positive fractional
quantities. It is discoverable in the same canonical `economy.interact` schema
and `barter` intent alias as the existing market verbs; it does not add a GPT
Action operation. The provider derives both values from the market’s existing
buy/sell quotes, checks both real inventories, settles only the difference
through the finite currency ledgers, then records one idempotent transaction
and event in the same write transaction. It neither accepts a caller price nor
reveals arbitrary merchant inventory. The public reference resolver rejects a
non-listed offer before mechanics; the provider repeats feasibility under its
write lock. The scenario reopens the SQLite save, proves the persisted
inventory/receipt replays once, and asserts that the player result and market
projection omit merchant owner/balance/stock internals. The action-operation
count remains five.

The focused execution command was:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_public_market_barter.py -vv --tb=short
```

Result: `4 passed in 7.14s` on Python 3.13.15 / pytest 9.1.1.

The focused release surface guard also passed:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_v570_release_package.py::test_v570_openapi_gate_keeps_exactly_all_five_public_operations -q
```

Result: `1 passed in 0.72s`.

## E098 witness-report bridge

`report_crime` is a generic local evidence adapter, not a justice-system
shortcut. It admits only a crime already in the authoritative `crimes` ledger
whose jurisdiction is the controlled character's location and whose witness
list already contains that character. `options` projects only those reportable
IDs/offenses/statuses. Reporting records the character once in the crime
metadata, transitions an open crime to `reported`, emits a durable
`crime_report` event, and has a server-owned five-minute cost. It reveals no
offender identity, private evidence, or unrelated crimes. The focused public
witness passed `1 passed in 4.20s`.

## E099 investigation and bounty bridge

`investigate_crime` admits only a local `reported` crime with nonzero existing
evidence. It records the investigator and exposes the already-authoritative
offender as a suspect only after that gate; it does not search arbitrary crimes
or enumerate private offender state. `claim_bounty` requires that persisted
investigator record and transfers the stored bounty from the jurisdiction's
actual location balance through `EconomyKernel`; a second claim is rejected.
The focused witness also reopens the save and replays the public claim receipt:
`4 passed in 10.82s` including the canonical barter-alias fixture and a
persisted self-surrender witness. This makes #101 concrete but not complete:
the engine does not claim concealment or negotiated resolution.

## Boundaries intentionally retained

PBEM remains disabled as a gameplay authority. These witnesses use the
public-action boundary (`enforce_pbem=True`) solely to exercise actor/save/
reference admission; no PBEM route was added or re-enabled. A trusted provider
or table does not upgrade any MISSING/PARTIAL row above.
