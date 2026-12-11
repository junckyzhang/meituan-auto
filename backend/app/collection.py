"""Validated merchant snapshots; no browser creation or merchant writes."""
from datetime import datetime, timezone
import math
import re

from backend.app.domain import DomainError

TRAFFIC_KEYS = {"poi_view_uv", "poi_enter_uv", "poi_ord_uv", "poi_view_enter_rate", "poi_enter_ord_rate", "poi_view_ord_rate"}
PROMO_KEYS = {"ad_cost", "ad_show", "ad_click", "ad_click_rate", "ad_bid", "ad_orient_product",
              "ad_orient_other", "ad_cost_per_click", "ad_final_bid_range", "ad_order_roi"}
COLLECTIONS = {"agent.collect_traffic": "traffic", "agent.collect_promo": "promo", "agent.collect_products": "products", "agent.collect_orders": "orders"}
AGENT_COLLECTIONS = {"manager": ["traffic", "promo"], "analyst": ["traffic", "promo", "products", "orders"], "bidder": ["promo"]}
PARTS = {"traffic": {"funnel"}, "promo": {"today", "plans", "orient"}, "products": {"products"}, "orders": {"orders"}}
IDENTITY_STAGES = {'profile', 'page', 'response', 'identity', 'metrics'}


def collection_failure(value):
    """Persist only bounded retry metadata, never raw merchant responses or URLs."""
    if not isinstance(value, dict) or set(value) != {'attempts', 'wait_seconds', 'cause_code'}:
        return None
    attempts,wait=value['attempts'],value['wait_seconds']
    if type(attempts) is not int or attempts not in (1,2,3):
        return None
    # New schedules carry each completed attempt's limit; retain old receipts.
    if isinstance(wait,list):
        if any(type(n) is not int for n in wait) or wait not in ([40,50,60][:attempts], [40,40,30][:attempts]):
            return None
    elif type(wait) is not int or attempts not in {30:(1,2,3),60:(1,2)}.get(wait,()):
        return None
    if not isinstance(value['cause_code'], str) or not re.fullmatch(r'[A-Z_]{1,64}', value['cause_code']):
        return None
    return dict(value)


