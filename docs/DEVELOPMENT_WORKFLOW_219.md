# World Engine development workflow, contract 2.19

Run from the repository root in the project Python environment.

1. Run `python scripts/development_workflow.py --inventory --audit --row 60`. The static inventory finds literal provider declarations. The existing registry audit checks actual admitted capabilities. Neither proves gameplay.
2. Select a row or use `--changed world_engine/business_routes.py`. The existing manifest selects affected groups. Unknown paths and shared core changes select all groups. Unmapped rows fail explicit selection. Add the provider, shared hooks and actual gameplay witnesses to docs/checklist_automation.json.
3. For an intentional contract change, edit ACTION_CONTRACT_VERSION and review pinned test expectations. Use `--sync` to update version markers across seven surfaces. Review instruction content and new fields separately. The script does not generate gameplay logic or change a live account.
4. Run `python scripts/development_workflow.py --changed world_engine/business_routes.py --run --workers 2`. The runner isolates saves, deduplicates test units and writes fingerprinted reports. Review failures, skips and stale results. Only update the numbered row and matching evidence table after observing the required public consequence. `python scripts/ledger_reconcile.py` catches row and checkbox drift.
5. Package stable milestones with `python scripts/build_desktop_milestone.py --tools ../../artifacts/player_bundle_tools_1217 --mcp ../../artifacts/we_mcp_1217 --out ../../deliverables/WE57_219`. Use fresh output names. Build tools and the Windows Python environment are external prerequisites. The command checks the source manifest, builds in a temporary directory, extracts the binary archive, runs the disposable player and bridge check, checks both ZIPs, and records SHA-256 hashes. It never publishes externally.

## Examples for authors

- Animal care uses NPC stats animal_husbandry with species, sex, feed_item_id, eligibility flags tameable and trainable, gestation_days, maturity_days and optional product_item_id. Pastures need ownership of a resource node and animal_pasture.capacity metadata. See test_animal_husbandry.py.
- Existing paid market links can opt in using player_supply_agreement_v1. The local buyer must own the destination and approve the offered terms. Pausing leaves shipments in transit. See test_business_routes.py.
- Owner controls use the original structure and server quote. Repair requires a standing damaged structure. Renovation and expansion are one-time changes. Expansion needs a suitable rectangular lot with clearance. See test_construction_management.py.

These examples use authored fixtures. No new assets, offices or agreement rights are granted to existing characters.
