"""Qualify local social choices, consent, and lasting directed relationships."""

from datetime import datetime, timedelta

from world_engine import WorldEngine


CAPABILITY = "player.social.interact"


def _world(tmp_path):
    engine = WorldEngine(tmp_path / "social.sqlite3")
    engine.ensure_campaign("c", "Social", "1492-01-01T00:00:00+00:00")
    engine.upsert_location("c", "town", "Town")
    engine.upsert_character("c", "hero", "Hero", location="town", abilities={"cha": 15})
    engine.upsert_character("c", "other", "Other", location="town")
    slot = engine.ensure_save_slot_for_campaign("c", active_character_id="hero", activate=True)
    engine.set_simulation_seed("c", 7)
    engine.upsert_npc("c", "witness", "Witness", location="town")
    return engine, slot["slot_id"]


def _turn(engine, key, *, actor="hero", mode="execute", **parameters):
    return engine.resolve_turn(
        "c", actor_kind="character", actor_id=actor, enforce_pbem=True, pbem_policy_enabled=False,
        idempotency_key=key, mode=mode, intents=[{"capability": CAPABILITY, "parameters": parameters}],
    )


def _action(engine, key, approach, npc_id, **parameters):
    turn = _turn(engine, key, action="attempt", approach=approach, npc_id=npc_id, **parameters)
    assert turn["status"] == "completed", turn
    return turn["steps"][0]["result"]


def _inventory(engine, kind, actor_id):
    return {entry["item_id"]: entry["qty"] for entry in engine.get_inventory_items("c", kind, actor_id) if entry["qty"] > 0}


def test_introductions_directions_help_and_barter_have_durable_exact_outcomes(tmp_path):
    engine, _slot = _world(tmp_path)
    engine.upsert_location("c", "ford", "Ford")
    engine.upsert_location("c", "vault", "Hidden Vault", state={"hidden": True})
    engine.save_location_link("c", "town", "ford", 0.5)
    engine.save_location_link("c", "town", "vault", 1)
    engine.upsert_npc("c", "trader", "Trader", location="town", stats={"social_dc": 5, "social_offers": [
        {"id": "ration", "approach": "request_help", "item_id": "bread", "min_trust": 1},
        {"id": "rope-deal", "approach": "negotiate", "item_id": "rope", "exchange_item_id": "token"},
        {"id": "private-offer", "approach": "request_help", "item_id": "bread", "hidden": True},
    ]})
    for item in ("bread", "rope", "token"):
        engine.save_item_def("c", item, item.title())
    engine.set_inventory_item("c", "npc", "trader", "bread", 1)
    engine.set_inventory_item("c", "npc", "trader", "rope", 1)
    engine.set_inventory_item("c", "character", "hero", "token", 1)
    assert _action(engine, "introduction", "introduce", "trader")["introduced"] is True

    choices = _turn(engine, "read-options", action="options")["steps"][0]["result"]
    from standalone_options import local_options
    desktop = local_options(engine, engine.get_active_save_slot(), [CAPABILITY], [], [])[0]
    assert {"negotiate", "request_help", "ask_directions"} <= {
        o["parameters"]["approach"] for o in desktop
        if o["capability"] == CAPABILITY and o["parameters"]["action"] == "attempt"
    }
    assert {
        (option["parameters"]["approach"], option["parameters"]["offer_id"])
        for option in choices["social_actions"]
        if option["parameters"].get("npc_id") == "trader" and "offer_id" in option["parameters"]
    } == {("ask_directions", "ford"), ("request_help", "ration"), ("negotiate", "rope-deal")}
    assert "Hidden Vault" not in str(choices) and "private-offer" not in str(choices)
    before = engine.get_campaign("c")
    denied = _turn(engine, "hidden-route", action="attempt", approach="ask_directions", npc_id="trader", offer_id="vault")
    assert denied["status"] in {"failed", "rejected_by_action_boundary"}, denied
    assert _turn(engine, "help-plan", mode="plan", action="attempt", approach="request_help", npc_id="trader", offer_id="ration")["status"] == "planned"
    assert engine.get_campaign("c") == before and _inventory(engine, "character", "hero") == {"token": 1}

    route = _action(engine, "directions", "ask_directions", "trader", offer_id="ford")
    assert route["outcome"] == {"destination_id": "ford", "destination_name": "Ford", "travel_hours": 0.5}
    aid = _action(engine, "help", "request_help", "trader", offer_id="ration")
    assert (aid["reaction"], aid["outcome"]) == ("help_given", {"item_id": "bread", "qty": 1})
    barter = _action(engine, "barter", "negotiate", "trader", offer_id="rope-deal")
    assert barter["reaction"] == "agreement_fulfilled"
    assert _inventory(engine, "character", "hero") == {"bread": 1, "rope": 1}
    assert _inventory(engine, "npc", "trader") == {"token": 1}
    after = engine.get_campaign("c")
    assert (datetime.fromisoformat(after["world_time"]) - datetime.fromisoformat(before["world_time"])) == timedelta(minutes=15)

    engine = WorldEngine(engine.db_path)
    replay = _turn(engine, "barter", action="attempt", npc_id="trader", approach="negotiate", offer_id="rope-deal")
    assert replay["idempotent_replay"] is True
    assert replay["steps"][0]["result"] == barter
    assert engine.get_campaign("c") == after and _inventory(engine, "npc", "trader") == {"token": 1}


