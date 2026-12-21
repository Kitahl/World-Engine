"""Review terms for world activities, drawn from their executable effects."""

import re


_NO_DEBIT = "No direct item or coin cost"
_WILDERNESS = "player.wilderness.interact"
_FARMING = "player.farming.interact"
_CONSTRUCTION = "player.construction.interact"
_HOUSING = "player.housing.interact"
_COMPANIONS = "player.companions.interact"
_SOCIAL = "player.social.interact"
_INSTITUTIONS = "institutions.interact"

# These are direct effects of the selected action. Time and world updates can
# still change the character's resources while an action runs.
_TERMS = {
    _WILDERNESS: {
        "approach_wildlife": (_NO_DEBIT, None, None, None),
        "protect_habitat": (
            _NO_DEBIT, "Permission to restore this local habitat",
            "Regrowth takes time.",
            "Watch the site for recovery before harvesting again.",
        ),
        "damage_habitat": (
            _NO_DEBIT, "Permission to change this local habitat",
            "This stops the site's resource regrowth.",
            "Check the remaining stock and whether the habitat can be restored.",
        ),
        "maintain_pasture": (
            "Transfer up to 1 unit of compatible feed from your inventory to pasture stock",
            "Access to the pasture, room in its stock and compatible feed",
            "Available room in the pasture can change.",
            "Check remaining feed and pasture stock.",
        ),
        "tame_animal": (
            None, "A local tameable animal and 1 unit of compatible feed",
            "A failed attempt still consumes the feed.",
            "Check whether the animal joined you before assigning a pasture.",
        ),
        "feed_animal": (
            None, "Your local animal that still needs its ration and 1 unit of compatible feed",
            "Feed needs change when the day advances.",
            "Check whether the animal has its ration for the day.",
        ),
        "house_animal": (
            "Uses one pasture place. The animal can draw feed from pasture stock over time.",
            "Your local animal and a compatible pasture with room",
            "A full pasture can block the assignment.",
            "Check the animal's pasture and keep its feed stocked.",
        ),
        "train_animal": (
            _NO_DEBIT, "Your fed, trainable animal before its training attempt for the day",
            "A failed training check still uses today's attempt.",
            "Check the animal's training progress.",
        ),
        "breed_animals": (
            "Begins gestation and needs room for another animal",
            "Your fed, mature breeding pair of the same species in a shared pasture with room",
            "A birth can be delayed if the mother lacks feed or pasture space.",
            "Check the due date, feed and pasture capacity.",
        ),
        "collect_animal_product": (
            "Receive the animal's available product stock into your inventory. Quantity depends on stock.",
            "Your local animal with products ready to collect",
            "Product stock can change before collection.",
            "Check the amount received and the animal's remaining stock.",
        ),
    },
    _FARMING: {
        "pause": (
            "Suspends field production and keeps earned production credit",
            "Control of the local field",
            "The field stops accruing production time while paused.",
            "Check field status before resuming.",
        ),
        "resume": (
            "Restarts field production from earned production credit",
            "Control of the local field",
            "The paused interval earns no production time.",
            "Check current crop progress and water needs.",
        ),
        "prepare_soil": (_NO_DEBIT, None, None, None),
        "harvest": (
            "Receive harvested crops from the field. Yield depends on available stock.",
            None, None, None,
        ),
    },
    _CONSTRUCTION: {
        "pause": (
            "Keeps committed resources in the project and cancels an unfinished work activity",
            "Control of the local active project and valid commitments",
            "You must resume the project before doing further work.",
            "Check project progress and committed resources.",
        ),
        "resume": (
            "Reopens the project for work using its existing commitments",
            "Control of the local paused project and valid commitments",
            "Unavailable commitments can block resumption.",
            "Check project progress, then choose a work period.",
        ),
    },
    _HOUSING: {
        "occupy": (
            _NO_DEBIT, "Be at a habitable home you own with no other home occupied",
            "You can occupy only one home at a time.",
            "Check the occupancy status of the home.",
        ),
        "vacate": (
            _NO_DEBIT, "A habitable home you own",
            "This clears the occupancy of the home.",
            "Check housing status before occupying another home.",
        ),
    },
    _COMPANIONS: {
        "accept_duty": (
            None,
            "An active companion eligible and willing to take this local duty",
            "The duty pauses following and clears the companion's combat role.",
            "Check the reservation and the employer's later payment to the companion.",
        ),
        "end_duty": (
            "Releases the duty reservation",
            "A companion with an assigned duty",
            "Following can resume if the companion is available.",
            "Check the companion's duty and following status.",
        ),
        "accept_combat_role": (
            _NO_DEBIT, "A present, active companion who offers a combat role and has no assigned duty",
            "The companion can take part in combat using its own actions.",
            "Check the agreed role in party status.",
        ),
        "end_combat_role": (
            _NO_DEBIT, "An active companion with an agreed combat role",
            "The companion loses this role in future combat.",
            "Check the companion's role in party status.",
        ),
        "dismiss": (
            "The joining fee is nonrefundable",
            "A current companion agreement",
            "Dismissal ends following, duty and combat participation under the agreement.",
            "Review any supplies the companion holds before dismissal.",
        ),
        "negotiate_terms": (
            None,
            "An eligible companion, an available agreement and enough funds for the upfront wage",
            "The companion may refuse. The upfront wage is due only if the companion agrees.",
            "Check the agreed terms and the amount paid.",
        ),
    },
    _SOCIAL: {
        "court": (
            _NO_DEBIT, "A nearby eligible adult who consents to courtship",
            "A change in consent or the relationship can close this option.",
            "Check the recorded relationship before considering marriage.",
        ),
        "marry": (
            _NO_DEBIT, "A nearby eligible partner in courtship who consents to marriage",
            "A change in consent or the relationship can close this option.",
            "Check the marriage status before forming a household.",
        ),
        "form_household": (
            _NO_DEBIT, "A nearby eligible married partner who consents to forming a household",
            "A change in consent or the relationship can close this option.",
            "Check the household members and available family decisions.",
        ),
        "separate": (
            _NO_DEBIT, "A nearby partner with a current relationship record",
            "This removes the partner from the relationship record and household if they are a member.",
            "Check who is recorded in the household after separation.",
        ),
        "retire": (
            "Pass eligible funds and supplies to the successor after settling applicable debt, tax and credit.",
            None, None, None,
        ),
        "continue_successor": (
            "Pass eligible funds and supplies to the successor after settling applicable debt, tax and credit.",
            None, None, None,
        ),
    },
    _INSTITUTIONS: {
        "abandon_mission": ("Forfeit the mission reward", "Your active accepted mission", None, None),
        "cancel_mission": ("Forfeit the mission reward", "Your active accepted mission", None, None),
        "negotiate_mission": (
            "No payment to select an offered deadline term",
            None, "The mission can lose funding before you accept it.", None,
        ),
        "refuse_mission": ("Decline the offer and its reward", "A current funded mission offer", None, None),
        "cancel_teaching": (
            "Cancels the enrollment and releases any reserved tuition",
            None, None, None,
        ),
        "cancel_work_shift": (
            "Cancel the unfinished shift and forgo its completion pay",
            "Your active or interrupted shift",
            "Already elapsed time stays spent.",
            "Check the cancelled shift in work status.",
        ),
    },
}

