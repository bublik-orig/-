import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "stalzone.db"

DEFAULT_REGION = "ru"
AUCTION_FEE = 0.05  # 5% комиссия аукциона
API_BASE_URL = "https://eapi.stalcraft.net"
DEMO_API_BASE_URL = "https://dapi.stalcraft.net"

# Популярные предметы RU-региона для стартового Watchlist
DEFAULT_WATCHLIST = [
    {"item_id": "96mj0", "name": "ПП-91 «Кедр»", "target_margin_pct": 12.0, "max_buy_limit": 2000000},
    {"item_id": "y1q9", "name": "«Гадюка»", "target_margin_pct": 12.0, "max_buy_limit": 3000000},
    {"item_id": "3g1o", "name": "Осколок (Артефакт)", "target_margin_pct": 15.0, "max_buy_limit": 1500000},
    {"item_id": "q1k2", "name": "Солнце (Артефакт)", "target_margin_pct": 15.0, "max_buy_limit": 5000000},
]
