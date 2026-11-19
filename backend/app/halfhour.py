"""One deterministic table for half-hour analysis, workbook projection and broadcasts."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import math

COUNTS = {'traffic': ('poi_view_uv','poi_enter_uv','poi_ord_uv'), 'promo': ('ad_cost','ad_show','ad_click')}
RATIOS = {'traffic': {'poi_view_enter_rate':('poi_enter_uv','poi_view_uv',100),
                     'poi_enter_ord_rate':('poi_ord_uv','poi_enter_uv',100),
                     'poi_view_ord_rate':('poi_ord_uv','poi_view_uv',100)},
          'promo': {'ad_click_rate':('ad_click','ad_show',100), 'ad_cost_per_click':('ad_cost','ad_click',1)}}
CONFIGS = ('ad_bid','ad_orient_product','ad_orient_other','ad_final_bid_range')
METRICS = (*COUNTS['traffic'],*RATIOS['traffic'],*COUNTS['promo'],*RATIOS['promo'],'ad_order_roi')
SHARES = ('paid_traffic_share','paid_entry_share')
TABLE_SHEET = '半小时分析数据'
TABLE_COLUMNS = ['ts','date','window_start','quality'] + [key+suffix for key in METRICS for suffix in
    ('','_interval','_delta','_yesterday','_last_week','_interval_yesterday','_interval_last_week')] + list(CONFIGS) + list(SHARES)


def numeric(value):
    return not isinstance(value,bool) and isinstance(value,(int,float)) and math.isfinite(value)


def ratio(num,den,scale=1,zero=None):
    if not numeric(num) or not numeric(den) or den<0:return None
    return round(num/den*scale,2) if den else zero


def difference(value,old):
    return round(value-old,4) if numeric(value) and numeric(old) else None


def compare(value,old):
    diff=difference(value,old)
    return {'baseline':old,'difference':diff,'percent':round(diff/old*100,2) if diff is not None and old else None,
            'reason':'missing_baseline' if diff is None else 'zero_baseline' if old==0 else None}


class HalfhourSeries:
    def __init__(self,records,tz):
        self.zone=ZoneInfo(tz);self.points={}
        self.records=sorted(records,key=lambda r:(r['collected_at'],str(r.get('received_at','')),str(r.get('command_id',''))))
        for record in self.records:
            if record['dataset'] not in COUNTS or record.get('manual_sample'):continue
            at=record['collected_at'].astimezone(self.zone)
            slot=at.replace(minute=at.minute//30*30,second=0,microsecond=0)
            # A delayed observation cannot substitute for the end of a window.
            if (at-slot).total_seconds()<=600:self.points.setdefault((record['dataset'],slot),record)

    def point(self,dataset,at):
        return self.points.get((dataset,at.astimezone(self.zone)))

    def previous_point(self,dataset,current):
        if not current:return None
        at=current['collected_at']
        candidates=[r for r in self.records if r['dataset']==dataset and r['collected_at']<at
                    and r['collected_at'].astimezone(self.zone).date()==at.astimezone(self.zone).date()]
        return candidates[-1] if candidates else None

    def record_values(self,record,dataset):
        value=dict(record['snapshot']['metrics']) if record else {}
        for key,(num,den,scale) in RATIOS[dataset].items():
            if not numeric(value.get(key)):value[key]=ratio(value.get(num),value.get(den),scale)
        if dataset=='promo':
            # Recompute even when an older collector supplied the inverse CPC.
            value['ad_cost_per_click']=ratio(value.get('ad_click'),value.get('ad_cost'),zero=0)
        return value

    def values(self,at):
        result={}
        for dataset in COUNTS:
            record=self.point(dataset,at)
            result[dataset]=self.record_values(record,dataset)
        traffic,promo=self.point('traffic',at),self.point('promo',at)
        aligned=traffic and promo and abs((traffic['collected_at']-promo['collected_at']).total_seconds())<=120
        result['promo']['ad_order_roi']=ratio(result['promo'].get('ad_cost'),result['traffic'].get('poi_ord_uv'),zero=0) if aligned else None
        return result

    def window(self,at):
        values=self.values(at);previous={}
        intervals={};starts={}
        for dataset,keys in COUNTS.items():
            current=self.point(dataset,at);start=self.previous_point(dataset,current)
            previous[dataset]=self.record_values(start,dataset)
            starts[dataset]=start
            val={}
            for key in keys:
                diff=difference(values[dataset].get(key),previous[dataset].get(key)) if start else None
                val[key]=diff if diff is not None and diff>=0 else None
            for key,(num,den,scale) in RATIOS[dataset].items():val[key]=ratio(val.get(num),val.get(den),scale)
            if dataset=='promo':
                val['ad_cost_per_click']=ratio(val.get('ad_click'),val.get('ad_cost'),zero=0)
            intervals[dataset]=val
        aligned=all(self.point(ds,at) and starts[ds] for ds in COUNTS)
        if aligned:
            aligned=all(abs((a['collected_at']-b['collected_at']).total_seconds())<=120 for a,b in
                ((self.point('traffic',at),self.point('promo',at)),(starts['traffic'],starts['promo'])))
        intervals['promo']['ad_order_roi']=ratio(intervals['promo'].get('ad_cost'),intervals['traffic'].get('poi_ord_uv'),zero=0) if aligned else None
        previous_aligned=all(starts.values()) and abs((starts['traffic']['collected_at']-starts['promo']['collected_at']).total_seconds())<=120
        previous['promo']['ad_order_roi']=ratio(previous['promo'].get('ad_cost'),previous['traffic'].get('poi_ord_uv'),zero=0) if previous_aligned else None
        shares={key:None for key in SHARES}
        if aligned:
            shares=dict(zip(SHARES,(ratio(intervals['promo'].get('ad_show'),intervals['traffic'].get('poi_view_uv'),100),
                                   ratio(intervals['promo'].get('ad_click'),intervals['traffic'].get('poi_enter_uv'),100))))
        return values,previous,intervals,starts,shares

    def report(self,end):
        end=end.astimezone(self.zone)
        values,previous,intervals,starts,shares=self.window(end)
        actual_end=max((r['collected_at'] for ds in COUNTS if (r:=self.point(ds,end))),default=end).astimezone(self.zone)
        actual_start=min((r['collected_at'] for r in starts.values() if r),default=actual_end).astimezone(self.zone)
        baseline={label:self.window(end-timedelta(days=days)) for label,days in (('yesterday',1),('last_week',7))}
        out={'window_start':actual_start.isoformat(),'window_end':actual_end.isoformat(),
             'interval_cost_formula':'entries_per_spend',
             'cumulative_cost_formula':'entries_per_spend',
             'timezone':str(self.zone),'datasets':{},'quality':'complete','notes':[
                 '累计 UV 差值为去重人数净增，并非区间独立访客数。',
                 '付费流量占比为推广展现量/全店曝光人数净增，付费进店占比为推广点击量/全店进店人数净增；次数与人数口径不同，占比可超过 100%。',
                 '时段净增使用同一天上一条有效采集值作为基数，不区分手动或自动；跨日、缺采和累计值回退不补零。',
                 '时段及累计人均进店成本均按推广进店量/推广花费计算；输入有效且分子或分母为 0 时返回 0。时段单均成本=推广花费/全店下单人数，分子或分母为 0 时返回 0；缺采或窗口不齐不补零。比例差值单位为百分点。']}
        for ds in COUNTS:
            current=self.point(ds,end)
            if not current:
                out['datasets'][ds]={'status':'missing','metrics':{}};out['quality']='partial';continue
            if current['snapshot'].get('quality')=='partial' or any(intervals[ds][k] is None for k in COUNTS[ds]):out['quality']='partial'
            metrics={}
            keys=(*COUNTS[ds],*RATIOS[ds],*(('ad_order_roi',)+CONFIGS if ds=='promo' else ()))
            baseline_ids={}
            for key in keys:
                val=values[ds].get(key);inc=intervals[ds].get(key)
                delta=difference(val,previous[ds].get(key)) if starts[ds] else None
                if key in COUNTS[ds]:delta=inc
                metric={'value':val,'interval':inc,'delta':delta}
                for label,days in (('yesterday',1),('last_week',7)):
                    ref=self.point(ds,end-timedelta(days=days))
                    matched=ref and abs(((current['collected_at']-end)-(ref['collected_at']-(end-timedelta(days=days)))).total_seconds())<=120
                    baseline_ids[label]=str(ref['command_id']) if matched else None
                    metric[label]=compare(val,baseline[label][0][ds].get(key) if matched else None)
                    ref_start=baseline[label][3][ds]
                    matched_window=matched and starts[ds] and ref_start and abs(((starts[ds]['collected_at']-current['collected_at'])-(ref_start['collected_at']-ref['collected_at'])).total_seconds())<=120
                    metric['interval_'+label]=compare(inc,baseline[label][2][ds].get(key) if matched_window else None)
                    if key.endswith('_rate'):
                        for name in (label,'interval_'+label):metric[name]['percentage_points']=metric[name]['difference']
                metrics[key]=metric
            intervals[ds]['cpc']=intervals[ds].get('ad_cost_per_click')
            out['datasets'][ds]={'status':'ready','snapshot_id':str(current['command_id']),
                'collected_at':current['collected_at'].isoformat(),'metrics':metrics,'interval':intervals[ds],
                'window_start':starts[ds]['collected_at'].isoformat() if starts[ds] else None,
                'previous_snapshot_id':str(starts[ds]['command_id']) if starts[ds] else None,
                'baseline_ids':baseline_ids}
        if any(value is None for value in shares.values()):out['quality']='partial'
        table={key:None for key in TABLE_COLUMNS}
        table.update(ts=end.strftime('%Y-%m-%d %H:%M'),date=end.strftime('%Y-%m-%d'),
                     window_start=actual_start.astimezone(self.zone).strftime('%Y-%m-%d %H:%M:%S'),quality=out['quality'],**shares)
        for ds in out['datasets'].values():
            for key,metric in ds['metrics'].items():
                table[key]=metric['value']
                if key in CONFIGS:continue
                for suffix in ('interval','delta'):table[key+'_'+suffix]=metric[suffix]
                for suffix in ('yesterday','last_week','interval_yesterday','interval_last_week'):table[key+'_'+suffix]=metric[suffix]['difference']
        out['table']=table
        out['conclusions']=['全店曝光时段净增：'+str(table['poi_view_uv_interval'])+'；较昨日同时段差值：'+(str(table['poi_view_uv_interval_yesterday']) if table['poi_view_uv_interval_yesterday'] is not None else '暂无')+'。'] if table['poi_view_uv_interval'] is not None else ['全店流量缺少连续采样，暂不形成时段趋势判断。']
        out['recommendations']=['结合库存、成本及预算评估投放；缺采时不据此自动调价。']
        return out
