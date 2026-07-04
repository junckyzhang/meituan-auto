#!/usr/bin/env python3
"""
美团闪购「一站式推广」消耗数据定时采集
每30分钟运行一次，记录今日累计数据并计算本轮30分钟内的增量
"""

import asyncio
import json
import sys
import urllib.request
from datetime import datetime, date
from pathlib import Path
from typing import Optional

from playwright.async_api import async_playwright

COOKIE_FILE    = Path(__file__).parent / "meituan_cookies.json"
SNAPSHOT_FILE  = Path(__file__).parent / "promo_snapshot.json"
LOG_FILE       = Path(__file__).parent / "promo_log.jsonl"
FEISHU_CONFIG  = Path(__file__).parent / "feishu_config.json"

PROMO_URL = "https://shangoue.meituan.com/#https://waimaieapp.meituan.com/ad/v1/rpc?&device_uuid=!83881e76-7d07-461e-89ac-020fd23ffcb3&region_id=1000500100&bsid=KzQzbT7j6uKno0n2Da_SPNYDT_4iCXiR0mr0Ke0Pvng7L1VzBBN5XLlB3zShJ1uxUc72yLCTaCi8zJgVPJHo5Q&appType=3&acctType=200&poiCount=1&brandId=100083098&device_uuid=!83881e76-7d07-461e-89ac-020fd23ffcb3&region_id=1000500100&bsid=KzQzbT7j6uKno0n2Da_SPNYDT_4iCXiR0mr0Ke0Pvng7L1VzBBN5XLlB3zShJ1uxUc72yLCTaCi8zJgVPJHo5Q&appType=3&acctType=200&poiCount=1&brandId=100083098&device_uuid=!83881e76-7d07-461e-89ac-020fd23ffcb3&region_id=1000500100&bsid=KzQzbT7j6uKno0n2Da_SPNYDT_4iCXiR0mr0Ke0Pvng7L1VzBBN5XLlB3zShJ1uxUc72yLCTaCi8zJgVPJHo5Q&appType=3&acctType=200&poiCount=1&brandId=100083098#/subapp/isomor_sg_onestop/pages/onestop/index"

TODAY_INFO_API  = "ad/v3/statistics/shangou_onestop/today/info"
PLAN_LIST_API   = "ad/v4/plan/shangou_onestop/r/list"
ORIENT_V2_API   = "bff/ad/poi/v2/shangou_onestop/orient/query"

PROMO_COUNT_METRICS = ["ad_cost", "ad_show", "ad_click"]
PROMO_RATE_METRICS  = ["ad_click_rate", "ad_bid", "ad_orient_product", "ad_orient_other", "ad_final_bid_range", "ad_cost_per_click", "ad_order_roi"]


# ── 数据获取 ──────────────────────────────────────────────────────────────────

