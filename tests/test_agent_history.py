import ast
from datetime import datetime
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock,Mock
from uuid import UUID
from backend.app.domain import DomainError

# Execute actual module logic with DB calls injected; no local SQLAlchemy required.
tree=ast.parse(Path('backend/app/agent_history.py').read_text())
tree.body=[node for node in tree.body if not (isinstance(node,ast.ImportFrom) and node.module=='backend.app.db')]
scope={}
exec(compile(tree,'agent_history.py','exec'),scope)

class AgentHistoryTests(TestCase):
    def test_timezone_day_boundaries_and_invalid_dates(self):
        day,start,end=scope['history_bounds']('2026-11-19','Asia/Shanghai')
        self.assertEqual(start.isoformat(),'2026-11-19T00:00:00+08:00')
        self.assertEqual(end.isoformat(),'2026-11-20T00:00:00+08:00')
        for value in ('2026-02-30','2026-1-1','9999-12-31',"2026-11-19' OR true"):
            with self.assertRaises(DomainError):scope['history_bounds'](value,'Asia/Shanghai')
        _,start,end=scope['history_bounds']('2026-03-08','America/New_York')
        self.assertNotEqual(start.utcoffset(),end.utcoffset())

    def test_all_roles_are_scoped_and_fetch_ten_with_stable_cursor(self):
        for kind,typ in [('manager','delivery'),('analyst','cycle'),('bidder','proposal')]:
            owner=MagicMock();owner.agent.return_value=({'id':'agent','workspace_id':'ws','kind':kind},{'id':'store','physical_store_id':'physical'},{})
            at=datetime.fromisoformat('2026-11-19T09:00:00+08:00')
            found=[{'id':UUID(int=i),'at':at,'type':typ,'data':{'id':str(UUID(int=i))}} for i in range(11,0,-1)]
            query=Mock(return_value=found);scope.update(one=Mock(return_value={'timezone':'Asia/Shanghai'}),rows=query)
            page=scope['history_page'](owner,{},'agent','2026-11-19')
            self.assertEqual(len(page['items']),10);self.assertTrue(page['next_cursor'])
            sql=query.call_args.args[1];params=query.call_args.kwargs
            self.assertIn('LIMIT 11',sql);self.assertIn('h.at DESC,h.id DESC,h.type DESC',sql)
            for name in ('agent','ws','store'):self.assertIn(':'+name,sql);self.assertIn(name,params)
            self.assertNotIn('lease_token',sql);self.assertNotIn('secret_cipher',sql)
            query.return_value=found[-1:]
            next_page=scope['history_page'](owner,{},'agent','2026-11-19',page['next_cursor'])
            self.assertEqual(len(next_page['items']),1);self.assertIsNone(next_page['next_cursor'])
            self.assertIn('(h.at,h.id,h.type)<',query.call_args.args[1])
            self.assertEqual(query.call_args.kwargs['before_id'],str(UUID(int=2)))
            _,start,end=scope['history_bounds']('2026-11-20','Asia/Shanghai')
            with self.assertRaises(DomainError):scope['decode_cursor'](page['next_cursor'],'2026-11-20',kind,start,end)

    def test_permissions_checked_before_history_query_and_invalid_cursor_is_rejected(self):
        owner=MagicMock();owner.agent.side_effect=DomainError('FORBIDDEN','no access',403)
        query=Mock();scope.update(rows=query)
        with self.assertRaises(DomainError):scope['history_page'](owner,{},'agent')
        query.assert_not_called()
        day,start,end=scope['history_bounds']('2026-11-19','Asia/Shanghai')
        for cursor in ('not-base64','e30=','a'*1025):
            with self.assertRaises(DomainError):scope['decode_cursor'](cursor,day,'manager',start,end)

    def test_bidder_unifies_manual_execution_and_proposal_without_duplicate_commands(self):
        sql=scope['QUERIES']['bidder']
        self.assertIn('UNION ALL',sql);self.assertIn('NOT EXISTS',sql)
        self.assertIn('p.command_id=b.id',sql)

    def test_old_window_mismatch_proposal_gets_evidence_from_its_own_report(self):
        owner=MagicMock();owner.agent.return_value=({'id':'agent','workspace_id':'ws','kind':'bidder'},{'id':'store','physical_store_id':'physical'},{})
        datasets={'traffic':{'window_start':'2026-11-19T13:00:00+08:00','collected_at':'2026-11-19T14:00:00+08:00'},
                  'promo':{'window_start':'2026-11-19T13:30:30+08:00','collected_at':'2026-11-19T14:00:30+08:00'}}
        item={'id':UUID(int=1),'type':'proposal','at':datetime.fromisoformat('2026-11-19T14:00:30+08:00'),
              'data':{'decision':{'operation':'hold','reason':'window_mismatch'},'_window_datasets':datasets}}
        scope.update(one=Mock(return_value={'timezone':'Asia/Shanghai'}),rows=Mock(return_value=[item]))
        page=scope['history_page'](owner,{},'agent','2026-11-19')
        self.assertEqual(page['items'][0]['window_evidence']['start_gap_seconds'],1830)
        self.assertNotIn('_window_datasets',page['items'][0])

