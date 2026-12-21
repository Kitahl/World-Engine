# World Engine 5.7.0 living-world development update

This full Windows source package includes the custom-setting/startup hotfixes,
living-world and item-management work, settlement founding, warfare integration,
adaptive supply routing, and the latest settlement resource/land correction.

Extract the ZIP to a NEW folder, then run START_WORLD_ENGINE.bat. Do not copy a
test database into your saves or delete your existing World Engine data folder.
Close the previous running World Engine before starting this copy. This package
does not bundle your credentials, campaigns, virtual environment or API keys.

This is a DEVELOPMENT BUILD, not a fully release-qualified build. Historical
release reports in this archive describe their dated runs, not certification
of this snapshot. No existing release verifier or assertion was relaxed to
produce this development snapshot. The accompanying DEVELOPMENT_HANDOFF.json
records exact archive checks, extracted tests and unverified boundaries.

New generated current-profile worlds use the hardened founding defaults.
Existing policies and already-started projects are preserved, not rewritten.
See docs/SETTLEMENT_VIABILITY_CORRECTION.md and
docs/BASE_MECHANISMS_INTEGRATION_REPORT.md for behavior and known limitations.

Live Windows GUI/tunnel/ChatGPT connection, fresh-machine dependency installation
and physical audio are not certified by the isolated automated tests.
