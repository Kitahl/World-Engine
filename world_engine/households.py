"""Named family membership and voluntary handoff over the active character's ledgers."""
from .economy import EconomyKernel
from .equipment import EquipmentKernel
from .life_calendar import age_at
from .player_health import age_years
from .player_possessions import PlayerPossessionKernel
from .save_slots import SaveSlotKernel

PARTNER_ACTIONS = {"court", "marry", "separate", "form_household"}
FAMILY_ACTIONS = PARTNER_ACTIONS | {"accept_dependent", "support_dependent"}
HANDOFF = {"retire", "continue_successor"}
ACTIONS = FAMILY_ACTIONS | HANDOFF


def install_db(db):
    db.execute("""CREATE TABLE IF NOT EXISTS player_household_members (
        campaign_id TEXT NOT NULL, character_id TEXT NOT NULL, npc_id TEXT NOT NULL,
        role TEXT NOT NULL CHECK(role IN ('courting','married','spouse','dependent')),
        location_id TEXT NOT NULL, world_time TEXT NOT NULL, revision INTEGER NOT NULL,
        PRIMARY KEY(campaign_id,npc_id),
        FOREIGN KEY(campaign_id,character_id) REFERENCES characters(campaign_id,id) ON DELETE CASCADE,
        FOREIGN KEY(campaign_id,npc_id) REFERENCES npcs(campaign_id,id) ON DELETE CASCADE)""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_player_partner
                  ON player_household_members(campaign_id,character_id) WHERE role<>'dependent'""")
    db.execute("""CREATE TABLE IF NOT EXISTS player_successions (
        campaign_id TEXT NOT NULL, character_id TEXT NOT NULL, successor_id TEXT NOT NULL,
        cause TEXT NOT NULL CHECK(cause IN ('retired','dead')), world_time TEXT NOT NULL,
        revision INTEGER NOT NULL, PRIMARY KEY(campaign_id,character_id),
        FOREIGN KEY(campaign_id,character_id) REFERENCES characters(campaign_id,id) ON DELETE CASCADE,
        FOREIGN KEY(campaign_id,successor_id) REFERENCES characters(campaign_id,id) ON DELETE CASCADE)""")


def _adult(notes, when):
    return (age_years(notes.get("birth_date"), when) or 0) >= 18


def _selected(db, cid, aid):
    return db.execute(
        """SELECT c.*,s.slot_id,t.world_time FROM characters c
           JOIN campaigns t ON t.id=c.campaign_id
           JOIN save_slots s ON s.campaign_id=c.campaign_id AND s.active_character_id=c.id
           JOIN save_slot_selection sel ON sel.active_slot_id=s.slot_id AND sel.singleton_id=1
           WHERE c.campaign_id=? AND c.id=? AND s.status='active'
             AND NOT EXISTS (SELECT 1 FROM player_successions p
                    WHERE p.campaign_id=c.campaign_id AND p.character_id=c.id)""", (cid, aid),
    ).fetchone()


def _successor(kernel, db, actor, notes):
    cid, aid = actor["campaign_id"], actor["id"]
    heir_id = notes.get("successor_id")
    if not isinstance(heir_id, str) or heir_id == aid or not heir_id:
        return None
    heir = db.execute(
        """SELECT c.id,c.name,c.notes_json FROM characters c WHERE c.campaign_id=? AND c.id=?
           AND c.status='alive' AND c.hp>0 AND c.location<>'unknown'
           AND NOT EXISTS (SELECT 1 FROM player_successions p
               WHERE p.campaign_id=c.campaign_id AND p.character_id=c.id)""", (cid, heir_id),
    ).fetchone()
    if not heir or kernel._in_combat_db(db, cid, heir_id):
        return None
    acceptance = kernel.e._loads(heir["notes_json"])
    if (isinstance(acceptance, dict) and acceptance.get("accepts_succession_from") == aid
            and _adult(acceptance, actor["world_time"])):
        return heir
    return None


