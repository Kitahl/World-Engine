# World Engine 5.7 Player for Windows x64

[Player manual](docs/PLAYER_MANUAL.md) · [Search the offline action index](docs/ACTION_LOOKUP.html)

**Watch without ChatGPT** — Choose a save. Resolve pending proposals, turn **ChatGPT access** off and open **Watch**. Choose 1, 6 or 24 game hours and select **Start Watch**. Each wait saves real changes and can affect your character. **Stop Watch** finishes the current step. Turning off access by itself never starts a wait. Use **Play** to act locally.

## Play locally

1. Extract the whole Windows ZIP to a folder you own. Keep the files together.
2. Double-click START_PLAYER.bat. To skip the brief launcher window, open plugins → world-engine-desktop → WorldEngine.exe directly.
3. Choose **New game**, enter a save name, a setting and a hero, then **Create game**. World generation can take a minute or longer. The hero starts in a generated settlement. A setting name alone does not recreate a particular atlas or cast.
4. In **Play**, select an action to see its terms. Press **Take action** to try it. The result appears in Play and is saved in **Receipts**. Typing in Play searches local suggestions without calling an AI.
5. Changes save locally as they resolve. Next time select the save and **Continue**. Selecting a different save invalidates pending proposals.

The Windows build includes Python. It needs no server, ngrok, API key or account to play locally. The executable is unsigned. The source ZIP is for developers.

## Play with ChatGPT Desktop if local plugins are available

1. Keep your game open. In Codex in the ChatGPT desktop app, open the extracted folder containing START_PLAYER.bat and .agents as a local project. Restart the desktop app.
2. In Plugins, look for **World Engine Local** and install **World Engine Player**. Start a local thread with the plugin enabled and mention it.
3. Say “Read my current World Engine scene. Tell the story, list exits and options, then wait for my choice.”
4. After you choose, open **Proposals** in the game. Select the matching proposal, check the target and cost, and approve or reject it. Tell ChatGPT “Check the receipt and continue.” A pending proposal has no effect on the world.

If the marketplace is unavailable but your client accepts local MCP servers, use the absolute path of plugins/world-engine-desktop/WorldEngineBridge.exe as the stdio command with no arguments. Enable only one connection. Do not double-click the bridge. This desktop plugin is for local threads. The old GPT link and ordinary browser chats do not connect to this program automatically.

If neither option is available, play locally or use **Manual JSON**. Copy the scene into a chat you trust and ask for one JSON object containing the exact session, campaign_id, actor_id, expected_revision and expected_catalog_hash from the scene, plus one option's capability and parameters. Paste it into the game to stage it. Review it before approving. Using ChatGPT shares the scene and tool results with the service.

For custom geography, ask for a setup object similar to the following and choose **New game from setup JSON** in Manual JSON. Use your own names. The first named location is the start.

```json
{"title":"The Crossing","premise":"An island ferry disappears.","player_name":"River","player_concept":"Courier","setting":{"locations":[{"name":"Port Moon"}]},"enable_starter_farm":true,"enable_starter_business_offer":true,"enable_institution_favor":true}
```

## Commissioning tools

At an eligible workshop, ask “Can I commission two tools and have them delivered?” Check the price and pickup town. Approve each shift separately, dispatch, travel and collect. The town pays its supplier for missing materials. You pay for completed work and the balance at pickup. Cancelling before dispatch leaves earned wages paid.

In new starter workshops with a return route, check **Character** for production updates. If there is a shortage, the town can buy one replacement shipment per input per order. Wait for the hourly update, sell materials locally or cancel. An order in transit cannot be used yet. Other buyers can still take shared stock.

## Farms, businesses and settlements

New starter farms use the local season when planting finishes. A seven-day crop takes ten days at the winter rate and five days twenty hours at the summer rate. The maturity date stays fixed after planting. A zero seasonal rate closes planting until the season changes. Earlier starter farms with no seasonal rates keep their original timing.

With an eligible settlement expansion plan, the local officeholder can choose **Found a settlement**. Check the settler count, labor, funds and materials. Character shows project progress while you retain local authority. Approval starts work and travel. The new settlement appears on completion.

New standard games include finite wild game. Watch for wildlife to distinguish individual animals from aggregate stock, then look for resources, hunt and cook. For custom setup JSON use `"enable_wildlife_stock":true`.

Post one vacancy per eligible workshop. Check the offered wage and shift before approving. NPCs decide whether to apply. The owner needs enough money on payday. An unfilled vacancy can be closed.

If you hold government office, visit a controlled settlement with a configured development plan. Available project choices show material, money and labor costs. Approval starts construction. Completion takes world time.

Select **Character** to see local crop water and maturity, workshop costs and linked workers. In a new standard game, buy the workshop, buy the recipe inputs and resume production. The 1 gp daily workshop charge starts only if you enable running costs. Wages follow separate agreements. Older workshops keep their original terms.

Use **Check local food, work and safety** for a local estimate. The scene compares visible stocks and weather with your previous visit. Market stock can improve food availability while the town's own reserve stays unchanged.

Office offers require an eligible appointment. Civic donations spend the association's assets. Military orders require a lawful office and an eligible strategy scope.

## Share the game

Send the original Windows ZIP. Your friend extracts it and follows the same steps with their own account if using ChatGPT. This creates independent games on each PC. Saves and proposal records are under %LOCALAPPDATA%\WorldEnginePlayer57, outside the ZIP. This build uses a new profile and does not import your older Companion saves. Do not share your profile, account or credentials.
