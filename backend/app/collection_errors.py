"""Short collection failure messages shared by stored reports and broadcasts."""
from backend.app.collection import collection_failure


def report_errors(commands):
    errors = []
    for command in commands:
        if command.get('status') not in {'failed', 'cancelled'}:
            continue
        dataset = command.get('dataset')
        if dataset not in {'traffic', 'promo', 'products'}:
            continue
        result = command.get('result') or {}
        error = {'dataset': dataset, 'code': command.get('error_code') or result.get('error_code') or 'COLLECTION_TIMEOUT'}
        failure = collection_failure(result.get('collection_failure'))
        if failure:
            error.update(failure)
        errors.append(error)
    return errors


def failure_line(content, dataset):
    error = next((e for e in content.get('collection_errors', []) if e.get('dataset') == dataset), None)
    if not error:
        return None
    reasons = {
        'DESKTOP_PAGE_LOAD_TIMEOUT': '页面未能加载完成',
        'MERCHANT_ROUTE_NOT_FOUND': '平台页面路由异常',
        'MERCHANT_HTTP_ERROR': '数据接口请求失败',
        'MERCHANT_RESPONSE_INVALID': '数据接口返回格式异常',
        'TRAFFIC_METRIC_MISSING': '流量指标返回不完整',
        'TRAFFIC_METRIC_INVALID': '流量指标格式异常',
        'INVALID_COLLECTION': '采集指标缺失或无效',
        'RESPONSE_IDENTITY_STALE': '仅收到缓存数据，未取得新数据',
        'PAGE_STORE_ID_MISSING': '页面尚未显示门店 ID',
        'PAGE_STORE_REGION_NOT_FOUND': '页面尚未显示门店 ID',
        'PAGE_STORE_READ_FAILED': '无法读取页面门店信息',
        'STORE_MISMATCH': '当前页面门店与绑定门店不一致',
        'PAGE_STORE_CHANGED': '采集过程中页面门店发生变化',
        'PAGE_STORE_ID_AMBIGUOUS': '页面门店身份无法确认',
        'LOGIN_REQUIRED': '门店登录已失效',
        'SOURCE_LOGIN_REQUIRED': '门店登录已失效',
        'DESKTOP_OPERATION_TIMEOUT': '浏览器任务超时',
        'DESKTOP_DEBUGGER_UNAVAILABLE': '浏览器连接已断开',
        'BROWSER_OFFLINE': '浏览器连接程序离线',
        'BROWSER_LEASE_EXPIRED': '浏览器任务已过期',
        'COLLECTION_TIMEOUT': '未收到有效采集数据',
    }
    code = error.get('cause_code') or error['code']
    reason = reasons.get(code, '未取得有效数据（'+code+'）')
    attempts,wait = error.get('attempts'),error.get('wait_seconds')
    retry = ''
    if wait == 30 and attempts in (1,2,3):
        retry = f'等待{attempts}轮、每轮30秒'+(f'，刷新重试{attempts-1}次' if attempts>1 else '')+'后，仍'
    elif attempts == 2 and wait == 60:
        retry = '等待60秒并刷新后再等待60秒，仍'
    label = {'traffic': '全店流量', 'promo': '推广数据', 'products': '商品数据'}[dataset]
    return f'⚠️ {label}采集失败：{retry}{reason}。'
