"""Finite local loans and tax assessments for opt-in origin accounts."""
from hashlib import sha256

from .economy import EconomyKernel
from .justice import JusticeKernel


FINANCE_ACTIONS = {"finances", "borrow", "lend", "repay", "collect", "pay_tax"}


def install_finance_db(db):
    db.execute("""CREATE TABLE IF NOT EXISTS personal_accounts(
        campaign_id TEXT NOT NULL, actor_id TEXT NOT NULL, location_id TEXT NOT NULL,
        debt INTEGER NOT NULL DEFAULT 0, credit INTEGER NOT NULL DEFAULT 0, tax_due INTEGER NOT NULL DEFAULT 0,
        serial INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(campaign_id,actor_id),
        FOREIGN KEY(campaign_id,actor_id) REFERENCES characters(campaign_id,id) ON DELETE CASCADE,
        FOREIGN KEY(campaign_id,location_id) REFERENCES locations(campaign_id,id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS personal_receipts(
        campaign_id TEXT NOT NULL, actor_id TEXT NOT NULL, execution_key TEXT NOT NULL,
        result_json TEXT NOT NULL, PRIMARY KEY(campaign_id,actor_id,execution_key),
        FOREIGN KEY(campaign_id,actor_id) REFERENCES personal_accounts(campaign_id,actor_id) ON DELETE CASCADE)""")


def account_db(engine, db, cid, aid):
    account = db.execute("""SELECT a.*,c.location,c.hp FROM personal_accounts a JOIN characters c
        ON a.campaign_id=c.campaign_id AND a.actor_id=c.id WHERE a.campaign_id=? AND a.actor_id=?""",
        (cid, aid)).fetchone()
    if not account:
        return None
    eco = EconomyKernel(engine)
    cash = eco._balance_db(db, cid, "character", aid, "gp")
    reserve = eco._balance_db(db, cid, "location", account["location_id"], "gp")
    debt, credit, tax = account["debt"], account["credit"], account["tax_due"]
    insolvent = cash + 1e-9 < debt + tax
    local = account["location"] == account["location_id"] and account["hp"] > 0
    permitted = JusticeKernel(engine).custody_authorization_db(
        db, cid, actor_kind="character", actor_id=aid, capability="economy.interact")["allowed"]
    obligations = []

    def add(action, amount, available):
        digest = sha256(engine._dumps([cid, aid, account["serial"], action, amount]).encode()).hexdigest()
        obligations.append({"action": action, "obligation_id": "due_" + digest[:24],
                            "amount": amount, "available": local and permitted and available})

    if debt:
        add("repay", debt, cash >= debt)
    else:
        add("borrow", 5, not insolvent and reserve >= 5)
    if credit:
        add("collect", credit, reserve >= credit)
    else:
        add("lend", 5, cash >= 5 + debt + tax)
    if tax:
        add("pay_tax", tax, cash >= tax)
    return {"balance": cash, "currency_key": "gp", "debt": debt, "credit": credit, "tax_due": tax,
            "insolvent": insolvent, "obligations": obligations}


def check_finance_db(engine, db, cid, aid, action, obligation_id):
    account = account_db(engine, db, cid, aid)
    if account:
        if action == "finances":
            return account
        for offer in account["obligations"]:
            if offer["available"] and offer["action"] == action and offer["obligation_id"] == obligation_id:
                return offer
    raise ValueError("Account action unavailable")


def finance(engine, cid, aid, params):
    action = params["action"]
    if action == "finances":
        with engine._db() as db:
            return {"action": action, **check_finance_db(engine, db, cid, aid, action, None)}
    key = params["_server_transaction_key"]
    with engine._write_db() as db:
        previous = db.execute("""SELECT result_json FROM personal_receipts
            WHERE campaign_id=? AND actor_id=? AND execution_key=?""", (cid, aid, key)).fetchone()
        if previous:
            return engine._loads(previous[0])
        offer = check_finance_db(engine, db, cid, aid, action, params["obligation_id"])
        amount = offer["amount"]
        location = db.execute("SELECT location_id FROM personal_accounts WHERE campaign_id=? AND actor_id=?",
                              (cid, aid)).fetchone()[0]
        source, target = ("character", aid), ("location", location)
        if action in {"borrow", "collect"}:
            source, target = target, source
        EconomyKernel(engine)._transfer_balance_db(db, cid, *source, *target, "gp", amount)
        debt, credit, tax = {"borrow": (amount, 0, 0), "repay": (-amount, 0, 0),
                             "lend": (0, amount, 0), "collect": (0, -amount, 0),
                             "pay_tax": (0, 0, -amount)}[action]
        db.execute("""UPDATE personal_accounts SET debt=debt+?,credit=credit+?,tax_due=tax_due+?,serial=serial+1
                      WHERE campaign_id=? AND actor_id=?""", (debt, credit, tax, cid, aid))
        result = {"action": action, "obligation_id": offer["obligation_id"], "amount": amount,
                  **account_db(engine, db, cid, aid)}
        db.execute("INSERT INTO personal_receipts VALUES(?,?,?,?)", (cid, aid, key, engine._dumps(result)))
        engine._insert_event(db, cid, engine._next_revision(db, cid), "personal_finance",
            f"{action} {amount} gp", actor_id=aid, sensitivity="PRIVATE", scope_type="ENTITY",
            principal_kind="character", principal_id=aid, payload={"action": action, "amount": amount})
        return result
