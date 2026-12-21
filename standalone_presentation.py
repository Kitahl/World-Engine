"""Read-only descriptions of published choices and receipts. Never build an intent here."""

from math import ceil, isfinite
import re

from standalone_civic_terms import supplement as civic_terms
from standalone_encounter_terms import supplement as encounter_terms
from standalone_life_terms import supplement as life_terms


# Display copy only. The provider and its published offer decide availability,
# targets, quantities and timing. Never use this text to construct an intent.
_GUIDANCE = {
    "agency.affordance.execute": ("A currently offered local action", "Conditions may change.",
                                  "Check the offer, then look for its effect in the scene."),
    "combat.end": ("An active encounter and a permitted way to leave", "Withdrawing can leave a fight unresolved.",
                   "Check your health and position after leaving."),
    "economy.interact": ("Access to the account or market", "Prices and balances can change.",
                         "Check the amount and compare your balance after the turn."),
    "environment.interact": ("A reachable local feature", "Conditions may change while you act.",
                             "Check the local conditions again after the turn."),
    "equipment.interact": ("An available item and compatible equipment slots for wear",
                           "Use can consume charges or durability.", "Check your loadout and item condition."),
    "institutions.interact": ("An available offer or current agreement", "Terms or deadlines can change.",
                              "Check the agreed terms, then track progress and payment."),
    "player.advancement.interact": ("Earned advancement", "Check the level before applying it.",
                                    "Review the new level on your character sheet."),
    "player.business.interact": ("A current offer or control of the business", "Stock, staffing and expenses can change.",
                                 "Check production and balances after the turn."),
    "player.companions.interact": ("A willing recruit or an existing companion", "Availability and loyalty can change.",
                                   "Review the party agreement and supplies."),
    "player.construction.interact": ("A local development right or a project you control",
                                     "Work can be interrupted.", "Check the quote and project progress before working."),
    "player.crafting.interact": ("An available recipe", "Inputs can be consumed.",
                                 "Check the recipe, inputs and output before crafting."),
    "player.discovery.interact": ("A place or target you can inspect", "You may find no new information.",
                                  "Check your discovery journal for findings."),
    "player.farming.interact": ("A field you control and the supplies for this stage",
                                "Weather, pests and timing can affect yield.", "Check field progress and water needs."),
    "player.housing.interact": ("A local housing right or a home you control", "Building work can be interrupted.",
                                "Check the housing quote or progress before the next stage."),
    "player.interact": ("An available person, object or service nearby", "Availability can change.",
                        "Check the local scene and your inventory after the turn."),
    "player.justice.interact": ("An actionable case involving you", "The outcome can affect your legal status.",
                                "Check the case status and any outstanding obligations."),
    "player.knowledge.interact": ("A known claim and an available listener for speech",
                                  "A belief may be wrong. Sharing can reveal a secret.", "Review the claim in your journal."),
    "player.organization_civic.interact": ("An eligible civic role or offer", "Campaigns and donations can use resources.",
                                            "Check civic standing and project progress."),
    "player.organization_office.interact": ("An eligible organization and office", "Appointments can change who has authority.",
                                             "Review the office and current holder."),
    "player.organization_warfare.interact": ("Command authority and an eligible force",
                                              "Forces can lose troops or exhaust supplies.", "Check the force, orders and upkeep."),
    "player.organizations.interact": ("An eligible group or local gathering", "Shared resources and membership can change.",
                                       "Review the group's members, resources and goals."),
    "player.possessions.interact": ("Accessible goods, storage or shipment", "Transferred goods may be unavailable in transit.",
                                    "Check the item balance or shipment status."),
    "player.social.interact": ("An eligible relationship or family decision", "The other person can refuse.",
                                "Check the response and relationship before continuing."),
    "player.survival.interact": ("A suitable supply for consumption", "Using supplies reduces your stock.",
                                  "Check needs and remaining supplies."),
    "player.wilderness.interact": ("A local site or accessible animal", "Wildlife and resources can move or run out.",
                                    "Observe the area and check available stock."),
    "population.inspect": ("A local settlement or population", "Local conditions can change.",
                            "Compare local food, work and safety before choosing where to stay."),
    "rules.check": ("A permitted check", "The roll can fail.", "Read the result before deciding what to try."),
    "rules.generic": ("An available ability or rest option", "Abilities may consume limited resources.",
                      "Review the effects on your character."),
    "space.route": ("A known route or destination", "A route estimate can change.",
                    "Compare the route with the available travel choices."),
    "visual.cue": ("A visible subject in the current scene", "An illustration may omit details.",
                   "Confirm the route and equipment in the current scene."),
}


# These reads have no goods or money transfer. A zero-duration mutation
# (for example accepting a debt) does not imply zero cost.
_READ_ACTIONS = {
    "economy.interact": {"browse", "finances", "inspect", "market"},
    "environment.interact": {"inspect"},
    "equipment.interact": {"snapshot"},
    "institutions.interact": {"get_teaching", "get_work_shift", "mission_offers", "mission_status",
                              "training_offerings", "work_offers"},
    "player.advancement.interact": {"options", "status"},
    "player.business.interact": {"options", "quote", "status"},
    "player.companions.interact": {"duty_options", "options", "status"},
    "player.construction.interact": {"options", "quote", "status"},
    "player.crafting.interact": {"options"},
    "player.discovery.interact": {"actions", "inspect", "journal", "options", "read"},
    "player.farming.interact": {"options", "status"},
    "player.housing.interact": {"options", "quote", "status"},
    "player.justice.interact": {"options", "status"},
    "player.knowledge.interact": {"journal", "options"},
    "player.organization_civic.interact": {"options"},
    "player.organization_office.interact": {"options"},
    "player.organization_warfare.interact": {"options"},
    "player.organizations.interact": {"members", "objective_options", "objective_status",
                                      "options", "resource_status", "supply_status"},
    "player.possessions.interact": {"options", "shipment_status", "status"},
    "player.social.interact": {"options"},
    "player.survival.interact": {"status"},
    "player.wilderness.interact": {"observe", "observe_wildlife", "options"},
    "population.inspect": {None},
    "rules.generic": {"get_actor_rules", "list_effects"},
    "space.route": {None},
}

