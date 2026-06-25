from dataclasses import dataclass
from datetime import date

from utils.symbol_builder import (
    build_tradingview_symbol,
    build_tradingview_url,
    format_date,
    get_display_exchange_name,
)


@dataclass
class ExchangeHistoryResult:
    exchange: str
    quote: str
    start_date: date
    gap_score: float
    tv_symbol: str


@dataclass
class TickerAnalysisResult:
    ticker: str
    coin_name: str
    best: ExchangeHistoryResult
    alternatives: list[ExchangeHistoryResult]


def format_analysis_response(result: TickerAnalysisResult) -> str:
    best = result.best
    lines = [
        f"Монета: {result.ticker.upper()}",
        "",
        f"Лучший график:\n{best.tv_symbol}",
        "",
        f"Биржа:\n{get_display_exchange_name(best.exchange)}",
        "",
        f"История с:\n{format_date(best.start_date)}",
        "",
        f"Ссылка TradingView:\n{build_tradingview_url(best.tv_symbol)}",
    ]

    if result.alternatives:
        alt_symbols = [alt.tv_symbol for alt in result.alternatives[:5]]
        lines.extend(["", "Альтернативы:", "\n".join(alt_symbols)])

    return "\n".join(lines)


def format_start_message() -> str:
    return (
        "Отправьте тикер монеты:\n"
        "BTC\n"
        "ETH\n"
        "ZEC\n"
        "DOGE\n"
        "SOL\n\n"
        "Я найду биржу с самой длинной историей цены для TradingView."
    )
