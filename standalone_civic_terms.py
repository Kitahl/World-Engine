"""Player review for association, civic, command and business offers.

The menu supplies amounts. A selector can explain the commitment but cannot
turn a request field, a policy limit or a later payment into a current fee.
"""

import re


GROUP = "player.organizations.interact"
CIVIC = "player.organization_civic.interact"
OFFICE = "player.organization_office.interact"
COMMAND = "player.organization_warfare.interact"
BUSINESS = "player.business.interact"

# Cost, prerequisites, risk, next step. None leaves a provider quote intact.
# PlayerOrganizationKernel, including its separate objective and resource paths.
_GROUP = {
    "form": ("No founding fee or initial deposit", "A local home and fewer than three associations led",
             "The new association is public and starts without funds.",
             "Invite a local member or set contribution limits."),
    "join": ("No joining fee", "At the public association's home with a membership place available",
             "The last place may fill before you join.", "Review the group's rules and shared resources."),
    "invite": ("No invitation fee", "Leadership, a free place and a nearby eligible person outside combat",
               "They can decline after you spend the time. Repeat invitations can be blocked.",
               "Check their response and the active member count."),
    "leave": ("End membership without a withdrawal payment", "Active membership without leadership",
              "You lose access to member benefits.", "Check your remaining memberships."),
    "create_role": ("No fee to create the role", "Leadership and a new role in the association",
                    "Creating a role leaves it vacant.", "Choose a local member to hold the role."),
    "assign_role": ("No appointment fee", "Leadership, a vacant role and a local member",
                    "The member takes the role directly.", "Review objectives for the new role holder."),
    "set_rules": ("Record rules without collecting contributions", "Leadership of the association",
                  "The proposed rules replace the current rules.", "Check the rules and set resource limits separately."),
    "set_resource_policy": ("Set limits without moving money, goods or labor", "Leadership of the association",
                            "These limits restrict later contributions and grants.",
                            "Review the limits before offering a contribution or grant."),
    "step_down": ("Transfer leadership without a fee", "Leadership and a local member to succeed you",
                  "You give up control of the association.", "Check who now leads the association."),
    "disband": ("No dissolution fee or asset payout", "Leadership and no blocking assets, work or obligations",
                "This ends all memberships and closes the association.", "Check your remaining associations."),
    "delegate_objective": ("No immediate transfer. Later work may use group funds or goods.",
                           "Leadership, an eligible role holder and room for another objective",
                           "The work can remain pending.", "Check objective status and shared resources."),
    "withdraw_objective": ("Remove the objective without reclaiming funds", "Leadership and a withdrawable objective",
                           "Existing jobs or published missions can continue.",
                           "Check outstanding work and commitments separately."),
}

# CivicPolicyKernel, CivicProjectKernel and the state formation offers.
_CIVIC = {
    "petition": ("No filing fee. The amount is a restitution limit.", "A local bill open to your first petition",
                 "Filing alone does not change the law.", "Check whether the bill still needs signatures."),
    "campaign": ("Canvassing takes time only. The amount is a restitution limit.",
                 "Your petition needs signatures and an eligible resident has yet to sign",
                 "The resident or bill can become unavailable while you canvass.",
                 "Check the signature count and how many more are required."),
    "enact_law": ("No fee. The amount sets the restitution limit.", "Local office and required support for the bill",
                  "The new limit affects future judgments.", "Verify the local restitution limit."),
    "approve_project": (None, "Local government leadership, an eligible site and the quoted resources",
                        "The project can commit shared resources before the work is complete.",
                        "Check the project result and any outstanding work."),
    "accept_dependency": (None, "Office, a pending proposal and enough treasury funds for tribute",
                          "Your polity becomes dependent and pays immediately.",
                          "Check the tribute payment and the dependency end date."),
    "establish_state": (None, "Office, a willing founding faction and sufficient sponsor funds",
                        "Your polity funds another government.", "Check your polity's funds and the new government."),
    "recognize_rivalry": ("No recognition fee", "Office and an active public grievance against an eligible polity",
                          "Rivalry can raise tension and block dependency.",
                          "Check the new relationship and tension between the polities."),
}

