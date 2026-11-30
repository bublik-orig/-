import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.analytics import analyze_item_market
from app.api_client import StalcraftAPIClient
from app.config import (
    ENV_CLIENT_ID,
    ENV_CLIENT_SECRET,
    ENV_REGION,
    ENV_API_TOKEN,
    ENV_USER_TOKEN,
    ENV_USE_DEMO,
)
from app.database import (
    add_log,
    add_portfolio_entry,
    add_watchlist_item,
    delete_watchlist_item,
    get_logs,
    get_portfolio,
    get_settings,
    get_watchlist,
    init_db,
    save_active_lots,
    save_price_history,
    update_setting,
    update_watchlist_analysis,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_DIR.mkdir(exist_ok=True)


def build_client(settings: dict) -> StalcraftAPIClient:
    """Собирает API-клиент из настроек БД с fallback на env-переменные."""
    token = settings.get("api_token", "") or ENV_API_TOKEN
    client_id = settings.get("client_id", "") or ENV_CLIENT_ID
    client_secret = settings.get("client_secret", "") or ENV_CLIENT_SECRET
    user_token = settings.get("user_token", "") or ENV_USER_TOKEN
    use_demo_raw = settings.get("use_demo", "true" if ENV_USE_DEMO else "false")
    use_demo = str(use_demo_raw).lower() == "true"
    region = settings.get("region", "") or ENV_REGION or "RU"
    return StalcraftAPIClient(
        region=region,
        token=token,
        client_id=client_id,
        client_secret=client_secret,
        user_token=user_token,
        use_demo=use_demo,
        allow_mock=True,
    )


async def run_scan_cycle():
    settings = get_settings()
    client = build_client(settings)
    region = client.region
    watchlist = get_watchlist()
    dry_run = settings.get("dry_run", "true") == "true"
    total_budget = int(settings.get("total_budget", "10000000"))
    max_deal_pct = int(settings.get("max_deal_pct", "30"))
    max_deal_budget = int(total_budget * (max_deal_pct / 100.0))

    # Статус выбросов (важно для артефактов — цены скачут после выброса)
    try:
        emission = await client.get_emissions(region)
        if emission and not emission.get("error"):
            cur = emission.get("currentStart") or "—"
            prev_end = emission.get("previousEnd") or "—"
            add_log("INFO", f"Выброс ({region}): текущий старт {cur}, предыдущий закончился {prev_end}")
    except Exception:
        pass

    for item in watchlist:
        if not item.get("enabled"):
            continue
        item_id = item["item_id"]
        history = await client.get_auction_history(item_id, limit=50)
        lots = await client.get_auction_lots(item_id, limit=20)
        source = client.last_source
        if source == "mock" and client.last_error:
            add_log("ERROR", f"API недоступен для {item_id} ({client.last_error[:120]}), использован мок")
        result = analyze_item_market(
            history_prices=history,
            active_lots=lots,
            target_margin_pct=item["target_margin_pct"],
            max_buy_limit=min(item["max_buy_limit"], max_deal_budget),
        )
        update_watchlist_analysis(
            item_id=item_id,
            fair_price=result["fair_price"],
            min_lot_price=result["min_lot_price"],
            max_buy_price=result["max_buy_price"],
            sales_per_day=result["sales_per_day"],
            expected_profit=result["expected_profit"],
            roi_pct=result["roi_pct"],
            active_lots_count=result["active_lots_count"],
            status=result["status"],
        )
        # Кэшируем историю и срез лотов (только реальные данные API)
        if source == "api":
            save_price_history(item_id, region, history)
            save_active_lots(item_id, region, lots)

        if result["status"] == "PROFITABLE":
            mode_tag = "[DRY-RUN]" if dry_run else "[AUTO-BUY]"
            add_log(
                "SUCCESS",
                f"{mode_tag} Выгодный лот: {item['name']} ({item_id}) за {result['min_lot_price']:,} ₽ | "
                f"Рынок: {result['fair_price']:,} ₽ | Профит: +{result['expected_profit']:,} ₽ ({result['roi_pct']}%)",
            )
            add_portfolio_entry(
                item_id=item_id,
                item_name=item["name"],
                buy_price=result["min_lot_price"],
                target_sell_price=int(result["fair_price"] * 0.99),
            )

    await client.close()


async def scanner_loop():
    while True:
        settings = get_settings()
        if settings.get("bot_running") == "true":
            try:
                await run_scan_cycle()
            except Exception as exc:
                add_log("ERROR", f"Ошибка цикла сканирования: {exc}")
        interval = max(5, int(settings.get("scan_interval_sec", "30")))
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    add_log("INFO", "Система инициализирована (регион RU). Готова к работе.")
    task = asyncio.create_task(scanner_loop())
    yield
    task.cancel()


app = FastAPI(title="STALZONE Auction Bot", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class WatchlistCreate(BaseModel):
    item_id: str
    name: str
    target_margin_pct: float = 12.0
    max_buy_limit: int = 5000000


class SettingsUpdate(BaseModel):
    region: Optional[str] = None
    api_token: Optional[str] = None
    client_id: Optional[str] = None
    client_secret: Optional[str] = None
    user_token: Optional[str] = None
    use_demo: Optional[bool] = None
    total_budget: Optional[int] = None
    max_deal_pct: Optional[int] = None
    dry_run: Optional[bool] = None
    scan_interval_sec: Optional[int] = None


@app.get("/")
async def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/state")
async def get_state():
    settings = get_settings()
    # Не светим секреты полностью в UI — показываем только факт наличия
    safe_settings = dict(settings)
    for key in ("api_token", "client_secret", "user_token"):
        if safe_settings.get(key):
            safe_settings[key] = safe_settings[key][:8] + "…"
    return {
        "settings": safe_settings,
        "watchlist": get_watchlist(),
        "portfolio": get_portfolio(),
        "logs": get_logs(50),
    }


@app.post("/api/bot/toggle")
async def toggle_bot():
    settings = get_settings()
    new_state = "false" if settings.get("bot_running") == "true" else "true"
    update_setting("bot_running", new_state)
    add_log("INFO", "Бот ЗАПУЩЕН" if new_state == "true" else "Бот ОСТАНОВЛЕН")
    return {"bot_running": new_state == "true"}


@app.post("/api/scan-now")
async def scan_now():
    add_log("INFO", "Запущено ручное сканирование рынка...")
    await run_scan_cycle()
    return {"ok": True}


@app.get("/api/emission")
async def get_emission():
    settings = get_settings()
    client = build_client(settings)
    try:
        data = await client.get_emissions()
        return {"ok": client.last_source == "api", "source": client.last_source, "data": data, "error": client.last_error}
    finally:
        await client.close()


@app.get("/api/test-connection")
async def test_connection():
    settings = get_settings()
    client = build_client(settings)
    try:
        result = await client.test_connection()
        add_log(
            "INFO" if result.get("ok") else "ERROR",
            f"Проверка API: {'OK' if result.get('ok') else 'FAIL'} "
            f"({result.get('base_url')}, {result.get('region')}, источник: {result.get('source')})",
        )
        return result
    finally:
        await client.close()


@app.post("/api/watchlist")
async def create_watchlist_item(payload: WatchlistCreate):
    add_watchlist_item(payload.item_id, payload.name, payload.target_margin_pct, payload.max_buy_limit)
    add_log("INFO", f"Добавлен предмет в Watchlist: {payload.name} ({payload.item_id})")
    return {"ok": True}


@app.delete("/api/watchlist/{item_id}")
async def remove_watchlist_item(item_id: str):
    delete_watchlist_item(item_id)
    add_log("INFO", f"Удалён предмет из Watchlist: {item_id}")
    return {"ok": True}


@app.post("/api/settings")
async def save_settings(payload: SettingsUpdate):
    data = payload.model_dump(exclude_none=True)
    # Если фронтенд вернул маску вида "xxxxxxxx…" — не затираем реальный секрет
    for secret_key in ("api_token", "client_secret", "user_token"):
        v = data.get(secret_key)
        if isinstance(v, str) and "…" in v:
            data.pop(secret_key)
    for k, v in data.items():
        val = str(v).lower() if isinstance(v, bool) else str(v)
        # Регион всегда uppercase (RU/EU/NA/SEA/NEA)
        if k == "region":
            val = val.strip().upper()
        update_setting(k, val)
    add_log("INFO", "Настройки сохранены.")
    return {"ok": True}
