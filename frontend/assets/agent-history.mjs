import {mountCollectionDetail} from './collection-detail.mjs';
const headings={manager:'推送记录',analyst:'计划记录',bidder:'投放历史评估'};
const titles={traffic_halfhour:'半小时流量',business_daily:'日经营总结',inventory_daily:'库存建议',orders_daily:'订单数据采集',promotion_action:'投流操作',test:'连接测试'};
const states={pending:'等待处理',queued:'等待浏览器',running:'运行中',complete:'已完成',missed:'缺采',cancelled:'已取消',sending:'发送中',sent:'已送达',failed:'失败',unknown:'结果待核实',skipped:'已跳过',suggested:'建议待执行',succeeded:'页面回读已确认'};
const reasons={BROWSER_OFFLINE:'浏览器连接程序离线，请在电脑终端运行 sh scripts/start_browser.sh，输入工作台管理员登录凭据并保持窗口运行',OUTSIDE_BROADCAST_WINDOW:'时段外已跳过',SUBSCRIPTION_CHANGED:'店长配置或订阅已变更',TARGET_CHANGED:'机器人配置已变更或停用',WORKER_INTERRUPTED:'发送进程中断，结果待核实',PROVIDER_REJECTED:'飞书拒绝接收，请检查机器人配置',DELIVERY_UNCONFIRMED:'发送结果待核实，请核对群内消息',AUTH_REJECTED:'飞书应用认证失败',AUTH_UNAVAILABLE:'飞书认证暂不可用',HTTP_429:'飞书限流，等待重试',PROMOTION_RESULT_UNKNOWN:'结果待核实，请读取当前推广设置',PROMOTION_VALUE_CHANGED:'当前页面金额已变化，请重新采集',CONFIG_CHANGED:'配置已变化',BROWSER_WORKER_UPDATE_REQUIRED:'请更新本机连接程序'};
const decisions={insufficient_data:'样本不足',stale_data:'数据过期',budget_reached:'预算已用尽',cpc_above_limit:'CPC 超过上限',traffic_below_target:'流量未达目标',within_target:'指标在目标范围',conversion_and_cost_good:'转化、进店人数及单均成本达到加价条件',orders_without_spend:'有订单但推广花费为 0',conversion_below_target:'进店转化率低于阈值',spend_without_orders:'无订单且时段花费超限',order_cost_above_limit:'时段单均成本达到降价阈值',window_mismatch:'流量与推广窗口未对齐',bid_limit:'达到出价上下限',bid_outside_bounds:'当前推广出价超出策略范围',cooldown:'处于调价冷却期',daily_limit:'达到每日调整次数上限'};
Object.assign(reasons,{PROMOTION_FRAME_NOT_FOUND:'未找到推广操作页面',PROMOTION_FIELD_NOT_FOUND:'未找到推广金额设置',
  WAITING_BID_RESULT:'等待投手确认最终执行结果',PROMOTION_FINALIZED:'本轮已确认不执行，请重新采集分析',
  PROMOTION_EDIT_UNAVAILABLE:'未找到金额右侧修改入口',PROMOTION_TAB_UNAVAILABLE:'未找到曝光进店页面',
  PROMOTION_ENTRY_AMBIGUOUS:'存在多个推广设置入口',PROMOTION_DIALOG_NOT_FOUND:'未识别到对应修改浮窗',
  PROMOTION_DIALOG_AMBIGUOUS:'存在多个修改窗口',PROMOTION_INPUT_AMBIGUOUS:'无法确定金额输入框',
  PROMOTION_AMOUNT_INVALID:'页面金额无法识别',PROMOTION_INPUT_MISMATCH:'页面金额未更新到目标值',
  PROMOTION_AMOUNT_OUT_OF_RANGE:'目标金额超出页面允许范围',PROMOTION_STEPPER_UNAVAILABLE:'未找到金额加减按钮',
  PROMOTION_SAVE_AMBIGUOUS:'无法确定保存按钮',PROMOTION_SAVE_FAILED:'页面保存失败',PROMOTION_READBACK_TIMEOUT:'保存后读取结果超时'});
