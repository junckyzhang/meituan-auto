import ast
from copy import deepcopy
from datetime import datetime,timezone,timedelta
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock,patch
from uuid import uuid4
from backend.app.manual_operations import automatic_report,manual_report,select_latest_report
from backend.app.agent_policy import traffic_report
from backend.app.notifications import report_text
from backend.app.domain import DomainError,identifier
from test_halfhour import sample

class ManualReportTests(TestCase):
    def test_consecutive_manual_and_automatic_captures_share_latest_baseline(self):
        end,records=sample()
        previous={r['dataset']:r for r in records if r['collected_at']==end}
        for minutes,manual,view,cost in [(7,True,600,55),(9,True,600,55),(30,False,610,57)]:
            at=end+timedelta(minutes=minutes);current=[]
            for dataset in ('traffic','promo'):
                record=deepcopy(previous[dataset]);record.update(command_id=str(uuid4()),collected_at=at,manual_sample=manual)
                record['snapshot']['collected_at']=at.isoformat()
                record['snapshot']['metrics'].update({'poi_view_uv':view} if dataset=='traffic' else {'ad_cost':cost})
                current.append(record)
            records.extend(current)
            cycle={'kind':'traffic_halfhour','commands':{r['dataset']:r['command_id'] for r in current}}
            report=manual_report(list(reversed(records)),cycle,at,'Asia/Shanghai') if manual else traffic_report(list(reversed(records)),at,'Asia/Shanghai')
            self.assertEqual(report['table']['poi_view_uv_interval'],view-previous['traffic']['snapshot']['metrics']['poi_view_uv'])
            self.assertAlmostEqual(report['table']['ad_cost_interval'],cost-previous['promo']['snapshot']['metrics']['ad_cost'])
            for dataset in ('traffic','promo'):
                self.assertEqual(report['datasets'][dataset]['previous_snapshot_id'],previous[dataset]['command_id'])
            self.assertEqual(datetime.fromisoformat(report['window_start']),previous['traffic']['collected_at'])
            previous={r['dataset']:r for r in current}

    def test_zero_processing_renders_zero_and_missing_baseline_stays_missing(self):
        end,records=sample();at=end+timedelta(minutes=4);current=[]
        for dataset in ('traffic','promo'):
            record=deepcopy(next(r for r in records if r['dataset']==dataset and r['collected_at']==end))
            record.update(command_id=str(uuid4()),collected_at=at,manual_sample=True);current.append(record)
        cycle={'kind':'traffic_halfhour','commands':{r['dataset']:r['command_id'] for r in current}}
        content=manual_report(records+current,cycle,at,'Asia/Shanghai')
        for key in ('poi_view_uv_interval','poi_enter_uv_interval','poi_ord_uv_interval','ad_cost_interval','ad_show_interval','ad_click_interval',
                    'ad_order_roi_interval'):
            self.assertEqual(content['table'][key],0,key)
        text=report_text('店',{'kind':'traffic_halfhour','content':content})
        self.assertIn('曝光人数　时段 0 ➡️',text)
        self.assertIn('单均成本(元/单)　时段 0.00 ➡️',text)
        # Undefined division is not a computed zero.
        self.assertIsNone(content['table']['paid_entry_share'])
        self.assertEqual(content['table']['ad_cost_per_click_interval'],0)
        missing=manual_report(current,cycle,at,'Asia/Shanghai')
        self.assertIsNone(missing['table']['poi_view_uv_interval'])
        self.assertIn('曝光人数　时段 暂无',report_text('店',{'kind':'traffic_halfhour','content':missing}))

    def test_unequal_historical_windows_do_not_claim_interval_comparability(self):
        end,records=sample()
        for dataset in ('traffic','promo'):
            record=deepcopy(next(r for r in records if r['dataset']==dataset and r['collected_at']==end-timedelta(minutes=30)))
            record.update(command_id=str(uuid4()),collected_at=end-timedelta(minutes=5),manual_sample=True);records.append(record)
        content=traffic_report(records,end,'Asia/Shanghai')
        self.assertEqual(content['table']['poi_view_uv_interval'],23)
        self.assertEqual(content['table']['poi_view_uv_yesterday'],5)
        self.assertIsNone(content['table']['poi_view_uv_interval_yesterday'])

    def test_off_slot_report_uses_only_this_manual_capture_not_old_slot(self):
        end,records=sample();now=end+timedelta(minutes=17)
        current=[]
        for dataset,metrics in [('traffic',{'poi_view_uv':700,'poi_enter_uv':100,'poi_ord_uv':30}),('promo',{'ad_cost':60,'ad_show':400,'ad_click':40})]:
            current.append({'command_id':str(uuid4()),'dataset':dataset,'collected_at':now,'manual_sample':True,'snapshot':{'metrics':metrics,'quality':'complete'}})
        cycle={'kind':'traffic_halfhour','commands':{r['dataset']:r['command_id'] for r in current}}
        report=manual_report(records+current,cycle,now,'Asia/Shanghai')
        self.assertEqual(report['table']['poi_view_uv'],700)
        self.assertEqual(report['datasets']['traffic']['snapshot_id'],current[0]['command_id'])
        self.assertEqual(report['table']['poi_view_uv_interval'],124)
        self.assertEqual(report['datasets']['traffic']['previous_snapshot_id'],next(r['command_id'] for r in records if r['dataset']=='traffic' and r['collected_at']==end))
        self.assertEqual(datetime.fromisoformat(report['window_start']),end)
        report['trigger_source']='manual'
        self.assertIn('22:47:00',report_text('店',{'kind':'traffic_halfhour','content':report}))
        self.assertEqual(traffic_report(records+current,end,'Asia/Shanghai')['table']['poi_view_uv'],576)

    def test_manual_workbook_rows_keep_separate_clicks_and_automatic_slot(self):
        import tempfile
        from openpyxl import load_workbook
        from backend.app.collection_export import write_workbook
        end,records=sample();automatic=traffic_report(records,end,'Asia/Shanghai')['table'];tables=[automatic]
        for offset in (1,2):
            at=end+timedelta(minutes=17,seconds=offset);current=[]
            for dataset in ('traffic','promo'):
                original=next(r for r in records if r['dataset']==dataset and r['collected_at']==end)
                record=deepcopy(original);record.update(command_id=str(uuid4()),collected_at=at,manual_sample=True)
                record['snapshot']['collected_at']=at.isoformat();current.append(record)
            records.extend(current)
            cycle={'kind':'traffic_halfhour','commands':{r['dataset']:r['command_id'] for r in current}}
            tables.append(manual_report(records,cycle,at,'Asia/Shanghai')['table'])
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'book.xlsx'
            for _ in range(2):write_workbook(path,records,'Asia/Shanghai',tables)
            book=load_workbook(path)
            stamps=[row[0] for row in book['半小时分析数据'].iter_rows(min_row=2,values_only=True)]
            self.assertEqual(stamps,[row['ts'] for row in tables])
            traffic=[row[0] for row in book['流量数据'].iter_rows(min_row=2,values_only=True)]
            self.assertEqual(traffic.count(automatic['ts']),1)
            self.assertTrue(all(row['ts'] in traffic for row in tables[1:]));book.close()

    def test_failed_manual_capture_never_reuses_an_automatic_snapshot(self):
        end,records=sample()
        report=manual_report(records,{'kind':'traffic_halfhour','commands':{'traffic':str(uuid4())}},end,'Asia/Shanghai')
        self.assertEqual(report['quality'],'missing');self.assertIsNone(report['table']['poi_view_uv'])

    def test_daily_summary_uses_latest_today_and_never_yesterday(self):
        end,records=sample()
        report=manual_report(records,{'kind':'business_daily'},end+timedelta(minutes=12),'Asia/Shanghai')
        self.assertEqual(report['table']['poi_view_uv'],576)
        report=manual_report(records,{'kind':'business_daily'},end+timedelta(days=1),'Asia/Shanghai')
        self.assertEqual(report['quality'],'missing')

    def test_manual_priority_latest_success_and_automatic_fallback(self):
        now=datetime.now(timezone.utc)
        def report(name,source,age=0,state='complete',data=True):
            at=now-timedelta(hours=age)
            return {'id':name,'kind':'traffic_halfhour','trigger_source':source,'cycle_state':state,'slot':at,'created_at':at,
                    'content':{'datasets':{'traffic':{'status':'ready','collected_at':at.isoformat()} if data else {'status':'missing'}}}}
        auto=report('auto','automatic');old=report('old','manual',2);latest=report('latest','manual',1)
        failed=report('failed','manual',state='missed');empty=report('empty','manual',data=False)
        self.assertEqual(select_latest_report([auto,old,latest,failed,empty])['id'],'latest')
        self.assertEqual(select_latest_report([auto,failed,empty])['id'],'auto')
        self.assertIsNone(select_latest_report([failed,empty]))


