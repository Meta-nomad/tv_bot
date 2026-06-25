import asyncio
import logging
from datetime import date, datetime, timezone

import aiohttp

from services.cache import CacheService

logger = logging.getLogger(__name__)

# CoinGecko / human name -> CryptoCompare exchange slug
EXCHANGE_CC_MAP: dict[str, str] = {
    "kraken": "Kraken",
    "bitfinex": "Bitfinex",
    "coinbase": "Coinbase",
    "coinbase exchange": "Coinbase",
    "gdax": "Coinbase",
    "poloniex": "Poloniex",
    "bittrex": "Bittrex",
    "bitstamp": "Bitstamp",
    "binance": "Binance",
    "bybit": "Bybit",
    "okx": "OKX",
    "okex": "OKX",
    "kucoin": "KuCoin",
    "gate.io": "Gate.io",
    "gateio": "Gate.io",
    "gate": "Gate.io",
    "huobi": "Huobi",
    "htx": "Huobi",
    "mexc": "MEXC",
    "gemini": "Gemini",
    "hitbtc": "HitBTC",
    "cryptocom": "Crypto.com",
    "crypto.com": "Crypto.com",
}


def normalize_exchange_key(name: str) -> str:
    return name.strip().lower().replace("_", " ")


def to_cryptocompare_exchange(name: str) -> str | None:
    key = normalize_exchange_key(name)
    if key in EXCHANGE_CC_MAP:
        return EXCHANGE_CC_MAP[key]
    compact = key.replace(" ", "").replace(".", "")
    for known, cc_name in EXCHANGE_CC_MAP.items():
        if known.replace(" ", "") == compact:
            return cc_name
    return None


