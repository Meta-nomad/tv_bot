# Crypto TradingView History Bot

Telegram-бот на Python, который по тикеру криптовалюты находит биржу и торговую пару с **самой ранней доступной историей цены** для графика TradingView.

## Возможности

- Поиск монеты по тикеру через CoinGecko
- Сбор бирж из CoinGecko, CryptoCompare и прямых биржевых API
- Определение самой ранней даты дневной истории для пар USDT / USD / BTC
- При равной дате начала — сравнение часовых графиков на разрывы (gap score)
- Приоритет котировок:
  - **Монета старше USDT (до 2014-10-06):** USD → BTC → USDT
  - **Монета моложе USDT:** USDT → USD → BTC
- Кэширование результатов на 24 часа
- Формирование символов TradingView (`KRAKEN:ZECUSD`, `BINANCE:DOGEUSDT`, …)

## Структура проекта

```
crypto-tradingview-bot/
├── bot/
│   ├── __init__.py
│   └── main.py              # Telegram-бот (aiogram)
├── config/
│   ├── __init__.py
│   └── settings.py          # Настройки и маппинг бирж
├── services/
│   ├── cache.py             # Файловый кэш 24ч
│   ├── coingecko.py         # CoinGecko API
│   ├── cryptocompare.py     # CryptoCompare (daily + hourly gaps)
│   ├── exchange_apis.py     # Kraken, Bitfinex, Binance, …
│   ├── history_finder.py    # Основная логика ранжирования
│   └── types.py
├── utils/
│   ├── formatters.py        # Формат ответов бота
│   └── symbol_builder.py    # TradingView символы и ссылки
├── run.py                   # Точка входа
├── requirements.txt
├── .env.example
└── README.md
```

## Требования

- Python 3.12+
- Токен Telegram-бота ([@BotFather](https://t.me/BotFather))

## Установка

```bash
cd crypto-tradingview-bot

python -m venv .venv

# Windows
.venv\Scripts\activate

# Linux / macOS
source .venv/bin/activate

pip install -r requirements.txt
```

## Настройка

Скопируйте пример конфигурации и укажите токен:

```bash
copy .env.example .env
```

Отредактируйте `.env`:

```env
BOT_TOKEN=123456789:ABCdefGHIjklMNOpqrsTUVwxyz
CRYPTOCOMPARE_API_KEY=
COINGECKO_API_KEY=
CACHE_TTL_HOURS=24
```

- `BOT_TOKEN` — **обязателен**
- `CRYPTOCOMPARE_API_KEY` и `COINGECKO_API_KEY` — опциональны, но повышают лимиты API

## Запуск

```bash
python run.py
```

или

```bash
python -m bot.main
```

## Использование

1. Откройте бота в Telegram
2. Отправьте `/start` — получите инструкцию
3. Отправьте тикер, например: `BTC`, `ZEC`, `SOL`

### Пример ответа

```
Монета: ZEC

Лучший график:
KRAKEN:ZECUSD

Биржа:
Kraken

История с:
2016-10-29

Ссылка TradingView:
https://www.tradingview.com/chart/?symbol=KRAKEN%3AZECUSD

Альтернативы:
BITFINEX:ZECUSD
COINBASE:ZECUSD
```

## Алгоритм

1. Резолв тикера через CoinGecko
2. Сбор списка бирж (CoinGecko tickers + известные исторические площадки)
3. Для каждой биржи — поиск самой ранней даты через:
   - CryptoCompare `histoday`
   - Прямые API бирж (Kraken, Bitfinex, Bitstamp, Binance, …)
4. Выбор котировки по правилам USDT/USD/BTC
5. Ранжирование: **дата начала → gap score (часовой график) → приоритет котировки**
6. Кэш на 24 часа

## Ошибки

| Ситуация | Сообщение |
|----------|-----------|
| Тикер не найден | `Монета не найдена. Проверьте тикер.` |
| Нет истории | `Недостаточно данных для определения самой длинной истории.` |

## Деплой на Railway

Бот работает через **long polling** — отдельный HTTP-порт не нужен. Это фоновый worker-процесс.

### Шаги

1. Загрузите репозиторий на GitHub (или подключите локальную папку через Railway CLI).
2. В [Railway](https://railway.app) создайте **New Project → Deploy from GitHub repo**.
3. Откройте сервис → **Variables** и добавьте:

| Переменная | Обязательно | Описание |
|------------|-------------|----------|
| `BOT_TOKEN` | Да | Токен от [@BotFather](https://t.me/BotFather) |
| `CRYPTOCOMPARE_API_KEY` | Нет | Ключ CryptoCompare (выше лимиты) |
| `COINGECKO_API_KEY` | Нет | Ключ CoinGecko Demo |
| `CACHE_TTL_HOURS` | Нет | По умолчанию `24` |

4. Убедитесь, что **Start Command** = `python run.py` (уже задано в `railway.toml`).
5. Дождитесь успешного деплоя — в логах должно появиться `Bot started`.

### Важно

- Файл `.env` на Railway **не нужен** — переменные читаются из окружения автоматически.
- Кэш (`.cache/`) хранится на диске контейнера и сбрасывается при redeploy — это нормально.
- Не включайте **Serverless / Scale to Zero** для этого сервиса, иначе polling может прерываться.
- Если Railway просит порт — оставьте сервис как **Worker** без публичного домена (бот не открывает HTTP).

## Лицензия

MIT
