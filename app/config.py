import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "stalzone.db"

DEFAULT_REGION = "RU"
VALID_REGIONS = ("RU", "EU", "NA", "SEA", "NEA")
AUCTION_FEE = 0.05  # 5% комиссия аукциона

# Официальные серверы Stalzone API (см. https://eapi.stalzone.com/overview.html)
API_BASE_URL = "https://eapi.stalzone.com"
DEMO_API_BASE_URL = "https://dapi.stalzone.com"

# OAuth 2.0 (EXBO)
OAUTH_AUTHORIZE_URL = "https://exbo.net/oauth/authorize"
OAUTH_TOKEN_URL = "https://exbo.net/oauth/token"
OAUTH_USERINFO_URL = "https://exbo.net/oauth/user"

# ---------------------------------------------------------------------------
# Публичные демо-учётки EXBO (опубликованы в официальной документации).
# Позволяют работать с Demo API без регистрации приложения.
# Источник: https://eapi.stalzone.com/overview.html (раздел Demo API)
# ---------------------------------------------------------------------------
DEMO_CLIENT_ID = "1"
DEMO_CLIENT_SECRET = "E98cm6J9NNjTQopph0c2eIXNKafg4R1Cjz0TZh2D"

# App Access Token (для аукциона, кланов, эмиссий и т.д.)
DEMO_APP_TOKEN = (
    "eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9."
    "eyJhdWQiOiIxIiwibmJmIjoxNjczNzk3ODM4LCJleHAiOjQ4MjczOTc4MzgsImlhdCI6MTY3Mzc5NzgzOCwianRpIjoiYXhwbzAzenJwZWxkMHY5dDgzdzc1N2x6ajl1MmdyeHVodXVlb2xsZ3M2dml1YjVva3NwZTJ3eGFrdjJ1eWZxaDU5ZDE2ZTNlN2FqdW16Z3gifQ."
    "ZNSsvwAX72xT5BzLqqYABuH2FGbOlfiXMK5aYO1H5llG51ZjcPvOYBDRR4HUoPZVLFY8jyFUsEXNM7SYz8qL9ePmLjJl6pib8FEtqVPmf9ldXvKkbaaaSp4KkJzsIEMY_Z5PejB2Vr-q-cL13KPgnLGUaSW-2X_sHPN7VZJNMjRgjw4mPiRZTe4CEpQq0BEcPrG6OLtU5qlZ6mLDJBjN2xtK0DI6xgmYriw_5qW1mj1nqF_ewtUiQ1KTVhDgXnaNUdkGsggAGqyicTei0td6DTKtnl3noD5VkipWn_CwSqb2Mhm16I9BPfX_d5ARzWrnrwPRUf6PA_7LipNU6KkkW0mhZfmwEPTm_sXPus0mHPENoVZArdFT3L5sOYBcpqwvVIEtxRUTdcsKp-y-gSzao5muoyPVoCc2LEeHEWx0cIi9spsZ46SPRQpN4baVFp7y5rp5pjRsBKHQYUJ0lTmh1_vyfzOzbtNN2v6W_5w9JTLrN1U6fhmifvKHppFSEqD6DameL1TC59kpIdufRkEU9HE4O-ErEf1GuJFRx-Dew6XDvb_ExhvEqcw31yNvKzpVqLYJfLazqn6tUbVuAiPwpy6rP9tYO2taT1vj5TGn_vxwDu9zoLWe796tFMPS-kmbCglxB5C9L4EbpfWNbWxYjUkTvjT2Ml9OnrB0UbYo1jI"
)

# User Access Token (для эндпоинтов, требующих разрешения пользователя,
# например списка персонажей). Для аукциона не требуется, но хранится
# для полноты OAuth-интеграции.
DEMO_USER_TOKEN = (
    "eyJ0eXAiOiJKV1QiLCJhbGciOiJSUzI1NiJ9."
    "eyJhdWQiOiIxIiwic3ViIjoiMSIsIm5iZiI6MTY3Mzc5NzgzOCwiZXhwIjo0ODI3Mzk3ODM4LCJpYXQiOjE2NzM3OTc4MzgsImp0aSI6IjJlamRwOG54a3A1djRnZWdhbWVyeWlkMW5ic24zZDhpZ2oyejgzem1vMDYzNjNoaXFkNWhwOTY1MHZwdWh4OXEybXBmd2hnbnUxNHR5cmp2In0."
    "Ocw4CzkkuenkAOjkAR1RuFgLqix7VJ-8vWVS3KAJ1T3SgIWJG145xqG2qms99knu5azn_oaoeyMOXhyG_fuMQFGOju317GiS6pAXAFGOKvxcUCfdpFcEHO6TWGM8191-tlfV-0rAqCi62gprKyr-SrUG3nUJhv6XKegja_vYVujRVx0ouAaDvDKawiOssG5If_hXGhdhnmb3_7onnIc4hFsm4i9QVkWXe8GO6OsS999ZIX0ClNhTk2kKKTl2dDVIiKha_HB1aghm_LOYoRgb3i3B_DH4UO312rHYR5I4qO43c8x-TW7NwovItDSzhiCmcxZuUUeAUF3yFr5ovaR4fMj1LEy3y3V2piQDKPwmBOpI9S6OzWUIBJYcRYlT2HIrWCRc0YvM7AOGoxcH2Gf4ncqcF_M8fw7IMKf3pdnuxf1EbdEpzOapBD1Pw065em-U8PN4LVzw9lhIHx_Yj69qaFEx7Bhw3BCwsrx-o9hgg7T1TOV6kF11YfR99lIuj9z96XBLg5ipt-M_j7nHRoHWhM0Rc6uLIKPg0In0xYkybSfWG6v3Hs6kwgB7wkqpXpoVQltJvlqjtlf9Pp4zmkqlWQHx9as4xsgoTAQyCgaC0kisICNC58_g3QrJAfoFXW68x-OHlRKCAPqoR9V-0cVs-B83szaFmsEGegAttFLlDhE"
)


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name, "").strip()
    return value if value else default


# Переопределение через окружение (удобно для Docker / CI):
#   STALZONE_API_TOKEN, STALZONE_CLIENT_ID, STALZONE_CLIENT_SECRET,
#   STALZONE_USER_TOKEN, STALZONE_USE_DEMO, STALZONE_REGION
ENV_API_TOKEN = _env("STALZONE_API_TOKEN")
ENV_CLIENT_ID = _env("STALZONE_CLIENT_ID")
ENV_CLIENT_SECRET = _env("STALZONE_CLIENT_SECRET")
ENV_USER_TOKEN = _env("STALZONE_USER_TOKEN")
ENV_USE_DEMO = _env("STALZONE_USE_DEMO", "true").lower() == "true"
ENV_REGION = _env("STALZONE_REGION", DEFAULT_REGION).upper()

# Популярные предметы RU-региона для стартового Watchlist
DEFAULT_WATCHLIST = [
    {"item_id": "96mj0", "name": "ПП-91 «Кедр»", "target_margin_pct": 12.0, "max_buy_limit": 2000000},
    {"item_id": "y1q9", "name": "«Гадюка»", "target_margin_pct": 12.0, "max_buy_limit": 3000000},
    {"item_id": "3g1o", "name": "Осколок (Артефакт)", "target_margin_pct": 15.0, "max_buy_limit": 1500000},
    {"item_id": "q1k2", "name": "Солнце (Артефакт)", "target_margin_pct": 15.0, "max_buy_limit": 5000000},
]
