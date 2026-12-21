"""Title to part of a stack, locker expiry, and public condition disclosures."""

from datetime import datetime, timedelta

from .economy import EconomyKernel
from .public_visibility import is_publicly_visible, public_visibility_sql


def held_quantity_db(db, cid, kind, owner, item):
    # A hold protects someone's title within existing stock, never a second inventory.
    column, state = ("character_id", "stolen") if kind == "character" else ("npc_id", "borrowed")
    return db.execute(
        f"SELECT COALESCE(SUM(qty),0) FROM player_property_holds WHERE campaign_id=? AND {column}=? AND item_id=? AND state=?",
        (cid, owner, item, state),
    ).fetchone()[0]


def hold_db(engine, db, cid, aid, npc, item, state, qty):
    from .player_possessions import PlayerPossessionKernel
    db.execute(
        """INSERT INTO player_property_holds VALUES (?,?,?,?,?,?)
           ON CONFLICT(campaign_id,character_id,npc_id,item_id,state) DO UPDATE SET qty=qty+excluded.qty""",
        (cid, aid, npc, item, state, qty),
    )
    stolen = state == "stolen"
    PlayerPossessionKernel(engine)._provenance_db(
        db, cid, holder_kind="character" if stolen else "npc", holder_id=aid if stolen else npc,
        item_id=item, event_kind=state, state=state, owner_kind="npc" if stolen else "character",
        owner_id=npc if stolen else aid, terms={"qty": qty},
    )


def validate_handover_db(engine, db, cid, aid, params):
    npc, item, action = params["npc_id"], params["item_id"], params["action"]
    qty = params.get("qty", 1)
    definition = db.execute("SELECT metadata_json FROM item_defs WHERE campaign_id=? AND id=?", (cid, item)).fetchone()
    if not definition or not is_publicly_visible(engine._loads(definition[0])):
        raise KeyError("property unavailable")
    if action == "lend":
        row = db.execute("SELECT stats_json FROM npcs WHERE campaign_id=? AND id=?", (cid, npc)).fetchone()
        accepted = engine._loads(row[0]).get("property_borrow_items")
        stock = EconomyKernel(engine)._inventory_qty_db(db, cid, "character", aid, item)
        if not isinstance(accepted, list) or item not in accepted or stock < qty + held_quantity_db(db, cid, "character", aid, item):
            raise KeyError("property unavailable")
    else:
        state = "borrowed" if action == "reclaim" else "stolen"
        if not db.execute(
            """SELECT 1 FROM player_property_holds WHERE campaign_id=? AND character_id=?
               AND npc_id=? AND item_id=? AND state=? AND qty>=?""", (cid, aid, npc, item, state, qty)
        ).fetchone():
            raise KeyError("property unavailable")


def handover_db(kernel, db, cid, aid, action, npc, item, qty):
    actor, other = ("character", aid), ("npc", npc)
    source, destination = (other, actor) if action == "reclaim" else (actor, other)
    if action != "lend":
        state = "borrowed" if action == "reclaim" else "stolen"
        updated = db.execute(
            """UPDATE player_property_holds SET qty=qty-? WHERE campaign_id=? AND character_id=?
               AND npc_id=? AND item_id=? AND state=? AND qty>=?""", (qty, cid, aid, npc, item, state, qty)
        ).rowcount
        if not updated:
            raise ValueError("property unavailable")
    kernel._transfer_db(db, cid, *source, *destination, item, qty)
    if action == "lend":
        hold_db(kernel.e, db, cid, aid, npc, item, "borrowed", qty)
    else:
        kernel._provenance_db(
            db, cid, holder_kind=destination[0], holder_id=destination[1], item_id=item, event_kind=action,
            state="owned", owner_kind=destination[0], owner_id=destination[1], terms={"qty": qty},
        )
    return {"npc_id": npc, "item_id": item, "qty": qty, "state": "borrowed" if action == "lend" else "owned"}


