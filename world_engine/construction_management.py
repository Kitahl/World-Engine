"""Paid maintenance of bound, completed player construction."""

from __future__ import annotations

import math
from collections.abc import Mapping

from .construction import (
    MAX_LOCAL_MAP_LOTS,
    MAX_PENDING_CONSTRUCTION_PROJECTS,
    _point_in_or_on_polygon,
    _polygons_overlap,
    _segments_intersect,
)
from .politics import PoliticsKernel
from .spatial import _mapwright

MAINTENANCE_ACTIONS = frozenset({"repair", "renovate", "expand"})
_COST_FRACTIONS = {"repair": 0.25, "renovate": 0.5, "expand": 0.5}


class ConstructionManagement:
    def __init__(self, player):
        self.player = player
        self.e = player.e
        self.politics = PoliticsKernel(self.e)

    def _owned_asset_db(self, db, campaign_id, actor_id, project, funding, contract):
        if project["status"] != "completed":
            raise ValueError("construction maintenance requires a completed structure")
        self.player.construction._authority_db(db, campaign_id, project["owner_faction_id"], project["location_id"])
        receipt = contract.get("receipt")
        if not isinstance(receipt, Mapping) or receipt.get("destroyed") is not False:
            raise ValueError("the completed structure is unavailable")
        owner = db.execute(
            """SELECT metadata_json FROM ownership WHERE campaign_id=? AND asset_kind='player_structure'
                 AND asset_id=? AND owner_kind='character' AND owner_id=?""",
            (campaign_id, funding["structure_id"], actor_id),
        ).fetchone()
        if owner is None or self.e._loads(owner[0]).get("receipt_id") != receipt["id"]:
            raise ValueError("the completed structure is unavailable")
        physical = receipt["physical_tile"]
        coordinates = tuple(physical[key] for key in ("map_id", "x", "y", "z"))
        tile = db.execute(
            "SELECT * FROM spatial_tiles WHERE campaign_id=? AND map_id=? AND x=? AND y=? AND z=?",
            (campaign_id, *coordinates),
        ).fetchone()
        if tile is None:
            raise ValueError("the structure's physical tile is unavailable")
        state = self.e._loads(tile["state_json"])
        binding = state.get("construction")
        if (not isinstance(binding, Mapping) or binding.get("receipt_id") != receipt["id"]
            or binding.get("project_id") != project["id"] or state.get("destroyed")):
            raise ValueError("the structure's physical tile is unavailable")
        hp = float(tile["terrain_hp"])
        maximum = float(state["_max_terrain_hp"])
        if not math.isfinite(maximum) or not 0 < hp <= maximum:
            raise ValueError("the structure's integrity is unavailable")
        return receipt, coordinates, state, hp, maximum

    def _expansion_db(self, db, campaign_id, project, contract, receipt):
        local = db.execute(
            """SELECT l.*,a.mode FROM spatial_local_maps l JOIN spatial_atlases a
                 ON a.campaign_id=l.campaign_id AND a.atlas_id=l.atlas_id
                 WHERE l.campaign_id=? AND l.map_id=? AND l.location_id=?""",
            (campaign_id, receipt["local_map_id"], project["location_id"]),
        ).fetchone()
        if local is None or local["mode"] != "original" or self.e._loads(local["metadata_json"]).get("development_reserve"):
            raise ValueError("no expandable original lot is available")
        if db.execute(
            """SELECT 1 FROM canon_locks WHERE campaign_id=? AND ((object_kind='spatial_atlas' AND object_id=?)
               OR (object_kind='spatial_local_map' AND object_id=?) OR (object_kind='location' AND object_id=?)) LIMIT 1""",
            (campaign_id, local["atlas_id"], local["map_id"], project["location_id"]),
        ).fetchone():
            raise ValueError("the lot is locked")
        mw, _ = _mapwright()
        settlement = mw.Settlement.from_dict(self.e._loads(local["settlement_json"]))
        lot_id, ward_id = int(receipt["lot_id"]), int(contract["ward_id"])
        lots = [lot for lot in settlement.lots if int(lot.id) == lot_id]
        wards = [ward for ward in settlement.wards if int(ward.id) == ward_id]
        if len(settlement.lots) > MAX_LOCAL_MAP_LOTS or len(lots) != 1 or len(wards) != 1:
            raise ValueError("the lot binding is unavailable")
        original = [tuple(point) for point in lots[0].polygon]
        xs, ys = sorted({x for x, _y in original}), sorted({y for _x, y in original})
        if len(original) != 4 or len(xs) != 2 or len(ys) != 2:
            raise ValueError("only rectangular player lots are expandable")
        cx, cy = sum(xs) / 2, sum(ys) / 2
        footprint = [(cx + (x - cx) * 1.25, cy + (y - cy) * 1.25) for x, y in original]
        ward = list(wards[0].polygon)
        if not all(0 <= x <= local["width_units"] and 0 <= y <= local["height_units"] and _point_in_or_on_polygon((x, y), ward)
                   for x, y in footprint):
            raise ValueError("expansion leaves the ward")
        if any(_segments_intersect(a, b, c, d) for a, b in zip(footprint, footprint[1:] + footprint[:1], strict=True)
               for c, d in zip(ward, ward[1:] + ward[:1], strict=True)):
            raise ValueError("expansion crosses the ward boundary")
        if any(_polygons_overlap(footprint, list(lot.polygon)) for lot in settlement.lots if int(lot.id) != lot_id):
            raise ValueError("expansion overlaps an existing lot")
        pending = db.execute(
            """SELECT metadata_json FROM politics_projects WHERE campaign_id=? AND location_id=?
                 AND project_kind='construction.v1' AND status IN ('planned','active') LIMIT ?""",
            (campaign_id, project["location_id"], MAX_PENDING_CONSTRUCTION_PROJECTS + 1),
        ).fetchall()
        if len(pending) > MAX_PENDING_CONSTRUCTION_PROJECTS:
            raise ValueError("pending construction bound reached")
        for row in pending:
            other = self.e._loads(row["metadata_json"])["construction"]
            if other["map_id"] == local["map_id"] and _polygons_overlap(
                footprint, self.player.construction._normalise_footprint(other["footprint"]),
            ):
                raise ValueError("expansion overlaps a planned lot")
        lots[0].polygon = footprint
        return local["map_id"], settlement.to_dict(), footprint

    def plan_db(self, db, campaign_id, actor_id, project, action):
        metadata, contract = self.player.construction._contract_from_project(project)
        funding = self.player.construction._player_construction_funding_db(project, contract)
        if funding is None or funding["character_id"] != actor_id:
            raise ValueError("the structure is unavailable")
        receipt, coordinates, state, hp, maximum = self._owned_asset_db(db, campaign_id, actor_id, project, funding, contract)
        management = metadata.get("player_construction_management", {})
        footprint = envelope = None
        target_hp = maximum
        if action == "repair":
            if hp >= maximum:
                raise ValueError("the structure does not need repairs")
            label = f"Repair structure · {hp:g} → {maximum:g} integrity"
        elif action == "renovate":
            if management.get("renovated") or hp != maximum:
                raise ValueError("the structure is not eligible for reinforcement")
            target_hp = maximum * 1.25
            if not math.isfinite(target_hp):
                raise ValueError("the structure's integrity cannot be increased")
            label = f"Renovate and reinforce · {maximum:g} → {target_hp:g} integrity"
        else:
            if management.get("expanded") or hp != maximum:
                raise ValueError("the structure is not eligible for expansion")
            map_id, settlement, footprint = self._expansion_db(db, campaign_id, project, contract, receipt)
            envelope = (map_id, settlement)
            label = "Expand structure footprint · 25% wider and deeper"
        resources = {}
        for item in self.e._loads(project["requirements_json"]):
            key = (item["kind"], item["key"])
            resources[key] = resources.get(key, 0) + item["amount"] * _COST_FRACTIONS[action]
        requirements = self.player._requirements_db(db, campaign_id, actor_id, {"blueprint": {"requirements": [
            {"kind": kind, "key": key, "amount": amount} for (kind, key), amount in resources.items()
        ]}})
        return {"label": label, "receipt_id": receipt["id"], "health": (hp, maximum), "target_hp": target_hp,
                "coordinates": coordinates, "tile_state": state, "envelope": envelope, "footprint": footprint,
                "requirements": requirements, "duration_minutes": max(1, math.ceil(funding["work_session_minutes"] / 2))}

    def apply_db(self, db, campaign_id, actor_id, project, action, plan, command_id, revision, when):
        for index, item in enumerate(plan["requirements"]):
            purpose_id = f"maintenance:{command_id[-32:]}"
            committed = self.politics.reserve_db(db, campaign_id, f"{purpose_id}:{index}", actor_kind="character",
                actor_id=actor_id, resource_kind=item["kind"], resource_key=item["key"], amount=item["required"],
                purpose_kind="construction_maintenance", purpose_id=purpose_id, revision=revision, when=when)
            self.politics.consume_commitment_db(db, campaign_id, committed["id"])
        metadata = self.e._loads(project["metadata_json"])
        management = metadata.setdefault("player_construction_management", {})
        if action == "expand":
            map_id, settlement = plan["envelope"]
            db.execute("UPDATE spatial_local_maps SET settlement_json=?,updated_at=? WHERE campaign_id=? AND map_id=?",
                       (self.e._dumps(settlement), self.e._now(), campaign_id, map_id))
            management["expanded"] = True
        else:
            state = dict(plan["tile_state"])
            state["_max_terrain_hp"] = plan["target_hp"]
            db.execute("UPDATE spatial_tiles SET terrain_hp=?,state_json=?,updated_at=? WHERE campaign_id=? AND map_id=? AND x=? AND y=? AND z=?",
                       (plan["target_hp"], self.e._dumps(state), self.e._now(), campaign_id, *plan["coordinates"]))
            if action == "renovate":
                management["renovated"] = True
        db.execute("UPDATE politics_projects SET metadata_json=?,revision=?,updated_at=? WHERE campaign_id=? AND id=?",
                   (self.e._dumps(metadata), revision, self.e._now(), campaign_id, project["id"]))
