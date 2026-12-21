import copy
import json
import sqlite3
from unittest.mock import patch

import pytest

from world_engine.action_contracts import ActionContractError
from world_engine.travel_selection import extend_quote_db, select_pace


class Engine:
    @staticmethod
    def _loads(value: str):
        return json.loads(value)


def quote():
    return dict(access_allowed=True, toll_gp=3, load_ratio=0.2, pace_options=[
        dict(pace="walk", minutes=10, extra_fatigue=1),
        dict(pace="ship", minutes=5, extra_fatigue=2, fare_gp=7),
    ])


def denied(q, pace, fee, minutes, suffix):
    with pytest.raises(ActionContractError) as exc:
        select_pace(q, pace, fee, minutes)
    assert exc.value.code == "ACTION_TRAVEL_" + suffix
    assert exc.value.stage == "feasibility"


def test_selection():
    q = quote()
    original = copy.deepcopy(q)
    assert select_pace(q, None, 3, 12)["minutes"] == 10
    assert select_pace(q, "ship", 10, 5)["total_due_gp"] == 10
    assert q == original
    denied(q, "ship", 3, 5, "TOLL_CHANGED")
    denied(q, "walk", 3, 12, "ROUTE_CHANGED")
    q["pace_options"][0]["minutes"] = 0
    assert select_pace(q, "walk", 3, 0)["minutes"] == 0
    q["pace_options"].pop(0)
    denied(q, None, 3, 10, "ROUTE_CHANGED")


@pytest.mark.parametrize("value", [True, False, -1, 2.0, "2", None])
def test_invalid_numbers(value):
    q = quote()
    denied(q, None, 3, value, "ROUTE_CHANGED")
    denied(q, "ship", value, 5, "TOLL_CHANGED")
    q["pace_options"][1]["fare_gp"] = value
    denied(q, "ship", 10, 5, "TOLL_CHANGED")


def test_denials():
    q = quote()
    q["pace_options"].append({"pace": "ship"})
    denied(q, "ship", 10, 5, "ROUTE_CHANGED")
    q["access_allowed"] = False
    denied(q, None, 3, 10, "ACCESS_REQUIRED")
    q = quote()
    q["toll_gp"] = 1_000_000
    denied(q, "ship", 1_000_007, 5, "TOLL_CHANGED")
    assert select_pace(q, "walk", 1_000_000, 10)["total_due_gp"] == 1_000_000


def test_extension():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE location_links(campaign_id,from_id,to_id,metadata_json);
        CREATE TABLE inventories(campaign_id,owner_kind,owner_id,item_id,qty,
            metadata_json TEXT NOT NULL DEFAULT '{}');
        CREATE TABLE item_defs(campaign_id,id,metadata_json,
            PRIMARY KEY(campaign_id,id));
        CREATE TABLE player_survival(campaign_id,character_id,enabled);
        INSERT INTO location_links VALUES ('c','a','b','[]');
        INSERT INTO inventories VALUES ('c','character','p','public',2,'{}'),
            ('c','character','p','concealed',3,'{"hidden":true}'),
            ('c','character','p','private',1,'{}');
        INSERT INTO item_defs VALUES ('c','public','{}'), ('c','concealed','{}'),
            ('c','private','{"hidden":true}');
    """)
    route = dict(path=["a", "b"], travel_hours=1.0)
    q = quote()
    q["pace_options"].pop()
    original = copy.deepcopy(q)
    args = Engine(), db, "c", "p", route, q
    legs = [dict(travel_modes_only=True, travel_modes={"ship": {}})]
    offer = dict(mode="ship", minutes=5, extra_fatigue=2,
                 fare_gp=7, item_id="public")
    sql = []
    db.set_trace_callback(sql.append)
    with (
        patch("world_engine.travel_modes.mode_offers") as modes,
        patch("world_engine.navigation.choices_db", return_value=[]) as nav,
        patch("world_engine.public_visibility.is_publicly_visible",
              side_effect=lambda m: not m.get("hidden")),
    ):
        out = extend_quote_db(*args)
        assert out["pace_options"][0]["pace"] == "walk"
        assert not any("inventories" in s for s in sql)
        modes.assert_not_called()
        sql.clear()
        assert not extend_quote_db(*args, legs=[])["pace_options"]
        modes.return_value = [
            offer, dict(offer, minutes=43201), dict(offer, fare_gp=999998)
        ]
        out = extend_quote_db(*args, legs=legs)
        assert not any("location_links" in s for s in sql)
        assert modes.call_args.args[2] == {"public": 2}
        assert ("concealed", 3, {}) in modes.call_args.kwargs["cargo"]
        assert nav.call_args.args[-1] is False
        assert out["pace_options"] == [
            dict(pace="ship", minutes=5, extra_fatigue=0, fare_gp=7)
        ]
        assert q == original
        db.execute("INSERT INTO player_survival VALUES ('c','p',1)")
        out = extend_quote_db(*args, legs=legs)
        assert out["pace_options"][0]["extra_fatigue"] == 2
        q["access_allowed"] = False
        assert not extend_quote_db(*args, legs=legs)["pace_options"]
        assert modes.call_count == 2
        assert nav.call_count == 3
    db.close()
