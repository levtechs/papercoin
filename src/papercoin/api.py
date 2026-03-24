from __future__ import annotations

import json
import sqlite3
from decimal import Decimal
from pathlib import Path

from papercoin.config import Settings
from papercoin.db import connect, init_db, transaction
from papercoin.exceptions import (
    AccountDeletedError,
    AccountNotFoundError,
    AmbiguousMarketError,
    InsufficientCashError,
    InsufficientPositionError,
    MarketResolutionError,
)
from papercoin.providers import MarketDataClient, QuoteResult, ResolvedMarket
from papercoin.schemas import (
    AccountCreate,
    AccountDetails,
    AccountSummary,
    ExternalCoinDetails,
    ExternalWalletDetails,
    MarketView,
    PortfolioValuation,
    PositionView,
    QuoteView,
    SwapReceipt,
    TradeReceipt,
)
from papercoin.utils import bps_amount, dec, make_id, now_iso, q8


class PaperCoin:
    def __init__(self, db_path: str | Path | None = None, market_data: MarketDataClient | None = None):
        self.settings = Settings()
        if db_path is not None:
            self.settings.db_path = Path(db_path).expanduser()
        init_db(self.settings.db_path)
        self.market_data = market_data or MarketDataClient(self.settings)

    def close(self) -> None:
        self.market_data.close()

    def _conn(self) -> sqlite3.Connection:
        return connect(self.settings.db_path)

    def create_account(
        self,
        title: str,
        initial_cash_usd: Decimal,
        fee_mode: str = "none",
        fee_bps: Decimal = Decimal("0"),
        slippage_bps: Decimal = Decimal("0"),
    ) -> AccountSummary:
        payload = AccountCreate(
            title=title,
            initial_cash_usd=initial_cash_usd,
            fee_mode=fee_mode,
            fee_bps=fee_bps,
            slippage_bps=slippage_bps,
        )
        account_id = make_id("acc")
        created_at = now_iso()
        conn = self._conn()
        try:
            with transaction(conn):
                conn.execute(
                    """
                    INSERT INTO accounts (
                      id, title, base_currency, initial_cash_usd, cash_balance_usd,
                      fee_mode, fee_bps, slippage_bps, created_at, deleted_at
                    ) VALUES (?, ?, 'USD', ?, ?, ?, ?, ?, ?, NULL)
                    """,
                    (
                        account_id,
                        payload.title,
                        str(q8(payload.initial_cash_usd)),
                        str(q8(payload.initial_cash_usd)),
                        payload.fee_mode,
                        str(q8(payload.fee_bps)),
                        str(q8(payload.slippage_bps)),
                        created_at,
                    ),
                )
            return self.get_account(account_id)
        finally:
            conn.close()

    def delete_account(self, account_id: str) -> None:
        conn = self._conn()
        try:
            account = self._require_account(conn, account_id)
            if account["deleted_at"]:
                return
            with transaction(conn):
                conn.execute(
                    "UPDATE accounts SET deleted_at = ? WHERE id = ?",
                    (now_iso(), account_id),
                )
        finally:
            conn.close()

    def list_accounts(self) -> list[AccountSummary]:
        conn = self._conn()
        try:
            rows = conn.execute("SELECT * FROM accounts ORDER BY created_at DESC").fetchall()
            return [self._account_summary_from_row(row) for row in rows]
        finally:
            conn.close()

    def get_account(self, account_id: str) -> AccountDetails:
        conn = self._conn()
        try:
            account = self._require_account(conn, account_id)
            positions_rows = conn.execute(
                "SELECT * FROM positions WHERE account_id = ? ORDER BY token_symbol ASC",
                (account_id,),
            ).fetchall()
            positions = [
                PositionView(
                    network=row["network"],
                    token_symbol=row["token_symbol"],
                    token_address=row["token_address"],
                    quantity=dec(row["quantity"]),
                    avg_cost_usd=dec(row["avg_cost_usd"]),
                    cost_basis_usd=dec(row["cost_basis_usd"]),
                )
                for row in positions_rows
            ]
            return AccountDetails(**self._account_summary_from_row(account).model_dump(), positions=positions)
        finally:
            conn.close()

    def resolve_market(self, market: str, network: str | None = None) -> MarketView:
        conn = self._conn()
        try:
            resolved = self._resolve_market(conn, market, network)
            return self._market_view(resolved)
        finally:
            conn.close()

    def get_quote(self, market: str, network: str | None = None) -> QuoteView:
        conn = self._conn()
        try:
            market_row = self._resolve_market(conn, market, network)
            quote = self.market_data.get_pair_quote(market_row["network"], market_row["pair_address"])
            return self._quote_view(market_row, quote)
        finally:
            conn.close()

    def buy(self, account_id: str, market: str, usd: Decimal, network: str | None = None) -> TradeReceipt:
        return self._trade(account_id=account_id, market=market, usd=usd, side="BUY", network=network)

    def sell(self, account_id: str, market: str, usd: Decimal, network: str | None = None) -> TradeReceipt:
        return self._trade(account_id=account_id, market=market, usd=usd, side="SELL", network=network)

    def swap(self, account_id: str, from_market: str, to_market: str, usd: Decimal, network: str | None = None) -> SwapReceipt:
        conn = self._conn()
        try:
            correlation_id = make_id("swp")
            with transaction(conn):
                sell_receipt = self._trade_with_conn(
                    conn,
                    account_id=account_id,
                    market=from_market,
                    usd=usd,
                    side="SELL",
                    network=network,
                    correlation_id=correlation_id,
                )
                buy_receipt = self._trade_with_conn(
                    conn,
                    account_id=account_id,
                    market=to_market,
                    usd=sell_receipt.requested_usd - sell_receipt.fee_usd - sell_receipt.slippage_usd,
                    side="BUY",
                    network=network,
                    correlation_id=correlation_id,
                )
            return SwapReceipt(correlation_id=correlation_id, sell=sell_receipt, buy=buy_receipt)
        finally:
            conn.close()

    def get_external_coin(self, requested_id: str, network: str | None = None) -> ExternalCoinDetails:
        network = network or self.settings.default_network
        details = self.market_data.get_coin_details(requested_id, network)
        return ExternalCoinDetails(**details)

    def get_external_wallet(self, wallet_id: str, network: str | None = None) -> ExternalWalletDetails:
        network = network or self.settings.default_network
        details = self.market_data.get_wallet_details(wallet_id, network)
        return ExternalWalletDetails(**details)

    def get_portfolio_valuation(self, account_id: str) -> PortfolioValuation:
        conn = self._conn()
        try:
            account = self._require_account(conn, account_id)
            positions_rows = conn.execute(
                "SELECT * FROM positions WHERE account_id = ? ORDER BY token_symbol ASC",
                (account_id,),
            ).fetchall()
            positions: list[PositionView] = []
            positions_value_usd = Decimal("0")
            for row in positions_rows:
                positions.append(
                    PositionView(
                        network=row["network"],
                        token_symbol=row["token_symbol"],
                        token_address=row["token_address"],
                        quantity=dec(row["quantity"]),
                        avg_cost_usd=dec(row["avg_cost_usd"]),
                        cost_basis_usd=dec(row["cost_basis_usd"]),
                    )
                )
                market_row = conn.execute(
                    "SELECT * FROM markets WHERE network = ? AND base_token_address = ? ORDER BY last_resolved_at DESC LIMIT 1",
                    (row["network"], row["token_address"]),
                ).fetchone()
                if market_row:
                    quote = self.market_data.get_pair_quote(market_row["network"], market_row["pair_address"])
                    positions_value_usd += q8(dec(row["quantity"]) * q8(quote.price_usd))

            cash_balance = dec(account["cash_balance_usd"])
            initial_cash = dec(account["initial_cash_usd"])
            total_value = q8(cash_balance + positions_value_usd)
            absolute_change = q8(total_value - initial_cash)
            percent_change = Decimal("0") if initial_cash == 0 else q8((absolute_change / initial_cash) * Decimal("100"))
            return PortfolioValuation(
                account_id=account["id"],
                title=account["title"],
                cash_balance_usd=cash_balance,
                positions_value_usd=q8(positions_value_usd),
                total_value_usd=total_value,
                initial_cash_usd=initial_cash,
                absolute_change_usd=absolute_change,
                percent_change=percent_change,
                positions=positions,
            )
        finally:
            conn.close()

    def _trade(self, account_id: str, market: str, usd: Decimal, side: str, network: str | None = None) -> TradeReceipt:
        conn = self._conn()
        try:
            with transaction(conn):
                receipt = self._trade_with_conn(conn, account_id, market, usd, side, network)
            return receipt
        finally:
            conn.close()

    def _trade_with_conn(
        self,
        conn: sqlite3.Connection,
        account_id: str,
        market: str,
        usd: Decimal,
        side: str,
        network: str | None = None,
        correlation_id: str | None = None,
    ) -> TradeReceipt:
        if dec(usd) <= 0:
            raise ValueError("usd must be positive")
        account = self._require_account(conn, account_id, require_active=True)
        market_row = self._resolve_market(conn, market, network)
        quote = self.market_data.get_pair_quote(market_row["network"], market_row["pair_address"])
        quote_snapshot_id = self._insert_quote_snapshot(conn, market_row["id"], market_row["network"], market_row["pair_address"], quote)

        requested_usd = q8(dec(usd))
        fee_usd, slippage_usd = self._trade_costs(account, requested_usd)
        price_usd = q8(quote.price_usd)
        token_address = market_row["base_token_address"]
        token_symbol = market_row["base_token_symbol"]
        position = conn.execute(
            "SELECT * FROM positions WHERE account_id = ? AND network = ? AND token_address = ?",
            (account_id, market_row["network"], token_address),
        ).fetchone()
        current_cash = dec(account["cash_balance_usd"])
        current_quantity = dec(position["quantity"]) if position else Decimal("0")
        current_cost_basis = dec(position["cost_basis_usd"]) if position else Decimal("0")
        current_avg_cost = dec(position["avg_cost_usd"]) if position else Decimal("0")

        if side == "BUY":
            if current_cash < requested_usd:
                raise InsufficientCashError(f"Need {requested_usd} USD but only have {current_cash} USD")
            net_asset_value = requested_usd - fee_usd - slippage_usd
            quantity = q8(net_asset_value / price_usd)
            new_cash = q8(current_cash - requested_usd)
            new_cost_basis = q8(current_cost_basis + net_asset_value)
            new_quantity = q8(current_quantity + quantity)
            new_avg_cost = q8(new_cost_basis / new_quantity) if new_quantity > 0 else Decimal("0")
        else:
            gross_quantity = q8(requested_usd / price_usd)
            if current_quantity < gross_quantity:
                raise InsufficientPositionError(
                    f"Need {gross_quantity} {token_symbol} but only have {current_quantity}"
                )
            quantity = gross_quantity
            cash_received = requested_usd - fee_usd - slippage_usd
            new_cash = q8(current_cash + cash_received)
            cost_removed = q8(quantity * current_avg_cost)
            new_quantity = q8(current_quantity - quantity)
            new_cost_basis = q8(max(Decimal("0"), current_cost_basis - cost_removed))
            new_avg_cost = q8(new_cost_basis / new_quantity) if new_quantity > 0 else Decimal("0")

        self._upsert_position(
            conn,
            account_id=account_id,
            network=market_row["network"],
            token_address=token_address,
            token_symbol=token_symbol,
            quantity=new_quantity,
            avg_cost_usd=new_avg_cost,
            cost_basis_usd=new_cost_basis,
        )
        conn.execute(
            "UPDATE accounts SET cash_balance_usd = ? WHERE id = ?",
            (str(new_cash), account_id),
        )
        transaction_id = make_id("txn")
        timestamp = now_iso()
        filled_usd = requested_usd - fee_usd - slippage_usd if side == "BUY" else requested_usd
        conn.execute(
            """
            INSERT INTO transactions (
              id, account_id, type, status, market_id, from_market_id, to_market_id,
              token_address, counterparty_token_address, requested_usd, filled_usd, price_usd,
              quantity, fee_usd, slippage_usd, correlation_id, quote_snapshot_id,
              external_ref_json, error_code, error_message, created_at
            ) VALUES (?, ?, ?, 'FILLED', ?, NULL, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?)
            """,
            (
                transaction_id,
                account_id,
                side,
                market_row["id"],
                token_address,
                market_row["quote_token_address"],
                str(requested_usd),
                str(filled_usd),
                str(price_usd),
                str(quantity),
                str(fee_usd),
                str(slippage_usd),
                correlation_id,
                quote_snapshot_id,
                json.dumps(quote.raw),
                timestamp,
            ),
        )
        resulting_position = conn.execute(
            "SELECT quantity FROM positions WHERE account_id = ? AND network = ? AND token_address = ?",
            (account_id, market_row["network"], token_address),
        ).fetchone()
        return TradeReceipt(
            transaction_id=transaction_id,
            account_id=account_id,
            market_id=market_row["id"],
            market_display=market_row["symbol_display"],
            side=side,
            requested_usd=requested_usd,
            price_usd=price_usd,
            quantity=quantity,
            fee_usd=fee_usd,
            slippage_usd=slippage_usd,
            cash_balance_usd=new_cash,
            position_quantity=dec(resulting_position["quantity"]),
            timestamp=timestamp,
        )

    def _trade_costs(self, account: sqlite3.Row, requested_usd: Decimal) -> tuple[Decimal, Decimal]:
        if account["fee_mode"] == "none":
            return Decimal("0"), Decimal("0")
        return (
            bps_amount(requested_usd, dec(account["fee_bps"])),
            bps_amount(requested_usd, dec(account["slippage_bps"])),
        )

    def _require_account(self, conn: sqlite3.Connection, account_id: str, require_active: bool = False) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if not row:
            raise AccountNotFoundError(f"Account {account_id} not found")
        if require_active and row["deleted_at"]:
            raise AccountDeletedError(f"Account {account_id} has been deleted")
        return row

    def _resolve_market(self, conn: sqlite3.Connection, market: str, network: str | None) -> sqlite3.Row:
        if ":" in market and "/" not in market:
            network_value, pair_address = market.split(":", 1)
            row = conn.execute(
                "SELECT * FROM markets WHERE network = ? AND pair_address = ?",
                (network_value, pair_address),
            ).fetchone()
            if row:
                return row

        cache = conn.execute(
            """
            SELECT m.* FROM resolution_cache rc
            JOIN markets m ON m.id = rc.resolved_market_id
            WHERE rc.query = ? AND COALESCE(rc.network, '') = COALESCE(?, '') AND rc.expires_at > ?
            ORDER BY rc.created_at DESC LIMIT 1
            """,
            (market, network, now_iso()),
        ).fetchone()
        if cache:
            return cache

        candidates = self.market_data.search_markets(market, network)
        if not candidates:
            raise MarketResolutionError(f"Could not resolve market {market}")
        if len(candidates) > 1 and self._too_ambiguous(candidates):
            raise AmbiguousMarketError(
                f"Market {market} is ambiguous",
                [self._resolved_market_candidate(candidate) for candidate in candidates[:5]],
            )
        best = candidates[0]
        market_id = self._upsert_market(conn, best)
        self._insert_resolution_cache(conn, market, network, market_id, best.confidence, best.raw)
        row = conn.execute("SELECT * FROM markets WHERE id = ?", (market_id,)).fetchone()
        if not row:
            raise MarketResolutionError(f"Could not persist market {market}")
        return row

    def _too_ambiguous(self, candidates: list[ResolvedMarket]) -> bool:
        if len(candidates) < 2:
            return False
        top = candidates[0].confidence
        second = candidates[1].confidence
        if top <= 0:
            return True
        return second / top > 0.92

    def _resolved_market_candidate(self, candidate: ResolvedMarket) -> dict:
        return {
            "network": candidate.network,
            "pair_address": candidate.pair_address,
            "symbol_display": candidate.symbol_display,
            "base_token_address": candidate.base_token_address,
            "quote_token_address": candidate.quote_token_address,
            "source": candidate.source,
        }

    def _upsert_market(self, conn: sqlite3.Connection, candidate: ResolvedMarket) -> str:
        existing = conn.execute(
            "SELECT id FROM markets WHERE network = ? AND pair_address = ?",
            (candidate.network, candidate.pair_address),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE markets SET last_resolved_at = ? WHERE id = ?",
                (now_iso(), existing["id"]),
            )
            return existing["id"]
        market_id = make_id("mkt")
        timestamp = now_iso()
        conn.execute(
            """
            INSERT INTO markets (
              id, network, pair_address, symbol_display, base_token_symbol, base_token_address,
              quote_token_symbol, quote_token_address, dex_id, source, first_seen_at, last_resolved_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                market_id,
                candidate.network,
                candidate.pair_address,
                candidate.symbol_display,
                candidate.base_token_symbol,
                candidate.base_token_address,
                candidate.quote_token_symbol,
                candidate.quote_token_address,
                candidate.dex_id,
                candidate.source,
                timestamp,
                timestamp,
            ),
        )
        return market_id

    def _insert_resolution_cache(
        self,
        conn: sqlite3.Connection,
        query: str,
        network: str | None,
        market_id: str,
        confidence: float,
        raw: dict,
    ) -> None:
        conn.execute(
            "INSERT INTO resolution_cache (id, query, network, resolved_market_id, confidence, raw_json, expires_at, created_at) VALUES (?, ?, ?, ?, ?, ?, datetime('now', '+900 seconds'), ?)",
            (make_id("rsl"), query, network, market_id, confidence, json.dumps(raw), now_iso()),
        )

    def _insert_quote_snapshot(
        self,
        conn: sqlite3.Connection,
        market_id: str,
        network: str,
        pair_address: str,
        quote: QuoteResult,
    ) -> str:
        quote_snapshot_id = make_id("qte")
        conn.execute(
            """
            INSERT INTO quote_snapshots (
              id, market_id, provider, network, pair_address, price_usd, price_native,
              liquidity_usd, volume_h24_usd, raw_json, fetched_at
            ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)
            """,
            (
                quote_snapshot_id,
                market_id,
                quote.provider,
                network,
                pair_address,
                str(quote.price_usd),
                str(quote.liquidity_usd) if quote.liquidity_usd is not None else None,
                str(quote.volume_h24_usd) if quote.volume_h24_usd is not None else None,
                json.dumps(quote.raw),
                quote.fetched_at,
            ),
        )
        return quote_snapshot_id

    def _upsert_position(
        self,
        conn: sqlite3.Connection,
        account_id: str,
        network: str,
        token_address: str,
        token_symbol: str,
        quantity: Decimal,
        avg_cost_usd: Decimal,
        cost_basis_usd: Decimal,
    ) -> None:
        existing = conn.execute(
            "SELECT id FROM positions WHERE account_id = ? AND network = ? AND token_address = ?",
            (account_id, network, token_address),
        ).fetchone()
        payload = (
            token_symbol,
            str(quantity),
            str(avg_cost_usd),
            str(cost_basis_usd),
            now_iso(),
        )
        if existing:
            conn.execute(
                "UPDATE positions SET token_symbol = ?, quantity = ?, avg_cost_usd = ?, cost_basis_usd = ?, updated_at = ? WHERE id = ?",
                (*payload, existing["id"]),
            )
        else:
            conn.execute(
                "INSERT INTO positions (id, account_id, token_symbol, token_address, network, quantity, avg_cost_usd, cost_basis_usd, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    make_id("pos"),
                    account_id,
                    token_symbol,
                    token_address,
                    network,
                    str(quantity),
                    str(avg_cost_usd),
                    str(cost_basis_usd),
                    now_iso(),
                ),
            )

    def _account_summary_from_row(self, row: sqlite3.Row) -> AccountSummary:
        return AccountSummary(
            id=row["id"],
            title=row["title"],
            base_currency=row["base_currency"],
            initial_cash_usd=dec(row["initial_cash_usd"]),
            cash_balance_usd=dec(row["cash_balance_usd"]),
            fee_mode=row["fee_mode"],
            fee_bps=dec(row["fee_bps"]),
            slippage_bps=dec(row["slippage_bps"]),
            created_at=row["created_at"],
            deleted_at=row["deleted_at"],
        )

    def _market_view(self, row: sqlite3.Row) -> MarketView:
        return MarketView(
            id=row["id"],
            network=row["network"],
            pair_address=row["pair_address"],
            symbol_display=row["symbol_display"],
            base_token_symbol=row["base_token_symbol"],
            base_token_address=row["base_token_address"],
            quote_token_symbol=row["quote_token_symbol"],
            quote_token_address=row["quote_token_address"],
            dex_id=row["dex_id"],
            source=row["source"],
        )

    def _quote_view(self, market_row: sqlite3.Row, quote: QuoteResult) -> QuoteView:
        return QuoteView(
            market=self._market_view(market_row),
            provider=quote.provider,
            price_usd=quote.price_usd,
            liquidity_usd=quote.liquidity_usd,
            volume_h24_usd=quote.volume_h24_usd,
            fetched_at=quote.fetched_at,
            raw=quote.raw,
        )
