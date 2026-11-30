"""Клиент Stalzone API (EXBO) с демо-режимом, rate-limit и ретраями.

Поддерживаемые режимы аутентификации (по приоритету):
1. ``token`` — Bearer-токен приложения (App Access Token) или пользователя.
2. ``client_id`` + ``client_secret`` — заголовки Client-Id / Client-Secret
   (метод «аутентификация на основе секрета», без обмена на токен).
3. Демо-режим — публичные демо-учётки из официальной документации
   (https://eapi.stalzone.com/overview.html): Bearer App Token +
   fallback на Client-Id/Client-Secret демо-приложения.

Эндпоинты:
- ``GET /{region}/auction/{item_id}/lots``    — активные лоты
- ``GET /{region}/auction/{item_id}/history`` — история завершённых продаж
- ``GET /{region}/emission``                  — статус выбросов
- ``GET /regions``                            — список регионов

Регион в пути — UPPERCASE (RU/EU/NA/SEA/NEA), как в документации.

При недоступности сети (или явном ``allow_mock=True``) методы возвращают
локальную симуляцию и помечают ``last_source = "mock"``, чтобы вызывающий
код мог залогировать факт работы на моках.
"""

import asyncio
import random
import time
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import httpx

from app.config import (
    API_BASE_URL,
    DEMO_API_BASE_URL,
    DEMO_APP_TOKEN,
    DEMO_CLIENT_ID,
    DEMO_CLIENT_SECRET,
    DEMO_USER_TOKEN,
    VALID_REGIONS,
)

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
USER_AGENT = "stalzone-auction-bot/1.0"


