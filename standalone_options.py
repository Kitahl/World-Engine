"""Translate actor-scoped provider offers into choices. Never execute them here."""

from world_engine.travel_offers import travel_options as travel_options


def local_options(engine, slot, caps, people, inventory):
    from world_engine.public_action_providers import PUBLIC_ACTION_REGISTRY

    cid = slot["campaign_id"]
    actor = slot["active_character"]
    aid = actor["id"]
    # An older window can retain a previously controlled character. Do not
    # even publish generic shortcuts until the current binding agrees.
    with engine._db() as db:
        current = db.execute("SELECT active_character_id FROM save_slots "
                             "WHERE campaign_id=? AND status='active'", (cid,)).fetchone()
        if current and current["active_character_id"] != aid:
            return [], None, [], {}
    options = []
    needs = {}
    production = []
    samples = {}

    def read(cap):
        if cap not in caps:
            return {}
        try:
            return PUBLIC_ACTION_REGISTRY.get(cap).context_projector(engine, cid, "character", aid)
        except (ValueError, PermissionError):
            return {}

    def add(label, cap, action, *, review=None, **parameters):
        options.append({"label": label, "capability": cap, "parameters": dict(parameters, action=action)})
        if review:
            options[-1]["review"] = review

    def extend(discovery):
        options.extend(o for o in discovery.get("actions", [])
                       if o["parameters"].get("action") not in ("buy","sell"))

    _observations(engine, cid, aid, people, read, options)
    if "rules.generic" in caps:
        from world_engine.player_powers import power_options
        options.extend(power_options(engine, cid, aid))

    fields = _fields(read, add, extend, production, needs, samples)
    stores = _business(read, add, extend, options, production)
    from standalone_civilization import civilization_options, local_project_progress
    options.extend(civilization_options(engine, cid, aid, actor["location"], caps, status_lines=production))
    if "player.organization_civic.interact" in caps:
        production.extend(local_project_progress(engine, cid, aid, actor["location"]))

    _party(engine, cid, aid, caps, people, add, options)
    _advancement(read, add)
    _social(read, options, production)
    _work(engine, cid, aid, actor, caps, read, add, options)
    _property(engine, cid, aid, read, options, production, add)
    _outdoors(engine, cid, aid, actor, caps, read, add, options, production, samples)
    _justice(read, add)
    _craft(read, add)
    if {"player.housing.interact","player.construction.interact"}.intersection(caps):
        from standalone_building import building_options
        options.extend(o for o in building_options(engine, cid, aid, actor["location"]) if o["capability"] in caps)
    _trade(engine, cid, aid, actor, caps, inventory, fields, stores, needs, options, samples, add)
    # Keep the concise scene first. The filtered menu also offers explicit
    # read-only commands even when no activity is underway.
    for name, subject in (
        ("advancement", "progression"), ("business", "businesses"),
        ("companions", "companions"), ("construction", "construction"),
        ("discovery", "local observations"), ("housing", "housing"),
        ("justice", "legal cases"), ("knowledge", "information"),
        ("possessions", "property"), ("social", "relationships"), ("wilderness", "wildlife"),
    ):
        cap = f"player.{name}.interact"
        if cap in caps:
            add(f"Browse {subject}", cap, "options")
    for name, subject in (
        ("advancement", "advancement"), ("business", "business"), ("companions", "party"),
        ("farming", "field"), ("justice", "legal"), ("possessions", "property"),
        ("survival", "health and survival"),
    ):
        cap = f"player.{name}.interact"
        if cap in caps:
            add(f"Check {subject} status", cap, "status")
    return options, fields.get("weather"), production, samples


