"""Typed Agent configurations and reproducible operating decisions (no I/O)."""
from copy import deepcopy
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import math
import re
from backend.app.domain import DomainError

MIN_PROMOTION_BID = 0.5

REPORTS = ('traffic_halfhour', 'business_daily', 'inventory_daily', 'promotion_action')
DEFAULTS = {
    'analyst': {'note': '', 'enabled': False, 'interval_minutes': 30, 'products_time': '23:30', 'daily_time': '23:55'},
    'manager': {'note': '', 'enabled': False, 'subscriptions': list(REPORTS),
                'broadcast_start':'00:00','broadcast_end':'00:00'},
    'bidder': {'note': '', 'enabled': False, 'mode': 'suggest', 'plan_id': '', 'base_bid': 1.0,
               'min_bid': MIN_PROMOTION_BID, 'max_bid': 5.0, 'step': 0.1, 'max_cpc': 2.0,
               'min_clicks': 20, 'target_clicks': 30, 'cooldown_minutes': 60,
               'daily_limit': 6, 'max_age_minutes': 40, 'daily_budget': 100.0,
               'store_budget_cap': 100.0, 'budget_time': '00:00', 'targeting': [],
               'conversion_rate': 30.0, 'min_enter_users': 3, 'increase_cpo': 3.0,
               'decrease_cpo': 3.5, 'no_order_spend': 3.0,'auto_budget':False},
}

