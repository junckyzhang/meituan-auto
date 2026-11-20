"""Short actual bid outcomes for history and broadcasts; no proposed prices."""
REASONS={'conversion_and_cost_good':'转化率、进店人数和单均成本达到加价条件',
 'orders_without_spend':'有订单且时段推广花费为 0','conversion_below_target':'进店转化率低于阈值',
 'spend_without_orders':'无订单且推广花费超限','order_cost_above_limit':'时段单均成本达到降价阈值',
 'cpc_above_limit':'人均进店成本超限','traffic_below_target':'时段进店人数不足',
 'window_mismatch':'流量与推广窗口未对齐','insufficient_data':'采集数据不足','stale_data':'采集数据已过期',
 'bid_outside_bounds':'当前出价超出策略范围','budget_reached':'已达每日预算','cooldown':'调价冷却中',
 'daily_limit':'已达每日调价次数上限','bid_limit':'已达出价边界'}
ERRORS={'PROMOTION_FRAME_NOT_FOUND':'未找到推广操作页面','PROMOTION_FIELD_NOT_FOUND':'未找到推广金额设置',
 'PROMOTION_EDIT_UNAVAILABLE':'未找到金额右侧修改入口','PROMOTION_TAB_UNAVAILABLE':'未找到曝光进店页面',
 'PROMOTION_ENTRY_AMBIGUOUS':'存在多个推广设置入口','PROMOTION_DIALOG_NOT_FOUND':'未识别到对应修改浮窗',
 'PROMOTION_DIALOG_AMBIGUOUS':'存在多个修改窗口','PROMOTION_INPUT_AMBIGUOUS':'无法确定金额输入框',
 'PROMOTION_AMOUNT_INVALID':'页面金额无法识别','PROMOTION_INPUT_MISMATCH':'页面金额未更新到目标值',
 'PROMOTION_AMOUNT_OUT_OF_RANGE':'目标金额超出页面允许范围','PROMOTION_STEPPER_UNAVAILABLE':'未找到金额加减按钮',
 'PROMOTION_SAVE_AMBIGUOUS':'无法确定保存按钮',
 'BROWSER_NOT_CLAIMED':'浏览器未在时限内领取调价任务',
 'PROMOTION_DISPATCH_TIMEOUT':'调价任务未能在时限内派发',
 'PROMOTION_SAVE_FAILED':'页面保存失败','PROMOTION_VALUE_CHANGED':'页面出价已变化',
 'PROMOTION_RESULT_UNKNOWN':'保存结果待核实，请读取当前推广设置','PROMOTION_READBACK_TIMEOUT':'保存后读取结果超时',
 'PROMOTION_DECISION_EXPIRED':'调价建议已过期','PROMOTION_RECHECK_REQUIRED':'上次保存结果待核实',
 'LOGIN_REQUIRED':'美团登录已失效','CONFIG_CHANGED':'策略配置已变化',
 'DESKTOP_OPERATION_TIMEOUT':'浏览器操作超时','BROWSER_EXECUTION_TIMEOUT':'执行超时',
 'BROWSER_WORKER_UPDATE_REQUIRED':'本机连接程序需要更新','DESKTOP_EXTENSION_UPDATE_REQUIRED':'浏览器扩展需要更新'}

def bid_summary(action):
    status=action.get('execution_status');error=action.get('execution_error')
    if error=='PROMOTION_RESULT_UNKNOWN' or status=='unknown':
        return ['调价结果待核实：未确认保存结果。']
    if status in ('failed','cancelled'):
        return ['调价失败：'+ERRORS.get(error,error or '执行未完成')]
    operation=action.get('operation');reason=action.get('reason')
    if operation=='hold':
        if reason=='platform_min_bid':return ['本次未调价：已达平台最低出价 0.50 元']
        if reason in ('within_target','bid_limit','budget_reached','cooldown','daily_limit'):
            return ['投放无异常']
        return ['暂不调价：'+REASONS.get(reason,'等待评估')]
    if status=='skipped':
        skipped=action.get('non_execution_reason')
        return ['本次未调价：'+{'AUTO_EXECUTION_DISABLED':'自动执行未开启','CONFIG_CHANGED':'投手配置已变化',
            'PLATFORM_MIN_BID':'已达平台最低出价 0.50 元','REQUESTER_DISABLED':'执行账号已停用','PROMOTION_DISPATCH_TIMEOUT':'调价任务未能在时限内派发'}.get(skipped,'已确认不执行')]
    if operation not in ('increase','decrease'):return ['暂无调价评估']
    if status!='succeeded':
        return ['调价执行中' if status=='running' else '调价待执行' if status=='queued' else '本次未执行调价']
    result=action.get('execution_result') or {}
    before,after=result.get('before'),result.get('after')
    if not all(isinstance(v,(int,float)) and not isinstance(v,bool) for v in (before,after)):
        return ['调价结果待核实：缺少保存后的金额。']
    if before==after:return ['投放无异常']
    direction='加价' if after>before else '降价'
    return [f'已{direction}：{before:.2f} → {after:.2f} 元。'+(action.get('condition') or REASONS.get(reason,'符合调价条件'))+'。']

def delivery_bid_actions(c,report):
    """Attach only this report's saved execution state, without changing its metrics."""
    from backend.app.db import rows
    actions=rows(c,'''SELECT p.decision,coalesce(b.status,p.status) AS execution_status,b.error_code AS execution_error,
        b.result->'promotion_result' AS execution_result FROM promotion_proposals p
        LEFT JOIN browser_commands b ON b.id=p.command_id AND b.workspace_id=p.workspace_id AND b.channel_store_id=p.channel_store_id
        WHERE p.report_id=:report AND p.workspace_id=:ws AND p.channel_store_id=:store ORDER BY p.created_at,p.id''',
        report=report['id'],ws=report['workspace_id'],store=report['channel_store_id'])
    if not actions:return report
    return dict(report,content=dict(report['content'],bid_actions=[dict(a['decision'],execution_status=a['execution_status'],
        execution_error=a['execution_error'],execution_result=a['execution_result']) for a in actions]))