# Command changes configure the scope. Only an order executes a candidate.
_COMMAND = {
    "take_command": ("No order or payment", "Command authority over an autonomous military policy",
                     "You take responsibility for choosing orders.", "Review your forces and available orders."),
    "release_command": ("No order or payment", "A military policy under your command",
                        "The force can act autonomously again.", "Check command mode and monitor the force."),
    "issue_order": (None, "Direct command and a current order with the required resources",
                    "The order can commit forces and consume shared supplies.",
                    "Check the force, supplies and any remaining travel or upkeep."),
}

# PlayerBusinessKernel controls are distinct from scheduled work and settlement.
_BUSINESS = {
    "operate": (None, "An active local business you control with available inputs",
                "Production can stall if supplies run out.", "Check completed batches and remaining stock."),
    "purchase": (None, "A current local sale offer and enough funds to buy the business",
                 "The price or seller can change.", "Verify ownership and check operating costs."),
    "pause": ("Suspend production without a fee", "Control of the local business",
              "Paused production stops making new stock.", "Check stock and resume when ready."),
    "resume": ("No restart fee. Later production can consume inputs.", "Control of a business eligible to restart",
               "Running costs can resume too.", "Check inputs and upcoming operating costs."),
    "disable_lifecycle": ("Stop future overhead charges", "Control of a solvent business with no overdue periods",
                          "Disabling overhead does not cancel payroll.", "Check operating status and worker wages."),
    "post_vacancy": (None, "A workshop you control with an open posting slot and funds for the wage",
                     "Posting does not guarantee a worker.", "Check the vacancy and funds for future wages."),
    "close_vacancy": ("Close recruitment without a wage payment", "An open vacancy at a workshop you control",
                      "The job will stop accepting workers.", "Check vacancies and staffing."),
}

_TERMS = {GROUP: _GROUP, CIVIC: _CIVIC, COMMAND: _COMMAND, BUSINESS: _BUSINESS}
_NUMBER = r"[0-9]+(?:\.[0-9]+)?(?:e[+-]?[0-9]+)?"
_AMOUNT = _NUMBER + r" [\w.:-]+"
_PAYMENT = r"(?:Your polity|The other polity) owes " + _AMOUNT + r" by \d{4}-\d{2}-\d{2}"


def _business_terms(action, parts, params):
    if action == "set_market_prices":
        if (len(parts) == 4 and parts[0] in ("Raise prices", "Lower prices")
                and re.fullmatch(r"customers pay " + _NUMBER + "×", parts[2])
                and re.fullmatch(r"shop pays " + _NUMBER + "×", parts[3])):
            return ("Future trades · " + " · ".join(parts[2:]), "Control of the local market",
                    "These rates affect what customers and the shop pay.", "Check a fresh buy and sell quote.")
    elif action == "set_service_terms":
        change = re.fullmatch(r"(?:Raise|Lower) lodging price to (" + _AMOUNT + ")", parts[0])
        if change or parts[0] in ("Close reservations", "Open reservations"):
            cost = ("Future stays · " + change[1] if change else
                    "Stop new bookings without a fee" if parts[0] == "Close reservations" else
                    "Allow bookings at the current rate without a reopening fee")
            return (cost, "Control of the local lodging service", "Existing reservations can still occupy beds.",
                    "Check the booking rate and available beds.")
    elif action == "set_supply_agreement" and type(params.get("enabled")) is bool:
        if params["enabled"]:
            return ("Later restocking can spend your funds and move goods.", "A supply agreement for your market",
                    "A shortage of funds or stock can delay delivery.", "Check the next reorder and shipment.")
        return ("Pause future orders without a fee", "A supply agreement for your market",
                "Stock can run out while orders are paused.", "Check stock and any shipment already in transit.")
    return _BUSINESS.get(action)