def identity_diagnostic(value, expected_store_id=None):
    """Whitelist only identity fields; never persist raw URLs or merchant bodies."""
    if not isinstance(value, dict) or set(value) != {'expected_store_id', 'part', 'candidates'}:
        return None
    expected = value['expected_store_id']
    if not isinstance(expected, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', expected):
        return None
    if expected_store_id is not None and expected != expected_store_id:
        return None
    if not isinstance(value['part'], str) or value['part'] not in set().union(*PARTS.values(), {'header'}):
        return None
    candidates = value['candidates']
    if not isinstance(candidates, list) or len(candidates) > 16:
        return None
    clean = []
    for item in candidates:
        if not isinstance(item, dict) or set(item) != {'source', 'field', 'value'}:
            return None
        if not isinstance(item['source'], str) or item['source'] not in {'query', 'request', 'response', 'response_data', 'page_header'}:
            return None
        if not isinstance(item['field'], str) or item['field'] not in {'poiId', 'poi_id', 'wmPoiId', 'wm_poi_id', 'store_id'}:
            return None
        if (value['part'] == 'header') != (item['source'] == 'page_header') or (item['source'] == 'page_header') != (item['field'] == 'store_id'):
            return None
        if not isinstance(item['value'], str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', item['value']):
            return None
        clean.append(dict(item))
    return {'expected_store_id': expected, 'part': value['part'], 'candidates': clean}


def validate_identity_evidence(value, expected_store_id, dataset=None, now=None, method="page_header"):
    """Fresh displayed store ID from this operation's selected page header."""
    def invalid():
        raise DomainError('INVALID_IDENTITY_EVIDENCE', '缺少本次页面右上角门店 ID 的有效核验记录', 422)
    if not isinstance(value, dict) or set(value) != {'method', 'observed_store_id', 'observed_at', 'parts'}:
        invalid()
    accepted_methods = {method}
    if dataset in PARTS and method == 'page_header':
        accepted_methods.add('profile_binding')
    if not isinstance(value['method'], str) or value['method'] not in accepted_methods or not expected_store_id or value['observed_store_id'] != expected_store_id:
        invalid()
    if method == 'store_details' and not re.fullmatch(r'[0-9]{1,128}', expected_store_id):
        invalid()
    try:
        at = datetime.fromisoformat(value['observed_at'])
        if at.tzinfo is None or abs(((now or datetime.now(timezone.utc))-at).total_seconds()) > 300:
            invalid()
    except (TypeError, ValueError):
        invalid()
    parts = value['parts']
    allowed = PARTS[dataset] if dataset else set().union(*PARTS.values())
    if (not isinstance(parts, list) or not all(isinstance(p, str) for p in parts)
            or len(set(parts)) != len(parts) or not set(parts) <= allowed):
        invalid()
    if dataset and ({'traffic':'funnel','promo':'today','products':'products','orders':'orders'}[dataset]) not in parts:
        invalid()
    if not dataset and parts:
        invalid()
    return dict(value)


def valid_number(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and 0 <= value <= 1e15


def validate_snapshot(value, dataset, expected_store_id, now=None):
    def invalid():
        raise DomainError("INVALID_COLLECTION", "采集结果格式或门店证据无效", 422)
    if not isinstance(value, dict) or set(value) != {"dataset", "observed_store_id", "collected_at", "metrics", "parts"}:
        invalid()
    if dataset not in PARTS or value["dataset"] != dataset or not expected_store_id or value["observed_store_id"] != expected_store_id:
        invalid()
    try:
        observed_at = datetime.fromisoformat(value["collected_at"])
        if observed_at.tzinfo is None or abs(((now or datetime.now(timezone.utc))-observed_at).total_seconds()) > 600:
            invalid()
    except (ValueError, TypeError):
        invalid()
    parts = value["parts"]
    if not isinstance(parts, list) or not parts or not all(isinstance(p,str) for p in parts) or len(set(parts)) != len(parts) or not set(parts) <= PARTS[dataset]:
        invalid()
    if ({"traffic":"funnel","promo":"today","products":"products","orders":"orders"}[dataset]) not in parts:
        invalid()
    if dataset == "orders":
        from backend.app.orders import validate_orders
        return validate_orders(value)
    if dataset == "products":
        if set(parts) != {'products'}: invalid()
        return validate_products(value, invalid)
    metrics = value["metrics"]
    allowed = TRAFFIC_KEYS if dataset == "traffic" else PROMO_KEYS
    if not isinstance(metrics, dict) or not metrics or set(metrics)-allowed:
        invalid()
    for key, metric in metrics.items():
        if metric is None:
            continue
        if key == "ad_final_bid_range":
            import re
            if not isinstance(metric,str) or not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,2})?-[0-9]{1,12}(?:\.[0-9]{1,2})?",metric):
                invalid()
        elif not valid_number(metric):
            invalid()
    required = {"poi_view_uv", "poi_enter_uv", "poi_ord_uv"} if dataset == "traffic" else {"ad_cost", "ad_show", "ad_click"}
    if not all(valid_number(metrics.get(key)) for key in required):
        invalid()
    return dict(value, quality="complete" if set(parts)==PARTS[dataset] else "partial")


def validate_products(value, invalid):
    metrics=value['metrics']
    if not isinstance(metrics,dict) or set(metrics)!={'products','total','pages','expected_pages'}: invalid()
    products=metrics['products']
    if not isinstance(products,list) or len(products)>10000: invalid()
    for key in ('total','pages','expected_pages'):
        if type(metrics[key]) is not int or not 0 <= metrics[key] <= 100000: invalid()
    if metrics['pages']<1 or metrics['expected_pages']<metrics['pages'] or metrics['total']<len(products): invalid()
    seen=set()
    for p in products:
        if not isinstance(p,dict) or set(p)!={'sku_id','name','month_sale','stock'}: invalid()
        if not isinstance(p['sku_id'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',p['sku_id']) or p['sku_id'] in seen: invalid()
        seen.add(p['sku_id'])
        if not isinstance(p['name'],str) or not 1<=len(p['name'])<=500: invalid()
        if any(p[k] is not None and not valid_number(p[k]) for k in ('month_sale','stock')): invalid()
    complete=metrics['pages']==metrics['expected_pages'] and len(products)==metrics['total']
    return dict(value,quality='complete' if complete else 'partial')
