#!/usr/bin/env python3
"""
美团闪购「商品列表」每日采集
每日 23:30 运行一次，采集所有商品的 月销 + 库存，
写入 products_log.jsonl + Excel「商品数据」sheet，
并通过飞书推送汇总 + 月销 Top10 + 低库存预警。

数据来源接口（探查确认）：
  https://shangoue.meituan.com/reuse/sc/product/retail/r/searchListPageNew
返回：
  data.productList[]
    .id          → SPU id
    .name        → 商品名
    .sellCount   → 月销（商家后台显示的销量列）
    .wmProductSkus[].stock → 各 SKU 库存（SPU 库存 = 求和）
  data.totalCount, data.pageNum, data.pageSize → 分页

采集策略：
- 打开页面让前端发起首次请求，拦截到一次响应即拿到 totalCount 与 pageSize
- 在浏览器内通过 fetch 复用同源 cookie 翻完后续页（POST 同样的 body，pageNum 自增）
- 每个 SPU 一行
"""

import asyncio
import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Optional

from playwright.async_api import async_playwright

import data_store


COOKIE_FILE   = Path(__file__).parent / "meituan_cookies.json"
SNAPSHOT_FILE = Path(__file__).parent / "products_snapshot.json"
LOG_FILE      = Path(__file__).parent / "products_log.jsonl"
FEISHU_CONFIG = Path(__file__).parent / "feishu_config.json"

TARGET_URL = "https://shangoue.meituan.com/#/reuse/sc/product/page/list/product/list"
LIST_API   = "/reuse/sc/product/retail/r/searchListPageNew"


def _normalize_spu(item: dict) -> Optional[dict]:
    spu_id = item.get("id")
    name   = item.get("name")
    if spu_id is None or not name:
        return None
    sell = item.get("sellCount")
    skus = item.get("wmProductSkus") or []
    stock_sum = 0
    has_stock = False
    for s in skus:
        st = s.get("stock")
        if isinstance(st, (int, float)):
            stock_sum += st
            has_stock = True
    return {
        "sku_id":     str(spu_id),
        "name":       str(name),
        "month_sale": sell if isinstance(sell, (int, float)) else None,
        "stock":      stock_sum if has_stock else None,
        "sku_count":  len(skus),
    }


# ── 数据采集 ──────────────────────────────────────────────────────────────────

async def fetch_all_products() -> Optional[dict]:
    if not COOKIE_FILE.exists():
        print("❌ 未找到 Cookie 文件，请先运行 login.py", file=sys.stderr)
        return None

    cookies = json.loads(COOKIE_FILE.read_text())

    products_by_id: dict = {}
    meta: dict = {}
    first_response_done = asyncio.Event()
    first_post_data: dict = {}

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-setuid-sandbox",
            ],
        )
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900},
            locale="zh-CN",
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/148.0.0.0 Safari/537.36"
            ),
        )
        await context.add_cookies(cookies)

        async def handle_response(response):
            if LIST_API not in response.url or response.status != 200:
                return
            try:
                body = await response.json()
            except Exception:
                return
            data = body.get("data") or {}
            pl = data.get("productList") or []
            for item in pl:
                norm = _normalize_spu(item)
                if norm:
                    products_by_id[norm["sku_id"]] = norm

            if not first_response_done.is_set():
                req = response.request
                meta["totalCount"] = data.get("totalCount")
                meta["pageSize"]   = data.get("pageSize")
                meta["url_path"]   = response.url.split("shangoue.meituan.com")[-1]
                first_post_data["body"] = req.post_data
                first_response_done.set()

        context.on("response", handle_response)

        page = await context.new_page()
        await page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=90000)

        try:
            await asyncio.wait_for(first_response_done.wait(), timeout=60)
        except asyncio.TimeoutError:
            print("❌ 等待首批商品接口超时", file=sys.stderr)
            await browser.close()
            return None

        total     = meta.get("totalCount") or 0
        page_size = meta.get("pageSize") or 50
        url_path  = meta.get("url_path")
        total_pages = (total + page_size - 1) // page_size if total else 1
        print(f"  📑 商品总数 {total}，每页 {page_size}，共 {total_pages} 页")

        # 找 iframe（实际页面挂在子 iframe 里，根 frame 只是 hash 容器）
        target_frame = None
        for fr in page.frames:
            if "/reuse/sc/product/page/list/product/list?" in fr.url:
                target_frame = fr
                break
        if target_frame is None:
            print("⚠️  未找到 iframe，仅返回首页数据", file=sys.stderr)
        else:
            base_body = first_post_data.get("body") or ""
            for next_page in range(2, total_pages + 1):
                # 替换 pageNum
                if "pageNum=" in base_body:
                    parts = base_body.split("&")
                    parts = [f"pageNum={next_page}" if pp.startswith("pageNum=") else pp for pp in parts]
                    body_str = "&".join(parts)
                else:
                    body_str = base_body + f"&pageNum={next_page}"

                try:
                    resp_text = await target_frame.evaluate(
                        """async ({url, body}) => {
                            const r = await fetch(url, {
                                method: 'POST',
                                credentials: 'include',
                                headers: {'Content-Type': 'application/x-www-form-urlencoded'},
                                body,
                            });
                            return {status: r.status, text: await r.text()};
                        }""",
                        {"url": url_path, "body": body_str},
                    )
                    if resp_text.get("status") != 200:
                        print(f"  ⚠️  page {next_page} HTTP {resp_text.get('status')}", file=sys.stderr)
                        continue
                    obj = json.loads(resp_text["text"])
                    pl = (obj.get("data") or {}).get("productList") or []
                    if not pl:
                        print(f"  ⚠️  page {next_page} 返回空，停止")
                        break
                    added = 0
                    for item in pl:
                        norm = _normalize_spu(item)
                        if norm and norm["sku_id"] not in products_by_id:
                            products_by_id[norm["sku_id"]] = norm
                            added += 1
                    print(f"  📄 page {next_page}/{total_pages}  +{added}  累计 {len(products_by_id)}")
                except Exception as e:
                    print(f"  ⚠️  page {next_page} 抓取失败: {e}", file=sys.stderr)

        await browser.close()

    if not products_by_id:
        return None

    products = list(products_by_id.values())
    return {
        "products":  products,
        "total":     meta.get("totalCount"),
        "page_size": meta.get("pageSize"),
    }


