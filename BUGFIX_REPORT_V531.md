# World Engine 5.3.1 — Startup Bug-Fix Report

## Reproduced failure

The extracted 5.3.0 package contained no virtual environment, as intended. First launch created `.venv\Scripts\python.exe`, but that partial environment contained no pip. Startup checked only for `python.exe`, then attempted `python -m pip install`, producing the generic exit-code-1 failure. The VBS path hid the same failure completely.

## Corrections

Startup now verifies pip explicitly, repairs it with bundled `ensurepip`, and performs at most one package-local venv rebuild when repair cannot run. Dependency installation is captured, logged, and followed by required-import verification. BAT error propagation and VBS failure visibility are independently covered on Windows.

The rebuild target is strictly `<extracted World Engine folder>\.venv`. Persistent campaigns, keys, configuration, system Python, and unrelated processes are not removed.

## Release gate

`scripts/startup_recovery_probe_v531.py` creates a real `venv --without-pip`, invokes the production recovery function, verifies pip and all runtime imports, and parses the VBS through Windows Script Host. `scripts/release_verify_v531.py` records that probe for both source and clean-extracted package verification.

