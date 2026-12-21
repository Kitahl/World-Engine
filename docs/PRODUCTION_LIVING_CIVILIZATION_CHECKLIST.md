# Desktop major systems

## Contract 2.16

- [x] Approve an eligible settlement project. Watch Post required 5 gp, 2 timber and 4 labor. Reopening and replay preserved one project. Unselected, contested and underfunded attempts failed.
- [x] Post a vacancy, let NPCs decide and observe payroll. E055 paid 2 gp once. A posting checks funding without reserving money.
- [x] Distinguish an individual sighting from wildlife stock. E091 passed replay, visibility and regrowth checks.
- [x] Discover, hunt and cook finite game in a new standalone save. The packaged player reported zero sightings, hunted one stock unit and cooked one provision. Each action took one hour.
- [x] Extract and exercise the updated Windows package. Final build 10 passed the bridge and two-save scenario in Juniper Harbor. The local bridge returned a travel receipt at revision 22 and the repeated approval returned the same result.
- [x] Start and complete a settlement founding order. E124 placed 20 settlers and conserved the original 100 gp and 100 provisions. The scheduler handled births and deaths independently.
- [x] Plant and harvest with seasonal growth timing. E080 passed three seasonal checks and the legacy lifecycle case.
- [x] Check exact whole-minute rounding at winter rate 0.7 in a generated save. The generated January crop took exactly ten days. The HTTP scenario continued through 30 daily waits and a reopen. All seven bootstrap and seasonal tests passed.

## Build notes

An incremental PyInstaller build retained the old rounding code. The final candidate used a fresh build directory. The packaging script now checks both Windows executables for the expected crop, project, vacancy and contract code before writing the ZIP. Use a separate work directory for each future build. The packaged player and bridge share the same runtime.

The engine checks authorization on each civic decision. Project labels omit the destination prior to founding. A project requires an eligible existing policy and controller. In the tested scenario the office was granted by an authored NPC decision. The ordinary new-game path does not grant that office or guarantee a settlement proposal.

The 2.16 master count is 36 verified, 87 partial and 35 missing. The contract, instructions and error suite passed 198 checks. Two setting rules tests passed, including a level 2 choice that disappears after use. XP was supplied in a fixture. Eight integration checks passed for desktop approvals, civic projects, political authority and staffing.

## Earlier desktop pass

Use disposable saves. Check a row only for the behavior exercised. Keep historical checklist evidence separate.

- [x] Farm supplies, plant, irrigate, mature, harvest and sell. test_standalone_production used a disposable authored fixture. Two harvests yielded two grain total, sold for 8 gp. Replay and reopen preserved balances.
- [x] Sale to population food supply and independent settlement reserves. The paired farm fixture changed the next daily food ratio from 0.2 to 1.0. Both had four controlled food units.
- [x] Generated workshop purchase, inputs, opt-in costs, production and sale. Two starter workshop tests confirmed legacy generation and a single 1 gp payment after enrollment.
- [x] Payroll and operating costs across time, replay and reopen. Two payroll tests exercised the NPC wage ledger and separate workshop rent.
- [x] Business-linked companion duty with explicit consent. A direct reservation and malformed agreement were rejected. One accepted duty paid 2 gp. Replay preserved the payment.
- [x] Player view of production terms and receipts. Three generated workshop tests confirmed the 24-hour rate, input and output changes, the 1 gp net charge and replay.
- [x] Public wait and passive ecology. A day passed and the visible mint supply grew from 2 to 5. Reopening preserved the change. The other character did not see the discovery.
- [x] Local living world observations across turns. The farm test observed public grain stock changing from zero to two. A generated save returned local estimates via population.inspect.
- [x] Civilization actions from current player authority. The two standalone civilization fixtures verified civic donation, an authored office offer, acceptance, command and mobilization. A pretender had no command options.
- [x] Settlement expansion, planning, warfare and public command connection. 24 tests passed across test_civilization_expansion, test_civilization_settlement_planning, test_civilization_warfare and test_major_warfare_connection.
- [x] Extracted Windows desktop package smoke check. Build 6 ran WorldEngineBridge.exe --isolated-smoke from a fresh extraction, including two disposable saves, Tcl initialization, stdio discovery, proposal staging, approval, receipt, travel and replay. Build 5 was incomplete and was excluded. The packaging script now rejects missing runtime components.

The prior pass established E058, E092 and E120. A local bridge test does not establish live ChatGPT Desktop host compatibility. PyInstaller reported a missing tzdata import. The MCP settings library logged an unresolved lifespan annotation during the bridge check. Full regression, other PCs and legacy import remain unqualified.

## Limits

Open hiring supports one vacancy per producer. Companion-specific duty still requires a separate authored agreement. Row 57 lacks general customer service. Crop timing does not establish seasons, pests, animal husbandry or wildlife migration. Approving a local service does not authorize founding a new settlement. Office and military commands require authored policies and existing authority.

For the next pass, revisit 81–90 for seasonal farm hazards and habitat effects. Keep NPCs distinct from resource stock. Broader legislation, diplomacy, general service businesses and animal behavior remain open.
