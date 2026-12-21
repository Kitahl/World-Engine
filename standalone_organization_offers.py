"""Desktop choices for public, player-founded associations. Discovery is read-only."""

from world_engine.action_contracts import validate_action
from world_engine.economy import EconomyKernel
from world_engine.player_organizations import MAX_GROUP_MEMBERS, PlayerOrganizationKernel
from world_engine.public_visibility import PERSON_STATS_SQL, public_visibility_sql


GROUP = "player.organizations.interact"


def organization_receipt(summary, detail, result):
    """Summarize public ledger fields without exposing members' private state."""
    if not isinstance(result, dict):
        return summary
    action = result.get("action")
    if action == "options":
        groups = result.get("organizations", [])
        detail["organizations"] = [
            {"name": g["name"][:120], "leader": g["leader"], "member_count": g["member_count"]}
            for g in groups[:24]]
        return "Your associations · " + (", ".join(g["name"] for g in detail["organizations"]) or "none")
    if action == "form" and result.get("organization"):
        detail["name"] = result["organization"]["name"][:120]
        return f"Founded {detail['name']}. You can invite local people to join."
    if action == "invite" and type(result.get("accepted")) is bool:
        detail["accepted"] = result["accepted"]
        if result["accepted"]:
            return "Invitation accepted. Check your association's members."
        return "Invitation declined. You can ask again on another day."
    if action == "members":
        # Membership alone does not prove the visibility of a particular NPC.
        members = result.get("members", [])
        detail["member_count"] = (result.get("organization") or {}).get("member_count", len(members))
        if detail["member_count"] != len(members):
            return f"Active members · {detail['member_count']}."
        detail["character_count"] = sum(m["actor_kind"] == "character" for m in members)
        return (f"Active members · {len(members)}. Player characters · {detail['character_count']}. "
                f"NPCs · {len(members) - detail['character_count']}.")
    if action == "resource_status":
        resources = result.get("resources", {})
        detail["available_labor_minutes"] = resources.get("available_labor_minutes", 0)
        detail["treasury"] = [{"amount": r["amount"], "currency_key": r["currency_key"]}
                              for r in resources.get("treasury", [])[:24]]
        funds = ", ".join(f"{r['amount']:g} {r['currency_key']}" for r in detail["treasury"])
        return f"Shared funds · {funds or 'none'}. Labor available · {detail['available_labor_minutes']:g} min."
    if action == "supply_status":
        targets = result.get("targets", [])
        detail["targets"] = [{k: t[k] for k in ("target_id", "enabled", "location_id", "item_id", "blocker")}
                             for t in targets[:24]]
        lines = [f"{t['item_id']} at {t['location_id']} · {'active' if t['enabled'] else 'paused'}"
                 for t in detail["targets"]]
        return "Supply targets · " + ("\n".join(lines) or "none")
    if action == "objective_options":
        detail["options"] = [{"description": option["description"][:200]}
                             for option in result.get("options", [])[:24]]
        return "Available objectives · " + (" ".join(o["description"] for o in detail["options"]) or "none")
    if action == "objective_status":
        detail["objectives"] = [{k: o[k] for k in ("role_id", "objective_kind", "scheduler_status")}
                                for o in result.get("objectives", [])[:24]]
        titles = [f"{o['role_id']} · {o['objective_kind']} · {o['scheduler_status']}".replace("_", " ")
                  for o in detail["objectives"]]
        return "Delegated objectives · " + ("\n".join(titles) or "none")
    for key in ("organization_balance", "organization_qty", "available_labor_minutes"):
        if type(result.get(key)) in (int, float):
            detail[key] = result[key]
            unit = result.get("currency_key") or result.get("item_id") or "min of labor"
            return f"{summary} Shared amount now available · {result[key]:g} {unit}."
    return summary


def visible_goods(db, cid, kind, owner):
    return db.execute(
        f"""SELECT i.item_id,d.name,i.qty FROM inventories i JOIN item_defs d
           ON d.campaign_id=i.campaign_id AND d.id=i.item_id
           WHERE i.campaign_id=? AND i.owner_kind=? AND i.owner_id=? AND i.qty>0
           AND {public_visibility_sql('d.metadata_json')} AND {public_visibility_sql('i.metadata_json')}
           AND json_type(d.metadata_json,'$.private') IS NOT 'true'
           AND json_type(i.metadata_json,'$.private') IS NOT 'true'
           ORDER BY d.name,i.item_id""", (cid, kind, owner))


