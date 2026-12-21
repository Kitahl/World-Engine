# Build offline player and optional stdio bridge together.
from PyInstaller.utils.hooks import collect_data_files, copy_metadata
from pathlib import Path
import sys
root = Path(SPECPATH)
data = copy_metadata("mapwright") + collect_data_files("mapwright")
data += collect_data_files("jsonschema_specifications") + copy_metadata("mcp")
data += [(str(root / "world_engine/vendor/sqlite/windows-x64/sqlite3.dll"), "world_engine/vendor/sqlite/windows-x64")]
a = Analysis([str(root / "player_entry.py")], pathex=[str(root / "plugins/world-engine-desktop")],
             datas=data, hiddenimports=["app","tkinter","tkinter.ttk","tkinter.scrolledtext"],
             excludes=["pytest","boto3","botocore","webview","pyinstaller","PyInstaller","setuptools","pip"])
pyz = PYZ(a.pure)
ui = EXE(pyz, a.scripts, exclude_binaries=True, name="WorldEngine", console=False, upx=False)
bridge = EXE(pyz, a.scripts, exclude_binaries=True, name="WorldEngineBridge", console=True, upx=False)
COLLECT(ui, bridge, a.binaries, a.datas, name="world-engine-desktop", upx=False)