# Older capabilities with a verified no-world-time route.
_NO_WORLD_TIME = {
    "combat.end": {None},
    "combat.next": {None},
    "combat.start": {None},
    "economy.interact": {"borrow", "collect", "lend", "pay_tax", "repay"},
    "equipment.interact": {"cancel_maintenance", "recharge", "repair", "resume_maintenance"},
    "rules.generic": {"death_save", "move"},
    "visual.cue": {None},
}

_ACTION_TERMS = {
    ("equipment.interact", "equip"): "The item stays in your possession and occupies a slot.",
    ("equipment.interact", "unequip"): "The item stays in your possession.",
    ("player.advancement.interact", "advance"): "Uses earned advancement.",
    ("player.business.interact", "operate"): "Uses production inputs when required. Quantities are not quoted.",
    ("player.companions.interact", "return_supply"): "Returns the supplies shown in the offer.",
    ("player.companions.interact", "share_supply"): "Transfers the supplies shown in the offer to your companion.",
    ("player.construction.interact", "work"): "Uses your labor. Check project status for outstanding requirements.",
    ("player.housing.interact", "work"): "Uses your labor. Check project status for outstanding requirements.",
    ("player.farming.interact", "work"): "Uses your labor. Check field status for outstanding requirements.",
    ("player.organization_civic.interact", "donate_item"): "Transfers the offered goods to the recipient.",
    ("player.organization_civic.interact", "donate_money"): "Transfers the offered amount to the recipient.",
    ("player.organization_warfare.interact", "issue_order"): "The force may use supplies while carrying out the order.",
    ("player.social.interact", "support_dependent"): "Check the support amount or supplies before committing.",
    ("player.wilderness.interact", "feed_animal"): "Uses 1 feed item from inventory",
    ("player.wilderness.interact", "tame_animal"): "Uses 1 feed item, even if the attempt fails",
    ("visual.cue", None): "Prepares scene information. Rendering costs are not quoted.",
}

_OBJECT_GUIDANCE = {
    "inspect": ("Inspecting leaves the object unchanged.", "Read the object's state and available actions."),
    "open": ("The object may already be open.", "Inspect what changed and check the available actions."),
    "close": ("The object may already be closed.", "Inspect the object to confirm it is closed."),
    "push": ("The object can move out of reach.", "Check the object's new position before moving it again."),
    "pull": ("The object can move out of reach.", "Check the object's new position before moving it again."),
    "carry": ("The item may no longer be at the site.", "Check whether the item entered your inventory."),
    "place": ("The item leaves your inventory when placed.", "Check the site and your remaining inventory."),
    "activate": ("The object may already be active.", "Inspect the object for its new state."),
}

_INTERACTION_GUIDANCE = {
    "options": ("Your current local scene", "People, services and objects can change.",
                "Read the current people, services, objects and witness reports before choosing an action."),
    "gift": ("A nearby recipient and enough transferable items", "A gift may be accepted without improving the relationship.",
             "Check the transfer and the recipient's response."),
    "sneak": ("An available person nearby", "The person may notice you.",
              "Review the attempt result before taking another action."),
    "pickpocket": ("An available person nearby", "The attempt can fail and be recorded as a crime if detected.",
                   "Check the result and any local legal consequences."),
    "rent_lodging": ("A free bed and enough funds", "The rental expires.",
                     "Check the receipt for the rental end time."),
    "report_crime": ("A local incident you witnessed", "A report records an allegation.",
                     "Check the report status and any eligible next steps."),
    "investigate_crime": ("A reported or investigated local incident with evidence", "The case status can change.",
                          "Read the investigation result and check whether a bounty is available."),
    "claim_bounty": ("An eligible investigator and a funded, unclaimed bounty", "The bounty may already have been claimed.",
                     "Check the receipt and your balance."),
    "surrender_crime": ("A local reported or investigated allegation against your character", "Surrender changes the case status.",
                        "Read the updated case status before choosing another action."),
}


def _unavailable_interaction(choice):
    if choice["parameters"].get("action") == "rent_lodging":
        # Discard any old price and stay length embedded in the menu label.
        choice["label"] = " · ".join(choice["label"].split(" · ")[:2])
    choice["quote_unavailable"] = True
    return choice


