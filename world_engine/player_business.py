"""Public management and bounded purchase of already-authored businesses.

This adapter creates no producer, market, recipe, facility, currency,
customer-demand, or revenue rule. It exposes local producer records
already owned by the controlled
character, plus faction-owned records only when the character holds the
organization's canonical resource-leader authority. A producer may also carry
one closed, fixed, public authored sale offer. Quote and purchase revalidate that
offer against the current local seller; purchase transfers existing currency and
only then changes the producer owner in the same transaction. Seller stock,
inventory, balances, and market stock are not part of the asset. One ``operate``
action supervises the existing business for one authored recipe interval through
the normal simulation scheduler. Pause/resume only switches that existing
schedule. The adapter reports actual output (including none) instead of
inventing a second production path.
An authored producer may carry an inert, versioned operating-cost template.
The owner can explicitly enable it; Economy then settles bounded overhead to
real canonical counterparties before production and pauses on insolvency. NPC
life remains the only payroll writer, while linked paid jobs contribute
aggregate solvency status. Owners can post and close local vacancies through
the same NPC Life employment system.
Character-owned output is connected back to existing local public markets only
through read-only canonical quote/sell proposals; Economy remains the writer.
Character owners can adjust their local markets' price multipliers. Economy
continues to derive item prices and settle customer trades.
"""

from __future__ import annotations

import hashlib
import math
import sqlite3
from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator

from .action_errors import ActionContractError
from . import commissions
from .business_operating_costs import BUSINESS_EMPLOYMENT_PRODUCER_KEY
from .business_routes import PLAYER_SUPPLY_APPROVAL, PLAYER_SUPPLY_OFFER, resolve_player_supply_db
from .business_services import LODGING_SALES_OPEN, PLAYER_LODGING_PAYMENT, lodging_sales_open
from .economy import EconomyKernel
from .npc_life import MAX_SHIFT_MINUTES, NpcLifeKernel
from .public_action_registry import DiscoveryProjection, PublicActionProvider
from .public_visibility import public_location, public_visibility_sql
from .simulation import SimulationKernel

PLAYER_BUSINESS_VERSION = "WE-PLAYER-BUSINESS-1.5"
MAX_PUBLIC_BUSINESSES = 100
MAX_MANAGED_MARKET_QUOTES = 8
_EPSILON = 1e-9
BUSINESS_SALE_OFFER_KEY = "player_business_sale_offer"
_STAFFING_POST_KEY = "player_business_vacancy_v1"
_STAFFING_ACTIONS = {"post_vacancy", "close_vacancy"}
_WAGE_CURRENCY = "gp"
_DEFAULT_WAGE = 1.0
_DEFAULT_SHIFT_MINUTES = 60


class PlayerBusinessError(ValueError):
    """Stable rejection at the player/business boundary."""


