"""Desktop approval through the actual controller on disposable authored worlds."""
import standalone_player
from standalone_player import PlayerSession, _binding
from test_civic_projects import _accept_office, _ledger, _world as town
from test_player_business_controls import _world as mill
from test_standalone_production import _choice


def session(engine, tmp_path, monkeypatch):
    import app
    monkeypatch.setenv("WORLD_ENGINE_PLAYER_HOME", str(tmp_path))
    monkeypatch.setattr(app, "engine", engine)
    monkeypatch.setattr(standalone_player, "_open_engine", lambda root: app)
    player = PlayerSession()
    player.resume(engine.get_active_save_slot()["slot_id"])
    return player


def approve(player, cap, **fields):
    state = player.get_state()
    choice = _choice(state, cap, **fields)
    pid = player.stage_turn(dict(_binding(state), capability=cap,
                                 parameters=choice["parameters"]))["proposal_id"]
    receipt = player.approve(pid)
    assert receipt["status"] == "completed", receipt
    assert player.approve(pid) == receipt
    return receipt


def test_desktop_workplace(tmp_path, monkeypatch):
    engine, _ = mill(tmp_path / "work.sqlite3")
    player = session(engine, tmp_path, monkeypatch)
    cap = "player.business.interact"
    posted = approve(player, cap, action="post_vacancy", producer_id="hero-mill")
    assert posted["result"]["staffing"]["vacancies"][0]["active_workers"] == 0
    assert any("workers 0" in line for line in player.get_state()["production"])
    approve(player, cap, action="close_vacancy", job_id=posted["result"]["job_id"])


def test_desktop_public_works(tmp_path, monkeypatch):
    engine = town(tmp_path)
    _accept_office(engine)
    player = session(engine, tmp_path, monkeypatch)
    cap = "player.organization_civic.interact"
    receipt = approve(player, cap, action="approve_project")
    assert receipt["result"]["project_status"] == "active"
    assert any("Public works · active" in line for line in player.get_state()["production"])
    assert _ledger(engine) == (95, 18, 1, 3)
    approve(player, "world.advance", minutes=60)
    assert _ledger(engine)[2] == 1
