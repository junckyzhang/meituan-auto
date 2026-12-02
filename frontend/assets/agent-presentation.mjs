// Shared labels for the Agent cards and their business panels.
export const agentPresentation={
  manager:{title:'经营播报与飞书群',entry:'飞书机器人与播报配置',icon:'报',
    summary:'汇总分析结果，把经营与库存信息送达指定飞书群。',
    features:['飞书机器人与接收群','日经营总结 · 库存预计盘点','半小时流量播报 · 发送记录'],
    note:'投流操作播报待真实执行结果接入。'},
  analyst:{title:'定时采集与经营分析',entry:'采集计划与分析报告',icon:'析',
    summary:'每半小时采集全店与付费流量，每日生成商品库存建议。',
    features:['全店流量＋付费流量','昨日 / 上周同时段对比','商品采集 · 原方案库存预警与采购建议','23:50 当日订单采集 · 最新数据覆盖'],
    note:'采集需要本店 Chrome 连接在线。'},
  bidder:{title:'投放策略与执行',entry:'预算、出价与调价策略',icon:'投',
    summary:'设置每日预算和推广出价，按原转化率、进店人数及单均成本规则评估调价。',
    features:['每日预算 · 推广出价','时段进店转化率 · 进店用户数','时段单均成本 · 原加降价规则'],
    note:'支持预算与出价执行，保存后刷新页面核验结果。'}
};
export function operationsLoadError(error){
  if(error.status===404)return '当前后台未提供新版 Agent 功能接口。请更新工作台服务后点击“重新加载功能”。';
  if(error.status===503||error.code==='DATABASE_UNAVAILABLE')return '业务数据暂不可用，可能是数据库未就绪或更新尚未完成。请检查服务和数据库迁移后重试。';
  return error.message||'业务功能加载失败，请重试。';
}
