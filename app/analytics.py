import statistics
from typing import Any, Dict, List

from app.config import AUCTION_FEE


def filter_outliers_mad(prices: List[int], threshold: float = 2.5) -> List[int]:
    """
    Отсекает выбросы (опечатки, переливы валюты) методом MAD (Median Absolute Deviation).
    """
    if len(prices) < 5:
        return prices

    med = statistics.median(prices)
    deviations = [abs(p - med) for p in prices]
    mad = statistics.median(deviations)

    if mad == 0:
        return prices

    cleaned = []
    for p in prices:
        z_score = abs(0.6745 * (p - med)) / mad
        if z_score <= threshold:
            cleaned.append(p)

    return cleaned if cleaned else prices


def analyze_item_market(
    history_prices: List[int],
    active_lots: List[Dict[str, Any]],
    target_margin_pct: float,
    max_buy_limit: int,
) -> Dict[str, Any]:
    """
    Рассчитывает честную цену, ликвидность, максимальную цену покупки и статус лота.
    """
    cleaned_history = filter_outliers_mad(history_prices)
    fair_price = int(statistics.median(cleaned_history)) if cleaned_history else 0

    # Оценка ликвидности (условно: количество сделок в выборке / 7 дней, либо минимум 1)
    sales_per_day = round(len(cleaned_history) / 7.0, 1) if cleaned_history else 0.0

    # Минимальный активный лот (цена за 1 шт.)
    unit_prices = []
    for lot in active_lots:
        buyout = lot.get("buyoutPrice") or lot.get("startPrice") or 0
        amount = lot.get("amount") or 1
        if buyout > 0 and amount > 0:
            unit_prices.append(int(buyout / amount))

    min_lot_price = min(unit_prices) if unit_prices else 0

    # Максимальная цена покупки с учётом комиссии 5% и целевой маржи
    if fair_price > 0:
        net_sell = fair_price * (1.0 - AUCTION_FEE)
        max_buy_price = int(net_sell / (1.0 + target_margin_pct / 100.0))
        max_buy_price = min(max_buy_price, max_buy_limit)
    else:
        max_buy_price = 0

    # Определение статуса
    status = "UNKNOWN"
    expected_profit = 0
    roi_pct = 0.0

    if fair_price > 0 and min_lot_price > 0:
        expected_profit = int(fair_price * (1.0 - AUCTION_FEE) - min_lot_price)
        roi_pct = round((expected_profit / min_lot_price) * 100.0, 1)

        if min_lot_price <= max_buy_price:
            status = "PROFITABLE"
        elif expected_profit > 0:
            status = "BORDERLINE"
        else:
            status = "OVERPRICED"
    elif fair_price > 0 and min_lot_price == 0:
        status = "NO_LOTS"

    return {
        "fair_price": fair_price,
        "min_lot_price": min_lot_price,
        "max_buy_price": max_buy_price,
        "sales_per_day": sales_per_day,
        "expected_profit": expected_profit,
        "roi_pct": roi_pct,
        "active_lots_count": len(active_lots),
        "status": status,
    }