_HARVEST_ACTIONS = {"fish", "forage", "harvest", "hunt", "trap"}
_NUMBER = r"[0-9]+(?:\.[0-9]+)?"
_GOODS_TERM = _NUMBER + r" [^\r\n]+"
_HARVEST_REQUIREMENTS = "Discovered local stock, permission and any required tools"


def _harvest_terms(details, option, action):
    details["prerequisites"] = _HARVEST_REQUIREMENTS
    details["next_step"] = "Review the amount. After harvesting, check your haul and the remaining stock."
    if details["cost"] != "Not quoted":
        return
    parts = option["label"].split(" · ")
    details["cost"] = "Receive stock from the site if enough remains. Quantity unavailable."
    if len(parts) != 3 or not re.fullmatch(r"[0-9]+ min", parts[2]):
        return
    if action == "harvest":
        goods = re.fullmatch(r"(" + _NUMBER + r") (.+)", parts[1])
        from world_engine.player_wilderness import HARVEST_METHODS
        if parts[0].lower() not in HARVEST_METHODS and parts[0].lower() != "harvest":
            return
        if goods is None:
            return
        qty, target = goods.groups()
        details["target"] = target
    else:
        prefix = action.capitalize() + " "
        if not parts[0].startswith(prefix) or not re.fullmatch(_NUMBER, parts[1]):
            return
        qty, target = parts[1], parts[0].removeprefix(prefix)
    unit = "unit" if qty == "1" else "units"
    details["cost"] = f"Receive {qty} {unit} of {target} from the site if enough stock remains."


