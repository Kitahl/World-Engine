"""Use public trade and institution projections to describe desktop choices."""

from collections import defaultdict

from world_engine.economy import EconomyKernel
from world_engine.equipment import EquipmentKernel
from world_engine.personal_finance import account_db
from world_engine.player_jobs import PlayerJobKernel
from world_engine.public_action_providers import PUBLIC_ACTION_REGISTRY

INSTITUTIONS = "institutions.interact"
ECONOMY = "economy.interact"
CRAFTING = "player.crafting.interact"
BUSINESS = "player.business.interact"


def _choice(capability, action, label, *, review=None, **parameters):
    choice = {
        "capability": capability,
        "label": label,
        "parameters": dict(action=action, **parameters),
    }
    if review:
        choice["review"] = review
    return choice


def _public_words(value, limit=180):
    return " ".join(value.split())[:limit]


def mission_choices(local):
    if local.get("missions") or local.get("active_missions"):
        yield _choice(
            INSTITUTIONS, "mission_offers", "Browse mission offers and active missions"
        )
    for mission in local.get("missions", []):
        title = _public_words(mission["title"])
        # One gift objective can contain two full 200-character names.
        limit = len("Give 1  to .") + 2 * 200
        objective = " · ".join(
            _public_words(text, limit) for text in mission["objectives"] if text.strip()
        )[:limit]
        reward = f"{mission['amount']:g} {mission['currency_key']}"
        if xp := (mission.get("offered_reward") or {}).get("xp"):
            reward += f" and {xp} XP"
        label = (
            f"{title} · {objective} · reward {reward}"
            if objective
            else f"{title} · reward {reward}"
        )
        terms = mission.get("negotiation_terms", [])
        selected = next(
            (
                term
                for term in terms
                if term["term_id"] == mission.get("selected_term_id")
            ),
            None,
        )
        if selected:
            label += f" · {selected['label']}"
        mission_id = mission["proposal_id"]
        yield _choice(
            INSTITUTIONS,
            "accept_mission",
            f"Accept mission · {label}",
            mission_id=mission_id,
            review={
                "prerequisites": "A current mission offer here",
                "cost": f"Offered on completion · {reward}",
                "risk": "The reward depends on completing the mission.",
                "next_step": "Review the objectives and deadline terms. After acceptance, check mission status.",
            },
        )
        yield _choice(
            INSTITUTIONS,
            "refuse_mission",
            f"Refuse mission · {title}",
            mission_id=mission_id,
            review={
                "risk": "This offer will disappear for your character.",
                "next_step": "Review the mission before refusing it.",
            },
        )
        for term in terms:
            yield _choice(
                INSTITUTIONS,
                "negotiate_mission",
                f"Negotiate mission · {title} · {term['label']} · {term['extend_minutes']} min extension",
                mission_id=mission_id,
                term_id=term["term_id"],
                review={
                    "prerequisites": "A current mission offer with this deadline term",
                    "next_step": "Check the selected term, then accept the mission separately.",
                },
            )
    for mission in local.get("active_missions", []):
        title = _public_words(mission["title"])
        mission_id = mission["proposal_id"]
        yield _choice(
            INSTITUTIONS,
            "mission_status",
            f"Mission status · {title}",
            mission_id=mission_id,
        )
        if mission["quest_status"] == "active":
            # Both public commands end the same contract. Keep the legacy
            # spelling discoverable for filtered requests and existing saves.
            yield _choice(
                INSTITUTIONS, "cancel_mission", f"Cancel mission · {title}",
                mission_id=mission_id, review={
                    "risk": "Same effect as abandoning the mission. You lose the reward.",
                    "next_step": "Check the mission status before cancelling.",
                },
            )
            yield _choice(
                INSTITUTIONS,
                "abandon_mission",
                f"Abandon mission · {title}",
                mission_id=mission_id,
                review={
                    "risk": "Abandoning the mission ends your claim to its reward.",
                    "next_step": "Check mission status before abandoning it.",
                },
            )