def _observations(engine, cid, aid, people, read, options):
    from world_engine.player_knowledge import PlayerKnowledgeKernel, TELL_DURATION_MINUTES
    from standalone_discovery import DISCOVERY, KNOWLEDGE, observation_choices
    choices = observation_choices(read(DISCOVERY), read(KNOWLEDGE), people, expanded=True)
    if not choices:
        return
    knowledge = PlayerKnowledgeKernel(engine)
    # One read connection for the whole menu. Claims expire, and the right to
    # correct a statement is specific to the original speaker and listener.
    with engine._db() as db:
        for choice in choices:
            if choice["capability"] == KNOWLEDGE and choice["parameters"]["action"] != "journal":
                try:
                    knowledge.validate_references_db(db, cid, aid, choice["parameters"])
                except (KeyError, ValueError, PermissionError):
                    continue
                choice["duration_minutes"] = TELL_DURATION_MINUTES
            options.append(choice)


def _fields(read, add, extend, production, needs, samples):
    farm = "player.farming.interact"
    fields = read(farm)
    if fields.get("weather"):
        samples["weather"] = ("Weather", fields["weather"]["condition"])
    for field in fields.get("extractors", []):
        crop = field.get("crop") or {}
        profile = crop.get("profile") or {}
        if crop.get("owned_cycle"):
            line = (f"{field['item_id']} · {crop['phase']} · water "
                    f"{crop['watered_qty']:g}/{crop['water_required']:g}")
            if crop.get("planting_blocker") == "CROP_PLANTING_OUT_OF_SEASON":
                line += " · planting closed this season"
            elif crop.get("planting_blocker"):
                line += " · planting unavailable"
            elif crop["ready_to_harvest"]:
                line += " · ready to harvest"
            elif crop.get("matures_world_time"):
                line += f" · maturity {crop['matures_world_time']}"
            if crop.get("hazards"):
                line += " · " + ", ".join(crop["hazards"]) + f" · lost {crop['lost_qty']:g} in field"
            production.append(line)
        for resource in ("seed", "water"):
            if resource + "_item_id" in profile:
                needs[profile[resource + "_item_id"]] = profile[resource + "_qty"]
        for action in field["available_actions"]:
            review = None
            if action in ("plant", "irrigate"):
                resource = "seed" if action == "plant" else "water"
                quantity = profile.get(resource + "_qty")
                if type(quantity) in (float, int) and quantity > 0:
                    unit = "unit" if quantity == 1 else "units"
                    review = dict(cost=f"{resource.capitalize()} from inventory · {quantity:g} {unit}")
            add(f"Farm · {action.replace('_', ' ')} · {field['item_id']}", farm, action,
                extractor_id=field["id"], review=review)
    for sale in fields.get("sales_discovery", {}).get("items", []):
        extend(sale)

    return fields


