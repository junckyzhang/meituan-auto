"""Short collection failure messages shared by stored reports and broadcasts."""
from backend.app.collection import collection_failure


def report_errors(commands):
    errors = []
    for command in commands:
        if command.get('status') not in {'failed', 'cancelled'}:
            continue
        dataset = command.get('dataset')
        if dataset not in {'traffic', 'promo', 'products', 'orders'}:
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
        'ORDER_PAGE_NOT_READY': '订单页面未能加载完成',
        'ORDER_FRAME_UNAVAILABLE': '未找到可访问的订单页面或内嵌页面',
        'ORDER_FILTER_UNAVAILABLE': '订单页面未识别到下单时间或订单状态筛选项',
        'ORDER_FILTER_UNCONFIRMED': '订单筛选结果未能确认',
        'ORDER_LIST_INCOMPLETE': '订单列表或取消列表未完整采集',
        'ORDER_NEXT_ORDER_TIMEOUT': '等待 5 秒仍未识别到下一单编号',
        'ORDER_DIALOG_CLOSE_FAILED': '订单收入明细弹窗未关闭',
        'ORDER_CARD_UNAVAILABLE': '当前订单卡片未找到',
        'ORDER_ADDRESS_UNAVAILABLE': '第一轮采集前，顾客地址未展开',
        'ORDER_INCOME_EXPAND_FAILED': '第一轮采集前，商品及预计收入未展开完成',
        'ORDER_INCOME_DIALOG_LOST': '已打开本单收入明细，读取过程中弹窗消失',
        'ORDER_INCOME_REOPEN_FAILED': '首次已点击，恢复时未能重新打开本单收入明细',
        'ORDER_PROGRESS_REJECTED': '工作台拒绝本单进度，请检查任务状态与数据格式',
        'ORDER_PROGRESS_ACCESS_DENIED': '连接账号无权写入本单进度',
        'ORDER_PROGRESS_TOO_LARGE': '本单进度超过工作台请求上限',
        'ORDER_PROGRESS_BACKUP_FAILED': '本单进度写入工作台和本机备份均失败，请检查磁盘及目录权限',
        'ORDER_PROGRESS_BRIDGE_REJECTED': '连接程序拒绝进度请求，请检查连接程序版本与当前任务',
        'ORDER_CHECKPOINT_FAILED': '本单采集进度未能写入工作台',
        'ORDER_INCOME_LINK_UNAVAILABLE': '第二轮采集时，未找到可点击的“点这看明细”',
        'ORDER_INCOME_DIALOG_NOT_OPEN': '已点击“点这看明细”，收入明细浮层未打开',
        'ORDER_INCOME_DIALOG_MISMATCH': '收入明细浮层序号与当前订单不一致',
        'ORDER_INCOME_CONTENT_UNAVAILABLE': '收入明细浮层已打开，费用正文未加载完成',
        'ORDER_LIST_UNRECOGNIZED': '筛选后未识别到订单卡片或明确的空列表',
        'ORDER_LIST_STALLED': '滚动或翻页后未读取到新订单，尚未确认列表结束',
        'ORDER_PAGE_REPEATED': '翻页后读到了前页重复的订单',
        'ORDER_SEQUENCE_GAP': '已读到末尾订单，但中间订单序号有缺失',
        'ORDER_COUNT_MISMATCH': '已采集订单数量与页面总数不一致',
        'ORDER_CANCELLED_MISMATCH': '取消列表中有订单未出现在已采集的全部订单中',
        'DESKTOP_PAGE_SCRIPT_FAILED': '无法读取页面内容',
    }
    code = error.get('cause_code') or error['code']
    reason = reasons.get(code, '未取得有效数据（'+code+'）')
    attempts,wait = error.get('attempts'),error.get('wait_seconds')
    retry = ''
    if isinstance(wait,list) and collection_failure({'attempts':attempts,'wait_seconds':wait,'cause_code':code}):
        retry = '依次等待'+ '/'.join(str(seconds) for seconds in wait)+'秒'+(f'，刷新重试{attempts-1}次' if attempts>1 else '')+'后，仍'
    elif wait == 30 and attempts in (1,2,3):
        retry = f'等待{attempts}轮、每轮30秒'+(f'，刷新重试{attempts-1}次' if attempts>1 else '')+'后，仍'
    elif attempts == 2 and wait == 60:
        retry = '等待60秒并刷新后再等待60秒，仍'
    label = {'traffic': '全店流量', 'promo': '推广数据', 'products': '商品数据', 'orders': '订单数据'}[dataset]
    return f'⚠️ {label}采集失败：{retry}{reason}。'