# ── 汇总 ──────────────────────────────────────────────────────────────────────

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


def _load_prev_record() -> Optional[dict]:
    """从 products_log.jsonl 倒序读，返回最近一条（不含今日）记录的 {sku_id: product} 映射"""
    if not LOG_FILE.exists():
        return None
    today = datetime.now().strftime("%Y-%m-%d")
    lines = LOG_FILE.read_text(encoding="utf-8").splitlines()
    for line in reversed(lines):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if rec.get("date") == today:
            continue
        prods = rec.get("products") or []
        return {
            "date":  rec.get("date"),
            "by_id": {str(p.get("sku_id")): p for p in prods if p.get("sku_id")},
        }
    return None


def restock_alerts(products: list, prev: Optional[dict], lead_days: int = 5) -> list:
    """
    补货预警：在有月销的商品中，估算日均销量与剩余天数，
    返回 days_left <= lead_days 的列表，按 days_left 升序。

    日均估算：
      raw_daily = max(0, 今日 sellCount - 上次 sellCount) / 间隔天数（如有上次记录）
      base_daily = month_sale / 30
      daily = max(raw_daily, base_daily)
    """
    today = datetime.now().date()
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


def print_report(date_str: str, products: list, summary: dict, alerts: list):
    sep = "=" * 60
    print(f"\n{sep}")
    print(f"  📦 美团商品数据采集报告  {date_str}")
    print(sep)
    print(f"  商品总数: {summary['total']}　月销>0: {summary['has_sale']}")
    print(f"  月销合计: {summary['sale_sum']}　库存合计: {summary['stock_sum']}")
    print(f"  缺货 SPU: {summary['out_of_stock']}　补货预警: {len(alerts)}")
    print("-" * 60)
    print("  月销 Top10（飞书发 Top50）:")
    for i, p in enumerate(top_n_by_sale(products, 10), 1):
        nm = (p["name"] or "")[:30]
        print(f"    {i:>2}. {nm:<30}  月销 {p['month_sale']}　库存 {p.get('stock', '-')}")
    if alerts:
        print("-" * 60)
        print(f"  补货预警（{len(alerts)}个，前10）:")
        for i, a in enumerate(alerts[:10], 1):
            nm = (a["name"] or "")[:24]
            print(f"    {i:>2}. {nm:<24}  库存{a['stock']}  日均{a['daily']}  剩{a['days_left']}天  建议补{a['suggested']}")
    print(sep)


# ── 飞书 ──────────────────────────────────────────────────────────────────────

def _feishu_token() -> Optional[str]:
    if not FEISHU_CONFIG.exists():
        return None
    cfg = json.loads(FEISHU_CONFIG.read_text())
    body = json.dumps({"app_id": cfg["app_id"], "app_secret": cfg["app_secret"]}).encode()
    req = urllib.request.Request(
        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        data=body, headers={"Content-Type": "application/json"},
    )
    resp = urllib.request.urlopen(req, timeout=10)
    data = json.loads(resp.read())
    return data.get("tenant_access_token") if data.get("code") == 0 else None