class AutomaticReportTests(TestCase):
    def setup_records(self):
        end,records=sample()
        current={r['dataset']:r for r in records if r['collected_at']==end}
        previous={'id':'previous-auto','commands':{r['dataset']:r['command_id'] for r in records if r['collected_at']==end-timedelta(minutes=30)}}
        cycle={'kind':'traffic_halfhour','slot':end,'commands':{ds:r['command_id'] for ds,r in current.items()}}
        # A manual sample between every pair of automatic tasks, including
        # yesterday and last week, must affect neither the window nor comparisons.
        for original in list(records):
            if original['collected_at'].minute!=30:continue
            record=deepcopy(original)
            record.update(command_id=str(uuid4()),collected_at=original['collected_at']-timedelta(minutes=5),manual_sample=True)
            record['snapshot']['metrics'].update({'poi_view_uv':575} if record['dataset']=='traffic' else {'ad_cost':52})
            records.append(record)
        return end,records,current,previous,cycle

    def test_automatic_interval_ignores_manual_samples_and_matches_broadcast_and_workbook(self):
        end,records,current,previous,cycle=self.setup_records()
        content=automatic_report(list(reversed(records)),cycle,previous,end,'Asia/Shanghai')
        self.assertEqual(content['table']['poi_view_uv_interval'],23)
        self.assertEqual(content['table']['ad_cost_interval'],5.33)
        self.assertEqual(content['table']['poi_view_uv_interval_yesterday'],2)
        self.assertEqual(content['table']['poi_view_uv_interval_last_week'],5)
        self.assertEqual(content['previous_cycle_id'],'previous-auto')
        for ds in ('traffic','promo'):
            self.assertEqual(content['datasets'][ds]['previous_snapshot_id'],previous['commands'][ds])
        self.assertEqual(datetime.fromisoformat(content['window_start']),end-timedelta(minutes=30))
        self.assertEqual(report_text('店',{'kind':'traffic_halfhour','content':content}).count('窗口：22:00 → 22:30'),2)
        from backend.app.collection_export import table_source_rows
        source=dict(table_source_rows(content['table']))
        self.assertEqual(source['流量数据']['delta_poi_view_uv'],23)
        self.assertEqual(source['推广数据']['delta_ad_cost'],5.33)
        # The explicit manual action keeps its latest-observation baseline.
        manual=manual_report(records,cycle,end,'Asia/Shanghai')
        self.assertEqual(manual['table']['poi_view_uv_interval'],1)

    def test_failed_previous_task_never_uses_manual_or_older_automatic_snapshot(self):
        end,records,current,previous,cycle=self.setup_records()
        previous['commands']['promo']='failed-promo-command'
        content=automatic_report(records,cycle,previous,end,'Asia/Shanghai')
        self.assertEqual(content['table']['poi_view_uv_interval'],23)
        self.assertIsNone(content['table']['ad_cost_interval'])
        self.assertIsNone(content['table']['paid_traffic_share'])
        self.assertIsNone(content['datasets']['promo']['previous_snapshot_id'])
        for previous_task in (None,{'id':'missed','commands':{}}):
            content=automatic_report(records,cycle,previous_task,end,'Asia/Shanghai')
            self.assertIsNone(content['table']['poi_view_uv_interval'])
            self.assertIsNone(content['table']['ad_cost_interval'])

    def test_delayed_current_capture_uses_exact_task_and_never_crosses_midnight(self):
        end,records,current,previous,cycle=self.setup_records()
        for record in current.values():record['collected_at']+=timedelta(minutes=3)
        content=automatic_report(records,cycle,previous,end+timedelta(minutes=4),'Asia/Shanghai')
        self.assertEqual(content['table']['ts'],'2026-08-12 22:30')
        self.assertEqual(content['table']['poi_view_uv_interval'],23)
        self.assertEqual(datetime.fromisoformat(content['window_end']),end+timedelta(minutes=3))
        for record in current.values():record['collected_at']+=timedelta(days=1)
        content=automatic_report(records,cycle,previous,end+timedelta(days=1),'Asia/Shanghai')
        self.assertIsNone(content['table']['poi_view_uv_interval'])

