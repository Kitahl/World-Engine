# World Engine Player for Desktop

This optional plugin connects Codex in the ChatGPT desktop app to the standalone player on the same computer. The standalone player owns campaign selection, approvals, and saves. The plugin uses stdio and starts without downloading packages or opening a network listener.

## Windows setup

1. Run `START_PLAYER.bat` and select or start a campaign in the player window.
2. Run `INSTALL_CHATGPT_PLUGIN.bat` to add the MCP SDK to the private player Python environment.
3. Restart the ChatGPT desktop app and open the World Engine checkout in Codex. In Plugins, choose **World Engine Local** and install **World Engine Player**. The Marketplace launcher expects `python` on the desktop app's `PATH` as a bootstrap. It then uses the private `.player-venv` Python from the registered checkout.

The cached plugin reads its checkout registration from `player_install.json` in `%LOCALAPPDATA%\WorldEnginePlayer57`. The standalone player writes the registration when it starts. If the checkout moves, open it with `START_PLAYER.bat` to refresh that registration.

## Play

Describe the action you want to take. The client should call `get_state` to read the latest scene, binding, and action list. It can call `get_state` with the chosen `capability` ID to read that action's current parameter schema. `stage_turn` submits one proposal for review. Approve or reject the exact proposal in the player window. The client can use `get_receipt` with the proposal ID to report the result.

## Direct stdio setup

In a local Codex configuration, set the interpreter and the script to the absolute paths in your checkout. This also works when the desktop app cannot find the bootstrap `python` on its `PATH`.

```toml
[mcp_servers.world_engine_player]
command = 'C:\path\to\World-Engine\.player-venv\Scripts\python.exe'
args = ['-I', 'C:\path\to\World-Engine\plugins\world-engine-desktop\stdio_server.py']
```

For a custom `WORLD_ENGINE_PLAYER_HOME`, set it to the same absolute directory as the player window in the MCP server's `env` table. Use the direct stdio entry for this configuration. On macOS or Linux, create `.player-venv` in the checkout, install `requirements-desktop-mcp.txt` there, and use `.player-venv/bin/python` in the entry. With no override, the non-Windows player data directory is `~/.local/share/WorldEnginePlayer57`.

Desktop marketplace packaging follows the [OpenAI plugin packaging guide](https://developers.openai.com/plugins/build/plugins).
