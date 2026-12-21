"""Format a confirmed ledger step. Do not read or write the current world here."""
from standalone_discovery import DISCOVERY, KNOWLEDGE, observation_receipt


def _organizations(summary, description, detail):
    if "attendance" in detail:
        summary = (f"{description.removeprefix('hold_').capitalize()} · "
                   f"{detail['attendance']} attended including you. Spent {detail['cost_gp']:g} gp.")
    return summary


def _rest_receipt(result):
    """Project the character's recovery only. World simulation and reactions stay private."""
    if not isinstance(result, dict) or type(result.get("completed")) is not bool:
        return {}
    completed = result["completed"]
    detail = {"completed": completed, "success": completed}
    if result.get("rest_type") in ("short", "long"):
        detail["rest_type"] = result["rest_type"]
    if completed:
        if type(result.get("healed")) is int:
            detail["healed"] = result["healed"]
        detail["resources_recovered"] = [
            {"resource": row["resource"][:100], "old": row["old"], "new": row["new"]}
            for row in result.get("resources_recovered", [])
            if isinstance(row, dict) and isinstance(row.get("resource"), str)
            and type(row.get("old")) is int and type(row.get("new")) is int
        ][:24]
    return detail


def _rules_generic(summary, detail, proposal):
    if proposal["parameters"].get("operation") == "rest":
        if "completed" not in detail:
            return "Check your character sheet to confirm recovery."
        label = detail.get("rest_type", "").capitalize() + " rest"
        if not detail["completed"]:
            return f"{label} ended without recovery."
        summary = f"{label} completed."
        if detail.get("healed"):
            summary += f" Recovered {detail['healed']} HP."
        for resource in detail["resources_recovered"]:
            summary += f" {resource['resource']} {resource['old']} → {resource['new']}."
        return summary
    if proposal["parameters"].get("operation") in ("resolve_activity", "list_effects"):
        if proposal["parameters"]["operation"] == "list_effects":
            summary = "Active effects"
        else:
            summary = "Power interrupted." if detail.get("cancelled") else "Power resolved."
            if "hit" in detail:
                summary = "Your attack hit." if detail["hit"] else "Your attack missed."
                if "damage_applied" in detail:
                    summary += f" Damage dealt · {detail['damage_applied']}."
            if detail.get("healed"):
                summary += f" Restored {detail['healed']} health."
            for spent in detail.get("consumption", []):
                summary += f" Spent {spent['amount']} {spent['resource']}."
        for effect in detail.get("effects", []):
            summary += f"\n{effect['name']}"
            if effect.get("resistances"):
                summary += " · resists " + ", ".join(effect["resistances"])
    return summary


def _discovery(summary, detail):
    if detail.get("action") == "actions":
        if detail["ambiguous_targets"]:
            labels = [c["label"] for group in detail["ambiguous_targets"] for c in group["choices"]]
            summary = "Several targets match. Please clarify. " + " · ".join(labels[:6])
        elif detail["candidates"]:
            summary = "Available suggestions for review\n" + "\n".join(
                c["label"] for c in detail["candidates"])
        else:
            summary = "No matching action here. Refresh the scene or try another name."
    elif detail:
        rows = detail.get("records", detail.get("new_findings", []))
        if detail.get("selected_target"):
            rows = [detail["selected_target"]]
        lines = ["\n".join(r[key] for key in ("title", "summary", "readable_text") if r.get(key))
                 for r in rows]
        summary = "\n\n".join(filter(None, lines)) or "No findings to report."
    return summary


def _knowledge(summary, description, detail):
    if "entries" in detail:
        lines = []
        for entry in detail["entries"]:
            uncertainty = entry.get("uncertainty", {})
            line = " · ".join(str(entry[key]) for key in ("subject_key", "predicate", "belief_value") if key in entry)
            confidence = f" ({uncertainty['confidence']:.0%})" if "confidence" in uncertainty else ""
            source = entry.get("source_kind", "belief")
            lines.append(f"{source.title()} · {line} · {uncertainty.get('status', 'uncertain')}{confidence}")
            for statement in entry.get("statements", []):
                lines.append(f"  {statement['action'].replace('_', ' ')} · {statement['world_time']}")
        summary = "\n".join(lines) or "Your knowledge journal is empty."
    elif "transmitted" in detail:
        speech = {"lie": "You made a false statement.", "spread_rumor": "You passed on a rumor.",
                  "share_secret": "You shared a secret.", "contradict": "You corrected your earlier statement."}
        summary = speech.get(description, "You shared a belief.") if detail["transmitted"] else "The belief was not shared."
    return summary


