"""Order schema, complete-day validation, daily replacement and flat workbook export."""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from io import BytesIO
import json
import re
from backend.app.domain import DomainError, identifier

ORDER_HEADERS = ['日期','订单序号','下单时间','顾客姓名','顾客标签','订单号','运费实付','配送距离（公里）',
                 '送达时间','佣金','商家预计收入','顾客实际支付','商家预计收入（扣除运费）','打包费','门店活动',
                 '美团红包','商品券','新客活动']
ITEM_HEADERS = ['商品名称','数量','原价','货号','规格','UPC','活动价']
HEADERS = ORDER_HEADERS + ITEM_HEADERS + ['订单有效性']
MONEY = {'运费实付','配送距离（公里）','佣金','商家预计收入','顾客实际支付','打包费'}


def invalid():
    raise DomainError('INVALID_ORDER_COLLECTION','订单采集结果不完整、重复或日期不匹配',422)


def number(v, *, allow_calculating=False):
    if allow_calculating and v == '计算中': return v
    if v is None: return None
    if isinstance(v,bool) or not isinstance(v,(str,int,float)): invalid()
    try: n=Decimal(str(v))
    except InvalidOperation: invalid()
    if not n.is_finite() or abs(n)>Decimal('1000000000'): invalid()
    return float(n.quantize(Decimal('.01'),rounding=ROUND_HALF_UP))


def validate_orders(value):
    m=value['metrics']
    if not isinstance(m,dict) or set(m)!={'target_date','days','errors'}: invalid()
    try:
        target=date.fromisoformat(m['target_date'])
        allowed={target.isoformat()}
    except (ValueError,TypeError,OverflowError): invalid()
    if not isinstance(m['days'],list) or len(m['days'])!=1: invalid()
    seen_days=set(); seen_ids=set(); cleaned=[]
    for day in m['days']:
        if not isinstance(day,dict) or set(day)!={'date','orders','cancelled_sequences','all_complete','cancelled_complete'}: invalid()
        d=day['date']
        if not isinstance(d,str) or d not in allowed or d in seen_days: invalid()
        seen_days.add(d)
        if day['all_complete'] is not True or day['cancelled_complete'] is not True: invalid()
        if not isinstance(day['orders'],list) or len(day['orders'])>10000: invalid()
        cancelled=day['cancelled_sequences']
        if not isinstance(cancelled,list) or len(cancelled)>10000 or any(not isinstance(s,str) or not re.fullmatch(r'\d{1,10}',s) for s in cancelled): invalid()
        if len(cancelled)!=len(set(cancelled)): invalid()
        sequences=set(); orders=[]
        for order in day['orders']:
            if not isinstance(order,dict) or set(order)!={'fields','items'}: invalid()
            f=order['fields']
            if not isinstance(f,dict) or set(f)!=set(ORDER_HEADERS): invalid()
            f=dict(f)
            if f['日期']!=d: invalid()
            if f['订单号'] is not None and (not isinstance(f['订单号'],str) or not re.fullmatch(r'\d{8,40}',f['订单号'])): invalid()
            if not isinstance(f['订单序号'],str) or not re.fullmatch(r'\d{1,10}',f['订单序号']): invalid()
            if f['订单号'] is not None and f['订单号'] in seen_ids or f['订单序号'] in sequences: invalid()
            if f['订单号'] is not None: seen_ids.add(f['订单号'])
            sequences.add(f['订单序号'])
            for key in ORDER_HEADERS:
                if key in MONEY: f[key]=number(f[key], allow_calculating=key!='配送距离（公里）')
                elif key!='商家预计收入（扣除运费）' and f[key] is not None and (not isinstance(f[key],str) or len(f[key])>2000): invalid()
            if f['下单时间'] is not None:
                try:
                    ordered=datetime.fromisoformat(f['下单时间'])
                    if ordered.date().isoformat()!=d: invalid()
                except (ValueError,TypeError): invalid()
            if '计算中' in (f['商家预计收入'], f['运费实付']):
                f['商家预计收入（扣除运费）']='计算中'
            elif f['商家预计收入'] is None or f['运费实付'] is None:
                f['商家预计收入（扣除运费）']=None
            else:f['商家预计收入（扣除运费）']=float(Decimal(str(f['商家预计收入']))-Decimal(str(f['运费实付'])))
            items=order['items']
            if not isinstance(items,list) or len(items)>500: invalid()
            clean_items=[]
            for item in items:
                if not isinstance(item,dict) or set(item)!=set(ITEM_HEADERS): invalid()
                p=dict(item)
                if p['商品名称'] is not None and (not isinstance(p['商品名称'],str) or not 1<=len(p['商品名称'])<=2000): invalid()
                for key in ITEM_HEADERS:
                    if key in {'数量','原价','活动价'}: p[key]=number(p[key], allow_calculating=key=='活动价')
                    elif p[key] is not None and (not isinstance(p[key],str) or len(p[key])>2000): invalid()
                if p['数量'] is not None and p['数量']<=0: invalid()
                clean_items.append(p)
            orders.append({'fields':f,'items':clean_items})
        if not set(cancelled)<=sequences: invalid()
        cleaned.append(dict(day,orders=orders))
    if m['errors']!=[]: invalid()
    return dict(value,metrics=dict(m,days=cleaned),quality='complete')


