# World Engine 5.3.2 build report

## Scope

Full Windows release derived from the verified 5.3.1 startup-recovery baseline. No database migration or public Action-count increase was introduced.

## Release gates

The release pipeline compiles Python, runs the full pytest suite, performs the exact five-Action static audit, runs the inherited real pip-less-venv startup recovery probe, runs an independent stale-5.2 schema refresh/acknowledgement/concurrency/URL-drift probe, runs the narrative release audit, verifies archive membership/hashes/duplicates, extracts the ZIP cleanly, and repeats the complete verification in the extracted tree.

## Key artifacts

- `CUSTOM_GPT_INSTRUCTIONS_V532.txt`
- `tests/test_v532_schema_refresh.py`
- `scripts/schema_refresh_probe_v532.py`
- `scripts/release_verify_v532.py`
- `scripts/package_v532.py`
- `WORLD_ENGINE_V532_HANDOFF.json` (generated)
- `world_engine_v5_3_2_SCHEMA_REFRESH_WINDOWS_FULL.zip` (generated)

Final counts, commit identity, archive size, SHA-256, and source/extracted results are recorded in the generated handoff JSON rather than predicted here.