def _business(read, add, extend, options, production):
    business = "player.business.interact"
    stores = read(business)
    from standalone_production import commission_display
    order_choices, order_lines = commission_display(stores)
    options.extend(order_choices)
    production.extend(order_lines)
    for agreement in stores.get("supply_agreements", []):
        extend(agreement)
        shipment = agreement.get("latest_shipment") or {}
        production.append(f"{agreement['source_name']} → {agreement['destination_name']} · "
                          f"{agreement['item_name']} · stock {agreement['stock']:g} · "
                          f"reorder {agreement['reorder_qty']:g} at {agreement['reorder_point']:g} · "
                          f"{'enabled' if agreement['enabled'] else 'paused'} · "
                          f"{shipment.get('status', 'no shipments')}")
    for service in stores.get("services", []):
        extend(service)
        production.append(f"{service['name']} · {'open' if service['open'] else 'closed'} · "
                          f"{service['available_beds']}/{service['capacity']} beds available · "
                          f"{service['rental_count']} rentals · {service['rental_revenue']:g} {service['currency_key']} revenue")
    for market in stores.get("markets", []):
        extend(market)
        if "buy_markup" in market and "sell_discount" in market:
            production.append(f"{market.get('name') or market.get('market_id')} · buy markup "
                              f"{market['buy_markup']:g} · sell discount {market['sell_discount']:g}")
    for offer in stores.get("acquisition_offers", []):
        for action in offer["actions"]:
            if action == "purchase" and not offer["affordable"]:
                continue
            add(f"Business · {action} · {offer['seller']['name']} · {offer['price']:g} {offer['currency_key']}",
                business, action, producer_id=offer["producer_id"], offer_id=offer["offer_id"])
    for producer in stores.get("producers", []):
        costs = producer.get("operating_lifecycle") or {}
        payroll = costs.get("payroll") or {}
        staffing = producer.get("staffing") or {}
        extend(staffing)
        for vacancy in staffing.get("vacancies", []):
            production.append(f"{producer['producer_id']} · {vacancy['status']} · "
                              f"{vacancy['wage_amount']:g} {vacancy['currency_key']} per "
                              f"{vacancy['shift_minutes']} min · workers {vacancy['active_workers']} · "
                              f"paid {vacancy['paid_amount']:g} {vacancy['currency_key']}")
        line = f"{producer['producer_id']} · " + ("active" if producer.get("active") else "paused")
        rate = ""
        if costs.get("cadence_hours"):
            rate = f" · overhead {costs['overhead_per_period']:g} {costs['currency_key']} every {costs['cadence_hours']} h"
            line += rate + " · " + costs["status"].replace("_", " ")
            if costs.get("pending_periods"):
                line += f" · periods due {costs['pending_periods']}" + ("+" if costs["pending_periods_truncated"] else "")
            if costs.get("enabled") and not costs.get("next_period_affordable"):
                line += " · next overhead unfunded"
        if payroll.get("linked_jobs"):
            line += f" · workers {payroll['active_workers']} · unfunded workers {payroll['insufficient_funds']}"
        production.append(line)
        for action in producer["actions"]:
            title = {"enable_lifecycle": "enable running costs", "disable_lifecycle": "disable running costs",
                     "recover": "settle overdue costs"}.get(action, action.replace("_", " "))
            terms = rate if action in ("enable_lifecycle", "recover") else ""
            review = None
            if action == "operate":
                inputs = producer.get("recipe", {}).get("inputs", [])
                if inputs:
                    items = [f"{i['quantity']:g} {i['name']}" for i in inputs]
                    cost = "Per batch · " + ", ".join(items)
                    if len(cost) > 420:
                        cost = f"Per batch · {len(items)} inputs. Check the complete recipe before operating."
                    review = dict(cost=cost + (rate if costs.get("enabled") else ""),
                                  risk="The number of batches depends on work credit and available stock.")
            add(f"Business · {title}{terms} · {producer['producer_id']}", business,
                action, producer_id=producer["producer_id"], review=review)
        for key in ("supply_discovery", "sales_discovery"):
            extend(producer.get(key, {}))

    return stores


def _party(engine, cid, aid, caps, people, add, options):
    from world_engine.player_companions import PlayerCompanionKernel
    party = "player.companions.interact"
    if party in caps:
        from standalone_party import party_options
        options.extend(party_options(engine, cid, aid, people))
        try:
            offers = PlayerCompanionKernel(engine).options_for_actor(cid, aid)
        except (ValueError, PermissionError):
            offers = {}
        for offer in offers.get("offers", []):
            if offer["available"]:
                add(f"Recruit {offer['name']} · {offer['fee']:g} {offer['currency_key']}",
                    party, "recruit", npc_id=offer["npc_id"])


def _advancement(read, add):
    advancement = "player.advancement.interact"
    earned = read(advancement)
    if earned.get("available") and earned.get("advancement"):
        next_level = earned["advancement"]["level"]
        add(f"Apply earned advancement · level {next_level}", advancement, "advance")


def _social(read, options, production):
    social = read("player.social.interact")
    options.extend(social.get("social_actions", []))
    for member in social.get("household", []):
        production.append(f"Family · {member['name']} · {member['role']}")