def _organization_warfare(summary, detail, result):
    if isinstance((result or {}).get("command"), dict):
        command = result["command"]
        projected = detail["command"] = {}
        if isinstance(command.get("logistics"), dict):
            supply = command["logistics"]
            projected["logistics"] = {k: supply[k] for k in
                ("amount", "resource_key", "supply_remaining", "readiness", "morale", "paid_through")
                if k in supply and type(supply[k]) in (str, float, int)}
            summary = "Force support recorded."
            for key in ("supply_remaining", "readiness", "morale", "paid_through"):
                if key in projected["logistics"]:
                    summary += f" {key.replace('_', ' ').capitalize()} · {supply[key]}."
        if isinstance(command.get("resolution"), dict):
            resolution = command["resolution"]
            projected["resolution"] = {k: resolution[k] for k in ("success", "supplies_disrupted")
                                        if k in resolution and type(resolution[k]) in (bool, int, float)}
            summary = "Battle resolved."
            if "supplies_disrupted" in projected["resolution"]:
                summary += f" Supplies disrupted · {resolution['supplies_disrupted']:g}."
    return summary


def _actor_move(summary, detail):
    summary = "Travel resolved. The current scene shows your location."
    journey = detail.get("journey", {})
    toll = journey.get("paid_toll_gp")
    if toll:
        summary += f" Paid {toll} gp in tolls."
    if journey.get("fare_gp"):
        summary += f" Paid {journey['fare_gp']:g} gp in fares."
    if journey.get("ship_operations"):
        ops = journey["ship_operations"]
        summary += f" Crew {ops['crew_count']} · rations used {ops['rations_used']} · upkeep {ops['maintenance_used']}."
    if journey.get("navigation"):
        summary += f" Navigation · {journey['navigation']}."
    return summary


def _companions(summary, description, outcome, detail):
    if outcome == "terms_agreed":
        terms = detail["logistics"]
        summary = (f"Paid {detail['wage_paid']:g} {terms['currency_key']} up front. "
                   f"Agreed to share {terms['share_bps'] / 100:g}% of local sales.")
    elif outcome == "terms_refused":
        summary = "Terms declined. No wage paid."
    elif outcome in {"supply_shared", "supply_returned"}:
        verb = "Entrusted" if outcome == "supply_shared" else "Retrieved"
        summary = f"{verb} {detail['qty']:g} × {detail['item_id']}."
    elif description == "status":
        summary = f"{len(detail.get('companions', []))} companions."
        for companion in detail.get("companions", []):
            if "loyalty" in companion:
                summary += f" {companion['npc_id']} · {companion['loyalty']}."
        for breach in detail.get("recent_breaches", []):
            taken = ", ".join(f"{item['qty']:g} × {item['item_id']}" for item in breach["retained_supplies"])
            summary += f" {breach['npc_id']} left with {taken}."
    return summary


def _social(summary, detail):
    if detail.get("reaction"):
        summary = f"Reaction · {detail['reaction'].replace('_', ' ')}."
        agreement = detail.get("outcome") or {}
        if isinstance(agreement, dict) and agreement.get("promise_status") == "promised":
            summary += f" Return {agreement['qty']:g} {agreement['item_id']} by {agreement['due']}."
        if detail.get("bond"):
            summary += f" Relationship · {detail['bond']}."
    return summary