def public_choice(engine, cid, aid, option, params):
    """Publish only an actor-scoped offer and its server quote. Never copy request terms."""
    from world_engine.public_action_providers import PUBLIC_ACTION_REGISTRY
    cap = option["capability"]
    choice = dict(label=option["label"], capability=cap, parameters=params)
    provider = PUBLIC_ACTION_REGISTRY.get(cap)
    # Preserve the workshop's complete offer unchanged for controller comparisons.
    if cap == "player.business.interact" and params.get("action") == "place_commission":
        return choice
    try:
        if provider and provider.time_quote:
            minutes = provider.time_quote(engine, cid, "character", aid, params)
        elif cap == "player.interact":
            from world_engine.player_interactions import PlayerInteractionKernel
            quote = PlayerInteractionKernel(engine).quote(cid, aid, params)
            minutes = quote["duration_minutes"]
            if params["action"] == "rent_lodging":
                if quote["available_beds"] <= 0:
                    return _unavailable_interaction(choice)
                choice.update(price=quote["price"], currency_key=quote["currency_key"])
                target = choice["label"].split(" · ")[:2]
                choice["label"] = " · ".join([*target, f"{quote['price']:g} {quote['currency_key']} for {minutes} min"])
            elif params["action"] == "gift":
                choice["item_quantity"] = quote["qty"]
            elif params["action"] == "claim_bounty":
                choice["bounty_gp"] = quote["bounty_gp"]
        elif cap == "agency.affordance.execute":
            from world_engine.agency import AgencyKernel
            quote = AgencyKernel(engine).public_affordance_quote(cid, "character", aid, params["affordance_id"])
            minutes = quote["cost_minutes"]
        elif (params.get("action") or params.get("operation")) in (
            _READ_ACTIONS.get(cap, set()) | _NO_WORLD_TIME.get(cap, set())
        ):
            minutes = 0
        else:
            return choice
    except (ValueError, KeyError, PermissionError):
        # No quote is preferable to treating a withdrawn offer as free.
        if cap == "player.interact":
            return _unavailable_interaction(choice)
        return choice
    if type(minutes) is int and minutes >= 0:
        choice["duration_minutes"] = minutes
    return choice


def _commission_details(details, action, parts):
    """Read the current stage's public label from commissions.py, never the order ID."""
    details.update(target=parts[0], prerequisites="An existing order at the right stage",
                   risk="Completed labor is non-refundable.",
                   next_step="Check the order status and remaining payment before continuing.")
    if action in ("prepare_commission", "finish_commission"):
        preparing = action == "prepare_commission"
        details.update(target=parts[0].removeprefix("Prepare parts for " if preparing else "Finish "),
                       prerequisites="At the workshop with an available worker, inputs and funds for this stage",
                       next_step="Check the prepared parts before finishing the order." if preparing else
                                 "Check the finished goods and delivery route before dispatch.")
        if len(parts) == 3 and re.fullmatch(r"[0-9]+ gp", parts[2]):
            details["cost"] = "Pay " + parts[2] + " for this stage"
            if details["time"] == "Not quoted" and re.fullmatch(r"[0-9]+ min", parts[1]):
                details["time"] = parts[1]
    elif action == "cancel_commission":
        details.update(target=parts[0].removeprefix("Cancel "),
                       prerequisites="At the workshop before dispatch",
                       next_step="Check the labor already paid before cancelling the order.")
        if len(parts) == 2 and re.fullmatch(r"[0-9]+ gp spent on labor stays paid", parts[1]):
            details["cost"] = parts[1]
    elif action == "dispatch_commission":
        details.update(target=parts[0].removeprefix("Dispatch "),
                       prerequisites="Finished goods at the workshop and an available route",
                       risk="You cannot cancel the order after dispatch.",
                       next_step="Track delivery, then travel to the pickup location with the balance due.")
        if len(parts) == 2 and parts[1].endswith(" h freight"):
            details["time"] += " to dispatch · " + parts[1]
    elif action == "collect_commission":
        details.update(target=parts[0].removeprefix("Collect "),
                       prerequisites="At the delivery site with funds and carrying capacity",
                       risk="Pickup requires the delivered stock to remain available.",
                       next_step="Check your inventory and the final payment.")
        if len(parts) == 2 and re.fullmatch(r"pay [0-9]+ gp", parts[1]):
            details["cost"] = parts[1].capitalize() + " at pickup"


_PROPERTY_TRANSFERS = {
    "store": "Move {} from inventory into storage",
    "retrieve": "Move {} from storage into inventory",
    "gift": "Give away {} from inventory and transfer ownership",
    "lend": "Lend {} from inventory and keep ownership",
    "reclaim": "Recover {} from the borrower into inventory",
    "restitute": "Return {} from inventory to the owner",
}