def _work(engine, cid, aid, actor, caps, read, add, options):
    work = "institutions.interact"
    local = read(work)
    for job in local.get("work_offers", []):
        pay = job["payment"]
        label = f"{job['title']} · {job['shift_minutes']} min · {pay['amount']:g} {pay['currency_key']}"
        if "term_id" in job:
            contract = job["contract"]
            if contract["mode"] == "piecework":
                label += (f" · make {contract['pieces']} {contract['output_item_id']}"
                          f" at {contract['piece_rate']:g} each")
            if contract["mode"] == "apprenticeship":
                label += (f" · apprentice with {contract['mentor_name']}"
                          f" · {contract['required_shifts']} shifts for {contract['rule_object_id']}")
            add(f"Accept and work · {label}", work, "accept_work_terms", job_id=job["job_id"], term_id=job["term_id"])
        else:
            add(f"Work · {label}", work, "work_shift", job_id=job["job_id"])
    # Use the same actor-scoped offers for the local list and full session.
    from standalone_trade_offers import mission_choices, teaching_choices
    options.extend(mission_choices(local))
    if work in caps:
        with engine._db() as db:
            options.extend(teaching_choices(engine, db, cid, aid, local.get("teaching_offerings")))
            for shift in db.execute(
                """SELECT s.id,s.status,j.title FROM player_job_shifts s
                   JOIN npc_jobs j ON j.campaign_id=s.campaign_id AND j.id=s.job_id
                   WHERE s.campaign_id=? AND s.character_id=?
                     AND (s.status='payment_due' OR (s.status='interrupted' AND j.location_id=?))
                   ORDER BY s.started_world_time DESC,s.id LIMIT 50""", (cid, aid, actor["location"])):
                title = "Collect pay" if shift["status"]=="payment_due" else "Resume shift"
                add(f"{title} · {shift['title']}", work, "resume_work_shift", shift_id=shift["id"])
                if shift["status"] == "interrupted":
                    add(f"Cancel shift · {shift['title']}", work, "cancel_work_shift", shift_id=shift["id"])


def _property(engine, cid, aid, read, options, production, add):
    from world_engine.player_possessions import PlayerPossessionKernel
    from world_engine.property_lifecycle import project_db
    possessions = read("player.possessions.interact")
    if not possessions:
        return
    cap = "player.possessions.interact"
    kernel = PlayerPossessionKernel(engine)
    with engine._db() as db:
        actor = kernel._actor_db(db, cid, aid)
        expanded = project_db(engine, db, cid, actor, possessions.get("storages", []), expanded=True)
        options.extend(expanded["property_actions"])
        parcel = 0
        for row in db.execute(
            """SELECT id FROM economy_shipments WHERE campaign_id=?
               AND json_extract(CASE WHEN json_valid(state_json) THEN state_json END,'$.actor_id')=?
               ORDER BY eta_world_time DESC,id""", (cid, aid)):
            try:
                status = kernel._shipping_status_db(db, cid, aid, row["id"])
            except (ValueError, KeyError, PermissionError):
                continue
            parcel += 1
            add(f"Track shipment {status['qty']:g} · {status['status']} · {status['eta_world_time']}"
                f" · parcel {parcel}", cap, "shipment_status", shipment_id=row["id"])
        for offer in possessions.get("shipping_offers", []):
            for item in offer["items"]:
                qty = min(1.0, item["max_qty"])
                params = dict(action="dispatch", service_id=offer["service_id"], item_id=item["item_id"], qty=qty)
                try:
                    kernel.validate_references_db(db, cid, aid, params)
                except (ValueError, KeyError, PermissionError):
                    continue
                fee = f"{qty * offer['cost_per_qty']:g} {offer['currency_key']}"
                options.append(dict(
                    label=f"Ship {qty:g} {item['name']} to {offer['destination']['label']} · {offer['name']} · {fee}",
                    capability=cap, parameters=params, review=dict(
                        cost=f"Estimated freight charge {fee}.", time=f"1 minute to dispatch, {offer['travel_hours']:g} hours in transit.",
                        risk=f"Route risk {offer['risk']:g}. Capacity and funds are checked on dispatch.",
                        next_step="Track the shipment until settlement.")))
    for item in possessions.get("equipment_condition", []):
        production.append(f"{item['item_id']} · {item['state']} · {item['durability_remaining']} durability")


