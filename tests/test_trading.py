from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from papercoin.api import PaperCoin
from papercoin.providers import QuoteResult, ResolvedMarket


@dataclass
class FakeMarketData:
    def close(self):
        return None

    def search_markets(self, query: str, network: str | None = None):
        return [
            ResolvedMarket(
                network=network or "solana",
                pair_address="pair123",
                symbol_display="PEPE/SOL",
                base_token_symbol="PEPE",
                base_token_address="token123",
                quote_token_symbol="SOL",
                quote_token_address="sol123",
                dex_id="raydium",
                source="fake",
                confidence=100.0,
                raw={"query": query},
            )
        ]

    def get_pair_quote(self, network: str, pair_address: str):
        return QuoteResult(
            provider="fake",
            price_usd=Decimal("2"),
            liquidity_usd=Decimal("10000"),
            volume_h24_usd=Decimal("5000"),
            fetched_at="2026-01-01T00:00:00+00:00",
            raw={"pair": pair_address},
        )

    def get_coin_details(self, requested_id: str, network: str):
        return {
            "requested_id": requested_id,
            "network": network,
            "token_address": requested_id,
            "holder_count": 1,
            "top_holders": [{"owner": "abc", "amount": "1"}],
            "raw": {"ok": True},
        }

    def get_wallet_details(self, wallet_id: str, network: str):
        return {
            "requested_id": wallet_id,
            "network": network,
            "wallet_id": wallet_id,
            "transactions": [{"signature": "sig1"}],
            "raw": {"ok": True},
        }


def make_pc(tmp_path):
    return PaperCoin(db_path=tmp_path / "papercoin.db", market_data=FakeMarketData())


def test_buy_sell_flow(tmp_path):
    pc = make_pc(tmp_path)
    account = pc.create_account("Test", Decimal("1000"))
    buy = pc.buy(account.id, "PEPE/SOL", Decimal("100"), "solana")
    assert buy.quantity == Decimal("50.00000000")
    details = pc.get_account(account.id)
    assert details.cash_balance_usd == Decimal("900.00000000")
    assert details.positions[0].quantity == Decimal("50.00000000")

    sell = pc.sell(account.id, "PEPE/SOL", Decimal("40"), "solana")
    assert sell.quantity == Decimal("20.00000000")
    details = pc.get_account(account.id)
    assert details.cash_balance_usd == Decimal("940.00000000")
    assert details.positions[0].quantity == Decimal("30.00000000")


def test_simple_fee_mode(tmp_path):
    pc = make_pc(tmp_path)
    account = pc.create_account(
        "Sim",
        Decimal("1000"),
        fee_mode="simple",
        fee_bps=Decimal("30"),
        slippage_bps=Decimal("50"),
    )
    buy = pc.buy(account.id, "PEPE/SOL", Decimal("100"), "solana")
    assert buy.fee_usd == Decimal("0.30000000")
    assert buy.slippage_usd == Decimal("0.50000000")
    assert buy.quantity == Decimal("49.60000000")


def test_swap_flow(tmp_path):
    pc = make_pc(tmp_path)
    account = pc.create_account("Swap", Decimal("1000"))
    pc.buy(account.id, "PEPE/SOL", Decimal("100"), "solana")
    receipt = pc.swap(account.id, "PEPE/SOL", "BONK/SOL", Decimal("20"), "solana")
    assert receipt.sell.requested_usd == Decimal("20.00000000")
    assert receipt.buy.requested_usd == Decimal("20.00000000")


def test_external_normalized(tmp_path):
    pc = make_pc(tmp_path)
    coin = pc.get_external_coin("token123", "solana")
    wallet = pc.get_external_wallet("wallet123", "solana")
    assert coin.holder_count == 1
    assert wallet.wallet_id == "wallet123"


def test_portfolio_valuation(tmp_path):
    pc = make_pc(tmp_path)
    account = pc.create_account("Valuation", Decimal("1000"))
    pc.buy(account.id, "PEPE/SOL", Decimal("100"), "solana")
    valuation = pc.get_portfolio_valuation(account.id)
    assert valuation.cash_balance_usd == Decimal("900.00000000")
    assert valuation.positions_value_usd == Decimal("100.00000000")
    assert valuation.total_value_usd == Decimal("1000.00000000")
    assert valuation.percent_change == Decimal("0E-8") or valuation.percent_change == Decimal("0.00000000")
