#!/usr/bin/env python3
"""
美团今日数据智能分析报告（单均成本版）
优化目标：提升订单量，单均成本控制在5元以内
"""

import json
import sys
import urllib.request
from datetime import date
from pathlib import Path
from typing import Optional

BASE_DIR      = Path(__file__).parent
TRAFFIC_LOG   = BASE_DIR / "traffic_log.jsonl"
PROMO_LOG     = BASE_DIR / "promo_log.jsonl"
FEISHU_CONFIG = BASE_DIR / "feishu_config.json"


# ── 数据加载 ──────────────────────────────────────────────────────────────────

def _load_today(log_path: Path, today: str) -> dict:
    """读取 JSONL，过滤今日，以 ts 去重（保留最后一条有效记录）。"""
    slots = {}
    if not log_path.exists():
        return slots
    with log_path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                if rec.get("date") != today:
                    continue
                m = rec.get("metrics") or {}
                if not any(v is not None for v in m.values()):
                    continue
                slots[rec["ts"]] = rec
            except Exception:
                pass
    return slots


# ── 计算工具 ──────────────────────────────────────────────────────────────────

def _div(num, den, mult=1.0, digits=2) -> float:
    """除法计算：任何参数为空或分母为0时返回0"""
    if num is not None and den is not None and den > 0:
        return round(num / den * mult, digits)
    return 0.0


def _fmt(val, suffix="", digits=2, none_str="0") -> str:
    """格式化：空值显示为0"""
    if val is None:
        return none_str
    if isinstance(val, float):
        return f"{val:.{digits}f}{suffix}"
    return f"{val}{suffix}"


def _cost_per_order(cost, orders) -> float:
    """计算单均成本：订单为0或数据缺失时返回0"""
    if cost is not None and orders is not None:
        return round(cost / orders, 2) if orders > 0 else 0.0
    return 0.0


# ── 飞书发送 ──────────────────────────────────────────────────────────────────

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


