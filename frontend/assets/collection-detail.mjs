const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n;};
const value=v=>v==null?'暂无':String(v);
const names={traffic:'全店流量',promo:'推广数据',products:'商品数据',orders:'订单数据'};
const states={pending:'等待处理',running:'运行中',complete:'已完成',missed:'缺采',cancelled:'已取消',queued:'等待浏览器',succeeded:'采集任务成功',failed:'采集失败'};
const quality={complete:'完整',partial:'部分缺失',missing:'缺失'};
const stages={profile:'浏览器连接',page:'页面加载',response:'接口读取',identity:'门店识别',metrics:'指标校验'};
const errors={BROWSER_OFFLINE:'浏览器连接程序离线，请在电脑终端运行 sh scripts/start_browser.sh，输入工作台管理员登录凭据并保持窗口运行',MERCHANT_RESPONSE_INVALID:'接口数据未通过格式或数值校验',COLLECTION_TIMEOUT:'等待必要采集指标超时',LOGIN_REQUIRED:'美团登录已失效',
  TRAFFIC_API_REJECTED:'流量接口返回业务错误',TRAFFIC_RESPONSE_FORMAT_INVALID:'流量接口结构不兼容',TRAFFIC_TOTAL_MISSING:'未收到全店汇总',
  TRAFFIC_TOTAL_AMBIGUOUS:'存在多个全店汇总',TRAFFIC_METRIC_MISSING:'缺少必要流量人数',TRAFFIC_METRIC_INVALID:'流量字段格式异常',TRAFFIC_METRIC_AMBIGUOUS:'流量字段重复',
  BROWSER_WORKER_UPDATE_REQUIRED:'本机连接程序需要更新',DESKTOP_EXTENSION_UPDATE_REQUIRED:'浏览器扩展需要更新',STORE_MISMATCH:'当前门店与绑定门店不一致',
  DESKTOP_PAGE_LOAD_TIMEOUT:'目标页面加载超时',BROWSER_NOT_CLAIMED:'任务未被连接程序领取',BROWSER_EXECUTION_TIMEOUT:'执行超时，未收到回执'};
Object.assign(errors,{ORDER_COLLECTION_SUPERSEDED:'本次结果已被更新的订单采集覆盖',ORDER_PAGE_NOT_READY:'订单页面未加载完成',ORDER_FRAME_UNAVAILABLE:'未找到可访问的订单页面或内嵌页面',PAGE_STORE_ID_MISSING:'页面未显示门店 ID',PAGE_STORE_REGION_NOT_FOUND:'未识别到页面门店信息',DESKTOP_PAGE_SCRIPT_FAILED:'无法读取页面内容',ORDER_FILTER_UNAVAILABLE:'未找到订单筛选项',ORDER_FILTER_UNCONFIRMED:'筛选结果未确认',ORDER_DATE_CHANGED:'跨日导致日期筛选不再对应目标日期',ORDER_LIST_INCOMPLETE:'订单列表或取消列表未完整采集',ORDER_DETAIL_UNAVAILABLE:'订单地址、收入展开或收入明细未打开',ORDER_DIALOG_CLOSE_FAILED:'订单收入明细弹窗未关闭',ORDER_FIELDS_MISSING:'缺少订单关键字段或商品明细',INVALID_ORDER_COLLECTION:'订单格式、完整性或日期校验失败',ORDER_PAGINATION_LIMIT:'订单翻页超过本次任务上限',ORDER_RESPONSE_TOO_LARGE:'订单结果超过单次传输上限'});
Object.assign(errors,{
  ORDER_NEXT_ORDER_TIMEOUT:'等待 5 秒仍未识别到下一单编号',
  ORDER_CARD_UNAVAILABLE:'当前订单卡片未找到',
  ORDER_ADDRESS_UNAVAILABLE:'第一轮采集前，顾客地址未展开',
  ORDER_INCOME_EXPAND_FAILED:'第一轮采集前，商品及预计收入未展开完成',
  ORDER_INCOME_DIALOG_LOST:'已打开本单收入明细，读取过程中弹窗消失',
  ORDER_INCOME_REOPEN_FAILED:'首次已点击，恢复时未能重新打开本单收入明细',
  'ORDER_PROGRESS_REJECTED': '工作台拒绝本单进度，请检查任务状态与数据格式',
  'ORDER_PROGRESS_ACCESS_DENIED': '连接账号无权写入本单进度',
  'ORDER_PROGRESS_TOO_LARGE': '本单进度超过工作台请求上限',
  'ORDER_PROGRESS_BACKUP_FAILED': '本单进度写入工作台和本机备份均失败，请检查磁盘及目录权限',
  'ORDER_PROGRESS_BRIDGE_REJECTED': '连接程序拒绝进度请求，请检查连接程序版本与当前任务',
  ORDER_CHECKPOINT_FAILED:'本单采集进度未能写入工作台',
  ORDER_INCOME_LINK_UNAVAILABLE:'第二轮采集时，未找到可点击的“点这看明细”',
  ORDER_INCOME_DIALOG_NOT_OPEN:'已点击“点这看明细”，收入明细浮层未打开',
  ORDER_INCOME_DIALOG_MISMATCH:'收入明细浮层序号与当前订单不一致',
  ORDER_INCOME_CONTENT_UNAVAILABLE:'收入明细浮层已打开，费用正文未加载完成',
  ORDER_LIST_UNRECOGNIZED:'筛选后未识别到订单卡片或明确的空列表',
  ORDER_LIST_STALLED:'滚动或翻页后未读取到新订单，尚未确认列表结束',
  ORDER_PAGE_REPEATED:'翻页后读到了前页重复的订单',
  ORDER_SEQUENCE_GAP:'已读到末尾订单，但中间订单序号有缺失',
  ORDER_COUNT_MISMATCH:'已采集订单数量与页面总数不一致',
  ORDER_CANCELLED_MISMATCH:'取消列表中有订单未出现在已采集的全部订单中'
});
const metrics={poi_view_uv:'曝光人数',poi_enter_uv:'进店人数',poi_ord_uv:'下单人数',poi_view_enter_rate:'曝光→进店率（%）',poi_enter_ord_rate:'进店→下单率（%）',poi_view_ord_rate:'曝光→下单率（%）',
  ad_cost:'推广花费（元）',ad_show:'推广曝光量',ad_click:'推广进店量',ad_click_rate:'推广进店率（%）',ad_bid:'推广出价（元）',ad_orient_product:'商品定向加价（元）',ad_orient_other:'其他定向加价（元）',ad_final_bid_range:'最终推广出价（元）',ad_cost_per_click:'人均进店成本（元）',ad_order_roi:'单均成本（元/单）',paid_traffic_share:'付费流量占比（%）',paid_entry_share:'付费进店占比（%）'};
