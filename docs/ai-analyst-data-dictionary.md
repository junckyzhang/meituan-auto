AI 分析师采集与加工字段清单（2026-11-18）

按当前代码整理，不代表运行服务已部署或所有字段均已有真实采集值。

**范围与频率**

| 项目 | 说明 |
| --- | --- |
| 版本范围 | 按2026-11-18当前代码核对；此前部署受Docker权限限制，本清单不证明运行服务已经更新或每字段都有真实数据。 |
| 频率 | 分析师启用后每小时整点、半点采全店与推广；商品默认每日23:30；经营总结默认23:55，两个日任务时间可配置。日报使用截止槽日累计，不额外采收入或订单明细。 |
| 工作簿 | 每个渠道门店独立meituan_data.xlsx：流量15列、推广19列、商品6列、半小时分析94列；134是物理列条目数，包含重复字段，并非134个独立指标。 |
| 自动落表范围 | 半小时报告完成后触发Excel同步；商品原始行随手动下载或下一次半小时Excel同步投影。库存预警、采购建议保存在agent_reports.content，未独立导出为Excel明细。 |
| 自然流量 | 仅采全店和推广；无独立自然流量字段，也不直接用全店UV减广告次数推算自然流量。 |
| 样本有效性 | 同槽最早有效样本；采集时间在槽后10分钟内；相邻两槽实际间隔30分钟±2分钟，同日；跨来源当前点与上一点各相差<=2分钟；日/周同比偏移差<=2分钟。 |
| 空值 | 缺少样本、跨日、累计计数回退、错位、分母0记空；前端和播报显示暂无。单均成本是例外：有数据但下单人数0沿用旧约定记0，不代表真实0成本。 |
| 比例 | 百分数存数值，例如13.37表示13.37%；比例差用百分点；两个付费占比可大于100%。 |
| 历史 | 同比取本店数据库快照；保留的旧Excel历史行不会自动导入为比较基数。 |
| 舍入 | 比率/CPC/单均成本保留2位；差值一般保留4位；库存日均2位、剩余天数1位、建议补货为整数。 |
| 播报范围 | 半小时播报为分析表的子集：流量计数、两项转化率、推广计数/配置/成本/占比；部分已落表字段如曝光→下单率及推广同比未逐项播报。 |
| 尚无采集项 | 当前未采营业额/GMV、实收、利润、客单价、订单明细/真实订单笔数、广告归因订单/收入/ROI、逐计划预算、完整定向明细、真实调价执行结果。 |

**采集及归一化业务字段**

| 字段名 | 中文含义 | 单位 | 来源/加工 | 说明 |
| --- | --- | --- | --- | --- |
| poi_view_uv | 全店曝光人数 | 人 | funnelChart：groupId=total 下同名 index 的 value | 当日累计 UV；不是独立采集的自然流量 |
| poi_enter_uv | 全店进店人数 | 人 | funnelChart：groupId=total 下同名 index 的 value | 当日累计 UV |
| poi_ord_uv | 全店下单人数 | 人 | funnelChart：groupId=total 下同名 index 的 value | 下单人数，不等同订单笔数 |
| poi_view_enter_rate | 曝光→进店率 | % | 优先平台同名指标；缺失时 poi_enter_uv / poi_view_uv ×100 | 累计转化率；分母0无计算值 |
| poi_enter_ord_rate | 进店→下单率 | % | 优先平台同名指标；缺失时 poi_ord_uv / poi_enter_uv ×100 | 累计转化率；分母0无计算值 |
| poi_view_ord_rate | 曝光→下单率 | % | 优先平台同名指标；缺失时 poi_ord_uv / poi_view_uv ×100 | 已落表；当前半小时播报不单独列此行 |
| ad_cost | 推广花费 | 元 | today/info：data.cost | 当日累计 |
| ad_show | 推广曝光量 | 次 | today/info：data.showCount | 当日累计广告展现次数；不是去重人数 |
| ad_click | 推广进店量 | 次 | today/info：data.clickCount | 当日累计广告点击次数；播报名称为推广进店量 |
| ad_click_rate | 推广进店率 | % | today/info：data.clickRate；缺失时 ad_click / ad_show ×100 | 平台值直接使用，程序假定其为百分数 |
| ad_bid | 推广基础出价 | 元 | plan/r/list：首个 planAndUnitList 的首个 bidInfos.bid ÷100 | 仅取首个计划首个出价项，不是所有计划明细 |
| ad_orient_product | 商品定向加价 | 元 | orient/query：customProducts、seasonalGoods 中最大 price ÷100 | 采集端归一化汇总，非逐条定向明细 |
| ad_orient_other | 其他定向加价 | 元 | orient/query：各支持类别先取最大 price，再求和 ÷100 | 支持 highConsumeLevel/orderBusyTime/keyword/category/consumeLevel/search |
| ad_cost_per_click | 人均进店成本/CPC | 元/次 | ad_cost / ad_click，保留2位小数 | 采集快照保留原 CPC 口径；新报告分析层改为 ad_click / ad_cost，零输入返回0 |
| ad_final_bid_range | 最终推广出价范围 | 元，文本 | commonInfo.minBid/100 到 (maxBid+productOrientMaxBid)/100 | 范围字符串如0.5-3.2，不是实际每次竞价成交价 |
| ad_order_roi | 单均成本 | 元/下单人 | ad_cost / poi_ord_uv，保留2位小数 | 分析加工生成；历史字段名包含ROI，但不是投入产出比；零下单沿用旧约定显示0 |
| sku_id | 商品ID | 文本 | productList[].id 转字符串 | 当前为商品/SPU层ID，不是wmProductSkus子SKU的逐条ID |
| name | 商品名称 | 文本 | productList[].name | 商品列表名称 |
| month_sale | 商品月销量 | 件（平台口径） | productList[].sellCount | 月销口径，不是当天销量；无效数值记空 |
| stock | 商品库存合计 | 件（平台口径） | productList[].wmProductSkus[].stock 的有效非负数求和 | 只汇总可用子SKU库存；全缺失时为空，部分缺失时不会推算补齐 |

