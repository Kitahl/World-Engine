"""Review costs distinguish encounter time, action budgets and owned resources."""

import pytest

from standalone_presentation import choice_details
from test_player_powers_223 import accepted, make_world
from world_engine.player_powers import power_options
from world_engine.rules import RulesKernel


@pytest.mark.parametrize(("cap", "label", "params", "requirements", "cost", "risk"), [
    ("combat.start", "Start combat against Wolf", {}, "local opponents",
     "No direct item or coin cost", "risk of injury"),
    ("combat.next", "Continue your active combat", {}, "includes your character",
     "own actions and resources", "death save"),
    ("combat.end", "Withdraw", {"disposition": "withdraw"}, "grid edge",
     "No direct item or coin cost", "active opponents"),
    ("combat.end", "Close resolved combat", {}, "terminal combat outcome",
     "No direct item or coin cost", "effects that expire"),
    ("rules.generic", "Roll a death save", {"operation": "death_save"}, "unstable at 0 HP",
     "No direct item or coin cost", "lead to death"),
    ("rules.check", "Roll severe athletics", {"pbem_fpc": {"severity": "severe", "skill": "athletics"}},
     "skill check", "No direct item or coin cost", "can fail"),
])
def test_encounter_terms_follow_the_selected_action(cap, label, params, requirements, cost, risk):
    details = choice_details(dict(
        capability=cap, label=label,
        parameters=dict(params, combat_id="private-fight", price=999),
    ))
    assert requirements in details["prerequisites"]
    assert cost in details["cost"]
    assert risk in details["risk"]
    assert "private-fight" not in str(details) and "999" not in str(details)


@pytest.mark.parametrize(("action", "source", "risk"), [
    ("ignite", "Torch", "may spread"),
    ("douse", "Bucket with water", "Some fire can remain"),
    ("extinguish", "Blanket", "stay active"),
])
def test_environment_terms_use_visible_source_and_distinguish_likely_effect(action, source, risk):
    option = dict(
        capability="environment.interact",
        label=f"{action.capitalize()} dry hay · Camp (0, 0, 0) with {source} · 10 min",
        parameters={"action": action, "source": {"item_id": "private-item"}},
    )
    details = choice_details(option)
    assert details["target"] == "dry hay · Camp (0, 0, 0)"
    assert source in details["prerequisites"]
    assert details["cost"] == "No direct item or coin cost"
    assert risk in details["risk"]
    assert "private-item" not in str(details)


def test_investigation_cost_requires_actor_scoped_time_quote():
    option = dict(capability="agency.affordance.execute", label="Investigate local services",
                  parameters={"affordance_id": "private-op", "cost_minutes": 99})
    missing = choice_details(option)
    assert missing["time"] == missing["cost"] == "Not quoted"
    quoted = choice_details(dict(option, duration_minutes=120))
    assert quoted["time"] == "120 min"
    assert quoted["cost"] == "No direct item or coin cost"
    assert "local services" in quoted["next_step"]
    assert "private-op" not in str(quoted)


@pytest.mark.parametrize("suffix", ["99 gp", "99 chakra (99 available)"])
def test_activity_without_published_terms_has_no_invented_amount(suffix):
    option = dict(capability="rules.generic", label="Use Ward on yourself · " + suffix,
                  parameters={"operation": "resolve_activity",
                              "payload": {"activity_id": "private-power", "cost": 999}})
    details = choice_details(option)
    assert "Exact amounts unavailable" in details["cost"]
    assert all(mark not in details["cost"] for mark in ("99", "999", "private-power"))


def test_power_preview_matches_resource_receipt_in_isolated_save(tmp_path, monkeypatch):
    from test_commission_delivery import _desktop
    from standalone_player import PlayerSession
    engine = make_world(tmp_path)
    [offer] = power_options(engine, "c", "hero")
    # A generic proposal may precede the provider's full choice.
    import world_engine.action_proposals as proposals
    generic = dict(offer, label="Use River seal")
    del generic["review"]
    monkeypatch.setattr(proposals, "propose_actions", lambda *a, **kw: dict(candidates=[generic], discovery_actions=[]))
    _, scene = _desktop(engine, tmp_path, monkeypatch)
    matches = [o for o in scene["options"] if o["parameters"] == offer["parameters"]]
    assert len(matches) == 1
    details = choice_details(matches[0])
    visible = PlayerSession(bridge=True).get_state("rules.generic", query="River seal")
    assert details in visible["option_details"]
    assert details["target"] == "River seal · yourself"
    assert details["cost"] == "Spend 2 chakra (2 available)"
    assert "rules__setting" not in str(details)
    assert "can cancel" in details["risk"]
    assert RulesKernel(engine).get_resource("c", "character", "hero", "chakra")["current_value"] == 2

    result = accepted(engine, offer, "c2-encounter-resource")
    assert result["consumption"] == [{"resource": "chakra", "amount": 2, "remaining": 0}]
    assert RulesKernel(engine).get_resource("c", "character", "hero", "chakra")["current_value"] == 0