def _mission_line(mission):
    title = mission["title"]
    status = mission.get("quest_status", mission["status"]).replace("_", " ")
    line = f"{title} · {status}."
    for objective in mission.get("objectives", [])[:6]:
        if objective:
            line += "\n" + objective
    if mission["status"] in {"offered", "accepted"} and "amount" in mission:
        line += f"\nReward on completion · {mission['amount']:g} {mission['currency_key']}"
        reward = mission.get("accepted_reward") or mission.get("offered_reward") or {}
        if "xp" in reward:
            line += f" and {reward['xp']} XP"
        line += "."
    for node in mission.get("objective_progress", []):
        if node.get("status") == "active" and node.get("deadline_world_time"):
            line += f"\nActive objective deadline · {node['deadline_world_time']}."
    return line


def _institutions(summary, description, detail, result):
    if detail.get("mission"):
        mission = detail["mission"]
        summary = _mission_line(mission)
        if description == "negotiate_mission":
            term = next((term for term in mission.get("negotiation_terms", [])
                         if term["term_id"] == mission.get("selected_term_id")), None)
            if term:
                summary += f"\nSelected term · {term['label']} ({term['extend_minutes']} min extension)."
    elif description == "mission_offers":
        missions = detail.get("missions", []) + detail.get("active_missions", [])
        summary = "\n\n".join(_mission_line(mission) for mission in missions[:12]) or "No mission offers or active missions."
    elif isinstance(enrollment := (result or {}).get("enrollment"), dict):
        detail.setdefault("enrollment", {}).update(_interaction_entry(enrollment, (
            "id", "offering_id", "rule_object_id", "status", "required_minutes", "completed_minutes",
            "session_minutes", "next_due_world_time", "next_retry_world_time", "payment_mode", "currency_key", "amount",
        )))
        summary = (f"Lesson {enrollment['status']} · "
                   f"{enrollment['completed_minutes']}/{enrollment['required_minutes']} min studied.")
        if description == "start_teaching" and enrollment["payment_mode"] == "paid":
            summary += f" Reserved {enrollment['amount']:g} {enrollment['currency_key']}."
        if enrollment["status"] == "active" and enrollment.get("next_due_world_time"):
            summary += f" Next session due at {enrollment['next_due_world_time']}."
        elif enrollment["status"] == "retrying" and enrollment.get("next_retry_world_time"):
            summary += f" Next attempt at {enrollment['next_retry_world_time']}."
    elif description == "training_offerings":
        offerings = detail["offerings"] = [
            _interaction_entry(course, ("id", "rule_object_id", "required_minutes", "session_minutes",
                                        "price", "currency_key", "waiver_available"))
            for course in (result or {}).get("offerings", [])[:24]
        ]
        summary = "\n".join(
            f"{course['rule_object_id'].replace('_', ' ')} · {course['required_minutes']} min"
            + (f" · {course['price']:g} {course['currency_key']}" if course["price"] > 0 else "")
            + (" · fee waiver available" if course["waiver_available"] else "")
            for course in offerings
        ) or "No local training offers."
    elif description == "work_offers":
        summary = "\n".join(
            f"{offer['title']} · {offer['shift_minutes']} min · "
            f"{offer['payment']['amount']:g} {offer['payment']['currency_key']}"
            for offer in detail.get("offers", [])
        ) or "No local work offers."
    elif detail.get("shift"):
        shift = detail["shift"]
        pay = shift.get("payment") or {}
        summary = f"{shift['title']} · {shift['status'].replace('_',' ')}."
        terms = shift.get("contract") or {}
        if "practice_shifts" in terms:
            summary += f" Practice shifts {terms['practice_shifts']}."
        if terms.get("qualified"):
            summary += " Qualification earned."
        if terms.get("produced"):
            summary += f" Produced {terms['produced']}."
        if pay.get("paid"):
            summary += f" Paid {pay['amount']:g} {pay['currency_key']}."
    return summary


def _combat_next(summary, detail, result):
    responses = (result or {}).get("npc_responses", [])
    detail["responses"] = [
        {key: r[key] for key in ("side", "status", "hit", "damage_applied") if key in r}
        for r in responses if isinstance(r, dict)
    ]
    summary = f"Combat advanced. {len(responses)} NPC turns resolved."
    return summary


