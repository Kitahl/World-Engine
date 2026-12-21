@echo off
setlocal
cd /d "%~dp0"
if exist "plugins\world-engine-desktop\WorldEngine.exe" (
  start "" "plugins\world-engine-desktop\WorldEngine.exe"
  exit /b 0
)
if not exist ".player-venv\Scripts\python.exe" (
  py -3.13 -m venv .player-venv || py -3.12 -m venv .player-venv || goto fail
)
if not exist ".player-venv\player-ready.txt" (
  ".player-venv\Scripts\python.exe" -m pip install -r requirements-player.txt || goto fail
  copy /y requirements-player.txt ".player-venv\player-ready.txt" >nul
)
start "" ".player-venv\Scripts\pythonw.exe" "standalone_player.py"
exit /b 0
:fail
echo Unable to set up the development environment. Use the Windows standalone ZIP or install Python 3.13 with Tk.
pause
exit /b 1
