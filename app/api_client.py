import random
from typing import Any, Dict, List

import httpx

from app.config import API_BASE_URL, DEMO_API_BASE_URL


class StalcraftAPIClient:
    def __init__(self, region: str = "ru", token: str = "", use_demo: bool = True):
        self.region = region.lower()
        self.token = token.strip()
        self.use_demo = use_demo or not self.token
        self.base_url = DEMO_API_BASE_URL if self.use_demo else API_BASE_URL

    def _headers(self) -> Dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.token and not self.use_demo:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    async def get_auction_lots(self, item_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        url = f"{self.base_url}/{self.region}/auction/{item_id}/lots"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url, headers=self._headers(), params={"limit": limit, "sort": "buyout_price", "order": "asc"})
                if resp.status_code == 200:
                    data = resp.json()
                    return data.get("lots", [])
        except Exception:
            pass
        return self._mock_lots(item_id)

    async def get_auction_history(self, item_id: str, limit: int = 50) -> List[int]:
        url = f"{self.base_url}/{self.region}/auction/{item_id}/history"
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.get(url, headers=self._headers(), params={"limit": limit})
                if resp.status_code == 200:
                    data = resp.json()
                    prices = []
                    for entry in data.get("prices", []):
                        p = entry.get("price", 0)
                        amt = entry.get("amount", 1)
                        if p > 0 and amt > 0:
                            prices.append(int(p / amt))
                    if prices:
                        return prices
        except Exception:
            pass
        return self._mock_history(item_id)

    def _mock_history(self, item_id: str) -> List[int]:
        """Локальная симуляция истории цен для тестирования без интернета/токена."""
        seed = sum(ord(c) for c in item_id)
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