async def fetch_promo_total() -> Optional[dict]:
    """启动 Playwright，拦截 onestop 推广接口，返回推广指标 dict"""
    if not COOKIE_FILE.exists():
        print("❌ 未找到 Cookie 文件，请先运行 login.py", file=sys.stderr)
        return None

    cookies = json.loads(COOKIE_FILE.read_text())

    result = {}
    today_info_done  = asyncio.Event()
    plan_list_done   = asyncio.Event()
    orient_done      = asyncio.Event()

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
            if response.status != 200:
                return
            url = response.url

            if TODAY_INFO_API in url and not today_info_done.is_set():
                try:
                    body = await response.json()
                    d = body.get("data", {})
                    result["ad_cost"]       = d.get("cost")          # 今日花费（元）
                    result["ad_show"]       = d.get("showCount")     # 今日曝光量
                    result["ad_click"]      = d.get("clickCount")    # 今日进店量（点击）
                    result["ad_click_rate"] = d.get("clickRate")     # 进店率（%）
                    today_info_done.set()
                except Exception:
                    pass

            elif PLAN_LIST_API in url and not plan_list_done.is_set():
                try:
                    body = await response.json()
                    data_field = body.get("data", {})
                    common = data_field.get("commonInfo", {})
                    plans = data_field.get("planAndUnitList", [])
                    if plans:
                        bid_infos = plans[0].get("bidInfos", [])
                        if bid_infos:
                            bid_fen = bid_infos[0].get("bid", 0)
                            result["ad_bid"] = round(bid_fen / 100, 2)  # 分→元
                    min_fen      = common.get("minBid")
                    max_fen      = common.get("maxBid")
                    prod_max_fen = common.get("productOrientMaxBid")
                    if min_fen is not None and max_fen is not None and prod_max_fen is not None:
                        lo = round(min_fen / 100, 2)
                        hi = round((max_fen + prod_max_fen) / 100, 2)
                        result["ad_final_bid_range"] = f"{lo}-{hi}"
                    plan_list_done.set()
                except Exception:
                    pass

            elif ORIENT_V2_API in url and not orient_done.is_set():
                try:
                    body = await response.json()
                    orient_list = body.get("data", {}).get("orient", [])

                    # 商品定向加价：customProducts / seasonalGoods 中最高单品加价（分→元）
                    PRODUCT_ORIENT_NAMES = {"customProducts", "seasonalGoods"}
                    product_price = 0.0
                    for o in orient_list:
                        if o.get("orientName") in PRODUCT_ORIENT_NAMES:
                            for item in o.get("data", []):
                                p_val = item.get("price", 0)
                                if isinstance(p_val, (int, float)) and p_val > product_price:
                                    product_price = p_val
                    result["ad_orient_product"] = round(product_price / 100, 2)

                    # 其他定向加价：消费等级/高峰/搜索等每类取最高后累加（分→元）
                    OTHER_ORIENT_NAMES = {"highConsumeLevel", "orderBusyTime",
                                          "keyword", "category", "consumeLevel", "search"}
                    other_total = 0.0
                    for o in orient_list:
                        if o.get("orientName") in OTHER_ORIENT_NAMES:
                            cat_max = 0.0
                            for item in o.get("data", []):
                                p_val = item.get("price", 0)
                                if isinstance(p_val, (int, float)) and p_val > cat_max:
                                    cat_max = p_val
                            other_total += cat_max
                    result["ad_orient_other"] = round(other_total / 100, 2)

                    orient_done.set()
                except Exception:
                    pass

        context.on("response", handle_response)

        page = await context.new_page()
        await page.goto(PROMO_URL, wait_until="domcontentloaded", timeout=90000)

        # 轮询等待iframe内容加载完成（最长90s）
        target_frame = None
        for i in range(90):
            for frame in page.frames:
                if frame.url.startswith("https://waimaieapp.meituan.com/"):
                    target_frame = frame
                    break
            if target_frame:
                try:
                    has = await target_frame.evaluate("""() => {
                        for (const el of document.querySelectorAll('*')) {
                            if (el.childElementCount === 0
                                && el.textContent.trim() === '曝光进店') return true;
                        }
                        return false;
                    }""")
                    if has:
                        break
                except Exception:
                    pass
            await asyncio.sleep(1)

        # 页面加载完成后，等待所有三个接口返回（额外30s）
        try:
            await asyncio.wait_for(
                asyncio.gather(today_info_done.wait(), plan_list_done.wait(), orient_done.wait()),
                timeout=30,
            )
        except asyncio.TimeoutError:
            missing = []
            if not today_info_done.is_set():
                missing.append("today/info")
            if not plan_list_done.is_set():
                missing.append("plan/r/list")
            if not orient_done.is_set():
                missing.append("orient/query")
            print(f"⚠️  部分接口超时未返回: {missing}", file=sys.stderr)

        await browser.close()

    # 计算人均进店成本
    cost  = result.get("ad_cost")
    click = result.get("ad_click")
    if cost is not None and click is not None and click > 0:
        result["ad_cost_per_click"] = round(cost / click, 2)
    else:
        result["ad_cost_per_click"] = None

    return result if result else None


