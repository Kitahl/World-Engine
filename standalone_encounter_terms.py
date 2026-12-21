"""Present the costs and consequences of encounter actions."""

import re


_NO_DEBIT = "No direct item or coin cost"
_COMBAT = {
    "combat.start": (
        _NO_DEBIT, "Your character and eligible local opponents",
        "Entering combat puts your character and participating companions at risk of injury.",
        "Check initiative, positions and whose turn it is.",
    ),
    "combat.next": (
        "Ends your current turn if it is yours. Other participants can spend their own actions and resources.",
        "An active local encounter that includes your character",
        "Automatic responses may injure participants. A character at 0 HP may roll a death save.",
        "Check the turn, responses and your character's condition.",
    ),
}
_ENVIRONMENT = {
    "ignite": (
        "A reachable local target outside combat and a compatible ignition source",
        "Wetness or material can prevent ignition. A fire that takes hold may spread.",
        "Inspect the feature to confirm whether it is burning, then check nearby tiles.",
    ),
    "douse": (
        "A reachable local target outside combat and a compatible water source",
        "Water wets the target. Some fire can remain.",
        "Inspect the target's wetness and remaining fire.",
    ),
    "extinguish": (
        "A reachable local target outside combat and a compatible extinguishing source",
        "A strong fire can stay active after the attempt.",
        "Inspect the target to check whether any fire remains.",
    ),
}


def _apply(details, cost, prerequisites, risk, next_step):
    if cost and details["cost"] == "Not quoted":
        details["cost"] = cost
    details.update(prerequisites=prerequisites, risk=risk, next_step=next_step)


def _combat_end(details, option):
    disposition = option["parameters"].get("disposition", "resolved")
    if disposition == "withdraw":
        _apply(
            details, _NO_DEBIT,
            "Your turn, a position at the grid edge and no adjacent capable opponent",
            "Withdrawal can leave active opponents in the area.",
            "Check your position and health before choosing another action.",
        )
    elif disposition == "resolved":
        _apply(
            details, _NO_DEBIT,
            "An active encounter involving your character with a terminal combat outcome",
            "Closing the encounter ends effects that expire when combat ends.",
            "Check your condition and the updated scene.",
        )


def _activity_terms(details, option):
    parts = option["label"].split(" · ")
    # A name can contain the exact punctuation of a cost. Only provider
    # review metadata can replace this estimate in choice_details.
    if option.get("review") and parts[0].startswith("Use ") and parts[0].endswith(" on yourself"):
        details["target"] = parts[0].removeprefix("Use ").removesuffix(" on yourself") + " · yourself"
    cost = "Uses any resources required by the ability. Exact amounts unavailable."
    in_combat = bool((option["parameters"].get("payload") or {}).get("combat_id"))
    if in_combat:
        cost += " Combat action use depends on the ability's activation."
    _apply(
        details, cost,
        "A granted, enabled ability, eligible targets and any required resources",
        "A reaction can cancel the ability after its resources or combat action are spent.",
        "Check the receipt for resources spent and effects applied.",
    )


def _environment_terms(details, option, action):
    prerequisites, risk, next_step = _ENVIRONMENT[action]
    # The environment menu supplies both visible names. Ignore source keys and
    # strengths in the request, and keep variants without that label structure.
    parts = option["label"].split(" · ")
    prefix = action.capitalize() + " "
    if len(parts) == 3 and parts[0].startswith(prefix) and re.fullmatch(r"[0-9]+ min", parts[2]):
        tile_source = re.fullmatch(r"(.+? \(-?[0-9]+, -?[0-9]+, -?[0-9]+\)) with (.+)", parts[1])
        if tile_source:
            location, source = tile_source.groups()
            details["target"] = parts[0].removeprefix(prefix) + " · " + location
            prerequisites += f" ({source})"
    _apply(details, _NO_DEBIT, prerequisites, risk, next_step)


def supplement(details, option):
    """Fill encounter review details before the provider's review overrides."""
    cap = option["capability"]
    params = option["parameters"]
    action = params.get("operation") or params.get("action")
    if cap in _COMBAT:
        _apply(details, *_COMBAT[cap])
    elif cap == "combat.end":
        _combat_end(details, option)
    elif cap == "rules.generic" and action == "resolve_activity":
        _activity_terms(details, option)
    elif cap == "rules.generic" and action == "death_save":
        _apply(
            details, _NO_DEBIT,
            "Your character is alive and unstable at 0 HP outside combat",
            "Failed saves can lead to death.",
            "Check the roll and updated condition.",
        )
    elif cap == "rules.check":
        _apply(
            details, _NO_DEBIT,
            "An authorized ability or skill check for your character",
            "The roll can fail.",
            "Read the roll result before deciding what to try.",
        )
    elif cap == "agency.affordance.execute":
        # The actor-scoped quote admits only the investigation profile, which
        # has no resource costs. Absence of a quote conveys no charge estimate.
        minutes = option.get("duration_minutes")
        if type(minutes) is int and minutes >= 0:
            _apply(
                details, _NO_DEBIT,
                "A current local investigation offer for your character",
                "The offer can become unavailable as the scene changes.",
                "Check the investigation result for local services and markets.",
            )
    elif cap == "environment.interact" and action in _ENVIRONMENT:
        _environment_terms(details, option, action)
