"""Exercise replacement transactions locally; PostgreSQL dialect is tested separately."""
import json
import sqlite3
from datetime import datetime,timedelta,timezone
from types import SimpleNamespace
from uuid import UUID
from unittest import TestCase
from unittest.mock import patch
from backend.app.orders import persist_orders,validate_orders,order_detail
from backend.app.domain import DomainError
from test_orders import snapshot,order

class DailyReplacementTests(TestCase):
    def test_progress_commits_survive_failure_and_export_each_orders_latest_fields(self):
        from io import BytesIO
        from openpyxl import load_workbook
        from backend.app.orders import save_progress,progress_rows,order_workbook
        self.c.executescript("""
            ALTER TABLE browser_commands ADD COLUMN workspace_id TEXT;
            ALTER TABLE browser_commands ADD COLUMN channel_store_id TEXT;
            ALTER TABLE browser_commands ADD COLUMN kind TEXT;
            ALTER TABLE browser_commands ADD COLUMN error_code TEXT;
            CREATE TABLE order_collection_progress(command_id TEXT,sequence TEXT,revision INTEGER,phase TEXT,
                fields TEXT,items TEXT,error_code TEXT,PRIMARY KEY(command_id,sequence));
            INSERT INTO browser_commands VALUES('task','2026-11-26','ws','shop','agent.collect_orders','ORDER_INCOME_LINK_UNAVAILABLE');
        """)
        command={'id':'task','payload':{'target_date':'2026-11-26'}}
        def write(seq,revision,phase,error=None):
            record=order(sequence=seq)
            if seq=='2':
                record['items']=[]
                record['fields']['运费实付']=None
                record['fields']['顾客姓名']='=1+1'
            with self.c:save_progress(self.c,command,dict(order=record,phase=phase,revision=revision,error_code=error))
        write('3',4,'complete')
        write('2',1,'card')
        write('2',3,'expanded','ORDER_INCOME_LINK_UNAVAILABLE')
        write('2',1,'card')
        records=progress_rows(self.c,'ws','shop','task')
        self.assertEqual([r['phase'] for r in records],['complete','expanded'])
        for ws,shop,task in [('other','shop','task'),('ws','other','task'),('ws','shop','other')]:
            self.assertEqual(progress_rows(self.c,ws,shop,task),[])
        self.assertEqual(self.c.execute('SELECT count(*) FROM merchant_orders').fetchone()[0],0)
        book=load_workbook(BytesIO(order_workbook(records,diagnostic=True)))
        header=[cell.value for cell in book.active[1]]
        row=dict(zip(header,book.active[book.active.max_row]))
        self.assertEqual(row['订单序号'].value,'2')
        self.assertEqual(row['顾客姓名'].data_type,'s')
        self.assertEqual(row['订单有效性'].value,'待核对')
        self.assertIn('运费实付',row['空订单字段'].value)
        self.assertEqual(row['任务错误码'].value,'ORDER_INCOME_LINK_UNAVAILABLE')
        self.assertEqual(row['本单错误码'].value,'ORDER_INCOME_LINK_UNAVAILABLE')
        book.close()

    def test_missing_long_ids_use_store_date_and_sequence_without_collisions(self):
        def missing(day='2026-11-26',sequence='3'):
            item=order(day,sequence,order_id=None)
            item['fields'].update(下单时间=None,商家预计收入=None,运费实付=None)
            item['items']=[]
            return item
        self.collect([missing(),missing(sequence='4')]);self.collect([missing()],store='b')
        self.collect([missing('2026-11-25')],day='2026-11-25')
        self.collect([missing()])
        found=self.rows(self.c,'SELECT * FROM merchant_orders')
        self.assertEqual(len(found),3)
        self.assertTrue(all(r['fields']['订单号'] is None for r in found))
        self.assertTrue(all(r['order_id'].startswith('daily:') for r in found))

    def setUp(self):
        self.c=sqlite3.connect(':memory:');self.c.row_factory=sqlite3.Row;self.addCleanup(self.c.close)
        self.c.executescript('''
          CREATE TABLE merchant_orders(workspace_id TEXT,channel_store_id TEXT,order_id TEXT,order_date TEXT,sequence TEXT,
            fields TEXT,items TEXT,validity TEXT,source_command_id TEXT,collected_at TEXT,status_checked_at TEXT,
            PRIMARY KEY(workspace_id,channel_store_id,order_id));
          CREATE TABLE order_collection_history(command_id TEXT,sequence TEXT,fields TEXT,items TEXT,validity TEXT,
            PRIMARY KEY(command_id,sequence));
          CREATE TABLE browser_commands(id TEXT PRIMARY KEY,created_at TEXT);
          CREATE TABLE collection_snapshots(command_id TEXT PRIMARY KEY,workspace_id TEXT,channel_store_id TEXT,
            dataset TEXT,snapshot TEXT,received_at TEXT);
        ''')
        self.index=0
        module=SimpleNamespace(execute=self.execute,one=self.one,rows=self.rows)
        self.patch=patch.dict('sys.modules',{'backend.app.db':module});self.patch.start();self.addCleanup(self.patch.stop)

    def execute(self,c,sql,**params):
        if 'pg_advisory_xact_lock' in sql:return None
        # SQLite supports the same parameterized operations and JSON selectors;
        # only PostgreSQL's JSONB/date casts need translation in this harness.
        for key,typ in [('fields','jsonb'),('items','jsonb'),('day','date')]:sql=sql.replace('CAST(:'+key+' AS '+typ+')',':'+key)
        return c.execute(sql,{k:v.isoformat() if hasattr(v,'isoformat') else v for k,v in params.items()})

    def rows(self,c,sql,**params):
        result=[dict(row) for row in self.execute(c,sql,**params).fetchall()]
        for row in result:
            if 'created_at' in row:row['created_at']=datetime.fromisoformat(row['created_at'])
            for k in ('fields','items','snapshot'):
                if k in row:row[k]=json.loads(row[k])
        return result

    def one(self,c,sql,**params):
        result=self.rows(c,sql,**params);return result[0] if result else None

    def collect(self,orders=None,day='2026-11-26',store='a',workspace='ws',created_at=None):
        self.index+=1
        at=created_at or datetime(2026,11,26,tzinfo=timezone.utc)+timedelta(minutes=self.index)
        command={'id':str(UUID(int=self.index)),'workspace_id':workspace,'channel_store_id':store,'created_at':at}
        with self.c:self.c.execute('INSERT INTO browser_commands VALUES(?,?)',(command['id'],at.isoformat()))
        value=snapshot();value['metrics']['target_date']=day
        value['metrics']['days'][0].update(date=day,orders=orders if orders is not None else [order(day)],cancelled_sequences=[])
        with self.c:
            summary=persist_orders(self.c,command,validate_orders(value))
            self.c.execute('INSERT INTO collection_snapshots VALUES(?,?,?,?,?,?)',
                (command['id'],workspace,store,'orders',json.dumps(summary),at.isoformat()))
        return command,summary

    def test_replacement_removes_missing_orders_and_preserves_other_dates_stores_workspaces(self):
        self.collect([order(),order(sequence='4',order_id='3802405400968131001')])
        self.collect([order('2026-11-25',order_id='3802405400968131002')],day='2026-11-25');self.collect(store='b');self.collect(workspace='other')
        latest=order();latest['items']=latest['items'][:1];latest['fields']['商家预计收入']=30
        cmd,summary=self.collect([latest])
        records=self.rows(self.c,'SELECT * FROM merchant_orders')
        self.assertEqual(len(records),4)
        today=[r for r in records if r['workspace_id']=='ws' and r['channel_store_id']=='a' and r['order_date']=='2026-11-26']
        self.assertEqual(len(today),1);self.assertEqual(len(today[0]['items']),1)
        self.assertEqual(today[0]['fields']['商家预计收入（扣除运费）'],22.89)
        self.assertEqual(summary['metrics']['days'],[{'date':'2026-11-26','total':1,'item_count':1,'invalid_count':0}])
        for r in self.rows(self.c,'SELECT snapshot FROM collection_snapshots'):
            self.assertNotIn('"fields"',json.dumps(r['snapshot']));self.assertNotIn('"items"',json.dumps(r['snapshot']))

    def test_calculating_fees_survive_storage_and_export_until_a_later_collection_has_amounts(self):
        from io import BytesIO
        from openpyxl import load_workbook
        from backend.app.orders import order_workbook
        pending=order(sequence='6')
        pending['fields'].update(运费实付='计算中',佣金='计算中',商品券='计算中')
        pending['items'][0]['活动价']='计算中'
        cmd,summary=self.collect([pending])
        saved=order_detail(self.c,'ws','a',cmd['id'],summary)['metrics']['days'][0]['orders'][0]
        with BytesIO(order_workbook([dict(saved,validity='有效订单')])) as buf:
            book=load_workbook(buf)
            values=dict(zip((c.value for c in book.active[1]),(c.value for c in book.active[2])))
            book.close()
        for key in ('运费实付','佣金','商品券','活动价','商家预计收入（扣除运费）'):
            self.assertEqual(values[key],'计算中')
        self.assertEqual(values['商家预计收入'],22.55)
        self.assertEqual(values['数量'],1)
        cmd,summary=self.collect([order(sequence='6')])
        settled=order_detail(self.c,'ws','a',cmd['id'],summary)['metrics']['days'][0]['orders'][0]
        self.assertEqual(settled['fields']['商家预计收入（扣除运费）'],15.44)
        self.assertEqual(settled['items'][0]['活动价'],25)

    def test_empty_success_clears_day_and_blocks_older_result_from_restoring_it(self):
        old,_=self.collect();cmd,summary=self.collect([])
        self.assertEqual(self.c.execute('SELECT count(*) FROM merchant_orders').fetchone()[0],0)
        detail=order_detail(self.c,'ws','a',cmd['id'],summary)
        self.assertEqual(detail['metrics']['days'][0]['orders'],[])
        with self.assertRaisesRegex(DomainError,'更新的订单采集'):self.collect(created_at=old['created_at']-timedelta(seconds=1))
        self.assertEqual(self.c.execute('SELECT count(*) FROM merchant_orders').fetchone()[0],0)

    def test_insert_failure_rolls_back_delete_and_retains_previous_details(self):
        old,summary=self.collect()
        # Cause a genuine unique-key failure after the daily DELETE by using an
        # order ID already belonging to another historical date in the store.
        self.collect([order('2026-11-25',order_id='3802405400968131001')],day='2026-11-25')
        with self.assertRaises(sqlite3.IntegrityError):self.collect([order(order_id='3802405400968131001')])
        detail=order_detail(self.c,'ws','a',old['id'],summary)
        self.assertEqual(detail['metrics']['days'][0]['orders'][0]['fields']['订单号'],'3802405400968131000')

    def exported_rows(self,command,workspace='ws',store='a'):
        from io import BytesIO
        from openpyxl import load_workbook
        from backend.app.orders import export_order_collection
        service=SimpleNamespace(engine=SimpleNamespace(begin=lambda:self.c),
            fresh_actor=lambda c,actor:actor,channel=lambda c,actor,channel:None)
        workbook=load_workbook(BytesIO(export_order_collection(service,{'workspace_id':workspace},store,command['id'])))
        self.addCleanup(workbook.close)
        return list(workbook.active.values)

    def test_same_day_exports_use_selected_command_including_after_empty_replacement(self):
        old,summary=self.collect()
        later=order()
        later['fields']['运费实付']=7.61
        later['items']=later['items'][:1]
        new,_=self.collect([later])
        before=self.exported_rows(new)
        empty,_=self.collect([])
        self.collect()
        first=self.exported_rows(old)
        self.assertEqual(len(first),3)
        self.assertEqual(first[1][first[0].index('运费实付')],7.11)
        self.assertEqual(first[2][first[0].index('商品名称')],'第二商品')
        self.assertEqual(before,self.exported_rows(new))
        self.assertEqual(len(before),2)
        self.assertEqual(before[1][before[0].index('运费实付')],7.61)
        self.assertEqual(self.exported_rows(empty),[first[0]])
        details=order_detail(self.c,'ws','a',old['id'],summary)['metrics']['days'][0]
        self.assertEqual(details['orders'][0]['fields']['运费实付'],7.11)
        for ws,store in [('other','a'),('ws','b')]:
            with self.assertRaises(DomainError):self.exported_rows(old,ws,store)

    def test_overwritten_pre_upgrade_task_cannot_download_a_later_batch(self):
        old,summary=self.collect()
        # Simulate a pre-upgrade replacement for which only the receipt survives.
        self.c.execute('DELETE FROM merchant_orders')
        self.collect()
        day=order_detail(self.c,'ws','a',old['id'],summary)['metrics']['days'][0]
        self.assertTrue(day['details_replaced'])
        self.assertNotIn('orders',day)
        with self.assertRaisesRegex(DomainError,'只保留了摘要'):self.exported_rows(old)
