# World Engine 5.7 desktop milestone, action contract 2.21

This update uses the current save's public choices. Existing saves keep their
ordinary routes, companion agreements and local governments. New powers,
contracts and travel modes require matching world data and player authority.

## Player actions

- Search the current choices with ordinary words such as “scout” or “purchase”.
  Similar offers can produce multiple matches. A quantity must match the offered
  quantity. Select a result, review its cost and approve it to take a turn.
  Search covers known phrases and visible choices. It cannot interpret arbitrary
  plans, spelling errors or negation.
- Search or listen for clues. Inspect or read the targets in the current scene.
  The discovery journal holds personal findings. The knowledge journal shows
  beliefs and confidence. Sharing a belief records transmission. It cannot
  establish truth, identify a lie or resolve a contradiction.
- Compare the travel time, fatigue, toll and fare before moving. A route may
  offer sneaking, crawling, climbing, jumping, swimming, diving, riding, driving,
  sailing or transit. Scout with Observe to find available shortcuts or recover
  your bearings. When lost, take the listed retreat route if one is available.
- Discuss terms after recruitment. The wage is paid once per accepted agreement.
  Local sale shares come from actual proceeds in the agreed currency while the
  companion is present and following. Linked paid duties have their own shifts
  and payment rules. Share supplies to move real inventory and retrieve only
  entrusted quantities. Review loyalty and withdrawals in party status.
- An authorized officeholder can consider a state charter, dependency, rivalry
  or reconstruction project. Review transfers and commitments before approval.
  Reconstruction needs player approval. Population changes follow world time.
- In a configured war, order an eligible levy to mobilize, receive supplies,
  equip or collect pay. Force reports show upkeep. A siege takes time and
  consumes supplies. A due battle can disrupt supplies and a garrison can
  strengthen occupation. Low morale and shortages can cause desertion.
  The evidence covers aggregate forces on two fronts in one war. Separate
  crew systems remain outside that evidence.

## World data and limits

| Area | Configuration and examples |
| --- | --- |
| Travel | Set link metadata `travel_modes` to a list of offers. A mode must be supported along the route. Mount, vehicle and ship require an inventory item. Transit requires a fare. `travel_modes_only` excludes ordinary travel. The accepted amount includes the toll and selected fare. See `tests/test_advanced_travel.py`. |
| Navigation and cargo | `travel_shortcut_minutes` and `travel_disorient` configure local exploration. Use `bulk_l` for item volume. Transport offers can set `max_cargo_kg` and `max_cargo_l`. Tests cover configured limits, not the completeness of every generated object's measurements. |
| Companions | Add `party_logistics_offers` to a willing NPC's stats. Each offer sets an ID, currency, wage, sale share in basis points, carry list and capacity. A restricted duty list further narrows otherwise eligible jobs. A party cannot promise more than 10,000 basis points in one currency. Payouts round down to six decimal places. Autonomy reviews require an opted-in consent policy. Only an opted-in adverse withdrawal can forfeit entrusted supplies. See `tests/test_party_logistics.py`. |
| Civic authority | State formation, tribute and rivalry require configured governments and relationships. Rebuilding uses a recorded damaged service after peace. See `tests/test_state_formation.py`. |
| Campaigns | Enable the relevant command kinds in the sovereign policy. Configure logistics on mobilization to enable ongoing rations, equipment, payroll and desertion. See `tests/test_warfare_logistics.py`. |

## Verification

The local integrated run `reports/checklist_runs/WE57_221_integrated_01/report.json`
passed 118 tests in 17 units. The 246 source inputs had the same fingerprint
before and after testing. The evidence update followed the run. Contract 2.21
has **81 verified, 57 partial and 20 missing rows** out of 158.

The low-level WEGEN-2 generation check initially failed on this checkout and
on the preceding 2.20 source archive. A recipe flag intended for current
starter profiles had changed the default generator payload. Restricting the
flag to the existing starter profile restored the expected legacy output.
The unchanged golden test and public generated-recipe test both passed.

The evidence tables beside `PLAYER_LIFE_MASTER_CHECKLIST.md` distinguish
verified, partial and missing behavior. The targeted groups in
`checklist_automation.json` are `choice-221`, `observation-221`, `travel-221`,
`bulk-221`, `party-221`, `state-221` and `warfare-221`. Their results apply
to disposable local worlds. They do not certify a live service, a published
plugin or the full regression suite.

The earlier 19-entry HTTP check predated the advancement, office and warfare
menus. The contract check now names every expected read action. The three
added options were exercised through both public router and HTTP narrative
projection, with private-data checks and unchanged canonical game state.
