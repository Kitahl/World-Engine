# World Engine 5.7.0 STARTUP HOTFIX1

Fixes first-run ModuleNotFoundError: pydantic before dependency installation.
The package now loads WorldEngine/DiceResult lazily; startup process helpers
remain usable on Python without third-party packages. Private SQLite
preloading and public engine imports are retained.

Only world_engine/__init__.py is replaced from the qualified 5.7.0 ZIP.
A cold-bootstrap regression test and this note are added; nothing is removed.
No simulation, save, API schema, graphics, or dependency-version change.

Extract the full archive into a new folder and run START_WORLD_ENGINE.bat.
Normal first-run dependency installation still requires network access.
Do not delete or overwrite your saved campaign data.

The original full suite passed on source and extracted 5.7.0. This hotfix
has focused source regressions and clean-extracted cold-bootstrap checks;
it does not claim a fresh full-suite, live tunnel, or graphical UI pass.
