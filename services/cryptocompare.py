import asyncio
import logging
from datetime import date, datetime, timezone

import aiohttp

from config.settings import get_settings
from services.cache import CacheService

logger = logging.getLogger(__name__)

CRYPTOCOMPARE_BASE = "https://min-api.cryptocompare.com/data"


class CryptoCompareService:
    def __init__(self, session: aiohttp.ClientSession, cache: CacheService) -> None:
        self._session = session
        self._cache = cache
        self._api_key = get_settings().cryptocompare_api_key

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Apikey {self._api_key}"
        return headers

    async def _get_json(self, path: str, params: dict) -> dict | None:
        url = f"{CRYPTOCOMPARE_BASE}/{path}"
        for attempt in range(2):
            try:
                async with self._session.get(
                    url, params=params, headers=self._headers(), timeout=aiohttp.ClientTimeout(total=25)
                ) as resp:
                    if resp.status == 429:
                        await asyncio.sleep(1.5 * (attempt + 1))
                        continue
                    if resp.status != 200:
                        logger.debug("CryptoCompare %s status=%s params=%s", path, resp.status, params)
                        return None
                    return await resp.json()
            except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                logger.debug("CryptoCompare request failed: %s", exc)
                if attempt == 0:
                    await asyncio.sleep(0.5)
                    continue
                return None
        return None

    async def find_earliest_daily_date(
        self,
        fsym: str,
        tsym: str,
        exchange: str | None = None,
    ) -> date | None:
        cache_key = f"cc_daily_{fsym}_{tsym}_{exchange or 'agg'}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return date.fromisoformat(cached) if cached else None

        to_ts = int(datetime.now(timezone.utc).timestamp())
        earliest_ts: int | None = None
        empty_streak = 0

        for _ in range(12):
            params: dict = {
                "fsym": fsym.upper(),
                "tsym": tsym.upper(),
                "limit": 2000,
                "toTs": to_ts,
            }
            if exchange:
                params["e"] = exchange

            data = await self._get_json("v2/histoday", params)
            if not data or data.get("Response") == "Error":
                break

            buckets = (data.get("Data") or {}).get("Data") or []
            valid = [b for b in buckets if b.get("time") and (b.get("open") or b.get("close"))]
            if not valid:
                empty_streak += 1
                if empty_streak >= 2:
                    break
                to_ts -= 2000 * 86400
                continue

            empty_streak = 0
            batch_earliest = min(b["time"] for b in valid)
            if earliest_ts is None or batch_earliest < earliest_ts:
                earliest_ts = batch_earliest

            if len(valid) < 2000:
                break

            to_ts = batch_earliest - 86400
            await asyncio.sleep(0.05)

        result = datetime.fromtimestamp(earliest_ts, tz=timezone.utc).date() if earliest_ts else None
        if result:
            self._cache.set(cache_key, result.isoformat())
        return result

    async def count_hourly_gaps(
        self,
        fsym: str,
        tsym: str,
        exchange: str | None = None,
        sample_days: int = 30,
    ) -> float:
        """Return gap score: lower is better (fewer/larger missing hourly candles)."""
        cache_key = f"cc_gaps_{fsym}_{tsym}_{exchange or 'agg'}_{sample_days}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return float(cached)

        to_ts = int(datetime.now(timezone.utc).timestamp())
        candles: list[dict] = []
        needed = min(sample_days * 24, 720)
        fetched = 0

        while fetched < needed:
            limit = min(2000, needed - fetched)
            params: dict = {
                "fsym": fsym.upper(),
                "tsym": tsym.upper(),
                "limit": limit,
                "toTs": to_ts,
            }
            if exchange:
                params["e"] = exchange

            data = await self._get_json("v2/histohour", params)
            if not data or data.get("Response") == "Error":
                break

            buckets = (data.get("Data") or {}).get("Data") or []
            valid = [b for b in buckets if b.get("time")]
            if not valid:
                break

            candles = valid + candles
            fetched += len(valid)
            if len(valid) < limit:
                break
            to_ts = valid[0]["time"] - 3600

        if len(candles) < 2:
            score = 9999.0
            self._cache.set(cache_key, score)
            return score

        candles.sort(key=lambda x: x["time"])
        gap_count = 0
        gap_hours = 0
        for i in range(1, len(candles)):
            delta_h = (candles[i]["time"] - candles[i - 1]["time"]) / 3600
            if delta_h > 1.5:
                gap_count += 1
                gap_hours += int(delta_h - 1)

        score = gap_count * 10 + gap_hours
        self._cache.set(cache_key, score)
        return score