function fallbackBidSummary(item){
  const d=item.decision;
  if(item.execution_error==='PROMOTION_RESULT_UNKNOWN'||item.execution_status==='unknown')return ['调价结果待核实：未确认保存结果。'];
  if(['failed','cancelled'].includes(item.execution_status))return ['调价失败：'+(reasons[item.execution_error]||item.execution_error||'执行未完成')];
  if(d.operation==='hold'&&d.reason==='platform_min_bid')return ['本次未调价：已达平台最低出价 0.50 元'];
  if(d.operation==='hold')return [['within_target','bid_limit','budget_reached','cooldown','daily_limit'].includes(d.reason)?'投放无异常':'暂不调价：'+(decisions[d.reason]||d.reason)];
  if(item.execution_status==='skipped')return ['本次未调价：'+({AUTO_EXECUTION_DISABLED:'自动执行未开启',CONFIG_CHANGED:'投手配置已变化',
    PLATFORM_MIN_BID:'已达平台最低出价 0.50 元',REQUESTER_DISABLED:'执行账号已停用',PROMOTION_DISPATCH_TIMEOUT:'调价任务未能在时限内派发'}[d.non_execution_reason]||'已确认不执行')];
  if(!['increase','decrease'].includes(d.operation))return ['暂无调价评估'];
  if(item.execution_status!=='succeeded')return [item.execution_status==='running'?'调价执行中':item.execution_status==='queued'?'调价待执行':'本次未执行调价'];
  const result=item.execution_result;
  if(!Number.isFinite(result?.before)||!Number.isFinite(result?.after))return ['调价结果待核实：缺少保存后的金额。'];
  if(result.before===result.after)return ['投放无异常'];
  return ['已'+(result.after>result.before?'加价':'降价')+'：'+result.before.toFixed(2)+' → '+result.after.toFixed(2)+' 元。'+(d.condition||decisions[d.reason]||'符合调价条件')+'。'];
}
const el=(tag,text,cls)=>{const node=document.createElement(tag);if(text!=null)node.textContent=text;if(cls)node.className=cls;return node;};
const fmt=value=>value==null?'暂无数据':String(value);

