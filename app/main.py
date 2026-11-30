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
    add_flip_action,
    add_log,
    add_portfolio_entry,
    add_watchlist_item,
    delete_watchlist_item,
    get_flip_action,
    get_flip_actions,
    get_logs,
    get_portfolio,
    get_portfolio_totals,
    get_settings,
    get_watchlist,
    init_db,
    resolve_flip_action,
    save_active_lots,
    save_price_history,
    update_portfolio_status,
    update_setting,
    update_watchlist_analysis,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_DIR.mkdir(exist_ok=True)


def pick_cheapest_unit_lot(lots):
    """Возвращает (lot, unit_price) с минимальной ценой за единицу."""
    best = None
    for lot in lots or []:
        amount = int(lot.get("amount") or 1)
        buyout = lot.get("buyoutPrice") or lot.get("startPrice") or 0
        if amount > 0 and buyout and buyout > 0:
            unit = int(buyout / amount)
            if best is None or unit < best[1]:
                best = (lot, unit)
    return best


def make_buy_action_key(item_id: str, lot, unit_price: int) -> str:
    amount = int(lot.get("amount") or 1)
    buyout = int(lot.get("buyoutPrice") or lot.get("startPrice") or 0)
    start_time = lot.get("startTime") or ""
    end_time = lot.get("endTime") or ""
    return f"BUY:{item_id}:{amount}:{buyout}:{unit_price}:{start_time}:{end_time}"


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
            # Ничего не покупаем сами: готовим предложение для ручного решения.
            chosen = pick_cheapest_unit_lot(lots)
            lot = chosen[0] if chosen else {}
            amount = int(lot.get("amount") or 1)
            buyout = int(lot.get("buyoutPrice") or lot.get("startPrice") or result["min_lot_price"])
            unit_price = int(buyout / amount) if amount else result["min_lot_price"]
            undercut = float(settings.get("list_undercut_pct", "1.0") or 1.0) / 100.0
            target_sell = max(1, int(result["fair_price"] * (1.0 - undercut)))
            action_key = make_buy_action_key(item_id, lot, unit_price)
            action = add_flip_action(
                action_type="BUY",
                action_key=action_key,
                item_id=item_id,
                item_name=item["name"],
                amount=amount,
                buy_price=unit_price,
                target_sell_price=target_sell,
                fair_price=result["fair_price"],
                expected_profit=result["expected_profit"] * amount,
                roi_pct=result["roi_pct"],
                reason=f"Минимальный лот {buyout:,} ₽ за {amount} шт. Ниже порога покупки {result['max_buy_price']:,} ₽",
                source="scan",
            )
            if action.get("created"):
                add_log(
                    "SUCCESS",
                    f"[MANUAL] Предложение к ручной покупке: {item['name']} ({item_id}) за {unit_price:,} ₽/шт | "
                    f"Профит: +{result['expected_profit'] * amount:,} ₽ ({result['roi_pct']}%). Подтверди во вкладке «Ручной флиппер».",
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


class ActionConfirm(BaseModel):
    actual_price: Optional[int] = None


class PortfolioPriceUpdate(BaseModel):
    price: int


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
    list_undercut_pct: Optional[float] = None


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
        "actions": get_flip_actions("PENDING", 100),
        "portfolio_totals": get_portfolio_totals(),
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


@app.get("/api/actions")
async def list_actions(status: str = "PENDING"):
    return {"actions": get_flip_actions(status, 200)}


@app.post("/api/actions/{action_id}/confirm")
async def confirm_action(action_id: int, payload: ActionConfirm):
    action = get_flip_action(action_id)
    if not action:
        return {"ok": False, "error": "Действие не найдено"}
    if action["status"] != "PENDING":
        return {"ok": False, "error": f"Действие уже обработано ({action['status']})"}

    settings = get_settings()
    region = settings.get("region", "RU").upper()
    undercut = float(settings.get("list_undercut_pct", "1.0") or 1.0) / 100.0

    if action["action_type"] == "BUY":
        buy_price = int(payload.actual_price or action["buy_price"])
        amount = int(action["amount"] or 1)
        total_cost = buy_price * amount
        total_budget = int(settings.get("total_budget", "10000000"))
        committed = get_portfolio_totals().get("committed", 0)
        remaining = max(0, total_budget - int(committed))
        if total_cost > remaining:
            return {"ok": False, "error": f"Недостаточно свободного бюджета: нужно {total_cost:,} ₽, доступно {remaining:,} ₽"}
        target_sell = action["target_sell_price"] or max(1, int(action["fair_price"] * (1.0 - undercut)))
        portfolio_id = add_portfolio_entry(action["item_id"], action["item_name"], buy_price, target_sell, amount)
        resolve_flip_action(action_id, "CONFIRMED", portfolio_id)
        add_log("SUCCESS", f"[MANUAL BUY] Подтверждена покупка: {action['item_name']} x{amount} за {buy_price:,} ₽/шт")
        # Сразу готовим рекомендацию по выставлению после подтверждения покупки
        list_key = f"LIST:PORTFOLIO:{portfolio_id}"
        add_flip_action(
            action_type="LIST",
            action_key=list_key,
            item_id=action["item_id"],
            item_name=action["item_name"],
            amount=amount,
            buy_price=buy_price,
            target_sell_price=target_sell,
            fair_price=action["fair_price"],
            expected_profit=int(target_sell * amount * 0.95) - buy_price * amount,
            roi_pct=round(((int(target_sell * amount * 0.95) - buy_price * amount) / max(1, buy_price * amount)) * 100.0, 1),
            reason=f"После покупки выставить по {target_sell:,} ₽/шт (undercut {undercut * 100:.1f}% от честной цены)",
            source="portfolio",
            portfolio_id=portfolio_id,
        )
        return {"ok": True, "portfolio_id": portfolio_id}

    if action["action_type"] == "LIST":
        portfolio_id = action.get("portfolio_id")
        if not portfolio_id:
            return {"ok": False, "error": "Не привязано к позиции портфеля"}
        listed_price = int(payload.actual_price or action["target_sell_price"])
        update_portfolio_status(int(portfolio_id), "LISTED", listed_price=listed_price)
        resolve_flip_action(action_id, "CONFIRMED", int(portfolio_id))
        add_log("INFO", f"[MANUAL LIST] Подтверждено выставление: {action['item_name']} за {listed_price:,} ₽/шт")
        return {"ok": True, "portfolio_id": int(portfolio_id)}

    return {"ok": False, "error": "Неизвестный тип действия"}


@app.post("/api/actions/{action_id}/skip")
async def skip_action(action_id: int):
    action = get_flip_action(action_id)
    if not action:
        return {"ok": False, "error": "Действие не найдено"}
    resolve_flip_action(action_id, "SKIPPED")
    add_log("INFO", f"Пропущено действие: {action['action_type']} {action['item_name']} ({action['item_id']})")
    return {"ok": True}


@app.post("/api/portfolio/{portfolio_id}/mark-listed")
async def mark_portfolio_listed(portfolio_id: int, payload: PortfolioPriceUpdate):
    updated = update_portfolio_status(portfolio_id, "LISTED", listed_price=payload.price)
    if not updated:
        return {"ok": False, "error": "Позиция не найдена"}
    add_log("INFO", f"Позиция #{portfolio_id} отмечена как выставленная за {payload.price:,} ₽")
    return {"ok": True, "portfolio": updated}


@app.post("/api/portfolio/{portfolio_id}/mark-sold")
async def mark_portfolio_sold(portfolio_id: int, payload: PortfolioPriceUpdate):
    updated = update_portfolio_status(portfolio_id, "SOLD", sold_price=payload.price)
    if not updated:
        return {"ok": False, "error": "Позиция не найдена"}
    add_log("SUCCESS", f"Позиция #{portfolio_id} продана за {payload.price:,} ₽ | Профит: {updated.get('profit', 0):,} ₽")
    return {"ok": True, "portfolio": updated}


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