**新增两个付费占比**

| 字段名 | 中文含义 | 单位 | 公式 | 说明 |
| --- | --- | --- | --- | --- |
| paid_traffic_share | 付费流量占比 | % | ad_show_interval / poi_view_uv_interval ×100 | 只计算时段占比；可超过100%；分母0或采样未对齐为空 |
| paid_entry_share | 付费进店占比 | % | ad_click_interval / poi_enter_uv_interval ×100 | 只计算时段占比；分母0或采样未对齐为空 |

**库存与采购加工结果**

| 字段 | 中文含义 | 单位 | 公式 | 存储说明 |
| --- | --- | --- | --- | --- |
| summary.total | 商品总数 | 个 | 本次已采集商品列表长度 | 报告数据库；非商品表新增列 |
| summary.has_sale | 有销量商品数 | 个 | month_sale >0 的商品数量 |  |
| summary.sale_sum | 月销合计 | 件 | 所有有效 month_sale 求和 | 缺失月销不参与求和 |
| summary.stock_sum | 库存合计 | 件 | 所有有效 stock 求和 | 缺失库存不参与求和 |
| summary.out_of_stock | 缺货商品数 | 个 | stock ==0 的商品数量 | 缺失库存不算0 |
| alerts[].sku_id/name/month_sale/stock | 预警商品原字段 | 见商品字段 | 继承商品基础字段 | 只包含满足预警且建议补货>0的商品 |
| alerts[].daily | 估算日均销量 | 件/天 | max(月销/30, max(0,本次月销−上次月销)/间隔天数)，保留2位 | 日销量估计，不是交易流水统计 |
| alerts[].days_left | 预计剩余销售天数 | 天 | stock / 未舍入daily，输出保留1位 | 先以未舍入值判断<=5天 |
| alerts[].suggested | 建议补货量 | 件 | max(0, int(round(未舍入daily×(5+7)−stock))) | 仅月销>0、库存有效、剩余<=5天且建议>0进入预警；按days_left排序 |
| top[] | 月销Top50 | 商品列表 | 有效 month_sale 降序，取前50项 | 含sku_id/name/month_sale/stock；不是新的Excel工作表 |

**快照与报告辅助字段**