export async function mountAgentHistory(container,{agent,api,writable,selection,onRetry,onExecute,downloadOrders}){
  const root=el('section',null,'agent-history');container.append(root);
  root.append(el('h4',headings[agent.kind]));
  const controls=el('div',null,'history-controls'),label=el('label','查询日期 '),date=el('input');
  date.type='date';date.name='history_date';date.value=selection.date||'';label.append(date);controls.append(label);
  const today=el('button','今天','small');today.type='button';controls.append(today);root.append(controls);
  const hint=el('p','每次加载 10 条，向下滚动查看更早记录。','field-help');root.append(hint);
  const viewport=el('div',null,'history-viewport');viewport.tabIndex=0;viewport.setAttribute('aria-label',headings[agent.kind]);root.append(viewport);
  const list=el('div',null,'history-list'),more=el('button','加载更早记录','small history-more'),status=el('p',null,'field-help');
  more.type='button';status.setAttribute('role','status');viewport.append(list,more,status);
  let epoch=0,busy=false,cursor=null,hasMore=false,failed=false,zone='Asia/Shanghai';const seen=new Set();
  const time=value=>value?new Date(value).toLocaleString('zh-CN',{timeZone:zone}):'—';
  function action(row,title,fn){const button=el('button',title,'small');button.type='button';button.addEventListener('click',async()=>{
    button.disabled=true;try{await fn();}catch(error){status.textContent=error.message||'操作失败';}finally{button.disabled=false;}
  });row.append(button);}
  function render(item){
    const row=el('article',null,'history-item');
    if(agent.kind==='manager'){
      const waiting=item.status==='pending'&&item.report_kind==='traffic_halfhour'&&item.workbook_state!=='saved'?
        (item.workbook_state==='failed'?'报告落表失败，等待重试':'等待报告落表'):'';
      row.append(el('p',`${time(item.created_at)} · ${item.target_name} · ${item.automatic?'自动':'手动'} · ${states[item.status]||item.status}`));
      row.append(el('p',`${titles[item.report_kind]||item.report_kind||'播报'}${item.report_slot?' · 报告 '+time(item.report_slot):''} · ${waiting||reasons[item.error_code]||item.error_code||'—'}`,'field-help'));
      if(writable&&item.status==='failed')action(row,'重试明确失败的消息',()=>onRetry(item.id));
    }else if(agent.kind==='analyst'){
      row.append(el('p',`${time(item.slot)} · ${titles[item.kind]||item.kind} · ${item.trigger_source==='manual'?'手动':'自动'} · ${states[item.state]||item.state}`));
      const step=dataset=>{const value=item.command_statuses?.[dataset];return value?`${({queued:'已派发，等待浏览器',running:'浏览器执行中',succeeded:'已采集入库',failed:'采集失败',cancelled:'已取消'})[value.status]||value.status}${value.error_code?' · '+value.error_code:''}`:'尚未派发';};
      if(item.kind==='traffic_halfhour')row.append(el('p',`全店流量：${step('traffic')}；推广数据：${step('promo')}`,'field-help'));
      if(item.error_code)row.append(el('p',reasons[item.error_code]||item.error_code,'error-text'));
      mountCollectionDetail(row,{agentId:agent.id,cycleId:item.id,api,downloadOrders});
    }else if(item.record_type==='execution'){
      const result=item.result?.promotion_result;
      const title=item.kind==='agent.promotion_read'?'读取推广设置':`${item.payload?.field==='base_bid'?'推广出价':'每日预算'} → ${fmt(item.payload?.target)} 元`;
      const state=item.error_code==='PROMOTION_RESULT_UNKNOWN'?'结果待核实':states[item.status]||item.status;
      const verified=result?(item.kind==='agent.promotion_read'?`出价 ${result.base_bid} 元 / 预算 ${result.daily_budget} 元`:`${result.before} → ${result.after} 元`):'';
      row.append(el('p',`${time(item.created_at)} · ${title} · ${state} ${verified}`));
      if(item.error_code)row.append(el('p',reasons[item.error_code]||item.error_code,'field-help'));
    }else{
      const d=item.decision;
      row.append(el('p',time(item.created_at),'field-help'));
      const summary=item.summary?.some(line=>line.includes('建议'))?fallbackBidSummary(item):item.summary||fallbackBidSummary(item);
      for(const line of summary)row.append(el('p',line));
      if(writable&&!item.command_id&&!['skipped','failed'].includes(item.status)&&['increase','decrease'].includes(d.operation))action(row,'执行此调价建议',()=>onExecute(item.id));
    }
    return row;
  }
  async function fetchPage(reset=false){
    if(!root.isConnected||busy&&!reset||!reset&&!hasMore)return;
    const requestEpoch=reset?++epoch:epoch;
    if(reset){cursor=null;hasMore=true;seen.clear();list.replaceChildren();viewport.scrollTop=0;}
    busy=true;failed=false;more.hidden=true;status.textContent='正在加载记录…';
    const params=new URLSearchParams();if(selection.date)params.set('date',selection.date);if(cursor)params.set('cursor',cursor);
    try{
      const page=await api(`/local/agents/${agent.id}/history${params.size?'?'+params:''}`);
      if(requestEpoch!==epoch||!root.isConnected)return;
      if(!Array.isArray(page.items))throw Error('记录接口尚未更新，请更新工作台服务后重试。');
      zone=page.timezone;date.value=page.date;selection.date=page.date;
      hint.textContent=`按门店时区 ${zone} 查询，每次加载 10 条，向下滚动查看更早记录。`;
      for(const item of page.items){const key=item.record_type+':'+item.id;if(seen.has(key))continue;seen.add(key);list.append(render(item));}
      cursor=page.next_cursor;hasMore=!!cursor;
      status.textContent=!seen.size?'该日期暂无记录。':hasMore?'向下滚动加载更早记录。':'已显示该日期全部记录。';
      more.textContent='加载更早记录';more.hidden=!hasMore;
    }catch(error){
      if(requestEpoch!==epoch||!root.isConnected)return;
      failed=true;status.textContent=error.message||'记录加载失败';more.textContent='重试加载记录';more.hidden=false;
    }finally{if(requestEpoch===epoch)busy=false;}
  }
  date.addEventListener('change',async()=>{if(!date.value)return;selection.date=date.value;await fetchPage(true);});
  today.addEventListener('click',async()=>{selection.date=null;await fetchPage(true);});
  more.addEventListener('click',()=>fetchPage(!seen.size));
  viewport.addEventListener('scroll',()=>{if(!failed&&viewport.scrollTop+viewport.clientHeight>=viewport.scrollHeight-48)return fetchPage();});
  await fetchPage(true);
}
