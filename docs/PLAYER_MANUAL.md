# World Engine 5.7 · Desktop manual

[Start the game](../START_HERE.md) · [Search actions offline](ACTION_LOOKUP.html) · [Action and controller index](ACTION_CONTROLLER_INDEX.md) · [Data for tools](action_controller_index.json)

## Choose how to play

For a worked example, [look up a desktop action](DESKTOP_OPERATION_TRACE_226.md). The first time column gives the estimate. The next shows how long the action took in a sample game. For example, a bell interrupted a two-hour shift after one hour. Check the receipt before deciding whether to resume work. A missing price or time estimate does not mean the action is free.

| I want to… | Where to go | What happens |
|---|---|---|
| Play locally | **Play** | Select a choice to see its terms. **Take action** tries it immediately and shows the result in Play. Local search works without a model. |
| Watch without ChatGPT | Turn **ChatGPT access** off, then select **Watch** | The clock waits for you to press **Start Watch**. The game processes the selected number of hours in the current save. |
| Play through ChatGPT | Turn access on and connect the local desktop plugin | ChatGPT can read, suggest and stage actions. Review each proposal in the game. A proposal alone changes no world state. |
| Understand a mechanic | **Codex** or **F1** | Search by topic or checklist number. Reading help costs no game time. |
| See what changed | **Watch**, **Character** and **Receipts** | Compare local observations, production, carried items, balances and confirmed results. |
| Check a specific operation | Open **docs/ACTION_LOOKUP.html** in a browser | Search by name, input, capability or row number. The page works offline and never opens your save. |

## Act on the current scene

The ChatGPT bridge returns eight choices on the first page. Search by action and target to find an offer anywhere in the current menu. A capability filter also returns the matching input schema. Use the next offset with the same filters to continue. After a move, character change or approval, read the new scene before selecting again.

The desktop distinguishes **Give** from **Transfer ownership**. Use **Give** for a social gift or an objective that asks you to give an item to someone. Use **Transfer ownership** for a change of title. **Cancel mission** and **Abandon mission** both end an accepted active mission and forfeit its reward.

Search for **Ship** to see goods and destinations available through a local carrier. Check the fee, travel time and risk. Use **Track shipment** for the result. Departure and settlement happen at different times.

Try “give 1 apple to Mira”, “slip past Mira” or “pull crate west”. The choices depend on who is present, which objects you can use and what you can give away. Check the quantity in a gift offer. If two residents share a name, select the specific numbered entry. A direction describes where the object should end up.

An approved attempt can still fail. Read the receipt for detection, elapsed time and the outcome before choosing your next move. Report, investigation and bounty choices depend on the case and your role. A lodging receipt shows when the reservation ends.

With automatic images enabled, look for **Prepare scene illustration** or **Prepare battle illustration**. The game supplies a description using confirmed details. Displaying a picture also requires an image renderer.

## Find a person, market or exit in a crowd

In **Play**, enter a verb and a full name, such as “speak with Zora Bell”, “browse East Market” or “go to Rose Hill”. The search checks locally available names beyond the first 24 entries. Review travel time, pace and any listed charges before moving. If two names match, clarify the target. A name alone cannot distinguish two people with identical names.

ChatGPT can search the published choices without asking you to approve the search. When you choose an action in chat, confirm the staged request in the game. On the local Play screen, use **Take action** directly. After moving or exhausting a resource, refresh the scene before trying another action.

For a read-only search of published choices, ask a question such as “Can I commission two tools and have them delivered?” The bridge can call `get_state(query=..., offset=0, page_size=8)` and optionally filter by `capability`. A page contains up to 16 choices. Use `selection.next_offset` with the same search to continue. Read `option_details` for available terms. An unquoted cost is unknown. If several choices fit, choose one before staging. A search does not place an order.

### Rest, wait or keep moving

Try **make my way to North Gate** to see available paces. **Go on foot to North Gate** selects walking, **jog to North Gate** selects running and **walk cautiously to North Gate** selects cautious travel. Check the displayed time, fatigue and charges before leaving. A pace must be available on the route. The game treats “run the mill” and “run to the mill” differently.

