@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The World Engine private Python environment is missing. Complete normal setup first.
  exit /b 2
)
".venv\Scripts\python.exe" "scripts\checklist_runner.py" %*
set "qa_exit=%errorlevel%"
if "%~1"=="" pause
exit /b %qa_exit%
