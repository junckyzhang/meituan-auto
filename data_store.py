#!/usr/bin/env python3
"""
美团闪购数据 Excel 存储工具
append_row(sheet_name, row_dict) — 追加一行，以 ts 去重
backfill_from_logs()             — 从 JSONL 批量回填历史数据
"""

import json
from pathlib import Path
from typing import Optional

try:
    import openpyxl
    from openpyxl import Workbook, load_workbook
except ImportError:
    raise ImportError("请先安装 openpyxl：pip install openpyxl")

BASE_DIR   = Path(__file__).parent
EXCEL_FILE = BASE_DIR / "meituan_data.xlsx"

TRAFFIC_LOG  = BASE_DIR / "traffic_log.jsonl"
PROMO_LOG    = BASE_DIR / "promo_log.jsonl"
PRODUCTS_LOG = BASE_DIR / "products_log.jsonl"

# ── Sheet 列定义 ───────────────────────────────────────────────────────────────

TRAFFIC_COLS = [
    "ts", "date",
    "poi_view_uv", "poi_enter_uv", "poi_ord_uv",
    "poi_view_enter_rate", "poi_enter_ord_rate", "poi_view_ord_rate",
    "delta_poi_view_uv", "delta_poi_enter_uv", "delta_poi_ord_uv",
    "delta_poi_view_enter_rate", "delta_poi_enter_ord_rate", "delta_poi_view_ord_rate",
    "prev_ts",
]

PROMO_COLS = [
    "ts", "date",
    "ad_cost", "ad_show", "ad_click",
    "ad_click_rate", "ad_bid", "ad_orient_product", "ad_orient_other",
    "ad_cost_per_click", "ad_final_bid_range", "ad_order_roi",
    "delta_ad_cost", "delta_ad_show", "delta_ad_click", "delta_ad_order_roi",
    "prev_ts",
]

PRODUCT_COLS = [
    "ts", "date",
    "sku_id", "name",
    "month_sale", "stock",
]

SHEET_COLS = {
    "流量数据": TRAFFIC_COLS,
    "推广数据": PROMO_COLS,
    "商品数据": PRODUCT_COLS,
}


# ── 内部工具 ───────────────────────────────────────────────────────────────────

def _load_or_create() -> Workbook:
    if EXCEL_FILE.exists():
        return load_workbook(EXCEL_FILE)
    wb = Workbook()
    wb.remove(wb.active)
    for sheet_name, cols in SHEET_COLS.items():
        ws = wb.create_sheet(sheet_name)
        ws.append(cols)
    return wb


def _ensure_sheet(wb: Workbook, sheet_name: str) -> openpyxl.worksheet.worksheet.Worksheet:
    if sheet_name not in wb.sheetnames:
        ws = wb.create_sheet(sheet_name)
        ws.append(SHEET_COLS.get(sheet_name, []))
        return ws
    return wb[sheet_name]


def _ts_set(ws) -> set:
    """返回该 Sheet 中已存在的所有 ts 值（第1列，跳过表头）"""
    existing = set()
    for row in ws.iter_rows(min_row=2, max_col=1, values_only=True):
        if row[0] is not None:
            existing.add(str(row[0]))
    return existing


# ── 公开接口 ───────────────────────────────────────────────────────────────────

def append_row(sheet_name: str, row_dict: dict) -> bool:
    """
    追加一行到指定 Sheet。以 ts 去重，若已存在则跳过。
    返回 True 表示写入成功，False 表示跳过（已存在）。
    """
    cols = SHEET_COLS.get(sheet_name)
    if not cols:
        raise ValueError(f"未知 sheet_name: {sheet_name}")

    wb = _load_or_create()
    ws = _ensure_sheet(wb, sheet_name)

    ts_val = str(row_dict.get("ts", ""))
    if ts_val in _ts_set(ws):
        wb.close()
        return False

    row_values = [row_dict.get(c) for c in cols]
    ws.append(row_values)
    wb.save(EXCEL_FILE)
    wb.close()
    return True


def append_rows_dedup(sheet_name: str, rows: list, key_fields=("ts", "sku_id")) -> tuple:
    """
    批量追加多行，按 key_fields 复合键去重。
    返回 (added, skipped)。
    """
    cols = SHEET_COLS.get(sheet_name)
    if not cols:
        raise ValueError(f"未知 sheet_name: {sheet_name}")

    wb = _load_or_create()
    ws = _ensure_sheet(wb, sheet_name)

    key_idx = [cols.index(k) for k in key_fields]
    existing = set()
    for row in ws.iter_rows(min_row=2, values_only=True):
        if all(row[i] is not None for i in key_idx):
            existing.add(tuple(str(row[i]) for i in key_idx))

    added = skipped = 0
    for r in rows:
        key = tuple(str(r.get(k, "")) for k in key_fields)
        if key in existing:
            skipped += 1
            continue
        ws.append([r.get(c) for c in cols])
        existing.add(key)
        added += 1

    if added:
        wb.save(EXCEL_FILE)
    wb.close()
    return added, skipped