def _property_details(details, action, parts, params):
    """Keep the time to rent separate from the access period that follows."""
    qty = params.get("qty")
    if (action in _PROPERTY_TRANSFERS and type(qty) in (int, float)
            and 0 < qty <= 1_000_000 and isfinite(qty)):
        amount = str(int(qty)) if int(qty) == qty else str(qty)
        details["cost"] = _PROPERTY_TRANSFERS[action].format(amount)
    if action == "rent":
        details.update(target=parts[0].removeprefix("Rent "),
                       prerequisites="Local storage with rental terms and enough funds",
                       risk="Access expires even if goods are still stored.",
                       next_step="Check the expiry time before storing or retrieving goods.")
        if (len(parts) == 3 and re.fullmatch(r"[0-9]+(?:\.[0-9]+)? [\w.-]+", parts[1])
                and re.fullmatch(r"[0-9]+ min", parts[2])):
            details["cost"] = parts[1]
            details["time"] += " to rent · " + parts[2] + " of access"
    elif action == "mark" and params.get("state") in {"shared", "abandoned", "lost"}:
        risk = {
            "shared": "Other people with storage access can take the goods.",
            "abandoned": "You give up ownership. Anyone with storage access can take the goods.",
            "lost": "The goods stay in storage and remain yours, marked as lost.",
        }[params["state"]]
        details.update(prerequisites="Your own stored goods with no shipment pending",
                       risk=risk, cost="Change the claim on the whole stack without moving it",
                       next_step="Check the ownership record and who can retrieve the goods.")
    elif action == "store":
        details.update(target=parts[0].removeprefix("Store ") + (" at " + parts[1] if len(parts) == 2 else ""),
                       prerequisites="Access to the storage site and transferable goods",
                       risk="The goods will be out of reach while you are away.",
                       next_step="Check the stored quantity and your remaining inventory.")
    elif action == "retrieve":
        details.update(target=parts[0].removeprefix("Retrieve "),
                       prerequisites="Access to the stored goods and carrying capacity",
                       risk="Access or stock can change.",
                       next_step="Check the quantity you collected and what remains in storage.")
    elif action in ("lend", "reclaim", "restitute"):
        details.update(target=parts[1] if len(parts) == 2 else parts[0],
                       prerequisites="A nearby borrower and goods available to lend" if action == "lend" else
                                     "A nearby person and an outstanding claim",
                       risk="You cannot use lent goods until they return." if action == "lend" else
                            "The goods may no longer be available.",
                       next_step="Check the loan record before you reclaim the goods." if action == "lend" else
                                 "Check the remaining claim and inventory after the transfer.")


_FARM_STAGES = {
    "prepare_soil": ("An empty fallow field you control", "Planting may be closed this season.",
                     "Check the planting season and gather seed."),
    "plant": ("Prepared soil, seed and an open planting season", "Planting uses seed. Weather can reduce yield.",
              "Check when the crop matures and how much water it needs."),
    "irrigate": ("A crop that still needs water and a supply of water", "Irrigation uses stored water.",
                 "Check water levels and the expected harvest time."),
    "harvest": ("An active field with a crop ready to harvest", "Delays, pests or severe weather can reduce yield.",
                "Check the harvested amount in your inventory and the stock left in the field."),
}

_OFFER_NUMBER = r"[0-9]+(?:\.[0-9]+)?(?:e[+-]?[0-9]+)?"
_MONEY_TERM = _OFFER_NUMBER + r" [\w.:-]+"
_PROJECT_TERM = _MONEY_TERM + r" \((?:currency|inventory|labor|manpower|founder_contribution)\)"


def _civic_offer_details(details, action, parts):
    summary = parts[-1]
    if action == "approve_project" and parts[0].startswith(("Start ", "Approve ", "Found a settlement")):
        if len(parts) >= 2 and all(re.fullmatch(_PROJECT_TERM, term) for term in summary.split(", ")):
            details.update(cost="Project commitments · " + summary,
                           next_step="Check who will supply the quoted resources and work.")
        elif len(parts) >= 2 and parts[0].startswith("Approve ") and summary == "no further cost":
            details["cost"] = "No further project cost"
    elif action == "establish_state" and len(parts) >= 2 and parts[0].startswith("Recognize "):
        contribution = re.fullmatch(r"Establish its authored government\. Your polity contributes (" +
                                    _MONEY_TERM + r")\.", summary)
        if contribution:
            details.update(cost="Your polity contributes " + contribution[1],
                           next_step="Check your polity's funds and the new government's status.")
    elif action == "accept_dependency" and len(parts) >= 2 and parts[0].startswith("Accept "):
        tribute = re.fullmatch(r"Record a dependency until [0-9]{4}-[0-9]{2}-[0-9]{2} and pay (" +
                               _MONEY_TERM + r") tribute now\.", summary)
        if tribute:
            details.update(cost="Your polity pays " + tribute[1] + " in tribute now",
                           next_step="Check the tribute payment and the dependency end date.")


def _party_offer_details(details, action, parts):
    label = " · ".join(parts)
    if action == "accept_duty":
        match = re.fullmatch(r"Assign (.+) · ([0-9]+ min) · (" + _MONEY_TERM +
                             r")(?: · [A-Za-z0-9_.:-]+)?", label)
        if match:
            subject, shift, wage = match.groups()
            details.update(target=subject, cost=f"Companion wage · {wage} per {shift} shift",
                           next_step="Check the duty reservation and later wage settlement.")
    elif action == "negotiate_terms":
        match = re.fullmatch(r"Discuss terms · (.+) · (" + _MONEY_TERM + r" up front) · (" +
                             _OFFER_NUMBER + r"% of local sales) · duties .+ · carries .+", label)
        if match:
            subject, wage, share = match.groups()
            details.update(target=subject, cost=f"Pay {wage} · {share}",
                           next_step="Check whether the companion agreed and what you paid.")