def _negotiation(parts):
    # CivicPolicyKernel._treaty_summary specifies both debtor and due date.
    role = "Office and a pending agreement addressed to your polity"
    if parts[0].startswith("Reject agreement with "):
        return ("Decline the proposed commitments", role, "Rejection closes this offer.", "Check the proposal status.")
    if len(parts) < 2:
        return None
    summary = " · ".join(parts[1:])
    if parts[0].startswith("Counter agreement with "):
        proposal = summary.removeprefix("Move the payment deadlines back one day. ")
        if proposal != summary and all(re.fullmatch(_PAYMENT, term) for term in proposal.split(". ")):
            return ("Propose without paying now · " + proposal, role, "The other polity can refuse.",
                    "Check the revised deadlines and wait for a response.")
    if parts[0].startswith("Accept agreement with "):
        if all(re.fullmatch(_PAYMENT, term) for term in summary.split(". ")):
            return ("Future payments · " + summary, role, "Acceptance creates payment obligations.",
                    "Check which polity owes each payment and when it falls due.")
        if summary.startswith(("Permanent transfer of territorial control over ", "End the current war ",
                               "Members of your polity may enter ", "Neither polity can declare war ")):
            return ("No payment · " + summary, role, "Acceptance binds your polity to these terms.",
                    "Check the agreement and your polity's rights after acceptance.")


def _legacy_order_commitments(parts):
    # Earlier menus included identifiers before the cost and used single-token units.
    amounts = []
    for term in parts[5:]:
        if (re.fullmatch(_AMOUNT, term) or re.fullmatch(_NUMBER + " carried supplies", term)
                or re.fullmatch("daily upkeep " + _AMOUNT + " and " + _AMOUNT, term)):
            amounts.append(term)
    return " · ".join(amounts)


def supplement(details, option):
    """Add operation terms before explicit provider review fields take precedence."""
    cap, params = option["capability"], option["parameters"]
    action = params.get("action")
    if cap not in _TERMS and cap != OFFICE:
        return
    parts = option["label"].split(" · ")
    terms = _TERMS.get(cap, {}).get(action)
    if cap == BUSINESS:
        if action == "dispatch_commission" and details["cost"] == "Not quoted":
            details["cost"] = "Send the finished goods as freight. Pay the remaining balance at pickup."
        terms = _business_terms(action, parts, params)
    elif cap == CIVIC and action == "negotiate":
        terms = _negotiation(parts)
    elif cap == CIVIC and action in ("donate_item", "donate_money"):
        if (option.get("price") is None and
                re.fullmatch(r"Donate " + _NUMBER + r" .+ from .+ to the settlement", option["label"])):
            details.update(cost=option["label"], prerequisites="Leadership and available association resources at home",
                           risk="The association gives up these resources.",
                           next_step="Check the association's remaining stock and the settlement's receipt.")
    elif cap == OFFICE and action == "respond" and params.get("response") in ("accept", "refuse"):
        accept = params["response"] == "accept"
        terms = ("Take office without a fee" if accept else "Decline the office without a fee",
                 "A current office offer addressed to you",
                 "The office changes hands." if accept else "Refusal closes this offer.",
                 "Check your new role and available decisions." if accept else "Review remaining office offers.")
    elif cap == COMMAND and terms:
        commitments = ""
        if len(parts) >= 3 and re.fullmatch(r"Command [0-9]+", parts[1]):
            target, delimiter, resources = option["label"].rpartition(" · Resources · ")
            if action == "issue_order" and delimiter and re.match(_NUMBER + " ", resources):
                details["target"] = target
                commitments = resources
        else:
            details["target"] = " · ".join(parts[:2]) if len(parts) >= 3 else parts[0]
            if action == "issue_order":
                commitments = _legacy_order_commitments(parts)
        if commitments:
            details["cost"] += " Quoted resources · " + commitments
    if terms:
        cost, requirement, risk, next_step = terms
        if cost and details["cost"] == "Not quoted":
            details["cost"] = cost
        details.update(prerequisites=requirement, risk=risk, next_step=next_step)
