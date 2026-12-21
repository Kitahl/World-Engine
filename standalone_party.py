"""Build Desktop choices for locally visible, actor-owned companions."""

from world_engine.player_companions import PlayerCompanionError, PlayerCompanionKernel


def encounter_options(engine, cid, aid, location, people, fights):
    """Use the same consent, attack ownership and escape checks as the engine."""
    from hashlib import sha256
    from world_engine.npc_combat import NpcCombatKernel
    kernel = PlayerCompanionKernel(engine)
    choices = []
    with engine._db() as db:
        if fights:
            for fight in sorted(fights):
                combat = engine._get_combat_db(db, cid, fight)
                try:
                    party = kernel.public_combat_party_db(db, cid, aid, combat)
                except PlayerCompanionError:
                    continue
                if engine._public_combat_terminal_db(db, cid, combat, party):
                    disposition = "resolved"
                elif engine._public_withdraw_available_db(db, cid, combat, party, aid):
                    disposition = "withdraw"
                else:
                    continue
                choices.append({"label": "Withdraw" if disposition == "withdraw" else "Close resolved combat",
                                "capability": "combat.end", "parameters": dict(combat_id=fight, disposition=disposition)})
            return choices

        companions = {r[0] for r in db.execute(
            """SELECT npc_id FROM player_companion_contracts WHERE campaign_id=? AND character_id=?
               AND status IN ('active','paused')""", (cid, aid))}
        npc = NpcCombatKernel(engine)
        foes = [p for p in people if p["id"] not in companions
                and npc._candidates_db(db, cid, p["id"])]
        revision = db.execute("SELECT revision FROM campaigns WHERE id=?", (cid,)).fetchone()[0]
        for group in [[p] for p in foes] + ([foes[:8]] if len(foes) > 1 else []):
            participants = [dict(kind="character", id=aid)] + [dict(kind="npc", id=p["id"]) for p in group]
            identity = repr((cid, aid, revision, [p["id"] for p in group])).encode()
            choices.append({"label": "Start combat against " + ", ".join(p["name"] for p in group),
                            "capability": "combat.start",
                            "parameters": dict(combat_id="fight_" + sha256(identity).hexdigest()[:20],
                                               location=location, participants=participants)})
    return choices


def party_options(engine, cid, aid, people):
    """Return current companion choices without applying any actions."""
    names = {person["id"]: person["name"] for person in people}
    kernel = PlayerCompanionKernel(engine)
    try:
        status = kernel.status_for_actor(cid, aid)
    except (PlayerCompanionError, PermissionError):
        return []

    companions = [
        contract for contract in status["companions"] if contract["npc_id"] in names
    ]
    choices = [option for option in status.get("logistics_actions", [])
               if option["parameters"]["npc_id"] in names]
    if companions or status.get("recent_withdrawals") or status.get("recent_breaches"):
        choices.append({"label": "Party · agreements, loyalty and supplies",
                        "capability": "player.companions.interact", "parameters": {"action": "status"}})
    if not companions:
        return choices

    with engine._db() as db:
        def add(label, action, npc_id, **details):
            try:
                parameters = kernel.validate_references_db(
                    db, cid, aid, {"action": action, "npc_id": npc_id, **details},
                )
            except (PlayerCompanionError, PermissionError):
                return
            choices.append({
                "label": label,
                "capability": "player.companions.interact",
                "parameters": parameters,
            })

        for contract in companions:
            npc_id = contract["npc_id"]
            name = names[npc_id]
            if contract.get("duty_job_id"):
                add(f"End duty · {name}", "end_duty", npc_id)
            elif contract["status"] == "active":
                add(f"Check available duties · {name}", "duty_options", npc_id)
                try:
                    duties = kernel.duty_options_for_actor(cid, aid, npc_id)["offers"]
                except (PlayerCompanionError, PermissionError):
                    duties = []
                for duty in duties:
                    pay = duty["payment"]
                    workplace = duty.get("business_producer_id")
                    add(
                        f"Assign {name} · {duty['title']} · {duty['shift_minutes']} min"
                        f" · {pay['amount']:g} {pay['currency_key']}" + (f" · {workplace}" if workplace else ""),
                        "accept_duty", npc_id, job_id=duty["job_id"],
                    )

            add(f"Accept combat role · {name}", "accept_combat_role", npc_id)
            add(f"End combat role · {name}", "end_combat_role", npc_id)
            add(f"Dismiss {name}", "dismiss", npc_id)
    return choices