class CycleDetailTests(TestCase):
    def fixture(self,kind='traffic_halfhour'):
        owner=MagicMock();owner.agent.return_value=({'id':'agent','workspace_id':'ws','kind':'analyst'},{'id':'store','physical_store_id':'physical'},{})
        cycle_id=str(UUID(int=100));command_id=str(UUID(int=101))
        cycle={'id':cycle_id,'kind':kind,'commands':{'traffic':command_id},'state':'complete'}
        command={'id':command_id,'kind':'agent.collect_traffic','status':'failed','error_code':'TRAFFIC_METRIC_MISSING',
                 'error_stage':'metrics','created_at':None,'finished_at':None,'collected_at':None,'snapshot':None,'lease_token':'private'}
        report={'id':'report','content':{'datasets':{'traffic':{'snapshot_id':command_id}},'table':{'poi_view_uv_interval':0}}}
        def one(c,sql,**params):
            if 'FROM agent_cycles' in sql:return cycle
            if 'FROM agent_reports' in sql:return report
            if 'FROM physical_stores' in sql:return {'timezone':'Asia/Shanghai'}
            if 'FROM browser_commands' in sql:return command
            raise AssertionError(sql)
        query=Mock(side_effect=one);scope['one']=query
        return owner,cycle_id,cycle,command,report,query

    def test_failed_and_unissued_steps_include_only_exact_cycle_commands(self):
        owner,cycle_id,cycle,command,report,query=self.fixture()
        data=scope['cycle_detail'](owner,{},'agent',cycle_id)
        self.assertEqual(data['collections'][0]['command']['error_stage'],'metrics')
        self.assertIsNone(data['collections'][0]['snapshot']);self.assertIsNone(data['collections'][1]['command'])
        self.assertEqual(data['report']['content']['table']['poi_view_uv_interval'],0)
        self.assertNotIn('lease_token',str(data));self.assertNotIn('commands',data['cycle'])
        for call in query.call_args_list:
            sql=call.args[1]
            if 'physical_stores' not in sql:
                self.assertIn('workspace_id=:ws',sql);self.assertIn('channel_store_id=:store',sql)
            if 'browser_commands' in sql:
                self.assertIn('b.agent_id=:agent',sql);self.assertEqual(call.kwargs['command'],command['id'])
                self.assertEqual(call.kwargs['dataset'],'traffic')

    def test_daily_summary_reads_report_sources_instead_of_newest_live_snapshot(self):
        owner,cycle_id,cycle,command,report,query=self.fixture('business_daily')
        cycle['commands']={};command.update(status='succeeded',snapshot={'metrics':{'poi_view_uv':12}},error_code=None)
        data=scope['cycle_detail'](owner,{},'agent',cycle_id)
        self.assertEqual(data['collections'][0]['source'],'existing')
        self.assertEqual(data['collections'][0]['snapshot']['metrics']['poi_view_uv'],12)
        self.assertEqual(data['collections'][0]['command']['id'],report['content']['datasets']['traffic']['snapshot_id'])

    def test_wrong_agent_missing_cycle_and_forbidden_access_cannot_read_details(self):
        owner,cycle_id,*_=self.fixture();query=Mock(return_value=None);scope['one']=query
        with self.assertRaises(DomainError) as error:scope['cycle_detail'](owner,{},'agent',cycle_id)
        self.assertEqual(error.exception.code,'NOT_FOUND');self.assertEqual(query.call_count,1)
        query.reset_mock();owner.agent.side_effect=DomainError('FORBIDDEN','no access',403)
        with self.assertRaises(DomainError):scope['cycle_detail'](owner,{},'agent',cycle_id)
        query.assert_not_called()
        owner.agent.side_effect=None;owner.agent.return_value=({'kind':'manager'},{},{})
        with self.assertRaises(DomainError) as error:scope['cycle_detail'](owner,{},'agent',cycle_id)
        self.assertEqual(error.exception.code,'CAPABILITY_UNAVAILABLE');query.assert_not_called()