def order_summary(snapshot):
    """Keep the collection receipt compact while retaining order rows separately."""
    return dict(snapshot,metrics={'target_date':snapshot['metrics']['target_date'],'errors':[],
        'storage':'daily_replace','days':[{'date':d['date'],'total':len(d['orders']),
          'item_count':sum(len(o['items']) for o in d['orders']),
          'invalid_count':len(d['cancelled_sequences'])} for d in snapshot['metrics']['days']]})


def persist_orders(c,command,snapshot):
    from backend.app.db import execute, one
    # The store lock, delete, replacement rows and summary receipt share the
    # caller's transaction. A failed insert rolls back the entire replacement.
    execute(c,'SELECT pg_advisory_xact_lock(hashtextextended(:key,0))',
            key='orders:'+str(command['workspace_id'])+':'+str(command['channel_store_id']))
    day=snapshot['metrics']['days'][0]
    scope={'ws':command['workspace_id'],'store':command['channel_store_id'],'day':day['date']}
    # Receipt metadata also guards an empty successful replacement: there may
    # be no order row left against which to compare a late older result.
    latest=one(c,'''SELECT b.id,b.created_at FROM collection_snapshots s
        JOIN browser_commands b ON b.id=s.command_id
        WHERE s.workspace_id=:ws AND s.channel_store_id=:store AND s.dataset='orders'
          AND s.snapshot->'metrics'->>'target_date'=:day
        ORDER BY b.created_at DESC,b.id DESC LIMIT 1''',**scope)
    if latest and (latest['created_at'],str(latest['id']))>(command['created_at'],str(command['id'])):
        raise DomainError('ORDER_COLLECTION_SUPERSEDED','本次结果已被更新的订单采集覆盖',409)
    execute(c,'''INSERT INTO order_collection_history(command_id,sequence,fields,items,validity)
        SELECT source_command_id,sequence,fields,items,validity FROM merchant_orders
        WHERE workspace_id=:ws AND channel_store_id=:store AND order_date=CAST(:day AS date)''',**scope)
    execute(c,'''DELETE FROM merchant_orders WHERE workspace_id=:ws AND channel_store_id=:store
        AND order_date=CAST(:day AS date)''',**scope)
    at=datetime.fromisoformat(snapshot['collected_at']);cancelled=set(day['cancelled_sequences'])
    for order in day['orders']:
        f=order['fields']
        execute(c,'''INSERT INTO merchant_orders(workspace_id,channel_store_id,order_id,order_date,sequence,
          fields,items,validity,source_command_id,collected_at,status_checked_at)
          VALUES(:ws,:store,:order,:date,:sequence,CAST(:fields AS jsonb),CAST(:items AS jsonb),:validity,:command,:at,:at)''',
          ws=command['workspace_id'],store=command['channel_store_id'],
          order=f['订单号'] or 'daily:'+day['date']+':#'+f['订单序号'],date=date.fromisoformat(day['date']),
          sequence=f['订单序号'],fields=json.dumps(f,ensure_ascii=False),items=json.dumps(order['items'],ensure_ascii=False),
          validity='无效订单' if f['订单序号'] in cancelled else '有效订单',command=command['id'],at=at)
    return order_summary(snapshot)