def offers_db(kernel, db, cid, aid, npcs):
    """Only use visible NPCs already authorized by the social provider."""
    actor = _selected(db, cid, aid)
    if not actor or kernel._in_combat_db(db, cid, aid):
        return [], []
    notes = kernel.e._loads(actor["notes_json"])
    if not isinstance(notes, dict) or not _adult(notes, actor["world_time"]):
        return [], []
    living = actor["status"] == "alive" and actor["hp"] > 0
    if not living and actor["status"] != "dead":
        return [], []
    choices, members = [], []

    def add(action, label, **params):
        choices.append({"capability": "player.social.interact", "label": label,
                        "parameters": {"action": action, **params}})

    heir = _successor(kernel, db, actor, notes)
    if heir:
        prefix = "Retire and continue as" if living else "Continue as"
        add("retire" if living else "continue_successor",
            f"{prefix} {heir['name']} · pass on funds and transferable supplies", successor_id=heir["id"])
    if not living:
        return choices, []
    rows = db.execute("SELECT npc_id,role FROM player_household_members WHERE campaign_id=? AND character_id=?",
                      (cid, aid)).fetchall()
    own = {row["npc_id"]: row["role"] for row in rows}
    partner = next((npc for npc, role in own.items() if role != "dependent"), None)
    for npc in npcs:
        nid, name = npc["id"], npc["name"]
        role = own.get(nid)
        if role:
            members.append({"npc_id": nid, "name": name, "role": role})
            if role != "dependent":
                add("separate", f"Separate from {name}", npc_id=nid)
        consent = kernel.e._loads(npc["stats_json"]).get("household_consent")
        if not isinstance(consent, dict) or consent.get("character_id") != aid:
            continue
        life = db.execute("SELECT * FROM npc_lifecycle WHERE campaign_id=? AND npc_id=? AND alive=1",
                          (cid, nid)).fetchone()
        if not life:
            continue
        age = age_at(life["birth_year"], life["birth_date"], actor["world_time"])[0]
        if age < 18 or (age == 18 and not life["birth_date"]):
            continue
        if not role and db.execute("SELECT 1 FROM player_household_members WHERE campaign_id=? AND npc_id=?",
                                   (cid, nid)).fetchone():
            continue
        if role == "dependent" or (not role and own.get(partner) == "spouse" and consent.get("accept_dependent") is True):
            if (consent.get("accept_dependent") is True
                    and EconomyKernel(kernel.e)._balance_db(db, cid, "character", aid, "gp") >= 1):
                add("support_dependent" if role else "accept_dependent",
                    f"{'Support' if role else 'Welcome'} {name} as a dependent · give 1 gp", npc_id=nid)
            continue
        if (life["spouse_id"] or aid == nid or aid in kernel.e._loads(life["parents_json"])
                or (partner and partner != nid)):
            continue
        relation = kernel._relationship_db(db, cid, nid, aid)
        if relation["fear"] > 0 or relation["trust"] < 0 or relation["affection"] < 0:
            continue
        next_stage = {None: ("court", "Court"), "courting": ("marry", "Marry"),
                      "married": ("form_household", "Establish a household with")}.get(role)
        if next_stage and consent.get(next_stage[0]) is True:
            add(next_stage[0], f"{next_stage[1]} {name}", npc_id=nid)
    return choices, members


def _inherit_db(engine, db, cid, aid, heir):
    """Pass positive balances and unencumbered ordinary inventory through the owner kernels."""
    economy, items = EconomyKernel(engine), PlayerPossessionKernel(engine)
    money, stock = [], []
    account = db.execute(
        "SELECT location_id,debt,tax_due,credit FROM personal_accounts WHERE campaign_id=? AND actor_id=?", (cid, aid),
    ).fetchone()
    settlement = {}
    if account:
        cash = int(economy._balance_db(db, cid, "character", aid, "gp"))
        # Offset mutual obligations to the same treasury before moving whole gp.
        credit = max(0, account["credit"])
        debt_paid = min(cash + credit, max(0, account["debt"]))
        tax_paid = min(cash + credit - debt_paid, max(0, account["tax_due"]))
        offset = min(credit, debt_paid + tax_paid)
        if debt_paid + tax_paid > offset:
            economy._transfer_balance_db(db, cid, "character", aid, "location", account["location_id"],
                                         "gp", debt_paid + tax_paid - offset)
        reserve = int(economy._balance_db(db, cid, "location", account["location_id"], "gp"))
        collected = offset + min(reserve, credit - offset)
        if collected > offset:
            economy._transfer_balance_db(db, cid, "location", account["location_id"], "character", aid,
                                         "gp", collected - offset)
        if debt_paid or tax_paid or collected:
            db.execute("""UPDATE personal_accounts SET debt=debt-?,tax_due=tax_due-?,credit=credit-?,serial=serial+1
                         WHERE campaign_id=? AND actor_id=?""", (debt_paid, tax_paid, collected, cid, aid))
            settlement = {"debt_paid": debt_paid, "tax_paid": tax_paid, "credit_collected": collected}
    for funds in db.execute("""SELECT currency_key,amount FROM owner_balances WHERE campaign_id=?
                              AND owner_kind='character' AND owner_id=? AND amount>0 ORDER BY currency_key""",
                            (cid, aid)).fetchall():
        economy._transfer_balance_db(db, cid, "character", aid, "character", heir, funds["currency_key"], funds["amount"])
        money.append(dict(funds))
    rows = db.execute(
        """SELECT item_id,qty FROM inventories i WHERE campaign_id=? AND owner_kind='character'
           AND owner_id=? AND qty>0 AND metadata_json='{}'
           AND NOT EXISTS (SELECT 1 FROM player_property_holds h WHERE h.campaign_id=i.campaign_id
                 AND h.character_id IN (?,?) AND h.state='stolen' AND h.item_id=i.item_id AND h.qty>0)
           AND NOT EXISTS (SELECT 1 FROM social_debts d WHERE d.campaign_id=i.campaign_id
                 AND d.actor_id=i.owner_id AND d.item_id=i.item_id)
           AND NOT EXISTS (SELECT 1 FROM player_possession_claims p WHERE p.campaign_id=i.campaign_id
                 AND p.holder_kind='character' AND p.holder_id IN (?,?) AND p.item_id=i.item_id
                 AND (p.state<>'owned' OR p.owner_kind IS NOT 'character' OR p.owner_id IS NOT p.holder_id))
           ORDER BY item_id""", (cid, aid, aid, heir, aid, heir),
    ).fetchall()
    for row in rows:
        item = row["item_id"]
        qty = EquipmentKernel(engine).physical_item_balance_db(db, cid, "character", aid, item)["available"]
        if qty <= 0:
            continue
        items._transfer_db(db, cid, "character", aid, "character", heir, item, qty)
        items._claim_db(db, cid, holder_kind="character", holder_id=heir, item_id=item, state="owned",
                        owner_kind="character", owner_id=heir, terms={}, event_kind="inheritance")
        stock.append({"item_id": item, "qty": qty})
    return {"inherited_balances": money, "inherited_items": stock, **settlement}