# ── 回填历史数据 ───────────────────────────────────────────────────────────────

def _is_valid_metrics(metrics: Optional[dict]) -> bool:
    """过滤 metrics 字段全为 None 的无效记录"""
    if not metrics:
        return False
    return any(v is not None for v in metrics.values())


def _backfill_traffic():
    if not TRAFFIC_LOG.exists():
        print("⚠️  traffic_log.jsonl 不存在，跳过流量回填")
        return 0, 0

    wb = _load_or_create()
    ws = _ensure_sheet(wb, "流量数据")
    existing = _ts_set(ws)
    added = skipped = 0

    records = []
    with TRAFFIC_LOG.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                if not _is_valid_metrics(rec.get("metrics")):
                    skipped += 1
                    continue
                if str(rec.get("ts", "")) in existing:
                    skipped += 1
                    continue
                records.append(rec)
            except Exception:
                skipped += 1

    for rec in records:
        m = rec.get("metrics", {})
        d = rec.get("delta", {})
        row = {
            "ts":   rec.get("ts"),
            "date": rec.get("date"),
            "poi_view_uv":          m.get("poi_view_uv"),
            "poi_enter_uv":         m.get("poi_enter_uv"),
            "poi_ord_uv":           m.get("poi_ord_uv"),
            "poi_view_enter_rate":  m.get("poi_view_enter_rate"),
            "poi_enter_ord_rate":   m.get("poi_enter_ord_rate"),
            "poi_view_ord_rate":    m.get("poi_view_ord_rate"),
            "delta_poi_view_uv":         d.get("poi_view_uv"),
            "delta_poi_enter_uv":        d.get("poi_enter_uv"),
            "delta_poi_ord_uv":          d.get("poi_ord_uv"),
            "delta_poi_view_enter_rate": d.get("poi_view_enter_rate"),
            "delta_poi_enter_ord_rate":  d.get("poi_enter_ord_rate"),
            "delta_poi_view_ord_rate":   d.get("poi_view_ord_rate"),
            "prev_ts": rec.get("prev_ts"),
        }
        ws.append([row.get(c) for c in TRAFFIC_COLS])
        existing.add(str(rec["ts"]))
        added += 1

    wb.save(EXCEL_FILE)
    wb.close()
    return added, skipped


def _backfill_promo():
    if not PROMO_LOG.exists():
        print("⚠️  promo_log.jsonl 不存在，跳过推广回填")
        return 0, 0

    wb = _load_or_create()
    ws = _ensure_sheet(wb, "推广数据")
    existing = _ts_set(ws)
    added = skipped = 0

    records = []
    with PROMO_LOG.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                if not _is_valid_metrics(rec.get("metrics")):
                    skipped += 1
                    continue
                if str(rec.get("ts", "")) in existing:
                    skipped += 1
                    continue
                records.append(rec)
            except Exception:
                skipped += 1

    for rec in records:
        m = rec.get("metrics", {})
        d = rec.get("delta", {})
        row = {
            "ts":   rec.get("ts"),
            "date": rec.get("date"),
            "ad_cost":            m.get("ad_cost"),
            "ad_show":            m.get("ad_show"),
            "ad_click":           m.get("ad_click"),
            "ad_click_rate":      m.get("ad_click_rate"),
            "ad_bid":             m.get("ad_bid"),
            "ad_orient_product":  m.get("ad_orient_product"),
            "ad_orient_other":    m.get("ad_orient_other"),
            "ad_cost_per_click":  m.get("ad_cost_per_click"),
            "ad_final_bid_range": m.get("ad_final_bid_range"),
            "ad_order_roi":       m.get("ad_order_roi"),
            "delta_ad_cost":      d.get("ad_cost"),
            "delta_ad_show":      d.get("ad_show"),
            "delta_ad_click":     d.get("ad_click"),
            "delta_ad_order_roi": d.get("ad_order_roi"),
            "prev_ts": rec.get("prev_ts"),
        }
        ws.append([row.get(c) for c in PROMO_COLS])
        existing.add(str(rec["ts"]))
        added += 1

    wb.save(EXCEL_FILE)
    wb.close()
    return added, skipped


