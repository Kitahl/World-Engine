"""Create an isolated desktop trial from an extracted Windows player package."""

import argparse
import json
from pathlib import Path
import shutil
import tempfile
import uuid


PLUGIN = Path("plugins/world-engine-desktop")
MARKETPLACE = Path(".agents/plugins/marketplace.json")
PROFILE_ENV = "WORLD_ENGINE_PLAYER_HOME"
PLAYER = "WorldEngine.exe"
BRIDGE = "WorldEngineBridge.exe"
SERVER = "world_engine_player"
SKILL = Path("skills/play/SKILL.md")


def checked_path(path, directory=False):
    exists = path.is_dir() if directory else path.is_file()
    if not exists or path.resolve(strict=True) != path:
        raise ValueError(f"Expected a regular package {'directory' if directory else 'file'} at {path}")
    return path


def read_json(source):
    return json.loads(checked_path(source).read_text(encoding="utf-8-sig"))


def write_json(target, value):
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def runtime_files(plugin):
    for name in (Path(PLAYER), Path(BRIDGE), SKILL):
        path = checked_path(plugin / name)
        if name.suffix == ".exe":
            with path.open("rb") as binary:
                if binary.read(2) != b"MZ":
                    raise ValueError(f"Expected a packaged Windows executable at {path}")
        yield name

    # Both executables are from the same PyInstaller one-directory collection.
    internal = checked_path(plugin / "_internal", directory=True)
    files = []
    for path in internal.rglob("*"):
        if path.is_symlink() or path.resolve(strict=True) != path:
            raise ValueError(f"Unexpected link in packaged runtime at {path}")
        if path.is_dir():
            continue
        name = path.name.lower()
        if name.startswith(".env") or name.removesuffix("-wal").removesuffix("-shm").endswith(
            (".db", ".key", ".log", ".sqlite", ".sqlite3")
        ):
            raise ValueError(f"Unexpected file in packaged runtime at {path}")
        files.append(checked_path(path).relative_to(plugin))
    if not files:
        raise ValueError(f"Packaged runtime is empty at {internal}")
    yield from files


def create_trial(source, target):
    source = source.resolve(strict=True)
    target = target.absolute()
    if target.exists() or target.is_symlink():
        raise ValueError(f"Trial target must be new: {target}")
    target = target.resolve()
    if target.is_relative_to(source):
        raise ValueError("Place the trial target outside the extracted runtime.")

    package_plugin = checked_path(source / PLUGIN, directory=True)
    plugin = read_json(package_plugin / "plugin.json")
    marketplace = read_json(source / MARKETPLACE)
    mcp = read_json(package_plugin / "mcp.json")
    entries = marketplace["plugins"]
    servers = mcp["mcpServers"]
    expected_server = {
        "type": "stdio",
        "command": "${PLUGIN_ROOT}/WorldEngineBridge.exe",
        "args": [],
        "cwd": "${PLUGIN_ROOT}",
    }
    if (
        plugin["name"] != PLUGIN.name
        or marketplace["name"] != "world-engine-local"
        or len(entries) != 1
        or entries[0]["name"] != PLUGIN.name
        or entries[0]["source"] != {"source": "local", "path": "./" + PLUGIN.as_posix()}
        or servers != {SERVER: expected_server}
    ):
        raise ValueError("The input manifests do not match the packaged desktop player.")
    files = list(runtime_files(package_plugin))

    trial_id = uuid.uuid4().hex[:12]
    plugin_name = f"world-engine-desktop-trial-{trial_id}"
    marketplace_name = f"world-engine-local-trial-{trial_id}"
    plugin_path = Path("plugins") / plugin_name
    profile = target / f"trial-profile-{trial_id}"
    plugin_display = f"World Engine Player Trial {trial_id}"
    marketplace_display = f"World Engine Local Trial {trial_id}"
    plugin["name"] = plugin_name
    plugin["extensions"]["com.openai"]["interface"]["displayName"] = plugin_display
    marketplace["name"] = marketplace_name
    marketplace["interface"]["displayName"] = marketplace_display
    entry = entries[0]
    entry["name"] = plugin_name
    entry["source"]["path"] = "./" + plugin_path.as_posix()
    servers[SERVER]["env"] = {PROFILE_ENV: str(profile)}

    with tempfile.TemporaryDirectory(prefix=".desktop-trial-", dir=target.parent) as temporary:
        staging = Path(temporary) / "trial"
        for relative in files:
            destination = staging / plugin_path / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(package_plugin / relative, destination)
        (staging / profile.name).mkdir()
        write_json(staging / MARKETPLACE, marketplace)
        write_json(staging / plugin_path / "plugin.json", plugin)
        write_json(staging / plugin_path / "mcp.json", mcp)
        (staging / "START_TRIAL_PLAYER.cmd").write_text(
            launcher(plugin_path, profile.name), encoding="ascii", newline="\r\n"
        )
        (staging / "TRIAL_GUIDE.md").write_text(
            guide(plugin_display, marketplace_display, profile), encoding="utf-8"
        )
        staging.rename(target)
    return target


