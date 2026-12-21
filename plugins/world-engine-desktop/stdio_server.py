"""Local stdio adapter for the standalone World Engine player."""

import json
import logging
import os
import subprocess
import sys
from collections.abc import Callable
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any


def _player_home() -> Path:
    override = os.environ.get("WORLD_ENGINE_PLAYER_HOME")
    if override:
        return Path(override).expanduser()
    home = Path.home()
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local") / "WorldEnginePlayer57"
    return home / ".local" / "share" / "WorldEnginePlayer57"


def _source_root(script: Path) -> Path:
    checkout = script.parents[2]
    if (checkout / "standalone_player.py").is_file():
        return checkout

    # Codex installs a cache copy of the plugin. The launcher writes this
    # binding to application settings independently of campaigns and proposals.
    try:
        settings = json.loads((_player_home() / "player_install.json").read_text(encoding="utf-8"))
        root_value = settings.get("root") if isinstance(settings, dict) else None
        if isinstance(root_value, str) and Path(root_value).is_absolute():
            checkout = Path(root_value).resolve()
            if (checkout / "standalone_player.py").is_file():
                return checkout
    except (OSError, RuntimeError, ValueError):
        pass
    raise SystemExit("World Engine Player is not registered. Open START_PLAYER.bat from the player checkout first.")


def _serve(checkout: Path) -> None:
    # Load the engine's SQLite selection before loading SDK dependencies.
    sys.path.insert(0, str(checkout))
    with redirect_stdout(sys.stderr):
        from standalone_player import PlayerError, PlayerSession

        player = PlayerSession(bridge=True)

    from mcp.server.fastmcp import FastMCP
    from mcp.server.fastmcp.exceptions import ToolError
    from mcp.types import ToolAnnotations
    from pydantic import StrictInt

    server = FastMCP("World Engine Player")
    read_only = ToolAnnotations(readOnlyHint=True, openWorldHint=False)

    def call(operation: Callable[..., dict[str, Any]], *args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return operation(*args, **kwargs)
        except PlayerError as error:
            raise ToolError(str(error)) from None
        except Exception:
            logging.getLogger(__name__).exception("The World Engine player request failed")
            raise ToolError("The local player request failed. Check the World Engine player window.") from None

    @server.tool(annotations=read_only)
    def get_state(capability: str | None = None, query: str | None = None,
                  offset: StrictInt = 0, page_size: StrictInt | None = None) -> dict[str, Any]:
        """Read the scene and eight choices by default. A capability filters choices and includes
        its schema. Query searches all published choices. Use page_size (1–16) and follow
        selection.next_offset with the same filters. selection.discovery_capability identifies a
        scoped public discovery route for named targets beyond the published choices.
        Restart if the scene binding changes. No action is staged."""
        return call(player.get_state, capability=capability, query=query, offset=offset,
                    page_size=8 if page_size is None else page_size)

    @server.tool(annotations=ToolAnnotations(destructiveHint=False, openWorldHint=False))
    def stage_turn(
        session: str,
        campaign_id: str,
        actor_id: str,
        expected_revision: StrictInt,
        expected_catalog_hash: str,
        capability: str,
        parameters: dict[str, Any],
        player_text: str | None = None,
    ) -> dict[str, Any]:
        """Stage one action from get_state for local review. Use its current binding and catalog."""
        proposal = {
            "session": session,
            "campaign_id": campaign_id,
            "actor_id": actor_id,
            "expected_revision": expected_revision,
            "expected_catalog_hash": expected_catalog_hash,
            "capability": capability,
            "parameters": parameters,
        }
        if player_text is not None:
            proposal["player_text"] = player_text
        return call(player.stage_turn, proposal)

    @server.tool(annotations=read_only)
    def get_receipt(proposal_id: str) -> dict[str, Any]:
        """Read the selected player's status or original result for a staged proposal."""
        return call(player.get_receipt, proposal_id)

    # MCP wraps the underlying handles in temporary text streams. Use duplicate
    # descriptors so SDK teardown cannot close the frozen launcher's handles.
    in_stream, out_stream = sys.stdin, sys.stdout
    try:
        with os.fdopen(os.dup(in_stream.fileno()), "r", encoding="utf-8") as reader, \
             os.fdopen(os.dup(out_stream.fileno()), "w", encoding="utf-8") as writer:
            sys.stdin, sys.stdout = reader, writer
            server.run(transport="stdio")
    finally:
        sys.stdin, sys.stdout = in_stream, out_stream


def main(checkout: Path | None = None) -> int:
    script = Path(__file__).resolve()
    if checkout is None:
        checkout = _source_root(script)
    environment = checkout / ".player-venv"
    python = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if Path(sys.prefix).resolve() != environment.resolve():
        if not python.is_file():
            raise SystemExit("World Engine Player's private Python is missing. Run START_PLAYER.bat first.")
        # Keep the process the host launched alive on Windows. The child inherits
        # the protocol pipes; launching it through a shell would risk extra output.
        return subprocess.run(
            [str(python), "-I", str(script), str(checkout)],
            stdin=sys.stdin,
            stdout=sys.stdout,
            stderr=sys.stderr,
            check=False,
        ).returncode
    _serve(checkout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else None))
