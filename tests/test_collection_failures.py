import ast
import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo

from backend.app.collection import collection_failure, IDENTITY_STAGES
from backend.app.collection_errors import report_errors, failure_line
from backend.app.notifications import report_text
from test_manual_operations import method
import test_manual_operations as manual_tests


class CollectionFailureTests(TestCase):
    def test_order_completeness_failures_do_not_claim_the_page_is_loading(self):
        for code, reason in [
            ('ORDER_LIST_INCOMPLETE', '未完整采集'),
            ('ORDER_LIST_UNRECOGNIZED', '未识别到订单卡片'),
            ('ORDER_ADDRESS_UNAVAILABLE', '顾客地址未展开'),
            ('ORDER_INCOME_EXPAND_FAILED', '商品及预计收入未展开完成'),
            ('ORDER_INCOME_LINK_UNAVAILABLE', '未找到可点击的“点这看明细”'),
            ('ORDER_INCOME_DIALOG_NOT_OPEN', '收入明细浮层未打开'),
            ('ORDER_INCOME_DIALOG_MISMATCH', '浮层序号与当前订单不一致'),
            ('ORDER_INCOME_CONTENT_UNAVAILABLE', '费用正文未加载完成'),
            ('ORDER_NEXT_ORDER_TIMEOUT', '5 秒仍未识别到下一单编号'),
            ('ORDER_DIALOG_CLOSE_FAILED', '收入明细弹窗未关闭'),
            ('ORDER_LIST_STALLED', '未读取到新订单'),
            ('ORDER_PAGE_REPEATED', '重复的订单'),
            ('ORDER_SEQUENCE_GAP', '订单序号有缺失'),
            ('ORDER_COUNT_MISMATCH', '数量与页面总数不一致'),
            ('ORDER_CANCELLED_MISMATCH', '未出现在已采集的全部订单中'),
        ]:
            with self.subTest(code=code):
                line = failure_line({'collection_errors': [{'dataset': 'orders', 'code': code}]}, 'orders')
                self.assertIn(reason, line)
                self.assertNotIn('订单页面未能加载完成', line)

    def test_retry_metadata_is_bounded_and_does_not_accept_raw_payloads(self):
        value={'attempts':3,'wait_seconds':[40,40,30],'cause_code':'COLLECTION_TIMEOUT'}
        self.assertEqual(collection_failure(value),value)
        for change in ({'attempts':True},{'attempts':4},{'wait_seconds':120},{'cause_code':'https://private'},
                       {'body':'private'},{'cause_code':[]},{'wait_seconds':True},
                       {'wait_seconds':[40,40]},{'wait_seconds':[40,40,True]},{'wait_seconds':[40,30,40]},
                       {'wait_seconds':{'first':40}},{'wait_seconds':[40,40,30,30]}):
            self.assertIsNone(collection_failure(dict(value,**change)))
        self.assertIsNone(collection_failure(None))
        for attempts in (1,2,3):
            wait=[40,40,30][:attempts]
            self.assertEqual(collection_failure(dict(value,attempts=attempts,wait_seconds=wait))['wait_seconds'],wait)

    def test_legacy_retry_receipts_and_history_remain_supported(self):
        old={'attempts':2,'wait_seconds':60,'cause_code':'COLLECTION_TIMEOUT'}
        self.assertEqual(collection_failure(old),old)
        line=failure_line({'collection_errors':[dict(old,dataset='traffic',code='COLLECTION_TIMEOUT')]},'traffic')
        self.assertIn('等待60秒并刷新后再等待60秒',line)
        self.assertIsNone(collection_failure(dict(old,attempts=3)))
        for attempts in (1,2,3):
            self.assertIsNotNone(collection_failure(dict(old,attempts=attempts,wait_seconds=30)))
        line=failure_line({'collection_errors':[dict(old,attempts=3,wait_seconds=30,dataset='promo',code='COLLECTION_TIMEOUT')]},'promo')
        self.assertIn('等待3轮、每轮30秒',line)

    def test_backend_receipt_persists_retry_details(self):
        tree=ast.parse(Path('backend/app/browser_service.py').read_text())
        node=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='fail_identity')
        writes=[]
        ns={'json':json,'IDENTITY_STAGES':IDENTITY_STAGES,
            'execute':lambda c,sql,**p:writes.append((sql,p))}
        exec(compile(ast.Module(body=[node],type_ignores=[]),'browser_service.py','exec'),ns)
        owner=MagicMock();failure={'attempts':3,'wait_seconds':[40,40,30],'cause_code':'COLLECTION_TIMEOUT'}
        result=ns['fail_identity'](owner,None,{'id':'cmd','kind':'agent.collect_promo'},
            {'cookie_id':'cookie'},'COLLECTION_TIMEOUT','response',None,failure)
        stored=json.loads(next(p['result'] for sql,p in writes if 'result' in p))
        self.assertEqual(stored,result);self.assertEqual(stored['collection_failure'],failure)
        owner.fail.assert_called_once_with(None,'cmd','COLLECTION_TIMEOUT')

    def test_both_failures_are_scoped_persisted_and_broadcast_without_old_values(self):
        end,records,current,previous,cycle=manual_tests.AutomaticReportTests().setup_records()
        cycle.update(id='cycle',workspace_id='ws',trigger_source='automatic')
        records=[r for r in records if r['command_id'] not in cycle['commands'].values()]
        saved={};queries=[]
        failure={'attempts':3,'wait_seconds':[40,40,30],'cause_code':'COLLECTION_TIMEOUT'}
        def one(c,sql,**p):
            if 'SELECT id FROM agent_reports' in sql:return None
            if 'FROM agent_cycles' in sql:return previous
            if 'INSERT INTO agent_reports' in sql:
                saved.update(json.loads(p['content']));return {'id':'report','slot':end,'content':dict(saved)}
            raise AssertionError(sql)
        def rows(c,sql,**p):
            if 'FROM collection_snapshots' in sql:return records
            if 'FROM browser_commands' in sql:
                queries.append((sql,p))
                return [{'dataset':d,'status':'failed','error_code':'COLLECTION_TIMEOUT',
                         'result':{'collection_failure':failure}} for d in ('traffic','promo')]
            if 'FROM agent_instances' in sql:return []
            if 'FROM notification_targets' in sql:
                return [{'config':{'subscriptions':['traffic_halfhour']},'owner':'owner','manager_version':1}]
            raise AssertionError(sql)
        owner=MagicMock()
        finish=method('finish',{'one':one,'rows':rows,'execute':MagicMock(),'timedelta':timedelta,'ZoneInfo':ZoneInfo,
                              'json':json,'report_text':report_text,'in_broadcast_window':lambda *args:True})
        finish(owner,None,cycle,{'id':'analyst','workspace_id':'ws'},{'id':'store','name':'店'},'Asia/Shanghai',end)
        sql,params=queries[0]
        self.assertEqual(json.loads(params['commands']),cycle['commands'])
        self.assertEqual((params['ws'],params['store'],params['agent']),('ws','store','analyst'))
        for scope in ('b.workspace_id=:ws','b.channel_store_id=:store','b.agent_id=:agent',
                      'b.id::text=selected.value',"b.kind='agent.collect_' || selected.key"):
            self.assertIn(scope,sql)
        self.assertEqual(len(saved['collection_errors']),2)
        self.assertIsNone(saved['table']['poi_view_uv']);self.assertIsNone(saved['table']['ad_cost'])
        self.assertIn('全店流量采集失败：依次等待40/40/30秒，刷新重试2次',saved['broadcast_text'])
        self.assertIn('推广数据采集失败：依次等待40/40/30秒，刷新重试2次',saved['broadcast_text'])
        owner.delivery.assert_called_once()

    def test_failed_traffic_continues_to_promotion_and_both_failed_finish(self):
        end,_,_,_,cycle=manual_tests.AutomaticReportTests().setup_records()
        cycle.update(id='cycle',workspace_id='ws',agent_id='analyst',state='running',requested_by='actor',
                     config_version=1,trigger_source='automatic',commands={'traffic':'traffic-cmd'})
        owner=MagicMock();owner.agent.return_value=({'id':'analyst','current_version':1},{'physical_store_id':'physical'},{})
        browser=MagicMock();browser.agent_command.return_value={'id':'promo-cmd'}
        def one(c,sql,**p):
            if 'FROM agent_cycles' in sql:return cycle
            if 'FROM members' in sql:return {'id':'actor'}
            if 'FROM physical_stores' in sql:return {'timezone':'Asia/Shanghai'}
            if 'FROM browser_commands' in sql:return {'status':'failed'}
            raise AssertionError(sql)
        advance=method('_advance',{'one':one,'execute':MagicMock(),'timedelta':timedelta,'ZoneInfo':ZoneInfo,
                                   'uuid5':uuid5,'NAMESPACE_URL':NAMESPACE_URL,'json':json})
        with patch.dict('sys.modules',{'backend.app.browser_service':SimpleNamespace(BrowserService=lambda s:browser)}):
            advance(owner,'cycle',end)
            self.assertEqual(browser.agent_command.call_args.args[2],'promo')
            owner.finish.assert_not_called()
            # Dispatch persisted the promotion command; terminal failures still finish the report.
            advance(owner,'cycle',end)
            owner.finish.assert_called_once()
            browser.agent_command.assert_called_once()

    def test_success_and_immediate_identity_failure_do_not_claim_two_retries(self):
        self.assertEqual(report_errors([{'status':'succeeded','dataset':'promo'}]),[])
        errors=report_errors([{'status':'failed','dataset':'promo','error_code':'STORE_MISMATCH','result':{}}])
        line=failure_line({'collection_errors':errors},'promo')
        self.assertIn('门店不一致',line);self.assertNotIn('60秒',line)
        self.assertIsNone(failure_line({'collection_errors':errors},'traffic'))