def _population_inspect(summary, detail, result):
    if (result or {}).get("settlement"):
        local = result["settlement"]
        view = {k: local[k] for k in ("food", "water", "housing", "employment", "safety", "hazard",
                "prosperity", "stability", "migration_outlook") if isinstance(local.get(k), str)}
        detail.clear()
        detail["settlement"] = view
        summary = "Local estimates\n" + "\n".join(f"{k.replace('_',' ').capitalize()} · {v}" for k,v in view.items())
    return summary


def _advancement(summary, description, detail, result):
    if description == "advance" and (result or {}).get("advancement"):
        advance = result["advancement"]
        detail["advancement"] = {key: advance[key] for key in ("class_id", "level", "newly_available_activities")}
        summary = f"You advanced to level {advance['level']}."
    return summary


def _rules_check(summary, detail):
    summary = f"Check {'passed' if detail.get('success') else 'failed'}." if "success" in detail else "Check recorded."
    return summary


def _npc_dialogue_context(summary, detail):
    npc = (detail.get("npc") or {}).get("name") or "a local person"
    topic = detail.get("topic")
    summary = f"You spoke with {npc}" + (f" about {topic}." if topic and topic != "general" else ".")
    places = (detail.get("dialogue_plan") or {}).get("public_local_infrastructure") or {}
    nearby = [s["name"] for s in places.get("services", []) if s.get("available") and s.get("name")]
    if nearby:
        summary += " Nearby services include " + ", ".join(nearby[:4]) + "."
    return summary


def _farming(summary, detail, result):
    if (result or {}).get("extraction", {}).get("extracted"):
        take = result["extraction"]
        detail["extraction"] = {k: take[k] for k in ("item_id", "qty", "inventory_after")}
        summary = f"Harvested {take['qty']:g} × {take['item_id']}. Now carrying {take['inventory_after']:g}."
    return summary


def _business(summary, description, detail, result):
    if detail.get("order_id"):
        from standalone_production import commission_summary
        summary = commission_summary(detail)
    elif description == "operate" and "production_batches" in (result or {}):
        batches = detail["production_batches"] = result["production_batches"]
        summary = f"Completed {batches} production batch{'es' if batches != 1 else ''}." if batches else "No batch completed. Check inputs and running costs."
        for field in ("inventory_deltas", "balance_deltas"):
            changes = [{"key": row["key"], "delta": row["delta"]} for row in result.get(field, [])[:16]]
            if changes:
                detail[field] = changes
                summary += " Net " + ", ".join(f"{c['delta']:+g} {c['key']}" for c in changes) + "."
    elif description == "post_vacancy":
        summary = "Vacancy posted. A worker must still choose the job."
    elif description == "close_vacancy":
        summary = "The unfilled vacancy is closed."
    elif description == "quote" and detail.get("offer"):
        offer = detail["offer"]
        summary = f"The asking price is {offer['price']:g} {offer['currency_key']}. "
        summary += "You can afford this offer." if offer["affordable"] else "You need more funds."
    elif description == "purchase" and detail.get("status") == "producer_acquired":
        summary = f"Business acquired. Paid {detail['price']:g} {detail['currency_key']}."
    elif description == "status" and detail.get("business"):
        business = detail["business"]
        product = (business.get("recipe") or {}).get("output", {}).get("name")
        summary = f"{product or 'Business'} · {'active' if business['active'] else 'paused'}."
    elif description == "options" and isinstance(result, dict):
        from standalone_production import commission_display
        _, order_lines = commission_display(result)
        lines = [
            f"{producer['recipe']['output']['name']} · {'active' if producer['active'] else 'paused'}."
            for producer in result.get("producers", [])[:12]
        ]
        lines.extend(
            f"{offer['recipe']['output']['name']} business from {offer['seller']['name']} · "
            f"{offer['price']:g} {offer['currency_key']}."
            for offer in result.get("acquisition_offers", [])[:12]
        )
        detail["commission_guidance"] = [line[:500] for line in order_lines[:12]]
        lines.extend(detail["commission_guidance"])
        summary = "\n".join(lines) or "Check the current business choices for available services."
    elif description == "set_service_terms":
        service = detail["service"]
        summary = (f"{service['name']} · {'open' if service['open'] else 'closed'} · "
                   f"{service['price']:g} {service['currency_key']} per stay.")
    elif description == "set_market_prices":
        summary = (f"Market multipliers · purchases {detail['buy_markup']:g}, "
                   f"sales {detail['sell_discount']:g}.")
    return summary


