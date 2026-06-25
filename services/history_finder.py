import asyncio
import logging
from datetime import date

from config.settings import USDT_LAUNCH_DATE
from services.cache import CacheService
from services.coingecko import CoinGeckoService, CoinInfo, ExchangePair
from services.cryptocompare import CryptoCompareService
from services.exchange_apis import ExchangeAPIService, to_cryptocompare_exchange
from services.types import AnalysisOutcome, AnalysisStatus
from utils.formatters import ExchangeHistoryResult, TickerAnalysisResult
from utils.symbol_builder import build_tradingview_symbol, get_tv_exchange_prefix

logger = logging.getLogger(__name__)

SUPPORTED_QUOTES = ("USDT", "USD", "BTC")

# Сначала биржи с самой длинной историей
PRIORITY_EXCHANGES = (
    "Bitstamp",
    "Kraken",
    "Bitfinex",
    "Coinbase",
    "Poloniex",
    "Bittrex",
    "Binance",
    "Gemini",
    "Bybit",
    "OKX",
    "KuCoin",
    "Gate.io",
    "HTX",
    "MEXC",
    "HitBTC",
)


class HistoryFinderService:
    def __init__(
        self,
        coingecko: CoinGeckoService,
        cryptocompare: CryptoCompareService,
        exchange_api: ExchangeAPIService,
        cache: CacheService,
    ) -> None:
        self._coingecko = coingecko
        self._cryptocompare = cryptocompare
        self._exchange_api = exchange_api
        self._cache = cache

    async def analyze_ticker(self, ticker: str) -> AnalysisOutcome:
        ticker = ticker.strip().upper()
        cache_key = f"analysis_{ticker}"
        cached = self._cache.get(cache_key)
        if cached and cached.get("status") == AnalysisStatus.SUCCESS.value:
            return AnalysisOutcome(
                status=AnalysisStatus.SUCCESS,
                result=self._deserialize_result(cached["result"]),
            )

        coin = await self._coingecko.resolve_coin(ticker)
        if not coin:
            logger.info("Coin not found: %s", ticker)
            return AnalysisOutcome(status=AnalysisStatus.NOT_FOUND)

        try:
            pairs = await self._coingecko.get_exchange_pairs(coin.coin_id, coin.symbol)
        except Exception as exc:
            logger.warning("CoinGecko tickers failed for %s: %s", ticker, exc)
            pairs = []

        exchanges = self._collect_exchanges(pairs, coin.symbol)
        coin_predates_usdt = self._coin_predates_usdt(coin)
        semaphore = asyncio.Semaphore(5)

        async def bounded_eval(exchange: str) -> ExchangeHistoryResult | None:
            async with semaphore:
                try:
                    return await self._evaluate_exchange(coin.symbol, exchange, coin_predates_usdt)
                except Exception as exc:
                    logger.warning("Exchange eval failed %s/%s: %s", exchange, coin.symbol, exc)
                    return None

        raw = await asyncio.gather(*[bounded_eval(ex) for ex in exchanges], return_exceptions=True)
        results: list[ExchangeHistoryResult] = []
        for item in raw:
            if isinstance(item, ExchangeHistoryResult):
                results.append(item)

        if not results:
            logger.warning("No history results for %s (checked %d exchanges)", ticker, len(exchanges))
            return AnalysisOutcome(status=AnalysisStatus.INSUFFICIENT)

        logger.info("Found %d exchange results for %s", len(results), ticker)

        ranked = await self._rank_with_gaps(results, coin.symbol, coin_predates_usdt)
        best = ranked[0]
        alternatives = ranked[1:6]

        analysis = TickerAnalysisResult(
            ticker=coin.symbol,
            coin_name=coin.name,
            best=best,
            alternatives=alternatives,
        )
        self._cache.set(
            cache_key,
            {"status": AnalysisStatus.SUCCESS.value, "result": self._serialize_result(analysis)},
        )
        return AnalysisOutcome(status=AnalysisStatus.SUCCESS, result=analysis)

    def _coin_predates_usdt(self, coin: CoinInfo) -> bool:
        if coin.genesis_date:
            try:
                genesis = date.fromisoformat(coin.genesis_date)
                return genesis < USDT_LAUNCH_DATE
            except ValueError:
                pass
        return coin.symbol in {
            "BTC", "ETH", "LTC", "XRP", "DOGE", "XMR", "DASH", "XLM", "XEM", "NXT",
            "ZEC", "ETC", "BCH", "BSV", "NEO", "QTUM", "OMG", "BAT", "ZRX",
        }

    def _collect_exchanges(self, pairs: list[ExchangePair], symbol: str) -> list[str]:
        seen: set[str] = set()
        ordered: list[str] = []

        for name in PRIORITY_EXCHANGES:
            if get_tv_exchange_prefix(name):
                key = name.strip()
                if key not in seen:
                    seen.add(key)
                    ordered.append(key)

        for pair in pairs:
            if pair.base.upper() != symbol.upper():
                continue
            if pair.target.upper() not in SUPPORTED_QUOTES:
                continue
            key = pair.exchange.strip()
            if get_tv_exchange_prefix(key) and key not in seen:
                seen.add(key)
                ordered.append(key)

        return ordered

    async def _quote_earliest(
        self,
        symbol: str,
        exchange: str,
        quote: str,
        cc_exchange: str | None,
    ) -> date | None:
        dates: list[date] = []

        ex_date = await self._exchange_api.find_earliest_date(exchange, symbol, quote)
        if ex_date:
            dates.append(ex_date)

        if not dates:
            cc_date = await self._cryptocompare.find_earliest_daily_date(
                symbol, quote, cc_exchange
            )
            if cc_date:
                dates.append(cc_date)

        return min(dates) if dates else None

    async def _evaluate_exchange(
        self,
        symbol: str,
        exchange: str,
        coin_predates_usdt: bool,
    ) -> ExchangeHistoryResult | None:
        if not get_tv_exchange_prefix(exchange):
            return None

        cc_exchange = to_cryptocompare_exchange(exchange)
        quote_dates: dict[str, date] = {}

        quote_results = await asyncio.gather(
            *[self._quote_earliest(symbol, exchange, q, cc_exchange) for q in SUPPORTED_QUOTES],
            return_exceptions=True,
        )
        for quote, result in zip(SUPPORTED_QUOTES, quote_results):
            if isinstance(result, date):
                quote_dates[quote] = result

        if not quote_dates:
            return None

        chosen_quote = self._choose_quote(quote_dates, coin_predates_usdt)
        start_date = quote_dates[chosen_quote]
        tv_symbol = build_tradingview_symbol(exchange, symbol, chosen_quote)
        if not tv_symbol:
            return None

        return ExchangeHistoryResult(
            exchange=exchange,
            quote=chosen_quote,
            start_date=start_date,
            gap_score=9999.0,
            tv_symbol=tv_symbol,
        )

    async def _rank_with_gaps(
        self,
        results: list[ExchangeHistoryResult],
        symbol: str,
        coin_predates_usdt: bool,
    ) -> list[ExchangeHistoryResult]:
        prelim = sorted(
            results,
            key=lambda r: (r.start_date, self._quote_rank(r.quote, coin_predates_usdt)),
        )
        best_date = prelim[0].start_date
        finalists = [r for r in prelim if r.start_date == best_date][:5]

        async def add_gap(item: ExchangeHistoryResult) -> ExchangeHistoryResult:
            cc_ex = to_cryptocompare_exchange(item.exchange)
            try:
                gap = await self._cryptocompare.count_hourly_gaps(symbol, item.quote, cc_ex)
            except Exception:
                gap = 9999.0
            return ExchangeHistoryResult(
                exchange=item.exchange,
                quote=item.quote,
                start_date=item.start_date,
                gap_score=gap,
                tv_symbol=item.tv_symbol,
            )

        with_gaps = await asyncio.gather(*[add_gap(r) for r in finalists])
        gap_map = {r.tv_symbol: r for r in with_gaps}

        def sort_key(item: ExchangeHistoryResult) -> tuple:
            enriched = gap_map.get(item.tv_symbol, item)
            return (
                enriched.start_date,
                enriched.gap_score,
                self._quote_rank(enriched.quote, coin_predates_usdt),
            )

        return sorted(prelim, key=sort_key)

    def _choose_quote(self, quote_dates: dict[str, date], coin_predates_usdt: bool) -> str:
        if coin_predates_usdt:
            if "BTC" in quote_dates:
                btc_date = quote_dates["BTC"]
                usd_date = quote_dates.get("USD")
                usdt_date = quote_dates.get("USDT")
                others = [d for d in (usd_date, usdt_date) if d]
                if not others or btc_date < min(others):
                    return "BTC"
            if "USD" in quote_dates:
                usd_date = quote_dates["USD"]
                usdt_date = quote_dates.get("USDT")
                if not usdt_date or usd_date <= usdt_date:
                    return "USD"
            if "USDT" in quote_dates:
                return "USDT"
        else:
            if "USDT" in quote_dates:
                usdt_date = quote_dates["USDT"]
                usd_date = quote_dates.get("USD")
                btc_date = quote_dates.get("BTC")
                others = [d for d in (usd_date, btc_date) if d]
                if not others or usdt_date <= min(others):
                    return "USDT"
            if "USD" in quote_dates:
                return "USD"
            if "BTC" in quote_dates:
                return "BTC"

        return min(quote_dates.items(), key=lambda x: x[1])[0]

    def _quote_rank(self, quote: str, coin_predates_usdt: bool) -> int:
        if coin_predates_usdt:
            order = {"USD": 0, "BTC": 1, "USDT": 2}
        else:
            order = {"USDT": 0, "USD": 1, "BTC": 2}
        return order.get(quote, 9)

    def _serialize_result(self, result: TickerAnalysisResult) -> dict:
        return {
            "ticker": result.ticker,
            "coin_name": result.coin_name,
            "best": result.best.__dict__,
            "alternatives": [a.__dict__ for a in result.alternatives],
        }

    def _deserialize_result(self, data: dict) -> TickerAnalysisResult:
        best = ExchangeHistoryResult(
            **{**data["best"], "start_date": date.fromisoformat(data["best"]["start_date"])}
        )
        alternatives = [
            ExchangeHistoryResult(
                **{**a, "start_date": date.fromisoformat(a["start_date"])}
            )
            for a in data.get("alternatives", [])
        ]
        return TickerAnalysisResult(
            ticker=data["ticker"],
            coin_name=data["coin_name"],
            best=best,
            alternatives=alternatives,
        )
