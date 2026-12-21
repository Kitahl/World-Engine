from datetime import timedelta
from test_item_logistics import _world, _balance, _make_due, START
from test_advanced_travel import turn, completed
from world_engine import WorldEngine


def test_player_observes_autonomous_procurement(tmp_path):
    e, economy, logistics = _world(tmp_path / "stock.db")
    e.upsert_character("c","hero","Hero",location="source")
    e.ensure_save_slot_for_campaign("c",active_character_id="hero",activate=True)
    e.upsert_faction("c","guild","Guild")
    e.upsert_npc("c","quartermaster","Quartermaster",location="source")
    with e._write_db() as db:
        db.execute("""INSERT INTO organization_profiles(campaign_id,faction_id,kind,status,updated_at)
                       VALUES('c','guild','guild','active',?)""",(e._now(),))
        db.execute("""INSERT INTO organization_memberships(campaign_id,faction_id,actor_kind,actor_id,
                       status,eligible_role_ids_json,joined_world_time,updated_at)
                       VALUES('c','guild','npc','quartermaster','active','[]',?,?)""",
                   (START.isoformat(),e._now()))
    for kind, owner, qty in [("npc","buyer",2), ("faction","guild",3)]:
        _balance(e,kind,owner,100)
        logistics.save_supply_target("c",owner,owner_kind=kind,owner_id=owner,location_id="source",
            item_id="ration",target_qty=qty,reorder_point=1,order_qty=qty,source_market_id="shop",
            reserve_balance=25,authorized_member_ids=["quartermaster"] if kind=="faction" else [])
        _make_due(e,owner,START+timedelta(minutes=30))
    def stock(key):
        result = turn(e,key,"economy.interact",action="quote",market_id="shop",item_id="ration")
        assert result["status"] == "completed", str(result.get("steps"))[:500]
        q = completed(result)
        assert "reserve_balance" not in str(q)
        return q["stock"]
    assert stock("initial")==10
    completed(turn(e,"pass","world.advance",minutes=60))
    e=WorldEngine(e.db_path)
    assert turn(e,"pass","world.advance",minutes=60)["idempotent_replay"]
    assert stock("later")==5
    for kind,owner,qty in [("npc","buyer",2),("location","source",3),("npc","merchant",5)]:
        assert e.get_inventory_items("c",kind,owner)[0]["qty"]==qty
    assert e.get_inventory_items("c","npc","quartermaster") == []
    with e._db() as db:
        balances = [economy._balance_db(db,"c",kind,owner,"gp") for kind,owner in
                    [("npc","buyer"),("faction","guild"),("npc","merchant")]]
        assert all(25<=b<100 for b in balances[:2])
        assert abs(sum(balances)-200)<1e-7