def send_feishu(date_str: str, products: list, summary: dict, alerts: list, lead_days: int):
    if not FEISHU_CONFIG.exists():
        return
    cfg = json.loads(FEISHU_CONFIG.read_text())
    chat_id = cfg.get("chat_id", "")
    if not chat_id:
        return

    token = _feishu_token()
    if not token:
        print("⚠️  飞书 Token 获取失败", file=sys.stderr)
        return

    rows = []
    rows.append([{"tag": "text", "text": f"商品总数 {summary['total']}　有月销 {summary['has_sale']}"}])
    rows.append([{"tag": "text", "text": f"月销合计 {summary['sale_sum']}　库存合计 {summary['stock_sum']}"}])
    rows.append([{"tag": "text", "text": f"缺货 {summary['out_of_stock']}　补货预警 {len(alerts)}"}])

    rows.append([{"tag": "text", "text": " "}])
    rows.append([{"tag": "text", "text": "── 月销 Top50 ──"}])
    for i, p in enumerate(top_n_by_sale(products, 50), 1):
        nm = (p["name"] or "")[:24]
        rows.append([{"tag": "text", "text": f"{i:>2}. {nm}　月销 {p['month_sale']}　库存 {p.get('stock', '-')}"}])

    if alerts:
        rows.append([{"tag": "text", "text": " "}])
        rows.append([{"tag": "text", "text": f"── 补货预警（≤{lead_days}天断货，{len(alerts)}个）──"}])
        for i, a in enumerate(alerts, 1):
            nm = (a["name"] or "")[:24]
            rows.append([{"tag": "text", "text":
                f"{i:>2}. {nm}　库存{a['stock']}　日均{a['daily']}　剩{a['days_left']}天　建议补{a['suggested']}"}])

    post_content = {
        "zh_cn": {
            "title":   f"📦 美团商品数据 · {date_str}",
            "content": rows,
        }
    }

    body = json.dumps({
        "receive_id": chat_id,
        "msg_type":   "post",
        "content":    json.dumps(post_content),
    }).encode()

    req = urllib.request.Request(
        "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id",
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type":  "application/json",
        },
    )
    try:
        resp = urllib.request.urlopen(req, timeout=10)
        result = json.loads(resp.read())
        if result.get("code") == 0:
            print("✅ 飞书商品消息发送成功")
        else:
            print(f"⚠️  飞书发送失败: {result}", file=sys.stderr)
    except Exception as e:
        print(f"⚠️  飞书发送异常: {e}", file=sys.stderr)


# ── 主流程 ────────────────────────────────────────────────────────────────────

async def main():
    now      = datetime.now()
    date_str = now.strftime("%Y-%m-%d")
    ts       = date_str

    print(f"🚀 [{now.strftime('%Y-%m-%d %H:%M')}] 开始采集商品列表...")

    result = None
    for attempt in range(3):
        try:
            result = await fetch_all_products()
        except Exception as e:
            print(f"⚠️  商品采集异常: {e}", file=sys.stderr)
            result = None
        if result and result.get("products"):
            break
        if attempt < 2:
            print(f"  🔄 商品数据为空，第 {attempt+2} 次重试...")
            await asyncio.sleep(5)

    if not result or not result.get("products"):
        print("❌ 未能获取商品数据", file=sys.stderr)
        sys.exit(1)

    products = result["products"]
    summary  = summarize(products)

    # 补货预警：先读上一次的快照，再写本次日志（顺序重要）
    LEAD_DAYS = 5
    prev = _load_prev_record()
    alerts = restock_alerts(products, prev, lead_days=LEAD_DAYS)

    print_report(date_str, products, summary, alerts)

    record = {
        "ts":         ts,
        "date":       date_str,
        "total":      result.get("total"),
        "page_size":  result.get("page_size"),
        "products":   products,
        "summary":    summary,
        "alerts":     alerts,
    }
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

    SNAPSHOT_FILE.write_text(json.dumps({
        "date":     date_str,
        "summary":  summary,
        "alerts":   alerts,
        "products": products,
    }, ensure_ascii=False, indent=2))

    rows = data_store.build_product_rows(ts, date_str, products)
    added, skipped = data_store.append_rows_dedup("商品数据", rows, key_fields=("ts", "sku_id"))
    print(f"💾 Excel 写入 {added} 行，跳过 {skipped} 行")

    send_feishu(date_str, products, summary, alerts, LEAD_DAYS)


if __name__ == "__main__":
    asyncio.run(main())
