"""Role-specific, store-timezone history with stable ten-record cursor pages."""
import base64
import json
import re
from datetime import datetime,date,time,timedelta
from zoneinfo import ZoneInfo
from backend.app.db import one,rows
from backend.app.domain import DomainError,identifier
from backend.app.window_evidence import window_evidence
from backend.app.bid_presentation import bid_summary

PAGE_SIZE=10

def cycle_detail(operations,actor,agent_id,cycle_id):
    """Read one authorized analyst cycle and its exact persisted collection sources."""
    with operations.engine.begin() as c:
        agent,channel,_=operations.agent(c,actor,agent_id)
        if agent['kind']!='analyst':raise DomainError('CAPABILITY_UNAVAILABLE','仅 AI 分析师提供采集详情',409)
        params={'agent':agent['id'],'ws':agent['workspace_id'],'store':channel['id'],'cycle':identifier(cycle_id)}
        cycle=one(c,'''SELECT id,kind,slot,trigger_source,state,error_code,created_at,config_version,commands
            FROM agent_cycles WHERE id=:cycle AND agent_id=:agent AND workspace_id=:ws AND channel_store_id=:store''',**params)
        if not cycle:raise DomainError('NOT_FOUND','采集记录不存在或不属于当前分析师',404)
        report=one(c,'''SELECT id,kind,slot,created_at,content FROM agent_reports
            WHERE cycle_id=:cycle AND agent_id=:agent AND workspace_id=:ws AND channel_store_id=:store''',**params)
        timezone=one(c,'SELECT timezone FROM physical_stores WHERE id=:id',id=channel['physical_store_id'])['timezone']
        datasets=('orders',) if cycle['kind']=='orders_daily' else ('products',) if cycle['kind']=='inventory_daily' else ('traffic','promo')
        collections=[]
        for dataset in datasets:
            existing=cycle['kind']=='business_daily'
            command_id=(report or {}).get('content',{}).get('datasets',{}).get(dataset,{}).get('snapshot_id') if existing else cycle['commands'].get(dataset)
            record=None
            if command_id:
                record=one(c,'''SELECT b.id,b.kind,b.status,b.error_code,b.created_at,b.finished_at,
                    b.result->>'error_stage' AS error_stage,s.collected_at,s.snapshot
                    FROM browser_commands b LEFT JOIN collection_snapshots s ON s.command_id=b.id
                      AND s.workspace_id=:ws AND s.channel_store_id=:store AND s.dataset=:dataset
                    WHERE b.id=:command AND b.workspace_id=:ws AND b.channel_store_id=:store AND b.kind=:kind'''
                    +('' if existing else ' AND b.agent_id=:agent'),**params,command=identifier(str(command_id)),dataset=dataset,kind='agent.collect_'+dataset)
            if dataset=='orders' and record and record['snapshot']:
                from backend.app.orders import order_detail
                record['snapshot']=order_detail(c,agent['workspace_id'],channel['id'],command_id,record['snapshot'])
            progress=None
            if dataset=='orders' and record and not record['snapshot']:
                from backend.app.orders import PROGRESS_PHASES,progress_rows
                records=progress_rows(c,agent['workspace_id'],channel['id'],command_id)
                if records:
                    progress={'date':records[0]['fields']['日期'],'orders':[
                        dict(r,phase=PROGRESS_PHASES[r['phase']]) for r in records]}
            collections.append({**({'progress':progress} if progress else {}),'dataset':dataset,'source':'existing' if existing else 'current',
                'command':{k:record[k] for k in ('id','kind','status','error_code','error_stage','created_at','finished_at')} if record else None,
                'collected_at':record['collected_at'] if record else None,'snapshot':record['snapshot'] if record else None})
        return {'timezone':timezone,'cycle':{k:v for k,v in cycle.items() if k!='commands'},'collections':collections,'report':report}

