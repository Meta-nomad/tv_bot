import asyncio
import logging
import os
import sys

from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import Message
import aiohttp

from config.settings import get_settings
from services.cache import CacheService
from services.coingecko import CoinGeckoService
from services.cryptocompare import CryptoCompareService
from services.exchange_apis import ExchangeAPIService
from services.history_finder import HistoryFinderService
from services.types import AnalysisStatus
from utils.formatters import format_analysis_response, format_start_message

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)


async def main() -> None:
    settings = get_settings()
    bot = Bot(token=settings.bot_token)
    dp = Dispatcher()

    timeout = aiohttp.ClientTimeout(total=30, connect=10)
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; CryptoTVBot/1.0; +https://github.com/)",
        "Accept": "application/json",
    }
    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        cache = CacheService()
        if os.getenv("CLEAR_CACHE_ON_START", "").lower() in ("1", "true", "yes"):
            cache.clear_all()
            logger.info("Cache cleared on startup")
        coingecko = CoinGeckoService(session, cache)
        cryptocompare = CryptoCompareService(session, cache)
        exchange_api = ExchangeAPIService(session, cache)
        finder = HistoryFinderService(coingecko, cryptocompare, exchange_api, cache)

        @dp.message(CommandStart())
        async def cmd_start(message: Message) -> None:
            await message.answer(format_start_message())

        @dp.message(F.text)
        async def handle_ticker(message: Message) -> None:
            text = (message.text or "").strip()
            if not text or text.startswith("/"):
                return

            if len(text) > 15 or not text.replace("-", "").isalnum():
                await message.answer("Отправьте корректный тикер, например: BTC")
                return

            wait_msg = await message.answer(f"Ищу историю для {text.upper()}…")

            try:
                outcome = await asyncio.wait_for(finder.analyze_ticker(text), timeout=180)
            except asyncio.TimeoutError:
                await wait_msg.edit_text(
                    "Недостаточно данных для определения самой длинной истории."
                )
                return
            except Exception as exc:
                logger.exception("Analysis failed for %s: %s", text, exc)
                await wait_msg.edit_text(
                    "Недостаточно данных для определения самой длинной истории."
                )
                return

            if outcome.status == AnalysisStatus.NOT_FOUND:
                await wait_msg.edit_text("Монета не найдена. Проверьте тикер.")
                return
            if outcome.status == AnalysisStatus.INSUFFICIENT or outcome.result is None:
                await wait_msg.edit_text(
                    "Недостаточно данных для определения самой длинной истории."
                )
                return

            await wait_msg.edit_text(format_analysis_response(outcome.result))

        logger.info("Bot started")
        await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
