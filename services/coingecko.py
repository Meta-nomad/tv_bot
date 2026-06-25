import asyncio
import logging
from dataclasses import dataclass

import aiohttp

from config.settings import get_settings
from services.cache import CacheService

logger = logging.getLogger(__name__)

COINGECKO_BASE = "https://api.coingecko.com/api/v3"


@dataclass
class CoinInfo:
    coin_id: str
    symbol: str
    name: str
    genesis_date: str | None


@dataclass
class ExchangePair:
    exchange: str
    base: str
    target: str
    trade_url: str | None = None


class CoinGeckoService:
    def __init__(self, session: aiohttp.ClientSession, cache: CacheService) -> None:
        self._session = session
        self._cache = cache
        self._api_key = get_settings().coingecko_api_key

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self._api_key:
            headers["x-cg-demo-api-key"] = self._api_key
        return headers

    async def _get_json(self, url: str, params: dict | None = None) -> dict | list:
        async with self._session.get(url, params=params, headers=self._headers()) as resp:
            if resp.status == 429:
                await asyncio.sleep(2)
                async with self._session.get(url, params=params, headers=self._headers()) as retry:
                    retry.raise_for_status()
                    return await retry.json()
            resp.raise_for_status()
            return await resp.json()

    async def resolve_coin(self, ticker: str) -> CoinInfo | None:
        ticker = ticker.strip().upper()
        cache_key = f"cg_coin_{ticker}"
        cached = self._cache.get(cache_key)
        if cached:
            return CoinInfo(**cached)

        search = await self._get_json(f"{COINGECKO_BASE}/search", {"query": ticker})
        coins = search.get("coins", [])
        if not coins:
            return None

        exact = [c for c in coins if c.get("symbol", "").upper() == ticker]
        chosen = exact[0] if exact else coins[0]
        coin_id = chosen["id"]

        detail = await self._get_json(f"{COINGECKO_BASE}/coins/{coin_id}", {
            "localization": "false",
            "tickers": "false",
            "market_data": "false",
            "community_data": "false",
            "developer_data": "false",
        })

        info = CoinInfo(
            coin_id=coin_id,
            symbol=detail.get("symbol", ticker).upper(),
            name=detail.get("name", ticker),
            genesis_date=detail.get("genesis_date"),
        )
        self._cache.set(cache_key, info.__dict__)
        return info

    async def get_exchange_pairs(self, coin_id: str, symbol: str) -> list[ExchangePair]:
        cache_key = f"cg_tickers_{coin_id}"
        cached = self._cache.get(cache_key)
        if cached:
            return [ExchangePair(**item) for item in cached]

        pairs: list[ExchangePair] = []
        page = 1
        while page <= 5:
            data = await self._get_json(
                f"{COINGECKO_BASE}/coins/{coin_id}/tickers",
                {"page": page, "order": "volume_desc"},
            )
            tickers = data.get("tickers", [])
            if not tickers:
                break
            for t in tickers:
                market = t.get("market", {}) or {}
                exchange = market.get("name") or market.get("identifier") or ""
                base = (t.get("base") or symbol).upper()
                target = (t.get("target") or "").upper()
                if not exchange or not target:
                    continue
                pairs.append(
                    ExchangePair(
                        exchange=exchange,
                        base=base,
                        target=target,
                        trade_url=t.get("trade_url"),
                    )
                )
            if len(tickers) < 100:
                break
            page += 1
            await asyncio.sleep(0.3)

        unique: dict[tuple[str, str, str], ExchangePair] = {}
        for p in pairs:
            unique[(p.exchange.lower(), p.base, p.target)] = p
        result = list(unique.values())
        self._cache.set(cache_key, [p.__dict__ for p in result])
        return result
