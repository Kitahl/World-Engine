"""Wrap PyInstaller's fresh plugins/ output with the local desktop marketplace."""
from pathlib import Path
import shutil
import sys
import zipfile
import json

root = Path(__file__).resolve().parents[1]
build, output = map(lambda p: Path(p).resolve(), sys.argv[1:3])
plugin = Path("plugins/world-engine-desktop")
compiled = build / plugin
runtime = compiled / "_internal"
required = ["base_library.zip", "_sqlite3.pyd", "_tkinter.pyd", "world_engine/vendor/sqlite/windows-x64/sqlite3.dll",
            f"python{sys.version_info.major}{sys.version_info.minor}.dll"]
missing = [name for name in required if not (runtime / name).is_file()]
if missing or not any((runtime / "pydantic_core").glob("*.pyd")):
    raise SystemExit(f"Incomplete Windows runtime. Check pydantic_core and missing files {missing}")
assert (compiled / "WorldEngine.exe").is_file() and (compiled / "WorldEngineBridge.exe").is_file()
assert not output.exists()
# A cached PYZ can predate individual source edits even after a successful
# build. Check the packaged code in both entry points before publishing.
sys.path.insert(0, str(Path(sys.argv[4]).resolve()))
from PyInstaller.archive.readers import CArchiveReader
import marshal
for executable in ("WorldEngine.exe", "WorldEngineBridge.exe"):
    archive = CArchiveReader(str(compiled / executable)).open_embedded_archive("PYZ.pyz")
    for module, marker in (
        ("standalone_map", b"Lamplight"),
        ("standalone_player", b"watch_step"),
        ("standalone_window", b"_start_watch"),
        ("stdio_server", b"bridge"),
        ("world_engine.crop_lifecycle", b"as_integer_ratio"),
        ("world_engine.crop_lifecycle", b"apply_hazards_db"),
        ("world_engine.simulation", b"step_wildlife_ecology_db"),
        ("world_engine.wildlife_ecology", b"public_wildlife_behavior_db"),
        ("world_engine.player_business", b"set_service_terms"),
        ("world_engine.civic_policy", b"active_alliance_db"),
        ("world_engine.civic_policy", b"negotiable_frontier"),
        ("world_engine.animal_husbandry", b"step_animal_husbandry_db"),
        ("world_engine.player_business", b"set_supply_agreement"),
        ("world_engine.construction_management", b"ConstructionManagement"),
        ("world_engine.player_wilderness", b"wilderness_hostile_attack_id"),
        ("world_engine.player_organization_civics", b"petition"),
        ("world_engine.player_farming", b"economy_crop_damage"),
        ("world_engine.player_business", b"set_market_prices"),
        ("world_engine.player_wilderness", b"approach_wildlife"),
        ("world_engine.civic_policy", b"max_restitution"),
        ("world_engine.player_organization_civics", b"politics_wars"),
        ("world_engine.player_organization_civics", b"settlement_founding_started"),
        ("world_engine.civic_projects", b"found_settlement"),
        ("world_engine.player_business", b"post_vacancy"),
        ("world_engine.action_contracts", b"WE-ACTION-CONTRACT-2.27"),
    ):
        if marker not in marshal.dumps(archive.extract(module)):
            raise SystemExit(f"Stale {module} in {executable}. Rebuild with a fresh work directory.")
manual = {Path("docs") / filename for filename in (
    "ACTION_LOOKUP.html", "ACTION_CONTROLLER_INDEX.md", "action_controller_index.json",
    "PLAYER_MANUAL.md",
)}
for rel in (Path("START_PLAYER.bat"), Path("START_HERE.md"), Path("LICENSE_NOTES.md"), *sorted(manual),
            Path(".agents/plugins/marketplace.json"), plugin / "plugin.json", plugin / "skills/play/SKILL.md"):
    (build / rel).parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(root / rel, build / rel)
shutil.copyfile(root / "standalone_package/mcp.json", compiled / "mcp.json")
licenses = build / "ThirdParty"
licenses.mkdir(exist_ok=True)
shutil.copyfile(Path(sys.base_prefix)/"LICENSE.txt", licenses/"Python.txt")
for lib in [Path(sys.prefix)/"Lib/site-packages", *map(Path,sys.argv[3:])]:
    for dist in lib.glob("*.dist-info"):
        for src in dist.rglob("*"):
            if src.is_file() and (src.name.lower().startswith(("license","licence","copying","notice","authors"))
                                 or "licenses" in src.relative_to(dist).parts):
                dest = licenses / src.relative_to(lib)
                dest.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(src,dest)
for name in ("mcp.json","plugin.json"):
    json.loads((compiled/name).read_bytes())
with zipfile.ZipFile(output, "x", zipfile.ZIP_DEFLATED, compresslevel=5) as z:
    for src in sorted(build.rglob("*")):
        if src.is_file():
            rel = src.relative_to(build)
            assert rel in manual or rel.parts[0] in {"plugins",".agents","ThirdParty","START_HERE.md","START_PLAYER.bat","LICENSE_NOTES.md"}
            assert src.suffix.lower() not in {".sqlite",".sqlite3",".db",".key",".env",".pem.key",".log"}
            z.write(src, Path("World Engine 5.7")/rel)
print(output.name, output.stat().st_size)
