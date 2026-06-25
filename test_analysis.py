"""CLI test for history finder without Telegram."""

import asyncio
import sys

import aiohttp

from services.cache import CacheService
from services.coingecko import CoinGeckoService
from services.cryptocompare import CryptoCompareService
from services.exchange_apis import ExchangeAPIService
from services.history_finder import HistoryFinderService
from services.types import AnalysisStatus
from utils.formatters import format_analysis_response


async def run(ticker: str) -> None:
    timeout = aiohttp.ClientTimeout(total=30, connect=10)
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; CryptoTVBot/1.0)",
        "Accept": "application/json",
    }
    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        cache = CacheService()
        finder = HistoryFinderService(
            CoinGeckoService(session, cache),
            CryptoCompareService(session, cache),
            ExchangeAPIService(session, cache),
            cache,
        )
        outcome = await finder.analyze_ticker(ticker)
        if outcome.status == AnalysisStatus.NOT_FOUND:
            print("NOT FOUND")
            return
        if outcome.status == AnalysisStatus.INSUFFICIENT:
            print("INSUFFICIENT")
            return
        print(format_analysis_response(outcome.result))


if __name__ == "__main__":
    t = sys.argv[1] if len(sys.argv) > 1 else "BTC"
    asyncio.run(run(t))