# Execute the actual service method with a fake transaction; no SQLAlchemy/Postgres required.
def method(name,bindings):
    tree=ast.parse(Path('backend/app/operations.py').read_text())
    cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='Operations')
    node=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name==name)
    namespace={'uuid4':uuid4,'identifier':identifier,'DomainError':DomainError,'datetime':datetime,'timezone':timezone,**bindings}
    exec(compile(ast.Module(body=[node],type_ignores=[]),'operations.py','exec'),namespace)
    return namespace[name]

class ManualDispatchTests(TestCase):
    def test_automatic_finish_persists_and_delivers_the_automatic_task_interval(self):
        import json
        from zoneinfo import ZoneInfo
        end,records,current,previous,cycle=AutomaticReportTests().setup_records()
        cycle.update(id='cycle',workspace_id='ws',trigger_source='automatic')
        saved={};queries=[]
        def one(c,sql,**params):
            queries.append((sql,params))
            if 'SELECT id FROM agent_reports' in sql:return None
            if 'FROM agent_cycles' in sql:return previous
            if 'INSERT INTO agent_reports' in sql:
                saved.update(json.loads(params['content']))
                return {'id':'report','slot':end,'content':dict(saved)}
            raise AssertionError(sql)
        target={'config':{'subscriptions':['traffic_halfhour']},'owner':'owner','manager_version':1}
        def rows(c,sql,**params):
            if 'FROM browser_commands' in sql:return []
            if 'FROM collection_snapshots' in sql:return records
            if 'FROM agent_instances' in sql:return []
            if 'FROM notification_targets' in sql:return [target]
            raise AssertionError(sql)
        owner=MagicMock()
        finish=method('finish',{'one':one,'rows':rows,'execute':MagicMock(),'timedelta':timedelta,'ZoneInfo':ZoneInfo,
                                'json':json,'report_text':report_text,'in_broadcast_window':lambda *args:True})
        finish(owner,None,cycle,{'id':'analyst','workspace_id':'ws'},{'id':'store','name':'店'},'Asia/Shanghai',end)
        sql,params=next((q,p) for q,p in queries if 'FROM agent_cycles' in q)
        self.assertIn("trigger_source='automatic'",sql)
        self.assertIn('slot<:slot',sql)
        self.assertNotIn("state='complete'",sql)
        self.assertEqual(params,{'ws':'ws','store':'store','slot':end})
        self.assertEqual(saved['table']['poi_view_uv_interval'],23)
        self.assertEqual(saved['datasets']['promo']['previous_snapshot_id'],previous['commands']['promo'])
        self.assertIn('窗口：22:00 → 22:30',saved['broadcast_text'])
        owner.delivery.assert_called_once()
        self.assertEqual(owner.delivery.call_args.args[2]['content']['table'],saved['table'])

    def test_each_click_is_distinct_retry_id_is_preserved_and_dispatch_is_immediate(self):
        calls=[];actor={'id':'actor'};agent={'id':'agent','workspace_id':'ws','current_version':2,'kind':'analyst'}
        owner=MagicMock();owner.agent.return_value=(agent,{'id':'store'},{})
        def one(c,sql,**params):
            calls.append((sql,params))
            return {'id':params.get('id'),'kind':'traffic_halfhour','state':'pending'}
        start=method('cycle',{'one':one});start(owner,actor,'agent');start(owner,actor,'agent')
        inserts=[p for q,p in calls if 'INSERT' in q]
        self.assertNotEqual(inserts[0]['id'],inserts[1]['id']);self.assertNotEqual(inserts[0]['request'],inserts[1]['request'])
        self.assertEqual(owner.try_advance.call_count,2)
        token=str(uuid4());start(owner,actor,'agent',request_id=token)
        self.assertEqual([p for q,p in calls if 'INSERT' in q][-1]['request'],token)
        self.assertTrue(all("'manual'" in q for q,p in calls if 'INSERT' in q))

    def test_permissions_checked_before_task_insert(self):
        owner=MagicMock();owner.agent.side_effect=DomainError('FORBIDDEN','无权限',403);one=MagicMock()
        with self.assertRaises(DomainError):method('cycle',{'one':one})(owner,{'id':'actor'},'agent')
        one.assert_not_called();owner.try_advance.assert_not_called()
