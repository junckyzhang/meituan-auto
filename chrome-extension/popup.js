const status=document.querySelector('#status');
const trafficErrors={TRAFFIC_API_REJECTED:'流量接口返回业务错误',TRAFFIC_RESPONSE_FORMAT_INVALID:'流量接口结构不兼容',
  TRAFFIC_TOTAL_MISSING:'未收到全店汇总数据',TRAFFIC_TOTAL_AMBIGUOUS:'返回多个全店汇总',
  TRAFFIC_METRIC_MISSING:'全店汇总缺少必要人数指标',TRAFFIC_METRIC_INVALID:'流量指标格式异常',TRAFFIC_METRIC_AMBIGUOUS:'流量指标重复'};
document.querySelector('#version').textContent=`扩展版本 ${chrome.runtime.getManifest().version}`;
async function refresh(){
  const {connection,lastCollection,collectionSteps}=await chrome.storage.local.get(['connection','lastCollection','collectionSteps']);
  if(collectionSteps){
    document.querySelector('#collection-status').textContent=['agent.collect_traffic','agent.collect_promo'].map(kind=>{
      const item=collectionSteps[kind],name=kind==='agent.collect_traffic'?'全店流量':'推广';
      if(!item)return `${name}：尚未收到任务`;
      const state=item.state==='running'?'已收到任务，正在执行':item.state==='failed'?`${trafficErrors[item.error_code]||item.error_code}（${item.error_code} · ${item.stage||'未知阶段'}）`:'浏览器已读取，入库以工作台为准';
      const d=item.metric_diagnostic,labels={poi_view_uv:'曝光人数',poi_enter_uv:'进店人数',poi_ord_uv:'下单人数',poi_view_enter_rate:'曝光进店率',poi_enter_ord_rate:'进店下单率',poi_view_ord_rate:'曝光下单率'};
      const detail=d?`\n  返回结构：${d.data_type}；全店汇总数：${d.total_groups}；字段类型：`+Object.entries(d.fields||{}).map(([k,v])=>`${labels[k]||k}=${v}`).join('，'):'';
      return `${name}：${state} · 门店 ${item.storeId||'未知'} · ${new Date(item.at).toLocaleString('zh-CN')}${detail}`;
    }).join('\n');
  }else if(lastCollection){
    const title=lastCollection.kind==='agent.collect_promo'?'推广':lastCollection.kind==='agent.collect_traffic'?'全店流量':'商品';
    document.querySelector('#collection-status').textContent=`最近${title}采集 · ${new Date(lastCollection.at).toLocaleString('zh-CN')}：`+
      (lastCollection.error_code?`${lastCollection.error_code}（阶段：${lastCollection.stage||'未知'}）`:
       `浏览器已读取 ${lastCollection.parts.join('、')}；数据库是否入库以工作台为准。`);
  }
  status.textContent=connection?`已配对：${connection.name} (${connection.source_directory})。任务会自动打开采集页面，无需选择标签页或人工核验确认。连接状态以工作台为准。`:'尚未配对。启动本机连接程序并在工作台绑定 Chrome 账号后自动连接。';
}
refresh().catch(()=>{status.textContent='无法读取扩展状态，请重新加载扩展后重试。';});