def _social_attempt_terms(details, option):
    params = option["parameters"]
    details["prerequisites"] = "An available nearby person outside combat"
    details["risk"] = "The attempt can fail and can change the person's attitude toward you."
    if details["cost"] != "Not quoted":
        return
    if not params.get("offer_id") or params.get("approach") == "ask_directions":
        details["cost"] = _NO_DEBIT
        return
    label = option["label"]
    barter = re.fullmatch(r"Negotiate with .+ · (" + _GOODS_TERM + r") for (" + _GOODS_TERM + r")", label)
    loan = re.fullmatch(r"Borrow (" + _GOODS_TERM + r") from .+ · promise return within ([0-9]+ hours)", label)
    aid = re.fullmatch(r"Ask .+ for help · (" + _GOODS_TERM + r")", label)
    if (barter and params.get("approach") == "negotiate"
            and label.count(" for ") == 1 and label.count(" · ") == 1):
        details["cost"] = f"On agreement, give {barter[2]} and receive {barter[1]}"
        details["prerequisites"] = "A current barter offer and the requested goods in your inventory"
    elif loan and label.count(" from ") == 1 and label.count(" · ") == 1:
        details["cost"] = f"On agreement, receive {loan[1]} and promise to return it within {loan[2]}"
        details["risk"] = "Returning the goods late can affect the relationship."
        details["next_step"] = "Check whether the loan was granted and when it is due."
    elif label.startswith("Return "):
        details["cost"] = "Return the agreed goods from your inventory"
        details["next_step"] = "Check whether the promise was settled."
    elif aid and params.get("approach") == "request_help":
        details["cost"] = f"Receive {aid[1]} if the person agrees to help"
        details["next_step"] = "Check the response and how much you received."
    else:
        details["cost"] = "The selected offer may transfer goods. Check its terms for the amount."


def supplement(details, option):
    """Fill review gaps without taking terms from action parameters."""
    cap = option["capability"]
    params = option["parameters"]
    action = params.get("action") or params.get("operation")
    if cap == _WILDERNESS and action in _HARVEST_ACTIONS:
        _harvest_terms(details, option, action)
    elif cap == _SOCIAL and action == "attempt":
        _social_attempt_terms(details, option)
    elif cap == _INSTITUTIONS and action == "resume_work_shift" and details["cost"] == "Not quoted":
        if option["label"].startswith("Collect pay · "):
            details["cost"] = "Collect the wage already owed. Amount depends on the completed shift."
        elif option["label"].startswith("Resume shift · "):
            details["cost"] = "Work the remaining time toward the agreed wage. Payment is due on completion."
    else:
        terms = _TERMS.get(cap, {}).get(action)
        if terms is None:
            return
        cost, prerequisites, risk, next_step = terms
        if cost and details["cost"] == "Not quoted":
            details["cost"] = cost
        for field, text in (("prerequisites", prerequisites), ("risk", risk), ("next_step", next_step)):
            if text:
                details[field] = text