def _finite_positive(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise PlayerBusinessError(f"{field} is unavailable")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise PlayerBusinessError(f"{field} is unavailable") from exc
    if not math.isfinite(number) or number <= 0:
        raise PlayerBusinessError(f"{field} is unavailable")
    return number


Identifier = Annotated[
    str,
    StringConstraints(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$"),
]
CurrencyKey = Annotated[
    str,
    StringConstraints(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9_.:-]+$"),
]


class _ContractModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, validate_default=True, allow_inf_nan=False
    )


class _BusinessOptions(_ContractModel):
    action: Literal["options"]


class _BusinessTarget(_ContractModel):
    action: Literal[
        "status", "operate", "pause", "resume",
        "enable_lifecycle", "disable_lifecycle", "recover",
    ]
    producer_id: Identifier


class _BusinessSaleTarget(_ContractModel):
    action: Literal["quote", "purchase"]
    producer_id: Identifier
    offer_id: Identifier


class _BusinessPostVacancy(_ContractModel):
    action: Literal["post_vacancy"]
    producer_id: Identifier
    wage_amount: Annotated[float, Field(ge=0.01, le=EconomyKernel.MAX_PRICE)]
    shift_minutes: Annotated[int, Field(ge=1, le=MAX_SHIFT_MINUTES)]


class _BusinessCloseVacancy(_ContractModel):
    action: Literal["close_vacancy"]
    producer_id: Identifier
    job_id: Identifier


class _BusinessMarketPrices(_ContractModel):
    action: Literal["set_market_prices"]
    market_id: Identifier
    buy_markup: Annotated[
        float, Field(gt=0, le=EconomyKernel.MAX_RATE, description="Multiplier on the price customers pay.")
    ]
    sell_discount: Annotated[
        float, Field(ge=0, le=EconomyKernel.MAX_RATE, description="Multiplier on the price the market pays. Cannot exceed buy_markup.")
    ]

    @model_validator(mode="after")
    def check_spread(self) -> _BusinessMarketPrices:
        if self.sell_discount > self.buy_markup:
            raise ValueError("sell_discount cannot exceed buy_markup")
        return self


class _BusinessServiceTerms(_ContractModel):
    action: Literal["set_service_terms"]
    service_id: Identifier
    price: Annotated[float, Field(gt=0, le=EconomyKernel.MAX_PRICE)]
    open: bool


class _BusinessSupplyAgreement(_ContractModel):
    action: Literal["set_supply_agreement"]
    agreement_id: Identifier
    enabled: bool


class _PlaceCommission(_ContractModel):
    action: Literal["place_commission"]
    quantity: Annotated[float, Field(gt=0, le=EconomyKernel.MAX_QUANTITY)]
    market_id: Identifier
    offer_id: Identifier


class _CommissionStep(_ContractModel):
    action: Literal["prepare_commission", "finish_commission", "dispatch_commission",
                    "collect_commission", "cancel_commission"]
    order_id: Identifier


class _AuthoredBusinessSaleOffer(_ContractModel):
    offer_id: Identifier
    seller_kind: Literal["npc", "faction", "location"]
    seller_id: Identifier
    price: Annotated[float, Field(gt=0, le=EconomyKernel.MAX_PRICE)]
    currency_key: CurrencyKey
    availability: Literal["public"]


BusinessContract = Annotated[
    _BusinessOptions | _BusinessTarget | _BusinessSaleTarget
    | _BusinessPostVacancy | _BusinessCloseVacancy | _BusinessMarketPrices | _BusinessServiceTerms
    | _BusinessSupplyAgreement | _PlaceCommission | _CommissionStep,
    Field(discriminator="action"),
]


def normalize_business_sale_offer(
    raw: Any,
    *,
    expected_seller_kind: str | None = None,
    expected_seller_id: str | None = None,
) -> dict[str, Any]:
    """Validate one fixed authored producer sale without creating its parties."""

    if not isinstance(raw, Mapping):
        raise PlayerBusinessError("business sale offer must be an object")
    price = raw.get("price")
    if isinstance(price, bool) or not isinstance(price, (int, float)):
        raise PlayerBusinessError("business sale offer is invalid")
    normalized_price = _finite_positive(price, "business sale price")
    if normalized_price > EconomyKernel.MAX_PRICE:
        raise PlayerBusinessError("business sale offer is invalid")
    values = dict(raw)
    values["price"] = normalized_price
    try:
        offer = _AuthoredBusinessSaleOffer.model_validate(values, strict=True)
    except ValidationError as exc:
        raise PlayerBusinessError("business sale offer is invalid") from exc
    result = offer.model_dump(mode="python")
    if (
        expected_seller_kind is not None
        and result["seller_kind"] != expected_seller_kind
    ):
        raise PlayerBusinessError("business sale offer seller does not own producer")
    if expected_seller_id is not None and result["seller_id"] != expected_seller_id:
        raise PlayerBusinessError("business sale offer seller does not own producer")
    return result


class PlayerBusinessKernel:
    """Discover and control authorized real local producers."""

    _FIELDS: ClassVar[dict[str, frozenset[str]]] = {
        "options": frozenset(),
        "status": frozenset({"producer_id"}),
        "operate": frozenset({"producer_id"}),
        "pause": frozenset({"producer_id"}),
        "resume": frozenset({"producer_id"}),
        "enable_lifecycle": frozenset({"producer_id"}),
        "disable_lifecycle": frozenset({"producer_id"}),
        "recover": frozenset({"producer_id"}),
        "quote": frozenset({"producer_id", "offer_id"}),
        "purchase": frozenset({"producer_id", "offer_id"}),
        "post_vacancy": frozenset({"producer_id", "wage_amount", "shift_minutes"}),
        "close_vacancy": frozenset({"producer_id", "job_id"}),
        "set_market_prices": frozenset({"market_id", "buy_markup", "sell_discount"}),
        "set_service_terms": frozenset({"service_id", "price", "open"}),
        **{key: frozenset({"order_id"}) for key in commissions.ACTIONS},
        "place_commission": frozenset({"market_id", "offer_id", "quantity"}),
        "set_supply_agreement": frozenset({"agreement_id", "enabled"}),
    }

    def __init__(self, engine: Any) -> None:
        self.e = engine
        self.economy = EconomyKernel(engine)

    def _id(self, value: Any, field: str) -> str:
        try:
            return self.e._clean_id(str(value or ""))
        except (TypeError, ValueError) as exc:
            raise PlayerBusinessError(f"{field} is unavailable") from exc

    def _actor_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> sqlite3.Row:
        actor_id = self._id(actor_id, "actor")
        row = db.execute(
            "SELECT id,status,hp,location FROM characters WHERE campaign_id=? AND id=?",
            (campaign_id, actor_id),
        ).fetchone()
        if (
            row is None
            or str(row["status"] or "") != "alive"
            or int(row["hp"] or 0) <= 0
            or not str(row["location"] or "")
        ):
            raise PlayerBusinessError("business is unavailable")
        slot = db.execute(
            "SELECT active_character_id FROM save_slots WHERE campaign_id=? AND status='active'",
            (campaign_id,),
        ).fetchone()
        if slot is None or str(slot["active_character_id"] or "") != actor_id:
            raise PermissionError("PLAYER_BUSINESS_ACTOR_NOT_ACTIVE_SAVE_CHARACTER")
        return row

    def _require_not_in_combat_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> None:
        from .action_references import _active_actor_combat_ids_db

        if _active_actor_combat_ids_db(self.e, db, campaign_id, actor_id):
            raise PlayerBusinessError("business is unavailable")

    def _recipe_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        recipe_id: str,
        owner_kind: str,
        owner_id: str,
    ) -> dict[str, Any]:
        recipe = db.execute(
            """SELECT id,inputs_json,output_item_id,output_qty,hours
                 FROM recipes WHERE campaign_id=? AND id=?""",
            (campaign_id, recipe_id),
        ).fetchone()
        if recipe is None:
            raise PlayerBusinessError("business is unavailable")
        try:
            raw_inputs = self.e._loads(recipe["inputs_json"] or "{}")
        except (TypeError, ValueError) as exc:
            raise PlayerBusinessError("business is unavailable") from exc
        # A zero-input recipe would let a player manufacture stock without a
        # funded input ledger, so it is deliberately outside this adapter.
        if (
            not isinstance(raw_inputs, Mapping)
            or not raw_inputs
            or len(raw_inputs) > 32
        ):
            raise PlayerBusinessError("business is unavailable")
        inputs: list[dict[str, Any]] = []
        funded = True
        for raw_item_id, raw_qty in sorted(
            raw_inputs.items(), key=lambda item: str(item[0])
        ):
            item_id = self._id(raw_item_id, "recipe input")
            quantity = _finite_positive(raw_qty, "recipe input")
            item = db.execute(
                "SELECT name FROM item_defs WHERE campaign_id=? AND id=?",
                (campaign_id, item_id),
            ).fetchone()
            if item is None:
                raise PlayerBusinessError("business is unavailable")
            owned = self.economy._inventory_qty_db(
                db, campaign_id, owner_kind, owner_id, item_id
            )
            available = owned + _EPSILON >= quantity
            funded = funded and available
            inputs.append(
                {
                    "item_id": item_id,
                    "name": str(item["name"]),
                    "quantity": quantity,
                    "owned_quantity": owned,
                    "available": available,
                }
            )
        output_item_id = self._id(recipe["output_item_id"], "recipe output")
        output_quantity = _finite_positive(recipe["output_qty"], "recipe output")
        output = db.execute(
            "SELECT name FROM item_defs WHERE campaign_id=? AND id=?",
            (campaign_id, output_item_id),
        ).fetchone()
        if output is None:
            raise PlayerBusinessError("business is unavailable")
        duration_minutes = math.ceil(
            _finite_positive(recipe["hours"], "recipe hours") * 60
        )
        if not 1 <= duration_minutes <= 1440:
            raise PlayerBusinessError("business is unavailable")
        return {
            "recipe_id": str(recipe["id"]),
            "inputs": inputs,
            "output": {
                "item_id": output_item_id,
                "name": str(output["name"]),
                "quantity": output_quantity,
            },
            "duration_minutes": duration_minutes,
            "funded": funded,
        }

    def _authorize_owner_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        owner_kind: str,
        owner_id: str,
    ) -> None:
        if owner_kind == "character" and owner_id == actor_id:
            return
        if owner_kind == "faction":
            from .organizations import OrganizationKernel

            try:
                OrganizationKernel(self.e)._require_resource_leader_db(
                    db, campaign_id, owner_id, "character", actor_id
                )
            except (KeyError, PermissionError, TypeError, ValueError) as exc:
                raise PlayerBusinessError("business is unavailable") from exc
            return
        raise PlayerBusinessError("business is unavailable")

    def _controlled_factions_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str
    ) -> list[str]:
        from .organizations import OrganizationKernel

        organizations = OrganizationKernel(self.e)
        controlled: list[str] = []
        rows = db.execute(
            """SELECT DISTINCT faction_id FROM organization_roles
                WHERE campaign_id=? AND holder_kind='character' AND holder_id=?
                ORDER BY faction_id""",
            (campaign_id, actor_id),
        ).fetchall()
        for row in rows:
            faction_id = str(row["faction_id"])
            try:
                organizations._require_resource_leader_db(
                    db, campaign_id, faction_id, "character", actor_id
                )
            except (KeyError, PermissionError, TypeError, ValueError):
                continue
            controlled.append(faction_id)
        return controlled

    def _producer_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        producer_id: str,
        actor_id: str,
        *,
        require_active: bool,
    ) -> tuple[sqlite3.Row, dict[str, Any]]:
        actor = self._actor_db(db, campaign_id, actor_id)
        producer_id = self._id(producer_id, "producer")
        producer = db.execute(
            """SELECT id,location_id,owner_kind,owner_id,recipe_id,
                      batches_per_day,work_credit,active,last_processed_world_time,
                      state_json
                 FROM economy_producers
                WHERE campaign_id=? AND id=?""",
            (campaign_id, producer_id),
        ).fetchone()
        if producer is None:
            raise PlayerBusinessError("business is unavailable")
        owner_kind, owner_id = str(producer["owner_kind"]), str(producer["owner_id"])
        self._authorize_owner_db(
            db, campaign_id, actor_id, owner_kind, owner_id
        )
        if (
            str(producer["location_id"]) != str(actor["location"])
            or (require_active and not bool(producer["active"]))
        ):
            raise PlayerBusinessError("business is unavailable")
        config = db.execute(
            "SELECT enabled,production_enabled FROM economy_config WHERE campaign_id=?",
            (campaign_id,),
        ).fetchone()
        if (
            config is None
            or not bool(config["enabled"])
            or not bool(config["production_enabled"])
        ):
            raise PlayerBusinessError("business is unavailable")
        return producer, self._recipe_db(
            db, campaign_id, str(producer["recipe_id"]), owner_kind, owner_id
        )

    @staticmethod
    def _asset_sale_terms() -> dict[str, Any]:
        return {
            "asset_scope": "producer_only",
            "seller_inventory_transfers": False,
            "seller_balance_transfers": False,
            "market_stock_transfers": False,
            "buyer_supplies_recipe_inputs": True,
            "accrued_work_credit_transfers_with_producer": True,
            "local_aggregate_labor_configuration_remains_with_producer": True,
        }

    @staticmethod
    def _table_exists_db(db: sqlite3.Connection, table: str) -> bool:
        return db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone() is not None

    def _sale_offer_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        producer_id: str,
        actor_id: str,
        *,
        offer_id: str | None,
    ) -> tuple[sqlite3.Row, dict[str, Any], dict[str, Any], str]:
        actor = self._actor_db(db, campaign_id, actor_id)
        producer_id = self._id(producer_id, "producer")
        producer = db.execute(
            """SELECT id,location_id,owner_kind,owner_id,recipe_id,
                      batches_per_day,work_credit,max_batches_per_step,active,
                      last_processed_world_time,state_json
                 FROM economy_producers WHERE campaign_id=? AND id=?""",
            (campaign_id, producer_id),
        ).fetchone()
        if producer is None or str(producer["location_id"]) != str(actor["location"]):
            raise PlayerBusinessError("business is unavailable")
        config = db.execute(
            "SELECT enabled,production_enabled FROM economy_config WHERE campaign_id=?",
            (campaign_id,),
        ).fetchone()
        if (
            config is None
            or not bool(config["enabled"])
            or not bool(config["production_enabled"])
        ):
            raise PlayerBusinessError("business is unavailable")
        try:
            state = self.e._loads(producer["state_json"] or "{}")
        except (TypeError, ValueError) as exc:
            raise PlayerBusinessError("business is unavailable") from exc
        if not isinstance(state, dict) or BUSINESS_SALE_OFFER_KEY not in state:
            raise PlayerBusinessError("business is unavailable")
        owner_kind = str(producer["owner_kind"])
        owner_id = str(producer["owner_id"])
        try:
            offer = normalize_business_sale_offer(
                state[BUSINESS_SALE_OFFER_KEY],
                expected_seller_kind=owner_kind,
                expected_seller_id=owner_id,
            )
            self.economy._validate_owner_db(
                db, campaign_id, offer["seller_kind"], offer["seller_id"]
            )
        except (KeyError, PlayerBusinessError, TypeError, ValueError) as exc:
            raise PlayerBusinessError("business is unavailable") from exc
        if offer_id is not None and offer["offer_id"] != self._id(offer_id, "offer"):
            raise PlayerBusinessError("business is unavailable")

        if offer["seller_kind"] == "npc":
            seller = db.execute(
                f"""SELECT name FROM npcs WHERE campaign_id=? AND id=?
                    AND location=? AND status='alive' AND hp>0
                    AND {public_visibility_sql("stats_json")}""",
                (
                    campaign_id,
                    offer["seller_id"],
                    str(producer["location_id"]),
                ),
            ).fetchone()
        elif offer["seller_kind"] == "faction":
            seller = db.execute(
                f"""SELECT name FROM factions WHERE campaign_id=? AND id=?
                    AND {public_visibility_sql("state_json")}""",
                (campaign_id, offer["seller_id"]),
            ).fetchone()
        else:
            seller = db.execute(
                """SELECT name,state_json FROM locations WHERE campaign_id=? AND id=?
                    AND id=?""",
                (
                    campaign_id,
                    offer["seller_id"],
                    str(producer["location_id"]),
                ),
            ).fetchone()
            if seller is not None and not public_location(self.e._loads(seller["state_json"])):
                raise PlayerBusinessError("business is unavailable")
        if seller is None:
            raise PlayerBusinessError("business is unavailable")

        campaign = db.execute(
            "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        try:
            processed_at = self.economy._utc(
                datetime.fromisoformat(str(producer["last_processed_world_time"]))
            )
            current_time = self.economy._utc(
                datetime.fromisoformat(str(campaign["world_time"]))
            )
        except (AttributeError, TypeError, ValueError) as exc:
            raise PlayerBusinessError("business is unavailable") from exc
        if bool(producer["active"]) and processed_at != current_time:
            # Never transfer an unprocessed seller interval that would later be
            # applied against the buyer's inputs. Normal simulation must catch
            # the active producer up before its offer becomes usable again.
            raise PlayerBusinessError("business is unavailable")

        # An item-strategy policy retains NPC-owner authority over its producer,
        # even while disabled.  Transferring that producer would strand or later
        # reactivate the controller under the wrong owner, so the offer declines.
        if self._table_exists_db(db, "item_strategy_production_policies") and db.execute(
            """SELECT 1 FROM item_strategy_production_policies
               WHERE campaign_id=? AND producer_id=? LIMIT 1""",
            (campaign_id, producer_id),
        ).fetchone():
            raise PlayerBusinessError("business is unavailable")
        if self._table_exists_db(db, "economy_business_operations") and db.execute(
            """SELECT 1 FROM economy_business_operations
                WHERE campaign_id=? AND producer_id=? AND enabled=1 LIMIT 1""",
            (campaign_id, producer_id),
        ).fetchone():
            # An enabled lifecycle may have unsettled obligations and is bound
            # to its current canonical payer. It must be disabled while solvent
            # before the producer can be offered to another owner.
            raise PlayerBusinessError("business is unavailable")
        if owner_kind == "faction" and any(
            job["producer_id"] == producer_id for job in self._staffing_posts_db(db, campaign_id, producer)
        ):
            # A player-posted employment contract stays with its payer.
            raise PlayerBusinessError("business is unavailable")

        try:
            # Project the recipe against the prospective buyer. Seller stock is
            # deliberately irrelevant to the quote and never crosses ownership.
            recipe_summary = self._recipe_db(
                db,
                campaign_id,
                str(producer["recipe_id"]),
                "character",
                actor_id,
            )
            self.economy._number(
                "producer rate",
                producer["batches_per_day"],
                minimum=0.0,
                maximum=self.economy.MAX_RATE,
            )
            self.economy._number(
                "producer work credit",
                producer["work_credit"],
                minimum=0.0,
                maximum=1001.0,
            )
            self.economy._integer(
                "producer max batches",
                producer["max_batches_per_step"],
                minimum=1,
                maximum=1000,
            )
            workers_required = self.economy._number(
                "workers_required",
                state.get("workers_required", 0.0),
                minimum=0.0,
                maximum=self.economy.MAX_RATE,
            )
            recipe_summary["labor"] = {
                "workers_required": workers_required,
                "occupation": str(state.get("occupation") or "general")[:100],
            }
        except (PlayerBusinessError, TypeError, ValueError) as exc:
            raise PlayerBusinessError("business is unavailable") from exc
        return producer, offer, recipe_summary, str(seller["name"])

    def _sale_offer_projection_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        producer: sqlite3.Row,
        offer: Mapping[str, Any],
        recipe: Mapping[str, Any],
        seller_name: str,
    ) -> dict[str, Any]:
        currency_key = str(offer["currency_key"])
        price = float(offer["price"])
        balance = self.economy._balance_db(
            db, campaign_id, "character", actor_id, currency_key
        )
        return {
            "offer_id": str(offer["offer_id"]),
            "producer_id": str(producer["id"]),
            "location_id": str(producer["location_id"]),
            "seller": {
                "kind": str(offer["seller_kind"]),
                "id": str(offer["seller_id"]),
                "name": seller_name,
            },
            "price": price,
            "currency_key": currency_key,
            "buyer_balance": balance,
            "affordable": balance + _EPSILON >= price,
            "active": bool(producer["active"]),
            "batches_per_day": float(producer["batches_per_day"]),
            "work_credit": float(producer["work_credit"]),
            "recipe": dict(recipe),
            "terms": self._asset_sale_terms(),
            "actions": ["quote", "purchase"],
        }

    def _acquisition_offers_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        location_id: str,
    ) -> tuple[list[dict[str, Any]], bool]:
        rows = db.execute(
            """SELECT id FROM economy_producers
               WHERE campaign_id=? AND location_id=? ORDER BY id""",
            (campaign_id, location_id),
        )
        offers: list[dict[str, Any]] = []
        for row in rows:
            try:
                producer, offer, recipe, seller_name = self._sale_offer_db(
                    db,
                    campaign_id,
                    str(row["id"]),
                    actor_id,
                    offer_id=None,
                )
                offers.append(
                    self._sale_offer_projection_db(
                        db,
                        campaign_id,
                        actor_id,
                        producer,
                        offer,
                        recipe,
                        seller_name,
                    )
                )
            except (
                KeyError,
                PermissionError,
                PlayerBusinessError,
                TypeError,
                ValueError,
            ):
                continue
            if len(offers) > MAX_PUBLIC_BUSINESSES:
                break
        return offers[:MAX_PUBLIC_BUSINESSES], len(offers) > MAX_PUBLIC_BUSINESSES

    def _owned_market_db(self, db, campaign_id, actor_id, market_id) -> sqlite3.Row:
        actor = self._actor_db(db, campaign_id, actor_id)
        market = self.economy._market_db(db, campaign_id, self._id(market_id, "market"))
        if (
            market["owner_kind"] != "character" or market["owner_id"] != actor_id
            or market["location_id"] != actor["location"]
        ):
            raise PlayerBusinessError("market is unavailable")
        return market

    def _managed_quotes_db(self, db, campaign_id, market_id, *, validate_all=False) -> list[dict[str, Any]]:
        samples = []
        for row in db.execute(
            """SELECT item_id FROM economy_market_items
                WHERE campaign_id=? AND market_id=? AND enabled=1 ORDER BY item_id LIMIT ?""",
            (campaign_id, market_id, -1 if validate_all else MAX_MANAGED_MARKET_QUOTES),
        ):
            try:
                quote = self.economy._quote_db(db, campaign_id, market_id, row["item_id"])
            except (KeyError, ValueError):
                if validate_all:
                    raise
                continue
            if len(samples) < MAX_MANAGED_MARKET_QUOTES:
                samples.append({key: quote[key] for key in ("item_id", "name", "stock", "buy_price", "sell_price")})
        return samples

    @staticmethod
    def _market_price_actions(market) -> list[dict[str, Any]]:
        actions = []
        for factor, label in ((0.9, "Lower"), (1.1, "Raise")):
            buy_markup = round(float(market["buy_markup"]) * factor, 6)
            sell_discount = round(float(market["sell_discount"]) * factor, 6)
            if not 0 < buy_markup <= EconomyKernel.MAX_RATE or not 0 <= sell_discount <= buy_markup:
                continue
            if (buy_markup, sell_discount) == (market["buy_markup"], market["sell_discount"]):
                continue
            actions.append({
                "label": f"{label} prices · {market['name']} · customers pay {buy_markup:g}× · shop pays {sell_discount:g}×",
                "capability": "player.business.interact",
                "parameters": {"action": "set_market_prices", "market_id": market["id"],
                               "buy_markup": buy_markup, "sell_discount": sell_discount},
            })
        return actions

    def _markets_db(
        self, db: sqlite3.Connection, campaign_id: str, actor_id: str, location_id: str
    ) -> list[dict[str, Any]]:
        rows = db.execute(
            """SELECT id,name,currency_key,visibility,buy_markup,sell_discount
                 FROM economy_markets
                WHERE campaign_id=? AND owner_kind='character' AND owner_id=?
                  AND location_id=? AND active=1
                ORDER BY id LIMIT ?""",
            (campaign_id, actor_id, location_id, MAX_PUBLIC_BUSINESSES),
        ).fetchall()
        return [
            {
                "market_id": str(row["id"]),
                "name": str(row["name"]),
                "currency_key": str(row["currency_key"]),
                "visibility": str(row["visibility"]),
                "buy_markup": float(row["buy_markup"]),
                "sell_discount": float(row["sell_discount"]),
                "quotes": self._managed_quotes_db(db, campaign_id, row["id"]),
                "actions": self._market_price_actions(row),
                "balance": self.economy._balance_db(
                    db, campaign_id, "character", actor_id, str(row["currency_key"])
                ),
            }
            for row in rows
        ]

    def _set_market_prices_db(self, db, campaign_id, actor_id, values, operation_id, fingerprint) -> dict[str, Any]:
        market_id = values["market_id"]
        market = self._owned_market_db(db, campaign_id, actor_id, market_id)
        buy_markup, sell_discount = values["buy_markup"], values["sell_discount"]
        previous = (float(market["buy_markup"]), float(market["sell_discount"]))
        changed = (buy_markup, sell_discount) != previous
        if changed:
            db.execute(
                """UPDATE economy_markets SET buy_markup=?,sell_discount=?,updated_at=?
                     WHERE campaign_id=? AND id=?""",
                (buy_markup, sell_discount, self.e._now(), campaign_id, market_id),
            )
        # The transaction rolls back a policy with any invalid live quote.
        quotes = self._managed_quotes_db(db, campaign_id, market_id, validate_all=True)
        campaign = db.execute(
            "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        revision = self.e._next_revision(db, campaign_id) if changed else int(campaign["revision"])
        result = {
            "version": PLAYER_BUSINESS_VERSION, "action": "set_market_prices", "status": "market_prices_updated",
            "success": True, "changed": changed, "market_id": market_id, "currency_key": market["currency_key"],
            "previous_buy_markup": previous[0], "previous_sell_discount": previous[1],
            "buy_markup": buy_markup, "sell_discount": sell_discount, "quotes": quotes,
            "duration_minutes": 0, "revision": revision,
        }
        self.economy._record_tx_db(
            db, campaign_id, revision, kind="player_business_prices", world_time=campaign["world_time"],
            tx_key=operation_id, actor_kind="character", actor_id=actor_id, request_fingerprint=fingerprint,
            market_id=market_id, currency_key=market["currency_key"], result=result,
        )
        return result

    def _supply_agreement_db(self, db, campaign_id, actor_id, agreement_id):
        link = db.execute(
            "SELECT * FROM economy_supply_links WHERE campaign_id=? AND id=?",
            (campaign_id, self._id(agreement_id, "supply agreement")),
        ).fetchone()
        if link is None:
            raise PlayerBusinessError("supply agreement is unavailable")
        self._owned_market_db(db, campaign_id, actor_id, link["dest_market_id"])
        state = self.e._loads(link["state_json"] or "{}")
        if not isinstance(state, dict):
            raise PlayerBusinessError("supply agreement is unavailable")
        source, dest, route, limits, fingerprint = resolve_player_supply_db(
            self.economy, db, campaign_id, link, state,
        )
        return link, state, source, dest, route, limits, fingerprint

    def _supply_status_db(self, db, campaign_id, resolved) -> dict[str, Any]:
        link, state, source, dest, route, limits, fingerprint = resolved
        agreement_id = str(link["id"])
        enabled = bool(link["enabled"]) and state.get(PLAYER_SUPPLY_APPROVAL) == fingerprint
        latest = db.execute(
            """SELECT id AS shipment_id,status,qty,eta_world_time,goods_value,shipping_cost
                 FROM economy_shipments WHERE campaign_id=? AND supply_link_id=?
                  AND to_owner_kind='character' AND to_owner_id=? AND item_id=?
                ORDER BY depart_world_time DESC,id DESC LIMIT 1""",
            (campaign_id, agreement_id, dest["owner_id"], link["item_id"]),
        ).fetchone()
        item = db.execute(
            "SELECT name FROM item_defs WHERE campaign_id=? AND id=?", (campaign_id, link["item_id"])
        ).fetchone()
        return {
            "agreement_id": agreement_id, "source_market_id": source["id"], "source_name": source["name"],
            "destination_market_id": dest["id"], "destination_name": dest["name"], "item_id": link["item_id"],
            "item_name": item["name"], "enabled": enabled, "currency_key": dest["currency_key"],
            "stock": self.economy._inventory_qty_db(db, campaign_id, "character", dest["owner_id"], link["item_id"]),
            "reorder_point": link["reorder_point"], "reorder_qty": link["reorder_qty"], "source_reserve": link["source_reserve"],
            "route_id": route["id"], "travel_hours": route["travel_hours"], "risk": route["risk"], **limits,
            "latest_shipment": dict(latest) if latest else None,
            "actions": [{
                "label": f"{'Pause' if enabled else 'Accept'} {item['name']} supply · {source['name']} to {dest['name']}",
                "capability": "player.business.interact",
                "parameters": {"action": "set_supply_agreement", "agreement_id": agreement_id, "enabled": not enabled},
            }],
        }

    def _supply_agreements_db(self, db, campaign_id, actor) -> list[dict[str, Any]]:
        agreements = []
        for candidate in db.execute(
            """SELECT l.id FROM economy_supply_links l JOIN economy_markets m
                 ON m.campaign_id=l.campaign_id AND m.id=l.dest_market_id
                WHERE l.campaign_id=? AND m.location_id=? AND m.owner_kind='character' AND m.owner_id=?
                  AND json_extract(l.state_json,?) IS NOT NULL ORDER BY l.id LIMIT ?""",
            (campaign_id, actor["location"], actor["id"], f"$.{PLAYER_SUPPLY_OFFER}", MAX_PUBLIC_BUSINESSES),
        ):
            try:
                agreement = self._supply_agreement_db(db, campaign_id, actor["id"], candidate["id"])
            except (KeyError, TypeError, ValueError):
                continue
            agreements.append(self._supply_status_db(db, campaign_id, agreement))
        return agreements

    def _set_supply_agreement_db(self, db, campaign_id, actor_id, values, operation_id, fingerprint) -> dict[str, Any]:
        resolved = self._supply_agreement_db(db, campaign_id, actor_id, values["agreement_id"])
        link, state, _, dest, _, _, approval = resolved
        enabled = values["enabled"]
        effective_approval = approval if enabled else None
        changed = (bool(link["enabled"]), state.get(PLAYER_SUPPLY_APPROVAL)) != (enabled, effective_approval)
        campaign = db.execute("SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)).fetchone()
        revision = int(campaign["revision"])
        if changed:
            if enabled:
                state[PLAYER_SUPPLY_APPROVAL] = approval
            else:
                state.pop(PLAYER_SUPPLY_APPROVAL, None)
            db.execute(
                "UPDATE economy_supply_links SET enabled=?,state_json=?,updated_at=? WHERE campaign_id=? AND id=?",
                (int(enabled), self.e._dumps(state), self.e._now(), campaign_id, link["id"]),
            )
            resolved = self._supply_agreement_db(db, campaign_id, actor_id, values["agreement_id"])
            revision = self.e._next_revision(db, campaign_id)
        result = {
            "version": PLAYER_BUSINESS_VERSION, "action": "set_supply_agreement", "success": True,
            "status": "supply_agreement_enabled" if enabled else "supply_agreement_paused",
            "agreement_id": link["id"], "changed": changed, "duration_minutes": 0, "revision": revision,
            "agreement": self._supply_status_db(db, campaign_id, resolved),
        }
        self.economy._record_tx_db(
            db, campaign_id, revision, kind="player_business_supply_agreement", world_time=campaign["world_time"],
            tx_key=operation_id, actor_kind="character", actor_id=actor_id, request_fingerprint=fingerprint,
            market_id=dest["id"], currency_key=dest["currency_key"], result=result,
        )
        return result

    def _owned_lodging_db(self, db, campaign_id, actor, service_id):
        from .player_interactions import PlayerInteractionKernel

        return PlayerInteractionKernel(self.e)._lodging_spec_db(
            db, campaign_id, dict(actor), self._id(service_id, "service"),
            require_capacity=False, manage_owned=True,
        )

    def _lodging_status_db(self, db, campaign_id, row, state, terms, active) -> dict[str, Any]:
        service_id = str(row["id"])
        opened = lodging_sales_open(state)
        price = float(terms["price"])
        currency = str(terms["currency_key"])
        receipts = db.execute(
            """SELECT count(*) AS rentals,coalesce(sum(total),0) AS revenue FROM economy_transactions
                WHERE campaign_id=? AND kind=? AND seller_kind='character' AND seller_id=?
                  AND currency_key=? AND json_extract(metadata_json,'$.service_id')=?""",
            (campaign_id, PLAYER_LODGING_PAYMENT, terms["credit_owner"]["id"], currency, service_id),
        ).fetchone()
        choices = [("Close reservations" if opened else "Open reservations", price, not opened)]
        for factor, verb in ((0.9, "Lower"), (1.1, "Raise")):
            adjusted = round(price * factor, 6)
            if 0 < adjusted <= self.economy.MAX_PRICE and adjusted != price:
                choices.append((f"{verb} lodging price to {adjusted:g} {currency}", adjusted, opened))
        return {
            "service_id": service_id, "name": str(row["name"]), "open": opened,
            "price": price, "currency_key": currency, "capacity": terms["capacity"],
            "available_beds": max(0, terms["capacity"] - len(active)),
            "duration_minutes": terms["duration_minutes"],
            "rental_count": int(receipts["rentals"]), "rental_revenue": float(receipts["revenue"]),
            "actions": [{
                "label": f"{label} · {row['name']}", "capability": "player.business.interact",
                "parameters": {"action": "set_service_terms", "service_id": service_id,
                               "price": new_price, "open": new_open},
            } for label, new_price, new_open in choices],
        }

    def _services_db(self, db, campaign_id, actor) -> list[dict[str, Any]]:
        services = []
        for candidate in db.execute(
            """SELECT s.id FROM town_services s JOIN ownership o
                 ON o.campaign_id=s.campaign_id AND o.asset_id=s.id AND o.asset_kind='town_service'
                WHERE s.campaign_id=? AND s.location_id=? AND s.kind='lodging'
                  AND o.owner_kind='character' AND o.owner_id=? ORDER BY s.id LIMIT ?""",
            (campaign_id, actor["location"], actor["id"], MAX_PUBLIC_BUSINESSES),
        ):
            try:
                row, state, terms, active = self._owned_lodging_db(db, campaign_id, actor, candidate["id"])
            except (KeyError, TypeError, ValueError):
                continue
            services.append(self._lodging_status_db(db, campaign_id, row, state, terms, active))
        return services

    def _set_service_terms_db(self, db, campaign_id, actor_id, values, operation_id, fingerprint) -> dict[str, Any]:
        row, state, terms, active = self._owned_lodging_db(
            db, campaign_id, self._actor_db(db, campaign_id, actor_id), values["service_id"],
        )
        changed = (terms["price"], lodging_sales_open(state)) != (values["price"], values["open"])
        campaign = db.execute(
            "SELECT revision,world_time FROM campaigns WHERE id=?", (campaign_id,)
        ).fetchone()
        revision = int(campaign["revision"])
        if changed:
            terms["price"] = values["price"]
            state["lodging"]["price"] = values["price"]
            state[LODGING_SALES_OPEN] = values["open"]
            db.execute(
                "UPDATE town_services SET state_json=?,updated_at=? WHERE campaign_id=? AND id=?",
                (self.e._dumps(state), self.e._now(), campaign_id, row["id"]),
            )
            revision = self.e._next_revision(db, campaign_id)
        result = {
            "version": PLAYER_BUSINESS_VERSION, "action": "set_service_terms", "status": "service_terms_updated",
            "changed": changed, "success": True, "service_id": row["id"], "duration_minutes": 0,
            "service": self._lodging_status_db(db, campaign_id, row, state, terms, active), "revision": revision,
        }
        self.economy._record_tx_db(
            db, campaign_id, revision, kind="player_business_service_terms", world_time=campaign["world_time"],
            tx_key=operation_id, actor_kind="character", actor_id=actor_id, request_fingerprint=fingerprint,
            result=result, metadata={"service_id": row["id"]},
        )
        return result

    def _staffing_posts_db(self, db, campaign_id, producer) -> list[sqlite3.Row]:
        return db.execute(
            """SELECT j.id,j.location_id,j.metadata_json,
                      json_extract(j.metadata_json,?) AS producer_id,
                      count(CASE WHEN r.status='active' AND
                          (r.expires_world_time IS NULL OR r.expires_world_time>c.world_time)
                          THEN 1 END) AS active_workers,
                      coalesce(sum(r.paid_amount),0) AS paid_amount
                 FROM npc_jobs j JOIN campaigns c ON c.id=j.campaign_id
                 LEFT JOIN npc_job_reservations r ON r.campaign_id=j.campaign_id AND r.job_id=j.id
                WHERE j.campaign_id=? AND j.status IN ('open','active')
                  AND json_extract(j.metadata_json,?)=1
                  AND json_extract(j.metadata_json,'$.employment_terms.employer_kind')=?
                  AND json_extract(j.metadata_json,'$.employment_terms.employer_id')=?
                GROUP BY j.id ORDER BY j.id""",
            (f"$.{BUSINESS_EMPLOYMENT_PRODUCER_KEY}", campaign_id, f"$.{_STAFFING_POST_KEY}",
             producer["owner_kind"], producer["owner_id"]),
        ).fetchall()

    def _staffing_db(self, db, campaign_id, producer) -> dict[str, Any]:
        life = NpcLifeKernel(self.e)
        vacancies = []
        committed = 0.0
        for job in self._staffing_posts_db(db, campaign_id, producer):
            terms = life._employment_terms_db(job)
            if terms is None or terms["currency_key"] != _WAGE_CURRENCY:
                continue
            committed += terms["wage_amount"]
            if job["producer_id"] != producer["id"] or job["location_id"] != producer["location_id"]:
                continue
            workers = int(job["active_workers"])
            occupied = workers + life._active_player_job_shifts_db(db, campaign_id, job["id"])
            vacancies.append({
                "job_id": job["id"], "status": "filled" if occupied else "open",
                "active_workers": workers, "paid_amount": float(job["paid_amount"]),
                "wage_amount": terms["wage_amount"], "currency_key": terms["currency_key"],
                "shift_minutes": terms["shift_minutes"],
            })
        balance = self.economy._balance_db(
            db, campaign_id, producer["owner_kind"], producer["owner_id"], _WAGE_CURRENCY
        )
        available = max(0.0, balance - committed)
        state = self.e._loads(producer["state_json"] or "{}")
        can_post = not vacancies and not (isinstance(state, dict) and BUSINESS_SALE_OFFER_KEY in state)
        actions = []
        if can_post and available + _EPSILON >= _DEFAULT_WAGE:
            actions.append({
                "label": f"Post workshop vacancy · {_DEFAULT_WAGE:g} {_WAGE_CURRENCY}"
                         f" / {_DEFAULT_SHIFT_MINUTES} min · {producer['id']}",
                "capability": "player.business.interact",
                "parameters": {"action": "post_vacancy", "producer_id": producer["id"],
                               "wage_amount": _DEFAULT_WAGE, "shift_minutes": _DEFAULT_SHIFT_MINUTES},
            })
        for vacancy in vacancies:
            if vacancy["status"] == "open":
                actions.append({
                    "label": f"Close workshop vacancy · {producer['id']}",
                    "capability": "player.business.interact",
                    "parameters": {"action": "close_vacancy", "producer_id": producer["id"],
                                   "job_id": vacancy["job_id"]},
                })
        return {"vacancies": vacancies, "can_post": can_post,
                "available_wage_funds": available, "actions": actions}

    def _staffing_preflight_db(self, db, campaign_id, producer, action, values) -> None:
        staffing = self._staffing_db(db, campaign_id, producer)
        if action == "post_vacancy":
            if not staffing["can_post"] or staffing["available_wage_funds"] + _EPSILON < values["wage_amount"]:
                raise PlayerBusinessError("vacancy cannot be funded or is already posted")
        elif not any(
            vacancy["job_id"] == values["job_id"] and vacancy["status"] == "open"
            for vacancy in staffing["vacancies"]
        ):
            raise PlayerBusinessError("vacancy is unavailable")

    def _change_staffing_db(
        self, db, campaign_id, producer, actor_id, action, values, operation_id, fingerprint
    ) -> dict[str, Any]:
        self._staffing_preflight_db(db, campaign_id, producer, action, values)
        life = NpcLifeKernel(self.e)
        world_time = life._world_time_db(db, campaign_id)
        producer_id = str(producer["id"])
        if action == "post_vacancy":
            identity = self.e._dumps([campaign_id, producer_id, actor_id, operation_id])
            digest = hashlib.sha256(identity.encode()).hexdigest()
            job_id = f"business-vacancy:{digest[:32]}"
            if db.execute(
                "SELECT 1 FROM npc_jobs WHERE campaign_id=? AND id=?", (campaign_id, job_id)
            ).fetchone():
                raise PlayerBusinessError("vacancy is unavailable")
            life._create_job_db(
                db, campaign_id, job_id, "labor", f"Workshop work · {producer_id}",
                location_id=producer["location_id"], world_time=world_time,
                metadata={_STAFFING_POST_KEY: 1, BUSINESS_EMPLOYMENT_PRODUCER_KEY: producer_id,
                          "advertisement": {"visibility": "public"}},
            )
            life._save_employment_terms_db(db, campaign_id, job_id, {
                "employer_kind": producer["owner_kind"], "employer_id": producer["owner_id"],
                "currency_key": _WAGE_CURRENCY, "wage_amount": values["wage_amount"],
                "shift_minutes": values["shift_minutes"], "wage_mode": "pro_rata", "max_commute_hours": 0,
            })
            life._ensure_employment_operators_db(db, campaign_id)
            status = "vacancy_posted"
        else:
            job_id = values["job_id"]
            db.execute(
                "UPDATE npc_jobs SET status='cancelled',updated_at=? WHERE campaign_id=? AND id=?",
                (self.e._now(), campaign_id, job_id),
            )
            status = "vacancy_closed"
        revision = self.e._next_revision(db, campaign_id)
        result = {
            "version": PLAYER_BUSINESS_VERSION, "action": action, "status": status, "success": True,
            "producer_id": producer_id, "job_id": job_id, "duration_minutes": 0, "revision": revision,
            "staffing": self._staffing_db(db, campaign_id, producer),
        }
        self.economy._record_tx_db(
            db, campaign_id, revision, kind="player_business_staffing", world_time=world_time,
            tx_key=operation_id, actor_kind="character", actor_id=actor_id, request_fingerprint=fingerprint,
            result=result, metadata={"producer_id": producer_id, "job_id": job_id},
        )
        return result

    def _status_db(
        self, db: sqlite3.Connection, campaign_id: str, producer_id: str, actor_id: str
    ) -> dict[str, Any]:
        producer, recipe = self._producer_db(
            db, campaign_id, producer_id, actor_id, require_active=False
        )
        active = bool(producer["active"])
        from .business_operating_costs import BusinessOperatingCostKernel

        lifecycle = BusinessOperatingCostKernel(
            self.e, self.economy
        ).projection_db(db, campaign_id, producer)
        base_actions = ["status"]
        if active:
            if not lifecycle["catch_up_deferred"]:
                base_actions.append("operate")
            base_actions.append("pause")
        elif lifecycle["status"] != "insolvent":
            base_actions.append("resume")
        base_actions.extend(lifecycle["actions"])
        result = {
            "producer_id": str(producer["id"]),
            "location_id": str(producer["location_id"]),
            "owner_kind": str(producer["owner_kind"]),
            "owner_id": str(producer["owner_id"]),
            "recipe": recipe,
            "batches_per_day": float(producer["batches_per_day"]),
            "work_credit": float(producer["work_credit"]),
            "active": active,
            "available": (
                active
                and lifecycle["status"] != "insolvent"
                and not lifecycle["catch_up_deferred"]
            ),
            "actions": base_actions,
            "operating_lifecycle": lifecycle,
            "staffing": self._staffing_db(db, campaign_id, producer),
        }
        if str(producer["owner_kind"]) == "character" and str(
            producer["owner_id"]
        ) == actor_id:
            from .business_supply_discovery import (
                public_business_supply_actions_db,
                public_output_sale_actions_db,
            )

            result["supply_discovery"] = public_business_supply_actions_db(
                self.e,
                db,
                campaign_id,
                actor_id=actor_id,
                location_id=str(producer["location_id"]),
                owner_kind="character",
                owner_id=actor_id,
                recipe=recipe,
            )
            result["sales_discovery"] = public_output_sale_actions_db(
                self.e,
                db,
                campaign_id,
                actor_id=actor_id,
                location_id=str(producer["location_id"]),
                owner_kind="character",
                owner_id=actor_id,
                item_id=str(recipe["output"]["item_id"]),
                preferred_quantity=float(recipe["output"]["quantity"]),
                reason=f"sell output from business {producer['id']}",
            )
        return result

    def options_for_actor(self, campaign_id: str, actor_id: str) -> dict[str, Any]:
        campaign_id = self._id(campaign_id, "campaign")
        actor_id = self._id(actor_id, "actor")
        with self.e._db() as db:
            actor = self._actor_db(db, campaign_id, actor_id)
            location_id = str(actor["location"])
            factions = self._controlled_factions_db(db, campaign_id, actor_id)
            owner_clause = "(owner_kind='character' AND owner_id=?)"
            owner_params: list[Any] = [actor_id]
            if factions:
                owner_clause += " OR (owner_kind='faction' AND owner_id IN ({}))".format(
                    ",".join("?" for _ in factions)
                )
                owner_params.extend(factions)
            rows = db.execute(
                f"""SELECT id FROM economy_producers
                    WHERE campaign_id=? AND location_id=? AND ({owner_clause})
                    ORDER BY id LIMIT ?""",
                (
                    campaign_id,
                    location_id,
                    *owner_params,
                    MAX_PUBLIC_BUSINESSES + 1,
                ),
            ).fetchall()
            producers: list[dict[str, Any]] = []
            for row in rows:
                try:
                    producers.append(
                        self._status_db(db, campaign_id, str(row["id"]), actor_id)
                    )
                except (
                    KeyError,
                    PermissionError,
                    PlayerBusinessError,
                    TypeError,
                    ValueError,
                ):
                    continue
                if len(producers) > MAX_PUBLIC_BUSINESSES:
                    break
            acquisition_offers, acquisition_offers_truncated = (
                self._acquisition_offers_db(
                    db, campaign_id, actor_id, location_id
                )
            )
            return {
                "version": PLAYER_BUSINESS_VERSION,
                "action": "options",
                "location_id": location_id,
                "producers": producers[:MAX_PUBLIC_BUSINESSES],
                "producers_truncated": len(producers) > MAX_PUBLIC_BUSINESSES,
                "markets": self._markets_db(db, campaign_id, actor_id, location_id),
                "services": self._services_db(db, campaign_id, actor),
                "commissions": commissions.options_db(self, db, campaign_id, actor),
                "supply_agreements": self._supply_agreements_db(db, campaign_id, actor),
                "acquisition_offers": acquisition_offers,
                "acquisition_offers_truncated": acquisition_offers_truncated,
            }

    def validate_references_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        actor_id: str,
        parameters: Mapping[str, Any],
    ) -> dict[str, Any]:
        action = str(parameters.get("action") or "")
        actor = self._actor_db(db, campaign_id, actor_id)
        if action in commissions.ACTIONS:
            self._require_not_in_combat_db(db, campaign_id, actor_id)
            commissions.resolve_db(self, db, campaign_id, actor, parameters)
            return dict(parameters)
        if action == "options":
            return {"action": action, "actor_id": str(actor["id"])}
        if action == "set_market_prices":
            self._require_not_in_combat_db(db, campaign_id, actor_id)
            market = self._owned_market_db(db, campaign_id, actor_id, parameters["market_id"])
            return {"action": action, "actor_id": str(actor["id"]), "market_id": str(market["id"])}
        if action == "set_service_terms":
            self._require_not_in_combat_db(db, campaign_id, actor_id)
            row, _, _, _ = self._owned_lodging_db(db, campaign_id, actor, parameters["service_id"])
            return {"action": action, "actor_id": str(actor["id"]), "service_id": str(row["id"])}
        if action == "set_supply_agreement":
            self._require_not_in_combat_db(db, campaign_id, actor_id)
            link, *_ = self._supply_agreement_db(db, campaign_id, actor_id, parameters["agreement_id"])
            return {"action": action, "actor_id": str(actor["id"]), "agreement_id": str(link["id"])}
        if action in {"quote", "purchase"}:
            producer, offer, _recipe, _seller_name = self._sale_offer_db(
                db,
                campaign_id,
                str(parameters.get("producer_id") or ""),
                actor_id,
                offer_id=str(parameters.get("offer_id") or ""),
            )
            if action == "purchase":
                self._require_not_in_combat_db(db, campaign_id, actor_id)
            return {
                "action": action,
                "actor_id": str(actor["id"]),
                "producer_id": str(producer["id"]),
                "offer_id": str(offer["offer_id"]),
            }
        if action not in {
            "status", "operate", "pause", "resume",
            "enable_lifecycle", "disable_lifecycle", "recover",
        } | _STAFFING_ACTIONS:
            raise PlayerBusinessError("business action is unavailable")
        producer, recipe = self._producer_db(
            db,
            campaign_id,
            str(parameters.get("producer_id") or ""),
            actor_id,
            require_active=action == "operate",
        )
        if action == "operate":
            from .business_operating_costs import BusinessOperatingCostKernel

            lifecycle = BusinessOperatingCostKernel(
                self.e, self.economy
            ).projection_db(db, campaign_id, producer)
            if lifecycle["status"] == "insolvent" or lifecycle["catch_up_deferred"]:
                raise PlayerBusinessError("business is unavailable")
        if action in {
            "operate", "pause", "resume",
            "enable_lifecycle", "disable_lifecycle", "recover",
        } | _STAFFING_ACTIONS:
            self._require_not_in_combat_db(db, campaign_id, actor_id)
        if action in _STAFFING_ACTIONS:
            self._staffing_preflight_db(db, campaign_id, producer, action, parameters)
        return {
            "action": action,
            "actor_id": str(actor["id"]),
            "producer_id": str(producer["id"]),
            "recipe": recipe,
        }

    def quote_duration(
        self, campaign_id: str, actor_id: str, parameters: Mapping[str, Any]
    ) -> int:
        if parameters.get("action") in commissions.WORK:
            with self.e._db() as db:
                actor = self._actor_db(db, campaign_id, actor_id)
                return commissions.resolve_db(self, db, campaign_id, actor, parameters)
        if str(parameters.get("action") or "") != "operate":
            return 0
        campaign_id = self._id(campaign_id, "campaign")
        actor_id = self._id(actor_id, "actor")
        with self.e._db() as db:
            _producer, recipe = self._producer_db(
                db,
                campaign_id,
                str(parameters.get("producer_id") or ""),
                actor_id,
                require_active=True,
            )
        return int(recipe["duration_minutes"])

    def _owner_state_db(
        self,
        db: sqlite3.Connection,
        campaign_id: str,
        owner_kind: str,
        owner_id: str,
    ) -> tuple[dict[str, float], dict[str, float]]:
        inventory = {
            str(row["item_id"]): float(row["qty"])
            for row in db.execute(
                """SELECT item_id,qty FROM inventories
                    WHERE campaign_id=? AND owner_kind=? AND owner_id=?
                    ORDER BY item_id""",
                (campaign_id, owner_kind, owner_id),
            )
        }
        balances = {
            str(row["currency_key"]): float(row["amount"])
            for row in db.execute(
                """SELECT currency_key,amount FROM owner_balances
                    WHERE campaign_id=? AND owner_kind=? AND owner_id=?
                    ORDER BY currency_key""",
                (campaign_id, owner_kind, owner_id),
            )
        }
        return inventory, balances

    @staticmethod
    def _deltas(
        before: Mapping[str, float], after: Mapping[str, float]
    ) -> list[dict[str, Any]]:
        return [
            {
                "key": key,
                "before": before.get(key, 0.0),
                "after": after.get(key, 0.0),
                "delta": after.get(key, 0.0) - before.get(key, 0.0),
            }
            for key in sorted(set(before) | set(after))
            if abs(after.get(key, 0.0) - before.get(key, 0.0)) > _EPSILON
        ]

    def dispatch(
        self,
        campaign_id: str,
        *,
        actor_kind: str,
        actor_id: str,
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        if actor_kind != "character" or not actor_id:
            raise PlayerBusinessError("business requires a controlled character")
        action, values, execution_key = self._validate_payload(payload)
        campaign_id = self._id(campaign_id, "campaign")
        actor_id = self._id(actor_id, "actor")
        if action == "options":
            return self.options_for_actor(campaign_id, actor_id)
        producer_id = str(values.get("producer_id", ""))
        if action == "quote":
            with self.e._db() as db:
                producer, offer, recipe, seller_name = self._sale_offer_db(
                    db,
                    campaign_id,
                    producer_id,
                    actor_id,
                    offer_id=str(values["offer_id"]),
                )
                return {
                    "version": PLAYER_BUSINESS_VERSION,
                    "action": "quote",
                    "status": "available",
                    "offer": self._sale_offer_projection_db(
                        db,
                        campaign_id,
                        actor_id,
                        producer,
                        offer,
                        recipe,
                        seller_name,
                    ),
                    "duration_minutes": 0,
                }
        if action == "status":
            with self.e._db() as db:
                return {
                    "version": PLAYER_BUSINESS_VERSION,
                    "action": "status",
                    "business": self._status_db(db, campaign_id, producer_id, actor_id),
                }
        if not isinstance(execution_key, str) or not execution_key.strip():
            raise PlayerBusinessError(
                "business mutation requires a server execution key"
            )
        operation_id = self._id(execution_key, "server execution key")
        fingerprint_input = {"action": action, **values}
        fingerprint = self.economy._canonical_fingerprint(fingerprint_input)
        with self.e._write_db() as db:
            prior = db.execute(
                """SELECT request_fingerprint,result_json FROM economy_transactions
                    WHERE campaign_id=? AND actor_kind='character' AND actor_id=?
                      AND tx_key=?""",
                (campaign_id, actor_id, operation_id),
            ).fetchone()
            if prior is not None:
                if str(prior["request_fingerprint"] or "") != fingerprint:
                    raise PlayerBusinessError("PLAYER_BUSINESS_IDEMPOTENCY_CONFLICT")
                result = self.e._loads(prior["result_json"] or "{}")
                if not isinstance(result, dict):
                    raise PlayerBusinessError("business receipt is unavailable")
                return result
            # The public reference stage is a hint. Recheck life/save binding,
            # locality, ownership and production config in the transaction.
            self._require_not_in_combat_db(db, campaign_id, actor_id)
            if action in commissions.ACTIONS:
                return commissions.execute_db(self, db, campaign_id, actor_id,
                                              fingerprint_input, operation_id, fingerprint)
            if action == "set_market_prices":
                return self._set_market_prices_db(
                    db, campaign_id, actor_id, values, operation_id, fingerprint
                )
            if action == "set_service_terms":
                return self._set_service_terms_db(
                    db, campaign_id, actor_id, values, operation_id, fingerprint
                )
            if action == "set_supply_agreement":
                return self._set_supply_agreement_db(
                    db, campaign_id, actor_id, values, operation_id, fingerprint
                )
            if action in _STAFFING_ACTIONS:
                producer, _ = self._producer_db(db, campaign_id, producer_id, actor_id, require_active=False)
                return self._change_staffing_db(
                    db, campaign_id, producer, actor_id, action, values, operation_id, fingerprint
                )
            if action == "purchase":
                producer, offer, recipe, seller_name = self._sale_offer_db(
                    db,
                    campaign_id,
                    producer_id,
                    actor_id,
                    offer_id=str(values["offer_id"]),
                )
                seller_kind = str(offer["seller_kind"])
                seller_id = str(offer["seller_id"])
                currency_key = str(offer["currency_key"])
                price = float(offer["price"])
                buyer_balance = self.economy._balance_db(
                    db, campaign_id, "character", actor_id, currency_key
                )
                if buyer_balance + _EPSILON < price:
                    raise PlayerBusinessError("business is unavailable")
                try:
                    self.economy._transfer_balance_db(
                        db,
                        campaign_id,
                        "character",
                        actor_id,
                        seller_kind,
                        seller_id,
                        currency_key,
                        price,
                    )
                except (KeyError, TypeError, ValueError) as exc:
                    raise PlayerBusinessError("business is unavailable") from exc
                try:
                    state = self.e._loads(producer["state_json"] or "{}")
                except (TypeError, ValueError) as exc:
                    raise PlayerBusinessError("business is unavailable") from exc
                if not isinstance(state, dict):
                    raise PlayerBusinessError("business is unavailable")
                state.pop(BUSINESS_SALE_OFFER_KEY, None)
                changed = db.execute(
                    """UPDATE economy_producers
                          SET owner_kind='character',owner_id=?,state_json=?,updated_at=?
                        WHERE campaign_id=? AND id=? AND owner_kind=? AND owner_id=?""",
                    (
                        actor_id,
                        self.economy._state_json(state),
                        self.e._now(),
                        campaign_id,
                        producer_id,
                        seller_kind,
                        seller_id,
                    ),
                )
                if changed.rowcount != 1:
                    raise PlayerBusinessError("business is unavailable")
                revision = self.e._next_revision(db, campaign_id)
                world_time = str(
                    db.execute(
                        "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
                    ).fetchone()["world_time"]
                )
                terms = self._asset_sale_terms()
                result = {
                    "version": PLAYER_BUSINESS_VERSION,
                    "action": "purchase",
                    "success": True,
                    "status": "producer_acquired",
                    "producer_id": producer_id,
                    "offer_id": str(offer["offer_id"]),
                    "previous_owner": {
                        "kind": seller_kind,
                        "id": seller_id,
                        "name": seller_name,
                    },
                    "owner_kind": "character",
                    "owner_id": actor_id,
                    "price": price,
                    "currency_key": currency_key,
                    "buyer_balance": self.economy._balance_db(
                        db, campaign_id, "character", actor_id, currency_key
                    ),
                    "recipe": recipe,
                    "active": bool(producer["active"]),
                    "work_credit": float(producer["work_credit"]),
                    "terms": terms,
                    "duration_minutes": 0,
                    "revision": revision,
                }
                self.e._insert_event(
                    db,
                    campaign_id,
                    revision,
                    "player_business_acquired",
                    "A character acquired an authored local producer.",
                    region=str(producer["location_id"]),
                    actor_id=actor_id,
                    target_id=producer_id,
                    payload={
                        "producer_id": producer_id,
                        "offer_id": str(offer["offer_id"]),
                        "seller_kind": seller_kind,
                        "seller_id": seller_id,
                        "price": price,
                        "currency_key": currency_key,
                        "asset_scope": terms["asset_scope"],
                    },
                    sensitivity="PRIVATE",
                    scope_type="ENTITY",
                    principal_kind="character",
                    principal_id=actor_id,
                )
                self.economy._record_tx_db(
                    db,
                    campaign_id,
                    revision,
                    kind="player_business_acquisition",
                    world_time=world_time,
                    tx_key=operation_id,
                    actor_kind="character",
                    actor_id=actor_id,
                    request_fingerprint=fingerprint,
                    buyer_kind="character",
                    buyer_id=actor_id,
                    seller_kind=seller_kind,
                    seller_id=seller_id,
                    qty=1,
                    unit_price=price,
                    total=price,
                    currency_key=currency_key,
                    result=result,
                    metadata={
                        "producer_id": producer_id,
                        "offer_id": str(offer["offer_id"]),
                        "asset_scope": terms["asset_scope"],
                    },
                )
                return result
            if action in {"enable_lifecycle", "disable_lifecycle", "recover"}:
                from .business_operating_costs import (
                    BusinessOperatingCostError,
                    BusinessOperatingCostKernel,
                )

                producer, _recipe = self._producer_db(
                    db, campaign_id, producer_id, actor_id, require_active=False
                )
                owner_kind = str(producer["owner_kind"])
                owner_id = str(producer["owner_id"])
                lifecycle = BusinessOperatingCostKernel(self.e, self.economy)
                try:
                    if action == "enable_lifecycle":
                        changed = lifecycle.enable_db(db, campaign_id, producer_id)
                    elif action == "disable_lifecycle":
                        changed = lifecycle.disable_db(db, campaign_id, producer_id)
                    else:
                        changed = lifecycle.recover_db(db, campaign_id, producer_id)
                except (BusinessOperatingCostError, KeyError, TypeError, ValueError) as exc:
                    raise PlayerBusinessError("business lifecycle is unavailable") from exc
                did_change = bool(changed.get("changed", action == "recover"))
                if did_change:
                    revision = self.e._next_revision(db, campaign_id)
                    self.e._insert_event(
                        db,
                        campaign_id,
                        revision,
                        "player_business_lifecycle_control",
                        "A character changed an authorized business operating lifecycle.",
                        region=str(producer["location_id"]),
                        actor_id=actor_id,
                        target_id=producer_id,
                        payload={
                            "producer_id": producer_id,
                            "owner_kind": owner_kind,
                            "owner_id": owner_id,
                            "action": action,
                            "status": changed.get("status"),
                            "charged": float(changed.get("charged", 0.0)),
                            "currency_key": changed.get("currency_key"),
                        },
                        sensitivity="PRIVATE",
                        scope_type="ENTITY",
                        principal_kind="character",
                        principal_id=actor_id,
                    )
                else:
                    revision = int(
                        db.execute(
                            "SELECT revision FROM campaigns WHERE id=?", (campaign_id,)
                        ).fetchone()["revision"]
                    )
                world_time = str(
                    db.execute(
                        "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
                    ).fetchone()["world_time"]
                )
                current = lifecycle._producer_db(db, campaign_id, producer_id)
                projection = lifecycle.projection_db(db, campaign_id, current)
                result = {
                    "version": PLAYER_BUSINESS_VERSION,
                    "action": action,
                    "success": True,
                    "status": "business_lifecycle_updated",
                    "producer_id": producer_id,
                    "owner_kind": owner_kind,
                    "owner_id": owner_id,
                    "changed": did_change,
                    "operating_lifecycle": projection,
                    "charged": float(changed.get("charged", 0.0)),
                    "currency_key": changed.get("currency_key"),
                    "duration_minutes": 0,
                    "revision": revision,
                }
                self.economy._record_tx_db(
                    db,
                    campaign_id,
                    revision,
                    kind="player_business_lifecycle_control",
                    world_time=world_time,
                    tx_key=operation_id,
                    actor_kind="character",
                    actor_id=actor_id,
                    request_fingerprint=fingerprint,
                    buyer_kind=owner_kind if result["charged"] else None,
                    buyer_id=owner_id if result["charged"] else None,
                    total=result["charged"],
                    currency_key=result["currency_key"],
                    result=result,
                    metadata={
                        "producer_id": producer_id,
                        "owner_kind": owner_kind,
                        "owner_id": owner_id,
                        "lifecycle_action": action,
                    },
                )
                return result
            if action in {"pause", "resume"}:
                producer, _recipe = self._producer_db(
                    db,
                    campaign_id,
                    producer_id,
                    actor_id,
                    require_active=False,
                )
                owner_kind = str(producer["owner_kind"])
                owner_id = str(producer["owner_id"])
                try:
                    changed = self.economy.set_production_active_db(
                        db,
                        campaign_id,
                        asset_kind="producer",
                        asset_id=producer_id,
                        owner_kind=owner_kind,
                        owner_id=owner_id,
                        location_id=str(producer["location_id"]),
                        active=action == "resume",
                    )
                except ValueError as exc:
                    raise PlayerBusinessError("business control is unavailable") from exc
                if changed["changed"]:
                    revision = self.e._next_revision(db, campaign_id)
                    self.e._insert_event(
                        db,
                        campaign_id,
                        revision,
                        "player_business_control",
                        "A character changed an authorized producer's operating state.",
                        region=str(producer["location_id"]),
                        actor_id=actor_id,
                        target_id=producer_id,
                        payload={
                            "producer_id": producer_id,
                            "owner_kind": owner_kind,
                            "owner_id": owner_id,
                            "active": bool(changed["active"]),
                        },
                        sensitivity="PRIVATE",
                        scope_type="ENTITY",
                        principal_kind="character",
                        principal_id=actor_id,
                    )
                else:
                    revision = int(
                        db.execute(
                            "SELECT revision FROM campaigns WHERE id=?", (campaign_id,)
                        ).fetchone()["revision"]
                    )
                world_time = str(
                    db.execute(
                        "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
                    ).fetchone()["world_time"]
                )
                result = {
                    "version": PLAYER_BUSINESS_VERSION,
                    "action": action,
                    "success": True,
                    "status": "production_control_updated",
                    "producer_id": producer_id,
                    "owner_kind": owner_kind,
                    "owner_id": owner_id,
                    "active": bool(changed["active"]),
                    "changed": bool(changed["changed"]),
                    "duration_minutes": 0,
                    "revision": revision,
                }
                self.economy._record_tx_db(
                    db,
                    campaign_id,
                    revision,
                    kind="player_business_control",
                    world_time=world_time,
                    tx_key=operation_id,
                    actor_kind="character",
                    actor_id=actor_id,
                    request_fingerprint=fingerprint,
                    result=result,
                    metadata={
                        "producer_id": producer_id,
                        "owner_kind": owner_kind,
                        "owner_id": owner_id,
                    },
                )
                return result
            # The scheduler remains the sole production authority: this action
            # advances it once and never invokes a second recipe batch itself.
            producer, recipe = self._producer_db(
                db, campaign_id, producer_id, actor_id, require_active=True
            )
            from .business_operating_costs import BusinessOperatingCostKernel

            lifecycle = BusinessOperatingCostKernel(
                self.e, self.economy
            ).projection_db(db, campaign_id, producer)
            if lifecycle["status"] == "insolvent" or lifecycle["catch_up_deferred"]:
                raise PlayerBusinessError("business is unavailable")
            owner_kind = str(producer["owner_kind"])
            owner_id = str(producer["owner_id"])
            expected_identity = (
                str(producer["location_id"]),
                owner_kind,
                owner_id,
                str(producer["recipe_id"]),
            )
            before_inventory, before_balances = self._owner_state_db(
                db, campaign_id, owner_kind, owner_id
            )
            before_event_id = int(
                db.execute(
                    "SELECT COALESCE(MAX(id),0) AS id FROM events WHERE campaign_id=?",
                    (campaign_id,),
                ).fetchone()["id"]
            )
            advanced = SimulationKernel(self.e).advance_db(
                db,
                campaign_id,
                int(recipe["duration_minutes"]),
                reason="A character supervised an owned business.",
            )
            # A simulation consequence must not silently move or replace the
            # target between selection and reporting.
            current_producer, _current_recipe = self._producer_db(
                db,
                campaign_id,
                producer_id,
                actor_id,
                require_active=False,
            )
            current_identity = (
                str(current_producer["location_id"]),
                str(current_producer["owner_kind"]),
                str(current_producer["owner_id"]),
                str(current_producer["recipe_id"]),
            )
            if current_identity != expected_identity:
                raise PlayerBusinessError("business changed during operation")
            producer = current_producer
            batches = 0
            for event in db.execute(
                """SELECT payload_json FROM events
                    WHERE campaign_id=? AND id>? AND event_type='economy_production'
                    ORDER BY id""",
                (campaign_id, before_event_id),
            ):
                payload_value = self.e._loads(event["payload_json"] or "{}")
                if (
                    isinstance(payload_value, Mapping)
                    and str(payload_value.get("producer_id") or "") == producer_id
                ):
                    batches += int(payload_value.get("batches") or 0)
            after_inventory, after_balances = self._owner_state_db(
                db, campaign_id, owner_kind, owner_id
            )
            revision = int(advanced["revision"])
            result = {
                "version": PLAYER_BUSINESS_VERSION,
                "action": "operate",
                "success": True,
                "status": "completed_interval",
                "producer_id": producer_id,
                "owner_kind": owner_kind,
                "owner_id": owner_id,
                "produced": batches > 0,
                "production_batches": batches,
                "active": bool(producer["active"]),
                "inventory_deltas": self._deltas(before_inventory, after_inventory),
                "balance_deltas": self._deltas(before_balances, after_balances),
                "duration_minutes": int(recipe["duration_minutes"]),
                "revision": revision,
            }
            world_time = str(
                db.execute(
                    "SELECT world_time FROM campaigns WHERE id=?", (campaign_id,)
                ).fetchone()["world_time"]
            )
            self.economy._record_tx_db(
                db,
                campaign_id,
                revision,
                kind="player_business_operation",
                world_time=world_time,
                tx_key=operation_id,
                actor_kind="character",
                actor_id=actor_id,
                request_fingerprint=fingerprint,
                item_id=str(recipe["output"]["item_id"]),
                qty=batches * float(recipe["output"]["quantity"]),
                result=result,
                metadata={
                    "producer_id": producer_id,
                    "recipe_id": str(producer["recipe_id"]),
                    "owner_kind": owner_kind,
                    "owner_id": owner_id,
                },
            )
            return result

    def _validate_payload(
        self, payload: Mapping[str, Any]
    ) -> tuple[str, dict[str, Any], str | None]:
        if not isinstance(payload, Mapping):
            raise TypeError("business parameters must be an object")
        values = dict(payload)
        action = values.pop("action", None)
        execution_key = values.pop("_server_execution_key", None)
        if action not in self._FIELDS or set(values) != self._FIELDS[action]:
            raise PlayerBusinessError("business parameters are not exact")
        if "producer_id" in values:
            values["producer_id"] = self._id(values["producer_id"], "producer")
        if action in {"quote", "purchase"}:
            values["offer_id"] = self._id(values["offer_id"], "offer")
        if action == "close_vacancy":
            values["job_id"] = self._id(values["job_id"], "job")
        if action == "post_vacancy":
            try:
                vacancy = _BusinessPostVacancy.model_validate({"action": action, **values})
            except ValidationError as exc:
                raise PlayerBusinessError("vacancy terms are invalid") from exc
            values = vacancy.model_dump(exclude={"action"})
        if action == "set_market_prices":
            try:
                prices = _BusinessMarketPrices.model_validate({"action": action, **values})
            except ValidationError as exc:
                raise PlayerBusinessError("market prices are invalid") from exc
            values = prices.model_dump(exclude={"action"})
        if action == "set_service_terms":
            try:
                terms = _BusinessServiceTerms.model_validate({"action": action, **values})
            except ValidationError as exc:
                raise PlayerBusinessError("service terms are invalid") from exc
            values = terms.model_dump(exclude={"action"})
        if action == "set_supply_agreement":
            try:
                agreement = _BusinessSupplyAgreement.model_validate({"action": action, **values})
            except ValidationError as exc:
                raise PlayerBusinessError("supply agreement terms are invalid") from exc
            values = agreement.model_dump(exclude={"action"})
        if execution_key is not None and (
            not isinstance(execution_key, str)
            or not execution_key.strip()
            or len(execution_key) > 512
        ):
            raise PlayerBusinessError("server execution key is unavailable")
        return str(action), values, execution_key


def _require_character(actor_kind: str, actor_id: str) -> None:
    if actor_kind != "character" or not actor_id:
        raise ValueError("business action is unavailable")


def _resolve_business(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    _require_character(actor_kind, actor_id)
    canonical = dict(parameters)
    try:
        with engine._db() as db:
            PlayerBusinessKernel(engine).validate_references_db(
                db, campaign_id, actor_id, canonical
            )
    except (
        KeyError,
        PermissionError,
        PlayerBusinessError,
        TypeError,
        ValueError,
    ) as exc:
        raise ActionContractError(
            "ACTION_REFERENCE_NOT_AVAILABLE", stage="availability"
        ) from exc
    return canonical


def _quote_business(
    engine: Any,
    campaign_id: str,
    _actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> int:
    return PlayerBusinessKernel(engine).quote_duration(
        campaign_id, actor_id, parameters
    )


def _execute_business(
    engine: Any,
    campaign_id: str,
    actor_kind: str,
    actor_id: str,
    parameters: Mapping[str, Any],
) -> dict[str, Any]:
    return PlayerBusinessKernel(engine).dispatch(
        campaign_id,
        actor_kind=actor_kind,
        actor_id=actor_id,
        payload=parameters,
    )


def _project_business(
    engine: Any, campaign_id: str, actor_kind: str, actor_id: str
) -> dict[str, Any]:
    _require_character(actor_kind, actor_id)
    return PlayerBusinessKernel(engine).options_for_actor(campaign_id, actor_id)


BUSINESS_PROVIDER = PublicActionProvider(
    capability_id="player.business.interact",
    version="5.15.0",
    domain="economy_business",
    mode="SIMULATED",
    contract_type=BusinessContract,
    reference_resolver_name="player.business.resolve",
    time_quote_name="player.business.quote",
    executor_name="player.business.execute",
    context_projection_name="player.business.project",
    reference_resolver=_resolve_business,
    time_quote=_quote_business,
    executor=_execute_business,
    context_projector=_project_business,
    discovery=DiscoveryProjection(
        description="Commission workshop goods for delivery and local pickup. Manage local producers, funded vacancies, owned markets, lodging and offered supply agreements, or purchase a fixed local producer offer.",
        discovery="Use options for ownership controls and preauthorised offers. Follow commissions[].actions in order, collect at destination after delivery. Completed labor is non-refundable. Accept or pause a paid supply agreement by agreement ID. Economy dispatches and delivers supplies on its normal schedule.",
        projection="Return authorized producers, offers, market stock and sample quotes, lodging receipts and revenue, and offered supply agreements with shipment status.",
        time="Commission preparation and finishing advance the quoted minutes. Other order choices take zero time. Inspection, purchase, producer controls and vacancy changes take zero minutes. The NPC Life scheduler settles wages as employees work. operate advances one recipe interval through the normal scheduler.",
    ),
    combat_availability="unavailable",
    time_application="provider",
    context_tiers=("HOT", "WARM"),
    priority=892,
    write_domains=(
        "characters",
        "economy_transactions",
        "economy_business_operations",
        "economy_business_cost_receipts",
        "economy_markets",
        "economy_producers",
        "economy_supply_links",
        "economy_shipments",
        "sim_agent_state",
        "events",
        "inventories",
        "mechanism_operators",
        "npc_jobs",
        "owner_balances",
        "town_services",
        "world_time",
    ),
)


__all__ = [
    "BUSINESS_SALE_OFFER_KEY",
    "BUSINESS_PROVIDER",
    "MAX_PUBLIC_BUSINESSES",
    "PLAYER_BUSINESS_VERSION",
    "BusinessContract",
    "PlayerBusinessError",
    "PlayerBusinessKernel",
    "normalize_business_sale_offer",
]
