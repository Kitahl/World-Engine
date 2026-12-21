import pytest
from fastapi.testclient import TestClient
from test_public_player_crafting import _world, _turn, _qty, _recipe
from world_engine import WorldEngine

@pytest.mark.parametrize("roll,grade,item", [(0,"scrap","crumbs"), (20,"standard","bread"), (99,"fine","loaf")])
def test_quality_receipt(tmp_path, monkeypatch, roll, grade, item):
    api, engine = _world(tmp_path, monkeypatch)
    for code in ("crumbs", "loaf"):
        engine.save_item_def("c", code, code.title())
    _recipe(engine, "graded", inputs={"grain": 2}, metadata={"player_craftable": True,
        "craft_grades":{"fail_percent":20,"fine_percent":15,"fine_item_id":"loaf","scrap_item_id":"crumbs"}})
    calls = []
    def draw(n):
        calls.append(n)
        return roll
    monkeypatch.setattr(engine.rng,"randrange",draw)
    headers = {"Authorization": "Bearer player-crafting-test-key"}
    with TestClient(api.app) as client:
        req = _turn(engine, {"action":"craft","recipe_id":"graded"}, "graded")
        plan = client.post("/api/turn", headers=headers, json=dict(req, mode="plan", idempotency_key="preview"))
        assert plan.status_code == 200 and not calls and _qty(engine,"hero","grain") == 2
        body = client.post("/api/turn", headers=headers, json=req).json()
        result = body["steps"][0]["result"]
        assert result["quality"] == grade and result["success"] == (grade != "scrap")
        assert result["output"]["item_id"] == item
        assert body["action_time"]["entries"][0]["applied_minutes"] == 240
        assert client.post("/api/turn",headers=headers,json=req).json()["steps"][0]["result"] == result
    assert calls == [100]
    reopened = WorldEngine(tmp_path / "player-crafting.sqlite3")
    assert _qty(reopened,"hero","grain") == 0
    for key in ("bread","loaf","crumbs"):
        assert _qty(reopened,"hero",key) == (key == item)