def test_jokes_rivalries_enmity_and_reconciliation_change_directed_bonds(tmp_path):
    engine, slot = _world(tmp_path)
    for npc in ("friend", "rival"):
        engine.upsert_npc("c", npc, npc.title(), location="town", stats={"social_dc": 5})
    engine.adjust_relationship("c", "friend", "hero", trust_delta=3, affection_delta=2, respect_delta=1)
    engine.adjust_relationship("c", "rival", "hero", respect_delta=6)
    _action(engine, "hello-friend", "introduce", "friend")
    _action(engine, "joke-a", "joke", "friend")
    friendship = _action(engine, "joke-b", "joke", "friend")
    assert (friendship["bond"], friendship["reputation"]) == ("friendship", "esteemed")
    assert engine.get_relationship("c", "hero", "friend")["trust"] == 0

    _action(engine, "hello-rival", "introduce", "rival")
    for attempt in range(5):
        result = _action(engine, f"insult-{attempt}", "insult", "rival")
        if attempt == 2:
            assert result["bond"] == "rivalry"
    assert result["bond"] == "enmity"
    _action(engine, "threat-a", "intimidate", "rival")
    assert _action(engine, "threat-b", "intimidate", "rival")["reputation"] == "distrusted"
    _action(engine, "reconcile-a", "reconcile", "rival")
    _action(engine, "reconcile-b", "reconcile", "rival")
    repaired = _action(engine, "reconcile-c", "reconcile", "rival")
    assert (repaired["reaction"], repaired["bond"], repaired["reputation"]) == ("reconciled", "acquaintance", "ordinary")

    engine = WorldEngine(engine.db_path)
    status = _turn(engine, "current-bonds", action="options")["steps"][0]["result"]
    assert {peer["npc_id"]: peer["bond"] for peer in status["relationships"]} == {
        "friend": "friendship", "rival": "acquaintance", "witness": "unintroduced",
    }
    engine.bind_save_slot_character(slot, "other")
    other = _turn(engine, "other-bonds", actor="other", action="options")["steps"][0]["result"]
    assert {peer["bond"] for peer in other["relationships"]} == {"unintroduced"}
    assert all(not peer["introduced"] for peer in other["relationships"])


def test_deception_reassurance_and_apology_change_directed_metrics(tmp_path):
    engine, _slot = _world(tmp_path)
    engine.upsert_npc("c", "neighbor", "Neighbor", location="town", stats={"social_dc": 5})
    engine.adjust_relationship("c", "neighbor", "hero", trust_delta=4, affection_delta=3,
                               respect_delta=6, fear_delta=7)

    def metrics(source="neighbor", target="hero"):
        relation = engine.get_relationship("c", source, target)
        return {key: relation[key] for key in ("trust", "affection", "respect", "fear")}

    before = engine.get_campaign("c")
    expected = {"trust": 4, "affection": 3, "respect": 6, "fear": 7}
    assert metrics() == expected
    for approach, reaction, changes in (
        ("deceive", "uncertain", {"trust": 1}),
        ("reassure", "calmer", {"trust": 1, "fear": -2}),
        ("insult", "angered", {"trust": -2, "affection": -1, "respect": -1}),
        ("apologize", "more_forgiving", {"trust": 2, "affection": 1}),
    ):
        receipt = _action(engine, f"metrics-{approach}", approach, "neighbor")
        assert receipt["reaction"] == reaction
        for metric, change in changes.items():
            expected[metric] += change
        assert metrics() == expected

    after = engine.get_campaign("c")
    assert datetime.fromisoformat(after["world_time"]) - datetime.fromisoformat(before["world_time"]) == timedelta(minutes=20)
    engine = WorldEngine(engine.db_path)
    replay = _turn(engine, "metrics-apologize", action="attempt", approach="apologize", npc_id="neighbor")
    assert replay["idempotent_replay"] is True
    assert replay["steps"][0]["result"] == receipt
    assert engine.get_campaign("c") == after
    assert metrics() == {"trust": 6, "affection": 3, "respect": 5, "fear": 5}
    assert metrics("hero", "neighbor") == metrics("neighbor", "other") == dict.fromkeys(expected, 0)
