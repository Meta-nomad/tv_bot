from dataclasses import dataclass
from datetime import date
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = PROJECT_ROOT / ".cache"

# Tether (USDT) first issuance on Omni Layer
USDT_LAUNCH_DATE = date(2014, 10, 6)

# Quote currencies in evaluation order (adjusted dynamically per coin age)
QUOTE_CURRENCIES = ("USDT", "USD", "BTC")

# Known historical exchanges -> TradingView prefix
EXCHANGE_TV_MAP: dict[str, str] = {
    "kraken": "KRAKEN",
    "bitfinex": "BITFINEX",
    "coinbase": "COINBASE",
    "coinbase exchange": "COINBASE",
    "gdax": "COINBASE",
    "poloniex": "POLONIEX",
    "bittrex": "BITTREX",
    "bitstamp": "BITSTAMP",
    "binance": "BINANCE",
    "bybit": "BYBIT",
    "okx": "OKX",
    "okex": "OKX",
    "kucoin": "KUCOIN",
    "gate.io": "GATEIO",
    "gateio": "GATEIO",
    "gate": "GATEIO",
    "huobi": "HTX",
    "htx": "HTX",
    "mexc": "MEXC",
    "gemini": "GEMINI",
    "hitbtc": "HITBTC",
    "cryptocom": "CRYPTOCOM",
    "crypto.com": "CRYPTOCOM",
}

# Human-readable exchange names
EXCHANGE_DISPLAY_NAMES: dict[str, str] = {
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
    "huobi": "HTX",
    "htx": "HTX",
    "mexc": "MEXC",
    "gemini": "Gemini",
    "hitbtc": "HitBTC",
    "cryptocom": "Crypto.com",
    "crypto.com": "Crypto.com",
}


@dataclass(frozen=True)
class Settings:
    bot_token: str
    cryptocompare_api_key: str
    coingecko_api_key: str
    cache_ttl_hours: int
    cache_dir: Path

    @classmethod
    def from_env(cls) -> "Settings":
        token = os.getenv("BOT_TOKEN", "").strip()
        if not token:
            raise ValueError("BOT_TOKEN is not set in .env")

        return cls(
            bot_token=token,
            cryptocompare_api_key=os.getenv("CRYPTOCOMPARE_API_KEY", "").strip(),
            coingecko_api_key=os.getenv("COINGECKO_API_KEY", "").strip(),
            cache_ttl_hours=int(os.getenv("CACHE_TTL_HOURS", "24")),
            cache_dir=CACHE_DIR,
        )


def get_settings() -> Settings:
    return Settings.from_env()


# Lazy singleton; validated on first access from bot entrypoint
_settings: Settings | None = None


def settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings.from_env()
    return _settings