def launcher(plugin_path, profile_name):
    # Read the profile directly from MCP config. Paths from the filesystem and
    # JSON stay data rather than becoming PowerShell source.
    return (
        '@echo off\nsetlocal DisableDelayedExpansion\n'
        'set "WE_TRIAL_ROOT=%~dp0"\n'
        'powershell.exe -NoProfile -Command "'
        "$ErrorActionPreference = 'Stop'; "
        f"$plugin = Join-Path $env:WE_TRIAL_ROOT '{plugin_path.as_posix()}'; "
        "$config = Get-Content -Raw -Encoding UTF8 -LiteralPath (Join-Path $plugin 'mcp.json') | ConvertFrom-Json; "
        f"$profile = $config.mcpServers.{SERVER}.env.{PROFILE_ENV}; "
        f"$expected = Join-Path $env:WE_TRIAL_ROOT '{profile_name}'; "
        "if ($profile -ne $expected -or !(Test-Path -LiteralPath $profile -PathType Container) "
        "-or (Get-Item -LiteralPath $profile -Force).Attributes.HasFlag([IO.FileAttributes]::ReparsePoint)) "
        "{ throw 'Trial profile is missing, linked or moved. Create a new trial.' }; "
        f"$env:{PROFILE_ENV} = $profile; "
        f"Start-Process -FilePath (Join-Path $plugin '{PLAYER}') -WorkingDirectory $plugin"
        '"\nif errorlevel 1 pause\n'
    )


def guide(plugin, marketplace, profile):
    return f"""# World Engine Desktop trial

Disposable profile: `{profile}`. Keep this folder at its current location.
The launch command and the packaged MCP entry use the same profile.

1. Double-click **START_TRIAL_PLAYER.cmd**. Confirm the save list is empty.
   Create a **New game** with a unique save name, hero and setting. Use invented
   data for this trial. Wait for the scene to load.
2. Open this trial folder as a local Codex project in ChatGPT Desktop. Restart
   the desktop app, then install **{plugin}** from **{marketplace}**.
   Start a local thread with this plugin enabled and mention it before the
   first prompt. If the exact plugin or its tools are unavailable, record where
   the trial stopped.
3. Paste: “Use World Engine get_state to read my current scene. Report my hero,
   location and one available action with its exact target. Wait for my choice.”
   Confirm the hero and location match the game.
4. Paste: “Use get_state to refresh the scene, then stage exactly one proposal
   for [paste an available action and target]. Give me the full proposal ID and
   wait for me to approve it in the game window.”
5. In **Proposals**, select **Show technical details** to check the ID, target and cost.
   Verify the action has had no effect while pending. Select **Approve action** once and open
   **Receipts**. Enable **Show receipt details**.
6. Paste: “Use get_receipt for proposal [paste the full proposal ID]. Report
   the returned proposal ID, status, turn ID if present, and summary. Call
   get_state and report my current location and any visible result.”
   Compare the ID, status, turn ID and summary with the local receipt and the
   scene with the game window.
7. Close the game, relaunch with **START_TRIAL_PLAYER.cmd** and use **Continue**
   on the same save. Repeat the prompt in step 6 with the original ID. Verify
   the receipt still matches and the scene reflects the saved result.
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="extracted folder containing START_PLAYER.bat")
    parser.add_argument("target", type=Path, help="new trial directory with an existing parent")
    args = parser.parse_args()
    try:
        target = create_trial(args.source, args.target)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Cannot create desktop trial: {exc}\n")
    print(target / "TRIAL_GUIDE.md")


if __name__ == "__main__":
    main()
