const status=document.querySelector('#status');
const collectionErrors={ORDER_NEXT_ORDER_TIMEOUT:'等待 5 秒仍未识别到下一单编号',ORDER_DIALOG_CLOSE_FAILED:'订单收入明细弹窗未关闭',
  TRAFFIC_API_REJECTED:'流量接口返回业务错误',TRAFFIC_RESPONSE_FORMAT_INVALID:'流量接口结构不兼容',
  TRAFFIC_TOTAL_MISSING:'未收到全店汇总数据',TRAFFIC_TOTAL_AMBIGUOUS:'返回多个全店汇总',
  TRAFFIC_METRIC_MISSING:'全店汇总缺少必要人数指标',TRAFFIC_METRIC_INVALID:'流量指标格式异常',TRAFFIC_METRIC_AMBIGUOUS:'流量指标重复'};
document.querySelector('#version').textContent=`扩展版本 ${chrome.runtime.getManifest().version}`;
async function refresh(){
  const {connection,lastCollection,collectionSteps}=await chrome.storage.local.get(['connection','lastCollection','collectionSteps']);
  if(collectionSteps){
    document.querySelector('#collection-status').textContent=['agent.collect_traffic','agent.collect_promo','agent.collect_orders'].map(kind=>{
      const item=collectionSteps[kind],name=kind==='agent.collect_traffic'?'全店流量':kind==='agent.collect_orders'?'订单':'推广';
      if(!item)return `${name}：尚未收到任务`;
      const state=item.state==='running'?'已收到任务，正在执行':item.state==='failed'?`${collectionErrors[item.error_code]||item.error_code}（${item.error_code} · ${item.stage||'未知阶段'}）`:'浏览器已读取，入库以工作台为准';
      const d=item.metric_diagnostic,labels={poi_view_uv:'曝光人数',poi_enter_uv:'进店人数',poi_ord_uv:'下单人数',poi_view_enter_rate:'曝光进店率',poi_enter_ord_rate:'进店下单率',poi_view_ord_rate:'曝光下单率'};
      const detail=d?`\n  返回结构：${d.data_type}；全店汇总数：${d.total_groups}；字段类型：`+Object.entries(d.fields||{}).map(([k,v])=>`${labels[k]||k}=${v}`).join('，'):'';
      const order=item.order_diagnostic,previous=order?.previous,probe=order?.probe;
      const lines=[`${name}：${state} · 门店 ${item.storeId||'未知'} · ${new Date(item.at).toLocaleString('zh-CN')}${detail}`];
      if(item.localProgress)lines.push('  进度接口暂不可用时，逐单 Excel 已保存至 '+item.localProgress.folder+'（'+item.localProgress.cause+'）');
      if(order?.afterSequence)lines.push(`  已处理 #${order.afterSequence}，等待下一单时停止，已采集 ${order.completed} 单`);
      else if(order)lines.push(`  停在 #${order.sequence}，此前已完成 ${order.completed} 单`);
      if(order?.checkpointFailed)lines.push('  写入本单错误码失败，诊断表保留最近一次已保存的进度。');
      if(order?.cleanupCode)lines.push(`  出错后关闭浮层时返回 ${order.cleanupCode}`);
      if(previous)lines.push(`  #${previous.sequence} 采到 ${previous.itemCount} 条商品，空订单字段：${previous.missingFields.join('、')||'无'}，商品行含空值的字段：${previous.missingItemFields.join('、')||'无'}`);
      if(probe)lines.push(`  上次查找浮层时，匹配标题 ${probe.titles} 个，可用标题 ${probe.activeTitles} 个，候选浮层 ${probe.panels} 个`);
      if(probe?.sequences?.length)lines.push('  匹配标题序号：'+probe.sequences.map(id=>'#'+id).join('、'));
      return lines.join('\n');
    }).join('\n');
  }else if(lastCollection){
    const title=lastCollection.kind==='agent.collect_promo'?'推广':lastCollection.kind==='agent.collect_traffic'?'全店流量':lastCollection.kind==='agent.collect_orders'?'订单':'商品';
    document.querySelector('#collection-status').textContent=`最近${title}采集 · ${new Date(lastCollection.at).toLocaleString('zh-CN')}：`+
      (lastCollection.error_code?`${lastCollection.error_code}（阶段：${lastCollection.stage||'未知'}）`:
       `浏览器已读取 ${lastCollection.parts.join('、')}；数据库是否入库以工作台为准。`);
  }
  status.textContent=connection?`已配对：${connection.name} (${connection.source_directory})。任务会自动打开采集页面，无需选择标签页或人工核验确认。连接状态以工作台为准。`:'尚未配对。启动本机连接程序并在工作台绑定 Chrome 账号后自动连接。';
}
refresh().catch(()=>{status.textContent='无法读取扩展状态，请重新加载扩展后重试。';});
document.querySelector('#order-sample').addEventListener('click',async()=>{
  const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
  await chrome.windows.create({url:chrome.runtime.getURL('order-sample.html')+'?tab='+(tab?.id||'')+'&view='+crypto.randomUUID(),type:'popup',width:960,height:820});
});
