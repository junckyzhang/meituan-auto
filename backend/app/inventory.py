"""Preserved legacy inventory calculations, without browser or notification imports."""
from datetime import datetime
from typing import Optional


def summarize(products: list) -> dict:
    total = len(products)
    has_sale = sum(1 for p in products if isinstance(p.get("month_sale"), (int, float)) and p["month_sale"] > 0)
    sale_sum = sum(p.get("month_sale") or 0 for p in products if isinstance(p.get("month_sale"), (int, float)))
    stock_sum = sum(p.get("stock") or 0 for p in products if isinstance(p.get("stock"), (int, float)))
    out_of_stock = sum(1 for p in products if isinstance(p.get("stock"), (int, float)) and p["stock"] == 0)
    return {
        "total":        total,
        "has_sale":     has_sale,
        "sale_sum":     sale_sum,
        "stock_sum":    stock_sum,
        "out_of_stock": out_of_stock,
    }


def top_n_by_sale(products: list, n: int = 50) -> list:
    return sorted(
        [p for p in products if isinstance(p.get("month_sale"), (int, float))],
        key=lambda x: x["month_sale"], reverse=True,
    )[:n]


def restock_alerts(products: list, prev: Optional[dict], lead_days: int = 5, as_of=None) -> list:
    """
    补货预警：在有月销的商品中，估算日均销量与剩余天数，
    返回 days_left <= lead_days 的列表，按 days_left 升序。

    日均估算：
      raw_daily = max(0, 今日 sellCount - 上次 sellCount) / 间隔天数（如有上次记录）
      base_daily = month_sale / 30
      daily = max(raw_daily, base_daily)
    """
    today = as_of or datetime.now().date()
    prev_by_id = (prev or {}).get("by_id") or {}
    prev_date_str = (prev or {}).get("date")
    interval = 1
    if prev_date_str:
        try:
            prev_date = datetime.strptime(prev_date_str, "%Y-%m-%d").date()
            interval = max(1, (today - prev_date).days)
        except Exception:
            pass

    alerts = []
    for p in products:
        ms = p.get("month_sale")
        if not isinstance(ms, (int, float)) or ms <= 0:
            continue
        stock = p.get("stock")
        if not isinstance(stock, (int, float)):
            continue
        base_daily = ms / 30.0
        raw_daily = 0.0
        prev_p = prev_by_id.get(str(p.get("sku_id")))
        if prev_p:
            prev_ms = prev_p.get("month_sale")
            if isinstance(prev_ms, (int, float)):
                diff = ms - prev_ms
                if diff > 0:
                    raw_daily = diff / interval
        daily = max(base_daily, raw_daily)
        if daily <= 0:
            continue
        days_left = stock / daily
        if days_left <= lead_days:
            suggested = max(0, int(round(daily * (lead_days + 7) - stock)))  # 备 lead_days + 7天周转
            if suggested <= 0:
                continue
            alerts.append({
                **p,
                "daily":      round(daily, 2),
                "days_left":  round(days_left, 1),
                "suggested":  suggested,
            })
    alerts.sort(key=lambda x: x["days_left"])
    return alerts