def _quoted_display_terms(details, cap, action, parts, params):
    if cap == "economy.interact" and action in _NO_WORLD_TIME[cap]:
        verb = action.replace("_", " ").title()
        amount = parts[0][len(verb):].strip() if parts[0].lower().startswith(verb.lower() + " ") else ""
        if len(parts) == 2 and parts[1] == "town treasury" and re.fullmatch(_MONEY_TERM, amount):
            direction = "Receive " if action in ("borrow", "collect") else "Pay "
            details.update(target="Town treasury", cost=direction + amount,
                           prerequisites="The current treasury offer and enough funds for a payment",
                           risk="Obligations and balances can change before approval.",
                           next_step="Check the account and the amount owed or received.")
    elif cap == "player.business.interact" and action == "quote" and len(parts) == 4:
        if re.fullmatch(_MONEY_TERM, parts[3]):
            details.update(target=parts[2], cost="Purchase quote · " + parts[3],
                           next_step="Decide whether to buy at the quoted price.")
    elif cap == "player.business.interact" and action == "post_vacancy":
        if len(parts) in (2, 3) and parts[0] == "Post workshop vacancy":
            details["target"] = parts[0]
            wage = re.fullmatch(r"(" + _MONEY_TERM + r") / ([0-9]+ min)", parts[1])
            if wage:
                details.update(cost=f"Future wage · {wage[1]} per {wage[2]} shift",
                               next_step="Check the vacancy and funds available for future wages.")
    elif cap == "player.business.interact" and parts[-1] == params.get("producer_id"):
        if len(parts) > 1 and action not in ("enable_lifecycle", "recover"):
            details["target"] = " · ".join(parts[:-1])
    elif cap in ("player.construction.interact", "player.housing.interact") and action in ("expand", "renovate", "repair"):
        if len(parts) >= 3 and re.fullmatch(r"[0-9]+ min", parts[-1]):
            terms = parts[-2]
            if all(re.fullmatch(_MONEY_TERM, term) for term in terms.split(", ")):
                details.update(target=parts[-3], cost=terms,
                               prerequisites="A local structure you control and the quoted inputs",
                               risk="Work can be interrupted or the quote can change.",
                               next_step="Check the structure and the resources spent.")
    elif cap == "player.organizations.interact" and action in (
        "hold_ceremony", "hold_festival", "hold_meeting", "hold_performance",
    ):
        if len(parts) == 4 and re.fullmatch(r"pay " + _MONEY_TERM + r" personally", parts[3]):
            details.update(target=parts[1], cost=parts[3].capitalize(),
                           prerequisites="The offered local gathering and enough personal funds",
                           risk="Attendance can change.",
                           next_step="Check who attended and what the gathering changed.")
    elif cap == "player.social.interact" and action in ("support_dependent", "accept_dependent"):
        if len(parts) == 2 and re.fullmatch(r"give " + _MONEY_TERM, parts[1]):
            details.update(cost=parts[1].capitalize(),
                           next_step="Check the household and the contribution after the decision.")
    elif cap == "player.companions.interact" and action in ("share_supply", "return_supply") and len(parts) == 2:
        verb = "Share " if action == "share_supply" else "Retrieve "
        goods = parts[0].removeprefix(verb)
        if goods != parts[0] and re.match(r"^[0-9]+(?:\.[0-9]+)? ", goods):
            details.update(target=parts[1], cost=("Transfer " if action == "share_supply" else "Recover ") + goods,
                           next_step="Check your inventory and the companion's supply agreement.")
    elif cap == "player.companions.interact":
        _party_offer_details(details, action, parts)
    elif cap == "player.organization_civic.interact":
        _civic_offer_details(details, action, parts)


