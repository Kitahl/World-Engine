import json
import sqlite3

import pytest

from world_engine.item_bulk import validate_bulk_db
from world_engine.item_constraints import ItemConstraintError


class Engine:
    @staticmethod
    def _loads(value: str):
        return json.loads(value)


@pytest.fixture
def db():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE inventories(
            campaign_id,owner_kind,owner_id,item_id,qty
        );
        CREATE TABLE item_defs(
            campaign_id,id,metadata_json,PRIMARY KEY(campaign_id,id)
        );
        INSERT INTO item_defs VALUES
            ('c','a','{"bulk_l":2}'), ('c','b','{"bulk_l":0.5}'),
            ('c','zero','{"bulk_l":0}'), ('other','a','{"bulk_l":999}');
        INSERT INTO inventories VALUES
            ('c','character','hero','a',4),
            ('c','character','hero','b',1.5),
            ('c','character','hero','missing',0),
            ('c','character','other','missing',1),
            ('c','location','hero','missing',1),
            ('other','character','hero','missing',1);
    """)
    yield conn
    conn.close()


def check(db, qty=2.25, cap=10, inc=True, item="a"):
    return validate_bulk_db(
        Engine(), db, "c", "character", "hero", item, qty, cap, inc
    )


def test_replacement_scoping_and_read_only(db):
    statements = []
    db.set_trace_callback(statements.append)
    changes = db.total_changes
    assert check(db) == 5.25
    assert len(statements) == 1
    assert db.total_changes == changes
    assert check(db, 0, inc=False) == 0.75
    assert check(db, 3, item="zero") == 8.75
    assert check(db, 4, cap=1, inc=False) == 8.75


def test_new_row_and_tolerance(db):
    db.execute("INSERT INTO item_defs VALUES ('c','new','{\"bulk_l\":1}')")
    assert check(db, 1.25, item="new") == 10
    assert check(db, 1.2500000005, item="new") == pytest.approx(10)
    with pytest.raises(ItemConstraintError):
        check(db, 1.250000002, item="new")


def test_disabled_and_zero_capacity(db):
    assert check(db, cap=None, item="missing") is None
    db.execute("DELETE FROM inventories")
    assert check(db, 2, cap=0, item="zero") == 0
    with pytest.raises(ItemConstraintError):
        check(db, 1, cap=0)


@pytest.mark.parametrize("bad", [True, False, -1, "2", float("inf"), float("nan"), 10**400])
def test_invalid_values(db, bad):
    with pytest.raises(ItemConstraintError):
        check(db, qty=bad)
    with pytest.raises(ItemConstraintError):
        check(db, cap=bad)


@pytest.mark.parametrize("raw", [
    None, "{}", "[]", "{", '{"bulk_l":true}', '{"bulk_l":-1}',
    '{"bulk_l":"2"}', '{"bulk_l":1e999}', '{"bulk_l":NaN}',
])
def test_unknown_existing_bulk(db, raw):
    db.execute("UPDATE item_defs SET metadata_json=? WHERE id='b'", (raw,))
    with pytest.raises(ItemConstraintError):
        check(db, 5, cap=100)
    assert check(db, 1, inc=False) is None


def test_missing_definition_and_unloading(db):
    with pytest.raises(ItemConstraintError):
        check(db, 1, item="missing")
    db.execute("INSERT INTO inventories VALUES ('c','character','hero','missing',3)")
    assert check(db, 2, inc=False, item="missing") is None
    assert check(db, 0, inc=False, item="missing") == 8.75


def test_volume_overflow(db):
    db.execute("""UPDATE item_defs SET metadata_json='{"bulk_l":1e308}'
                  WHERE campaign_id='c' AND id='a'""")
    with pytest.raises(ItemConstraintError):
        check(db, 5, cap=1e308)
    assert check(db, 3, inc=False) is None


def test_volume_only_storage_roundtrip_and_migration(tmp_path):
    from world_engine.engine import WorldEngine
    from world_engine.item_policies import ItemPolicyKernel

    path = tmp_path / "volume.sqlite3"
    engine = WorldEngine(path)
    engine.ensure_campaign("c", "Volume")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", location="town")
    engine.save_item_def("c", "box", "Box", metadata={"bulk_l": 2})
    engine.set_inventory_item("c", "character", "hero", "box", 3)
    engine.save_possession_storage("c", "town", location_id="town", kind="warehouse", label="Locker")
    profile = dict(body_tags=["humanoid"], slot_capacities={"hands": 2},
                   manipulators={"hand": 2}, diet={"accepted_item_tags": ["food"]})
    ItemPolicyKernel(engine).configure_actor_profile("c", "character", "hero", **profile)
    with engine._write_db() as db:
        digest = db.execute("SELECT profile_digest FROM item_actor_profiles").fetchone()[0]
        db.execute("ALTER TABLE item_actor_profiles DROP COLUMN carrying_capacity_l")
    engine = WorldEngine(path)
    with engine._db() as db:
        old = ItemPolicyKernel(engine).get_item_actor_profile_db(db, "c", "character", "hero")
        assert "carrying_capacity_l" not in old
        assert digest == db.execute("SELECT profile_digest FROM item_actor_profiles").fetchone()[0]
    ItemPolicyKernel(engine).configure_actor_profile("c", "character", "hero", **profile, carrying_capacity_l=4)

    def move(action, qty, key):
        return engine.resolve_turn(
            "c", actor_kind="character", actor_id="hero", idempotency_key=key,
            enforce_pbem=True, pbem_policy_enabled=False,
            intents=[{"capability": "player.possessions.interact", "parameters":
                      dict(action=action, qty=qty, item_id="box", storage_id="town")}],
        )

    def stock():
        return tuple(engine.get_inventory_items("c", kind, who)[0]["qty"]
                     for kind, who in (("character", "hero"), ("location", "town")))

    assert move("store", 2, "unload")["status"] == "completed"
    assert stock() == (1, 2)
    before = engine.get_campaign("c")["world_time"]
    assert move("retrieve", 2, "too-much")["status"] != "completed"
    assert stock() == (1, 2)
    assert engine.get_campaign("c")["world_time"] == before
    assert move("retrieve", 1, "fits")["status"] == "completed"
    assert stock() == (2, 1)
    engine = WorldEngine(path)
    assert move("retrieve", 1, "fits")["status"] in {"completed", "replayed"}
    assert stock() == (2, 1)
    assert move("retrieve", 1, "over-limit")["status"] != "completed"
    assert stock() == (2, 1)