| 字段路径 | 含义 | 类型 | 说明 |
| --- | --- | --- | --- |
| collection_snapshots.command_id | 采集任务ID | UUID | 任务关联与去重 |
| collection_snapshots.workspace_id/channel_store_id/agent_id/cookie_id | 所属组织/门店/Agent/会话引用 | UUID | 数据库关联键；cookie_id是引用编号，不是Cookie内容 |
| collection_snapshots.dataset | 数据类别 | traffic/promo/products | 分别对应全店流量/推广/商品 |
| collection_snapshots.collected_at/received_at | 采集/接收时间 | 带时区时间 | 保留真实采样时间与后端入库时间 |
| snapshot.observed_store_id | 页面核验门店ID | 文本 | 当前页面右上角显示的门店编号 |
| snapshot.metrics | 采集后规范化指标 | 对象 | 上列业务字段；不是平台原始响应全文 |
| snapshot.parts | 已取得接口类别 | 列表 | funnel；today/plans/orient；products |
| snapshot.quality | 采集完整性 | complete/partial | 流量/推广按必需计数与接口类别判断；商品按分页与总数判断 |
| products.metrics.total/pages/expected_pages | 商品总数/已采页数/预计页数 | 整数 | 完整性校验；商品表不增加这些列 |
| identity_evidence.method/observed_store_id/observed_at/parts | 本次身份核验 | 对象 | page_header方法、实际门店编号、核验时间、响应类别 |
| agent_reports.id/cycle_id/kind/slot | 报告ID/周期ID/报告类型/计划时间 | 元数据 | traffic_halfhour/business_daily/inventory_daily |
| content.window_start/window_end/timezone/quality | 报告窗口/时区/质量 | 元数据 | 与门店当地时间对应 |
| content.datasets.<来源>.status/snapshot_id/collected_at/previous_snapshot_id/baseline_ids | 来源状态和快照关联 | 对象 | status=ready/missing；baseline_ids含yesterday/last_week |
| content.datasets.<来源>.metrics.<指标>.value/interval/delta | 累计/时段/累计增量 | 数值或空 | 与分析表基础字段、_interval、_delta对应；配置项时段值为空 |
| content.datasets.<来源>.metrics.<指标>.<比较>.baseline/difference/percent/reason | 同比比较详情 | 对象 | 比较=yesterday/last_week/interval_yesterday/interval_last_week；percent=(当前−基数)/基数×100；基数0时percent空，difference仍可计算 |
| 比较详情.percentage_points | 率的百分点差 | 百分点 | 对_rate指标添加；等于difference |
| content.datasets.promo.interval.cpc | 时段人均进店指标别名 | 人/元 | 同ad_cost_per_click_interval；原调价策略按转化率及单均成本判断 |
| content.table | 已保存半小时分析行 | 94字段对象 | 与半小时分析数据表一致；日报也复用分析计算，但不另写一行半小时表 |
| content.conclusions/recommendations/notes | 分析结论/建议/口径备注 | 文本列表 | 当前为确定性计算及规则文本 |
| content.workbook_state | 半小时Excel落表状态 | pending/saved/failed | 待落表/已落表/落表失败；saved后允许半小时播报 |
| content.broadcast_text | 半小时店长播报预览 | 文本 | 根据已保存分析表生成 |
| content.bid_actions[] | 投手建议附加信息 | 对象 | operation/reason/plan_id/before/target/evidence{clicks,cpc,spend}/executable/execution_reason；条件不足时部分字段缺省；不是分析师采集到的真实调价记录 |

**流量数据：完整 15 列，按实际列序**