def choice_details(option):
    """Use only the displayed quote and public terms. Missing terms do not mean free or safe."""
    from world_engine.action_time import _rule_for
    label = option["label"]
    cap = option["capability"]
    params = option["parameters"]
    action = params.get("action") or params.get("operation")
    parts = label.split(" · ")
    details = dict(target=label, prerequisites="Local approval required. Other requirements not shown.",
                   cost="Not quoted", time="Not quoted", risk="Not specified",
                   next_step="Review the exact request before approving it in World Engine.")
    if cap in _GUIDANCE:
        details["prerequisites"], details["risk"], details["next_step"] = _GUIDANCE[cap]
    minutes = option.get("duration_minutes")
    if type(minutes) is int and minutes >= 0:
        details["time"] = f"{minutes} min"
    if option.get("price") is not None:
        details["cost"] = f"{option['price']} {option.get('currency_key') or ''}".strip()
    if cap == "player.interact":
        return _interaction_details(details, option, action, parts)
    if cap == "world.advance":
        details.update(target="Current activity" if params.get("activity_id") else "Your character",
                       prerequisites="An interrupted wait" if params.get("activity_id") else "You can wait here",
                       cost="No upfront payment",
                       next_step="Review the duration, then check elapsed time and local changes.",
                       time=f"{params['minutes']} min requested",
                       risk="Time can change your character and surroundings. A wait can be interrupted."
                       if params["minutes"] else "Cancels the remaining wait.")
    elif cap == "rules.generic" and action == "rest":
        long_rest = params["payload"]["rest_type"] == "long"
        details.update(target="Your character", prerequisites="Outside combat with no unfinished activity",
                       cost="No hit dice spent", risk="Time passes and the world can change while you rest.",
                       next_step="Check your health and eligible short and long rest resources." if long_rest else
                                 "Check eligible short rest resources. This rest spends no hit dice to heal you.")
    elif cap == "actor.move":
        details.update(target=label.removeprefix("Travel to "), prerequisites="An accessible route",
                       risk="Travel conditions may change.", next_step="Check the route, pace and supplies before leaving.")
        if len(parts) >= 3 and re.fullmatch(r"[0-9]+ min", parts[2]):
            details.update(target=parts[1], time=parts[2])
            terms = [s for s in parts[3:] if s.startswith(("toll ", "fare ", "uses "))]
            if terms:
                details["cost"] = " · ".join(terms)
            elif (details["cost"] == "Not quoted" and parts[0].lower() == params.get("pace")
                  and not params.get("accepted_toll_gp")):
                details["cost"] = "No quoted toll, fare or ship supplies"
            for term in parts[3:]:
                if term.endswith(" fatigue"):
                    details["risk"] = term
                elif term.endswith(" crew"):
                    details["prerequisites"] += " · " + term
    elif cap == "player.business.interact" and action == "place_commission":
        details.update(prerequisites="Current workshop offer, worker, materials and funds for the full fee",
                       time="0 min to order", risk="Completed labor is non-refundable.",
                       next_step="Review the order. After approval, follow the workshop stages before pickup.")
        # The offer label from commissions.py distinguishes ordering from work and freight.
        if len(parts) == 5 and parts[1].startswith("delivery to ") and parts[2].endswith(" gp total"):
            details.update(target=" · ".join(parts[:2]), cost=" · ".join(parts[2:4]))
            details["time"] += " · " + parts[4]
    elif cap == "player.business.interact" and action and action.endswith("_commission"):
        _commission_details(details, action, parts)
    elif cap == "player.business.interact" and action in ("enable_lifecycle", "recover"):
        recovering = action == "recover"
        details.update(target="Overdue operating costs" if recovering else "Recurring operating costs",
                       prerequisites="Control of the business and funds for operating costs",
                       risk="Several overdue periods may be charged together." if recovering else
                            "The business can stop operating if funds run out.",
                       next_step="Review overdue periods and payroll before settling." if recovering else
                                 "Check the next overhead payment and payroll against available funds.")
        # The producer label ends in an internal ID. Only quote the published
        # rate, never multiply it into an assumed outstanding balance.
        if len(parts) == 4 and re.fullmatch(r"overhead [0-9]+(?:\.[0-9]+)? [\w.-]+ every [0-9]+ h", parts[2]):
            details["cost"] = "Overhead " + parts[2].removeprefix("overhead ")
    elif cap == "player.possessions.interact":
        _property_details(details, action, parts, params)
    elif cap == "equipment.interact" and action == "equip":
        details.update(target=parts[0].removeprefix("Equip "), prerequisites="An owned item and a compatible free slot",
                       risk="The occupied slot will no longer be available for other gear.",
                       next_step="Check your loadout and remaining slots.")
    elif cap == "equipment.interact" and action == "unequip":
        details.update(target=parts[0].removeprefix("Unequip "), prerequisites="An item you have equipped",
                       risk="You cannot use actions that require this item to be equipped.",
                       next_step="Check the free slot and the item's condition before choosing a replacement.")
    elif cap == "environment.interact" and action in ("ignite", "douse", "extinguish"):
        details.update(prerequisites="A reachable local feature and the source shown in the offer",
                       risk="Conditions can change after the attempt.",
                       next_step="Inspect the feature again to see what changed.")
    elif cap == "player.wilderness.interact" and action == "approach_wildlife":
        hostile = label.startswith("Approach hostile ")
        details.update(target=label.removeprefix("Approach "),
                       prerequisites="A visible animal within reach",
                       risk="The animal can attack and injure you." if hostile else "The animal may flee.",
                       next_step="Check your health after the encounter." if hostile else
                                 "Observe the area again to see which animals remain.")
    elif cap == "player.wilderness.interact" and action in ("harvest", "forage", "hunt", "fish", "trap"):
        details.update(prerequisites="A discovered local resource with enough stock",
                       risk="Stock can run out.", next_step="Review the amount. Refresh if stock changes.")
        if len(parts) == 3 and re.fullmatch(r"[0-9]+ min", parts[-1]):
            target = parts[1] if action == "harvest" else parts[0].removeprefix(action.capitalize() + " ")
            details.update(target=target, time=parts[-1])
    elif cap == "player.crafting.interact" and action == "craft":
        details.update(target=parts[0].removeprefix("Craft "), prerequisites="Available recipe and inputs")
        if len(parts) >= 2 and parts[1].endswith(" min"):
            details["time"] = parts[1]
            if len(parts) == 3 and "% scrap" in parts[2]:
                details["risk"] = parts[2]
    elif cap == "npc.dialogue.context":
        details.update(target=label.removeprefix("Talk with "), prerequisites="A nearby available speaker",
                       cost="No payment for asking",
                       risk="The speaker may not know or share the answer.", next_step="Review the reply before acting on it.")
    elif cap == "player.justice.interact" and action not in _READ_ACTIONS[cap]:
        details["cost"] = {
            "attempt_escape": "No payment. Escaping makes you a fugitive.",
            "surrender": "Enter custody without paying a fine",
            "attempt_conceal": "No direct item or coin cost",
            "negotiate": "No payment now. An accepted settlement requires restitution.",
        }.get(action, details["cost"])
        if action == "attempt_escape":
            details.update(prerequisites="You are in custody", risk="A failed attempt leaves you in custody.")
        elif action == "negotiate":
            details["next_step"] = "Check the judgment and the amount due before paying."
    elif cap == "player.discovery.interact" and action in ("listen", "search"):
        details.update(cost="No direct item or coin cost", target="Your current location",
                       next_step="Check your journal for new discoveries here.")
    elif cap == "player.knowledge.interact" and action in ("tell", "share_secret", "lie", "contradict", "spread_rumor"):
        details.update(cost="No payment for speaking",
                       risk="The listener may repeat what you say or doubt the claim.",
                       next_step="Check the conversation result and your journal before sharing more.")
    elif cap == "rules.generic" and action == "move":
        details.update(target=parts[0].removeprefix("Move on combat grid to "),
                       prerequisites="Your combat turn and enough remaining movement",
                       risk="Terrain and occupied squares can change which path is available.",
                       next_step="Check your position and remaining movement.")
        if len(parts) == 3 and re.fullmatch(r"[0-9]+ movement", parts[1]):
            details["cost"] = parts[1] + " from this combat turn"
    elif cap == "rules.generic" and action == "death_save":
        details.update(target="Your character", prerequisites="Your character is eligible for a death save",
                       risk="A failed save can worsen your condition.",
                       next_step="Check the roll and your character's condition.")
    elif cap == "economy.interact" and action == "browse":
        details.update(target=label.removeprefix("Browse "), prerequisites="An accessible market",
                       risk="Not specified", next_step="Compare the available goods and prices.")
    elif cap == "economy.interact" and action in ("buy", "sell"):
        buying = action == "buy"
        details.update(target=parts[0].removeprefix(action.capitalize() + " "),
                       prerequisites="Enough stock and funds" if buying else "Transferable goods and a buyer",
                       risk="Stock or price can change.")
        if len(parts) >= 2:
            details["cost"] = parts[1] if buying else "Receive " + parts[1]
            if len(parts) == 3:
                details["target"] += " at " + parts[2]
    elif cap == "institutions.interact" and action in ("work_shift", "accept_work_terms") and len(parts) >= 4:
        details.update(target=parts[1], cost="Pay offered · " + parts[3],
                       prerequisites="An available local shift and eligibility for the offered terms",
                       risk="The shift can be interrupted. Payment may still be due after completion.",
                       next_step="Check hours worked and payment status. Resume an interrupted shift or collect pay owed.")
        if details["time"] == "Not quoted" and re.fullmatch(r"[0-9]+ min", parts[2]):
            details["time"] = parts[2]
    elif cap == "institutions.interact" and action == "resume_work_shift" and len(parts) == 2:
        if parts[0] == "Collect pay":
            details.update(target=parts[1], prerequisites="Payment owed for completed work",
                           risk="Payment can be delayed if the employer lacks funds.",
                           next_step="Check the payment receipt and your balance.")
        elif parts[0] == "Resume shift":
            details.update(target=parts[1], prerequisites="An interrupted shift at this workplace",
                           risk="Work can be interrupted again.",
                           next_step="Check remaining work and payment status after the shift.")
    elif cap == "institutions.interact" and action == "start_teaching" and len(parts) >= 3:
        details.update(target=parts[0].removeprefix("Study "), cost=parts[2],
                       time=details["time"] + " to enroll · " + parts[1] + " study")
    elif cap == "player.companions.interact" and action == "recruit" and len(parts) == 2:
        details.update(target=parts[0].removeprefix("Recruit "), cost=parts[1])
    elif cap == "player.farming.interact" and len(parts) == 3:
        details["target"] = parts[2]
        if action in _FARM_STAGES:
            details["prerequisites"], details["risk"], details["next_step"] = _FARM_STAGES[action]
            if details["cost"] == "Not quoted" and action in ("plant", "irrigate"):
                supply = "Seed" if action == "plant" else "Water"
                details["cost"] = f"{supply} from inventory (quantity not quoted)"
    elif cap in ("player.construction.interact", "player.housing.interact") and action in ("start", "quote") and len(parts) == 2:
        details.update(target=parts[0].removeprefix(action.capitalize() + " "), cost="To start · " + parts[1])
    elif cap == "player.survival.interact" and action == "consume":
        details["cost"] = parts[-1].removeprefix("Consume ").removeprefix("use ")
    elif cap == "player.social.interact" and action in ("retire", "continue_successor"):
        details.update(prerequisites="An eligible successor", risk="This changes the character you control.",
                       next_step="Verify the successor before approving.")
    elif cap == "player.business.interact" and action == "purchase" and len(parts) == 4:
        details.update(target=parts[2], cost=parts[3])
    elif cap == "player.discovery.interact" and action in ("read", "inspect"):
        details["target"] = label.removeprefix(action.capitalize() + " ")
    elif cap in ("combat.start", "combat.next"):
        details.update(target=label.removeprefix("Start combat against "),
                       prerequisites="Eligible participants", risk="Combat can cause injury.",
                       next_step="Review the participants and combat action before approving.")
    if details["time"] == "Not quoted":
        rule, exact = _rule_for(cap, "", params)
        if rule.mode == "bounded_estimate":
            details["time"] = f"About {rule.default_minutes} min outside combat"
        elif rule.mode == "kernel_owned" and exact is not None:
            details["time"] = f"{exact} min"
    if action in _READ_ACTIONS.get(cap, ()) and details["time"] == "0 min":
        details.update(prerequisites="Access to this information", risk="Details may change before you act.",
                       next_step="Read the current details before choosing an action.")
        if details["cost"] == "Not quoted":
            details["cost"] = "No items or coin spent on this preview"
    _quoted_display_terms(details, cap, action, parts, params)
    if details["cost"] == "Not quoted":
        details["cost"] = _ACTION_TERMS.get((cap, action), details["cost"])
    life_terms(details, option)
    civic_terms(details, option)
    encounter_terms(details, option)
    for field in ("prerequisites", "risk", "cost", "time", "next_step"):
        value = option.get("review", {}).get(field)
        if isinstance(value, str) and value.strip():
            details[field] = value
    return details