def history_bounds(day,tz):
    zone=ZoneInfo(tz)
    try:
        if day is None:day=datetime.now(zone).date().isoformat()
        if not isinstance(day,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',day):raise ValueError()
        selected=date.fromisoformat(day)
        following=selected+timedelta(days=1)
    except (ValueError,OverflowError):raise DomainError('INVALID_HISTORY_DATE','请选择有效的查询日期',422) from None
    return day,datetime.combine(selected,time.min,zone),datetime.combine(following,time.min,zone)

def encode_cursor(item,day,kind):
    value={'date':day,'kind':kind,'at':item['at'].isoformat(),'id':str(item['id']),'type':item['type']}
    return base64.urlsafe_b64encode(json.dumps(value,separators=(',',':')).encode()).decode()

def decode_cursor(value,day,kind,start,end):
    try:
        if not isinstance(value,str) or len(value)>1024:raise ValueError()
        obj=json.loads(base64.b64decode(value,altchars=b'-_',validate=True))
        if set(obj)!={'date','kind','at','id','type'} or obj['date']!=day or obj['kind']!=kind:raise ValueError()
        at=datetime.fromisoformat(obj['at']);record_id=identifier(obj['id'])
        allowed={'manager':{'delivery'},'analyst':{'cycle'},'bidder':{'proposal','execution'}}
        if obj['type'] not in allowed[kind] or at.tzinfo is None or not start<=at<end:raise ValueError()
        return at,record_id,obj['type']
    except (ValueError,TypeError,KeyError,DomainError):
        raise DomainError('INVALID_HISTORY_CURSOR','记录分页已失效，请重新选择日期',422) from None

QUERIES={
 'manager':'''SELECT d.id,d.created_at AS at,'delivery'::text AS type,
    jsonb_build_object('id',d.id,'status',d.status,'attempts',d.attempts,'error_code',d.error_code,
      'created_at',d.created_at,'automatic',d.automatic,'report_kind',r.kind,'report_slot',r.slot,
      'workbook_state',r.content->>'workbook_state','target_name',t.name) AS data
    FROM agent_deliveries d JOIN notification_targets t ON t.id=d.target_id
    JOIN agent_reports r ON r.id=d.report_id
    WHERE t.agent_id=:agent AND d.workspace_id=:ws AND d.channel_store_id=:store
      AND d.created_at>=:start AND d.created_at<:end''',
 'analyst':'''SELECT cy.id,cy.slot AS at,'cycle'::text AS type,
    to_jsonb(cy)||jsonb_build_object('command_statuses',coalesce((SELECT jsonb_object_agg(replace(b.kind,'agent.collect_',''),
      jsonb_build_object('status',b.status,'error_code',b.error_code)) FROM browser_commands b
      WHERE b.workspace_id=cy.workspace_id AND b.channel_store_id=cy.channel_store_id
        AND cy.commands @> jsonb_build_object(replace(b.kind,'agent.collect_',''),b.id::text)), '{}'::jsonb)) AS data
    FROM agent_cycles cy WHERE cy.agent_id=:agent AND cy.workspace_id=:ws AND cy.channel_store_id=:store
      AND cy.slot>=:start AND cy.slot<:end''',
 'bidder':'''SELECT p.id,p.created_at AS at,'proposal'::text AS type,
    to_jsonb(p)||jsonb_build_object('execution_status',coalesce(b.status,p.status),'execution_error',b.error_code,
      'execution_result',b.result->'promotion_result','_window_datasets',r.content->'datasets') AS data
    FROM promotion_proposals p LEFT JOIN browser_commands b ON b.id=p.command_id
    LEFT JOIN agent_reports r ON r.id=p.report_id AND r.workspace_id=p.workspace_id AND r.channel_store_id=p.channel_store_id
    WHERE p.agent_id=:agent AND p.workspace_id=:ws AND p.channel_store_id=:store
      AND p.created_at>=:start AND p.created_at<:end
    UNION ALL
    SELECT b.id,b.created_at AS at,'execution'::text AS type,
      jsonb_build_object('id',b.id,'kind',b.kind,'status',b.status,'payload',b.payload,
        'result',jsonb_build_object('promotion_result',b.result->'promotion_result'),
        'error_code',b.error_code,'created_at',b.created_at) AS data
    FROM browser_commands b WHERE b.agent_id=:agent AND b.workspace_id=:ws AND b.channel_store_id=:store
      AND b.kind IN ('agent.promotion_write','agent.promotion_read')
      AND b.created_at>=:start AND b.created_at<:end
      AND NOT EXISTS(SELECT 1 FROM promotion_proposals p WHERE p.command_id=b.id)'''
}

def history_page(operations,actor,agent_id,day=None,cursor=None):
    with operations.engine.begin() as c:
        agent,channel,_=operations.agent(c,actor,agent_id)
        kind=agent['kind']
        if kind not in QUERIES:raise DomainError('CAPABILITY_UNAVAILABLE','此 Agent 没有业务历史记录',409)
        tz=one(c,'SELECT timezone FROM physical_stores WHERE id=:id',id=channel['physical_store_id'])['timezone']
        day,start,end=history_bounds(day,tz)
        params={'agent':agent['id'],'ws':agent['workspace_id'],'store':channel['id'],'start':start,'end':end}
        clause=''
        if cursor:
            at,record_id,record_type=decode_cursor(cursor,day,kind,start,end)
            params.update(before=at,before_id=record_id,before_type=record_type)
            clause='WHERE (h.at,h.id,h.type)<(:before,CAST(:before_id AS uuid),:before_type)'
        found=rows(c,'SELECT * FROM ('+QUERIES[kind]+') h '+clause+' ORDER BY h.at DESC,h.id DESC,h.type DESC LIMIT 11',**params)
        page=found[:PAGE_SIZE]
        items=[]
        for item in page:
            data=dict(item['data'],record_type=item['type'])
            datasets=data.pop('_window_datasets',None)
            if data.get('decision',{}).get('reason')=='window_mismatch' and datasets:
                data['window_evidence']=window_evidence(datasets)
            if item['type']=='proposal':
                data['summary']=bid_summary(dict(data.get('decision',{}),**{k:data.get(k) for k in ('execution_status','execution_error','execution_result')}))
            items.append(data)
        return {'kind':kind,'date':day,'timezone':tz,'page_size':PAGE_SIZE,
                'items':items,
                'next_cursor':encode_cursor(page[-1],day,kind) if len(found)>PAGE_SIZE else None}
