from test_desktop_civic_and_hiring import session, approve, mill
from world_engine.economy import EconomyKernel


def test_desktop_owner_price_choice(tmp_path, monkeypatch):
    engine, _ = mill(tmp_path / "shop.sqlite3")
    economy = EconomyKernel(engine)
    economy.save_market("c", "shop", "town", "Mill Shop", owner_kind="character", owner_id="hero")
    economy.set_market_item("c", "shop", "flour", target_stock=0)
    player = session(engine, tmp_path, monkeypatch)
    receipt = approve(player, "player.business.interact", action="set_market_prices", market_id="shop")
    assert receipt["result"]["changed"]
    assert "Market multipliers" in receipt["summary"]


def test_desktop_inn(tmp_path, monkeypatch):
    from test_business_services import _inn, INN, _ledger, SaveSlotKernel
    engine, slot = mill(tmp_path / "inn.sqlite3")
    _inn(engine)
    with engine._write_db() as db:
        EconomyKernel(engine)._set_balance_db(db, "c", "character", "member", "gp", 9)
    player = session(engine, tmp_path, monkeypatch)
    for opened in (False, True):
        approve(player, "player.business.interact", action="set_service_terms", service_id=INN, open=opened)
    SaveSlotKernel(engine).bind_character(slot, "member")
    player.resume(slot)
    receipt = approve(player, "player.interact", action="rent_lodging", service_id=INN)
    assert "Bed reserved" in receipt["summary"]
    assert _ledger(engine)[0] == (9, 7)
