const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n;};
const value=v=>v==null?'暂无':String(v);
const names={traffic:'全店流量',promo:'推广数据',products:'商品数据'};
const states={pending:'等待处理',running:'运行中',complete:'已完成',missed:'缺采',cancelled:'已取消',queued:'等待浏览器',succeeded:'采集任务成功',failed:'采集失败'};
const quality={complete:'完整',partial:'部分缺失',missing:'缺失'};
const stages={profile:'浏览器连接',page:'页面加载',response:'接口读取',identity:'门店识别',metrics:'指标校验'};
const errors={MERCHANT_RESPONSE_INVALID:'接口数据未通过格式或数值校验',COLLECTION_TIMEOUT:'等待必要采集指标超时',LOGIN_REQUIRED:'美团登录已失效',
  TRAFFIC_API_REJECTED:'流量接口返回业务错误',TRAFFIC_RESPONSE_FORMAT_INVALID:'流量接口结构不兼容',TRAFFIC_TOTAL_MISSING:'未收到全店汇总',
  TRAFFIC_TOTAL_AMBIGUOUS:'存在多个全店汇总',TRAFFIC_METRIC_MISSING:'缺少必要流量人数',TRAFFIC_METRIC_INVALID:'流量字段格式异常',TRAFFIC_METRIC_AMBIGUOUS:'流量字段重复',
  BROWSER_WORKER_UPDATE_REQUIRED:'本机连接程序需要更新',DESKTOP_EXTENSION_UPDATE_REQUIRED:'浏览器扩展需要更新',STORE_MISMATCH:'当前门店与绑定门店不一致',
  DESKTOP_PAGE_LOAD_TIMEOUT:'目标页面加载超时',BROWSER_NOT_CLAIMED:'任务未被连接程序领取',BROWSER_EXECUTION_TIMEOUT:'执行超时，未收到回执'};
const metrics={poi_view_uv:'曝光人数',poi_enter_uv:'进店人数',poi_ord_uv:'下单人数',poi_view_enter_rate:'曝光→进店率（%）',poi_enter_ord_rate:'进店→下单率（%）',poi_view_ord_rate:'曝光→下单率（%）',
  ad_cost:'推广花费（元）',ad_show:'推广曝光量',ad_click:'推广进店量',ad_click_rate:'推广进店率（%）',ad_bid:'推广出价（元）',ad_orient_product:'商品定向加价（元）',ad_orient_other:'其他定向加价（元）',ad_final_bid_range:'最终推广出价（元）',ad_cost_per_click:'人均进店成本（元）',ad_order_roi:'单均成本（元/单）',paid_traffic_share:'付费流量占比（%）',paid_entry_share:'付费进店占比（%）'};
const title={traffic_halfhour:'半小时流量',inventory_daily:'商品库存建议',business_daily:'今日经营总结'};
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
export function renderCollectionDetail(parent,data){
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
    section.append(el('p',command?`状态：${states[command.status]||command.status}；${snapshot?'已入库':'尚无入库数据'}`:item.source==='existing'?'尚无可引用的采集数据。':'尚未派发采集任务。'));
    if(command){
      section.append(el('p',`派发时间：${time(command.created_at)}；完成时间：${time(command.finished_at)}`,'field-help'));
      section.append(el('p',`采集命令：${command.id}`,'mono'));
      if(command.error_code)section.append(el('p',`${errors[command.error_code]||'采集未完成'} · ${command.error_code}${command.error_stage?' · '+(stages[command.error_stage]||command.error_stage):''}`,'error-text'));
    }
    if(!snapshot)continue;
    section.append(el('p',`采集时间：${time(item.collected_at)}；数据质量：${quality[snapshot.quality]||snapshot.quality||'未标记'}；已读取接口：${(snapshot.parts||[]).join('、')||'—'}`,'field-help'));
    if(item.dataset==='products'){
      section.append(el('p',`商品数：${value(snapshot.metrics.total)}；采集页数：${value(snapshot.metrics.pages)} / ${value(snapshot.metrics.expected_pages)}`));
      products(section,snapshot.metrics.products);
    }else table(section,['采集字段','累计值'],Object.entries(snapshot.metrics).filter(([k])=>metrics[k]).map(([k,v])=>[metrics[k],v]));
  }
  parent.append(el('h5','加工与分析结果'));
  if(!report){parent.append(el('p','尚未生成本轮分析报告。','field-help'));return;}
  const content=report.content;
  parent.append(el('p',`报告生成：${time(report.created_at)}；数据质量：${quality[content.quality]||content.quality||'未标记'}${content.workbook_state?'；落表状态：'+({saved:'已落表',pending:'等待落表',failed:'落表失败'})[content.workbook_state]:''}`,'field-help'));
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
export function mountCollectionDetail(parent,{agentId,cycleId,api}){
  const toggle=el('button','查看采集详情','small'),panel=el('section',null,'collection-detail'),refresh=el('button','刷新详情','small'),status=el('p',null,'field-help'),body=el('div');
  toggle.type=refresh.type='button';panel.hidden=true;panel.setAttribute('aria-label','采集详情');status.setAttribute('role','status');
  toggle.setAttribute('aria-expanded','false');parent.append(toggle,panel);panel.append(refresh,status,body);let epoch=0;
  async function load(){
    const request=++epoch;refresh.disabled=true;status.textContent='正在加载采集详情…';body.replaceChildren();
    try{
      const data=await api(`/local/agents/${encodeURIComponent(agentId)}/cycles/${encodeURIComponent(cycleId)}`);
      if(request!==epoch||!panel.isConnected||panel.hidden)return;
      if(!data.cycle||!Array.isArray(data.collections))throw Error('采集详情接口尚未更新，请更新工作台服务。');
      renderCollectionDetail(body,data);status.textContent='';
    }catch(error){if(request===epoch&&panel.isConnected&&!panel.hidden)status.textContent=error.message||'采集详情加载失败，请点击刷新详情重试。';}
    finally{if(request===epoch)refresh.disabled=false;}
  }
  toggle.addEventListener('click',async()=>{
    panel.hidden=!panel.hidden;toggle.textContent=panel.hidden?'查看采集详情':'收起采集详情';toggle.setAttribute('aria-expanded',String(!panel.hidden));
    if(panel.hidden){epoch++;return;}await load();
  });
  refresh.addEventListener('click',load);
}