def storage_clock_db(engine, db, cid, site, item, action):
    key = (cid, site, item)
    if action == "retrieve":
        if not EconomyKernel(engine)._inventory_qty_db(db, cid, "location", site, item):
            db.execute("DELETE FROM player_property_expiry WHERE campaign_id=? AND storage_id=? AND item_id=?", key)
        return {}
    metadata = db.execute("SELECT metadata_json FROM item_defs WHERE campaign_id=? AND id=?", (cid, item)).fetchone()
    life = engine._loads(metadata[0]).get("storage_life_minutes")
    if type(life) is not int or not 1 <= life <= 525600:
        return {}
    now = db.execute("SELECT world_time FROM campaigns WHERE id=?", (cid,)).fetchone()[0]
    expiry = (datetime.fromisoformat(now) + timedelta(minutes=life)).isoformat()
    # More stock never refreshes an older stack's expiry.
    db.execute("INSERT OR IGNORE INTO player_property_expiry VALUES (?,?,?,?)", (*key, expiry))
    return {"expires_world_time": db.execute(
        "SELECT expires_at FROM player_property_expiry WHERE campaign_id=? AND storage_id=? AND item_id=?", key
    ).fetchone()[0]}


def expire_storage_db(engine, db, cid, end, revision):
    from .player_possessions import PlayerPossessionKernel
    for row in db.execute(
        """SELECT x.*,c.owner_id FROM player_property_expiry x LEFT JOIN player_possession_claims c
           ON c.campaign_id=x.campaign_id AND c.holder_kind='location' AND c.holder_id=x.storage_id
           AND c.item_id=x.item_id WHERE x.campaign_id=? AND julianday(x.expires_at)<=julianday(?)""",
        (cid, end.isoformat()),
    ).fetchall():
        site, item = row["storage_id"], row["item_id"]
        economy = EconomyKernel(engine)
        qty = economy._inventory_qty_db(db, cid, "location", site, item)
        if qty:
            economy._adjust_inventory_db(db, cid, "location", site, item, -qty)
            PlayerPossessionKernel(engine)._provenance_db(
                db, cid, holder_kind="location", holder_id=site, item_id=item, state="spoiled",
                owner_kind="character" if row["owner_id"] else None, owner_id=row["owner_id"],
                event_kind="spoiled", terms={"qty": qty, "expires_world_time": row["expires_at"]},
            )
            if row["owner_id"]:
                engine._insert_event(
                    db, cid, revision, "property_spoiled", "Stored goods spoiled.", region=site,
                    actor_id=row["owner_id"], payload={"item_id": item, "qty": qty},
                    sensitivity="PRIVATE", scope_type="ENTITY", principal_kind="character", principal_id=row["owner_id"],
                )
        db.execute("DELETE FROM player_property_expiry WHERE campaign_id=? AND storage_id=? AND item_id=?", (cid, site, item))


