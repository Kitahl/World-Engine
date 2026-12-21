"""Desktop discovery choices must match current, actor-scoped public offers."""

from datetime import datetime, timedelta

from standalone_options import local_options
from test_major_warfare_connection import _public_action, _select_character
from test_player_discovery import _engine, _fact, _target
from test_player_knowledge import CANONICAL_CANARY, FOREIGN_BELIEF, HERO_BELIEF, _world
from world_engine import WorldEngine
from world_engine.player_discovery import PlayerDiscoveryKernel

from standalone_discovery import (
    DISCOVERY, KNOWLEDGE, observation_choices, observation_receipt,
)


def test_discovery_authority_and_priority():
    targets = [
        dict(target_id=str(i), title="Stone", actions=["inspect", "destroy"])
        for i in range(30)
    ]
    targets += [
        dict(target_id="book", title="Page\nOne", actions=["read"]),
        dict(target_id="bad", title="Hidden", actions="read"),
    ]
    choices = observation_choices(dict(action="options", targets=targets), {}, [])
    params = [c["parameters"] for c in choices]
    assert len(params) == 27
    assert params[:3] == [dict(action=a) for a in ("search", "listen", "journal")]
    assert params[3] == dict(action="read", target_id="book")
    assert all(p["action"] == "inspect" for p in params[4:])
    assert all("\n" not in c["label"] for c in choices)
    assert observation_choices({}, {}, []) == []


def test_local_beliefs_and_cap():
    knowledge = dict(
        action="options",
        known_information=[
            dict(fact_id=str(i), belief_value="SECRET", uncertainty={"status": "believes", "confidence": .5}) for i in range(20)
        ],
        local_recipients=[
            dict(npc_id="away", name="Absent"),
            dict(npc_id="here", name="Mira"),
        ],
    )
    choices = observation_choices({}, knowledge, [{"id": "here"}])
    assert len(choices) == 13
    assert choices[0]["parameters"] == {"action": "journal"}
    assert all(c["parameters"]["npc_id"] == "here" for c in choices[1:])
    assert len({c["label"] for c in choices}) == 13
    assert "SECRET" not in repr(choices)
    assert len(observation_choices({}, knowledge, [])) == 1


def test_receipt_whitelists():
    item = dict(title="Page", summary="Ink", private="SECRET", target_id="SECRET")
    out = observation_receipt(DISCOVERY, dict(
        action="read", selected_target=item, new_findings=[item], hidden="SECRET"
    ))
    assert out["selected_target"] == {"title": "Page", "summary": "Ink"}
    assert "SECRET" not in repr(out)
    fact = dict(
        belief_value={"value": False, "truth": "SECRET"},
        provenance="SECRET", truth="SECRET",
        uncertainty=dict(status="uncertain", confidence=0.4, source="SECRET"),
    )
    report = observation_receipt(KNOWLEDGE, dict(
        action="journal", entries=[fact, {"belief_value": {"foreign": "SECRET"}}]
    ))
    assert report["entries"][0]["label"] == "BELIEF"
    assert report["entries"][0]["belief_value"] is False
    assert "belief_value" not in report["entries"][1]
    assert "SECRET" not in repr(report)
    assert observation_receipt(KNOWLEDGE, dict(
        action="tell", transmitted=True, truth="SECRET"
    )) == {"transmitted": True}
    assert observation_receipt(KNOWLEDGE, dict(action="tell", transmitted=1)) == {}
    assert observation_receipt("unknown", {"action": "read"}) == {}


def _choices(engine, actor="hero", caps=(DISCOVERY, KNOWLEDGE), people=()):
    slot = {"campaign_id": "c", "active_character": {"id": actor, "location": "square"}}
    return local_options(engine, slot, caps, list(people), [])[0]


def _execute(engine, choices, action, *, capability=DISCOVERY, actor="hero", key=None, **params):
    choice, = [item for item in choices if item["capability"] == capability
               and item["parameters"] == {"action": action, **params}]
    turn = _public_action(engine, actor, choice["parameters"], key or f"obs-{actor}-{action}", capability=capability)
    assert turn["status"] == "completed", turn
    assert "PRIVATE-CANARY" not in str(turn)
    return observation_receipt(capability, turn["steps"][0]["result"])


