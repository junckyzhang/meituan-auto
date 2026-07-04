#!/usr/bin/env python3
"""
美团闪购数据合并采集入口
并行采集流量数据 + 一站式推广数据，合并发送一条飞书消息
"""

import asyncio
import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Optional

import data_store

from adjust_bid import adjust_bid

FEISHU_CONFIG = Path(__file__).parent / "feishu_config.json"


# ── 复用各自模块的核心采集函数 ────────────────────────────────────────────────

def _import_traffic():
    import importlib.util, sys
    spec = importlib.util.spec_from_file_location(
        "collect_traffic",
        Path(__file__).parent / "collect_traffic.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _import_promo():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "collect_promo",
        Path(__file__).parent / "collect_promo.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ── 飞书工具 ──────────────────────────────────────────────────────────────────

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


def _arrow(val) -> str:
    if val is None:
        return ""
    if isinstance(val, (int, float)):
        return "📈" if val > 0 else ("📉" if val < 0 else "➡️")
    return ""


def _fmt_float(val, digits=2) -> str:
    if val is None:
        return "-"
    if isinstance(val, float):
        return f"{val:.{digits}f}"
    return str(int(val)) if isinstance(val, (int, float)) else str(val)


def _fmt_delta_num(val) -> str:
    if val is None:
        return "-"
    if isinstance(val, float):
        return f"+{val:.2f}" if val > 0 else f"{val:.2f}"
    if isinstance(val, int):
        return f"+{val}" if val > 0 else str(val)
    return str(val)


def send_merged_feishu(
    ts: str,
    traffic_current: Optional[dict], traffic_delta: Optional[dict], traffic_prev_ts: Optional[str],
    promo_current:   Optional[dict], promo_delta:   Optional[dict], promo_prev_ts:   Optional[str],
    bid_adjust_result: Optional[dict] = None,
):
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

    traffic_window = (
        f"{traffic_prev_ts[-5:]} → {ts[-5:]}" if traffic_prev_ts
        else ts[-5:]
    )
    promo_window = (
        f"{promo_prev_ts[-5:]} → {ts[-5:]}" if promo_prev_ts
        else ts[-5:]
    )

    def _rate_str(val) -> str:
        if val is None:
            return "-"
        return f"{val:.2f}%" if isinstance(val, float) else f"{val}%"

    def _calc_period_rate(num_delta, den_delta) -> Optional[float]:
        if num_delta is not None and den_delta is not None and den_delta > 0:
            return round(num_delta / den_delta * 100, 2)
        return None

    content_rows = []

    # ── 流量数据段 ──
    content_rows.append([{"tag": "text", "text": "── 流量数据 ──"}])
    content_rows.append([{"tag": "text", "text": f"窗口：{traffic_window}"}])
    if traffic_current:
        td = traffic_delta or {}

        # 计数指标（两行格式）
        for k, label in [("poi_view_uv", "曝光人数"), ("poi_enter_uv", "进店人数"), ("poi_ord_uv", "下单人数")]:
            cur_val = traffic_current.get(k)
            d_val   = td.get(k)
            cur_str = _fmt_float(cur_val)
            inc_str = _fmt_delta_num(d_val)
            arrow   = _arrow(d_val)
            content_rows.append([{"tag": "text", "text": f"{label}　时段 {inc_str} {arrow}"}])
            content_rows.append([{"tag": "text", "text": f"　　　　　累计 {cur_str}　增量 {inc_str} {arrow}"}])

        # 曝光→进店率：时段值 = 进店人数时段 / 曝光人数时段
        view_d  = td.get("poi_view_uv")
        enter_d = td.get("poi_enter_uv")
        ver_period = _calc_period_rate(enter_d, view_d)
        ver_cur    = traffic_current.get("poi_view_enter_rate")
        ver_d_acc  = td.get("poi_view_enter_rate")
        content_rows.append([{"tag": "text", "text": f"曝光→进店率　时段 {_rate_str(ver_period)} {_arrow(ver_period)}"}])
        content_rows.append([{"tag": "text", "text": f"　　　　　　　累计 {_rate_str(ver_cur)}　增量 {f'{ver_d_acc:+.2f}%' if isinstance(ver_d_acc, float) else _rate_str(ver_d_acc)} {_arrow(ver_d_acc)}"}])

        # 进店→下单率：时段值 = 下单人数时段 / 进店人数时段
        ord_d  = td.get("poi_ord_uv")
        eor_period = _calc_period_rate(ord_d, enter_d)
        eor_cur    = traffic_current.get("poi_enter_ord_rate")
        eor_d_acc  = td.get("poi_enter_ord_rate")
        content_rows.append([{"tag": "text", "text": f"进店→下单率　时段 {_rate_str(eor_period)} {_arrow(eor_period)}"}])
        content_rows.append([{"tag": "text", "text": f"　　　　　　　累计 {_rate_str(eor_cur)}　增量 {f'{eor_d_acc:+.2f}%' if isinstance(eor_d_acc, float) else _rate_str(eor_d_acc)} {_arrow(eor_d_acc)}"}])
    else:
        content_rows.append([{"tag": "text", "text": "⚠️ 流量数据获取失败"}])

    # ── 推广数据段 ──
    content_rows.append([{"tag": "text", "text": " "}])
    content_rows.append([{"tag": "text", "text": "── 推广消耗 ──"}])
    content_rows.append([{"tag": "text", "text": f"窗口：{promo_window}"}])
    if promo_current:
        pd = promo_delta or {}

        # 累计量（两行格式）
        for k, label in [("ad_cost", "推广花费(元)"), ("ad_show", "推广曝光量"), ("ad_click", "推广进店量")]:
            cur_val = promo_current.get(k)
            d_val   = pd.get(k)
            cur_str = _fmt_float(cur_val)
            inc_str = _fmt_delta_num(d_val)
            arrow   = _arrow(d_val)
            content_rows.append([{"tag": "text", "text": f"{label}　时段 {inc_str} {arrow}"}])
            content_rows.append([{"tag": "text", "text": f"　　　　　累计 {cur_str}　增量 {inc_str} {arrow}"}])

        # 进店率：时段值 = 推广进店量时段 / 推广曝光量时段
        show_d  = pd.get("ad_show")
        click_d = pd.get("ad_click")
        cr_period = _calc_period_rate(click_d, show_d)
        cr_cur    = promo_current.get("ad_click_rate")
        cr_d_acc  = pd.get("ad_click_rate")
        content_rows.append([{"tag": "text", "text": f"进店率　时段 {_rate_str(cr_period)} {_arrow(cr_period)}"}])
        content_rows.append([{"tag": "text", "text": f"　　　　累计 {_rate_str(cr_cur)}　增量 {f'{cr_d_acc:+.2f}%' if isinstance(cr_d_acc, float) else _rate_str(cr_d_acc)} {_arrow(cr_d_acc)}"}])

        # 配置型指标（单行）
        content_rows.append([{"tag": "text", "text": f"推广出价(元)　{_fmt_float(promo_current.get('ad_bid'))}"}])
        content_rows.append([{"tag": "text", "text": f"商品定向加价(元)　{_fmt_float(promo_current.get('ad_orient_product'))}"}])
        content_rows.append([{"tag": "text", "text": f"其他定向加价(元)　{_fmt_float(promo_current.get('ad_orient_other'))}"}])
        fbr = promo_current.get("ad_final_bid_range")
        content_rows.append([{"tag": "text", "text": f"最终推广出价(元)　{fbr if fbr is not None else '-'}"}])

        # 人均进店成本（两行格式）：时段值 = 推广花费时段 / 推广进店量时段
        cp_cur    = promo_current.get("ad_cost_per_click")
        cost_d    = pd.get("ad_cost")
        click_d   = pd.get("ad_click")
        cp_period = round(cost_d / click_d, 2) if (cost_d is not None and click_d is not None and click_d > 0) else None
        cp_d      = pd.get("ad_cost_per_click")
        cp_cur_str = _fmt_float(cp_cur)
        cp_inc_str = _fmt_delta_num(cp_period)
        cp_arrow   = _arrow(cp_period)
        content_rows.append([{"tag": "text", "text": f"人均进店成本(元)　时段 {cp_inc_str} {cp_arrow}"}])
        content_rows.append([{"tag": "text", "text": f"　　　　　　　　累计 {cp_cur_str}　增量 {f'{cp_d:+.2f}' if isinstance(cp_d, float) else _fmt_delta_num(cp_d)} {_arrow(cp_d)}"}])

        # 单均成本（两行格式）：时段值 = 推广花费时段 / 下单人数时段
        roi_cur = promo_current.get("ad_order_roi")
        if traffic_delta:
            ord_d = traffic_delta.get("poi_ord_uv")
            if cost_d is not None and ord_d is not None:
                roi_period = round(cost_d / ord_d, 2) if ord_d > 0 else 0
            else:
                roi_period = None
        else:
            roi_period = None
        roi_d = pd.get("ad_order_roi")
        roi_cur_str = _fmt_float(roi_cur)
        roi_inc_str = _fmt_delta_num(roi_period)
        roi_arrow   = _arrow(roi_period)
        content_rows.append([{"tag": "text", "text": f"单均成本(元/单)　时段 {roi_inc_str} {roi_arrow}"}])
        content_rows.append([{"tag": "text", "text": f"　　　　　　　累计 {roi_cur_str}　增量 {f'{roi_d:+.2f}' if isinstance(roi_d, float) else _fmt_delta_num(roi_d)} {_arrow(roi_d)}"}])
    else:
        content_rows.append([{"tag": "text", "text": "⚠️ 推广数据获取失败"}])

    # ── 自动调价通知段 ──
    if bid_adjust_result:
        content_rows.append([{"tag": "text", "text": " "}])
        content_rows.append([{"tag": "text", "text": "── 自动调价 ──"}])
        reason = bid_adjust_result.get("reason", "")
        if reason:
            content_rows.append([{"tag": "text", "text": f"⚙️ {reason}"}])
        if bid_adjust_result["ok"]:
            content_rows.append([{"tag": "text", "text":
                f"出价调整：{bid_adjust_result['old_bid']}元 → {bid_adjust_result['new_bid']}元"}])
        else:
            content_rows.append([{"tag": "text", "text":
                f"⚠️ 调价失败：{bid_adjust_result.get('msg','')}"}])

    post_content = {
        "zh_cn": {
            "title": f"📊 美团半小时报告 · {ts}",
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
            print("✅ 飞书合并消息发送成功")
        else:
            print(f"⚠️  飞书发送失败: {result}", file=sys.stderr)
    except Exception as e:
        print(f"⚠️  飞书发送异常: {e}", file=sys.stderr)


# ── 主流程 ────────────────────────────────────────────────────────────────────

async def main():
    now    = datetime.now()
    ts_str = now.strftime("%Y-%m-%d %H:%M")

    # 限制采集时间：9:00-23:00
    hour = now.hour
    if hour < 9 or hour >= 23:
        print(f"⏸️  [{ts_str}] 当前时间不在采集窗口（9:00-23:00），跳过本次采集")
        return

    traffic_mod = _import_traffic()
    promo_mod   = _import_promo()

    slot   = traffic_mod.current_slot(now)
    p_slot = traffic_mod.prev_slot(slot)

    print(f"🚀 [{ts_str}] 开始采集流量 + 推广数据... (槽: {slot})")

    # 顺序采集（两个浏览器并发会竞争事件循环，导致接口超时）
    print("  📡 采集流量数据...")
    traffic_result = None
    for attempt in range(3):
        try:
            traffic_result = await traffic_mod.fetch_funnel_total()
        except Exception as e:
            print(f"⚠️  流量采集异常: {e}", file=sys.stderr)
            traffic_result = None
        if traffic_result and traffic_result.get("poi_view_uv") is not None:
            break
        if attempt < 2:
            print(f"  🔄 流量数据不完整，第 {attempt+2} 次重试...")
            await asyncio.sleep(3)

    print("  📡 采集推广数据...")
    promo_result = None
    for attempt in range(3):
        try:
            promo_result = await promo_mod.fetch_promo_total()
        except Exception as e:
            print(f"⚠️  推广采集异常: {e}", file=sys.stderr)
            promo_result = None
        if promo_result and promo_result.get("ad_cost") is not None:
            break
        if attempt < 2:
            print(f"  🔄 推广数据不完整，第 {attempt+2} 次重试...")
            await asyncio.sleep(3)

    today_str = now.strftime("%Y-%m-%d")

    # ── 流量增量 ──
    traffic_current = traffic_result
    traffic_delta   = None
    traffic_prev_ts = None
    if traffic_current:
        t_slots = traffic_mod.load_slots()
        t_prev  = t_slots.get(p_slot)
        traffic_prev_ts = p_slot if t_prev else None
        if t_prev is None and traffic_mod.LOG_FILE.exists():
            best_ts = None
            best_m  = None
            with traffic_mod.LOG_FILE.open(encoding="utf-8") as lf:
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
                                best_m  = rec["metrics"]
                    except Exception:
                        pass
            if best_m:
                t_prev          = best_m
                traffic_prev_ts = best_ts
        traffic_delta = traffic_mod.calc_increment(traffic_current, t_prev)
        traffic_mod.print_report(slot, traffic_current, traffic_delta, traffic_prev_ts)
        with traffic_mod.LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": slot, "date": today_str,
                "metrics": traffic_current, "delta": traffic_delta, "prev_ts": traffic_prev_ts,
            }, ensure_ascii=False) + "\n")
        traffic_mod.save_slot(slot, traffic_current)
        data_store.append_row("流量数据", data_store.build_traffic_row(
            slot, today_str, traffic_current, traffic_delta, traffic_prev_ts))
        print(f"💾 流量槽 {slot} 已记录")

    # ── 推广增量 ──
    promo_current = promo_result
    promo_delta   = None
    promo_prev_ts = None
    if promo_current:
        p_slots = promo_mod.load_slots()
        p_prev  = p_slots.get(p_slot)
        promo_prev_ts = p_slot if p_prev else None
        if p_prev is None and promo_mod.LOG_FILE.exists():
            best_ts = None
            best_m  = None
            with promo_mod.LOG_FILE.open(encoding="utf-8") as lf:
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
                                best_m  = rec["metrics"]
                    except Exception:
                        pass
            if best_m:
                p_prev        = best_m
                promo_prev_ts = best_ts
        promo_delta = promo_mod.calc_increment(promo_current, p_prev)

        # 计算单均成本（需要流量数据中的下单人数）
        if traffic_current and promo_current:
            ord_uv_cur = traffic_current.get("poi_ord_uv")
            ad_cost_cur = promo_current.get("ad_cost")
            if ord_uv_cur is not None and ad_cost_cur is not None:
                if ord_uv_cur > 0:
                    promo_current["ad_order_roi"] = round(ad_cost_cur / ord_uv_cur, 2)
                else:
                    promo_current["ad_order_roi"] = 0
            else:
                promo_current["ad_order_roi"] = 0

            # 计算单均成本的累计增量
            if p_prev and p_prev.get("ad_order_roi") is not None and promo_current.get("ad_order_roi") is not None:
                promo_delta["ad_order_roi"] = round(promo_current["ad_order_roi"] - p_prev["ad_order_roi"], 2)
            else:
                promo_delta["ad_order_roi"] = promo_current.get("ad_order_roi")

        promo_mod.print_report(slot, promo_current, promo_delta, promo_prev_ts)
        with promo_mod.LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": slot, "date": today_str,
                "metrics": promo_current, "delta": promo_delta, "prev_ts": promo_prev_ts,
            }, ensure_ascii=False) + "\n")
        promo_mod.save_slot(slot, promo_current)
        data_store.append_row("推广数据", data_store.build_promo_row(
            slot, today_str, promo_current, promo_delta, promo_prev_ts))
        print(f"💾 推广槽 {slot} 已记录")

    # ── 自动调价（基于时段指标）──
    # 加价 +0.1: 时段进店下单率 ≥30% 且 时段进店用户数 ≥3 且 时段单均成本 <3
    # 加价 +0.1（兜底）: 时段下单数 ≥1 且 时段推广花费 ==0（有单但没投到广告）
    # 降价 -0.1: 时段进店下单率 <30% 或 (无订单 且 时段推广花费 >3) 或 时段单均成本 ≥3.5
    bid_adjust_result = None
    if promo_delta and promo_current and traffic_delta:
        enter_d = traffic_delta.get("poi_enter_uv")
        ord_d   = traffic_delta.get("poi_ord_uv")
        cost_d  = promo_delta.get("ad_cost")
        cur_bid = promo_current.get("ad_bid")

        # 时段进店下单率
        if enter_d is not None and ord_d is not None and enter_d > 0:
            period_ord_rate = ord_d / enter_d * 100
        else:
            period_ord_rate = None

        # 时段单均成本（无订单时为 None）
        if cost_d is not None and ord_d is not None and ord_d > 0:
            period_cpo = cost_d / ord_d
        else:
            period_cpo = None

        no_order = (ord_d == 0)

        up_cond_main = (
            period_ord_rate is not None and period_ord_rate >= 30
            and enter_d is not None and enter_d >= 3
            and period_cpo is not None and period_cpo < 3
        )
        up_cond_fallback = (
            ord_d is not None and ord_d >= 1
            and cost_d is not None and cost_d == 0
        )
        down_cond = (
            (period_ord_rate is not None and period_ord_rate < 30)
            or (no_order and cost_d is not None and cost_d > 3)
            or (period_cpo is not None and period_cpo >= 3.5)
        )

        delta_bid = 0.0
        reason = ""
        if up_cond_main:
            delta_bid = 0.1
            reason = f"加价：下单率{period_ord_rate:.1f}% 进店{enter_d} 单均{period_cpo:.2f}元"
        elif up_cond_fallback:
            delta_bid = 0.1
            reason = f"加价（兜底）：下单{ord_d}单 推广花费0元"
        elif down_cond:
            delta_bid = -0.1
            if period_ord_rate is not None and period_ord_rate < 30:
                reason = f"降价：下单率{period_ord_rate:.1f}%<30%"
            elif no_order and cost_d is not None and cost_d > 3:
                reason = f"降价：无订单且推广花费{cost_d:.2f}元>3"
            elif period_cpo is not None and period_cpo >= 3.5:
                reason = f"降价：单均成本{period_cpo:.2f}元≥3.5"

        if delta_bid != 0 and isinstance(cur_bid, (int, float)):
            target_bid = round(cur_bid + delta_bid, 2)
            print(f"  ⚙️  {reason}，{cur_bid:.2f}→{target_bid:.2f}元")
            bid_adjust_result = await adjust_bid(f"{target_bid:.2f}")
            bid_adjust_result["reason"] = reason
        else:
            if period_ord_rate is not None:
                print(f"  📊 时段下单率 {period_ord_rate:.1f}%　进店 {enter_d}　单均 "
                      f"{period_cpo if period_cpo is None else round(period_cpo, 2)}　花费 {cost_d}（无调整）")

    # ── 合并飞书推送 ──
    send_merged_feishu(
        ts_str,
        traffic_current, traffic_delta, traffic_prev_ts,
        promo_current,   promo_delta,   promo_prev_ts,
        bid_adjust_result=bid_adjust_result,
    )


if __name__ == "__main__":
    asyncio.run(main())