Search **short rest**, **long rest** or **sleep**. Sleep shows both choices. A short rest takes one hour and a long rest takes eight. The rules decide what you recover. Read the receipt for actual time and recovery. A wait of the same length advances time without requesting rest recovery. Finish combat or resolve any interrupted activity before choosing a rest.

Search **consume** or **equip** with an item name even when you cannot see it in the first inventory preview. Choose between matches if the same name occurs twice. A hidden item never becomes available by typing its name.

If a road leaves you lost, check the movement receipt. Use **Observe** to regain your bearings, then look for the next road again. Jobs in a destination can fill while you travel. A town may still have goods for sale even if there is nothing to gather nearby.

### Work and collect wages

Look for **Work** in Play. Check the shift length, wage and any required terms. A vacancy can fill while you travel. **Resume shift** continues the unfinished minutes at the workplace. **Cancel shift** gives up unfinished work without pay.

If the receipt says **payment due**, you finished the work. Search **collect pay** after the employer has funds. You can collect after moving or after the posting closes. Collection costs no extra work time. The receipt shows when the money changes hands. A second claim cannot pay you twice.

## Watch a world change

1. Open **New game** or select a save and **Continue**. Use a separate save if you want to experiment. Watch advances the selected timeline. It does not create a copy.
2. In **Proposals**, approve only actions you intend to take. Decline the others. A pending proposal blocks the switch to prevent an accidental decision.
3. Select **ChatGPT access on · Turn off**. This preference persists for the local desktop profile across saves and restarts. It blocks the three desktop bridge tools, including calls from a bridge already running. It cannot withdraw information previously sent or disable a separate HTTP server, another installation or a manual copy.
4. In **Watch**, choose **1 hour**, **6 hours** or **24 hours** of game time. Select **Start Watch**. Each step requests one hour through the same player wait used in Play. Work is processed as fast as the local game can handle it, with a short pause between steps.
5. Watch the clock, scene and timestamped log. A quiet hour is possible. For a visible example, discover a local resource with a growth rule, then watch across its next scheduled update. Undiscovered or distant stock stays private.
6. **Stop Watch** prevents the next step. Closing the window also lets an in-progress step finish. Finished time stays saved. Watch never restarts automatically. Return to **Play** to act or turn access back on for ChatGPT. Ask it to read the current scene again.

**Your character is waiting.** Ordinary needs, hazards, costs, ongoing agreements and other scheduled effects still apply. Watch never chooses a job, a purchase, a journey or an attack for you. It does not expose a global view of private events. Time advances only when a step runs.

| If Watch stops… | Next step |
|---|---|
| The time limit was reached | Review the scene. Start another interval only if you want to keep waiting. |
| A wait was interrupted | In **Play**, review the event. Choose to resume the remaining time or cancel it. A cancelled remainder does not refund elapsed time. Use the work action for an interrupted job. |
| Combat begins or waiting is unavailable | Review the character and scene. Resolve the situation through an available action. |
| A proposal, save or revision changed | Review pending proposals and use **Continue** on the intended save. Watch will not retry a rejected turn. |
| The local operation failed | Check the receipt and reopen the save before trying again. A committed wait can survive a display error. |

## Complete a local favor

If the setting includes favors, a local institution may offer one as time passes. Choose **Accept mission**. Open **Receipts**, select **Show receipt details** and look for `objectives` under `mission`. For an item delivery, buy the stated item if you need it, then use **Give** with the named recipient. Check the quantity and recipient before confirming. A gift made before you accepted the job cannot satisfy it. Check your balance and mission status after delivery.

## What needs a model?

World generation from supported local inputs, time advancement, inventory accounting and the existing simulation policies run locally. A model can interpret free-form requests and narrate results when connected. Eligible actors use their own rules, knowledge, funds and opportunities. For example, a configured town can order replacement ore when a workshop lacks stock. That example requires the right trading relationship. It does not establish that every town will discover a new supplier.

| Interface | Can read | Can change |
|---|---|---|
| Desktop bridge, when enabled | `get_state` returns the published scene and can include one action schema. `get_receipt` returns a proposal's status or result. | `stage_turn` adds a proposal to the inbox. No model tool approves it. |
| Local player | Current character, choices and receipts | Start or continue a game, approve or decline a proposal, set access and start or stop Watch. |
| Watch | Current player's observations | Requests only a fresh, bounded `world.advance` wait. The normal clock applies consequences. |
| Autonomous operators | Information permitted by their policies | Eligible mechanics with their own resources and authority. A public player action alone does not give an NPC that ability. |