class ExchangeAPIService:
    """Direct exchange REST APIs for earliest candle discovery."""

    def __init__(self, session: aiohttp.ClientSession, cache: CacheService) -> None:
        self._session = session
        self._cache = cache

    async def find_earliest_date(
        self,
        exchange: str,
        base: str,
        quote: str,
    ) -> date | None:
        key = normalize_exchange_key(exchange)
        cache_key = f"ex_earliest_{key}_{base}_{quote}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return date.fromisoformat(cached) if cached else None

        fetchers = {
            "kraken": self._kraken,
            "bitfinex": self._bitfinex,
            "bitstamp": self._bitstamp,
            "binance": self._binance,
            "coinbase": self._coinbase,
            "coinbase exchange": self._coinbase,
            "gdax": self._coinbase,
            "poloniex": self._poloniex,
            "bittrex": self._bittrex,
            "bybit": self._bybit,
            "okx": self._okx,
            "okex": self._okx,
            "kucoin": self._kucoin,
            "gate.io": self._gateio,
            "gateio": self._gateio,
            "gate": self._gateio,
            "huobi": self._huobi,
            "htx": self._huobi,
            "mexc": self._mexc,
        }

        fetcher = fetchers.get(key)
        if not fetcher:
            return None

        try:
            result = await asyncio.wait_for(fetcher(base.upper(), quote.upper()), timeout=20)
        except Exception as exc:
            logger.debug("Exchange API %s failed for %s/%s: %s", exchange, base, quote, exc)
            result = None

        if result:
            self._cache.set(cache_key, result.isoformat())
        return result

    async def _kraken(self, base: str, quote: str) -> date | None:
        pair_candidates = [
            f"{base}{quote}",
            f"X{base}Z{quote}",
            f"XXBTZ{quote}" if base == "BTC" else None,
            f"XBT{quote}" if base == "BTC" else None,
        ]
        pair_candidates = [p for p in pair_candidates if p]

        for pair in pair_candidates:
            result = await self._kraken_ohlc(pair)
            if result:
                return result
        return None

    async def _kraken_ohlc(self, pair: str) -> date | None:
        url = "https://api.kraken.com/0/public/OHLC"
        since = 0
        earliest: int | None = None

        for _ in range(40):
            params = {"pair": pair, "interval": 1440, "since": since}
            async with self._session.get(url, params=params) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()
            if data.get("error"):
                return None

            result = data.get("result") or {}
            keys = [k for k in result if k != "last"]
            if not keys:
                break
            candles = result[keys[0]]
            if not candles:
                break
            batch_first = int(candles[0][0])
            if earliest is None or batch_first < earliest:
                earliest = batch_first
            last_ts = int(result.get("last", 0))
            if last_ts <= since:
                break
            since = last_ts

        return datetime.fromtimestamp(earliest, tz=timezone.utc).date() if earliest else None

    async def _bitfinex(self, base: str, quote: str) -> date | None:
        symbol = f"t{base}{quote}"
        url = f"https://api-pub.bitfinex.com/v2/candles/trade:1D:{symbol}/hist"
        params = {"limit": 10000, "sort": 1}
        async with self._session.get(url, params=params) as resp:
            if resp.status != 200:
                return None
            candles = await resp.json()
        if not candles or not isinstance(candles, list):
            return None
        ts_ms = candles[0][0]
        return datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc).date()

    async def _bitstamp(self, base: str, quote: str) -> date | None:
        pair = f"{base.lower()}{quote.lower()}"
        url = f"https://www.bitstamp.net/api/v2/ohlc/{pair}/"
        end = int(datetime.now(timezone.utc).timestamp())
        earliest: int | None = None

        for _ in range(20):
            start = max(0, end - 86400 * 1000)
            params = {"step": 86400, "limit": 1000, "start": start, "end": end}
            try:
                async with self._session.get(
                    url, params=params, timeout=aiohttp.ClientTimeout(total=15)
                ) as resp:
                    if resp.status != 200:
                        return None
                    data = await resp.json()
            except (aiohttp.ClientError, asyncio.TimeoutError):
                return None

            ohlc = data.get("data", {}).get("ohlc", [])
            if not ohlc:
                break
            batch_min = min(int(c["timestamp"]) for c in ohlc)
            if earliest is None or batch_min < earliest:
                earliest = batch_min
            if start == 0 or len(ohlc) < 1000:
                break
            end = batch_min - 86400

        return datetime.fromtimestamp(earliest, tz=timezone.utc).date() if earliest else None

    async def _binance(self, base: str, quote: str) -> date | None:
        symbol = f"{base}{quote}"
        url = "https://api.binance.com/api/v3/klines"
        start = 1281494400000  # 2010-08-11 approx search start
        earliest: int | None = None

        for _ in range(50):
            params = {"symbol": symbol, "interval": "1d", "startTime": start, "limit": 1000}
            async with self._session.get(url, params=params) as resp:
                if resp.status != 200:
                    return None
                klines = await resp.json()
            if not klines:
                break
            batch_first = int(klines[0][0])
            if earliest is None or batch_first < earliest:
                earliest = batch_first
            if len(klines) < 1000:
                break
            start = int(klines[-1][0]) + 86400000

        return datetime.fromtimestamp(earliest / 1000, tz=timezone.utc).date() if earliest else None

    async def _coinbase(self, base: str, quote: str) -> date | None:
        product = f"{base}-{quote}"
        url = f"https://api.exchange.coinbase.com/products/{product}/candles"
        params = {"granularity": 86400}
        async with self._session.get(url, params=params) as resp:
            if resp.status != 200:
                return None
            candles = await resp.json()
        if not candles or not isinstance(candles, list):
            return None
        earliest_ts = min(int(c[0]) for c in candles)
        return datetime.fromtimestamp(earliest_ts, tz=timezone.utc).date()

    async def _poloniex(self, base: str, quote: str) -> date | None:
        symbol = f"{base}_{quote}"
        url = "https://api.poloniex.com/markets/candles"
        params = {"symbol": symbol, "interval": "DAY1", "limit": 500}
        async with self._session.get(url, params=params) as resp:
            if resp.status != 200:
                return None
            data = await resp.json()
        if not data:
            return None
        earliest_ts = min(int(c["startTime"]) // 1000 for c in data)
        return datetime.fromtimestamp(earliest_ts, tz=timezone.utc).date()

    async def _bittrex(self, base: str, quote: str) -> date | None:
        symbol = f"{base}-{quote}"
        url = f"https://api.bittrex.com/v3/markets/{symbol}/candles/DAY_1/historical/2020-01-01/2025-12-31"
        async with self._session.get(url) as resp:
            if resp.status != 200:
                return None
            data = await resp.json()
        if not data:
            return None
        earliest = min(datetime.fromisoformat(c["startsAt"].replace("Z", "+00:00")) for c in data)
        return earliest.date()

    async def _bybit(self, base: str, quote: str) -> date | None:
        symbol = f"{base}{quote}"
        url = "https://api.bybit.com/v5/market/kline"
        end = int(datetime.now(timezone.utc).timestamp() * 1000)
        earliest: int | None = None
        for _ in range(30):
            params = {
                "category": "spot",
                "symbol": symbol,
                "interval": "D",
                "end": end,
                "limit": 1000,
            }
            async with self._session.get(url, params=params) as resp:
                if resp.status != 200:
                    return None
                payload = await resp.json()
            rows = (payload.get("result") or {}).get("list") or []
            if not rows:
                break
            ts_vals = [int(r[0]) for r in rows]
            batch_min = min(ts_vals)
            if earliest is None or batch_min < earliest:
                earliest = batch_min
            if len(rows) < 1000:
                break
            end = batch_min - 86400000
        return datetime.fromtimestamp(earliest / 1000, tz=timezone.utc).date() if earliest else None

    async def _okx(self, base: str, quote: str) -> date | None:
        inst = f"{base}-{quote}"
        url = "https://www.okx.com/api/v5/market/history-candles"
        after = ""
        earliest: int | None = None
        for _ in range(30):
            params = {"instId": inst, "bar": "1D", "limit": 300}
            if after:
                params["after"] = after
            async with self._session.get(url, params=params) as resp:
                if resp.status != 200:
                    return None
                payload = await resp.json()
            rows = (payload.get("data") or [])
            if not rows:
                break
            ts_vals = [int(r[0]) for r in rows]
            batch_min = min(ts_vals)
            if earliest is None or batch_min < earliest:
                earliest = batch_min
            if len(rows) < 300:
                break
            after = str(batch_min)
        return datetime.fromtimestamp(earliest / 1000, tz=timezone.utc).date() if earliest else None

    async def _kucoin(self, base: str, quote: str) -> date | None:
        symbol = f"{base}-{quote}"
        url = "https://api.kucoin.com/api/v1/market/candles"
        end = int(datetime.now(timezone.utc).timestamp())
        earliest: int | None = None
        for _ in range(30):
            params = {"symbol": symbol, "type": "1day", "endAt": end, "startAt": end - 86400 * 1500}
            async with self._session.get(url, params=params) as resp:
                if resp.status != 200:
                    return None
                payload = await resp.json()
            rows = (payload.get("data") or [])
            if not rows:
                break
            ts_vals = [int(r[0]) for r in rows]
            batch_min = min(ts_vals)
            if earliest is None or batch_min < earliest:
                earliest = batch_min
            if len(rows) < 100:
                break
            end = batch_min - 86400
        return datetime.fromtimestamp(earliest, tz=timezone.utc).date() if earliest else None

    async def _gateio(self, base: str, quote: str) -> date | None:
        pair = f"{base}_{quote}"
        url = "https://api.gateio.ws/api/v4/spot/candlesticks"
        to_ts = int(datetime.now(timezone.utc).timestamp())
        earliest: int | None = None
        for _ in range(30):
            params = {"currency_pair": pair, "interval": "1d", "to": to_ts, "limit": 1000}
            async with self._session.get(url, params=params) as resp:
                if resp.status != 200:
                    return None
                rows = await resp.json()
            if not rows:
                break
            ts_vals = [int(r[0]) for r in rows]
            batch_min = min(ts_vals)
            if earliest is None or batch_min < earliest:
                earliest = batch_min
            if len(rows) < 1000:
                break
            to_ts = batch_min - 86400
        return datetime.fromtimestamp(earliest, tz=timezone.utc).date() if earliest else None

    async def _huobi(self, base: str, quote: str) -> date | None:
        symbol = f"{base.lower()}{quote.lower()}"
        url = "https://api.huobi.pro/market/history/kline"
        earliest: int | None = None
        for _ in range(30):
            params = {"symbol": symbol, "period": "1day", "size": 2000}
            async with self._session.get(url, params=params) as resp:
                if resp.status != 200:
                    return None
                payload = await resp.json()
            rows = payload.get("data") or []
            if not rows:
                break
            ts_vals = [int(r["id"]) for r in rows]
            batch_min = min(ts_vals)
            if earliest is None or batch_min < earliest:
                earliest = batch_min
            if len(rows) < 2000:
                break
        return datetime.fromtimestamp(earliest, tz=timezone.utc).date() if earliest else None

    async def _mexc(self, base: str, quote: str) -> date | None:
        symbol = f"{base}{quote}"
        url = "https://api.mexc.com/api/v3/klines"
        start = 1281494400000
        earliest: int | None = None
        for _ in range(30):
            params = {"symbol": symbol, "interval": "1d", "startTime": start, "limit": 1000}
            async with self._session.get(url, params=params) as resp:
                if resp.status != 200:
                    return None
                klines = await resp.json()
            if not klines:
                break
            batch_first = int(klines[0][0])
            if earliest is None or batch_first < earliest:
                earliest = batch_first
            if len(klines) < 1000:
                break
            start = int(klines[-1][0]) + 86400000
        return datetime.fromtimestamp(earliest / 1000, tz=timezone.utc).date() if earliest else None