def _interaction_details(details, option, action, parts):
    if action in _INTERACTION_GUIDANCE:
        details["prerequisites"], details["risk"], details["next_step"] = _INTERACTION_GUIDANCE[action]
    elif action in _OBJECT_GUIDANCE:
        details["prerequisites"] = "A visible object within reach that supports this action"
        details["risk"], details["next_step"] = _OBJECT_GUIDANCE[action]
        if action == "carry":
            details["prerequisites"] += " and a portable item still at the site"
        elif action == "place":
            details["prerequisites"] += " and the item in your inventory"
    if action == "options":
        details["target"] = "Your current local scene"
    elif action == "rent_lodging" and len(parts) >= 2:
        details["target"] = parts[1]
    if option.get("quote_unavailable"):
        details.update(cost="Not quoted", time="Not quoted", risk="This offer could not be verified.",
                       next_step="Refresh the scene and choose a current offer.")
        return details
    if action in ("options", "inspect") and details["time"] == "0 min":
        details["cost"] = "No items or coin spent"
    elif action == "rent_lodging":
        if option.get("price") is not None and option.get("currency_key"):
            details["cost"] = f"{option['price']:g} {option['currency_key']}"
        elif len(parts) == 3 and (terms := re.fullmatch(r"([0-9]+(?:\.[0-9]+)? [\w.-]+) for ([0-9]+ min)", parts[2])):
            # Published scenes from earlier desktop versions can contain only the label.
            details["cost"] = terms[1]
            if details["time"] == "Not quoted":
                details["time"] = terms[2]
    elif action == "gift" and (qty := option.get("item_quantity")) is not None:
        details["cost"] = f"Give {qty:g} from inventory"
    elif action == "place" and details["time"] != "Not quoted":
        details["cost"] = "Place 1 item from inventory"
    elif details["time"] != "Not quoted":
        if action in {"open", "close", "push", "pull", "activate", "sneak",
                      "report_crime", "investigate_crime", "surrender_crime"}:
            details["cost"] = "No direct item or coin cost"
        elif action == "carry":
            details["cost"] = "Move 1 item from this location into your inventory"
        elif action == "pickpocket":
            details["cost"] = "No upfront payment. A successful theft may transfer goods or coin."
        elif action == "claim_bounty" and option.get("bounty_gp") is not None:
            details["cost"] = f"Receive {option['bounty_gp']:g} gp if the claim succeeds"
    return details