def _resources(kernel, db, cid, aid, group, members, add):
    fid = group["faction_id"]
    status = kernel._resource_status_db(db, cid, fid, aid)
    policy = status["policy"]
    if not policy:
        if group["leader"]:
            add("Set limits · contributions and grants up to 1 gp or 1 item each · labor up to 30 min",
                "set_resource_policy", currency_key="gp", max_money_contribution=1,
                max_item_contribution_qty=1, max_labor_minutes=30, max_money_benefit=1,
                max_item_benefit_qty=1)
        return

    currency = policy["currency_key"]
    minutes = min(30, int(policy["max_labor_minutes"]))
    if minutes:
        add(f"Contribute {minutes} min of labor", "contribute_labor", minutes=minutes, review={
            "cost": f"{minutes} min of your labor",
            "prerequisites": "Active membership and enough room under the labor limit",
            "risk": "The contribution uses your available time.",
            "next_step": "Check the association's recorded labor.",
        })

    def transfers(kind, owner, recipients, limit):
        def terms(label):
            contribution = kind == "character"
            return {
                "cost": ("From your stock · " if contribution else "From the association's stock · ") + label,
                "prerequisites": "Enough available stock and room under the current transfer limit",
                "risk": "The source loses access to what it transfers.",
                "next_step": "Check the source and recipient balances after the transfer.",
            }

        amount = min(1.0, policy[f"max_money_{limit}"],
                     EconomyKernel(kernel.e)._balance_db(db, cid, kind, owner, currency))
        if amount > 0:
            label = f"{amount:g} {currency}"
            for verb, suffix, params in recipients:
                add(f"{verb.capitalize()} {label}{suffix}", verb + "_money",
                    currency_key=currency, amount=amount, review=terms(label), **params)
        for stock in visible_goods(db, cid, kind, owner):
            item = stock["item_id"]
            try:
                kernel.organizations._assert_fungible_item_db(db, cid, item)
            except (KeyError, ValueError):
                continue
            qty = min(1.0, policy[f"max_item_{limit}_qty"], stock["qty"])
            label = f"{qty:g} {stock['name']}"
            for verb, suffix, params in recipients:
                add(f"{verb.capitalize()} {label}{suffix}", verb + "_item",
                    item_id=item, qty=qty, review=terms(label), **params)

    transfers("character", aid, [("contribute", "", {})], "contribution")
    if group["leader"]:
        recipients = [("grant", f" to {m['name']}", {"member_id": m["actor_id"]})
                      for m in members if m["actor_kind"] == "character" and m["actor_id"] != aid]
        if recipients:
            transfers("faction", fid, recipients, "benefit")


def _supply(kernel, db, cid, aid, fid, add):
    add("Review supply targets", "supply_status")
    for target in kernel._supply_status_db(db, cid, fid, aid)["targets"]:
        # The logistics kernel locks the target until any linked shipment arrives.
        if db.execute(
            """SELECT 1 FROM item_logistics_orders o LEFT JOIN economy_shipments s
               ON s.campaign_id=o.campaign_id AND s.id=o.shipment_id
               WHERE o.campaign_id=? AND o.target_id=?
               AND (o.status='in_transit' OR s.status='in_transit')""", (cid, target["target_id"])
        ).fetchone():
            continue
        names = db.execute(
            f"""SELECT d.name AS item_name,l.name AS location_name
                FROM item_defs d JOIN locations l ON l.campaign_id=d.campaign_id
                WHERE d.campaign_id=? AND d.id=? AND l.id=?
                  AND {public_visibility_sql('d.metadata_json')}
                  AND {public_visibility_sql('l.state_json')}
                  AND json_type(d.metadata_json,'$.private') IS NOT 'true'
                  AND json_type(l.state_json,'$.private') IS NOT 'true'""",
            (cid, target["item_id"], target["location_id"]),
        ).fetchone()
        subject = f"{names['item_name']} at {names['location_name']}" if names else "this supply target"
        verb = "Pause" if target["enabled"] else "Resume"
        add(f"{verb} supply of {subject}"
            f" · every {target['schedule']['cadence_hours']} hours",
            "supply_pause" if target["enabled"] else "supply_resume", target_id=target["target_id"], review={
                "prerequisites": "Association leadership and a supply target without goods in transit",
                "cost": "Changes the schedule. Later procurement can use funds and goods.",
                "risk": "Pausing stops future runs. Resuming does not guarantee available goods.",
                "next_step": "Check the supply schedule and any blockers.",
            })


