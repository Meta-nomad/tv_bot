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

KNOWN_HISTORICAL_EXCHANGES = (
    "Kraken",
    "Bitfinex",
    "Coinbase",
    "Poloniex",
    "Bittrex",
    "Bitstamp",
    "Binance",
    "Bybit",
    "OKX",
    "KuCoin",
    "Gate.io",
    "HTX",
    "MEXC",
    "Gemini",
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
        if cached:
            if cached.get("status") == AnalysisStatus.SUCCESS.value:
                return AnalysisOutcome(
                    status=AnalysisStatus.SUCCESS,
                    result=self._deserialize_result(cached["result"]),
                )
            return AnalysisOutcome(status=AnalysisStatus(cached["status"]))

        coin = await self._coingecko.resolve_coin(ticker)
        if not coin:
            outcome = AnalysisOutcome(status=AnalysisStatus.NOT_FOUND)
            self._cache.set(cache_key, {"status": outcome.status.value})
            return outcome

        pairs = await self._coingecko.get_exchange_pairs(coin.coin_id, coin.symbol)
        exchanges = self._collect_exchanges(pairs, coin.symbol)

        coin_predates_usdt = self._coin_predates_usdt(coin)
        semaphore = asyncio.Semaphore(6)

        async def bounded_eval(exchange: str) -> ExchangeHistoryResult | None:
            async with semaphore:
                return await self._evaluate_exchange(coin.symbol, exchange, coin_predates_usdt)

        tasks = [bounded_eval(exchange) for exchange in exchanges]
        results = [r for r in await asyncio.gather(*tasks) if r is not None]

        if not results:
            outcome = AnalysisOutcome(status=AnalysisStatus.INSUFFICIENT)
            self._cache.set(cache_key, {"status": outcome.status.value})
            return outcome

        ranked = self._rank_results(results, coin_predates_usdt)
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

    def _collect_exchanges(
        self,
        pairs: list[ExchangePair],
        symbol: str,
    ) -> list[str]:
        exchanges: set[str] = set(KNOWN_HISTORICAL_EXCHANGES)

        for pair in pairs:
            if pair.base.upper() != symbol.upper():
                continue
            quote = pair.target.upper()
            if quote not in SUPPORTED_QUOTES:
                continue
            key = pair.exchange.strip()
            if get_tv_exchange_prefix(key):
                exchanges.add(key)

        return sorted(exchanges)

    async def _evaluate_exchange(
        self,
        symbol: str,
        exchange: str,
        coin_predates_usdt: bool,
    ) -> ExchangeHistoryResult | None:
        if not get_tv_exchange_prefix(exchange):
            return None

        quote_dates: dict[str, date] = {}
        cc_exchange = to_cryptocompare_exchange(exchange)

        for quote in SUPPORTED_QUOTES:
            dates: list[date] = []

            cc_date = await self._cryptocompare.find_earliest_daily_date(
                symbol, quote, cc_exchange
            )
            if cc_date:
                dates.append(cc_date)

            ex_date = await self._exchange_api.find_earliest_date(exchange, symbol, quote)
            if ex_date:
                dates.append(ex_date)

            if dates:
                quote_dates[quote] = min(dates)

        if not quote_dates:
            return None

        chosen_quote = self._choose_quote(quote_dates, coin_predates_usdt)
        start_date = quote_dates[chosen_quote]
        gap_score = await self._cryptocompare.count_hourly_gaps(
            symbol, chosen_quote, cc_exchange
        )

        tv_symbol = build_tradingview_symbol(exchange, symbol, chosen_quote)
        if not tv_symbol:
            return None

        return ExchangeHistoryResult(
            exchange=exchange,
            quote=chosen_quote,
            start_date=start_date,
            gap_score=gap_score,
            tv_symbol=tv_symbol,
        )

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

    def _rank_results(
        self,
        results: list[ExchangeHistoryResult],
        coin_predates_usdt: bool,
    ) -> list[ExchangeHistoryResult]:
        def sort_key(item: ExchangeHistoryResult) -> tuple:
            quote_rank = self._quote_rank(item.quote, coin_predates_usdt)
            return (item.start_date, item.gap_score, quote_rank)

        return sorted(results, key=sort_key)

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