def teaching_choices(engine, db, cid, aid, courses):
    """Publish the catalog and waivers independently of paid enrollment."""
    from world_engine.politics import PoliticsKernel

    if not courses:
        return
    yield _choice(INSTITUTIONS, "training_offerings", "Browse local training")
    politics = PoliticsKernel(engine)
    balances = {}
    for course in courses:
        name = db.execute(
            "SELECT name FROM rule_objects WHERE campaign_id=? AND id=?",
            (cid, course["rule_object_id"]),
        ).fetchone()
        subject = _public_words(name["name"] if name else course["rule_object_id"])
        title = f"Study {subject} · {course['required_minutes']} min"
        schedule = (
            f"0 min to enroll · {course['required_minutes']} min of study "
            f"in {course['session_minutes']} min sessions"
        )
        review = {
            "time": schedule,
            "prerequisites": "An available local teacher and an eligible student",
            "risk": "Sessions can be delayed if the teacher or student becomes unavailable.",
            "next_step": "Check lesson status after enrollment for the next session.",
        }
        # Match PoliticsKernel.reserve_db, including its escrow tolerance.
        # The enrollment write still rechecks funds in its own transaction.
        currency = course["currency_key"]
        if course["price"] > 0 and currency not in balances:
            balances[currency] = politics.available_resource_db(db, cid, "currency", currency, "character", aid)
        if course["price"] > 0 and balances[currency] + 1e-9 >= course["price"]:
            fee = f"{course['price']:g} {currency}"
            yield _choice(
                INSTITUTIONS,
                "start_teaching",
                f"{title} · {fee}",
                offering_id=course["id"],
                payment_mode="paid",
                review=dict(review, cost=f"{fee} reserved on enrollment"),
            )
        if course["waiver_available"]:
            yield _choice(
                INSTITUTIONS,
                "start_teaching",
                f"{title} · request fee waiver",
                offering_id=course["id"],
                payment_mode="waived",
                review=dict(review, cost="No fee with this offered waiver"),
            )


def _institution_choices(engine, db, cid, aid, local):
    if local.get("work_offers"):
        yield _choice(INSTITUTIONS, "work_offers", "Browse local work offers")
    enrollments = db.execute(
        """SELECT e.id,e.offering_rule_object_id,e.status,e.completed_minutes,e.required_minutes,r.name
           FROM institution_teaching_enrollments e LEFT JOIN rule_objects r
             ON r.campaign_id=e.campaign_id AND r.id=e.offering_rule_object_id
           WHERE e.campaign_id=? AND e.student_kind='character' AND e.student_id=?
           ORDER BY (e.status IN ('active','retrying')) DESC,e.updated_world_time DESC,e.id LIMIT 20""",
        (cid, aid),
    )
    for row in enrollments:
        subject = _public_words(row["name"] or row["offering_rule_object_id"])
        progress = f"{row['completed_minutes']}/{row['required_minutes']} min studied"
        yield _choice(
            INSTITUTIONS,
            "get_teaching",
            f"Lesson status · {subject} · {progress} · {row['status']}",
            enrollment_id=row["id"],
        )
        if row["status"] in {"active", "retrying"}:
            yield _choice(
                INSTITUTIONS,
                "cancel_teaching",
                f"Cancel lesson · {subject} · {progress}",
                enrollment_id=row["id"],
                review={
                    "prerequisites": "Your active lesson",
                    "risk": "Cancelling stops further lessons for this enrollment.",
                    "next_step": "Check the cancelled status and your balance.",
                },
            )

    jobs = PlayerJobKernel(engine)
    shifts = db.execute(
        """SELECT id FROM player_job_shifts WHERE campaign_id=? AND character_id=?
           ORDER BY (status IN ('active','interrupted','payment_due')) DESC,started_world_time DESC,id LIMIT 20""",
        (cid, aid),
    )
    for row in shifts:
        shift = jobs.get_shift_db(db, cid, row["id"], aid)
        label = f"Shift status · {_public_words(shift['title'])} · {shift['status'].replace('_', ' ')}"
        yield _choice(INSTITUTIONS, "get_work_shift", label, shift_id=shift["shift_id"])


def _craft_choices(recipes):
    if recipes:
        yield _choice(
            CRAFTING, "options", "Review crafting recipes and required materials"
        )
    for recipe in recipes:
        if not recipe["available"]:
            continue
        output = recipe["output"]
        ingredients = ", ".join(
            f"{item['quantity']:g} {_public_words(item['name'])}"
            for item in recipe["inputs"]
        )
        grades = recipe.get("grades")
        risk = (
            f"{grades['fail_percent']}% scrap, {grades['fine_percent']}% fine"
            if grades
            else "Uses the listed materials."
        )
        label = (
            f"Craft {_public_words(output['name'])} · {recipe['duration_minutes']} min"
        )
        if grades:
            label += f" · {risk}"
        yield _choice(
            CRAFTING,
            "craft",
            label,
            recipe_id=recipe["recipe_id"],
            review={
                "cost": ingredients[:480],
                "risk": risk,
                "next_step": f"Check the batch result. The recipe yields {output['quantity']:g} {_public_words(output['name'])}.",
            },
        )


def _finance_choices(account):
    if not account:
        return
    for entry in account["obligations"]:
        if not entry["available"]:
            continue
        action = entry["action"]
        amount = f"{entry['amount']:g} {account['currency_key']}"
        receives = action in {"borrow", "collect"}
        yield _choice(
            ECONOMY,
            action,
            f"{action.replace('_', ' ').title()} {amount} · town treasury",
            obligation_id=entry["obligation_id"],
            review={
                "prerequisites": "A current offer at your town treasury",
                "cost": ("Receive " if receives else "Pay ") + amount,
                "risk": "Balances and obligations can change.",
                "next_step": "Check the account and balance after the transfer.",
            },
        )