def collection_records(c,workspace_id,channel_store_id,command_id,day):
    """Read both possible row locations in one statement so a replacement is atomic to readers."""
    from backend.app.db import rows
    if 'orders' in day:
        cancelled=set(day['cancelled_sequences'])
        return [dict(order,validity='无效订单' if order['fields']['订单序号'] in cancelled else '有效订单')
                for order in day['orders']]
    records=rows(c,'''SELECT fields,items,validity FROM (
            SELECT sequence,fields,items,validity FROM merchant_orders
            WHERE workspace_id=:ws AND channel_store_id=:store AND source_command_id=:command
              AND order_date=CAST(:day AS date)
            UNION ALL
            SELECT h.sequence,h.fields,h.items,h.validity FROM order_collection_history h
            JOIN collection_snapshots s ON s.command_id=h.command_id
            WHERE h.command_id=:command AND s.workspace_id=:ws AND s.channel_store_id=:store
              AND s.dataset='orders' AND s.snapshot->'metrics'->>'target_date'=CAST(:day AS text)
        ) batch ORDER BY length(sequence),sequence''',
        ws=workspace_id,store=channel_store_id,command=command_id,day=day['date'])
    return records if len(records)==day['total'] else None


def order_detail(c,workspace_id,channel_store_id,command_id,snapshot):
    if snapshot.get('metrics',{}).get('storage')!='daily_replace':return snapshot
    from copy import deepcopy
    result=deepcopy(snapshot)
    for day in result['metrics']['days']:
        records=collection_records(c,workspace_id,channel_store_id,command_id,day)
        if records is None:
            day['details_replaced']=True
            continue
        day['orders']=[{'fields':r['fields'],'items':r['items']} for r in records]
        day['cancelled_sequences']=[r['fields']['订单序号'] for r in records if r['validity']=='无效订单']
    return result


PROGRESS_PHASES = {'card':'已识别订单卡片','expanded':'已读取第一轮字段','income_read':'正在读取收入明细',
                   'income_detail':'已读取收入明细','complete':'本单读取完成'}


def validate_progress(command,data):
    order=data['order']
    if not isinstance(order,dict):invalid()
    fields,items=order.get('fields'),order.get('items')
    if not isinstance(fields,dict) or set(fields)!=set(ORDER_HEADERS):invalid()
    seq=fields['订单序号']
    if fields['日期']!=command['payload']['target_date'] or not isinstance(seq,str) or not re.fullmatch(r'\d{1,10}',seq):invalid()
    if not isinstance(items,list) or len(items)>500 or data['phase'] not in PROGRESS_PHASES:invalid()
    if any(not isinstance(item,dict) or set(item)!=set(ITEM_HEADERS) for item in items):invalid()
    for row in (fields,*items):
        for value in row.values():
            if value is not None and (type(value) not in (str,int,float) or len(str(value))>32767):invalid()
    return fields,items


def save_progress(c,command,data):
    from backend.app.db import execute
    fields,items=validate_progress(command,data)
    execute(c,'''INSERT INTO order_collection_progress(command_id,sequence,revision,phase,fields,items,error_code)
        VALUES(:id,:seq,:revision,:phase,CAST(:fields AS jsonb),CAST(:items AS jsonb),:error)
        ON CONFLICT(command_id,sequence) DO UPDATE SET revision=excluded.revision,phase=excluded.phase,
          fields=excluded.fields,items=excluded.items,error_code=excluded.error_code
        WHERE order_collection_progress.revision<excluded.revision''',
        id=command['id'],seq=fields['订单序号'],revision=data['revision'],phase=data['phase'],fields=json.dumps(fields),
        items=json.dumps(items),error=data['error_code'])


