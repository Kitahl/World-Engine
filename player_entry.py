"""Frozen Windows entry points share the same interpreter and dependencies."""
import sys
from pathlib import Path
import multiprocessing

if __name__ == "__main__":
    multiprocessing.freeze_support()
    if Path(sys.executable).stem.lower() == "worldenginebridge":
        if sys.argv[1:] == ["--isolated-smoke"]:
            from standalone_smoke import run
            run()
        else:
            from stdio_server import _serve
            _serve(Path(sys.executable).parent)
    elif sys.argv[1:] == ["--isolated-map-smoke"]:
        import tempfile
        import tkinter as tk
        import os
        with tempfile.TemporaryDirectory(prefix="we-map-") as home:
            os.environ.update(WORLD_ENGINE_PLAYER_HOME=home, WORLD_ENGINE_DATA_DIR=home,
                              WORLD_ENGINE_DB=str(Path(home)/"campaigns.sqlite3"))
            from standalone_player import PlayerSession
            from standalone_window import _PlayerWindow
            root = tk.Tk()
            player = PlayerSession()
            win = _PlayerWindow(root, player)
            try:
                import time
                deadline = time.monotonic() + 15
                while win.future is not None and time.monotonic() < deadline:
                    root.update()
                    time.sleep(.015)
                state = player.new_game("River", "River town", "Scout")
                win._show_state(state)
                win._toggle_map()
                root.update()
                if not win.map_view.active or not win.map_view.pool or not win.map_view.targets:
                    raise RuntimeError("Missing map")
            except Exception:
                if sys.stderr:
                    import traceback
                    traceback.print_exc()
                sys.exit(1)
            finally:
                win._close()
    else:
        from standalone_player import main
        main()