def _organization_civic(summary, description, outcome, detail, result):
    if description == "approve_project" and detail.get("project_id"):
        summary = "Construction started. Work will advance on the settlement clock."
    elif description == "enact_law" and "max_restitution" in result:
        detail["max_restitution"] = result["max_restitution"]
        summary = f"Law enacted. Local restitution is now capped at {result['max_restitution']:g} gp."
    elif description == "negotiate":
        summary = f"Agreement {outcome}."
    return summary


def _wilderness(summary, description, detail):
    if description == "creature":
        from world_engine.creature_policy import LABELS
        return LABELS.get(detail.get("behavior"), "Creature action") + " · 60 min"
    if description == "observe_wildlife":
        animals = [c["name"] for c in detail.get("visible_creatures", []) if c.get("name")]
        stocks = [f"{s['name']} · {s['qty']:g} stock units" for s in detail.get("aggregate_wildlife", [])]
        summary = "Individual sightings · " + (", ".join(animals) or "none")
        for entry in detail.get("wildlife_behavior", []):
            summary += f"\n{entry['name']} · {entry['behavior'].replace('_', ' ')}"
        for plant in detail.get("vegetation", []):
            summary += (f"\n{plant['name']} · {plant['stage']} · {plant['seedlings']} seedlings, "
                        f"{plant['saplings']} saplings, {plant['mature_plants']} mature")
        if stocks:
            summary += "\nLocal wildlife resources\n" + "\n".join(stocks)
    elif "regeneration_after" in detail:
        summary = (f"{detail['name']} · daily recovery changed from "
                   f"{detail['regeneration_before']:g} to {detail['regeneration_after']:g} before seasonal effects.")
    elif detail.get("outcome") == "attacked":
        summary = f"{detail['name']} attacked. Damage taken · {detail['damage_applied']}."
    elif detail.get("outcome") == "retreated":
        summary = f"{detail['name']} retreated as you approached."
    elif "remaining_qty" in detail:
        summary = f"Collected {detail['qty']:g} unit{'s' if detail['qty'] != 1 else ''}. Local stock remaining · {detail['remaining_qty']:g}."
    elif description == "observe":
        finds = [d["name"] for d in detail.get("discoveries", []) if d.get("name")]
        summary = "You find " + ", ".join(finds) + "." if finds else "You find no resources to gather here."
        if detail.get("shortcuts_discovered"):
            summary += f" Shortcuts discovered · {detail['shortcuts_discovered']}."
        if detail.get("navigation") == "oriented":
            summary += " You found your bearings."
    return summary


def _interaction_entry(source, fields):
    return {key: source[key][:200] if isinstance(source[key], str) else source[key]
            for key in fields if key in source and type(source[key]) in (str, bool, int, float)}


def _interaction_object(source, project):
    fields = ("id", "kind", "operations", "item_id")
    return {**project({key: source[key] for key in fields if key in source}),
            **_interaction_entry(source, ("is_open", "activated"))}


def _interaction_receipt(action, result, project):
    detail = project(result)
    # These values come from the actor-scoped interaction result. Keep only
    # the public fields for each entry and apply the desktop list limit.
    if action == "options":
        for family, fields in (
            ("npcs", ("id", "name", "gift_response")),
            ("reportable_crimes", ("id", "offense", "status")),
            ("justice_actions", ("crime_id", "offense", "action")),
            ("transferable_items", ("item_id", "name", "available")),
        ):
            detail[family] = [_interaction_entry(row, fields) for row in result.get(family, [])[:24]]
        detail["objects"] = [_interaction_object(row, project) for row in result.get("objects", [])[:24]]
    if isinstance(obj := result.get("object"), dict):
        detail["object"] = _interaction_object(obj, project)
    if action in ("sneak", "pickpocket") and type(result.get("detected")) is bool:
        detail["detected"] = result["detected"]
    return detail