def progress_rows(c,workspace_id,channel_id,command_id):
    from backend.app.db import rows
    return rows(c,'''SELECT p.fields,p.items,p.phase,p.error_code,b.error_code AS task_error_code FROM order_collection_progress p
        JOIN browser_commands b ON b.id=p.command_id WHERE b.workspace_id=:ws AND b.channel_store_id=:store
        AND b.id=:id AND b.kind='agent.collect_orders' ORDER BY length(p.sequence) DESC,p.sequence DESC''',
        ws=workspace_id,store=channel_id,id=command_id)


def order_workbook(records,diagnostic=False):
    from openpyxl import Workbook
    book=Workbook();sheet=book.active;sheet.title='订单数据'
    headers=HEADERS+(['采集阶段','本单错误码','任务错误码','空订单字段','本行空商品字段'] if diagnostic else [])
    sheet.append(headers)
    row_number=1
    for record in records:
        for item in record['items'] or [{}]:
            validity='待核对' if diagnostic else ('有效' if record['validity']=='有效订单' else '无效订单')
            fields={**record['fields'],**item,'订单有效性':validity}
            if diagnostic:
                fields.update(采集阶段=PROGRESS_PHASES[record['phase']],本单错误码=record['error_code'],任务错误码=record['task_error_code'],
                    空订单字段='、'.join(k for k in ORDER_HEADERS if fields.get(k) is None),
                    本行空商品字段='、'.join(k for k in ITEM_HEADERS if item.get(k) is None))
            sheet.append([fields.get(k) for k in headers])
            row_number+=1
            for column,key in enumerate(headers,1):
                if isinstance(fields.get(key),str):sheet.cell(row_number,column).data_type='s'
    sheet.freeze_panes='A2';sheet.auto_filter.ref=sheet.dimensions
    output=BytesIO();book.save(output);book.close();return output.getvalue()


def export_orders(service,actor,channel_id,day,command_id=None):
    from backend.app.agent_history import history_bounds
    from backend.app.db import rows
    with service.engine.begin() as c:
        actor=service.fresh_actor(c,actor);service.channel(c,actor,channel_id)
        selected,_,_=history_bounds(day,'Asia/Shanghai')
        if command_id is not None:
            records=progress_rows(c,actor['workspace_id'],channel_id,identifier(command_id))
            if not records or records[0]['fields']['日期']!=selected:
                raise DomainError('NOT_FOUND','此任务没有可下载的订单采集进度',404)
            return order_workbook(records,diagnostic=True)
        records=rows(c,'''SELECT fields,items,validity FROM merchant_orders
            WHERE workspace_id=:ws AND channel_store_id=:store AND order_date=:day
            ORDER BY length(sequence),sequence,order_id LIMIT 10001''',
            ws=actor['workspace_id'],store=channel_id,day=date.fromisoformat(selected))
        if len(records)>10000: raise DomainError('EXPORT_TOO_LARGE','订单过多，请缩小导出范围',409)
        return order_workbook(records)


def export_order_collection(service,actor,channel_id,command_id):
    from backend.app.db import one
    command_id=identifier(command_id)
    with service.engine.begin() as c:
        actor=service.fresh_actor(c,actor)
        service.channel(c,actor,channel_id)
        receipt=one(c,"""SELECT snapshot FROM collection_snapshots WHERE command_id=:command
            AND workspace_id=:ws AND channel_store_id=:store AND dataset='orders'""",
            command=command_id,ws=actor['workspace_id'],store=channel_id)
        if not receipt:
            raise DomainError('NOT_FOUND','未找到本次订单采集结果',404)
        day=receipt['snapshot']['metrics']['days'][0]
        records=collection_records(c,actor['workspace_id'],channel_id,command_id,day)
    if records is None:
        raise DomainError('NOT_FOUND','本次采集只保留了摘要，无法下载订单明细',404)
    return order_workbook(records)