def _outdoors(engine, cid, aid, actor, caps, read, add, options, production, samples):
    outdoors = "player.wilderness.interact"
    if outdoors in caps:
        from world_engine.navigation import lost_db
        with engine._db() as db:
            lost = lost_db(db, cid, aid, actor["location"])
        if lost:
            options.insert(0, dict(label="Scout to regain your bearings", capability=outdoors,
                                   parameters={"action": "observe"}))
        else:
            add("Scout routes and look for wild resources", outdoors, "observe")
        add("Watch for wildlife and plants", outdoors, "observe_wildlife")
        wild = read(outdoors)
        options.extend(wild.get("wildlife_actions", []))
        for animal in wild.get("domestic_animals", []):
            production.append(f"{animal['name']} · {'fed' if animal['fed'] else 'needs feed'} · "
                              f"{'pastured' if animal['pasture_id'] else 'unhoused'} · "
                              f"training {animal['training']} · products {animal['product_qty']}"
                              + (" · pregnant" if animal['pregnant'] else ""))
        with engine._db() as db:
            for target in wild.get("targets", []):
                row = db.execute(
                    """SELECT id FROM player_wilderness_discoveries
                       WHERE campaign_id=? AND actor_id=? AND location_id=?
                         AND target_kind='resource_node' AND target_id=?""",
                    (cid, aid, actor["location"], target["target_id"])).fetchone()
                if row is None:
                    continue
                samples["wild/" + target["target_id"]] = (target["name"] + " available", target["available_qty"])
                for method in target["methods"]:
                    qty = min(1.0, target["available_qty"])
                    if qty <= 0:
                        continue
                    if method in {"hunt", "fish", "trap", "forage"}:
                        add(f"{method.capitalize()} {target['name']} · {qty:g} · {wild['forage_duration_minutes']} min",
                            outdoors, method, discovery_id=row["id"], qty=qty)
                        if method != "forage":
                            continue
                    add(f"{method.capitalize()} · {qty:g} {target['name']} · {wild['forage_duration_minutes']} min",
                        outdoors, "harvest", discovery_id=row["id"], method=method, qty=qty)


def _justice(read, add):
    justice = "player.justice.interact"
    for index, case in enumerate(read(justice).get("cases", []), 1):
        for action in case["operations"]:
            review = None
            if action == "comply":
                # Read the court's public disposition. Never put sentence terms
                # in the submitted parameters or reveal an exile location ID.
                d = case.get("disposition") or {}
                kind = d.get("kind")
                if kind == "restitution":
                    review = dict(cost=f"Pay {d['amount']:g} {d['currency_key']} in restitution",
                                  prerequisites="A pending judgment and sufficient funds")
                elif kind in ("detention", "imprisonment"):
                    unit = "hours" if kind == "detention" else "days"
                    label = unit[:-1] if d[unit] == 1 else unit
                    review = dict(cost=f"{kind.capitalize()} for {d[unit]:g} {label}",
                                  risk="Custody restricts your actions until release.")
                elif kind == "exile":
                    review = dict(cost="Exile to the court's chosen destination",
                                  risk="You will have to leave this location.")
            add(f"Justice · {action.replace('_',' ')} · {case['offense']} ({case['status']}, case {index})",
                justice, action, case_id=case["id"], review=review)


def _craft(read, add):
    craft = "player.crafting.interact"
    for recipe in read(craft).get("recipes", []):
        if recipe["available"]:
            grades = recipe.get("grades")
            risk = (f" · {grades['fail_percent']}% scrap, {grades['fine_percent']}% fine" if grades else "")
            add(f"Craft {recipe['output']['name']} · {recipe['duration_minutes']} min{risk}", craft, "craft",
                recipe_id=recipe["recipe_id"])


