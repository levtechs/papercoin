from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import httpx

from papercoin.config import Settings
from papercoin.exceptions import ExternalAPIError, QuoteUnavailableError
from papercoin.utils import dec, now_iso


@dataclass(slots=True)
class ResolvedMarket:
    network: str
    pair_address: str
    symbol_display: str
    base_token_symbol: str
    base_token_address: str
    quote_token_symbol: str
    quote_token_address: str
    dex_id: str | None
    source: str
    confidence: float
    raw: dict[str, Any]


@dataclass(slots=True)
class QuoteResult:
    provider: str
    price_usd: Decimal
    liquidity_usd: Decimal | None
    volume_h24_usd: Decimal | None
    fetched_at: str
    raw: dict[str, Any]


class MarketDataClient:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings()
        self.client = httpx.Client(
            headers={"User-Agent": self.settings.user_agent},
            timeout=self.settings.http_timeout_seconds,
        )

    def close(self) -> None:
        self.client.close()

    def _get_json(self, url: str) -> dict[str, Any]:
        try:
            response = self.client.get(url)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as exc:
            raise ExternalAPIError(str(exc)) from exc

    def search_markets(self, query: str, network: str | None = None) -> list[ResolvedMarket]:
        if ":" in query and "/" not in query:
            query_network, pair_address = query.split(":", 1)
            return [
                ResolvedMarket(
                    network=query_network,
                    pair_address=pair_address,
                    symbol_display=query,
                    base_token_symbol="UNKNOWN",
                    base_token_address="UNKNOWN",
                    quote_token_symbol="UNKNOWN",
                    quote_token_address="UNKNOWN",
                    dex_id=None,
                    source="canonical",
                    confidence=1.0,
                    raw={"query": query},
                )
            ]

        dex_data = self._get_json(
            f"https://api.dexscreener.com/latest/dex/search?q={query}"
        )
        pairs = dex_data.get("pairs") or []
        results: list[ResolvedMarket] = []
        for pair in pairs:
            chain_id = pair.get("chainId") or "unknown"
            if network and chain_id != network:
                continue
            liquidity_usd = dec((pair.get("liquidity") or {}).get("usd") or 0)
            volume_h24 = dec((pair.get("volume") or {}).get("h24") or 0)
            confidence = float(liquidity_usd + volume_h24)
            results.append(
                ResolvedMarket(
                    network=chain_id,
                    pair_address=pair.get("pairAddress") or "",
                    symbol_display=f"{(pair.get('baseToken') or {}).get('symbol', '?')}/{(pair.get('quoteToken') or {}).get('symbol', '?')}",
                    base_token_symbol=(pair.get("baseToken") or {}).get("symbol") or "UNKNOWN",
                    base_token_address=(pair.get("baseToken") or {}).get("address") or "UNKNOWN",
                    quote_token_symbol=(pair.get("quoteToken") or {}).get("symbol") or "UNKNOWN",
                    quote_token_address=(pair.get("quoteToken") or {}).get("address") or "UNKNOWN",
                    dex_id=pair.get("dexId"),
                    source="dexscreener",
                    confidence=confidence,
                    raw=pair,
                )
            )

        results.sort(key=lambda item: item.confidence, reverse=True)
        return results

    def get_pair_quote(self, network: str, pair_address: str) -> QuoteResult:
        data = self._get_json(
            f"https://api.dexscreener.com/latest/dex/pairs/{network}/{pair_address}"
        )
        pairs = data.get("pairs") or []
        if not pairs:
            raise QuoteUnavailableError(f"No quote found for {network}:{pair_address}")
        pair = pairs[0]
        price_usd = dec(pair.get("priceUsd") or 0)
        if price_usd <= 0:
            raise QuoteUnavailableError(f"Invalid quote for {network}:{pair_address}")
        return QuoteResult(
            provider="dexscreener",
            price_usd=price_usd,
            liquidity_usd=dec((pair.get("liquidity") or {}).get("usd") or 0),
            volume_h24_usd=dec((pair.get("volume") or {}).get("h24") or 0),
            fetched_at=now_iso(),
            raw=pair,
        )

    def get_coin_details(self, requested_id: str, network: str) -> dict[str, Any]:
        if network != "solana":
            return {"requested_id": requested_id, "network": network, "note": "coin details currently normalized for Solana token addresses only"}
        data = self._get_json(
            f"https://public-api.solscan.io/token/holders?tokenAddress={requested_id}&limit=10"
        )
        holders = data.get("data") if isinstance(data, dict) else data
        if holders is None and isinstance(data, list):
            holders = data
        holders = holders or []
        return {
            "requested_id": requested_id,
            "network": network,
            "token_address": requested_id,
            "holder_count": len(holders),
            "top_holders": holders,
            "raw": {"holders": holders},
        }

    def get_wallet_details(self, wallet_id: str, network: str) -> dict[str, Any]:
        if network != "solana":
            return {"requested_id": wallet_id, "network": network, "wallet_id": wallet_id, "transactions": [], "raw": {"note": "wallet details currently normalized for Solana only"}}
        data = self._get_json(
            f"https://public-api.solscan.io/account/transactions?account={wallet_id}"
        )
        transactions = data if isinstance(data, list) else data.get("data") or []
        return {
            "requested_id": wallet_id,
            "network": network,
            "wallet_id": wallet_id,
            "transactions": transactions,
            "raw": {"transactions": transactions},
        }
