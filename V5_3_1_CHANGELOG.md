# World Engine 5.3.1 — Startup Recovery

- Repairs an existing private `.venv` when `python.exe` exists but pip is missing.
- Performs one bounded rebuild of only the package-local `.venv` when its interpreter or `ensurepip` is unusable.
- Rechecks pip and all required imports after installation.
- Captures dependency output in `%LOCALAPPDATA%\WorldEngine\logs\dependency_install.log` and includes its path plus the error tail in failures.
- Makes the VBS launcher open a visible bootstrap window for missing/incomplete runtimes and display a message if hidden startup fails.
- Fixes BAT exit-code handling that previously used stale expansion inside parenthesized blocks.
- Corrects active startup, endpoint, API, Companion, schema, and instruction identity to 5.3.1.