def _interact(summary, description, detail):
    if description == "options":
        summary = "Local interactions reviewed. Check visible people, services, objects and witness reports."
    elif description == "inspect" and "object" in detail:
        summary = "Object inspected. Review its state and available actions."
    elif description == "rent_lodging" and "ends_at" in detail:
        summary = f"Bed reserved through {detail['ends_at']}."
    elif description == "gift" and detail.get("success") is True:
        summary = {
            "appreciated": "The recipient appreciated your gift.",
            "accepted_guardedly": "The recipient accepted your gift but remained guarded.",
        }.get(detail.get("outcome"), "The recipient accepted your gift.")
    elif description in ("sneak", "pickpocket") and detail.get("success") is False:
        summary = "You were noticed during the attempt." if detail.get("detected") else "The attempt failed."
    return summary


_RECIPE_BLOCKERS = {
    "missing_recipe_knowledge": "Learn the recipe",
    "missing_station": "Find the required station",
    "missing_tool": "Obtain the required tool",
    "missing_qualification": "Obtain the required qualification",
    "insufficient_inputs": "Gather the required materials",
}


def _crafting(summary, description, detail, result):
    if description == "craft" and detail.get("output"):
        output = detail["output"]
        verb = "Batch failed. Recovered" if detail.get("quality") == "scrap" else "Made"
        summary = f"{verb} {output['quantity']:g} × {output['name']}."
    elif description == "options":
        recipes = detail["recipes"] = []
        lines = []
        for raw in (result or {}).get("recipes", [])[:24]:
            recipe = _interaction_entry(raw, ("recipe_id", "available", "reason", "duration_minutes"))
            recipe["output"] = _interaction_entry(raw["output"], ("item_id", "name", "quantity"))
            recipe["inputs"] = [_interaction_entry(item, ("item_id", "name", "quantity"))
                                for item in raw["inputs"]]
            recipes.append(recipe)
            status = "Available" if recipe["available"] else _RECIPE_BLOCKERS.get(recipe.get("reason"), "Unavailable")
            materials = ", ".join(f"{item['quantity']:g} {item['name']}" for item in recipe["inputs"])
            lines.append(f"{recipe['output']['name']} · {recipe['duration_minutes']} min · {status} · Uses {materials[:420]}.")
        summary = "\n".join(lines) or "No crafting recipes available to review."
    return summary


def _economy(summary, description, detail, result):
    if "obligations" in (result or {}):
        detail.update(_interaction_entry(result, ("balance", "debt", "credit", "tax_due", "insolvent", "currency_key")))
        detail["obligations"] = [
            _interaction_entry(row, ("action", "obligation_id", "amount", "available"))
            for row in result["obligations"][:24]
        ]
        currency = detail["currency_key"]
        summary = ""
        transfer = {
            "borrow": "Borrowed", "repay": "Repaid", "lend": "Lent", "collect": "Collected",
            "pay_tax": "Paid tax of",
        }.get(description)
        if transfer:
            summary += f"{transfer} {result['amount']:g} {currency}. "
        summary += (f"Balance {detail['balance']:g} {currency} · debt {detail['debt']:g} {currency} · "
                    f"credit {detail['credit']:g} {currency} · tax due {detail['tax_due']:g} {currency}.")
        if detail.get("insolvent"):
            summary += " Insolvent."
    elif description in ("buy", "sell") and "total" in detail:
        summary = f"{'Spent' if description=='buy' else 'Received'} {detail['total']:g} {detail['currency_key']}."
        if detail.get("party_shares"):
            shared = sum(row["amount"] for row in detail["party_shares"])
            summary += f" Paid {shared:g} {detail['currency_key']} to companions."
    elif description in {"browse", "inspect", "market"} and detail.get("markets"):
        market = detail["markets"][0]
        summary = f"{market['name']} · Current listings" if detail.get("quotes") else f"{market['name']} · No listings"
        summary += "".join("\n" + _market_quote_line(quote) for quote in detail.get("quotes", [])[:12])
    elif description == "quote" and "buy_price" in detail:
        summary = _market_quote_line(detail)
    elif description == "barter" and "cash_delta" in (result or {}):
        detail["cash_delta"] = delta = result["cash_delta"]
        for key in ("offered", "requested"):
            detail[key] = _interaction_entry(result[key], ("item_id", "qty", "unit_price", "total"))
        offered, received = detail["offered"], detail["requested"]
        summary = f"Exchanged {offered['qty']:g} {offered['item_id']} for {received['qty']:g} {received['item_id']}."
        if delta:
            summary += f" {'Paid' if delta > 0 else 'Received'} {abs(delta):g} {detail['currency_key']} difference."
    return summary