| 序号 | 字段名 | 中文含义 | 单位 | 来源/公式 | 说明 |
| --- | --- | --- | --- | --- | --- |
| 1 | ts | 时段时间 | 本地日期时间 | 门店时区下向下对齐整点/半点，YYYY-MM-DD HH:mm | 报表时间，不等于精确采集时间 |
| 2 | date | 日期 | 本地日期 | ts 的日期部分 | 按门店时区 |
| 3 | poi_view_uv | 全店曝光人数 | 人 | funnelChart：groupId=total 下同名 index 的 value | 当日累计 UV；不是独立采集的自然流量 |
| 4 | poi_enter_uv | 全店进店人数 | 人 | funnelChart：groupId=total 下同名 index 的 value | 当日累计 UV |
| 5 | poi_ord_uv | 全店下单人数 | 人 | funnelChart：groupId=total 下同名 index 的 value | 下单人数，不等同订单笔数 |
| 6 | poi_view_enter_rate | 曝光→进店率 | % | 优先平台同名指标；缺失时 poi_enter_uv / poi_view_uv ×100 | 累计转化率；分母0无计算值 |
| 7 | poi_enter_ord_rate | 进店→下单率 | % | 优先平台同名指标；缺失时 poi_ord_uv / poi_enter_uv ×100 | 累计转化率；分母0无计算值 |
| 8 | poi_view_ord_rate | 曝光→下单率 | % | 优先平台同名指标；缺失时 poi_ord_uv / poi_view_uv ×100 | 已落表；当前半小时播报不单独列此行 |
| 9 | delta_poi_view_uv | 全店曝光人数累计增量 | 人 | poi_view_uv本期累计值 − 上一期累计值 | 计数回退/跨日/缺采为空；当日累计 UV；不是独立采集的自然流量 |
| 10 | delta_poi_enter_uv | 全店进店人数累计增量 | 人 | poi_enter_uv本期累计值 − 上一期累计值 | 计数回退/跨日/缺采为空；当日累计 UV |
| 11 | delta_poi_ord_uv | 全店下单人数累计增量 | 人 | poi_ord_uv本期累计值 − 上一期累计值 | 计数回退/跨日/缺采为空；下单人数，不等同订单笔数 |
| 12 | delta_poi_view_enter_rate | 曝光→进店率累计增量 | 百分点 | poi_view_enter_rate本期累计值 − 上一期累计值 | 累计比率或成本差值；累计转化率；分母0无计算值 |
| 13 | delta_poi_enter_ord_rate | 进店→下单率累计增量 | 百分点 | poi_enter_ord_rate本期累计值 − 上一期累计值 | 累计比率或成本差值；累计转化率；分母0无计算值 |
| 14 | delta_poi_view_ord_rate | 曝光→下单率累计增量 | 百分点 | poi_view_ord_rate本期累计值 − 上一期累计值 | 累计比率或成本差值；已落表；当前半小时播报不单独列此行 |
| 15 | prev_ts | 前一有效时段 | 本地日期时间 | 同来源三个主要计数均可算增量时写窗口起点，否则为空 | 不得把跨日或缺采前记录当连续半小时 |

**推广数据：完整 19 列，按实际列序**

| 序号 | 字段名 | 中文含义 | 单位 | 来源/公式 | 说明 |
| --- | --- | --- | --- | --- | --- |
| 1 | ts | 时段时间 | 本地日期时间 | 门店时区下向下对齐整点/半点，YYYY-MM-DD HH:mm | 报表时间，不等于精确采集时间 |
| 2 | date | 日期 | 本地日期 | ts 的日期部分 | 按门店时区 |
| 3 | ad_cost | 推广花费 | 元 | today/info：data.cost | 当日累计 |
| 4 | ad_show | 推广曝光量 | 次 | today/info：data.showCount | 当日累计广告展现次数；不是去重人数 |
| 5 | ad_click | 推广进店量 | 次 | today/info：data.clickCount | 当日累计广告点击次数；播报名称为推广进店量 |
| 6 | ad_click_rate | 推广进店率 | % | today/info：data.clickRate；缺失时 ad_click / ad_show ×100 | 平台值直接使用，程序假定其为百分数 |
| 7 | ad_bid | 推广基础出价 | 元 | plan/r/list：首个 planAndUnitList 的首个 bidInfos.bid ÷100 | 仅取首个计划首个出价项，不是所有计划明细 |
| 8 | ad_orient_product | 商品定向加价 | 元 | orient/query：customProducts、seasonalGoods 中最大 price ÷100 | 采集端归一化汇总，非逐条定向明细 |
| 9 | ad_orient_other | 其他定向加价 | 元 | orient/query：各支持类别先取最大 price，再求和 ÷100 | 支持 highConsumeLevel/orderBusyTime/keyword/category/consumeLevel/search |
| 10 | ad_cost_per_click | 累计人均进店成本（用户指定口径） | 人/元 | ad_click / ad_cost，保留2位小数 | 分子或分母为0返回0；缺采为空；覆盖旧采集端的反向CPC |
| 11 | ad_final_bid_range | 最终推广出价范围 | 元，文本 | commonInfo.minBid/100 到 (maxBid+productOrientMaxBid)/100 | 范围字符串如0.5-3.2，不是实际每次竞价成交价 |
| 12 | ad_order_roi | 单均成本 | 元/下单人 | ad_cost / poi_ord_uv，保留2位小数 | 分析加工生成；历史字段名包含ROI，但不是投入产出比；零下单沿用旧约定显示0 |
| 13 | delta_ad_cost | 推广花费累计增量 | 元 | ad_cost本期累计值 − 上一期累计值 | 计数回退/跨日/缺采为空；当日累计 |
| 14 | delta_ad_show | 推广曝光量累计增量 | 次 | ad_show本期累计值 − 上一期累计值 | 计数回退/跨日/缺采为空；当日累计广告展现次数；不是去重人数 |
| 15 | delta_ad_click | 推广进店量累计增量 | 次 | ad_click本期累计值 − 上一期累计值 | 计数回退/跨日/缺采为空；当日累计广告点击次数；播报名称为推广进店量 |
| 16 | delta_ad_order_roi | 单均成本累计增量 | 元/下单人 | ad_order_roi本期累计值 − 上一期累计值 | 累计比率或成本差值；分析加工生成；历史字段名包含ROI，但不是投入产出比；零下单沿用旧约定显示0 |
| 17 | prev_ts | 前一有效时段 | 本地日期时间 | 同来源三个主要计数均可算增量时写窗口起点，否则为空 | 不得把跨日或缺采前记录当连续半小时 |
| 18 | paid_traffic_share | 付费流量占比 | % | ad_show_interval / poi_view_uv_interval ×100 | 只计算时段占比；可超过100%；分母0或采样未对齐为空 |
| 19 | paid_entry_share | 付费进店占比 | % | ad_click_interval / poi_enter_uv_interval ×100 | 只计算时段占比；分母0或采样未对齐为空 |

