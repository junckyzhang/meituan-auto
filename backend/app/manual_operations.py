"""Manual report sampling and explicit latest-report selection (no I/O)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from backend.app.halfhour import HalfhourSeries


class ManualSeries(HalfhourSeries):
    def __init__(self,records,tz,current,end):
        super().__init__(records,tz)
        self.current=current;self.end=end

    def point(self,dataset,at):
        if at==self.end:return self.current.get(dataset)
        candidates=[r for r in self.records if r['dataset']==dataset and
                    r['collected_at'].astimezone(self.zone).date()==at.astimezone(self.zone).date() and
                    abs((r['collected_at']-at).total_seconds())<=120]
        return min(candidates,key=lambda r:(abs((r['collected_at']-at).total_seconds()),r['collected_at'],str(r['command_id']))) if candidates else None


class AutomaticSeries(ManualSeries):
    def __init__(self,records,tz,current,end,previous_commands):
        super().__init__([r for r in records if not r.get('manual_sample')],tz,current,end)
        self.previous_commands=previous_commands

    def previous_point(self,dataset,current):
        if current is not None and current is self.current.get(dataset):
            command=self.previous_commands.get(dataset)
            # Bind both datasets to the same previous automatic task. A failed
            # task must not silently widen the window to an older observation.
            return next((r for r in self.records if r['dataset']==dataset and
                         str(r['command_id'])==str(command) and r['collected_at']<current['collected_at'] and
                         r['collected_at'].astimezone(self.zone).date()==current['collected_at'].astimezone(self.zone).date()),None)
        return super().previous_point(dataset,current)


def automatic_report(records,cycle,previous_cycle,now,tz):
    content=_task_report(records,cycle,now,tz,previous_commands=(previous_cycle or {}).get('commands',{}))
    content['table']['ts']=cycle['slot'].astimezone(ZoneInfo(tz)).strftime('%Y-%m-%d %H:%M')
    content['interval_baseline_source']='previous_automatic_task'
    content['previous_cycle_id']=str(previous_cycle['id']) if previous_cycle else None
    content['notes']=[note for note in content['notes'] if '时段净增使用' not in note]
    return content


def manual_report(records,cycle,now,tz):
    return _task_report(records,cycle,now,tz)


def _task_report(records,cycle,now,tz,previous_commands=None):
    zone=ZoneInfo(tz);current={}
    for dataset in ('traffic','promo'):
        if cycle['kind']=='traffic_halfhour':
            candidates=[r for r in records if r['dataset']==dataset and str(r['command_id'])==str(cycle['commands'].get(dataset))]
        else:
            candidates=[r for r in records if r['dataset']==dataset and r['collected_at'].astimezone(zone).date()==now.astimezone(zone).date()]
        if candidates:current[dataset]=max(candidates,key=lambda r:(r['collected_at'],str(r['command_id'])))
    end=max((r['collected_at'] for r in current.values()),default=now)
    series=ManualSeries(records,tz,current,end) if previous_commands is None else AutomaticSeries(records,tz,current,end,previous_commands)
    content=series.report(end)
    # Manual observations have their own timestamp rows; never replace an automatic slot.
    content['table']['ts']=end.astimezone(zone).isoformat(timespec='microseconds')
    content['table']['window_start']=datetime.fromisoformat(content['window_start']).astimezone(zone).isoformat(timespec='microseconds')
    if previous_commands is None:
        content['notes'].append('当前值使用本轮任务的采集结果，时段基数为同一天上一条有效采集记录。昨日及7日前的时段对比仅在起止时间匹配时计算。')
    if not current:content['quality']=content['table']['quality']='missing'
    return content


def select_latest_report(reports):
    """Prefer the latest completed manual traffic report; else latest automatic."""
    candidates=[r for r in reports if r['kind']=='traffic_halfhour' and r.get('cycle_state')=='complete' and
                any(d.get('status')=='ready' for d in r['content'].get('datasets',{}).values())]
    def latest(items):
        return max(items,key=lambda r:(max((datetime.fromisoformat(d['collected_at']) for d in r['content']['datasets'].values()
                                           if d.get('status')=='ready'),default=r['slot']),r['created_at'],str(r['id']))) if items else None
    manual=[r for r in candidates if r.get('trigger_source')=='manual']
    return latest(manual) or latest([r for r in candidates if r.get('trigger_source')=='automatic'])
