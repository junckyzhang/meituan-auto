"""Per-store workbook projection of persisted snapshots and immutable analysis rows."""
import os
import tempfile
from datetime import datetime
from zoneinfo import ZoneInfo

from backend.app.datasets import dataset_directory, source_schema, workbook_schema
from backend.app.domain import DomainError
from backend.app.halfhour import HalfhourSeries, TABLE_SHEET, COUNTS, RATIOS, CONFIGS, SHARES


def normalized_records(snapshots):
    return [dict(record,dataset=record['snapshot']['dataset'],
                 collected_at=datetime.fromisoformat(record['snapshot']['collected_at']),
                 command_id=record.get('command_id',str(index))) for index,record in enumerate(snapshots)]


def table_source_rows(table):
    for ds,name in (('traffic','流量数据'),('promo','推广数据')):
        metrics=(*COUNTS[ds],*RATIOS[ds],*(('ad_order_roi',)+CONFIGS+SHARES if ds=='promo' else ()))
        keys=('ts','date','prev_ts',*metrics,*('delta_'+key for key in metrics if key not in CONFIGS+SHARES))
        row={key:table.get(key) for key in keys}
        for key in keys:
            if key.startswith('delta_'):row[key]=table.get(key[6:]+'_delta')
        row['prev_ts']=table['window_start'] if all(table.get(key+'_interval') is not None for key in COUNTS[ds]) else None
        yield name,row


def workbook_rows(snapshots, timezone_name):
    records=normalized_records(snapshots);series=HalfhourSeries(records,timezone_name)
    seen=set()
    for record in sorted(records,key=lambda r:(r['collected_at'],str(r.get('received_at','')),str(r['command_id']))):
        if record['dataset']=='orders':continue
        if record.get('manual_sample') and record['dataset']!='products':continue
        snapshot=record['snapshot'];at=record['collected_at'].astimezone(ZoneInfo(timezone_name))
        end=at.replace(minute=at.minute//30*30,second=0,microsecond=0)
        slot=end.strftime('%Y-%m-%d %H:%M');key=(snapshot['dataset'],slot)
        if key in seen:continue
        seen.add(key)
        if snapshot['dataset']=='products':
            for product in snapshot['metrics']['products']:yield '商品数据',dict(product,ts=slot,date=slot[:10])
            continue
        table=series.report(end)['table']
        name='流量数据' if snapshot['dataset']=='traffic' else '推广数据'
        row=next(row for sheet,row in table_source_rows(table) if sheet==name)
        # Keep late raw observations but do not manufacture half-hour increments.
        if not series.point(snapshot['dataset'],end):row.update(snapshot['metrics'])
        yield name,row


def write_workbook(path,snapshots,timezone_name,analysis=()):
    """Atomic, idempotent projection; upgrade old headers and preserve unrelated rows."""
    from openpyxl import Workbook,load_workbook
    schemas={t['sheet_name']:t['columns'] for t in workbook_schema()['tables']}
    old={t['sheet_name']:t['columns'] for t in source_schema()['tables']}
    if path.is_symlink():raise DomainError('UNSAFE_DATASET_PATH','采集文件路径无效',409)
    if path.exists():
        from zipfile import ZipFile, BadZipFile
        if path.stat().st_size>64*1024*1024:raise DomainError('WORKBOOK_SIZE_LIMIT','工作簿过大，暂未写入',409)
        try:
            with ZipFile(path) as archive:
                if sum(item.file_size for item in archive.infolist())>128*1024*1024:raise DomainError('WORKBOOK_SIZE_LIMIT','工作簿过大，暂未写入',409)
        except BadZipFile:raise DomainError('WORKBOOK_INVALID','现有工作簿损坏，已保留原文件',409) from None
    book=load_workbook(path) if path.exists() else Workbook()
    if not path.exists():book.remove(book.active)
    temporary=None
    try:
        existing={}
        for name,columns in schemas.items():
            if name not in book.sheetnames:
                sheet=book.create_sheet(name);sheet.append(columns)
            sheet=book[name];actual=[cell.value for cell in sheet[1]]
            if actual!=columns and actual!=old.get(name):
                raise DomainError('WORKBOOK_SCHEMA_MISMATCH','工作簿列定义不兼容，已保留原文件',409)
            for col,key in enumerate(columns,1):sheet.cell(1,col,key)
            existing[name]={}
            for index,row in enumerate(sheet.iter_rows(min_row=2,max_col=3,values_only=True),2):
                if row[0] is not None:
                    key=(str(row[0]),str(row[2])) if name=='商品数据' else str(row[0])
                    existing[name].setdefault(key,index)
        def put(name,row,update=True):
            key=(row['ts'],str(row['sku_id'])) if name=='商品数据' else row['ts']
            index=existing[name].get(key)
            if index and not update:return
            if index is None:
                index=book[name].max_row+1;existing[name][key]=index
            for col,key in enumerate(schemas[name],1):
                cell=book[name].cell(index,col);cell.value=row.get(key)
                # Platform product names and strings remain data, never Excel formulas.
                if isinstance(cell.value,str):cell.data_type='s'
                if key in SHARES:cell.number_format='0.00"%"'
        for name,row in workbook_rows(snapshots,timezone_name):put(name,row,update=name!='商品数据')
        for table in analysis:
            for name,row in table_source_rows(table):
                if any(row.get(key) is not None for key in COUNTS['traffic' if name=='流量数据' else 'promo']):put(name,row)
            put(TABLE_SHEET,table)
        fd,temporary=tempfile.mkstemp(prefix='.collection-',suffix='.xlsx',dir=path.parent);os.close(fd)
        book.save(temporary);os.replace(temporary,path)
    finally:
        book.close()
        if temporary and os.path.exists(temporary):os.unlink(temporary)


def export_workbook(service, actor, channel_id, data_root):
    from backend.app.db import rows, execute
    with service.engine.begin() as c:
        actor=service.fresh_actor(c,actor)
        channel=service.channel(c,actor,channel_id)
        parent=service.physical(c,actor,str(channel['physical_store_id']))
        execute(c,'SELECT pg_advisory_xact_lock(hashtextextended(:key,0))',key='collection-export:'+channel_id)
        snapshots=rows(c,"""SELECT s.command_id,s.snapshot,s.received_at, EXISTS(SELECT 1 FROM agent_cycles mc WHERE mc.trigger_source='manual' AND mc.channel_store_id=s.channel_store_id AND mc.commands @> jsonb_build_object(s.dataset,s.command_id::text)) AS manual_sample FROM collection_snapshots s WHERE workspace_id=:ws AND channel_store_id=:store AND dataset<>'orders'
            ORDER BY collected_at,received_at,command_id LIMIT 100001""",ws=actor['workspace_id'],store=channel_id)
        reports=rows(c,"""SELECT content->'table' AS data FROM agent_reports WHERE workspace_id=:ws AND channel_store_id=:store
            AND kind='traffic_halfhour' AND content ? 'table' ORDER BY slot,created_at,id LIMIT 100001""",ws=actor['workspace_id'],store=channel_id)
        if not snapshots and not reports:raise DomainError('NO_COLLECTION_DATA','本店尚无已入库的采集结果',409)
        if max(len(snapshots),len(reports))>100000:raise DomainError('EXPORT_TOO_LARGE','采集记录过多，请分段导出',409)
        directory=dataset_directory(data_root,actor['workspace_id'],channel_id)
        directory.mkdir(parents=True,exist_ok=True,mode=0o700)
        path=directory/source_schema()['workbook']
        write_workbook(path,snapshots,parent['timezone'],[r['data'] for r in reports])
        return path.read_bytes()
