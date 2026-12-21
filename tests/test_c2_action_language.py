"""C2 suggestions stay advisory. Display terms come from the visible offer."""

import pytest

from standalone_player import PlayerSession
from standalone_presentation import choice_details, public_choice
from test_action_proposals import _world as street
from test_commission_delivery import _desktop, _offered, _orders, _play
from test_crop_lifecycle_public import _world as farm
from test_standalone_production import FARM, _choice
from test_starter_workshop_loop import generated_workshop as workshop_fixture
from world_engine.choice_discovery import rank_choices

generated_workshop = workshop_fixture


def test_duplicate_fields_ask_before_selection_even_with_one_result_per_page(tmp_path, monkeypatch):
    engine = farm(tmp_path)
    local, scene = _desktop(engine, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)
    request = "Could you till the soil for grain?"
    pages = [bridge.get_state(capability=FARM, query=request, page_size=1, offset=i) for i in range(2)]
    assert all(page["selection"]["total"] == 2 and "Ask" in page["selection"]["next_step"]
               for page in pages)
    assert [page["selection"]["next_offset"] for page in pages] == [1, None]
    fields = [page["options"][0] for page in pages]
    assert {choice["parameters"]["extractor_id"] for choice in fields} == {"hero-a", "hero-b"}
    assert fields == [c for c in local.suggest(request) if c["capability"] == FARM]
    for page in pages:
        detail, = page["option_details"]
        assert detail["target"] == "grain" and "seed" in detail["next_step"]
        assert "hero-" not in str(detail) and "hidden" not in str(detail)
    assert not local.pending() and local.get_state() == scene


def test_negative_requests_do_not_return_via_desktop_fallback(tmp_path, monkeypatch):
    engine = street(tmp_path / "street.sqlite3")
    local, scene = _desktop(engine, tmp_path, monkeypatch)
    bridge = PlayerSession(bridge=True)
    assert local.suggest("talk to Mira") and bridge.get_state(query="talk to Mira")["options"]
    for request in ("do not talk to Mira", "DON’T talk to Mira", "never talk to Mira",
                    "please don't speak with Mira", "talk to Mira without buying"):
        # Every query word is present in this decoy. Ordinary token matching would return it.
        assert not rank_choices(request, [{"label": request + " today"}])
        assert not bridge.get_state(query=request)["options"]
        assert not local.suggest(request)
    assert not local.pending() and local.get_state() == scene


def test_public_workshop_stage_prices_and_times_match_approved_turns(generated_workshop, tmp_path, monkeypatch):
    engine, payload, _ = generated_workshop
    actor = payload["characters"][0]["id"]
    order, offer = _offered(engine, actor, "place_commission")
    assert rank_choices("May I place an order for two tools?", [offer]) == [offer]
    assert rank_choices("May I place an order for three tools?", [offer]) == []
    _play(engine, actor, "order", offer)

    def preview(action):
        _, choice = _offered(engine, actor, action)
        visible = public_choice(engine, "shop", actor, choice, choice["parameters"])
        detail = choice_details(visible)
        assert choice["parameters"]["order_id"] not in str(detail)
        return choice, detail

    for action, next_step in (("prepare_commission", "parts"), ("finish_commission", "route")):
        choice, terms = preview(action)
        result = _play(engine, actor, action, choice)["steps"][0]["result"]
        assert terms["cost"] == f"Pay {result['cost_gp']} gp for this stage"
        assert terms["time"] == f"{result['duration_minutes']} min"
        assert next_step in terms["next_step"] and "non-refundable" in terms["risk"]
        # Each status read needs a new key. Replaying the first read would show the previous wage.
        updated, = _orders(engine, actor, "after-" + action)
        cancellation, = [choice_details(c) for c in updated["actions"]
                         if c["parameters"]["action"] == "cancel_commission"]
        assert cancellation["cost"] == f"{result['paid_gp']} gp spent on labor stays paid"

    dispatch, terms = preview("dispatch_commission")
    assert terms["time"] == "0 min to dispatch · 2 h freight"
    assert "cannot cancel" in terms["risk"] and "pickup" in terms["next_step"]
    _play(engine, actor, "dispatch", dispatch)
    _, scene = _desktop(engine, tmp_path, monkeypatch)
    _play(engine, actor, "wait", _choice(scene, "world.advance", minutes=60))
    _play(engine, actor, "wait-again", _choice(scene, "world.advance", minutes=60))
    _play(engine, actor, "walk", _choice(scene, "actor.move", destination=order["destination_id"], pace="walk"))
    pickup, terms = preview("collect_commission")
    assert rank_choices("pick up tools", [pickup]) == [pickup]
    result = _play(engine, actor, "collect", pickup)["steps"][0]["result"]
    assert terms["cost"] == f"Pay {result['cost_gp']} gp at pickup"
    assert "carrying capacity" in terms["prerequisites"] and "inventory" in terms["next_step"]


@pytest.mark.parametrize("action,label,requirement,risk,next_step", [
    ("plant", "Farm · plant · grain", "seed", "Weather", "water"),
    ("irrigate", "Farm · irrigate · grain", "water", "stored water", "harvest"),
    ("harvest", "Farm · harvest · grain", "active field", "pests", "inventory"),
    ("approach_wildlife", "Approach hostile Boar", "animal", "attack", "health"),
    ("approach_wildlife", "Approach Deer", "animal", "flee", "Observe"),
])
def test_stage_guidance_does_not_copy_request_fields(action, label, requirement, risk, next_step):
    cap = FARM if label.startswith("Farm") else "player.wilderness.interact"
    terms = choice_details(dict(label=label, capability=cap,
                                parameters=dict(action=action, price=999, target_id="private-canary")))
    assert requirement in terms["prerequisites"] and risk in terms["risk"] and next_step in terms["next_step"]
    assert "private-canary" not in str(terms) and "999" not in str(terms)
    if action in ("plant", "irrigate"):
        assert requirement in terms["cost"].lower() and "quantity not quoted" in terms["cost"]