def _trade(engine, cid, aid, actor, caps, inventory, fields, stores, needs, options, samples, add):
    from world_engine.economy import EconomyKernel
    trade = "economy.interact"
    owned = {item["item_id"]: item["qty"] for item in inventory}
    if trade in caps and actor.get("location"):
        from world_engine.personal_finance import account_db
        with engine._db() as db:
            statement = account_db(engine, db, cid, aid)
        if statement:
            status = " · insolvent" if statement["insolvent"] else ""
            add(f"Finances{status} · debt {statement['debt']} gp · tax {statement['tax_due']} gp · "
                f"owed to you {statement['credit']} gp · cash {statement['balance']:g} gp", trade, "finances")
            for entry in statement["obligations"]:
                if entry["available"]:
                    label = entry["action"].replace("_", " ").capitalize()
                    add(f"{label} {entry['amount']} gp · town treasury", trade, entry["action"],
                        obligation_id=entry["obligation_id"])
        from standalone_production import production_options
        inputs = production_options(engine, cid, aid, actor["location"], inventory, farm=fields, business=stores)
        options.extend(inputs)
        priced = {(o["parameters"]["action"],o["parameters"]["market_id"],o["parameters"]["item_id"]) for o in inputs}
        economy = EconomyKernel(engine)
        with engine._db() as db:
            for market_name, quote in economy.iter_local_quotes_db(db, cid, actor["location"]):
                _trade_offer(quote, market_name, samples, needs, owned, priced, add, trade)


def _trade_offer(quote, market_name, samples, needs, owned, priced, add, trade):
    item = quote["item_id"]
    samples["market/" + repr((quote["market_id"], item))] = (quote["name"] + " in stock", quote["stock"])
    for side, qty in (("buy", min(needs.get(item, 1.0), quote["stock"])), ("sell", min(1.0, owned.get(item, 0)))):
        if qty > 0 and (side, quote["market_id"], item) not in priced:
            cost = qty * quote[side + "_price"]
            add(f"{side.title()} {qty:g} {quote['name']} · {cost:g} {quote['currency_key']} · {market_name}",
                trade, side, item_id=item, market_id=quote["market_id"], qty=qty)


def personal_status(engine, db, cid, aid, *, holdings=None):
    """Read only the controlled character's canonical purse, goods and needs."""
    from world_engine.player_survival import PlayerSurvivalKernel
    survival = PlayerSurvivalKernel(engine)
    needs = survival.project_actor_db(db, cid, aid) or {"enabled": False}
    wallet = {row["currency_key"]: row["amount"] for row in db.execute(
        """SELECT currency_key,amount FROM owner_balances WHERE campaign_id=?
           AND owner_kind='character' AND owner_id=? ORDER BY currency_key LIMIT 16""", (cid, aid))}
    from world_engine.public_visibility import public_visibility_sql
    inventory = [dict(row) for row in db.execute(
        f"""SELECT i.item_id,d.name,i.qty FROM inventories i JOIN item_defs d
           ON d.campaign_id=i.campaign_id AND d.id=i.item_id
           WHERE i.campaign_id=? AND i.owner_kind='character' AND i.owner_id=? AND i.qty>0
           AND {public_visibility_sql('d.metadata_json')} AND {public_visibility_sql('i.metadata_json')}
           ORDER BY d.name,i.item_id""", (cid, aid))]
    if holdings is not None:
        holdings.extend(inventory)
    choices = []
    if needs.get("enabled"):
        for item in inventory:
            try:
                effects = survival._item_survival_metadata_db(db, cid, item["item_id"])
            except (TypeError, ValueError):
                continue
            if effects.get("treatment") in needs.get("ailments", ()) and item["qty"] >= 1:
                choices.insert(0, {"label": f"Treat {effects['treatment'].replace('_', ' ')} · use 1 {item['name']}",
                                   "capability":"player.survival.interact",
                                   "parameters":{"action":"consume","item_id":item["item_id"],"quantity":1}})
            if effects.get("nutrition", 0) > 0 or effects.get("hydration", 0) > 0:
                qty = min(1.0, item["qty"])
                choices.append({"label": f"Consume {qty:g} {item['name']}", "capability":"player.survival.interact",
                                "parameters":{"action":"consume","item_id":item["item_id"],"quantity":qty}})
    return dict(needs=needs, balances=wallet, inventory=inventory[:64], inventory_truncated=len(inventory)>64), choices
