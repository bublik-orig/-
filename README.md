# STALZONE Auction Bot — RU (Слой А)

Аналитика рынка аукциона STALZONE (STALCRAFT) и сигналы на покупку.
Веб-интерфейс на FastAPI, база — SQLite. Слой Б (исполнение в клиенте) — следующим этапом.

## Быстрый старт

```bash
pip install -r requirements.txt
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Открыть: http://localhost:8000

## Stalzone API

По умолчанию используется **демо-режим** (`https://dapi.stalzone.com`) с публичными
демо-токенами EXBO из официальной документации — регистрация не требуется.

Документация API: https://eapi.stalzone.com/overview.html

| Режим | Base URL | Авторизация |
|-------|----------|-------------|
| Демо (по умолчанию) | `https://dapi.stalzone.com` | публичный App Token + `Client-Id: 1` / `Client-Secret` |
| Production | `https://eapi.stalzone.com` | свой App/User Token **или** `Client-Id` + `Client-Secret` |

Все эндпоинты вызываются с регионом в пути в верхнем регистре: `/{REGION}/auction/{item_id}/lots`,
`/{REGION}/auction/{item_id}/history`, `/{REGION}/emission`, `regions`. Регионы: `RU`, `EU`, `NA`, `SEA`, `NEA`.

### Как получить Production-доступ

1. Зарегистрируйте приложение: https://eapi.stalzone.com/registration.html
2. После одобрения получите токены через `https://exbo.net/oauth`:
   - **App Token** (`grant_type=client_credentials`) — для аукциона, кланов, эмиссии;
   - **User Token** (`grant_type=authorization_code`) — для эндпоинтов с разрешением пользователя.
3. Вставьте токен (или `Client-Id` + `Client-Secret`) в «Настройки» и выключите режим «Демо API».

Переопределить креды можно и через переменные окружения (имеют приоритет над пустыми значениями в БД):
`STALZONE_API_TOKEN`, `STALZONE_USER_TOKEN`, `STALZONE_CLIENT_ID`, `STALZONE_CLIENT_SECRET`, `STALZONE_REGION`, `STALZONE_USE_DEMO`.

### Если сеть недоступна

Клиент автоматически переключается на локальную симуляцию (fallback) и помечает источник как `mock`;
в логах появляется запись об ошибке API. Данные с моков **не** пишутся в кэш `price_history` / `active_lots`.

## Эндпоинты веб-приложения

- `GET /api/state` — настройки (секреты замаскированы), watchlist, портфель, логи
- `POST /api/bot/toggle`, `POST /api/scan-now`
- `GET /api/test-connection` — проверка доступности API (regions + emission)
- `GET /api/emission` — статус выбросов региона
- `POST /api/watchlist`, `DELETE /api/watchlist/{item_id}`
- `POST /api/settings`

См. также [SPEC.md](SPEC.md).
