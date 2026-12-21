from datetime import datetime, timezone

import pytest

from world_engine import WorldEngine


def test_create_location_is_transactional_create_only_and_replay_safe(tmp_path):
    engine = WorldEngine(tmp_path / "locations.sqlite3")
    when = datetime(1492, 1, 1, tzinfo=timezone.utc)
    engine.ensure_campaign("c", "Locations", when.isoformat())
    with engine._write_db() as db:
        before = tuple(db.execute("SELECT revision,world_time FROM campaigns WHERE id='c'").fetchone())
        first = engine.create_location_db(db, "c", "new", "New settlement", state={"origin": "founding"}, revision=1, when=when)
        assert engine.create_location_db(db, "c", "new", "New settlement", state={"origin": "founding"}, revision=1, when=when) == first
        with pytest.raises(ValueError, match="conflicts"):
            engine.create_location_db(db, "c", "new", "Overwrite", revision=1, when=when)
        assert tuple(db.execute("SELECT revision,world_time FROM campaigns WHERE id='c'").fetchone()) == before
        assert db.execute("SELECT COUNT(*) FROM locations WHERE campaign_id='c'").fetchone()[0] == 1
    with pytest.raises(RuntimeError, match="injected"), engine._write_db() as db:
        engine.create_location_db(db, "c", "rollback", "Rollback", revision=1, when=when)
        raise RuntimeError("injected completion failure")
    with engine._db() as db:
        assert db.execute("SELECT 1 FROM locations WHERE campaign_id='c' AND id='rollback'").fetchone() is None
        assert db.execute("SELECT COUNT(*) FROM inventories WHERE campaign_id='c'").fetchone()[0] == 0


@pytest.mark.parametrize("kwargs", [{"name": ""}, {"name": "x" * 201}, {"state": {"bad": float("nan")}}, {"state": []}])
def test_create_location_rejects_invalid_payload_without_rows(tmp_path, kwargs):
    engine = WorldEngine(tmp_path / "invalid.sqlite3")
    when = datetime(1492, 1, 1, tzinfo=timezone.utc)
    engine.ensure_campaign("c", "Locations", when.isoformat())
    values = {"name": "New", "revision": 1, "when": when, **kwargs}
    with engine._write_db() as db:
        with pytest.raises(ValueError):
            engine.create_location_db(db, "c", "new", **values)
        assert db.execute("SELECT COUNT(*) FROM locations WHERE campaign_id='c'").fetchone()[0] == 0