def _backfill_products():
    if not PRODUCTS_LOG.exists():
        print("⚠️  products_log.jsonl 不存在，跳过商品回填")
        return 0, 0

    wb = _load_or_create()
    ws = _ensure_sheet(wb, "商品数据")

    key_idx = [PRODUCT_COLS.index("ts"), PRODUCT_COLS.index("sku_id")]
    existing = set()
    for row in ws.iter_rows(min_row=2, values_only=True):
        if all(row[i] is not None for i in key_idx):
            existing.add(tuple(str(row[i]) for i in key_idx))

    added = skipped = 0
    with PRODUCTS_LOG.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                skipped += 1
                continue
            ts = rec.get("ts")
            date_str = rec.get("date")
            products = rec.get("products") or []
            for p in products:
                sku_id = str(p.get("sku_id", ""))
                if not sku_id:
                    skipped += 1
                    continue
                key = (str(ts), sku_id)
                if key in existing:
                    skipped += 1
                    continue
                row_dict = {
                    "ts": ts,
                    "date": date_str,
                    "sku_id": sku_id,
                    "name": p.get("name"),
                    "month_sale": p.get("month_sale"),
                    "stock": p.get("stock"),
                }
                ws.append([row_dict.get(c) for c in PRODUCT_COLS])
                existing.add(key)
                added += 1

    if added:
        wb.save(EXCEL_FILE)
    wb.close()
    return added, skipped


def backfill_from_logs():
    print(f"📥 开始从 JSONL 回填历史数据 → {EXCEL_FILE}")
    t_added, t_skip = _backfill_traffic()
    print(f"  流量数据：写入 {t_added} 行，跳过 {t_skip} 行")
    p_added, p_skip = _backfill_promo()
    print(f"  推广数据：写入 {p_added} 行，跳过 {p_skip} 行")
    pr_added, pr_skip = _backfill_products()
    print(f"  商品数据：写入 {pr_added} 行，跳过 {pr_skip} 行")
    print(f"✅ 回填完成")


# ── 构建追加行的辅助函数（供 collect_all.py 调用） ────────────────────────────

def build_traffic_row(ts, date, metrics, delta, prev_ts) -> dict:
    m, d = metrics or {}, delta or {}
    return {
        "ts": ts, "date": date,
        "poi_view_uv":          m.get("poi_view_uv"),
        "poi_enter_uv":         m.get("poi_enter_uv"),
        "poi_ord_uv":           m.get("poi_ord_uv"),
        "poi_view_enter_rate":  m.get("poi_view_enter_rate"),
        "poi_enter_ord_rate":   m.get("poi_enter_ord_rate"),
        "poi_view_ord_rate":    m.get("poi_view_ord_rate"),
        "delta_poi_view_uv":         d.get("poi_view_uv"),
        "delta_poi_enter_uv":        d.get("poi_enter_uv"),
        "delta_poi_ord_uv":          d.get("poi_ord_uv"),
        "delta_poi_view_enter_rate": d.get("poi_view_enter_rate"),
        "delta_poi_enter_ord_rate":  d.get("poi_enter_ord_rate"),
        "delta_poi_view_ord_rate":   d.get("poi_view_ord_rate"),
        "prev_ts": prev_ts,
    }


def build_promo_row(ts, date, metrics, delta, prev_ts) -> dict:
    m, d = metrics or {}, delta or {}
    return {
        "ts": ts, "date": date,
        "ad_cost":            m.get("ad_cost"),
        "ad_show":            m.get("ad_show"),
        "ad_click":           m.get("ad_click"),
        "ad_click_rate":      m.get("ad_click_rate"),
        "ad_bid":             m.get("ad_bid"),
        "ad_orient_product":  m.get("ad_orient_product"),
        "ad_orient_other":    m.get("ad_orient_other"),
        "ad_cost_per_click":  m.get("ad_cost_per_click"),
        "ad_final_bid_range": m.get("ad_final_bid_range"),
        "ad_order_roi":       m.get("ad_order_roi"),
        "delta_ad_cost":      d.get("ad_cost"),
        "delta_ad_show":      d.get("ad_show"),
        "delta_ad_click":     d.get("ad_click"),
        "delta_ad_order_roi": d.get("ad_order_roi"),
        "prev_ts": prev_ts,
    }


def build_product_rows(ts, date, products) -> list:
    """每个 SKU 一行"""
    rows = []
    for p in products or []:
        rows.append({
            "ts":         ts,
            "date":       date,
            "sku_id":     str(p.get("sku_id", "")),
            "name":       p.get("name"),
            "month_sale": p.get("month_sale"),
            "stock":      p.get("stock"),
        })
    return rows


if __name__ == "__main__":
    backfill_from_logs()