const title={traffic_halfhour:'半小时流量',inventory_daily:'商品库存建议',orders_daily:'订单数据采集',business_daily:'今日经营总结'};
function table(parent,headers,rows){
  const wrap=el('div',null,'table-wrap'),t=el('table'),head=el('thead'),tr=el('tr'),body=el('tbody');
  headers.forEach(h=>{const cell=el('th',h);cell.setAttribute('scope','col');tr.append(cell);});head.append(tr);
  for(const row of rows){const tr=el('tr');row.forEach(v=>tr.append(el('td',value(v))));body.append(tr);}
  t.append(head,body);wrap.append(t);parent.append(wrap);return body;
}
function products(parent,items,alerts=false){
  if(!items?.length){parent.append(el('p',alerts?'本次没有库存采购预警。':'本次商品列表为空。','field-help'));return;}
  const columns=[['sku_id','商品 ID'],['name','商品名称'],['month_sale','月销量'],['stock','库存'],...(alerts?[['daily','预计日销'],['days_left','预计可售天数'],['suggested','建议采购量']]:[])];
  const body=table(parent,columns.map(x=>x[1]),[]),more=el('button','加载更多商品','small');more.type='button';let count=0;
  const append=()=>{for(const item of items.slice(count,count+50)){const row=el('tr');columns.forEach(([k])=>row.append(el('td',value(item[k]))));body.append(row);}count=Math.min(count+50,items.length);more.hidden=count>=items.length;more.textContent=`加载更多商品（已显示 ${count}/${items.length}）`;};
  more.addEventListener('click',append);parent.append(more);append();
}
function renderOrders(parent,metrics,progress=false){
  const headers=['日期','订单序号','下单时间','顾客姓名','顾客标签','订单号','运费实付','配送距离（公里）','送达时间','佣金','商家预计收入','顾客实际支付','商家预计收入（扣除运费）','打包费','门店活动','美团红包','商品券','新客活动','商品名称','数量','原价','货号','规格','UPC','活动价','订单有效性'];
  if(progress)headers.push('采集阶段','本单错误码');
  for(const day of metrics.days||[]){
    if(progress)parent.append(el('p',`${day.date} 已保存 ${day.orders.length} 单的采集进度`));
    else parent.append(el('p',`${day.date}：${day.total??day.orders?.length??0} 单，取消 ${day.invalid_count??day.cancelled_sequences?.length??0} 单；订单及取消列表已完整核对。`));
    if(!day.orders){parent.append(el('p','本次采集只保留了摘要，无法下载订单明细。','field-help'));continue;}
    const cancelled=new Set(day.cancelled_sequences||[]),rows=day.orders.flatMap(order=>(order.items.length?order.items:[{}]).map(item=>({...order.fields,...item,'采集阶段':order.phase,'本单错误码':order.error_code,'订单有效性':progress?'待核对':cancelled.has(order.fields['订单序号'])?'无效订单':'有效'})));
    const body=table(parent,headers,[]),more=el('button','加载更多订单','small');more.type='button';let count=0;
    const append=()=>{for(const fields of rows.slice(count,count+50)){const row=el('tr');headers.forEach(k=>row.append(el('td',value(fields[k]))));body.append(row);}count=Math.min(count+50,rows.length);more.hidden=count>=rows.length;more.textContent=`加载更多订单（已显示 ${count}/${rows.length} 行）`;};
    more.addEventListener('click',append);parent.append(more);append();
  }
  for(const e of metrics.errors||[])parent.append(el('p',`${e.date} 采集未完成，保留原数据：${errors[e.code]||e.code}`,'error-text'));
}
function orderDownload(parent,label,action){
  const button=el('button',label,'small');button.type='button';parent.append(button);
  button.addEventListener('click',async()=>{
    button.disabled=true;
    try{await action();}
    catch(error){parent.append(el('p',error.message,'error-text'));}
    finally{button.disabled=false;}
  });
}
export function renderCollectionDetail(parent,data,downloadOrders){
  const {cycle,collections,report}=data,zone=data.timezone||'Asia/Shanghai';
  const time=v=>!v?'—':/[zZ]$|[+-]\d{2}:\d{2}$/.test(String(v))?new Date(v).toLocaleString('zh-CN',{timeZone:zone}):String(v).replace('T',' ');
  parent.append(el('h5',`${title[cycle.kind]||cycle.kind} · ${cycle.trigger_source==='manual'?'手动':'自动'} · ${states[cycle.state]||cycle.state}`));
  parent.append(el('p',`计划时间：${time(cycle.slot)}；创建时间：${time(cycle.created_at)}（${zone}）`,'field-help'));
  parent.append(el('p',`任务编号：${cycle.id}`,'mono'));
  if(cycle.error_code)parent.append(el('p',`${errors[cycle.error_code]||'任务异常'} · ${cycle.error_code}`,'error-text'));
  if(cycle.kind==='business_daily')parent.append(el('p','经营总结引用已有采集结果，本任务不会重新打开页面采集。','field-help'));
  for(const item of collections){
    const section=el('section',null,'collection-source'),command=item.command,snapshot=item.snapshot;parent.append(section);
    section.append(el('h5',names[item.dataset]||item.dataset));
    section.append(el('p',item.source==='existing'?'来源：经营总结引用的已有采集':'来源：本轮采集任务','field-help'));
    section.append(el('p',command?`状态：${states[command.status]||command.status}；${snapshot?'已入库':item.progress?'已保存逐单进度':'尚无入库数据'}`:item.source==='existing'?'尚无可引用的采集数据。':'尚未派发采集任务。'));
    if(command){
      section.append(el('p',`派发时间：${time(command.created_at)}；完成时间：${time(command.finished_at)}`,'field-help'));
      section.append(el('p',`采集命令：${command.id}`,'mono'));
      const stage=item.dataset==='orders'&&command.error_stage==='page'?'订单页面读取':
        item.dataset==='orders'&&command.error_stage==='metrics'?'订单完整性核对':stages[command.error_stage]||command.error_stage;
      if(command.error_code)section.append(el('p',`${errors[command.error_code]||'采集未完成'} · ${command.error_code}${stage?' · '+stage:''}`,'error-text'));
    }
    if(item.progress){
      renderOrders(section,{days:[item.progress]},true);
      if(downloadOrders)orderDownload(section,'下载本次订单采集诊断表',()=>downloadOrders(item.progress.date,command.id));
    }
    if(!snapshot)continue;
    section.append(el('p',`采集时间：${time(item.collected_at)}；数据质量：${quality[snapshot.quality]||snapshot.quality||'未标记'}；已读取接口：${(snapshot.parts||[]).join('、')||'—'}`,'field-help'));
    if(item.dataset==='orders'){
      const day=snapshot.metrics.days?.[0];
      if(command?.status==='succeeded'&&Array.isArray(day?.orders)&&downloadOrders){
        orderDownload(section,'下载本次采集订单表',()=>downloadOrders(day.date,command.id,'complete'));
      }
      renderOrders(section,snapshot.metrics);
    }else if(item.dataset==='products'){
      section.append(el('p',`商品数：${value(snapshot.metrics.total)}；采集页数：${value(snapshot.metrics.pages)} / ${value(snapshot.metrics.expected_pages)}`));
      products(section,snapshot.metrics.products);
    }else table(section,['采集字段','累计值'],Object.entries(snapshot.metrics).filter(([k])=>metrics[k]).map(([k,v])=>[metrics[k],v]));
  }
  parent.append(el('h5','加工与分析结果'));
  if(!report){parent.append(el('p','尚未生成本轮分析报告。','field-help'));return;}
  const content=report.content;
  parent.append(el('p',`报告生成：${time(report.created_at)}；数据质量：${quality[content.quality]||content.quality||'未标记'}${content.workbook_state?'；落表状态：'+({saved:'已落表',pending:'等待落表',failed:'落表失败'})[content.workbook_state]:''}`,'field-help'));
  for(const d of content.order_days||[])parent.append(el('p',`${d.date}：${d.orders} 单，${d.items} 条商品，${d.invalid} 单无效订单；已落表。`));
  for(const e of content.order_errors||[])parent.append(el('p',`${e.date}：${errors[e.code]||e.code}`,'error-text'));
  if(content.message)parent.append(el('p',content.message,'field-help'));
  if(content.table){
    const row=content.table;parent.append(el('p',`时段窗口：${time(content.window_start||row.window_start)} → ${time(content.window_end||row.ts)}`));
    const counts=['poi_view_uv','poi_enter_uv','poi_ord_uv','poi_view_enter_rate','poi_enter_ord_rate','poi_view_ord_rate','ad_cost','ad_show','ad_click','ad_click_rate','ad_cost_per_click','ad_order_roi'];
    table(parent,['指标','累计','时段','累计增量','累计比昨日','累计比7日前','时段比昨日','时段比7日前'],counts.map(k=>[k==='ad_cost_per_click'&&content.cumulative_cost_formula==='entries_per_spend'?'人均进店成本（人/元）':metrics[k],...['','_interval','_delta','_yesterday','_last_week','_interval_yesterday','_interval_last_week'].map(s=>row[k+s])]));
    table(parent,['加工指标','数值'],['paid_traffic_share','paid_entry_share','ad_bid','ad_orient_product','ad_orient_other','ad_final_bid_range'].map(k=>[metrics[k],row[k]]));
    parent.append(el('p',content.cumulative_cost_formula==='entries_per_spend'?
      '时段及累计人均进店成本=对应推广进店量÷推广花费（人/元），分子或分母为 0 时显示 0；缺少采集数据时显示“暂无”。':content.interval_cost_formula==='entries_per_spend'?
      '时段人均进店成本=推广进店量÷推广花费（人/元）；累计=推广花费÷推广进店量（元/人）。时段单均成本=推广花费÷下单人数。两项时段指标输入有效且分子或分母为 0 时显示 0；缺采或窗口不齐显示“暂无”。比例差值单位为百分点。':
      '历史报告沿用生成时的计算口径。有效零值显示 0；缺失值显示“暂无”。比例差值单位为百分点。','field-help'));
  }
  if(content.summary){const labels={total:'商品总数',has_sale:'有销量商品数',sale_sum:'月销量合计',stock_sum:'库存合计',out_of_stock:'缺货商品数'};table(parent,['库存汇总','数值'],Object.entries(labels).map(([k,label])=>[label,content.summary[k]]));}
  if(content.alerts){parent.append(el('h5','库存采购建议'));products(parent,content.alerts,true);}
  for(const note of content.notes||[])parent.append(el('p',note,'field-help'));
}
export function mountCollectionDetail(parent,{agentId,cycleId,api,downloadOrders}){
  const toggle=el('button','查看采集详情','small'),panel=el('section',null,'collection-detail'),refresh=el('button','刷新详情','small'),status=el('p',null,'field-help'),body=el('div');
  toggle.type=refresh.type='button';panel.hidden=true;panel.setAttribute('aria-label','采集详情');status.setAttribute('role','status');
  toggle.setAttribute('aria-expanded','false');parent.append(toggle,panel);panel.append(refresh,status,body);let epoch=0;
  async function load(){
    const request=++epoch;refresh.disabled=true;status.textContent='正在加载采集详情…';body.replaceChildren();
    try{
      const data=await api(`/local/agents/${encodeURIComponent(agentId)}/cycles/${encodeURIComponent(cycleId)}`);
      if(request!==epoch||!panel.isConnected||panel.hidden)return;
      if(!data.cycle||!Array.isArray(data.collections))throw Error('采集详情接口尚未更新，请更新工作台服务。');
      renderCollectionDetail(body,data,downloadOrders);status.textContent='';
    }catch(error){if(request===epoch&&panel.isConnected&&!panel.hidden)status.textContent=error.message||'采集详情加载失败，请点击刷新详情重试。';}
    finally{if(request===epoch)refresh.disabled=false;}
  }
  toggle.addEventListener('click',async()=>{
    panel.hidden=!panel.hidden;toggle.textContent=panel.hidden?'查看采集详情':'收起采集详情';toggle.setAttribute('aria-expanded',String(!panel.hidden));
    if(panel.hidden){epoch++;return;}await load();
  });
  refresh.addEventListener('click',load);
}
