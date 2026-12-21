"""Desktop choices for one legal grid step on the controlled actor's turn."""

from world_engine.rules import RulesKernel


def combat_move_offers(engine, db, cid, actor, fights):
    choices = []
    aid = actor["id"]
    rules = RulesKernel(engine)
    for fight in fights:
        combat = engine._get_combat_db(db, cid, fight)
        turn = combat.get("current_turn") or {}
        if combat["location"] != actor["location"] or (turn.get("kind"), turn.get("id")) != ("character", aid):
            continue
        position = next((p for p in combat["positions"] if (p["actor_kind"], p["actor_id"]) == ("character", aid)), None)
        if position is None:
            continue
        state = db.execute(
            """SELECT movement_remaining FROM rule_turn_state WHERE campaign_id=? AND combat_id=?
               AND actor_kind='character' AND actor_id=?""", (cid, fight, aid),
        ).fetchone()
        remaining = (state["movement_remaining"] if state else
                     rules._profile_db(db, cid, "character", aid)["movement_cells"])
        occupied = {(p["x"], p["y"]) for p in combat["positions"]}
        terrain = {(p["x"], p["y"]): p for p in combat["terrain"]}
        for y in range(max(0, position["y"] - 1), min(combat["grid_height"], position["y"] + 2)):
            for x in range(max(0, position["x"] - 1), min(combat["grid_width"], position["x"] + 2)):
                cell = terrain.get((x, y), {})
                cost = 2 if cell.get("difficult") else 1
                if (x, y) in occupied or cell.get("blocks_los") or cost > remaining:
                    continue
                choices.append({
                    "label": f"Move on combat grid to ({x}, {y}) · {cost} movement · {remaining} available",
                    "capability": "rules.generic",
                    "parameters": {"operation": "move", "payload": {"combat_id": fight, "path": [{"x": x, "y": y}]}},
                })
    return choices
