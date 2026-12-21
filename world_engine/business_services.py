"""Authority shared by inn management, lodging discovery, and rental."""

from collections.abc import Mapping


LODGING_SALES_OPEN = "lodging_sales_open"
PLAYER_LODGING_PAYMENT = "player_owned_lodging_rental"


def lodging_owner_db(db, campaign_id, service, state):
    """Resolve the living local character who owns and operates this inn."""
    if str(service["kind"]) != "lodging":
        return None
    lodging = state.get("lodging")
    credit = lodging.get("credit_owner") if isinstance(lodging, Mapping) else None
    operator_id = service["operator_id"]
    if not operator_id or credit != {"kind": "character", "id": operator_id}:
        return None
    row = db.execute(
        """SELECT c.id,c.name FROM ownership o JOIN characters c
             ON c.campaign_id=o.campaign_id AND c.id=o.owner_id
            WHERE o.campaign_id=? AND o.asset_kind='town_service' AND o.asset_id=?
              AND o.owner_kind='character' AND o.owner_id=?
              AND c.location=? AND c.status='alive' AND c.hp>0""",
        (campaign_id, service["id"], operator_id, service["location_id"]),
    ).fetchone()
    return {"kind": "character", "id": str(row["id"]), "name": str(row["name"])} if row else None


def lodging_sales_open(state):
    return state.get(LODGING_SALES_OPEN, True) is True
