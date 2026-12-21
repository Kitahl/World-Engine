@echo off
setlocal
set "PLAYER_PYTHON=%~dp0.player-venv\Scripts\python.exe"
if not exist "%PLAYER_PYTHON%" (
    echo Run START_PLAYER.bat first to set up the local player.
    pause
    exit /b 1
)

"%PLAYER_PYTHON%" -m pip install -r "%~dp0requirements-desktop-mcp.txt"
if errorlevel 1 (
    echo Desktop plugin dependency installation failed.
    pause
    exit /b 1
)

echo Open this World Engine project in Codex in the ChatGPT desktop app.
echo In Plugins, choose World Engine Local and install World Engine Player.
pause