def _market_quote_line(quote):
    currency = quote["currency_key"]
    return (f"{quote['name']} · stock {quote['stock']:g} · "
            f"buy {quote['buy_price']:g} {currency} · sell {quote['sell_price']:g} {currency} per unit")


def _survival(summary, detail):
    if detail.get("treated"):
        summary = f"Treated {detail['treated'].replace('_', ' ')} · 1 supply used."
        if detail.get("hp_restored"):
            summary += f" Recovered {detail['hp_restored']} HP."
    elif "consumed_quantity" in detail:
        quantity = detail["consumed_quantity"]
        summary = f"Used {quantity:g} unit{'s' if quantity != 1 else ''} of supplies. {detail['remaining_quantity']:g} left."
    return summary


def present(proposal, step, record, project):
    result = step.get("result")
    status = record["status"]
    cap = proposal["capability"]
    if cap == "rules.generic" and proposal["parameters"].get("operation") == "rest":
        detail = _rest_receipt(result) if status == "completed" else {}
    elif cap == "rules.generic" and proposal["parameters"].get("operation") in ("resolve_activity", "list_effects"):
        from world_engine.player_powers import power_receipt
        detail = power_receipt(result, request=proposal["parameters"].get("payload")) if status == "completed" else {}
    elif cap in (DISCOVERY, KNOWLEDGE):
        detail = observation_receipt(cap, result) if status == "completed" else {}
    elif cap == "player.justice.interact" and status == "completed" and isinstance(result, dict):
        detail = project(result)
        decision = result.get("result") or {}
        if isinstance(decision.get("success"), bool):
            detail["success"] = decision["success"]
        case = decision.get("case") or {}
        if case.get("status"):
            detail["case_status"] = project(case["status"])
    elif cap == "visual.cue":
        # Never forward private director notes, continuity history, arbitrary
        # scene metadata, or a cached artifact as a newly generated image.
        detail = {}
        if status == "completed" and isinstance(result, dict):
            detail = {k: project(result[k]) for k in ("trigger_type", "should_generate", "location_id",
                      "title", "reason", "aspect_ratio") if k in result}
            context = result.get("visual_context") or {}
            if result.get("should_generate") and context.get("location_id"):
                detail["weather"] = project(context.get("weather"))
                gear = []
                for actor in context.get("authoritative_inventory_equipment", ()):
                    if actor["kind"] == "character" and actor["id"] == proposal["actor_id"]:
                        gear = [project(item["name"]) for item in actor["items"] if item.get("equipped")]
                        break
                detail["equipped"] = gear
                detail["illustration_brief"] = (
                    f"{detail.get('title', 'Current scene')}. Weather: {detail['weather']}. "
                    f"Player equipment: {', '.join(gear) or 'none recorded'}. "
                    "Only depict confirmed equipment. Show the story and choices first."
                )
    elif cap == "player.interact":
        detail = _interaction_receipt(proposal["parameters"].get("action"), result, project) if (
            status == "completed" and isinstance(result, dict)
        ) else {}
    else:
        detail = project(result) if isinstance(result, dict) else {}
    description = proposal["parameters"].get("action") or cap.split(".")[-1]
    outcome = detail.get("outcome") or detail.get("status") or status
    summary = f"{description.replace('_', ' ').capitalize()} — {str(outcome).replace('_', ' ')}."
    if status != "completed":
        summary = "Action incomplete. Review the current scene before choosing another action."
        if (step.get("error") or {}).get("code") == "WILDERNESS_STOCK_UNAVAILABLE":
            summary = "That amount is no longer available. Refresh the scene and check nearby resources."
        elif cap == "player.interact":
            summary = "Interaction failed. Refresh the scene and review the current options before trying again."
    elif cap == "player.possessions.interact":
        if description in ("dispatch", "shipment_status") and "qty" in result:
            summary = (f"Shipment · {result['qty']:g} {result['item_id']} · "
                       f"{result['status'].replace('_', ' ')}. Freight {result['shipping_cost']:g} "
                       f"{result['currency_key']}. Settlement time {result['settlement_world_time']}.")
        elif description in ("gift", "store", "retrieve", "reclaim", "restitute", "lend") and "qty" in detail:
            verb = {"gift": "Transferred ownership of", "store": "Stored", "retrieve": "Retrieved",
                    "reclaim": "Reclaimed", "restitute": "Returned", "lend": "Lent"}[description]
            summary = f"{verb} {detail['qty']:g} {detail['item_id']}."
        elif description in ("status", "options"):
            summary = (f"Property · {len(result.get('storages', []))} local stores · "
                       f"{len(result.get('shipping_offers', []))} freight offers · "
                       f"{len(result.get('held_portions', []))} outstanding transfers.")
    elif cap == 'player.organizations.interact':
        summary = _organizations(summary, description, detail)
        from standalone_organization_offers import organization_receipt
        summary = organization_receipt(summary, detail, result)
    elif cap == 'rules.generic':
        summary = _rules_generic(summary, detail, proposal)
    elif cap == DISCOVERY:
        summary = _discovery(summary, detail)
    elif cap == KNOWLEDGE:
        summary = _knowledge(summary, description, detail)
    elif cap == 'player.organization_warfare.interact':
        summary = _organization_warfare(summary, detail, result)
    elif cap == 'actor.move':
        summary = _actor_move(summary, detail)
    elif cap == 'player.companions.interact':
        summary = _companions(summary, description, outcome, detail)
    elif cap == 'player.social.interact':
        summary = _social(summary, detail)
    elif cap == 'institutions.interact':
        summary = _institutions(summary, description, detail, result)
    elif cap == 'combat.next':
        summary = _combat_next(summary, detail, result)
    elif cap == 'population.inspect':
        summary = _population_inspect(summary, detail, result)
    elif cap == 'player.advancement.interact':
        summary = _advancement(summary, description, detail, result)
    elif cap == 'rules.check':
        summary = _rules_check(summary, detail)
    elif cap == 'npc.dialogue.context':
        summary = _npc_dialogue_context(summary, detail)
    elif cap == 'player.farming.interact':
        summary = _farming(summary, detail, result)
    elif cap == 'player.business.interact':
        summary = _business(summary, description, detail, result)
    elif cap == 'player.organization_civic.interact':
        summary = _organization_civic(summary, description, outcome, detail, result)
    elif cap == 'player.wilderness.interact':
        summary = _wilderness(summary, description, detail)
    elif cap == 'player.interact':
        summary = _interact(summary, description, detail)
    elif cap == "player.justice.interact" and "case_status" in detail:
        outcome = {True: "succeeded", False: "failed"}.get(detail.get("success"), "recorded")
        summary = (f"{description.replace('_', ' ').capitalize()} {outcome}. "
                   f"Case status — {detail['case_status']}.")
    elif cap == "visual.cue":
        summary = ("Illustration brief ready. " + detail["illustration_brief"]
                   if "illustration_brief" in detail else "No new illustration requested for this scene.")
    elif cap == 'player.crafting.interact':
        summary = _crafting(summary, description, detail, result)
    elif cap == 'economy.interact':
        summary = _economy(summary, description, detail, result)
    elif cap == 'player.survival.interact':
        summary = _survival(summary, detail)
    elapsed = (step.get("action_time") or {}).get("applied_minutes", detail.get("duration_minutes", 0))
    if elapsed:
        summary += f" {elapsed} minute{'s' if elapsed != 1 else ''} elapsed."
    return summary, elapsed, detail
