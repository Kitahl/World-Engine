"""Isolated acceptance run for source and bundled Windows runtime."""
import os
import tempfile


def run():
    with tempfile.TemporaryDirectory(prefix="we57-player-") as folder:
        os.environ["WORLD_ENGINE_PLAYER_HOME"] = folder
        os.environ["WORLD_ENGINE_DATA_DIR"] = folder
        os.environ["WORLD_ENGINE_DB"] = os.path.join(folder,"campaigns.sqlite3")
        from standalone_player import PlayerSession, PlayerError, _binding
        from pathlib import Path
        import hashlib
        p = PlayerSession()
        assert not p.list_saves()
        a = p.new_game("Harbor", "A fishing harbor", "Mira", "Scout")
        print(ascii(a["scene"]),len(a["capabilities"]),flush=True)
        from world_engine.public_visibility import public_location, is_publicly_visible
        assert not public_location({"visibility":"public_map","hidden":True})
        assert not public_location({"visibility":"private"})
        assert not is_publicly_visible({"visibility":"public_map"})
        from standalone_player import _validate
        for o in a["options"]:
            _validate(dict(_binding(a), capability=o["capability"], parameters=o["parameters"]), a)
        for action in ("quote", "prepare_soil"):
            cap = "player.business.interact" if action=="quote" else "player.farming.interact"
            o = next(o for o in a["options"] if o["parameters"].get("action")==action and o["capability"]==cap)
            pid = p.stage_turn(dict(_binding(a), capability=o["capability"], parameters=o["parameters"]))["proposal_id"]
            receipt = p.approve(pid)
            print(action, receipt["status"], flush=True)
            assert receipt["status"]=="completed", receipt
            if action == "quote":
                assert receipt["result"]["offer"]["price"]>0 and "gp" in receipt["summary"]
            a = p.get_state()
        assert any(o["parameters"].get("action")=="plant" for o in a["options"])
        for key in ("population.inspect", "npc.dialogue.context", "observe_wildlife", "damage_habitat", "protect_habitat", "observe", "buy", "consume", "seed", "plant", "refill", "irrigate", "hunt", "cook_game"):
            def selected(o):
                if key == "hunt":
                    return (o["capability"] == "player.wilderness.interact"
                            and o["parameters"].get("action") == "hunt" and "Wild game" in o["label"])
                if key == "cook_game":
                    return o["parameters"].get("recipe_id","").endswith("__recipe_cook_game")
                if key in ("seed","refill"):
                    suffix = "__item_grain" if key=="seed" else "__item_water"
                    return o["parameters"].get("action")=="buy" and o["parameters"]["item_id"].endswith(suffix)
                if key == "consume":
                    return o["parameters"].get("action")=="consume" and o["parameters"]["item_id"].endswith("__item_water")
                if key == "buy":
                    return o["parameters"].get("action")=="buy" and o["parameters"]["item_id"].endswith("__item_water")
                return o["capability"] == key or o["parameters"].get("action")==key
            o = next((o for o in a["options"] if selected(o)), None)
            assert o is not None, f"Generated player menu did not offer {key}"
            proposal = dict(_binding(a), capability=o["capability"], parameters=o["parameters"])
            response = p.approve(p.stage_turn(proposal)["proposal_id"])
            print(key, ascii(response["summary"]), flush=True)
            assert response["status"]=="completed", response
            after = p.get_state()
            if key in ("damage_habitat", "protect_habitat"):
                assert response["result"]["regeneration_after"] == int(key == "protect_habitat")
            if key=="hunt":
                assert response["result"]["qty"]==1 and response["minutes"]==60
                assert any(t["item_id"].endswith("__item_wild_game") and t["qty"]==1 for t in after["inventory"])
            if key=="cook_game":
                assert response["result"]["output"]["quantity"]==1 and response["minutes"]==60
                assert not any(t["item_id"].endswith("__item_wild_game") for t in after["inventory"])
            if key=="observe_wildlife":
                assert not any(o["capability"] == "npc.dialogue.context" and
                               o["parameters"]["npc_id"].endswith("__wild_raptor") for o in after["options"])
                assert any(s["name"]=="Hunting bird" for s in response["result"]["visible_creatures"]), response
                assert all(p["name"]!="Hunting bird" for p in after["people"])
                assert any(s["name"]=="Wild game" and s["qty"]>0 for s in response["result"]["aggregate_wildlife"]), response
                assert "stock units" in response["summary"]
            if key=="population.inspect":
                assert response["result"]["settlement"]["food"] and "Food ·" in response["summary"], response
            if key=="refill":
                assert o["parameters"]["qty"]==1, o
            if key=="irrigate":
                assert any("water " in line for line in after["production"])
                assert not any(t["item_id"].endswith("__item_water") for t in after["inventory"])
                assert not any(t["parameters"].get("action")=="irrigate" for t in after["options"])
            if key=="buy":
                assert after["balances"]["gp"] < a["balances"]["gp"]
                assert any(t["item_id"]==o["parameters"]["item_id"] and t["qty"]==2 for t in after["inventory"])
            if key=="consume":
                assert after["needs"]["thirst"] < a["needs"]["thirst"]
                assert any(t["item_id"]==o["parameters"]["item_id"] and t["qty"]==1 for t in after["inventory"])
            if key=="observe" and response["result"].get("discoveries"):
                assert any(t["parameters"].get("discovery_id") for t in after["options"])
            a = after
        def move(s):
            action = next(o for o in s["options"] if o["capability"] == "actor.move")
            return dict(_binding(s), capability=action["capability"], parameters=action["parameters"])
        client = PlayerSession()
        db = Path(folder)/"campaigns.sqlite3"
        def digest():
            return [(f.name,hashlib.sha256(f.read_bytes()).hexdigest()) for f in db.parent.glob("campaigns.sqlite3*") if not f.name.endswith("-shm")]
        before = digest()
        assert client.get_state("actor.move")["schema"]
        proposal = move(a)
        import sys
        if getattr(sys, "frozen", False):
            import tkinter as tk
            root = tk.Tk()
            root.withdraw()
            root.update_idletasks()
            root.destroy()
            from standalone_bridge_check import check
            bridge_id = check([sys.executable], a, proposal)
            assert bridge_id == p.pending()[0]["proposal_id"] and digest()==before
        pending = client.stage_turn(proposal)
        assert client.stage_turn(proposal)==pending and digest()==before
        for changes in ({"actor_id":"other"},{"capability":"rules.attack"},{"expected_revision":-1},{"parameters":{"unknown":"x"}}):
            try:
                client.stage_turn({**proposal,**changes})
            except PlayerError:
                continue
            raise AssertionError(changes)
        p.reject(pending["proposal_id"])
        assert client.get_receipt(pending["proposal_id"])["status"]=="declined"
        if getattr(sys, "frozen", False):
            def verify_pending(pid):
                assert p.pending()[0]["proposal_id"]==pid and digest()==before
            pid = check([sys.executable], a, proposal, verify_pending=verify_pending, approve=p.approve,
                        switch=p.set_chatgpt_enabled)
        else:
            pid=client.stage_turn(proposal)["proposal_id"]
        receipt=p.approve(pid)
        print(receipt,flush=True)
        assert receipt["status"]=="completed"
        assert p.approve(pid)==client.get_receipt(pid)==receipt
        current=client.get_state()
        assert current["location_id"]==proposal["parameters"]["destination"]
        assert current["expected_revision"]>a["expected_revision"]
        assert p.resume(a["save_slot_id"])["location"]==current["location"]
        assert client.get_receipt(pid)==receipt
        stale=client.stage_turn(move(client.get_state()))["proposal_id"]
        b=p.new_game("Other save","Another world","Rin","Cartographer",setup={"seed":"other2","setting":{"locations":[{"name":"Port Moon"}]}})
        assert b["location"]=="Port Moon" and b["campaign_id"]!=a["campaign_id"]
        for op in (lambda: p.approve(stale),lambda:client.get_receipt(pid)):
            try: op()
            except PlayerError: continue
            raise AssertionError("slot isolation")
        assert p.resume(a["save_slot_id"])["expected_revision"]==current["expected_revision"]
        assert client.get_receipt(stale)["status"]=="stale"
        for cap,params in [("rules.check",{"ability":"wis","dc":12}), ("world.advance",{"minutes":60}), ("player.interact",{"action":"options"})]:
            entry=client.stage_turn(dict(_binding(client.get_state()),capability=cap,parameters=params))
            outcome=p.approve(entry["proposal_id"])
            print(cap,outcome["status"],str(outcome["result"])[:220],flush=True)
            assert outcome["status"]=="completed"
            if cap=="world.advance":
                assert outcome["minutes"]==60, outcome
        p.set_chatgpt_enabled(False)
        tick = p.watch_step(p.get_state())
        assert tick["minutes"] == 60 and not tick["stop_reason"], tick
        assert p.resume(a["save_slot_id"])["world_time"] == tick["state"]["world_time"]
        assert not p.chatgpt_enabled()
        print("PASS isolated player and offline Watch", flush=True)


if __name__=="__main__":
    run()