def choice_text(option, *, pending=False):
    details = choice_details(option)
    lines = [option["label"]]
    for field in ("target", "prerequisites", "cost", "time", "risk"):
        lines.append(f"{field.capitalize()}  {details[field]}")
    review = "Approve this attempt or reject the proposal."
    lines.append("Next  " + details["next_step"])
    if pending and not option.get("quote_unavailable"):
        lines.append(review)
    return "\n".join(lines)


def _travel_estimate(hours):
    # This is the visible link's baseline, not a quote for a particular
    # route, pace or load. Match action_time's rounding up to whole minutes.
    whole, minutes = divmod(ceil(hours * 60), 60)
    if not whole and not minutes:
        return "no travel time"
    parts = []
    if whole:
        parts.append(f"{whole} hour" + ("s" if whole != 1 else ""))
    if minutes:
        parts.append(f"{minutes} minute" + ("s" if minutes != 1 else ""))
    return "about " + " ".join(parts)


def visible_exits_text(exits):
    return "\n".join(f"• {x['destination_name']} — {_travel_estimate(x['travel_hours'])}" for x in exits)


def scene_text(state, outcome):
    if state is None:
        return "Your story begins when you open a game."
    story = state.get("scene") or "There is no scene description here yet."
    exits = state.get("exits", ())
    routes = visible_exits_text(exits)
    if routes:
        # A desktop inbox may still contain the previous decimal-hour format.
        inline = "Ways out:\n" + routes
        if inline not in story:
            inline = "Ways out:\n" + "\n".join(
                f"• {x['destination_name']} — {x['travel_hours']:g} h" for x in exits)
        story = story.replace(inline, "", 1).strip()
    return "\n\n".join(filter(None, (outcome, story, "Visible exits\n" + (routes or "None shown."))))


def receipt_text(receipt):
    status = receipt.get("status")
    title = {
        "pending": "Proposal awaiting approval",
        "applying": "Approved attempt in progress",
        "pending_recovery": "Approved attempt interrupted · check the save before retrying",
        "declined": "Proposal declined",
        "stale": "Proposal expired · refresh the scene",
        "failed": "Attempt failed",
        "partial_failed": "Attempt partly failed · check the current scene",
        "rejected": "Attempt rejected · refresh the scene",
        "completed": "Turn completed",
    }.get(status, "Receipt recorded")
    # A committed turn can record a failed roll or interrupted work. The
    # receipt and its time cost still stand, even when the goal was missed.
    result = receipt.get("result")
    if status == "completed" and isinstance(result, dict):
        if result.get("cancelled") is True:
            title = "Attempt interrupted · turn recorded"
        elif result.get("interrupted") is True or result.get("status") == "interrupted":
            title = "Attempt interrupted · review the remaining work"
        elif (result.get("success") is False or result.get("outcome") in ("failed", "failure")
              or result.get("quality") == "scrap"):
            title = "Attempt failed · turn recorded"
    summary = receipt.get("summary")
    return title + ("\n" + summary if summary and summary != str(status).replace("_", " ") else "")
