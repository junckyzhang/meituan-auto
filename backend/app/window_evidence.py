"""Explain cross-source timing without changing the persisted sampling policy."""
from datetime import datetime

def window_evidence(datasets):
    result={'tolerance_seconds':120}
    for name in ('traffic','promo'):
        source=datasets.get(name,{})
        result[name]={key:source.get(key) for key in ('collected_at','window_start','snapshot_id','previous_snapshot_id')}
    for label,key in (('end','collected_at'),('start','window_start')):
        try:
            times=[datetime.fromisoformat(result[name][key].replace('Z','+00:00')) for name in ('traffic','promo')]
            gap=abs((times[0]-times[1]).total_seconds()) if all(t.tzinfo for t in times) else None
        except (ValueError,TypeError,AttributeError):gap=None
        result[label+'_gap_seconds']=round(gap,3) if gap is not None else None
    result['aligned']=all(result[key] is not None and result[key]<=120 for key in ('start_gap_seconds','end_gap_seconds'))
    return result