def _barter_choices(engine, db, cid, aid, market, quotes, owned):
    # Only player stock and public prices determine which sample terms to show.
    # In particular, a quote never exposes whether a merchant can make change.
    economy = EconomyKernel(engine)
    record = economy._market_db(db, cid, market["id"])
    if (record["owner_kind"], record["owner_id"]) == ("character", aid):
        return
    currency = market["currency_key"]
    balance = economy._balance_db(db, cid, "character", aid, currency)
    offered = [quote for quote in quotes if owned.get(quote["item_id"], 0) > 0]
    for wanted in quotes:
        qty = min(1.0, wanted["stock"])
        if qty <= 0:
            continue
        published = 0
        for offer in offered:
            if offer["item_id"] == wanted["item_id"]:
                continue
            offer_qty = min(1.0, owned[offer["item_id"]])
            delta = qty * wanted["buy_price"] - offer_qty * offer["sell_price"]
            if delta > balance + 1e-9:
                continue
            difference = (
                f"{'Pay' if delta > 0 else 'Receive'} {abs(delta):g} {currency}"
                if delta
                else "No cash difference"
            )
            label = (
                f"Barter · give {offer_qty:g} {_public_words(offer['name'])} "
                f"for {qty:g} {_public_words(wanted['name'])} · {_public_words(market['name'])} · {difference}"
            )
            yield _choice(
                ECONOMY,
                "barter",
                label,
                item_id=wanted["item_id"],
                qty=qty,
                offer_item_id=offer["item_id"],
                offer_qty=offer_qty,
                market_id=market["id"],
                review={
                    "prerequisites": "Transferable goods, market stock, and funds for any cash difference",
                    "cost": difference,
                    "risk": "The price or stock may change. The market must cover any change it owes.",
                    "next_step": "Review both quantities and the cash difference.",
                },
            )
            published += 1
            if published == 4:
                break


def _market_choices(engine, db, cid, aid, location):
    economy = EconomyKernel(engine)
    markets = list(economy.public_market_rows_db(db, cid, location_id=location))
    for market in markets:
        name = _public_words(market["name"])
        for action, label in (
            ("browse", f"Browse {name}"),
            ("inspect", f"Inspect {name}"),
            ("market", f"Market listings · {name}"),
        ):
            yield _choice(ECONOMY, action, label, market_id=market["id"])
    equipment = EquipmentKernel(engine)
    owned = {}
    for row in db.execute(
        "SELECT item_id FROM inventories WHERE campaign_id=? AND owner_kind='character' AND owner_id=? AND qty>0",
        (cid, aid),
    ):
        item = row["item_id"]
        try:
            owned[item] = equipment.physical_item_balance_db(
                db, cid, "character", aid, item
            )["available"]
        except ValueError:
            continue
    by_market = defaultdict(list)
    for market_name, quote in economy.iter_local_quotes_db(db, cid, location):
        by_market[quote["market_id"]].append(quote)
        currency = quote["currency_key"]
        label = f"Quote {_public_words(quote['name'])} · {_public_words(market_name)}"
        yield _choice(
            ECONOMY,
            "quote",
            label,
            item_id=quote["item_id"],
            market_id=quote["market_id"],
            review={
                "cost": f"Buy {quote['buy_price']:g} {currency} or sell for {quote['sell_price']:g} {currency} per unit",
                "time": "0 min",
                "risk": "Stock or price can change.",
                "next_step": f"Current stock {quote['stock']:g}. Check the quote before trading.",
            },
        )
    if owned:
        for market in markets:
            yield from _barter_choices(
                engine, db, cid, aid, market, by_market[market["id"]], owned
            )


def trade_offers(engine, cid, aid, state_options, caps):
    """Return menu additions and richer versions of existing choices."""
    additions = []
    with engine._db() as db:
        if INSTITUTIONS in caps:
            local = PUBLIC_ACTION_REGISTRY.get(INSTITUTIONS).context_projector(
                engine, cid, "character", aid
            )
            additions.extend(_institution_choices(engine, db, cid, aid, local))
        if CRAFTING in caps:
            craft = PUBLIC_ACTION_REGISTRY.get(CRAFTING).context_projector(
                engine, cid, "character", aid
            )
            additions.extend(_craft_choices(craft["recipes"]))
        if ECONOMY in caps:
            actor = engine.get_character(cid, aid)
            if actor["location"]:
                additions.extend(_finance_choices(account_db(engine, db, cid, aid)))
                additions.extend(
                    _market_choices(engine, db, cid, aid, actor["location"])
                )
    if BUSINESS in caps and any(
        choice["capability"] == BUSINESS
        and choice["parameters"].get("action") != "options"
        for choice in state_options
    ):
        additions.append(
            _choice(BUSINESS, "options", "Review local business and workshop offers")
        )
    return additions