def send_report(today: str, rows: list, summary: dict):
    if not FEISHU_CONFIG.exists():
        print("❌ 未找到 feishu_config.json", file=sys.stderr)
        return
    cfg = json.loads(FEISHU_CONFIG.read_text())
    chat_id = cfg.get("chat_id", "")
    if not chat_id:
        return

    token = _feishu_token()
    if not token:
        print("⚠️  飞书 Token 获取失败", file=sys.stderr)
        return

    content_rows = []

    # ── 全天汇总段 ──
    content_rows.append([{"tag": "text", "text": "── 全天汇总 ──"}])
    content_rows.append([{"tag": "text", "text":
        f"曝光 {summary['total_view']} 人  进店 {summary['total_enter']} 人  下单 {summary['total_ord']} 单"}])
    content_rows.append([{"tag": "text", "text":
        f"推广花费 {_fmt(summary['total_cost'], '元')}  "
        f"进店率 {_fmt(summary['day_entry_rate'], '%')}  "
        f"进店转化率 {_fmt(summary['day_conv_rate'], '%')}"}])
    content_rows.append([{"tag": "text", "text":
        f"曝光转化率 {_fmt(summary['day_exp_conv'], '%')}  "
        f"单均成本 {_fmt(summary['day_cost_per_ord'], '元/单')}  "
        f"当前出价 {_fmt(summary['latest_bid'], '元')}"}])


    # ── 分时段明细段 ──
    content_rows.append([{"tag": "text", "text": " "}])
    content_rows.append([{"tag": "text", "text": "── 分时段明细（时段期间数据）──"}])
    content_rows.append([{"tag": "text", "text":
        "时段    曝光  进店  下单  进店率  进店转化  曝光转化  单均成本  出价"}])

    for r in rows:
        label      = r["ts"][-5:]
        view_str   = f"{r['d_view']:>4}" if r['d_view'] is not None else "  - "
        enter_str  = f"{r['d_enter']:>3}" if r['d_enter'] is not None else " - "
        ord_str    = f"{r['d_ord']:>3}" if r['d_ord'] is not None else " - "
        entry_str  = _fmt(r["entry_rate"],  "%", 1, "- ")
        conv_str   = _fmt(r["conv_rate"],   "%", 1, "-   ")
        exp_str    = _fmt(r["exp_conv"],    "%", 2, "-  ")
        cost_str   = _fmt(r["cost_per_ord"], "", 2, "- ")
        bid_str    = _fmt(r["bid"],         "元", 1, "-")
        content_rows.append([{"tag": "text", "text":
            f"{label}  {view_str} {enter_str} {ord_str}  {entry_str:>5}  {conv_str:>7}  {exp_str:>7}  {cost_str:>6}  {bid_str}"}])

    # ── 综合建议段 ──
    content_rows.append([{"tag": "text", "text": " "}])
    content_rows.append([{"tag": "text", "text": "── 出价优化建议（目标：提升订单量，单均成本≤5元）──"}])
    suggestions = _make_suggestions(rows, summary)
    for s in suggestions:
        content_rows.append([{"tag": "text", "text": s}])

    post_content = {
        "zh_cn": {
            "title": f"🔍 美团今日数据分析 · {today}",
            "content": content_rows,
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
            print("✅ 飞书分析报告发送成功")
        else:
            print(f"⚠️  飞书发送失败: {result}", file=sys.stderr)
    except Exception as e:
        print(f"⚠️  飞书发送异常: {e}", file=sys.stderr)



# ── 建议生成 ──────────────────────────────────────────────────────────────────

def _make_suggestions(rows: list, summary: dict) -> list:
    """
    优化目标：提升订单量，单均成本控制在5元以内
    - 低成本+小曝光 = 增量机会，建议提价
    - 高转化+大曝光+成本≤5元 = 高峰期，可追头
    - 成本>5元 = 需降价控制
    """
    valid = [r for r in rows if r["exp_conv"] > 0 and r["d_view"] is not None and r["d_view"] > 0]
    suggestions = []

    day_exp_conv = summary.get("day_exp_conv", 0)
    day_cost     = summary.get("day_cost_per_ord", 0)

    # 1. 全天总体评分
    if day_cost <= 5.0:
        suggestions.append(
            f"✅ 全天单均成本 {day_cost:.2f} 元/单（≤5元目标），曝光转化率 {day_exp_conv:.2f}%，成本控制良好"
        )
    else:
        suggestions.append(
            f"⚠️  全天单均成本 {day_cost:.2f} 元/单（>5元目标），需优化降低获客成本"
        )

    if not valid:
        suggestions.append("数据不足，暂无分时段建议")
        return suggestions

    # 计算均值
    avg_conv = sum(r["exp_conv"] for r in valid) / len(valid)
    avg_view = sum(r["d_view"] for r in valid) / len(valid)

    # 2. 按时段分类建议
    opportunities = []  # 增量机会
    peak_slots    = []  # 高峰期可追头
    high_cost     = []  # 成本过高需降价
    low_perf      = []  # 低效时段

    for r in valid:
        ts_label = r["ts"][-5:]
        conv     = r["exp_conv"]
        cost     = r["cost_per_ord"]
        bid      = r["bid"]
        d_view   = r["d_view"]
        d_ord    = r["d_ord"] or 0

        # 分类逻辑
        bid_safe = bid if bid is not None else 0.0

        if cost > 0 and cost <= 5.0 and d_view < avg_view * 0.8:
            opportunities.append((cost, ts_label, conv, cost, bid_safe, d_view, d_ord))

        elif conv > avg_conv * 1.2 and d_view > avg_view * 1.2 and cost <= 5.0:
            peak_slots.append((conv, ts_label, conv, cost, bid_safe, d_view, d_ord))

        elif cost > 5.0:
            high_cost.append((cost, ts_label, conv, cost, bid_safe, d_view, d_ord))

        elif conv < avg_conv * 0.7 and d_view < avg_view * 0.8:
            low_perf.append((conv, ts_label, conv, cost, bid_safe, d_view, d_ord))


    # 3. 输出建议（按优先级）
    # 优先级1：增量机会（低成本+小曝光）
    opportunities.sort(key=lambda x: x[0])  # 按成本从低到高
    for _, ts, conv, cost, bid, view, ord in opportunities[:3]:
        suggestions.append(
            f"🚀 {ts}  单均成本 {cost:.2f}元（低），曝光 {view} 人（小基数），下单 {ord} 单，出价 {bid:.1f}元 "
            f"→ 增量机会，建议上调出价 +0.2~0.3元 扩大曝光"
        )

    # 优先级2：高峰期可追头（高转化+大曝光+成本≤5元）
    peak_slots.sort(key=lambda x: x[0], reverse=True)  # 按转化率从高到低
    for _, ts, conv, cost, bid, view, ord in peak_slots[:2]:
        suggestions.append(
            f"🔥 {ts}  曝光转化率 {conv:.2f}%（高），曝光 {view} 人（大基数），单均成本 {cost:.2f}元（≤5元），"
            f"出价 {bid:.1f}元 → 高峰期表现优秀，可追头上调 +0.1~0.2元"
        )

    # 优先级3：成本过高需降价
    high_cost.sort(key=lambda x: x[0], reverse=True)  # 按成本从高到低
    for _, ts, conv, cost, bid, view, ord in high_cost[:3]:
        suggestions.append(
            f"⬇️  {ts}  单均成本 {cost:.2f}元（>5元目标），曝光转化率 {conv:.2f}%，出价 {bid:.1f}元 "
            f"→ 成本过高，建议降价 -0.1~0.2元 控制成本"
        )

    # 优先级4：低效时段
    low_perf.sort(key=lambda x: x[0])  # 按转化率从低到高
    for _, ts, conv, cost, bid, view, ord in low_perf[:2]:
        suggestions.append(
            f"📉 {ts}  曝光转化率 {conv:.2f}%（低），曝光 {view} 人（小），出价 {bid:.1f}元 "
            f"→ 弱势时段，可适当降价 -0.1元 或维持观察"
        )

    # 4. 全天策略总结
    if day_cost > 5.0:
        suggestions.append(
            f"💡 全天单均成本 {day_cost:.2f}元 超出5元目标，建议整体下调出价 0.1~0.2元，"
            f"或聚焦高转化时段投放"
        )
    elif day_cost <= 3.5 and day_cost > 0:
        suggestions.append(
            f"💚 全天单均成本 {day_cost:.2f}元 表现优秀（远低于5元），有充足提价空间扩大订单量"
        )

    if len(suggestions) <= 1:
        suggestions.append("📊 各时段表现平稳，维持当前出价策略即可")

    return suggestions


# ── 主流程 ────────────────────────────────────────────────────────────────────



def main():
    today = date.today().strftime("%Y-%m-%d")
    print(f"📊 分析日期：{today}")

    t_slots = _load_today(TRAFFIC_LOG, today)
    p_slots = _load_today(PROMO_LOG,   today)
    print(f"  流量记录: {len(t_slots)} 槽，推广记录: {len(p_slots)} 槽")

    if not t_slots and not p_slots:
        print("❌ 今日暂无数据", file=sys.stderr)
        sys.exit(1)

    all_ts = sorted(set(t_slots) | set(p_slots))

    rows = []
    for ts in all_ts:
        t_rec = t_slots.get(ts, {})
        p_rec = p_slots.get(ts, {})

        t_m    = t_rec.get("metrics") or {}
        t_d    = t_rec.get("delta")   or {}
        p_m    = p_rec.get("metrics") or {}
        p_d    = p_rec.get("delta")   or {}
        prev_t = t_rec.get("prev_ts") or ""

        # 若前一槽是今日，用 delta；否则（第一槽）直接用 metrics（今日累计即该时段）
        if prev_t.startswith(today):
            d_view  = t_d.get("poi_view_uv")
            d_enter = t_d.get("poi_enter_uv")
            d_ord   = t_d.get("poi_ord_uv")
            d_cost  = p_d.get("ad_cost")
        else:
            d_view  = t_m.get("poi_view_uv")
            d_enter = t_m.get("poi_enter_uv")
            d_ord   = t_m.get("poi_ord_uv")
            d_cost  = p_m.get("ad_cost")

        entry_rate   = _div(d_enter, d_view,  100)
        conv_rate    = _div(d_ord,   d_enter, 100)
        exp_conv     = _div(d_ord,   d_view,  100)
        cost_per_ord = _cost_per_order(d_cost, d_ord)

        rows.append({
            "ts":           ts,
            "d_view":       d_view,
            "d_enter":      d_enter,
            "d_ord":        d_ord,
            "entry_rate":   entry_rate,
            "conv_rate":    conv_rate,
            "exp_conv":     exp_conv,
            "cost_per_ord": cost_per_ord,
            "bid":          p_m.get("ad_bid"),
        })

    # 全天汇总：使用最后一槽的累计值
    last_t = max(t_slots.values(), key=lambda r: r["ts"]) if t_slots else {}
    last_p = max(p_slots.values(), key=lambda r: r["ts"]) if p_slots else {}
    lt_m   = last_t.get("metrics") or {}
    lp_m   = last_p.get("metrics") or {}

    total_view  = lt_m.get("poi_view_uv",  0) or 0
    total_enter = lt_m.get("poi_enter_uv", 0) or 0
    total_ord   = lt_m.get("poi_ord_uv",   0) or 0
    total_cost  = lp_m.get("ad_cost")
    latest_bid  = lp_m.get("ad_bid")

    summary = {
        "total_view":       total_view,
        "total_enter":      total_enter,
        "total_ord":        total_ord,
        "total_cost":       total_cost,
        "day_entry_rate":   _div(total_enter, total_view, 100),
        "day_conv_rate":    _div(total_ord, total_enter, 100),
        "day_exp_conv":     _div(total_ord, total_view, 100),
        "day_cost_per_ord": _cost_per_order(total_cost, total_ord),
        "latest_bid":       latest_bid,
    }

    print(f"  全天: 曝光 {total_view} 进店 {total_enter} 下单 {total_ord}")
    print(f"  曝光转化率: {_fmt(summary['day_exp_conv'], '%')}  单均成本: {_fmt(summary['day_cost_per_ord'], '元/单')}")

    send_report(today, rows, summary)


if __name__ == "__main__":
    main()