**商品数据：完整 6 列，按实际列序**

| 序号 | 字段名 | 中文含义 | 单位 | 来源/公式 | 说明 |
| --- | --- | --- | --- | --- | --- |
| 1 | ts | 时段时间 | 本地日期时间 | 门店时区下向下对齐整点/半点，YYYY-MM-DD HH:mm | 报表时间，不等于精确采集时间 |
| 2 | date | 日期 | 本地日期 | ts 的日期部分 | 按门店时区 |
| 3 | sku_id | 商品ID | 文本 | productList[].id 转字符串 | 当前为商品/SPU层ID，不是wmProductSkus子SKU的逐条ID |
| 4 | name | 商品名称 | 文本 | productList[].name | 商品列表名称 |
| 5 | month_sale | 商品月销量 | 件（平台口径） | productList[].sellCount | 月销口径，不是当天销量；无效数值记空 |
| 6 | stock | 商品库存合计 | 件（平台口径） | productList[].wmProductSkus[].stock 的有效非负数求和 | 只汇总可用子SKU库存；全缺失时为空，部分缺失时不会推算补齐 |

**半小时分析数据：完整 94 列，按实际列序**

| 序号 | 字段名 | 中文含义 | 单位 | 来源/公式 | 说明 |
| --- | --- | --- | --- | --- | --- |
| 1 | ts | 时段时间 | 本地日期时间 | 门店时区下向下对齐整点/半点，YYYY-MM-DD HH:mm | 报表时间，不等于精确采集时间 |
| 2 | date | 日期 | 本地日期 | ts 的日期部分 | 按门店时区 |
| 3 | window_start | 统计窗口起点 | 本地日期时间 | ts − 30分钟 | 即使缺采也保留计划窗口 |
| 4 | quality | 数据状态 | 枚举 | complete / partial | 报告另有missing；完整不保证具有所有同比历史或每个可选指标 |
| 5 | poi_view_uv | 全店曝光人数 | 人 | funnelChart：groupId=total 下同名 index 的 value | 当日累计 UV；不是独立采集的自然流量 |
| 6 | poi_view_uv_interval | 全店曝光人数 · 时段值 | 人 | 本期累计曝光人数 − 上一有效半小时累计曝光人数 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 7 | poi_view_uv_delta | 全店曝光人数 · 累计增量 | 人 | poi_view_uv本期累计 − 上期累计 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 8 | poi_view_uv_yesterday | 全店曝光人数 · 累计较昨日差值 | 人 | poi_view_uv当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 9 | poi_view_uv_last_week | 全店曝光人数 · 累计较7日前差值 | 人 | poi_view_uv当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 10 | poi_view_uv_interval_yesterday | 全店曝光人数 · 时段较昨日差值 | 人 | poi_view_uv_interval当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 11 | poi_view_uv_interval_last_week | 全店曝光人数 · 时段较7日前差值 | 人 | poi_view_uv_interval当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 12 | poi_enter_uv | 全店进店人数 | 人 | funnelChart：groupId=total 下同名 index 的 value | 当日累计 UV |
| 13 | poi_enter_uv_interval | 全店进店人数 · 时段值 | 人 | 本期累计进店人数 − 上一有效半小时累计进店人数 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 14 | poi_enter_uv_delta | 全店进店人数 · 累计增量 | 人 | poi_enter_uv本期累计 − 上期累计 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 15 | poi_enter_uv_yesterday | 全店进店人数 · 累计较昨日差值 | 人 | poi_enter_uv当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 16 | poi_enter_uv_last_week | 全店进店人数 · 累计较7日前差值 | 人 | poi_enter_uv当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 17 | poi_enter_uv_interval_yesterday | 全店进店人数 · 时段较昨日差值 | 人 | poi_enter_uv_interval当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 18 | poi_enter_uv_interval_last_week | 全店进店人数 · 时段较7日前差值 | 人 | poi_enter_uv_interval当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 19 | poi_ord_uv | 全店下单人数 | 人 | funnelChart：groupId=total 下同名 index 的 value | 下单人数，不等同订单笔数 |
| 20 | poi_ord_uv_interval | 全店下单人数 · 时段值 | 人 | 本期累计下单人数 − 上一有效半小时累计下单人数 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 21 | poi_ord_uv_delta | 全店下单人数 · 累计增量 | 人 | poi_ord_uv本期累计 − 上期累计 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 22 | poi_ord_uv_yesterday | 全店下单人数 · 累计较昨日差值 | 人 | poi_ord_uv当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 23 | poi_ord_uv_last_week | 全店下单人数 · 累计较7日前差值 | 人 | poi_ord_uv当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 24 | poi_ord_uv_interval_yesterday | 全店下单人数 · 时段较昨日差值 | 人 | poi_ord_uv_interval当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 25 | poi_ord_uv_interval_last_week | 全店下单人数 · 时段较7日前差值 | 人 | poi_ord_uv_interval当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 26 | poi_view_enter_rate | 曝光→进店率 | % | 优先平台同名指标；缺失时 poi_enter_uv / poi_view_uv ×100 | 累计转化率；分母0无计算值 |
| 27 | poi_view_enter_rate_interval | 曝光→进店率 · 时段值 | % | poi_enter_uv_interval / poi_view_uv_interval ×100 | 使用有效匹配采样；缺采、错位或缺少基数时为空。比率重新用时段分子/分母计算，不等于累计率差值。 |
| 28 | poi_view_enter_rate_delta | 曝光→进店率 · 累计增量 | 百分点 | poi_view_enter_rate本期累计 − 上期累计 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 29 | poi_view_enter_rate_yesterday | 曝光→进店率 · 累计较昨日差值 | 百分点 | poi_view_enter_rate当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 30 | poi_view_enter_rate_last_week | 曝光→进店率 · 累计较7日前差值 | 百分点 | poi_view_enter_rate当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 31 | poi_view_enter_rate_interval_yesterday | 曝光→进店率 · 时段较昨日差值 | 百分点 | poi_view_enter_rate_interval当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 32 | poi_view_enter_rate_interval_last_week | 曝光→进店率 · 时段较7日前差值 | 百分点 | poi_view_enter_rate_interval当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 33 | poi_enter_ord_rate | 进店→下单率 | % | 优先平台同名指标；缺失时 poi_ord_uv / poi_enter_uv ×100 | 累计转化率；分母0无计算值 |
| 34 | poi_enter_ord_rate_interval | 进店→下单率 · 时段值 | % | poi_ord_uv_interval / poi_enter_uv_interval ×100 | 使用有效匹配采样；缺采、错位或缺少基数时为空。比率重新用时段分子/分母计算，不等于累计率差值。 |
| 35 | poi_enter_ord_rate_delta | 进店→下单率 · 累计增量 | 百分点 | poi_enter_ord_rate本期累计 − 上期累计 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 36 | poi_enter_ord_rate_yesterday | 进店→下单率 · 累计较昨日差值 | 百分点 | poi_enter_ord_rate当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 37 | poi_enter_ord_rate_last_week | 进店→下单率 · 累计较7日前差值 | 百分点 | poi_enter_ord_rate当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 38 | poi_enter_ord_rate_interval_yesterday | 进店→下单率 · 时段较昨日差值 | 百分点 | poi_enter_ord_rate_interval当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 39 | poi_enter_ord_rate_interval_last_week | 进店→下单率 · 时段较7日前差值 | 百分点 | poi_enter_ord_rate_interval当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 40 | poi_view_ord_rate | 曝光→下单率 | % | 优先平台同名指标；缺失时 poi_ord_uv / poi_view_uv ×100 | 已落表；当前半小时播报不单独列此行 |
| 41 | poi_view_ord_rate_interval | 曝光→下单率 · 时段值 | % | poi_ord_uv_interval / poi_view_uv_interval ×100 | 使用有效匹配采样；缺采、错位或缺少基数时为空。比率重新用时段分子/分母计算，不等于累计率差值。 |
| 42 | poi_view_ord_rate_delta | 曝光→下单率 · 累计增量 | 百分点 | poi_view_ord_rate本期累计 − 上期累计 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 43 | poi_view_ord_rate_yesterday | 曝光→下单率 · 累计较昨日差值 | 百分点 | poi_view_ord_rate当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 44 | poi_view_ord_rate_last_week | 曝光→下单率 · 累计较7日前差值 | 百分点 | poi_view_ord_rate当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 45 | poi_view_ord_rate_interval_yesterday | 曝光→下单率 · 时段较昨日差值 | 百分点 | poi_view_ord_rate_interval当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 46 | poi_view_ord_rate_interval_last_week | 曝光→下单率 · 时段较7日前差值 | 百分点 | poi_view_ord_rate_interval当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 47 | ad_cost | 推广花费 | 元 | today/info：data.cost | 当日累计 |
| 48 | ad_cost_interval | 推广花费 · 时段值 | 元 | 本期累计推广花费 − 上一有效半小时累计推广花费 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 49 | ad_cost_delta | 推广花费 · 累计增量 | 元 | ad_cost本期累计 − 上期累计 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 50 | ad_cost_yesterday | 推广花费 · 累计较昨日差值 | 元 | ad_cost当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 51 | ad_cost_last_week | 推广花费 · 累计较7日前差值 | 元 | ad_cost当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 52 | ad_cost_interval_yesterday | 推广花费 · 时段较昨日差值 | 元 | ad_cost_interval当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 53 | ad_cost_interval_last_week | 推广花费 · 时段较7日前差值 | 元 | ad_cost_interval当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 54 | ad_show | 推广曝光量 | 次 | today/info：data.showCount | 当日累计广告展现次数；不是去重人数 |
| 55 | ad_show_interval | 推广曝光量 · 时段值 | 次 | 本期累计广告展现次数 − 上一有效半小时累计广告展现次数 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 56 | ad_show_delta | 推广曝光量 · 累计增量 | 次 | ad_show本期累计 − 上期累计 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 57 | ad_show_yesterday | 推广曝光量 · 累计较昨日差值 | 次 | ad_show当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 58 | ad_show_last_week | 推广曝光量 · 累计较7日前差值 | 次 | ad_show当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 59 | ad_show_interval_yesterday | 推广曝光量 · 时段较昨日差值 | 次 | ad_show_interval当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 60 | ad_show_interval_last_week | 推广曝光量 · 时段较7日前差值 | 次 | ad_show_interval当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 61 | ad_click | 推广进店量 | 次 | today/info：data.clickCount | 当日累计广告点击次数；播报名称为推广进店量 |
| 62 | ad_click_interval | 推广进店量 · 时段值 | 次 | 本期累计广告点击次数 − 上一有效半小时累计广告点击次数 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 63 | ad_click_delta | 推广进店量 · 累计增量 | 次 | ad_click本期累计 − 上期累计 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 64 | ad_click_yesterday | 推广进店量 · 累计较昨日差值 | 次 | ad_click当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 65 | ad_click_last_week | 推广进店量 · 累计较7日前差值 | 次 | ad_click当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 66 | ad_click_interval_yesterday | 推广进店量 · 时段较昨日差值 | 次 | ad_click_interval当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 67 | ad_click_interval_last_week | 推广进店量 · 时段较7日前差值 | 次 | ad_click_interval当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 68 | ad_click_rate | 推广进店率 | % | today/info：data.clickRate；缺失时 ad_click / ad_show ×100 | 平台值直接使用，程序假定其为百分数 |
| 69 | ad_click_rate_interval | 推广进店率 · 时段值 | % | ad_click_interval / ad_show_interval ×100 | 使用有效匹配采样；缺采、错位或缺少基数时为空。比率重新用时段分子/分母计算，不等于累计率差值。 |
| 70 | ad_click_rate_delta | 推广进店率 · 累计增量 | 百分点 | ad_click_rate本期累计 − 上期累计 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 71 | ad_click_rate_yesterday | 推广进店率 · 累计较昨日差值 | 百分点 | ad_click_rate当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 72 | ad_click_rate_last_week | 推广进店率 · 累计较7日前差值 | 百分点 | ad_click_rate当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 73 | ad_click_rate_interval_yesterday | 推广进店率 · 时段较昨日差值 | 百分点 | ad_click_rate_interval当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 74 | ad_click_rate_interval_last_week | 推广进店率 · 时段较7日前差值 | 百分点 | ad_click_rate_interval当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 75 | ad_cost_per_click | 累计人均进店成本（用户指定口径） | 人/元 | ad_click / ad_cost，保留2位小数 | 分子或分母为0返回0；缺采为空；覆盖旧采集端的反向CPC |
| 76 | ad_cost_per_click_interval | 人均进店成本 · 时段值（用户指定口径） | 人/元 | ad_click_interval / ad_cost_interval | 分子或分母为0返回0；缺少有效采样或基数时为空。 |
| 77 | ad_cost_per_click_delta | 人均进店成本 · 累计增量 | 人/元 | ad_cost_per_click本期累计 − 上期累计 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 78 | ad_cost_per_click_yesterday | 人均进店成本 · 累计较昨日差值 | 人/元 | ad_cost_per_click当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 79 | ad_cost_per_click_last_week | 人均进店成本 · 累计较7日前差值 | 人/元 | ad_cost_per_click当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 80 | ad_cost_per_click_interval_yesterday | 人均进店成本/CPC · 时段较昨日差值 | 人/元 | ad_cost_per_click_interval当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 81 | ad_cost_per_click_interval_last_week | 人均进店成本/CPC · 时段较7日前差值 | 人/元 | ad_cost_per_click_interval当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 82 | ad_order_roi | 单均成本 | 元/下单人 | ad_cost / poi_ord_uv，保留2位小数 | 分析加工生成；历史字段名包含ROI，但不是投入产出比；零下单沿用旧约定显示0 |
| 83 | ad_order_roi_interval | 单均成本 · 时段值 | 元/下单人 | ad_cost_interval / poi_ord_uv_interval；零下单显示0，缺采为空 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 84 | ad_order_roi_delta | 单均成本 · 累计增量 | 元/下单人 | ad_order_roi本期累计 − 上期累计 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 85 | ad_order_roi_yesterday | 单均成本 · 累计较昨日差值 | 元/下单人 | ad_order_roi当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 86 | ad_order_roi_last_week | 单均成本 · 累计较7日前差值 | 元/下单人 | ad_order_roi当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 87 | ad_order_roi_interval_yesterday | 单均成本 · 时段较昨日差值 | 元/下单人 | ad_order_roi_interval当前值 − 昨日同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 88 | ad_order_roi_interval_last_week | 单均成本 · 时段较7日前差值 | 元/下单人 | ad_order_roi_interval当前值 − 7日前同时间槽/窗口值 | 使用有效匹配采样；缺采、错位或缺少基数时为空。 |
| 89 | ad_bid | 推广基础出价 | 元 | plan/r/list：首个 planAndUnitList 的首个 bidInfos.bid ÷100 | 仅取首个计划首个出价项，不是所有计划明细 |
| 90 | ad_orient_product | 商品定向加价 | 元 | orient/query：customProducts、seasonalGoods 中最大 price ÷100 | 采集端归一化汇总，非逐条定向明细 |
| 91 | ad_orient_other | 其他定向加价 | 元 | orient/query：各支持类别先取最大 price，再求和 ÷100 | 支持 highConsumeLevel/orderBusyTime/keyword/category/consumeLevel/search |
| 92 | ad_final_bid_range | 最终推广出价范围 | 元，文本 | commonInfo.minBid/100 到 (maxBid+productOrientMaxBid)/100 | 范围字符串如0.5-3.2，不是实际每次竞价成交价 |
| 93 | paid_traffic_share | 付费流量占比 | % | ad_show_interval / poi_view_uv_interval ×100 | 只计算时段占比；可超过100%；分母0或采样未对齐为空 |
| 94 | paid_entry_share | 付费进店占比 | % | ad_click_interval / poi_enter_uv_interval ×100 | 只计算时段占比；分母0或采样未对齐为空 |

**代码依据**

`backend/app/collection.py`、`chrome-extension/policy.mjs`、`chrome-extension/products.mjs`、`backend/app/halfhour.py`、`backend/app/inventory.py`、`backend/app/collection_export.py`、`backend/app/operations.py`、`backend/app/halfhour_message.py`。