# ── 时间槽工具 ────────────────────────────────────────────────────────────────

def current_slot(now: datetime) -> str:
    slot_min = 0 if now.minute < 30 else 30
    return now.replace(minute=slot_min, second=0, microsecond=0).strftime("%Y-%m-%d %H:%M")


def prev_slot(slot_str: str) -> str:
    from datetime import timedelta
    dt = datetime.strptime(slot_str, "%Y-%m-%d %H:%M")
    return (dt - timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M")


# ── 快照管理 ──────────────────────────────────────────────────────────────────

def load_slots() -> dict:
    if SNAPSHOT_FILE.exists():
        try:
            return json.loads(SNAPSHOT_FILE.read_text())
        except Exception:
            pass
    return {}


def save_slot(slot_str: str, metrics: dict):
    slots = load_slots()
    today = slot_str[:10]
    slots = {k: v for k, v in slots.items() if k.startswith(today)}
    if slot_str not in slots:
        slots[slot_str] = metrics
    SNAPSHOT_FILE.write_text(json.dumps(slots, ensure_ascii=False, indent=2))


# ── 增量计算 ──────────────────────────────────────────────────────────────────

def calc_increment(current: dict, prev_metrics: Optional[dict]) -> dict:
    delta = {}
    if prev_metrics is None:
        for k in PROMO_COUNT_METRICS:
            delta[k] = current.get(k)
        for k in PROMO_RATE_METRICS:
            delta[k] = current.get(k)
    else:
        for k in PROMO_COUNT_METRICS:
            cur_val = current.get(k)
            pre_val = prev_metrics.get(k)
            if cur_val is not None and pre_val is not None:
                delta[k] = round(max(0, cur_val - pre_val), 2)
            else:
                delta[k] = cur_val
        for k in PROMO_RATE_METRICS:
            if k in ("ad_click_rate", "ad_cost_per_click"):
                cur_val = current.get(k)
                pre_val = prev_metrics.get(k)
                if cur_val is not None and pre_val is not None:
                    delta[k] = round(cur_val - pre_val, 2)
                else:
                    delta[k] = cur_val
            else:
                # 出价/加价额/范围 是配置值或瞬时值，只存当前，不做累计差
                delta[k] = current.get(k)
    return delta


# ── 输出格式 ──────────────────────────────────────────────────────────────────

METRIC_LABELS = {
    "ad_cost":            "推广花费(元)",
    "ad_show":            "推广曝光量",
    "ad_click":           "推广进店量",
    "ad_click_rate":      "进店率",
    "ad_bid":             "推广出价(元)",
    "ad_orient_product":  "商品定向加价(元)",
    "ad_orient_other":    "其他定向加价(元)",
    "ad_final_bid_range": "最终推广出价范围(元)",
    "ad_cost_per_click":  "人均进店成本(元)",
    "ad_order_roi":       "单均成本(元/单)",
}


def fmt_val_abs(key: str, val) -> str:
    if val is None:
        return "-"
    if key == "ad_click_rate":
        return f"{val:.2f}%" if isinstance(val, float) else f"{val}%"
    if isinstance(val, float):
        return f"{val:.2f}"
    return str(int(val)) if isinstance(val, (int, float)) else str(val)


def fmt_delta(key: str, val) -> str:
    if val is None:
        return "-"
    if key in PROMO_RATE_METRICS:
        if isinstance(val, float):
            return f"{val:.2f}"
        return str(val)
    if isinstance(val, (int, float)):
        return f"+{val:.2f}" if val > 0 else f"{val:.2f}"
    return str(val)


def print_report(ts: str, current: dict, delta: dict, prev_ts: Optional[str]):
    sep = "=" * 60
    print(f"\n{sep}")
    print(f"  📊 美团推广采集报告  {ts}")
    print(sep)
    header = f"{'指标':<16}{'当前值':>10}{'本轮增量':>12}"
    if prev_ts:
        header += f"  (较 {prev_ts[-5:]})"
    print(header)
    print("-" * 60)
    all_keys = PROMO_COUNT_METRICS + PROMO_RATE_METRICS
    for k in all_keys:
        label = METRIC_LABELS.get(k, k)
        cur   = fmt_val_abs(k, current.get(k))
        inc   = fmt_delta(k, delta.get(k))
        print(f"  {label:<16}{cur:>10}{inc:>12}")
    print(sep)


# ── 飞书推送 ──────────────────────────────────────────────────────────────────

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


def _delta_arrow(val) -> str:
    if val is None:
        return ""
    if isinstance(val, (int, float)):
        if val > 0:
            return "📈"
        if val < 0:
            return "📉"
    return "➡️"


def send_feishu(ts: str, current: dict, delta: dict, prev_ts: Optional[str]):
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

    window = f"{prev_ts[-5:]} → {ts[-5:]}" if prev_ts else ts[-5:]

    all_keys = PROMO_COUNT_METRICS + PROMO_RATE_METRICS
    post_content = {
        "zh_cn": {
            "title": f"📢 美团推广报告 · {ts}",
            "content": [[{"tag": "text", "text": f"本轮窗口：{window}"}]] + [
                [{"tag": "text", "text": (
                    f"{METRIC_LABELS[k]}　当前 {fmt_val_abs(k, current.get(k))}　"
                    f"增量 {fmt_delta(k, delta.get(k))} {_delta_arrow(delta.get(k)) if k in PROMO_COUNT_METRICS else ''}"
                )}]
                for k in all_keys
            ]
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
            "Authorization":  f"Bearer {token}",
            "Content-Type":   "application/json",
        },
    )
    try:
        resp = urllib.request.urlopen(req, timeout=10)
        result = json.loads(resp.read())
        if result.get("code") == 0:
            print("✅ 飞书推广消息发送成功")
        else:
            print(f"⚠️  飞书发送失败: {result}", file=sys.stderr)
    except Exception as e:
        print(f"⚠️  飞书发送异常: {e}", file=sys.stderr)


# ── 主流程 ────────────────────────────────────────────────────────────────────

async def main():
    now       = datetime.now()
    ts_str    = now.strftime("%Y-%m-%d %H:%M")
    today_str = now.strftime("%Y-%m-%d")
    slot      = current_slot(now)
    p_slot    = prev_slot(slot)

    print(f"🚀 [{ts_str}] 开始采集推广数据... (槽: {slot})")

    current = await fetch_promo_total()
    if not current:
        print("❌ 未能获取推广数据，本次采集跳过", file=sys.stderr)
        sys.exit(1)

    slots        = load_slots()
    prev_metrics = slots.get(p_slot)
    prev_ts_label = p_slot if prev_metrics else None

    if prev_metrics is None:
        if LOG_FILE.exists():
            best_ts = None
            best_metrics = None
            with LOG_FILE.open(encoding="utf-8") as lf:
                for line in lf:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                        rec_ts = rec.get("ts", "")
                        if rec_ts < slot and rec.get("metrics"):
                            if best_ts is None or rec_ts > best_ts:
                                best_ts = rec_ts
                                best_metrics = rec["metrics"]
                    except Exception:
                        pass
            if best_metrics:
                prev_metrics = best_metrics
                prev_ts_label = best_ts

    delta = calc_increment(current, prev_metrics)

    print_report(slot, current, delta, prev_ts_label)

    send_feishu(slot, current, delta, prev_ts_label)

    record = {
        "ts":       slot,
        "date":     today_str,
        "metrics":  current,
        "delta":    delta,
        "prev_ts":  prev_ts_label,
    }

    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

    save_slot(slot, current)

    print(f"💾 已记录槽 {slot}")


if __name__ == "__main__":
    asyncio.run(main())