def apply_db(kernel, db, cid, aid, parameters):
    """The caller has validated this exact option inside the same write transaction."""
    actor = _selected(db, cid, aid)
    engine = kernel.e
    revision = engine._next_revision(db, cid)
    action = parameters["action"]
    result = {**parameters, "revision": revision, "duration_minutes": 0 if action in HANDOFF else 5}
    stamp = actor["world_time"]
    if action in HANDOFF:
        heir = parameters["successor_id"]
        cause = "retired" if action == "retire" else "dead"
        result.update(status=cause, **_inherit_db(engine, db, cid, aid, heir))
        db.execute("""INSERT INTO player_successions(campaign_id,character_id,successor_id,cause,world_time,revision)
                      VALUES(?,?,?,?,?,?)""", (cid, aid, heir, cause, stamp, revision))
        now = engine._now()
        SaveSlotKernel._bind_character_db(db, actor["slot_id"], heir, now)
        # The public post-turn timestamp guard only accepts the active actor.
        # This command changed that actor. Stamp its own slot in the same write.
        db.execute("UPDATE save_slots SET last_played_at=? WHERE slot_id=? AND active_character_id=?",
                   (now, actor["slot_id"], heir))
    else:
        nid = parameters["npc_id"]
        if action == "separate":
            db.execute("DELETE FROM player_household_members WHERE campaign_id=? AND character_id=? AND npc_id=?",
                       (cid, aid, nid))
            result["status"] = "separated"
        else:
            role = {"court": "courting", "marry": "married", "form_household": "spouse",
                    "accept_dependent": "dependent", "support_dependent": "dependent"}[action]
            if role == "dependent":
                EconomyKernel(engine)._transfer_balance_db(db, cid, "character", aid, "npc", nid, "gp", 1)
                result["support_gp"] = 1
            db.execute("""INSERT INTO player_household_members(campaign_id,character_id,npc_id,role,location_id,world_time,revision)
                          VALUES(?,?,?,?,?,?,?) ON CONFLICT(campaign_id,npc_id) DO UPDATE SET
                          role=excluded.role,world_time=excluded.world_time,revision=excluded.revision""",
                       (cid, aid, nid, role, actor["location"], stamp, revision))
            result["status"] = role
        result["household_size"] = 1 + db.execute(
            """SELECT COUNT(*) FROM player_household_members WHERE campaign_id=? AND character_id=?
                 AND role IN ('spouse','dependent')""", (cid, aid)).fetchone()[0]
    engine._insert_event(db, cid, revision, "player_household", "A family decision was recorded.",
                         actor_id=aid, region=actor["location"], payload=result, sensitivity="PRIVATE",
                         scope_type="ENTITY", principal_kind="character", principal_id=aid)
    return result
