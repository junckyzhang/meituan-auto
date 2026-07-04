#!/usr/bin/env python3
"""
美团闪购流量数据定时采集
每30分钟（整点/半点）运行一次，记录累计数据并计算本轮30分钟内的增量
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
SNAPSHOT_FILE  = Path(__file__).parent / "traffic_snapshot.json"
LOG_FILE       = Path(__file__).parent / "traffic_log.jsonl"
FEISHU_CONFIG  = Path(__file__).parent / "feishu_config.json"

TARGET_URL = "https://shangoue.meituan.com/#/seller/business-traffic-analysis/BusinessTrafficAnalysisPC"
FUNNEL_API = "bizdataAnalysis/flowAnalysisV2/funnelChart"

COUNT_METRICS = ["poi_view_uv", "poi_enter_uv", "poi_ord_uv"]
RATE_METRICS  = ["poi_view_enter_rate", "poi_enter_ord_rate"]


# ── 数据获取 ──────────────────────────────────────────────────────────────────

async def fetch_funnel_total() -> Optional[dict]:
    """启动 Playwright，拦截 funnelChart 接口，返回总览指标 dict"""
    if not COOKIE_FILE.exists():
        print("❌ 未找到 Cookie 文件，请先运行 login.py", file=sys.stderr)
        return None

    cookies = json.loads(COOKIE_FILE.read_text())

    result = {}
    got_data = asyncio.Event()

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

        page = await context.new_page()

        async def handle_response(response):
            if FUNNEL_API in response.url and response.status == 200:
                try:
                    body = await response.json()
                    groups = body.get("data", [])
                    for group in groups:
                        if group.get("groupId") == "total":
                            for ind in group.get("indicators", []):
                                idx = ind.get("index")
                                val = ind.get("value")
                                if idx and val is not None:
                                    result[idx] = val
                            got_data.set()
                            break
                except Exception:
                    pass

        page.on("response", handle_response)

        await page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=90000)

        # 轮询等待页面内容加载（最长60s）
        for _ in range(60):
            if got_data.is_set():
                break
            try:
                loaded = await page.evaluate("""() => {
                    return document.querySelectorAll('canvas').length > 0
                        || document.body.innerText.includes('曝光人数')
                        || document.body.innerText.includes('进店人数');
                }""")
                if loaded:
                    break
            except Exception:
                pass
            await asyncio.sleep(1)

        # 页面加载后再等API响应（额外30s）
        if not got_data.is_set():
            try:
                await asyncio.wait_for(got_data.wait(), timeout=30)
            except asyncio.TimeoutError:
                print("⚠️  等待 funnelChart API 响应超时", file=sys.stderr)

        await browser.close()

    return result if result else None


# ── 时间槽工具 ────────────────────────────────────────────────────────────────

def current_slot(now: datetime) -> str:
    """向下取整到最近的整点/半点，返回 'YYYY-MM-DD HH:MM'"""
    slot_min = 0 if now.minute < 30 else 30
    return now.replace(minute=slot_min, second=0, microsecond=0).strftime("%Y-%m-%d %H:%M")


def prev_slot(slot_str: str) -> str:
    """返回上一个标准半点槽"""
    from datetime import timedelta
    dt = datetime.strptime(slot_str, "%Y-%m-%d %H:%M")
    return (dt - timedelta(minutes=30)).strftime("%Y-%m-%d %H:%M")


# ── 快照管理（按槽存储）──────────────────────────────────────────────────────

def load_slots() -> dict:
    """返回 {slot_str: metrics_dict} 的全量槽数据"""
    if SNAPSHOT_FILE.exists():
        try:
            return json.loads(SNAPSHOT_FILE.read_text())
        except Exception:
            pass
    return {}


def save_slot(slot_str: str, metrics: dict):
    """将本槽数据写入快照文件，已存在的槽不覆盖，只保留今日数据"""
    slots = load_slots()
    today = slot_str[:10]
    slots = {k: v for k, v in slots.items() if k.startswith(today)}
    if slot_str not in slots:
        slots[slot_str] = metrics
    SNAPSHOT_FILE.write_text(json.dumps(slots, ensure_ascii=False, indent=2))


# ── 增量计算 ──────────────────────────────────────────────────────────────────

def calc_increment(current: dict, prev_metrics: Optional[dict]) -> dict:
    """永远对比上一个标准半点槽的累计值"""
    delta = {}
    if prev_metrics is None:
        for k in COUNT_METRICS:
            delta[k] = current.get(k)
        for k in RATE_METRICS:
            delta[k] = current.get(k)
    else:
        for k in COUNT_METRICS:
            cur_val = current.get(k)
            pre_val = prev_metrics.get(k)
            if cur_val is not None and pre_val is not None:
                delta[k] = max(0, cur_val - pre_val)
            else:
                delta[k] = cur_val
        for k in RATE_METRICS:
            cur_val = current.get(k)
            pre_val = prev_metrics.get(k)
            if cur_val is not None and pre_val is not None:
                delta[k] = round(cur_val - pre_val, 2)
            else:
                delta[k] = cur_val
    return delta


# ── 输出格式 ──────────────────────────────────────────────────────────────────

METRIC_LABELS = {
    "poi_view_uv":        "曝光人数",
    "poi_enter_uv":       "进店人数",
    "poi_ord_uv":         "下单人数",
    "poi_view_enter_rate":"曝光→进店率",
    "poi_enter_ord_rate": "进店→下单率",
}

def fmt_val(key: str, val) -> str:
    if val is None:
        return "-"
    if key in RATE_METRICS:
        return f"{val:+.2f}%" if isinstance(val, float) and val != 0 else f"{val:.2f}%"
    return str(int(val)) if isinstance(val, (int, float)) else str(val)

def fmt_val_abs(key: str, val) -> str:
    if val is None:
        return "-"
    if key in RATE_METRICS:
        return f"{val:.2f}%"
    return str(int(val)) if isinstance(val, (int, float)) else str(val)

def print_report(ts: str, current: dict, delta: dict, prev_ts: Optional[str]):
    sep = "=" * 56
    print(f"\n{sep}")
    print(f"  📊 美团流量采集报告  {ts}")
    print(sep)
    header = f"{'指标':<12}{'本次累计':>10}{'本轮增量':>12}"
    if prev_ts:
        header += f"  (较 {prev_ts[-5:]})"
    print(header)
    print("-" * 56)
    all_keys = COUNT_METRICS + RATE_METRICS
    for k in all_keys:
        label = METRIC_LABELS.get(k, k)
        cur = fmt_val_abs(k, current.get(k))
        inc = fmt_val(k, delta.get(k))
        print(f"  {label:<12}{cur:>10}{inc:>12}")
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

    rows = []
    all_keys = COUNT_METRICS + RATE_METRICS
    for k in all_keys:
        label = METRIC_LABELS[k]
        cur   = fmt_val_abs(k, current.get(k))
        d_val = delta.get(k)
        inc   = fmt_val(k, d_val)
        arrow = _delta_arrow(d_val)
        rows.append(f"**{label}**　累计 {cur}　增量 {inc} {arrow}")

    content = "\n".join([
        f"**📊 美团流量报告 · {ts}**",
        f"本轮窗口：{window}",
        "─────────────────────",
    ] + rows)

    body = json.dumps({
        "receive_id": chat_id,
        "msg_type":   "interactive",
        "content": json.dumps({
            "type": "template",
            "data": {
                "template_id": None,
            }
        }),
    })

    # 使用富文本 post 消息格式
    post_content = {
        "zh_cn": {
            "title": f"📊 美团流量报告 · {ts}",
            "content": [[{"tag": "text", "text": f"本轮窗口：{window}"}]] + [
                [{"tag": "text", "text": f"{METRIC_LABELS[k]}　累计 {fmt_val_abs(k, current.get(k))}　增量 {fmt_val(k, delta.get(k))} {_delta_arrow(delta.get(k))}"}]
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
            print("✅ 飞书消息发送成功")
        else:
            print(f"⚠️  飞书发送失败: {result}", file=sys.stderr)
    except Exception as e:
        print(f"⚠️  飞书发送异常: {e}", file=sys.stderr)


# ── 主流程 ────────────────────────────────────────────────────────────────────

async def main():
    now       = datetime.now()
    ts_str    = now.strftime("%Y-%m-%d %H:%M")
    today_str = now.strftime("%Y-%m-%d")
    slot      = current_slot(now)       # 本次标准槽，如 "2026-05-20 17:00"
    p_slot    = prev_slot(slot)         # 上一个标准槽，如 "2026-05-20 16:30"

    print(f"🚀 [{ts_str}] 开始采集流量数据... (槽: {slot})")

    current = await fetch_funnel_total()
    if not current:
        print("❌ 未能获取数据，本次采集跳过", file=sys.stderr)
        sys.exit(1)

    # 从快照中查找上一个标准半点的数据；若缺失则回退到日志中最近的记录
    slots        = load_slots()
    prev_metrics = slots.get(p_slot)
    prev_ts_label = p_slot if prev_metrics else None

    if prev_metrics is None:
        # 扫描日志，找到本槽时间之前最近的一条记录作为基准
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

    # 飞书推送（窗口标注用标准槽时间）
    send_feishu(slot, current, delta, prev_ts_label)

    # 构造本次日志记录
    record = {
        "ts":       slot,
        "date":     today_str,
        "metrics":  current,
        "delta":    delta,
        "prev_ts":  prev_ts_label,
    }

    # 追加到日志文件
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

    # 将本槽数据存入快照
    save_slot(slot, current)

    print(f"💾 已记录槽 {slot}")


if __name__ == "__main__":
    asyncio.run(main())
