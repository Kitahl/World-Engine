"""A service deficit should produce one paid project regardless of clock partition."""
from test_c4_civic_decisions import _town, _ledger


def _snapshot(world):
    with world._db() as db:
        return (_ledger(world), *[list(map(tuple, db.execute(sql))) for sql in (
            "SELECT world_time,scope_id,status FROM civilization_decisions ORDER BY world_time,scope_id",
            "SELECT project_kind,location_id,status FROM politics_projects ORDER BY id",
            "SELECT id,next_due_world_time FROM civilization_scopes ORDER BY id",
            "SELECT world_time,event_type FROM events WHERE event_type LIKE 'politics%' OR event_type LIKE 'civilization%' ORDER BY id",
            "SELECT service_kind,gap FROM settlement_service_needs ORDER BY service_kind",
        )])


def test_commitments_service_and_due_queue_are_partition_invariant(tmp_path):
    whole = _town(tmp_path / "whole")
    split = _town(tmp_path / "split")
    whole.advance_world("c", 4320)
    for _ in range(3):
        split.advance_world("c", 1440)
    snapshot = _snapshot(whole)
    assert snapshot == _snapshot(split)
    ledger, decisions, projects, pending, events, gaps = snapshot
    assert ledger == (95, 100, 18, 0)
    assert len(projects) == 1 and projects[0][-1] == "completed"
    assert decisions and pending and events
    assert ("guard", 0) in gaps