def valid_number(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def at_platform_bid_floor(decision):
    before,target=decision.get('before'),decision.get('target')
    return (decision.get('operation')=='decrease' and valid_number(before) and valid_number(target)
            and 0<before<=MIN_PROMOTION_BID and target<before)


def configuration(kind, value):
    if kind not in DEFAULTS:
        from backend.app.domain import config_value
        return config_value(value)
    def invalid(message):
        raise DomainError('INVALID_AGENT_CONFIG', message, 422)
    if not isinstance(value, dict) or set(value) - set(DEFAULTS[kind]):
        invalid('配置字段不属于此 Agent')
    cfg = dict(deepcopy(DEFAULTS[kind]), **value)
    if not isinstance(cfg['note'], str) or len(cfg['note']) > 2000 or type(cfg['enabled']) is not bool:
        invalid('备注或启用状态格式错误')
    for key in ('products_time', 'daily_time', 'budget_time','broadcast_start','broadcast_end'):
        if key in cfg and (not isinstance(cfg[key], str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', cfg[key])):
            invalid('计划时间须为 HH:MM')
    if kind == 'analyst' and (type(cfg['interval_minutes']) is not int or cfg['interval_minutes'] != 30):
        invalid('流量采集周期固定为 30 分钟')
    if kind == 'manager':
        v = cfg['subscriptions']
        if not isinstance(v, list) or not all(isinstance(x, str) and x in REPORTS for x in v) or len(v) != len(set(v)):
            invalid('播报类型错误或重复')
    if kind == 'bidder':
        if cfg['mode'] not in ('suggest', 'confirm', 'auto'):
            invalid('执行模式错误')
        if not isinstance(cfg['plan_id'], str) or not re.fullmatch(r'[\w-]{0,128}', cfg['plan_id']):
            invalid('推广计划编号无效')
        for key in ('base_bid', 'min_bid', 'max_bid', 'step', 'max_cpc', 'daily_budget', 'store_budget_cap'):
            if not valid_number(cfg[key]) or not 0 < cfg[key] <= 1000000 or abs(cfg[key]*100-round(cfg[key]*100)) > 1e-6:
                invalid('金额必须为正数且最多两位小数')
        for key in ('min_clicks', 'target_clicks', 'cooldown_minutes', 'daily_limit', 'max_age_minutes'):
            if type(cfg[key]) is not int or not 1 <= cfg[key] <= 10000:
                invalid('样本、冷却和次数必须为正整数')
        if not cfg['min_bid'] <= cfg['base_bid'] <= cfg['max_bid']:
            invalid('推广出价须介于最低与最高出价之间')
        if not valid_number(cfg['conversion_rate']) or not 0 <= cfg['conversion_rate'] <= 100:
            invalid('进店转化率须为 0–100 的百分数')
        if type(cfg['min_enter_users']) is not int or not 1 <= cfg['min_enter_users'] <= 1000000:
            invalid('进店用户数须为正整数')
        for key in ('increase_cpo','decrease_cpo','no_order_spend'):
            if not valid_number(cfg[key]) or not 0 < cfg[key] <= 1000000 or abs(cfg[key]*100-round(cfg[key]*100)) > 1e-6:
                invalid('成本阈值必须为正数且最多两位小数')
        if cfg['increase_cpo'] > cfg['decrease_cpo']:
            invalid('加价单均成本阈值不能高于降价阈值')
        if not isinstance(cfg['targeting'], list) or len(cfg['targeting']) > 30:
            invalid('定向配置最多 30 项')
        for item in cfg['targeting']:
            if not isinstance(item, dict) or set(item) != {'type', 'value', 'premium'}:
                invalid('定向需要类型、对象及加价金额')
            if item['type'] not in ('product', 'audience', 'region', 'time') or not isinstance(item['value'], str) or not 1 <= len(item['value']) <= 200:
                invalid('定向类型或对象错误')
            if not valid_number(item['premium']) or not 0 <= item['premium'] <= cfg['max_bid']:
                invalid('定向加价超出范围')
        if type(cfg['auto_budget']) is not bool:invalid('每日预算自动执行开关格式错误')
    return cfg


def in_broadcast_window(config,at,tz):
    """Start inclusive, end exclusive; equal times mean all day; overnight supported."""
    cfg=configuration('manager',config)
    start,end=cfg['broadcast_start'],cfg['broadcast_end']
    local=at.astimezone(ZoneInfo(tz)).strftime('%H:%M')
    return start==end or (start<=local<end if start<end else local>=start or local<end)


def slot_at(now, tz):
    local = now.astimezone(ZoneInfo(tz))
    return local.replace(minute=local.minute//30*30, second=0, microsecond=0)


def comparison(current, baseline):
    if not valid_number(current) or not valid_number(baseline):
        return {'baseline': baseline, 'difference': None, 'percent': None, 'reason': 'missing_baseline'}
    return {'baseline': baseline, 'difference': round(current-baseline, 4),
            'percent': round((current-baseline)/baseline*100, 2) if baseline else None,
            'reason': None if baseline else 'zero_baseline'}


def traffic_report(records, end, tz):
    from backend.app.halfhour import HalfhourSeries
    return HalfhourSeries(records,tz).report(end)


def bid_decision(cfg, report, now, last_action=None, daily_count=0):
    promo = report.get('datasets', {}).get('promo', {})
    traffic = report.get('datasets', {}).get('traffic', {})
    result = {'operation': 'hold', 'reason': 'insufficient_data', 'plan_id': cfg['plan_id']}
    if any(ds.get('status') != 'ready' for ds in (traffic,promo)): return result
    for ds in (traffic,promo):
        age = (now-datetime.fromisoformat(ds['collected_at'])).total_seconds()
        if not 0 <= age <= cfg['max_age_minutes']*60: return dict(result, reason='stale_data')
    if daily_count >= cfg['daily_limit']: return dict(result, reason='daily_limit')
    if last_action and (now-last_action).total_seconds() < cfg['cooldown_minutes']*60: return dict(result, reason='cooldown')
    interval, metrics = promo.get('interval', {}), promo.get('metrics', {})
    flow=traffic.get('interval',{})
    enters,orders,cost=flow.get('poi_enter_uv'),flow.get('poi_ord_uv'),interval.get('ad_cost')
    bid = metrics.get('ad_bid', {}).get('value')
    spend = metrics.get('ad_cost', {}).get('value')
    if any(not valid_number(v) or v<0 for v in (enters,orders,cost,bid,spend)): return result
    # The report leaves this field missing when traffic/promotion windows do not align.
    if interval.get('ad_order_roi') is None:
        from backend.app.window_evidence import window_evidence
        return dict(result,reason='window_mismatch',window_evidence=window_evidence(report.get('datasets',{})))
    if not cfg['min_bid']<=bid<=cfg['max_bid']:return dict(result,reason='bid_outside_bounds')
    if spend >= cfg['daily_budget']: return dict(result, reason='budget_reached')
    conversion=orders/enters*100 if enters else None
    cpo=cost/orders if orders else None
    direction=0;reason='within_target'
    # Same ordering and strict/inclusive boundaries as collect_all.py.
    if conversion is not None and conversion>=cfg['conversion_rate'] and enters>=cfg['min_enter_users'] and cpo is not None and cpo<cfg['increase_cpo']:
        direction=1;reason='conversion_and_cost_good'
    elif orders>=1 and cost==0:
        direction=1;reason='orders_without_spend'
    elif conversion is not None and conversion<cfg['conversion_rate']:
        direction=-1;reason='conversion_below_target'
    elif orders==0 and cost>cfg['no_order_spend']:
        direction=-1;reason='spend_without_orders'
    elif cpo is not None and cpo>=cfg['decrease_cpo']:
        direction=-1;reason='order_cost_above_limit'
    # Existing saved configs can still contain the former 0.1 minimum.
    # The platform floor always wins; a hold must never become an increase.
    minimum=max(MIN_PROMOTION_BID,cfg['min_bid'])
    target = round(min(cfg['max_bid'], max(minimum, bid+direction*cfg['step'])), 2) if direction else bid
    if direction<0 and bid<=MIN_PROMOTION_BID:
        target=bid;reason='platform_min_bid'
    elif direction and target==bid:reason='bid_limit'
    condition=None
    if reason=='conversion_below_target':condition=f"进店转化率 {conversion:.2f}% < {cfg['conversion_rate']:g}%"
    elif reason=='conversion_and_cost_good':condition=f"转化率 {conversion:.2f}% ≥ {cfg['conversion_rate']:g}%、进店 {enters:g} ≥ {cfg['min_enter_users']:g} 人、单均成本 {cpo:.2f} < {cfg['increase_cpo']:g} 元"
    elif reason=='orders_without_spend':condition=f"时段下单 {orders:g} 人，推广花费为 0"
    elif reason=='spend_without_orders':condition=f"时段无订单，推广花费 {cost:.2f} > {cfg['no_order_spend']:g} 元"
    elif reason=='order_cost_above_limit':condition=f"时段单均成本 {cpo:.2f} ≥ {cfg['decrease_cpo']:g} 元"
    return dict(result, operation='decrease' if target < bid else 'increase' if target > bid else 'hold',
                reason=reason,before=bid,target=target,
                **({'condition':condition} if condition else {}),
                evidence={'enters':enters,'orders':orders,'conversion_rate':round(conversion,4) if conversion is not None else None,
                          'period_cost':cost,'period_order_cost':round(cpo,4) if cpo is not None else None,'spend':spend})
