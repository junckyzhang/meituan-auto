"""Render only the persisted analysis table; never re-query live counters at send time."""

def halfhour_text(store_name,content):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    row=content['table']
    zone=ZoneInfo(content.get('timezone') or 'Asia/Shanghai')
    def local(value):
        at=datetime.fromisoformat(value.replace('Z','+00:00'))
        # Workbook timestamps without an offset already represent store local time.
        return at.replace(tzinfo=zone) if at.tzinfo is None else at.astimezone(zone)
    end=local(content.get('window_end',row['ts']));start=local(row['window_start'])
    stamp=end.strftime('%Y-%m-%d %H:%M:%S') if content.get('trigger_source')=='manual' else end.strftime('%Y-%m-%d %H:%M')
    window=start.strftime('%H:%M:%S')+' → '+end.strftime('%H:%M:%S') if content.get('trigger_source')=='manual' else start.strftime('%H:%M')+' → '+end.strftime('%H:%M')
    def number(value,digits=0,signed=False,unit=''):
        if value is None:return '暂无'
        prefix='+' if signed and value>0 else ''
        return prefix+f'{value:.{digits}f}'+unit
    def trend(value,digits=0,signed=True,unit=''):
        if value is None:return '暂无'
        return number(value,digits,signed,unit)+' '+('📈' if value>0 else '📉' if value<0 else '➡️')
    def comparisons(key,interval=False,rate=False):
        prefix=key+('_interval' if interval else '')
        unit='个百分点' if rate else ''
        return '  同比昨日 '+trend(row.get(prefix+'_yesterday'),2 if rate else 0,unit=unit)+'  同比7日前 '+trend(row.get(prefix+'_last_week'),2 if rate else 0,unit=unit)
    lines=[f"📊 美团半小时报告 · {stamp}",f'门店：{store_name}','── 流量数据 ──',
           f"窗口：{window}"]
    from backend.app.collection_errors import failure_line
    if content.get('trigger_source')=='manual':lines.insert(2,'来源：手动采集')
    traffic_failure=failure_line(content,'traffic')
    if traffic_failure:lines.append(traffic_failure)
    for key,title in [('poi_view_uv','曝光人数'),('poi_enter_uv','进店人数'),('poi_ord_uv','下单人数')]:
        lines.extend([title+'　时段 '+trend(row.get(key+'_interval'))+comparisons(key,True),
                      '　　　　　累计 '+number(row.get(key))+comparisons(key)])
    for key,title in [('poi_view_enter_rate','曝光→进店率'),('poi_enter_ord_rate','进店→下单率')]:
        lines.extend([title+'　时段 '+trend(row.get(key+'_interval'),2,False,'%')+comparisons(key,True,True),
                      '　　　　　　　累计 '+number(row.get(key),2,unit='%')+'　增量 '+trend(row.get(key+'_delta'),2,unit='个百分点')])
    lines.extend(['','── 推广消耗 ──',f"窗口：{window}"])
    promo_failure=failure_line(content,'promo')
    if promo_failure:lines.append(promo_failure)
    for key,title in [('ad_cost','推广花费(元)'),('ad_show','推广曝光量'),('ad_click','推广进店量')]:
        digits=2 if key=='ad_cost' else 0
        extra=''
        if key in ('ad_show','ad_click'):
            share,label=('paid_traffic_share','付费流量占比') if key=='ad_show' else ('paid_entry_share','付费进店占比')
            extra='  '+label+' '+trend(row.get(share),2,False,'%')
        lines.extend([title+'　时段 '+trend(row.get(key+'_interval'),digits)+extra,
                      '　　　　　累计 '+number(row.get(key),digits)+'　增量 '+trend(row.get(key+'_delta'),digits)])
    lines.extend(['进店率　时段 '+trend(row.get('ad_click_rate_interval'),2,False,'%'),
                  '　　　　累计 '+number(row.get('ad_click_rate'),2,unit='%')+'　增量 '+trend(row.get('ad_click_rate_delta'),2,unit='个百分点')])
    for key,title in [('ad_bid','推广出价(元)'),('ad_orient_product','商品定向加价(元)'),('ad_orient_other','其他定向加价(元)')]:lines.append(title+'　'+number(row.get(key),2))
    lines.append('最终推广出价(元)　'+str(row.get('ad_final_bid_range') or '暂无'))
    for key,title in [('ad_cost_per_click','人均进店成本(元)'),('ad_order_roi','单均成本(元/单)')]:
        if key=='ad_cost_per_click' and content.get('interval_cost_formula')=='entries_per_spend':
            unit='人/元' if content.get('cumulative_cost_formula')=='entries_per_spend' else '元/人'
            lines.extend(['人均进店成本　时段 '+trend(row.get(key+'_interval'),2)+' 人/元',
                          '　　　　　　　　累计 '+number(row.get(key),2)+' '+unit+'　增量 '+trend(row.get(key+'_delta'),2)])
        else:
            lines.extend([title+'　时段 '+trend(row.get(key+'_interval'),2),
                          '　　　　　　　　累计 '+number(row.get(key),2)+'　增量 '+trend(row.get(key+'_delta'),2)])
    lines.extend(['','── 自动调价 ──'])
    from backend.app.bid_presentation import bid_summary
    actions=content.get('bid_actions',[])
    if not actions:lines.append('暂无调价评估')
    summaries=[]
    for action in actions:
        for summary in bid_summary(action):
            if summary not in summaries:summaries.append(summary)
    lines.extend(summaries)
    return '\n'.join(lines)