def project_db(engine, db, cid, actor, stores, *, expanded=False):
    from .player_possessions import PlayerPossessionKernel
    aid, site = actor["id"], actor["location"]
    portions, actions = [], []

    def add(label, action, **params):
        actions.append({"label": label, "capability": "player.possessions.interact",
                        "parameters": dict(action=action, **params)})

    for row in db.execute(
        f"""SELECT n.id,n.name,n.stats_json FROM npcs n WHERE n.campaign_id=? AND n.location=?
            AND n.status='alive' AND n.hp>0 AND {public_visibility_sql('n.stats_json')} ORDER BY n.id LIMIT ?""",
        (cid, site, -1 if expanded else 32),
    ):
        npc = row["id"]
        for held in db.execute(
            f"""SELECT h.npc_id,h.item_id,h.state,h.qty FROM player_property_holds h JOIN item_defs d
                ON h.campaign_id=d.campaign_id AND h.item_id=d.id
                WHERE h.campaign_id=? AND h.character_id=? AND h.npc_id=? AND h.qty>0
                AND {public_visibility_sql('d.metadata_json')} ORDER BY h.item_id,h.state""",
            (cid, aid, npc),
        ):
            method = "reclaim" if held["state"] == "borrowed" else "restitute"
            source = ("npc", npc) if method == "reclaim" else ("character", aid)
            if not PlayerPossessionKernel._visible_stock_db(db, cid, *source, held["item_id"]):
                continue
            portions.append(dict(held))
            add(f"{method.capitalize()} {held['qty']:g} {held['item_id']} · {row['name']}", method,
                npc_id=npc, item_id=held["item_id"], qty=held["qty"])
        items = engine._loads(row["stats_json"]).get("property_borrow_items")
        for item in items[:None if expanded else 12] if isinstance(items, list) else []:
            if type(item) is not str or not PlayerPossessionKernel._visible_stock_db(db, cid, "character", aid, item):
                continue
            params = dict(action="lend", item_id=item, npc_id=npc, qty=1)
            try:
                validate_handover_db(engine, db, cid, aid, params)
            except KeyError:
                continue
            add(f"Lend 1 {item} · {row['name']}", **params)
    for store in stores:
        possessions = PlayerPossessionKernel(engine)
        storage, _ = possessions._storage_db(db, cid, actor, store["storage_id"], mutate=False)
        terms = store["terms"]
        if not store["leased"] and all(type(terms.get(k)) in (int, float) and terms[k] > 0
                                       for k in ("rent_amount", "rent_minutes")):
            add(f"Rent {store['label']} · {terms['rent_amount']:g} {terms.get('currency_key', 'gp')}"
                f" · {terms['rent_minutes']} min", "rent", storage_id=store["storage_id"])
        for item in store["items"]:
            ids = {"item_id": item["item_id"], "storage_id": store["storage_id"]}
            claim = db.execute(
                """SELECT state,owner_id FROM player_possession_claims WHERE campaign_id=?
                   AND holder_kind='location' AND holder_id=? AND item_id=?""",
                (cid, ids["storage_id"], ids["item_id"]),
            ).fetchone()
            item["state"] = claim["state"] if claim else "owned"
            add(f"Retrieve {item['name']} · {item['state']}", "retrieve", qty=min(1, item["qty"]), **ids)
            if claim and claim["state"] == "owned" and claim["owner_id"] == aid:
                for state in ("shared", "lost", "abandoned"):
                    add(f"Mark stored {item['name']} as {state}", "mark", state=state, **ids)
        for row in db.execute(
            f"""SELECT i.item_id,i.qty,d.name FROM inventories i JOIN item_defs d
                ON d.campaign_id=i.campaign_id AND d.id=i.item_id
                WHERE i.campaign_id=? AND i.owner_kind='character' AND i.owner_id=? AND i.qty>=1
                  AND {public_visibility_sql('d.metadata_json')} AND {public_visibility_sql('i.metadata_json')}
                ORDER BY i.item_id LIMIT ?""",
            (cid, aid, -1 if expanded else 12),
        ):
            from .item_constraints import validate_inventory_quantity_db
            try:
                possessions._validate_storage_transfer_db(db, cid, aid, storage, row["item_id"], "store")
                validate_inventory_quantity_db(engine, db, cid, "character", aid, row["item_id"], row["qty"] - 1)
            except (KeyError, ValueError):
                continue
            add(f"Store 1 {row['name']} · {store['label']}", "store", qty=1,
                item_id=row["item_id"], storage_id=store["storage_id"])
    conditions = [dict(r) for r in db.execute(
        f"""SELECT u.unit_id,u.item_id,u.durability_remaining,
            CASE WHEN u.durability_remaining=0 THEN 'broken' ELSE 'worn' END state
            FROM equipment_units u JOIN equipment_item_profiles p USING(campaign_id,item_id)
            JOIN item_defs d ON d.campaign_id=u.campaign_id AND d.id=u.item_id
            WHERE u.campaign_id=? AND u.owner_kind='character' AND u.owner_id=?
            AND u.durability_remaining<p.durability_max AND {public_visibility_sql('d.metadata_json')}
            ORDER BY u.unit_id LIMIT 32""", (cid, aid)
    )]
    return {"held_portions": portions, "property_actions": actions if expanded else actions[:48], "equipment_condition": conditions}
