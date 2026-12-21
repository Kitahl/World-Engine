"""Public institution discovery must describe every contract-backed work action."""

from world_engine import WorldEngine


def test_public_catalog_advertises_work_operations_with_canonical_requirements(tmp_path):
    engine = WorldEngine(tmp_path / "institutions.sqlite3")
    engine.create_save_slot("Institutions", campaign_id_hint="c")

    catalog = engine.resolve_turn("c", mode="capabilities", enforce_pbem=True)
    institution = next(
        capability
        for capability in catalog["capabilities"]
        if capability["capability_id"] == "institutions.interact"
    )
    metadata = institution["metadata"]
    schema = institution["input_schema"]
    canonical_actions = set()
    for branch in schema["oneOf"]:
        action = schema["$defs"][branch["$ref"].rsplit("/", 1)[-1]]["properties"]["action"]
        canonical_actions.update(action["enum"] if "enum" in action else [action["const"]])

    assert set(metadata["actions"]) == canonical_actions
    assert metadata["parameters"]["work_offers"]["required"] == []
    assert metadata["parameters"]["work_shift"]["required"] == ["job_id"]
    for action in ("resume_work_shift", "get_work_shift", "cancel_work_shift"):
        assert metadata["parameters"][action]["required"] == ["shift_id"]
    assert isinstance(metadata["time"], str)
    assert metadata["timing_details"]["work_shift"] == "server-owned authored shift duration"
    assert metadata["timing_details"]["resume_work_shift"] == "server-owned remaining shift duration"
    assert {"player_job_shifts?", "npc_jobs?", "activities?", "world_time?"} <= set(institution["writes"])
