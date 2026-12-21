# World Engine 5.7 desktop milestone, action contract 2.20

The public checklist has 65 verified rows, 70 partial and 23 missing. This is 41.1% of numbered rows. It does not measure development hours or production readiness. The three CHECKLIST evidence tables describe each boundary.

## What changed

- [x] 15, 18 and 21. Preview and settle walking, cautious travel and running over authored links. Walk uses the canonical time. Cautious uses 1.25 times that time and run uses 0.75. Above 15 kg, increase the two alternate times by up to 25% at 30 kg. Round up once per journey. The survival clock still runs. With survival enabled, running costs up to 100 extra fatigue, based on 10 points per original route hour multiplied by one plus the capped load ratio. Interior links can take zero minutes.
- [x] 31–33, 37–38. Local introductions, directions, finite help, negotiated barter, jokes, apologies, reconciliation, directed bonds and witnessed reputation. Only public, present people participate. An offered deal must still be feasible at commit.
- [x] 106. The existing combat engine accepts a controlled character and up to eight local opponents. Desktop offers eligible armed opponents alone or together. Recruitment and acceptance of combat duty are separate. Server-side eligibility sets each ally's side. The NPC engine handles turns. Withdrawal uses the same edge and adjacency checks as execution.
- [x] 125–127. The civic menu routes paid road construction, housing, research, adoption and guild formation to the existing owners. Migrants move between linked sites. Founders contribute their own funds. An officeholder must have authority. An unselected or unconfigured program grants no powers.
- [x] 138, 140–141. An actor may decline a mission privately, negotiate listed terms, accept or abandon. Deadlines follow the chosen terms. The ford and ridge routes each paid 25 and awarded 10 XP once. Failure and abandonment release escrow. Free-form personal goal creation and the full set of adventure types in 139 remain open.
- [x] Windows headless publication. Rename the staged database within the same volume on Windows. A conflicting save stops publication. POSIX keeps no-overwrite hard links.
- [ ] 22. Authored legs passed separate public previews, elapsed-time checks and reopen. Independently compare generated routes to the spatial geometry, especially indirect paths, before claiming full coverage.

## Authoring and compatibility

Refresh the desktop play skill and action discovery together. Use targeted capability_ids for schemas when the full catalog falls back to its compact index. Existing saves retain ordinary links and no new toll until an author supplies one.

- Link metadata can include route_kind (road, river, trail or off_road), terrain, distance_miles, travel_closed, travel_permit_item and travel_toll_gp. Toll values are nonnegative integers in gp. The whole route is charged once to the destination location account. No permit is consumed. Use space.route mode travel before agreeing to a paid trip. Submit accepted_toll_gp equal to the current total. A barrier blocks travel on that path. The pathfinder minimizes base hours and does not automatically detour around a permit gate.
- Set travel_weight_kg on an item definition. Unknown mass contributes zero. The pace coefficients are game tuning choices. Map travel_hours already includes the author's terrain assumptions. A route type alone does not grant swimming or a vessel.
- Use NPC stats social_offers for help and barter, and optional social_known_directions to restrict directions. See tests/test_social_lifecycle.py. Mission templates can opt into negotiation_terms. See tests/test_mission_lifecycle.py.
- See tests/test_settlement_growth.py for the required civic authority, authored research, founder consent, resources and process scopes. The desktop examples are conditional on the save. No migration creates these offers in every town.

## Verification and next pass

Run scripts/development_workflow.py with --audit --row 106 --changed world_engine/travel_terms.py --changed world_engine/social_lifecycle.py --changed world_engine/civic_projects.py --changed world_engine/public_institutions.py --run --workers 4 in the project environment. Inspect the generated report and reconcile with scripts/ledger_reconcile.py before updating evidence. The workflow does not auto-award checkboxes.

Next focus on the partial travel and party systems, including 16–17, 19–20, 22, 102, 104–105 and 107–112. Keep the distinction between an actor's intent, a lawful attempt, an actual outcome and a durable consequence. This milestone has no claim of live ChatGPT desktop, live services or complete-suite acceptance.
