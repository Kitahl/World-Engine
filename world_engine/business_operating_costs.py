"""Opt-in operating lifecycle for existing Economy producers.

Authored overhead moves only through Economy's canonical owner balances. Paid
employment is observed through NPC life's jobs and reservations; NPC life stays
the sole wage writer.
"""

from __future__ import annotations

import math
import re
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any, Callable


BUSINESS_OPERATING_COST_KEY = "business_operating_cost_v1"
BUSINESS_EMPLOYMENT_PRODUCER_KEY = "business_producer_id"
MAX_OVERHEAD_LINES = 16
MAX_LINKED_JOBS = 100
MAX_PUBLIC_PENDING_PERIODS = 10_000
_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
_CURRENCY_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,40}$")
_EPSILON = 1e-9


class BusinessOperatingCostError(ValueError):
    """Stable owned-business lifecycle rejection."""


def _identifier(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value):
        raise BusinessOperatingCostError(f"{field} is invalid")
    return value


def _positive_amount(value: Any, field: str, maximum: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BusinessOperatingCostError(f"{field} is invalid")
    amount = float(value)
    if not math.isfinite(amount) or amount <= 0 or amount > maximum:
        raise BusinessOperatingCostError(f"{field} is invalid")
    return amount


def normalize_business_operating_cost_template(
    value: Any, *, maximum_amount: float
) -> dict[str, Any]:
    """Validate one inert, versioned authored operating-cost template."""

    if not isinstance(value, Mapping):
        raise BusinessOperatingCostError("business operating costs must be an object")
    if set(value) != {
        "cadence_hours", "currency_key", "max_catch_up_periods", "overhead"
    }:
        raise BusinessOperatingCostError("business operating costs are not exact")
    cadence = value["cadence_hours"]
    catch_up = value["max_catch_up_periods"]
    if isinstance(cadence, bool) or not isinstance(cadence, int) or not 1 <= cadence <= 720:
        raise BusinessOperatingCostError("business cost cadence is invalid")
    if isinstance(catch_up, bool) or not isinstance(catch_up, int) or not 1 <= catch_up <= 24:
        raise BusinessOperatingCostError("business cost catch-up bound is invalid")
    currency = value["currency_key"]
    if not isinstance(currency, str) or not _CURRENCY_RE.fullmatch(currency):
        raise BusinessOperatingCostError("business cost currency is invalid")
    raw_lines = value["overhead"]
    if not isinstance(raw_lines, list) or len(raw_lines) > MAX_OVERHEAD_LINES:
        raise BusinessOperatingCostError("business overhead lines are invalid")
    lines: list[dict[str, Any]] = []
    seen: set[str] = set()
    total = 0.0
    for raw in raw_lines:
        if not isinstance(raw, Mapping) or set(raw) != {
            "line_id", "label", "payee_kind", "payee_id", "amount"
        }:
            raise BusinessOperatingCostError("business overhead line is not exact")
        line_id = _identifier(raw["line_id"], "business overhead line")
        if line_id in seen:
            raise BusinessOperatingCostError("business overhead line is duplicated")
        seen.add(line_id)
        label = raw["label"]
        if not isinstance(label, str) or not label.strip() or len(label.strip()) > 100:
            raise BusinessOperatingCostError("business overhead label is invalid")
        payee_kind = raw["payee_kind"]
        if payee_kind not in {"character", "npc", "faction", "location"}:
            raise BusinessOperatingCostError("business overhead payee is invalid")
        amount = _positive_amount(raw["amount"], "business overhead amount", maximum_amount)
        total += amount
        if total > maximum_amount:
            raise BusinessOperatingCostError("business overhead total is invalid")
        lines.append({
            "line_id": line_id,
            "label": label.strip(),
            "payee_kind": payee_kind,
            "payee_id": _identifier(raw["payee_id"], "business overhead payee"),
            "amount": amount,
        })
    return {
        "cadence_hours": cadence,
        "currency_key": currency,
        "max_catch_up_periods": catch_up,
        "overhead": lines,
    }


class BusinessOperatingCostKernel:
    """Settle authored overhead and react to canonical payroll insolvency."""

    def __init__(self, engine: Any, economy: Any) -> None:
        self.e = engine
        self.economy = economy

    @staticmethod
    def _utc(value: str | datetime) -> datetime:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    def _producer_db(self, db: sqlite3.Connection, campaign_id: str, producer_id: str) -> sqlite3.Row:
        row = db.execute(
            "SELECT * FROM economy_producers WHERE campaign_id=? AND id=?",
            (campaign_id, producer_id),
        ).fetchone()
        if row is None:
            raise BusinessOperatingCostError("business is unavailable")
        return row

    def _template_db(self, producer: sqlite3.Row) -> dict[str, Any] | None:
        state = self.e._loads(producer["state_json"] or "{}")
        if not isinstance(state, dict):
            raise BusinessOperatingCostError("business state is invalid")
        raw = state.get(BUSINESS_OPERATING_COST_KEY)
        if raw is None:
            return None
        return normalize_business_operating_cost_template(
            raw, maximum_amount=self.economy.MAX_PRICE
        )

    def _payroll_summary_db(
        self, db: sqlite3.Connection, campaign_id: str, producer_id: str,
        owner_kind: str, owner_id: str,
    ) -> dict[str, Any]:
        rows = db.execute(
            """SELECT j.id,j.status,j.metadata_json,
                      COUNT(r.npc_id) AS reservation_count,
                      SUM(CASE WHEN j.status IN ('open','active') AND r.status='active' THEN 1 ELSE 0 END) AS active_count,
                      SUM(CASE WHEN j.status IN ('open','active') AND r.status='active' AND r.blocked_code='insufficient_funds' THEN 1 ELSE 0 END) AS insufficient_count,
                      COALESCE(SUM(CASE WHEN j.status IN ('open','active') AND r.status='active' THEN r.paid_amount ELSE 0 END),0) AS paid_amount
                 FROM npc_jobs j
                 JOIN economy_producers p
                   ON p.campaign_id=j.campaign_id AND p.id=? AND p.location_id=j.location_id
                 LEFT JOIN npc_job_reservations r
                   ON r.campaign_id=j.campaign_id AND r.job_id=j.id
                WHERE j.campaign_id=? AND json_valid(j.metadata_json)=1
                  AND json_extract(j.metadata_json,'$.business_producer_id')=?
                GROUP BY j.id,j.status,j.metadata_json ORDER BY j.id LIMIT ?""",
            (producer_id, campaign_id, producer_id, MAX_LINKED_JOBS + 1),
        ).fetchall()
        if len(rows) > MAX_LINKED_JOBS:
            raise BusinessOperatingCostError("business payroll links exceed the supported bound")
        result = {"linked_jobs": 0, "active_jobs": 0, "reservations": 0,
                  "active_workers": 0, "insufficient_funds": 0, "paid_amount": 0.0}
        for row in rows:
            metadata = self.e._loads(row["metadata_json"] or "{}")
            terms = metadata.get("employment_terms") if isinstance(metadata, dict) else None
            if not isinstance(terms, dict):
                continue
            if (str(terms.get("employer_kind") or "") != owner_kind
                    or str(terms.get("employer_id") or "") != owner_id):
                raise BusinessOperatingCostError("linked payroll employer does not own business")
            result["linked_jobs"] += 1
            result["active_jobs"] += int(str(row["status"]) in {"open", "active"})
            result["reservations"] += int(row["reservation_count"] or 0)
            result["active_workers"] += int(row["active_count"] or 0)
            result["insufficient_funds"] += int(row["insufficient_count"] or 0)
            result["paid_amount"] += float(row["paid_amount"] or 0.0)
        result["paid_amount"] = round(result["paid_amount"], 9)
        return result

    def _validate_lines_db(
        self, db: sqlite3.Connection, campaign_id: str, owner_kind: str,
        owner_id: str, terms: Mapping[str, Any], periods: int = 1,
    ) -> tuple[float, str | None]:
        total = 0.0
        currency = str(terms["currency_key"])
        failure: str | None = None
        by_payee: dict[tuple[str, str], float] = {}
        for line in terms["overhead"]:
            payee_kind, payee_id = str(line["payee_kind"]), str(line["payee_id"])
            if payee_kind == owner_kind and payee_id == owner_id:
                failure = failure or "self_payment"
            try:
                self.economy._validate_owner_db(db, campaign_id, payee_kind, payee_id)
            except (KeyError, TypeError, ValueError):
                failure = failure or "counterparty_unavailable"
            amount = float(line["amount"]) * periods
            if amount > self.economy.MAX_PRICE:
                failure = failure or "catch_up_amount_exceeds_bound"
            total += amount
            key = (payee_kind, payee_id)
            by_payee[key] = by_payee.get(key, 0.0) + amount
        if total > self.economy.MAX_PRICE:
            failure = failure or "catch_up_amount_exceeds_bound"
        for (payee_kind, payee_id), amount in by_payee.items():
            try:
                receiving = self.economy._balance_db(
                    db, campaign_id, payee_kind, payee_id, currency
                )
            except (KeyError, TypeError, ValueError):
                continue
            if receiving + amount > self.economy.MAX_PRICE + _EPSILON:
                failure = failure or "counterparty_balance_capacity"
        return round(total, 9), failure

    def _receipt_db(
        self, db: sqlite3.Connection, campaign_id: str, producer_id: str, *,
        settlement_key: str, due_world_time: str, status: str,
        failure_code: str | None, currency_key: str, total: float,
        result: Mapping[str, Any],
    ) -> None:
        now = self.e._now()
        db.execute(
            """INSERT INTO economy_business_cost_receipts(
                   campaign_id,producer_id,settlement_key,due_world_time,status,
                   failure_code,currency_key,total,result_json,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(campaign_id,producer_id,settlement_key) DO UPDATE SET
                   status=excluded.status,failure_code=excluded.failure_code,
                   total=excluded.total,result_json=excluded.result_json,
                   updated_at=excluded.updated_at""",
            (campaign_id, producer_id, settlement_key, due_world_time, status,
             failure_code, currency_key, total, self.e._dumps(dict(result)), now, now),
        )

    @staticmethod
    def _periods_due(last: datetime, when: datetime, cadence: timedelta) -> int:
        if when < last:
            raise BusinessOperatingCostError("business operating clock is invalid")
        return (when - last) // cadence

    def _settle_overhead_periods_db(
        self, db: sqlite3.Connection, campaign_id: str, producer: sqlite3.Row,
        terms: Mapping[str, Any], last: datetime, cadence: timedelta, periods: int,
    ) -> None:
        currency = str(terms["currency_key"])
        lines = terms["overhead"]
        period_total = round(sum(float(line["amount"]) for line in lines), 9)
        for period in range(periods):
            due_at = last + cadence * (period + 1)
            for line in lines:
                self.economy._transfer_balance_db(
                    db, campaign_id, str(producer["owner_kind"]),
                    str(producer["owner_id"]), str(line["payee_kind"]),
                    str(line["payee_id"]), currency, float(line["amount"]),
                )
            self._receipt_db(
                db, campaign_id, str(producer["id"]),
                settlement_key=f"overhead:{due_at.isoformat()}",
                due_world_time=due_at.isoformat(), status="settled", failure_code=None,
                currency_key=currency, total=period_total,
                result={"periods": 1, "lines": [
                    {"line_id": line["line_id"], "amount": line["amount"]}
                    for line in lines]},
            )

    def _pause_for_insolvency_db(
        self, db: sqlite3.Connection, campaign_id: str, producer: sqlite3.Row, *,
        when: datetime, code: str, due_world_time: str, currency_key: str,
        total: float, pending_periods: int,
        emit: Callable[..., None] | None,
    ) -> None:
        producer_id = str(producer["id"])
        db.execute(
            """UPDATE economy_business_operations
                  SET status='insolvent',failed_world_time=?,failure_code=?,
                      paused_world_time=?,updated_at=?
                WHERE campaign_id=? AND producer_id=? AND enabled=1""",
            (due_world_time, code, when.isoformat(), self.e._now(),
             campaign_id, producer_id),
        )
        self._receipt_db(
            db, campaign_id, producer_id,
            settlement_key=f"blocked:{due_world_time}",
            due_world_time=due_world_time, status="blocked", failure_code=code,
            currency_key=currency_key, total=total,
            result={"failure_code": code, "charged": False,
                    "pending_periods": max(0, int(pending_periods))},
        )
        if bool(producer["active"]):
            self.economy.set_production_active_db(
                db, campaign_id, asset_kind="producer", asset_id=producer_id,
                owner_kind=str(producer["owner_kind"]),
                owner_id=str(producer["owner_id"]),
                location_id=str(producer["location_id"]), active=False,
            )
        if emit:
            emit(
                "economy_business_insolvent",
                "An owned business paused because an operating obligation could not settle.",
                {"producer_id": producer_id, "failure_code": code,
                 "currency_key": currency_key, "required": total, "charged": False},
                str(producer["location_id"]), when, sensitivity="PRIVATE",
                scope_type="ENTITY", principal_kind=str(producer["owner_kind"]),
                principal_id=str(producer["owner_id"]),
            )

    def ensure_due_before_production_db(
        self, db: sqlite3.Connection, campaign_id: str, revision: int,
        when: datetime, producer: sqlite3.Row,
        emit: Callable[..., None] | None,
    ) -> bool:
        """Settle bounded due overhead immediately before recipe production."""

        producer_id = str(producer["id"])
        policy = db.execute(
            """SELECT * FROM economy_business_operations
                WHERE campaign_id=? AND producer_id=? AND enabled=1""",
            (campaign_id, producer_id),
        ).fetchone()
        if policy is None:
            return True
        if (str(policy["owner_kind"]) != str(producer["owner_kind"])
                or str(policy["owner_id"]) != str(producer["owner_id"])):
            self._pause_for_insolvency_db(
                db, campaign_id, producer, when=when, code="owner_changed",
                due_world_time=when.isoformat(), currency_key=str(policy["currency_key"]),
                total=0.0, pending_periods=0, emit=emit,
            )
            return False
        if str(policy["status"]) != "active":
            return False
        terms = normalize_business_operating_cost_template(
            self.e._loads(policy["terms_json"]), maximum_amount=self.economy.MAX_PRICE
        )
        last = self._utc(str(policy["last_settled_world_time"]))
        cadence = timedelta(hours=int(policy["cadence_hours"]))
        due_count = self._periods_due(last, when, cadence)
        payroll = self._payroll_summary_db(
            db, campaign_id, producer_id, str(producer["owner_kind"]),
            str(producer["owner_id"]),
        )
        if payroll["insufficient_funds"]:
            pending = due_count if terms["overhead"] else 0
            self._pause_for_insolvency_db(
                db, campaign_id, producer, when=when,
                code="payroll_insufficient_funds",
                due_world_time=(last + cadence if pending else when).isoformat(),
                currency_key=str(policy["currency_key"]), total=0.0,
                pending_periods=pending, emit=emit,
            )
            return False
        if due_count <= 0:
            return True
        if not terms["overhead"]:
            # Payroll-only policies observe canonical job settlement but do
            # not manufacture zero-value financial backlog or receipts.
            db.execute(
                """UPDATE economy_business_operations
                      SET last_settled_world_time=?,updated_at=?
                    WHERE campaign_id=? AND producer_id=?""",
                (when.isoformat(), self.e._now(), campaign_id, producer_id),
            )
            return True
        periods = min(due_count, int(policy["max_catch_up_periods"]))
        due = last + cadence
        total, failure = self._validate_lines_db(
            db, campaign_id, str(producer["owner_kind"]),
            str(producer["owner_id"]), terms, periods,
        )
        have = self.economy._balance_db(
            db, campaign_id, str(producer["owner_kind"]),
            str(producer["owner_id"]), str(policy["currency_key"]),
        )
        if failure or have + _EPSILON < total:
            self._pause_for_insolvency_db(
                db, campaign_id, producer, when=when,
                code=failure or "insufficient_operating_funds",
                due_world_time=due.isoformat(), currency_key=str(policy["currency_key"]),
                total=total, pending_periods=due_count, emit=emit,
            )
            return False
        self._settle_overhead_periods_db(db, campaign_id, producer, terms, last, cadence, periods)
        settled_through = last + cadence * periods
        db.execute(
            """UPDATE economy_business_operations
                  SET last_settled_world_time=?,failure_code=NULL,
                      failed_world_time=NULL,updated_at=?
                WHERE campaign_id=? AND producer_id=?""",
            (settled_through.isoformat(), self.e._now(), campaign_id, producer_id),
        )
        if periods and emit:
            emit(
                "economy_business_costs_settled",
                "An owned business settled operating costs.",
                {"producer_id": producer_id, "periods": periods, "total": total,
                 "currency_key": str(policy["currency_key"])},
                str(producer["location_id"]), when, sensitivity="PRIVATE",
                scope_type="ENTITY", principal_kind=str(producer["owner_kind"]),
                principal_id=str(producer["owner_id"]),
            )
        # Never let a bounded catch-up batch buy unbounded production. The
        # policy stays active (not insolvent), but this producer's recipe is
        # deferred until later canonical boundaries settle every older period.
        return due_count == periods

    def enable_db(
        self, db: sqlite3.Connection, campaign_id: str, producer_id: str
    ) -> dict[str, Any]:
        producer = self._producer_db(db, campaign_id, producer_id)
        template = self._template_db(producer)
        if template is None:
            raise BusinessOperatingCostError(
                "business has no authored operating-cost template"
            )
        for line in template["overhead"]:
            self.economy._validate_owner_db(
                db, campaign_id, str(line["payee_kind"]), str(line["payee_id"])
            )
            if (str(line["payee_kind"]) == str(producer["owner_kind"])
                    and str(line["payee_id"]) == str(producer["owner_id"])):
                raise BusinessOperatingCostError("business cannot pay overhead to itself")
        payroll = self._payroll_summary_db(
            db, campaign_id, producer_id, str(producer["owner_kind"]),
            str(producer["owner_id"]),
        )
        if not template["overhead"] and not payroll["active_jobs"]:
            raise BusinessOperatingCostError("business has no operating obligations")
        existing = db.execute(
            """SELECT enabled,status FROM economy_business_operations
                WHERE campaign_id=? AND producer_id=?""",
            (campaign_id, producer_id),
        ).fetchone()
        if existing is not None and bool(existing["enabled"]):
            return {"changed": False, "status": str(existing["status"]),
                    "payroll": payroll}
        now = self.economy._campaign_time_db(db, campaign_id)
        status = "active" if bool(producer["active"]) else "paused"
        db.execute(
            """INSERT INTO economy_business_operations(
                   campaign_id,producer_id,owner_kind,owner_id,enabled,status,
                   cadence_hours,currency_key,max_catch_up_periods,terms_json,
                   last_settled_world_time,paused_world_time,failed_world_time,
                   failure_code,updated_at)
               VALUES(?,?,?,?,1,?,?,?,?,?,?,?,NULL,NULL,?)
               ON CONFLICT(campaign_id,producer_id) DO UPDATE SET
                   owner_kind=excluded.owner_kind,owner_id=excluded.owner_id,
                   enabled=1,status=excluded.status,cadence_hours=excluded.cadence_hours,
                   currency_key=excluded.currency_key,
                   max_catch_up_periods=excluded.max_catch_up_periods,
                   terms_json=excluded.terms_json,
                   last_settled_world_time=excluded.last_settled_world_time,
                   paused_world_time=excluded.paused_world_time,
                   failed_world_time=NULL,failure_code=NULL,updated_at=excluded.updated_at""",
            (campaign_id, producer_id, str(producer["owner_kind"]),
             str(producer["owner_id"]), status, int(template["cadence_hours"]),
             str(template["currency_key"]), int(template["max_catch_up_periods"]),
             self.e._dumps(template), now.isoformat(),
             now.isoformat() if status == "paused" else None, self.e._now()),
        )
        return {"changed": True, "status": status, "payroll": payroll}

    def disable_db(
        self, db: sqlite3.Connection, campaign_id: str, producer_id: str
    ) -> dict[str, Any]:
        row = db.execute(
            """SELECT * FROM economy_business_operations
                WHERE campaign_id=? AND producer_id=?""",
            (campaign_id, producer_id),
        ).fetchone()
        if row is None or not bool(row["enabled"]):
            return {"changed": False, "status": "disabled"}
        if str(row["status"]) == "insolvent":
            raise BusinessOperatingCostError(
                "insolvent business must recover before disabling costs"
            )
        reference = self.economy._campaign_time_db(db, campaign_id)
        if str(row["status"]) == "paused":
            reference = self._utc(str(row["paused_world_time"]))
        last = self._utc(str(row["last_settled_world_time"]))
        if reference < last:
            raise BusinessOperatingCostError("business operating clock is invalid")
        cadence = timedelta(hours=int(row["cadence_hours"]))
        if int((reference - last) // cadence) > 0:
            # Disabling is an opt-out from future periods, never a way to erase
            # an already complete unpaid period or its exact due timestamp.
            raise BusinessOperatingCostError(
                "business has unsettled operating-cost periods"
            )
        db.execute(
            """UPDATE economy_business_operations
                  SET enabled=0,status='disabled',paused_world_time=NULL,updated_at=?
                WHERE campaign_id=? AND producer_id=?""",
            (self.e._now(), campaign_id, producer_id),
        )
        return {"changed": True, "status": "disabled"}

    def on_production_control_db(
        self, db: sqlite3.Connection, campaign_id: str, producer_id: str, *,
        active: bool, world_time: datetime,
    ) -> None:
        policy = db.execute(
            """SELECT * FROM economy_business_operations
                WHERE campaign_id=? AND producer_id=? AND enabled=1""",
            (campaign_id, producer_id),
        ).fetchone()
        if policy is None:
            return
        status = str(policy["status"])
        if not active and status == "active":
            db.execute(
                """UPDATE economy_business_operations
                      SET status='paused',paused_world_time=?,updated_at=?
                    WHERE campaign_id=? AND producer_id=?""",
                (world_time.isoformat(), self.e._now(), campaign_id, producer_id),
            )
            return
        if active and status == "insolvent":
            raise BusinessOperatingCostError(
                "insolvent business requires explicit recovery"
            )
        if active and status == "paused":
            paused = self._utc(str(policy["paused_world_time"]))
            last = self._utc(str(policy["last_settled_world_time"]))
            if not last <= paused <= world_time:
                raise BusinessOperatingCostError("business pause clock is invalid")
            shifted = last + (world_time - paused)
            db.execute(
                """UPDATE economy_business_operations
                      SET status='active',last_settled_world_time=?,
                          paused_world_time=NULL,updated_at=?
                    WHERE campaign_id=? AND producer_id=?""",
                (shifted.isoformat(), self.e._now(), campaign_id, producer_id),
            )

    def recover_db(
        self, db: sqlite3.Connection, campaign_id: str, producer_id: str
    ) -> dict[str, Any]:
        producer = self._producer_db(db, campaign_id, producer_id)
        policy = db.execute(
            """SELECT * FROM economy_business_operations
                WHERE campaign_id=? AND producer_id=? AND enabled=1""",
            (campaign_id, producer_id),
        ).fetchone()
        if policy is None or str(policy["status"]) != "insolvent":
            raise BusinessOperatingCostError("business does not require recovery")
        if (str(policy["owner_kind"]) != str(producer["owner_kind"])
                or str(policy["owner_id"]) != str(producer["owner_id"])):
            raise BusinessOperatingCostError("business owner changed")
        payroll = self._payroll_summary_db(
            db, campaign_id, producer_id, str(producer["owner_kind"]),
            str(producer["owner_id"]),
        )
        if payroll["insufficient_funds"]:
            raise BusinessOperatingCostError("canonical payroll remains unfunded")
        terms = normalize_business_operating_cost_template(
            self.e._loads(policy["terms_json"]), maximum_amount=self.economy.MAX_PRICE
        )
        base_total = sum(float(line["amount"]) for line in terms["overhead"])
        now = self.economy._campaign_time_db(db, campaign_id)
        paused = self._utc(str(policy["paused_world_time"]))
        last = self._utc(str(policy["last_settled_world_time"]))
        cadence = timedelta(hours=int(policy["cadence_hours"]))
        if now < paused:
            raise BusinessOperatingCostError("business pause clock is invalid")
        # The frozen clock also recovers legacy payroll blocks whose receipts
        # recorded zero pending periods even when overhead had already matured.
        pending = self._periods_due(last, paused, cadence) if terms["overhead"] else 0
        periods = min(int(policy["max_catch_up_periods"]), pending)
        currency = str(policy["currency_key"])
        total = 0.0
        if periods:
            total, failure = self._validate_lines_db(
                db, campaign_id, str(producer["owner_kind"]),
                str(producer["owner_id"]), terms, periods,
            )
            if failure:
                raise BusinessOperatingCostError(f"business recovery blocked: {failure}")
            have = self.economy._balance_db(
                db, campaign_id, str(producer["owner_kind"]),
                str(producer["owner_id"]), currency,
            )
            if have + _EPSILON < total:
                raise BusinessOperatingCostError("business recovery is unaffordable")
            self._settle_overhead_periods_db(
                db, campaign_id, producer, terms, last, cadence, periods,
            )
        failed_at = str(policy["failed_world_time"] or now.isoformat())
        self._receipt_db(
            db, campaign_id, producer_id,
            settlement_key=f"blocked:{failed_at}", due_world_time=failed_at,
            status="recovered", failure_code=None, currency_key=currency,
            total=total, result={"charged": total > 0, "periods": periods, "lines": [
                {"line_id": line["line_id"], "amount": line["amount"]}
                for line in terms["overhead"]] if periods else []},
        )
        settled_through = last + cadence * periods
        remaining = pending - periods
        if remaining:
            next_due = settled_through + cadence
            next_batch = min(remaining, int(policy["max_catch_up_periods"]))
            db.execute(
                """UPDATE economy_business_operations
                      SET last_settled_world_time=?,failed_world_time=?,
                          failure_code='operating_cost_backlog',updated_at=?
                    WHERE campaign_id=? AND producer_id=?""",
                (settled_through.isoformat(), next_due.isoformat(), self.e._now(),
                 campaign_id, producer_id),
            )
            self._receipt_db(
                db, campaign_id, producer_id,
                settlement_key=f"blocked:{next_due.isoformat()}",
                due_world_time=next_due.isoformat(), status="blocked",
                failure_code="operating_cost_backlog", currency_key=currency,
                total=round(base_total * next_batch, 9),
                result={"charged": False, "pending_periods": remaining,
                        "failure_code": "operating_cost_backlog"},
            )
            return {"status": "insolvent", "charged": total,
                    "currency_key": currency, "production_resumed": False,
                    "pending_periods": remaining, "payroll": payroll}
        resumed_cursor = settled_through + (now - paused) if terms["overhead"] else now
        db.execute(
            """UPDATE economy_business_operations
                  SET status='active',last_settled_world_time=?,
                      paused_world_time=NULL,failed_world_time=NULL,
                      failure_code=NULL,updated_at=?
                WHERE campaign_id=? AND producer_id=?""",
            (resumed_cursor.isoformat(), self.e._now(), campaign_id, producer_id),
        )
        changed = self.economy.set_production_active_db(
            db, campaign_id, asset_kind="producer", asset_id=producer_id,
            owner_kind=str(producer["owner_kind"]),
            owner_id=str(producer["owner_id"]),
            location_id=str(producer["location_id"]), active=True,
        )
        return {"status": "active", "charged": total,
                "currency_key": currency,
                "production_resumed": bool(changed["active"]),
                "payroll": payroll}

    def projection_db(
        self, db: sqlite3.Connection, campaign_id: str, producer: sqlite3.Row,
    ) -> dict[str, Any]:
        """Return owner-safe aggregate lifecycle status without employee IDs."""

        producer_id = str(producer["id"])
        try:
            template = self._template_db(producer)
        except BusinessOperatingCostError:
            template = None
        policy = db.execute(
            """SELECT * FROM economy_business_operations
                WHERE campaign_id=? AND producer_id=?""",
            (campaign_id, producer_id),
        ).fetchone()
        payroll = self._payroll_summary_db(
            db, campaign_id, producer_id, str(producer["owner_kind"]),
            str(producer["owner_id"]),
        )
        terms = None
        if policy is not None:
            terms = normalize_business_operating_cost_template(
                self.e._loads(policy["terms_json"]),
                maximum_amount=self.economy.MAX_PRICE,
            )
        elif template is not None:
            terms = template
        total = (
            sum(float(line["amount"]) for line in terms["overhead"])
            if terms else 0.0
        )
        currency = str(terms["currency_key"]) if terms else None
        balance = (
            self.economy._balance_db(
                db, campaign_id, str(producer["owner_kind"]),
                str(producer["owner_id"]), currency,
            )
            if currency else None
        )
        enabled = bool(policy and policy["enabled"])
        status = str(policy["status"]) if policy else "not_enabled"
        pending_raw = 0
        if enabled and status in {"active", "paused", "insolvent"} and terms and terms["overhead"]:
            now_world = (
                self._utc(str(policy["paused_world_time"]))
                if status in {"paused", "insolvent"}
                else self.economy._campaign_time_db(db, campaign_id)
            )
            last_world = self._utc(str(policy["last_settled_world_time"]))
            pending_raw = self._periods_due(
                last_world, now_world, timedelta(hours=int(policy["cadence_hours"])),
            )
        pending = min(pending_raw, MAX_PUBLIC_PENDING_PERIODS)
        actions: list[str] = []
        if template is not None and not enabled:
            actions.append("enable_lifecycle")
        if enabled and status != "insolvent" and pending_raw == 0:
            actions.append("disable_lifecycle")
        if enabled and status == "insolvent":
            actions.append("recover")
        return {
            "template_available": template is not None,
            "enabled": enabled,
            "status": status,
            "cadence_hours": int(terms["cadence_hours"]) if terms else None,
            "max_catch_up_periods": (
                int(terms["max_catch_up_periods"]) if terms else None
            ),
            "currency_key": currency,
            "overhead_per_period": round(total, 9),
            "overhead_lines": [
                {"line_id": line["line_id"], "label": line["label"],
                 "amount": line["amount"]}
                for line in (terms["overhead"] if terms else [])
            ],
            "owner_balance": balance,
            "next_period_affordable": (
                balance is not None and balance + _EPSILON >= total
            ),
            "last_settled_world_time": (
                str(policy["last_settled_world_time"]) if policy else None
            ),
            "failure_code": (
                str(policy["failure_code"])
                if policy and policy["failure_code"] else None
            ),
            "pending_periods": pending,
            "pending_periods_truncated": pending_raw > pending,
            "catch_up_deferred": status == "active" and pending_raw > 0,
            "payroll": payroll,
            "actions": actions,
        }


__all__ = [
    "BUSINESS_EMPLOYMENT_PRODUCER_KEY",
    "BUSINESS_OPERATING_COST_KEY",
    "BusinessOperatingCostError",
    "BusinessOperatingCostKernel",
    "normalize_business_operating_cost_template",
]
