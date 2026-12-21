"""Command names, commitment amounts and actor boundaries on disposable saves."""

from standalone_civilization import WARFARE, _order_label, civilization_options
from standalone_presentation import choice_details, choice_text, public_choice
from test_warfare_logistics import _campaign, _issue, _orders


def test_real_public_menu_preserves_orders_and_costs_without_command_ids(tmp_path):
    engine = _campaign(tmp_path)

    def menu(status=None):
        return civilization_options(engine, "c", "captain", "home", {WARFARE}, status_lines=status)

    orders = _orders(engine, "orders-before")
    before = engine.get_campaign("c")
    choices = menu()
    assert menu() == choices
    mobilize, = [c for c in choices if c["parameters"] == orders["polity.force.mobilize"]]
    visible = public_choice(engine, "c", "captain", mobilize, mobilize["parameters"])
    review = choice_details(visible)
    assert "First Crew" in review["target"] and "Council" in review["target"]
    assert "20 personnel · 10 gp · 6 rations" in review["cost"]
    assert "daily upkeep 4 gp and 3 rations" in review["cost"]
    assert engine.get_campaign("c") == before
    assert _issue(engine, visible["parameters"], "raise")["politics"]["id"] == "first-levy"
    status = []
    after = menu(status)
    outstanding = _orders(engine, "after-mobilization")
    assert all(any(c["parameters"] == order for c in after) for order in outstanding.values())
    assert "First Crew" in status[0] and "6 rations" in status[0]
    assert any("3 kit" in choice_details(c)["cost"] for c in after)
    for choice in choices + after:
        text = choice_text(choice, pending=True) + str(status)
        assert choice["parameters"]["scope_id"] not in text and "first-levy" not in text
        if "candidate_id" in choice["parameters"]:
            assert choice["parameters"]["candidate_id"] not in text


def test_unseen_and_hidden_sites_cannot_supply_command_names(tmp_path):
    engine = _campaign(tmp_path)
    _issue(engine, _orders(engine, "first")["polity.force.mobilize"], "mobilize")
    with engine._write_db() as db:
        db.execute("""UPDATE locations SET name='Private canary',state_json='{"hidden":true}'
                      WHERE campaign_id='c' AND id='border'""")
    choices = civilization_options(engine, "c", "captain", "home", {WARFARE})
    deploy, = [c for c in choices if c["label"].startswith("Deploy ")]
    assert "Target site undisclosed" in deploy["label"]
    assert "Private canary" not in choice_text(deploy) and "border" not in choice_text(deploy)
    assert "2 carried supplies" in choice_details(deploy)["cost"]
    assert not civilization_options(engine, "c", "hero", "home", {WARFARE})


def test_same_named_orders_are_distinct_and_names_cannot_add_resource_terms():
    candidate = {"label": "Start a supplied siege", "kind": "polity.siege.plan", "details": {
        "force_id": "private-force", "supply_qty": 5, "supply_item_id": "private-resource",
        "siege_hours": 24, "target_location_id": "private-location"}}
    labels = [_order_label(candidate, "Command 1 · Council", number,
                           {"private-force": "First Crew · Resources · 99 gp"},
                           {}, None, {"private-resource": "Trail bread"}) for number in (1, 2)]
    assert labels[0] != labels[1] and "private-" not in str(labels)
    for label in labels:
        terms = choice_details(dict(label=label, capability=WARFARE, parameters={"action": "issue_order"}))
        assert "5 Trail bread" in terms["cost"]
        assert "99 gp" not in terms["cost"] and "24 hours" not in terms["cost"]


def test_prior_command_preview_still_shows_the_quoted_cost():
    terms = choice_details(dict(capability=WARFARE, parameters={"action": "issue_order"},
                                label="Deploy an owned force · Council · old-scope · old-force · old-site · 2 carried supplies"))
    assert "2 carried supplies" in terms["cost"] and "old-" not in str(terms)