def _leadership(kernel, db, cid, aid, group, members, people, add):
    fid = group["faction_id"]
    _, scope = kernel._require_leader_db(db, cid, fid, aid)
    if not scope.get("rules"):
        rule = "Members decide for themselves whether to contribute."
        add(f"Adopt group rule · {rule}", "set_rules", rules=[rule])
    if not kernel._collateral_blockers_db(db, cid, fid):
        add("Disband the association and end all memberships", "disband")
    npc_members = {m["actor_id"] for m in members if m["actor_kind"] == "npc"}
    for npc, name in people.items():
        if npc in npc_members:
            add(f"Step down and transfer leadership to {name}", "step_down", npc_id=npc)
        elif (group["member_count"] < MAX_GROUP_MEMBERS
              and not kernel._cooldown_db(db, cid, fid, npc)[0]):
            add(f"Invite {name} to join · they may decline", "invite", npc_id=npc)

    roles = db.execute(
        """SELECT id,title,holder_kind,holder_id FROM organization_roles
           WHERE campaign_id=? AND faction_id=? AND id!='founder' ORDER BY id""", (cid, fid)
    ).fetchall()
    if not any(role["id"] == "steward" for role in roles):
        add("Create a Steward role · rank 0 · succession disabled", "create_role",
            role_id="steward", title="Steward", rank=0, succession_enabled=False)

    objectives = kernel._objective_status_db(db, cid, fid, aid)["objectives"]
    for role in roles:
        rid, title = role["id"], role["title"]
        if not role["holder_kind"]:
            for npc, name in people.items():
                if npc in npc_members:
                    add(f"Assign {name} as {title}", "assign_role", role_id=rid, npc_id=npc)
        add(f"Review objectives available to the {title}", "objective_options", role_id=rid)
        active = [obj for obj in objectives if obj["role_id"] == rid]
        for obj in active:
            kind = obj["objective_kind"].replace("_", " ")
            add(f"Withdraw objective for the {title} · {kind}", "withdraw_objective",
                objective_id=obj["objective_id"])
        if role["holder_kind"] != "npc":
            continue
        choices = kernel._objective_options_db(db, cid, fid, rid, aid)
        if len(objectives) >= choices["maximum_objectives"]:
            continue
        for goal in choices["options"]:
            if any(obj["objective_kind"] == goal["objective_kind"] for obj in active):
                continue
            add(f"Delegate to the {title} · {goal['description']}", "delegate_objective",
                role_id=rid, objective_option_id=goal["objective_option_id"])


def organization_options(engine, db, cid, aid, location_id, context):
    if not context:
        return []
    options = list(context["gatherings"]["actions"])
    kernel = PlayerOrganizationKernel(engine)

    def offer(label, action, *, review=None, **fields):
        try:
            params = validate_action(GROUP, {"action": action, **fields})
            kernel.validate_references_db(db, cid, aid, params)
        except (ValueError, PermissionError, KeyError):
            return
        option = {"label": label, "capability": GROUP, "parameters": params}
        if review:
            option["review"] = review
        options.append(option)

    if context["formation"]["available"]:
        names = {g["name"] for g in context["organizations"]}
        name = "Mutual Aid Circle"
        number = 2
        while name in names:
            name = f"Mutual Aid Circle {number}"
            number += 1
        purpose = "Help local members share supplies and work."
        offer(f"Form {name} · {purpose}", "form", name=name, purpose=purpose)

    # The provider lists memberships only. Its join resolver verifies the public
    # association marker, current location and absence of an active membership.
    for group in db.execute(
        """SELECT p.faction_id,f.name FROM organization_profiles p JOIN factions f
           ON f.campaign_id=p.campaign_id AND f.id=p.faction_id
           WHERE p.campaign_id=? AND p.status='active' AND p.visibility='public'
           AND p.kind='informal_association' ORDER BY f.name,p.faction_id""", (cid,)):
        fid = group["faction_id"]
        if kernel._member_count_db(db, cid, fid) < MAX_GROUP_MEMBERS:
            offer(f"Join {group['name']}", "join", faction_id=fid)

    people = {}
    if any(g["leader"] for g in context["organizations"]):
        # Include visible people beyond the provider's compact first 50.
        people = {r["id"]: r["name"] for r in db.execute(
            f"""SELECT id,name FROM npcs WHERE campaign_id=? AND location=? AND status='alive'
                AND hp>0 AND {PERSON_STATS_SQL} AND {public_visibility_sql('stats_json')}
                ORDER BY name,id""", (cid, location_id))}

    for group in context["organizations"]:
        fid = group["faction_id"]

        def add(label, action, **fields):
            offer(f"{label} · {group['name']}", action, faction_id=fid, **fields)

        try:
            members = kernel._members_db(db, cid, fid, aid)["members"]
            add("Count active members", "members")
            add("Review shared resources", "resource_status")
            add("Check delegated objectives", "objective_status")
            if not group["leader"]:
                add("Leave the association", "leave")
            _resources(kernel, db, cid, aid, group, members, add)
            if group["leader"]:
                _supply(kernel, db, cid, aid, fid, add)
                _leadership(kernel, db, cid, aid, group, members, people, add)
        except (ValueError, PermissionError, KeyError):
            # A stale membership must not hide unrelated associations.
            continue
    return options