def test_desktop_discovery_choices_execute_and_journal_is_actor_local(tmp_path):
    engine = _engine(tmp_path)
    engine.upsert_npc("c", "merchant", "Merchant", location="square", hp=10, max_hp=10)
    _fact(engine)
    _target(engine, "notice", actions=["read"], fact_id="fact.notice")
    _target(engine, "carving", actions=["inspect"])
    _target(engine, "PRIVATE-CANARY", availability="private")
    _target(engine, "remote-letter", location="remote")
    for action in ("search", "listen"):
        _target(engine, f"secret-{action}", availability="search_only", actions=[action])
    with engine._write_db() as db:
        db.execute("UPDATE player_discovery_targets SET public_title=id WHERE campaign_id='c' AND availability!='public'")
    before = engine.get_campaign("c")
    choices = _choices(engine)
    assert _choices(engine, caps=()) == []
    assert {row["capability"] for row in _choices(engine, caps=[DISCOVERY])} == {DISCOVERY}
    assert engine.get_campaign("c") == before
    assert not any(word in str(choices) for word in ("PRIVATE-CANARY", "secret-", "remote-letter", "Readable safe text"))
    projected = PlayerDiscoveryKernel(engine).options("c", actor_id="hero")
    actions = {item["target_id"]: item["actions"] for item in projected["targets"]}
    assert actions["notice"] == ["read"] and actions["carving"] == ["inspect"]
    assert actions["canonical:npc:merchant"] == ["inspect"]
    person = _execute(engine, choices, "inspect", target_id="canonical:npc:merchant")
    assert person["selected_target"]["title"] == "Merchant" and not person["new_findings"]
    assert engine.get_campaign("c") == before
    read = _execute(engine, choices, "read", target_id="notice")
    assert read["selected_target"]["readable_text"] == "Readable safe text."
    for action in ("listen", "search"):
        report = _execute(engine, choices, action)
        assert [row["title"] for row in report["new_findings"]] == [f"secret-{action}"]
    engine = WorldEngine(engine.db_path)
    now = datetime.fromisoformat(engine.get_campaign("c")["world_time"])
    assert now == datetime.fromisoformat(before["world_time"]) + timedelta(minutes=15)
    log = _execute(engine, choices, "journal")
    assert {record["title"] for record in log["records"]} == {"secret-search", "secret-listen", "Notice"}
    belief, = _execute(engine, choices, "journal", capability=KNOWLEDGE, key="beliefs")["entries"]
    assert belief["label"] == "BELIEF" and belief["uncertainty"] == {"status": "believes", "confidence": .8}
    _select_character(engine, "other")
    assert _choices(engine) == []
    other = _choices(engine, "other")
    assert _execute(engine, other, "journal", actor="other")["records"] == []
    assert _execute(engine, other, "journal", actor="other", capability=KNOWLEDGE, key="other-beliefs")["entries"] == []


def test_tell_menu_and_receipts_exclude_hidden_people_foreign_truth_and_doubts(tmp_path):
    engine = _world(tmp_path)
    choices = _choices(engine, caps=[KNOWLEDGE], people=[{"id": npc} for npc in ("local", "hidden", "remote")])
    tells = [item["parameters"] for item in choices if item["parameters"]["action"] == "tell"]
    assert tells == [{"action": "tell", "fact_id": "fact.bridge", "npc_id": "local"}]
    journal = _execute(engine, choices, "journal", capability=KNOWLEDGE)
    assert HERO_BELIEF in str(journal)
    assert {entry["uncertainty"]["status"] for entry in journal["entries"]} == {"believes", "doubts"}
    sent = _execute(engine, choices, "tell", capability=KNOWLEDGE, fact_id="fact.bridge", npc_id="local")
    assert sent == {"transmitted": True}
    for hidden in (CANONICAL_CANARY, FOREIGN_BELIEF, "HIDDEN-NPC-CANARY", "CANONICAL-DOUBT-CANARY"):
        assert hidden not in repr((choices, journal, sent))


def test_desktop_sign_book_letter_record_and_reopened_journal(tmp_path, monkeypatch):
    from test_desktop_civic_and_hiring import approve, session

    engine = _engine(tmp_path)
    documents = {"sign": "Use the east gate.", "book": "The crossing was built in spring.",
                 "letter": "Meet me by the mill.", "record": "Four sacks arrived today."}
    for kind, body in documents.items():
        _target(engine, kind, actions=["read"])
        with engine._write_db() as db:
            db.execute("UPDATE player_discovery_targets SET public_title=?, readable_text=? WHERE campaign_id='c' AND id=?",
                       (kind.title(), body, kind))
    _target(engine, "PRIVATE-CANARY", availability="private")
    player = session(engine, tmp_path, monkeypatch)
    assert "PRIVATE-CANARY" not in repr(player.get_state())
    for kind, body in documents.items():
        receipt = approve(player, DISCOVERY, action="read", target_id=kind)
        assert body in receipt["summary"] and receipt["result"]["selected_target"]["title"] == kind.title()
    reopened = session(WorldEngine(engine.db_path), tmp_path, monkeypatch)
    journal = approve(reopened, DISCOVERY, action="journal")
    assert {row["readable_text"] for row in journal["result"]["records"]} == set(documents.values())
    assert "PRIVATE-CANARY" not in repr(journal)