## Maintainer reference

Use the [runtime table](C12_RUNTIME_ACTIONS.md) for examples of actions that reached the public engine. The [machine-readable report](c12_runtime_actions.json) uses the same action IDs as the [contract index](action_controller_index.json). Match the contract version and the SHA-256 of the index file before joining the two. A test in the desktop column passed through local approval. It may have used a scripted caller. An empty list means the run did not establish that route.

The searchable page, Markdown index and JSON cover contract entries. A live scene can offer fewer choices. For example, look up `place_commission` and then inspect the customer's current workshop offer. A missing worker, depleted stock or lost authority can remove a choice. Recheck before execution.

| Question | Where to look |
|---|---|
| Which tools are exposed? | `plugins/world-engine-desktop/stdio_server.py` and `standalone_player.py`. The local profile stores the access preference in `player-inbox.sqlite3`. The campaign database remains separate. |
| What operations and parameters exist? | JSON `families[].operations[]` gives action IDs, dispatch values, inputs and runtime-bound fields. `input_contract` contains the full schema, including alternatives. |
| Who owns an action? | Family `executor`, `admission`, `time`, `declared_write_domains` and `consumers`. A declared write is a possible effect. Read the receipt for the actual change. |
| Which decisions need approval? | JSON `controllers` separates read, suggestion, staging, approval, execution and model use. Watch is restricted to explicit waits. |
| What has been demonstrated? | The [travel record](C1_ENGINE_EVIDENCE.md#travel-requests-and-visible-destinations) covers named routes and fares. The [prior wage record](C1_ENGINE_EVIDENCE.md#employment-and-pay-recovery) separates the broad run from the wage correction. The [wage report](C12_OPERATION_RECEIPTS.md) lists completed actions in that earlier run. An unknown entry means that run gives no evidence for the path. |
| How do I check the evidence? | In the source package, see `docs/PLAYER_LIFE_MASTER_CHECKLIST.md`, `docs/DOT_CHECKLIST_INDEX.md` and `docs/checklist_automation.json`. Implementation and test links in the developer index refer to that package. |

Run from the source root with the project Python environment.

To check planning and replay independently, run `python -B tests/run_turn_controls.py` to see the selection. Add `--run --workers 4 --output reports/checklist_runs/turn-controls` with a new directory to run it. This opt-in pass exercises isolated fixtures. Check `controls.json` for missing IDs and failed batches. If the index changed, regenerate the runtime evidence first. Use the separate concurrency and interruption tests for competing requests and crash recovery.

```powershell
python -B scripts/development_workflow.py --refresh-index --audit --row 92
python -B scripts/development_workflow.py --audit --row 14 --row 71 --row 92
python -B scripts/checklist_runner.py --run --group watch-offline --group controller-index --group commission-controller --workers 3
python -B scripts/checklist_runner.py --run --witness-actions --group c12-routing --group c12-boundaries --group c3-sites --workers 3 --output reports/checklist_runs/local-check
python -B scripts/action_coverage.py reports/checklist_runs/local-check/report.json
python -B scripts/action_coverage.py reports/checklist_runs/local-check/report.json --json-output reports/checklist_runs/local-check/actions.json --output reports/checklist_runs/local-check/actions.md
python -B scripts/check_c3_legacy_save.py
```

The first command updates the derived checklist, Codex, action index and searchable page. The second checks for drift. The third runs focused scenarios with disposable data. The next pair collects exact operation evidence and checks its source fingerprint. Choose a fresh output directory for each run. The last command needs Git history for the earlier engine and creates a disposable old save. The index contains public contract metadata and development references. Keep it separate from live player context and from private save data.

For desktop and HTTP discovery use the source environment with `requirements-desktop-mcp.txt` available. Run `python -B scripts/checklist_runner.py --run --group c2-discovery --workers 3`. Check the individual counts. A skipped desktop test means the environment did not exercise the bridge. See [discovery evidence and the next generation checks](ACTION_PROPOSALS.md#c2-evidence-and-next-generation-checks) in the source package.
