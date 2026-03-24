from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer


def _decimal_json(value: Decimal) -> str:
    return format(value, "f")


class PaperCoinModel(BaseModel):
    model_config = ConfigDict()

    @field_serializer("*", when_used="json", check_fields=False)
    def serialize_decimals(self, value):
        if isinstance(value, Decimal):
            return _decimal_json(value)
        return value


class AccountCreate(PaperCoinModel):
    title: str
    initial_cash_usd: Decimal = Field(gt=0)
    fee_mode: Literal["none", "simple"] = "none"
    fee_bps: Decimal = Decimal("0")
    slippage_bps: Decimal = Decimal("0")


class AccountSummary(PaperCoinModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    base_currency: str
    initial_cash_usd: Decimal
    cash_balance_usd: Decimal
    fee_mode: str
    fee_bps: Decimal
    slippage_bps: Decimal
    created_at: str
    deleted_at: str | None = None


class PositionView(PaperCoinModel):
    network: str
    token_symbol: str
    token_address: str
    quantity: Decimal
    avg_cost_usd: Decimal
    cost_basis_usd: Decimal


class AccountDetails(AccountSummary):
    positions: list[PositionView] = []


class PortfolioValuation(PaperCoinModel):
    account_id: str
    title: str
    cash_balance_usd: Decimal
    positions_value_usd: Decimal
    total_value_usd: Decimal
    initial_cash_usd: Decimal
    absolute_change_usd: Decimal
    percent_change: Decimal
    positions: list[PositionView] = []


class MarketView(PaperCoinModel):
    id: str
    network: str
    pair_address: str
    symbol_display: str
    base_token_symbol: str
    base_token_address: str
    quote_token_symbol: str
    quote_token_address: str
    dex_id: str | None = None
    source: str


class QuoteView(PaperCoinModel):
    market: MarketView
    provider: str
    price_usd: Decimal
    liquidity_usd: Decimal | None = None
    volume_h24_usd: Decimal | None = None
    fetched_at: str
    raw: dict[str, Any]


class TradeReceipt(PaperCoinModel):
    transaction_id: str
    account_id: str
    market_id: str
    market_display: str
    side: Literal["BUY", "SELL"]
    requested_usd: Decimal
    price_usd: Decimal
    quantity: Decimal
    fee_usd: Decimal
    slippage_usd: Decimal
    cash_balance_usd: Decimal
    position_quantity: Decimal
    timestamp: str


class SwapReceipt(PaperCoinModel):
    correlation_id: str
    sell: TradeReceipt
    buy: TradeReceipt


class ExternalCoinDetails(PaperCoinModel):
    requested_id: str
    network: str
    token_address: str | None = None
    holder_count: int | None = None
    top_holders: list[dict[str, Any]] = []
    raw: dict[str, Any]


class ExternalWalletDetails(PaperCoinModel):
    requested_id: str
    network: str
    wallet_id: str
    transactions: list[dict[str, Any]] = []
    raw: dict[str, Any]
