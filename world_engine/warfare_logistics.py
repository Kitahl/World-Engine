"""Opt-in logistics for fictional aggregate forces using Politics and Economy."""

from datetime import timedelta

from .economy import EconomyKernel
from .politics import PoliticsKernel, _utc


LOGISTICS_KEY = "warfare_logistics_v1"
RESUPPLY = "polity.force.resupply"
EQUIP = "polity.force.equip"
PAY = "polity.force.pay"
SUPPORT_KINDS = {RESUPPLY, EQUIP, PAY}
_ACTIVE = {"mobilized", "deployed", "routed"}
_PROFILE_FIELDS = {
    "daily_rations", "supply_capacity", "refill_qty", "currency_key", "daily_pay",
    "equipment_item_id", "equipment_qty", "desertion_fraction",
}


class WarfareLogisticsKernel:
    def __init__(self, engine):
        self.e = engine
        self.economy = EconomyKernel(engine)
        self.politics = PoliticsKernel(engine)

    def profile_db(self, db, campaign_id, raw, supply_item_id, initial_supply):
        if not isinstance(raw, dict) or set(raw) != _PROFILE_FIELDS:
            raise ValueError("warfare logistics profile fields are invalid")
        values = {
            key: self.politics._number(raw[key], key, positive=True)
            for key in _PROFILE_FIELDS - {"currency_key", "equipment_item_id", "desertion_fraction"}
        }
        values["desertion_fraction"] = self.politics._number(
            raw["desertion_fraction"], "desertion_fraction", positive=True, maximum=0.5,
        )
        for key in ("currency_key", "equipment_item_id"):
            values[key] = self.politics._id(raw[key], key)
        if (
            max(initial_supply, values["daily_rations"], values["refill_qty"]) > values["supply_capacity"]
            or values["equipment_item_id"] == supply_item_id
        ):
            raise ValueError("warfare logistics stock limits are invalid")
        for item in (supply_item_id, values["equipment_item_id"]):
            if not db.execute("SELECT 1 FROM item_defs WHERE campaign_id=? AND id=?", (campaign_id, item)).fetchone():
                raise KeyError("warfare logistics item is unknown")
        return values

    def force_state(self, force):
        metadata = self.e._loads(force["metadata_json"] or "{}")
        state = metadata.get(LOGISTICS_KEY) if isinstance(metadata, dict) else None
        if (not isinstance(state, dict) or not isinstance(state.get("terms"), dict)
                or set(state["terms"]) != _PROFILE_FIELDS):
            return None, None
        return metadata, state

    def candidate_orders_db(self, db, campaign_id, faction_id, location_id, when, allowed):
        rows = db.execute(
            """SELECT * FROM politics_forces WHERE campaign_id=? AND faction_id=? AND location_id=?
                 AND status IN ('mobilized','deployed','routed') AND manpower>0
                 AND json_type(metadata_json,?)='object' ORDER BY id LIMIT 16""",
            (campaign_id, faction_id, location_id, f"$.{LOGISTICS_KEY}"),
        ).fetchall()
        for force in rows:
            _, state = self.force_state(force)
            if state is None:
                continue
            terms = state["terms"]
            fill = min(terms["refill_qty"], max(0.0, terms["supply_capacity"] - force["supply_remaining"]))
            midnight = _utc(when).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
            for kind, resource, item, amount, eligible in (
                (RESUPPLY, "inventory", force["supply_item_id"], fill, fill > 1e-9),
                (EQUIP, "inventory", terms["equipment_item_id"], terms["equipment_qty"], not state.get("equipped")),
                (PAY, "currency", terms["currency_key"], terms["daily_pay"],
                 not state.get("paid_through") or _utc(state["paid_through"]) < midnight),
            ):
                if kind not in allowed or not eligible or self.politics.available_resource_db(
                    db, campaign_id, resource, item, "faction", faction_id,
                ) + 1e-9 < amount:
                    continue
                yield kind, {
                    "force_id": force["id"], "location_id": location_id, "resource_kind": resource,
                    "resource_key": item, "amount": amount,
                    **({"paid_through": midnight.isoformat()} if kind == PAY else {}),
                }

    def apply_order_db(self, db, campaign_id, faction_id, kind, arguments, revision, when):
        if kind not in SUPPORT_KINDS:
            raise ValueError("unknown force support order")
        row = db.execute(
            "SELECT * FROM politics_forces WHERE campaign_id=? AND id=? AND faction_id=?",
            (campaign_id, arguments["force_id"], faction_id),
        ).fetchone()
        if not row or row["status"] not in _ACTIVE or row["location_id"] != arguments["location_id"]:
            raise ValueError("force is not available at this controlled site")
        metadata, state = self.force_state(row)
        if state is None:
            raise ValueError("force has no logistics profile")
        amount, resource = float(arguments["amount"]), arguments["resource_key"]
        supply, readiness, morale = row["supply_remaining"], row["readiness"], row["morale"]
        if kind == PAY:
            cohort = db.execute(
                "SELECT location_id FROM population_cohorts WHERE campaign_id=? AND id=?",
                (campaign_id, row["source_cohort_id"]),
            ).fetchone()
            if not cohort:
                raise ValueError("force has no payroll beneficiary")
            self.economy._transfer_balance_db(db, campaign_id, "faction", faction_id,
                                              "location", cohort["location_id"], resource, amount)
            state["paid_through"] = arguments["paid_through"]
            morale = min(1.0, morale + 0.15)
        else:
            self.economy._adjust_inventory_db(db, campaign_id, "faction", faction_id, resource, -amount)
            if kind == RESUPPLY:
                supply += amount
            else:
                state["equipped"] = True
                readiness = min(1.0, readiness + 0.2)
        db.execute(
            """UPDATE politics_forces SET supply_remaining=?,readiness=?,morale=?,metadata_json=?,revision=?,updated_at=?
                 WHERE campaign_id=? AND id=?""",
            (supply, readiness, morale, self.e._dumps(metadata), revision, self.e._now(), campaign_id, row["id"]),
        )
        return {**arguments, "supply_remaining": supply, "readiness": readiness, "morale": morale}

    def step_db(self, db, campaign_id, revision, when, emit):
        rows = db.execute(
            """SELECT * FROM politics_forces WHERE campaign_id=? AND manpower>0
                AND status IN ('mobilized','deployed','routed') AND json_type(metadata_json,?)='object' ORDER BY id""",
            (campaign_id, f"$.{LOGISTICS_KEY}"),
        ).fetchall()
        desertions = 0.0
        for row in rows:
            _, state = self.force_state(row)
            if state is None:
                continue
            terms = state["terms"]
            ration_need = self.ration_need_db(db, campaign_id, row, state, when)
            short = row["supply_remaining"] + 1e-9 < ration_need
            unpaid = not state.get("paid_through") or _utc(state["paid_through"]) < when
            supply = max(0.0, row["supply_remaining"] - ration_need)
            morale = max(0.0, row["morale"] - (0.2 if short else 0.0) - (0.15 if unpaid else 0.0))
            readiness = max(0.0, row["readiness"] - (0.15 if short else 0.0))
            db.execute(
                """UPDATE politics_forces SET supply_remaining=?,readiness=?,morale=?,revision=?,updated_at=?
                     WHERE campaign_id=? AND id=?""",
                (supply, readiness, morale, revision, self.e._now(), campaign_id, row["id"]),
            )
            if (short or unpaid) and morale <= 0.35:
                cohort = db.execute("SELECT count FROM population_cohorts WHERE campaign_id=? AND id=?",
                                    (campaign_id, row["source_cohort_id"])).fetchone()
                count = min(float(cohort["count"]), row["manpower"] * terms["desertion_fraction"])
                if count > 1e-9:
                    self.politics.apply_force_losses_db(
                        db, campaign_id, row["id"], count=count, loss_kind="desertion",
                        cause_kind="logistics", cause_id=f"upkeep:{when.date().isoformat()}",
                        revision=revision, when=when, emit=emit,
                    )
                    desertions += count
        return desertions

    def ration_need_db(self, db, campaign_id, force, state, when):
        return state["terms"]["daily_rations"] * (2 if self._besieging_db(db, campaign_id, force, when) else 1)

    def _besieging_db(self, db, campaign_id, force, when):
        if force["status"] != "deployed":
            return False
        from .civilization_polities import CivilizationPolityKernel

        raids = db.execute(
            """SELECT r.route_id,r.target_location_id FROM politics_raids r
                 JOIN politics_wars w ON w.campaign_id=r.campaign_id AND w.status='active'
                   AND w.id=json_extract(r.metadata_json,'$.civilization_polity.active_war_id')
                 WHERE r.campaign_id=? AND r.force_id=? AND r.status='planned' AND r.target_location_id=?
                 AND json_extract(r.metadata_json,'$.civilization_polity.siege_hours')>=24""",
            (campaign_id, force["id"], force["location_id"]),
        ).fetchall()
        return any(CivilizationPolityKernel(self.e)._deployment_evidence_db(
            db, campaign_id, force, raid["target_location_id"], when, route_id=raid["route_id"],
        ) for raid in raids)
