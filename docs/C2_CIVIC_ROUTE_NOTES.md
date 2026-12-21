# C2 · Associations, civic decisions, offices and warfare

[Master checklist](PLAYER_LIFE_MASTER_CHECKLIST.md#c2--make-the-same-choices-usable-by-the-llm-and-desktop) · [Controller index](ACTION_CONTROLLER_INDEX.md) · [Execution evidence](c12_runtime_actions.json)

This is a source review of 46 selectors in the active 2.26 working tree. Git HEAD was `542963cb10494e1694af03861b35594365df84a4`. Librarian matched that commit but returned no catalog match for the local association code. The working files include untracked changes. The symbols below identify the reviewed implementation. Execution, timing measurements, receipts and conversational coverage need separate evidence.

## Shared route and boundaries

- **Read and suggest.** [PlayerSession](../standalone_player.py) builds an actor-bound scene in `_publish`. `get_state` reads the published scene and `suggest` ranks choices. [local_options](../standalone_options.py) calls [civilization_options](../standalone_civilization.py) for the active location and enabled capabilities. It checks readiness and the current location before collecting offers. [organization_options](../standalone_organization_offers.py) reuses gathering offers and passes extra parameters through the contract and the association resolver. A scene can become stale.
- **Stage and approve.** A local player can use `play_local` or approve a pending `stage_turn` proposal. The desktop bridge can read, stage and retrieve receipts when enabled. Local `_apply` checks the selected slot, actor and revision and submits the bound intent. The model has no approval step. Local actions require no model. A tool call alone gives no evidence about how a live model interprets a sentence.
- **Resolve and execute.** The HTTP [resolve_turn](../app.py) path can submit public intents directly under its own access and PBEM checks. [TurnRouter.resolve_turn and _execute_capability](../world_engine/turn_router.py) use [contracts](../world_engine/action_contracts.py), [references](../world_engine/action_references.py) and [registered providers](../world_engine/public_action_providers.py). An HTTP request does not inherit a desktop proposal. These four providers take a character. NPC decisions and simulation steps below use separate entry points.
- **Eligibility.** [PlayerOrganizationKernel._require_actor_ready_db](../world_engine/player_organizations.py#L396) checks a living character with positive HP, the selected active save and absence of active combat. The kernel permits legacy campaigns when the database has no save slots. Civic, office and military options and fresh mutations use this check. Association reads have narrower kernel checks. Their direct read dispatch does not itself enforce the entire desktop guard. No separate journal or learned-fact key appears in these input contracts. Visibility, an existing relationship or a returned offer provides the target as specified below.
- **Commit and replay.** Each provider's `dispatch` checks a server execution key and request digest before a fresh write. A matching command can return stored results before fresh eligibility checks. Conflicting reuse fails. This is separate from the router's turn record. [PlayerSession._from_ledger](../standalone_player.py) passes a confirmed step to [present](../standalone_receipts.py). Display fields are filtered. A private audit event is not a player announcement.

Tables list inputs in addition to `action`. Times are provider minutes for the command. A read changes no domain state. The router can still record a turn. A zero-minute decision may commit assets or start work that needs later world time.

## Associations

[PlayerOrganizationKernel](../world_engine/player_organizations.py) owns the player command and `player_organization_commands`. [The registered hooks](../world_engine/legacy_life_action_providers.py#L419) call its `validate_references_db`, `quote_duration` and `dispatch`. In this section **member** requires active membership in an active public player-founded informal association. **Leader** also requires the founder seat. [OrganizationKernel._is_resource_leader_db](../world_engine/organizations.py#L1851) keeps that seat authoritative even if another role ranks higher. The common input for a named group is `faction_id`. Only the rows that say local or home require that physical proximity.

### Formation, membership and roles

[Membership and authority checks](../world_engine/player_organizations.py#L409) · [Formation and invitations](../world_engine/player_organizations.py#L1565) · [Join and dissolution](../world_engine/player_organizations.py#L2133)

These actions take zero minutes and have no explicit fee except for the invitation time below. [OrganizationKernel._audit_db](../world_engine/organizations.py#L796) records private faction events on profile, membership and role changes. The next membership projection, permission check or goal synthesis reads the resulting state.

| Exact selector | Who can select it and what binds it | Commit, event or consumer |
|---|---|---|
| `player.organizations.interact:options` | Character, no inputs. `_options_db` projects own groups, formation capacity, local living visible NPCs and eligible gatherings. | Read. Up to 101 membership rows are inspected. The compact NPC list returns 50. The desktop searches visible local people beyond that list. |
| `player.organizations.interact:form` | Character at a canonical location, fewer than three active associations led. Supply `name` and `purpose`. | `_form_db` derives a new faction ID and creates a public profile, founder role and membership. No automatic funds, land or government. |
| `player.organizations.interact:join` | A nonmember at the public group's home. The desktop and provider check the 32-member bound, including private members. | `_join_db` creates active character membership. It repeats the capacity, prior membership and location checks in `_require_join_db`. |
| `player.organizations.interact:invite` | Leader and local visible living NPC outside combat, `npc_id`. Consent comes from `_npc_willingness_db` after time advances. | `_invite_db` spends 5 min even on a refusal. Same-day cooldown or existing membership costs 0. Rechecks actor, leader, NPC and capacity. Only acceptance sets membership. |
| `player.organizations.interact:members` | Member. `_members_db` reads up to 32 active members and rejects overflow. | Read. The filtered roster omits private identities. Desktop `organization_receipt` shows only the total when the filtered list is shorter. |
| `player.organizations.interact:create_role` | Leader supplies `role_id`, `title`, `rank` and `succession_enabled`. | `_create_role_db` calls `_save_role_db`. The desktop offers a new Steward only when absent, rank 0, succession off. |
| `player.organizations.interact:assign_role` | Leader, `role_id` and local active NPC member `npc_id`. Desktop offers vacant non-founder roles and public members. | `_assign_role_db` extends eligibility and assigns the role. There is no separate invitation or appointment consent step here. |
| `player.organizations.interact:set_rules` | Leader supplies `rules`, up to 20 entries. Desktop offers a voluntary contribution rule only when empty. | `_set_rules_db` replaces the stored rules. No general rule enforcement consumer was established. |
| `player.organizations.interact:step_down` | Leader names a local active NPC member by `npc_id`. | `_step_down_db` grants founder eligibility and transfers that role. Subsequent leader checks use the new holder. |
| `player.organizations.interact:leave` | Member other than the leader. | `_leave_db` ends the actor's membership. The reference check alone does not exclude leaders. |
| `player.organizations.interact:disband` | Leader with no `_collateral_blockers_db` entries. These include assets, active operations, shipments, commitments and pending obligations or proposals. | `_disband_db` ends memberships, deactivates the profile and records `organization_dissolved`. |

### Collective objectives

[Objective projection](../world_engine/player_organizations.py#L789) · [Delegation and withdrawal](../world_engine/player_organizations.py#L1954) · [AgencyKernel.step_db](../world_engine/agency.py#L3610)

All four commands take zero minutes. Delegation writes an objective to the group profile. [OrganizationKernel.synthesize_agency_goals_db](../world_engine/organizations.py#L2618) can later create or retire agency goals. Employment and mission providers decide whether work or a funded mission can proceed. Their costs and completion times are separate.

| Exact selector | Actor and inputs beyond the group | Effect or exception |
|---|---|---|
| `player.organizations.interact:objective_options` | Leader and `role_id`. | `_objective_options_db` can return an availability reason and no options. A capable eligible NPC holder needs an employment affordance or eligible preauthorized mission policy. |
| `player.organizations.interact:objective_status` | Member. | `_objective_status_db` reads public player-owned objectives. `_objective_scheduler_status_db` checks goal ownership and reports pending or existing status. |
| `player.organizations.interact:delegate_objective` | Leader, `role_id` and current `objective_option_id`. | `_delegate_objective_db` reconstructs the allowed objective, checks capacity and saves changed profile state. An identical objective may be unchanged. |
| `player.organizations.interact:withdraw_objective` | Leader and a publicly withdrawable `objective_id`. | `_withdraw_objective_db` removes the profile objective. Existing employment or a published mission can survive withdrawal. |

### Gatherings

[`GATHERINGS`](../world_engine/player_organizations.py#L25) and [`_gathering_db` and `_hold_gathering_db`](../world_engine/player_organizations.py#L1414) require a leader at home with personal funds and at least one local public NPC member who consents to the specific gathering. Animals are excluded. The kernel checks both ends of the interval, counts only continuing guests and transfers the personal fee to the location. It records a private `organization_gathering` for the host and appends memories for attending NPCs. A lost venue or all guests leaving aborts the transaction.

| Exact selector | Input | Host time and venue charge |
|---|---|---|
| `player.organizations.interact:hold_meeting` | Group | 15 min, 1 gp |
| `player.organizations.interact:hold_ceremony` | Group | 30 min, 2 gp |
| `player.organizations.interact:hold_performance` | Group | 60 min, 3 gp |
| `player.organizations.interact:hold_festival` | Group | 120 min, 5 gp |

### Resources and supply

[Resource and supply reads](../world_engine/player_organizations.py#L1166) · [Resource writes](../world_engine/player_organizations.py#L1317) · [OrganizationKernel resource operations](../world_engine/organizations.py#L2176) · [Desktop transfer choices](../standalone_organization_offers.py#L79)

Resource transfers use canonical balances or inventories. Policy caps apply per operation. The resource kernel checks the policy, funds or quantity and rejects nonfungible item types through `_assert_fungible_item_db`. It stores resource receipts and private faction audits for contributions and grants. The desktop checks visible definitions and stacks and offers at most one unit per transfer. No character location match is required for these group actions. Time is zero except for labor.

| Exact selector | Actor and inputs beyond the group | Commit or consumer |
|---|---|---|
| `player.organizations.interact:resource_status` | Member. | Read policy limits, treasury, item store and labor. The desktop receipt reports funds and labor. |
| `player.organizations.interact:set_resource_policy` | Leader, `currency_key`, `max_money_contribution`, `max_item_contribution_qty`, `max_labor_minutes`, `max_money_benefit`, `max_item_benefit_qty`. | `_set_resource_policy_db` sets limits consumed by transfers. The desktop offers an initial policy only, 1 gp or 1 item and 30 min labor. |
| `player.organizations.interact:contribute_money` | Member, policy `currency_key`, positive `amount`. | Member purse to faction treasury. `organization_money_contributed`. |
| `player.organizations.interact:contribute_item` | Member, `item_id`, positive `qty`. | Character inventory to faction stock. `organization_item_contributed`. |
| `player.organizations.interact:contribute_labor` | Member, integer `minutes` from 1 through 1,440 within policy. | `_contribute_labor_db` advances exactly that interval, rechecks readiness and membership, then credits group labor. `organization_labor_contributed`. Desktop offers up to 30 min. |
| `player.organizations.interact:grant_money` | Leader, another public active character `member_id`, policy `currency_key`, positive `amount`. | Faction treasury to member purse. `organization_money_benefit_granted`. |
| `player.organizations.interact:grant_item` | Leader, another public active character `member_id`, `item_id`, positive `qty`. | Faction stock to member inventory. `organization_item_benefit_granted`. Desktop grants target another public member. |
| `player.organizations.interact:supply_status` | Leader. | `_supply_status_db` reads up to 50 existing faction targets, schedule, enabled state and filtered blockers. No market, route or operator configuration. |
| `player.organizations.interact:supply_pause` | Leader and owned `target_id`. | Disables the target. No order cancellation. |
| `player.organizations.interact:supply_resume` | Leader and owned `target_id`. | Enables the target. Next attempt is one stored cadence from now. No backfill. |

[`ItemLogisticsKernel.set_target_enabled_db`](../world_engine/item_logistics.py#L188) returns a no-op for an unchanged setting and rejects changes during linked transit. Changed settings produce a private `player_organization_supply_control` event in `_supply_mutation_db`. Later `ItemLogisticsKernel.step_db` and `_process_target_db` decide procurement and shipping costs.

## Civic decisions

[PlayerOrganizationCivicKernel](../world_engine/player_organization_civics.py#L223) resolves the character's current site. `_options_db` gathers three distinct sources of authority. A local association leader can donate. A local petitioner can seek support. A government officeholder can make eligible civic decisions. The latter two use [CivicPolicyKernel._local_polity_db and _holds_office_db](../world_engine/civic_policy.py#L70). They require the selected character at a positively controlled location of an active polity. The office check matches both the faction leader and the configured government role holder. The project path adds its own membership and scope checks.

Except for options and donations, input is the offered pair `faction_id` and `candidate_id`. `_project_db` and `_policy_db` regenerate candidates with the current actor and time. Policy offers also match the action. Fresh commands write one of `player_organization_civic_commands`, `player_civic_project_commands` or `player_civic_policy_commands`. The command takes zero minutes unless specified.

| Exact selector | Target, permission and cost | Commit and consumer |
|---|---|---|
| `player.organization_civic.interact:options` | Ready character, no inputs. Home associations require a local civic ledger. Projects and policies have separate checks. | Read. Availability of a ledger alone does not establish a funded donation. |
| `player.organization_civic.interact:donate_money` | Home association leader supplies `faction_id`, `currency_key`, `amount`. 5 min. | `_donate_db` moves faction funds to the controlled location's treasury. |
| `player.organization_civic.interact:donate_item` | Same home authority, `faction_id`, `item_id`, `qty`. 5 min. | `_donate_db` debits faction inventory and credits settlement inventory. |
| `player.organization_civic.interact:approve_project` | Local government leader and active member, enabled settlement, research or society scope. Use quoted costs and site constraints. | `_approve_project_db` calls the domain adapter. The result may start a project, form an institution or apply a research adoption. |
| `player.organization_civic.interact:petition` | Local non-officeholder, petition-required restitution bill and no own petition for its current digest. No fee. | `CivicPolicyKernel.execute_db` inserts `player_civic_petitions`. `_laws_db` checks this record when deciding campaign and law offers. |
| `player.organization_civic.interact:campaign` | The petitioner needs outstanding signatures and an eligible unsigned resident. 30 min. | Rebuild the offer after the interval. Insert one `player_civic_endorsements` row. The law check counts signatures by bill digest. |
| `player.organization_civic.interact:enact_law` | Officeholder with a different valid restitution limit in the current jurisdiction and all required petition support. No fee. | Updates justice policy and emits `civic_law_enacted`. [JusticeKernel._adjudicate_db](../world_engine/justice.py#L945) reads the jurisdiction policy. |
| `player.organization_civic.interact:negotiate` | Officeholder, pending addressed proposal before expiry. Candidate fixes accept, reject or permitted counter and its terms. | `execute_db` responds to a proposal, makes peace or transfers agreed control. Treaties may create later obligations. A counter can shift payment deadlines one day. |
| `player.organization_civic.interact:establish_state` | Officeholder, other faction's authored sponsor consent for this site, public destination and public founding candidate in player mode. Sponsor needs available currency. | Executes the other polity's founding plan and transfers the quoted sponsor contribution between faction balances. |
| `player.organization_civic.interact:accept_dependency` | Officeholder, public pending proposal with eligible patron, no disqualifying dependency, rivalry or opposing war. One funded currency tribute, due after now by the treaty end within 365 days. | Accepts the treaty and immediately fulfills its tribute obligation. The future due date does not defer this debit. |
| `player.organization_civic.interact:recognize_rivalry` | Officeholder, active public grievance with positive severity against another active polity. Excludes existing rivalry, direct dependency and active alliance. No fee. | Sets the bilateral stance to rival, retains trust and raises tension to at least severity × 100. Emits `civic_rivalry_recognized`. Future dependency checks read the stance. |

**Donation and project exceptions.** [`_recipient_db` and `_donate_db`](../world_engine/player_organization_civics.py#L444) check a real controller and positive control in the controlled state. Both donations recheck the same location and controller after advancing time, before transfer. They emit public `civic_donation`. The desktop limits the proposed amount to one available unit and checks stock visibility. The resolver checks the item definition and owned stack with `_public_stock_db`. The donation repeats the check after advancing time.

[CivicProjectKernel.candidates_db](../world_engine/civic_projects.py#L96) binds scope generation, policy digest, candidate and details and returns up to 16 offers. `_funded_db` and `_can_start_db` check service budgets, materials, local labor and fit. The municipal setting chooses the location or faction currency ledger. Other candidates use their own terms. Founding includes settlers, institution formation uses founder contributions and adoption has no further quoted cost. The adapter supplies events to `_approve_project_db.emit`. Founding start strips destination details. [local_project_progress](../standalone_civilization.py#L52) reads authorized local projects linked to player commands. Approval alone cannot establish construction completion.

**Legislation and diplomacy exceptions.** [`_laws_db`](../world_engine/civic_policy.py#L106) uses the prior justice revision and bill details. Required signatures range from 0 through 10. Campaigning selects the first visible, living local person by ID with positive HP, attitude at least 4 and no prior signature. The public candidate omits the attitude. Petition and campaign write rows without a dedicated event in this branch. [`_diplomacy_db`](../world_engine/civic_policy.py#L329) considers up to 16 pending proposals. Some addressed financial terms can be private. Only a filtered summary and the bound response are needed for the offer. Peace, access, alliance and border proposals have specific checks. [StateFormationKernel](../world_engine/state_formation.py#L55) handles the three state decisions. [PoliticsKernel](../world_engine/politics.py) owns `respond_proposal_db`, `make_peace_db`, `set_control_db`, `fulfill_obligation_db` and later `step_db` processing.

## Office offers

[OrganizationOfficeKernel](../world_engine/organization_offices.py#L597) checks a succession-enabled polity government role, an addressed offer still open, valid terms and expiry, the public source event, positive control and the recipient's presence at the source. Both actions take zero minutes and quote no fee. The two sources are different. `office_affordances_db` and `office_effect_db` can produce an incumbent offer. A political vacancy uses `_create_vacancy_offer_db`. Neither source authorizes the NPC to accept on a player's behalf.

| Exact selector | Input and checks | Commit and consumer |
|---|---|---|
| `player.organization_office.interact:options` | Ready recipient, no inputs. `_options_db` revalidates each offer and merges both kinds by expiry and ID. | Read up to 16 offers with public role, faction, terms summary and possible responses. An offer is not a transfer of office. |
| `player.organization_office.interact:respond` | `offer_id` and `response` of accept or refuse. `_response_context_db` repeats the appropriate source checks inside the write. | Acceptance adds or updates role eligibility and transfers or fills the seat. Refusal closes the offer without awarding it. Later civic and military checks evaluate the resulting office and their own conditions. |

[`_revalidate_offer_db`](../world_engine/organization_offices.py#L787) requires a unique live appointment, enabled policy, typed objective and the same capable local NPC incumbent as faction leader and eligible role holder. `_revalidate_vacancy_offer_db` instead requires an empty role and leadership seat and the exact offered vacancy. [PoliticalSuccessionKernel.complete_character_response_db](../world_engine/political_succession.py) consumes the vacancy response. The write checks that exactly one open offer changed. It records `organization_office_accepted` or `organization_office_refused`. Only acceptance for a public profile is world-public. `dispatch` checks replay across both response receipt tables.

## Warfare

[PlayerOrganizationWarfareKernel._scope_db](../world_engine/player_organization_warfare.py#L217) checks an active polity, the character as faction leader and active member holding a government role, the designated role if set, an enabled strategy scope with valid policy digest and positive controlled territory there. It checks control of the scope location. It does not require the character to stand there. All four commands quote **zero minutes**. Deployment, siege and upkeep may require later time.

| Exact selector | Input and current eligibility | Commit and consumer |
|---|---|---|
| `player.organization_warfare.interact:options` | Ready character, no inputs. `_options_db` checks up to 16 candidate scopes. | Read command mode, available actions, limited force information and public candidate details. Autonomous mode offers no player orders. |
| `player.organization_warfare.interact:take_command` | `scope_id`, autonomous mode and a supported military policy. Validate the current autonomous proposal path. | `CivilizationKernel.configure_scope_db` changes command mode to player and retains the cadence and enabled state. No force order or personal charge. |
| `player.organization_warfare.interact:release_command` | `scope_id`, player mode. Validate the current player proposal path. | The same configuration path restores autonomous mode. Later strategy proposals may act under the policy. This command issues no order. |
| `player.organization_warfare.interact:issue_order` | `scope_id` and current `candidate_id` in player mode. The provider controls the force, destination, terms, eligibility and resources. | `dispatch` rebuilds candidates. [CivilizationPolityKernel._execute_for_mode_db](../world_engine/civilization_polities.py#L1062) compares the entire canonical candidate again before execution. |

[`dispatch`](../world_engine/player_organization_warfare.py#L569) records changes in `player_organization_warfare_commands`. Its `persist_emit` callback stores events supplied by the order executor. Mode changes return configuration receipts. No independent mode-change event was established here. Politics consumes mobilization, deployment, declaration, raid, siege, occupation and loss operations. Garrison support consumes carried supplies. Battle resolution can apply casualties or disrupt supplies. [WarfareLogisticsKernel.apply_order_db](../world_engine/warfare_logistics.py#L87) spends faction inventory on equipment or supplies and sends pay from faction funds to the source cohort's location. `step_db` handles later upkeep. Candidate-specific costs and outcomes cannot be inferred from the selector alone.

## Remaining evidence

- The four desktop presets for formation, role creation, rules and initial resource policy cover fixed inputs. Custom text, arbitrary limits, occupied roles and all permitted quantities require separate coverage.
- The association roster, supply list, office, diplomacy, project and warfare bounds can omit targets. Desktop search over a published list cannot recover an omitted provider candidate. Continuation and complete response sizes remain open.
- A permission check in desktop discovery does not establish identical behavior for direct HTTP inputs. In particular, see [capacity, private membership and item visibility](../tests/test_civic_boundary_226.py). Actor changes and legacy saves require separate checks.
- This review traces direct writes, named consumers and explicit events. Indirect simulation events, every order and policy variant, autonomous scheduling results, concurrent outcomes, cross-controller parity and live conversation remain unverified by this document.
