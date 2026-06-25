from datetime import date
from urllib.parse import quote

from config.settings import EXCHANGE_DISPLAY_NAMES, EXCHANGE_TV_MAP


def normalize_exchange_name(name: str) -> str:
    return name.strip().lower().replace("_", " ")


def get_tv_exchange_prefix(exchange: str) -> str | None:
    key = normalize_exchange_name(exchange)
    if key in EXCHANGE_TV_MAP:
        return EXCHANGE_TV_MAP[key]
    compact = key.replace(" ", "").replace(".", "")
    if compact in EXCHANGE_TV_MAP:
        return EXCHANGE_TV_MAP[compact]
    for known, prefix in EXCHANGE_TV_MAP.items():
        if known in key or key in known:
            return prefix
    return None


def get_display_exchange_name(exchange: str) -> str:
    key = normalize_exchange_name(exchange)
    if key in EXCHANGE_DISPLAY_NAMES:
        return EXCHANGE_DISPLAY_NAMES[key]
    compact = key.replace(" ", "").replace(".", "")
    if compact in EXCHANGE_DISPLAY_NAMES:
        return EXCHANGE_DISPLAY_NAMES[compact]
    return exchange.strip().title()


def build_tradingview_symbol(exchange: str, base: str, quote: str) -> str | None:
    prefix = get_tv_exchange_prefix(exchange)
    if not prefix:
        return None
    return f"{prefix}:{base.upper()}{quote.upper()}"


def build_tradingview_url(symbol: str) -> str:
    return f"https://www.tradingview.com/chart/?symbol={quote(symbol, safe='')}"


def format_date(d: date) -> str:
    return d.isoformat()