class StalcraftAPIClient:
    def __init__(
        self,
        region: str = "RU",
        token: str = "",
        client_id: str = "",
        client_secret: str = "",
        user_token: str = "",
        use_demo: bool = True,
        allow_mock: bool = True,
        timeout: float = 10.0,
        retries: int = 3,
    ):
        self.region = self._normalize_region(region)
        self.token = (token or "").strip()
        self.client_id = (client_id or "").strip()
        self.client_secret = (client_secret or "").strip()
        self.user_token = (user_token or "").strip()
        self.use_demo = bool(use_demo)
        self.allow_mock = bool(allow_mock)
        self.timeout = timeout
        self.retries = max(0, retries)

        # Выбор базового URL и заголовков авторизации
        if self.use_demo:
            self.base_url = DEMO_API_BASE_URL
            self.auth_mode = "demo"
        else:
            self.base_url = API_BASE_URL
            self.auth_mode = "production"

        self._headers = self._build_headers()

        # Диагностика последнего запроса
        self.last_source: str = "unknown"  # "api" | "mock"
        self.last_error: Optional[str] = None
        self.last_status: Optional[int] = None
        self.rate_limit: Dict[str, Any] = {}

        self._http: Optional[httpx.AsyncClient] = None
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------
    # Конфигурация
    # ------------------------------------------------------------------
    @staticmethod
    def _normalize_region(region: str) -> str:
        r = (region or "RU").strip().upper()
        return r if r in VALID_REGIONS else "RU"

    def _build_headers(self) -> Dict[str, str]:
        headers: Dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        if self.use_demo:
            # Демо API принимает Bearer App Token; если пользователь
            # передал свой токен — используем его, иначе публичный демо.
            token = self.token or DEMO_APP_TOKEN
            headers["Authorization"] = f"Bearer {token}"
            # Fallback на Client-Id/Secret демо-приложения (документация
            # EXBO рекомендует именно этот способ для демо).
            headers["Client-Id"] = self.client_id or DEMO_CLIENT_ID
            headers["Client-Secret"] = self.client_secret or DEMO_CLIENT_SECRET
            return headers

        # Production: токен имеет приоритет над Client-Id/Secret
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        elif self.client_id and self.client_secret:
            headers["Client-Id"] = self.client_id
            headers["Client-Secret"] = self.client_secret
        elif self.user_token:
            headers["Authorization"] = f"Bearer {self.user_token}"
        return headers

    def _get_http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(
                base_url=self.base_url.rstrip("/") + "/",
                headers=self._headers,
                timeout=self.timeout,
                follow_redirects=True,
            )
        return self._http

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    # ------------------------------------------------------------------
    # Rate limit + HTTP с ретраями
    # ------------------------------------------------------------------
    def _update_rate_limit(self, headers: httpx.Headers) -> None:
        try:
            self.rate_limit = {
                "limit": headers.get("x-ratelimit-limit"),
                "remaining": headers.get("x-ratelimit-remaining"),
                "used": headers.get("x-ratelimit-used"),
                "reset": headers.get("x-ratelimit-reset"),
            }
        except Exception:
            pass

    async def _maybe_throttle(self) -> None:
        """Пауза перед исчерпанием лимита (Remaining <= 5)."""
        try:
            remaining = self.rate_limit.get("remaining")
            if remaining is None:
                return
            if int(remaining) <= 5:
                reset = self.rate_limit.get("reset")
                wait = 2.0
                if reset:
                    try:
                        ts = int(str(reset))
                        # reset может быть в секундах или миллисекундах
                        if ts > 10**12:
                            ts = ts // 1000
                        wait = max(1.0, min(30.0, ts - time.time()))
                    except (ValueError, TypeError):
                        wait = 2.0
                await asyncio.sleep(wait)
        except Exception:
            pass

    @staticmethod
    def _retry_after(response: httpx.Response) -> Optional[float]:
        try:
            return max(0.0, float(response.headers.get("Retry-After", "")))
        except (ValueError, TypeError):
            return None

    async def _request(self, method: str, path: str, params: Optional[Dict[str, Any]] = None) -> Any:
        """GET-запрос с ретраями на 429/5xx и обработкой rate-limit."""
        async with self._lock:
            await self._maybe_throttle()
            client = self._get_http()
            query = {k: str(v) for k, v in (params or {}).items() if v is not None}
            last_exc: Optional[Exception] = None
            for attempt in range(self.retries + 1):
                try:
                    resp = await client.request(method, path.lstrip("/"), params=query or None)
                except httpx.HTTPError as exc:
                    last_exc = exc
                    if attempt < self.retries:
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                    raise
                self._update_rate_limit(resp.headers)
                self.last_status = resp.status_code
                if resp.status_code in RETRY_STATUSES and attempt < self.retries:
                    wait = self._retry_after(resp) or (0.5 * (2**attempt))
                    await asyncio.sleep(min(wait, 30.0))
                    continue
                if resp.status_code == 200:
                    self.last_source = "api"
                    self.last_error = None
                    return resp.json() if resp.content else None
                # Неуспешный статус — пробрасываем как ошибку для fallback
                body = ""
                try:
                    body = resp.text[:300]
                except Exception:
                    pass
                raise RuntimeError(f"API {method} {path} -> HTTP {resp.status_code}: {body}")
            if last_exc is not None:
                raise last_exc
            raise RuntimeError(f"API {method} {path} failed after retries")

    # ------------------------------------------------------------------
    # Публичные методы (совместимы со старым интерфейсом main.py)
    # ------------------------------------------------------------------
    async def get_auction_lots(
        self,
        item_id: str,
        limit: int = 20,
        offset: int = 0,
        sort: str = "buyout_price",
        order: str = "asc",
    ) -> List[Dict[str, Any]]:
        path = f"{self.region}/auction/{quote(str(item_id), safe='')}/lots"
        try:
            data = await self._request(
                "GET",
                path,
                params={"limit": limit, "offset": offset, "sort": sort, "order": order},
            )
            lots = (data or {}).get("lots") or []
            self.last_source = "api"
            return lots
        except Exception as exc:
            self.last_error = str(exc)
            if not self.allow_mock:
                raise
            self.last_source = "mock"
            return self._mock_lots(item_id)

    async def get_auction_history(
        self,
        item_id: str,
        limit: int = 50,
        offset: int = 0,
    ) -> List[int]:
        """Возвращает список цен за 1 шт. (price / amount)."""
        path = f"{self.region}/auction/{quote(str(item_id), safe='')}/history"
        try:
            data = await self._request(
                "GET",
                path,
                params={"limit": limit, "offset": offset},
            )
            prices: List[int] = []
            for entry in (data or {}).get("prices") or []:
                p = entry.get("price", 0) or 0
                amt = entry.get("amount", 1) or 1
                if p > 0 and amt > 0:
                    prices.append(int(p / amt))
            if prices:
                self.last_source = "api"
                return prices
            # Пустая история — не ошибка транспорта, но для аналитики
            # лучше вернуть мок, чем нулевую честную цену.
            self.last_error = "empty history from API"
            if not self.allow_mock:
                return []
            self.last_source = "mock"
            return self._mock_history(item_id)
        except Exception as exc:
            self.last_error = str(exc)
            if not self.allow_mock:
                raise
            self.last_source = "mock"
            return self._mock_history(item_id)

    async def get_emissions(self, region: Optional[str] = None) -> Dict[str, Any]:
        """Статус выбросов: {currentStart, previousStart, previousEnd}."""
        r = self._normalize_region(region or self.region)
        try:
            data = await self._request("GET", f"{r}/emission")
            return data or {}
        except Exception as exc:
            self.last_error = str(exc)
            return {"error": str(exc)}

    async def get_regions(self) -> List[Dict[str, Any]]:
        try:
            data = await self._request("GET", "regions")
            return data or []
        except Exception as exc:
            self.last_error = str(exc)
            return []

    async def test_connection(self) -> Dict[str, Any]:
        """Проверка доступности API (для кнопки «Проверить соединение»)."""
        try:
            regions = await self.get_regions()
            emission = await self.get_emissions()
            return {
                "ok": self.last_source == "api",
                "source": self.last_source,
                "base_url": self.base_url,
                "region": self.region,
                "auth_mode": self.auth_mode,
                "regions_count": len(regions),
                "emission": emission,
                "rate_limit": self.rate_limit,
                "error": self.last_error,
            }
        except Exception as exc:
            return {
                "ok": False,
                "source": self.last_source,
                "base_url": self.base_url,
                "region": self.region,
                "auth_mode": self.auth_mode,
                "error": str(exc),
            }

    # ------------------------------------------------------------------
    # Локальная симуляция (только для офлайн-разработки)
    # ------------------------------------------------------------------
    def _mock_history(self, item_id: str) -> List[int]:
        """Локальная симуляция истории цен для тестирования без интернета/токена."""
        seed = sum(ord(c) for c in str(item_id))
        rng = random.Random(seed)
        base = rng.randint(400_000, 2_500_000)
        return [int(base * rng.uniform(0.92, 1.08)) for _ in range(25)]

    def _mock_lots(self, item_id: str) -> List[Dict[str, Any]]:
        """Локальная симуляция активных лотов (иногда подбрасывает выгодный лот)."""
        history = self._mock_history(item_id)
        avg = sum(history) // len(history)
        # 30% шанс на выгодный лот ниже рынка
        factor = random.uniform(0.75, 0.86) if random.random() < 0.35 else random.uniform(0.95, 1.15)
        min_price = int(avg * factor)
        return [
            {"amount": 1, "buyoutPrice": min_price, "startPrice": int(min_price * 0.9)},
            {"amount": 1, "buyoutPrice": int(avg * 1.05), "startPrice": int(avg * 0.95)},
        ]
