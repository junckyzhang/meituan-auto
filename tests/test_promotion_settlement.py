import ast
from copy import deepcopy
from datetime import datetime,timedelta,timezone
from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock,Mock,patch
from uuid import uuid4,uuid5,NAMESPACE_URL

from backend.app.promotion_settlement import non_execution_reason
from backend.app.bid_presentation import bid_summary
from backend.app.agent_policy import configuration
from backend.app.domain import DomainError,identifier
from test_manual_operations import method
from test_browser_continuation import function


def proposal(**updates):
    return dict(id=str(uuid4()),workspace_id='ws',channel_store_id='store',agent_id='bidder',
                command_id=None,execution_status=None,status='suggested',decision={'operation':'decrease'},
                created_at=datetime.now(timezone.utc),config_version=1,current_version=1,lifecycle='active',
                owner_active=True,config={'enabled':True,'mode':'auto'},**updates)


class SettlementTests(TestCase):
    def test_no_execution_is_explicit_and_dispatch_wait_is_bounded(self):
        p=proposal();now=p['created_at']
        self.assertIsNone(non_execution_reason(p,now+timedelta(seconds=119)))
        self.assertEqual(non_execution_reason(p,now+timedelta(seconds=120)),'PROMOTION_DISPATCH_TIMEOUT')
        for change,reason in [({'decision':{'operation':'hold'}},'NO_BID_CHANGE'),
                              ({'config':{'enabled':True,'mode':'suggest'}},'AUTO_EXECUTION_DISABLED'),
                              ({'config':{'enabled':False}},'AUTO_EXECUTION_DISABLED'),
                              ({'current_version':2},'CONFIG_CHANGED'),
                              ({'lifecycle':'archived'},'CONFIG_CHANGED'),
                              ({'owner_active':False},'REQUESTER_DISABLED')]:
            self.assertEqual(non_execution_reason(dict(p,**change),now),reason)

    def run_settlement(self,p,lock=True,recover=None):
        queries=[];writes=[];expire=Mock()
        def one(c,sql,**params):
            queries.append((sql,params))
            if 'pg_try_advisory_xact_lock' in sql:return {'ok':lock}
            if 'FROM promotion_proposals' in sql:return p
            if 'FROM browser_commands' in sql:return recover
            raise AssertionError(sql)
        tree=ast.parse(Path('backend/app/promotion_settlement.py').read_text())
        fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='settle_report')
        fn.body=[n for n in fn.body if not isinstance(n,ast.ImportFrom)]
        scope={'one':one,'rows':Mock(return_value=[{'id':p['id']}]),
               'execute':lambda c,sql,**params:writes.append((sql,params)),
               'BrowserService':lambda service:MagicMock(expire=expire),'datetime':datetime,'timezone':timezone,
               'non_execution_reason':non_execution_reason,'uuid5':uuid5,'NAMESPACE_URL':NAMESPACE_URL}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'settlement.py','exec'),scope)
        ready=scope['settle_report'](None,{'id':'report','workspace_id':'ws','channel_store_id':'store'},None)
        expire.assert_called_once_with(None)
        self.assertEqual(scope['rows'].call_args.kwargs,{'report':'report','ws':'ws','store':'store'})
        return ready,writes,queries

    def test_floor_skip_finishes_without_waiting_for_dispatch(self):
        p=proposal()
        p['decision']={'operation':'decrease','before':.5,'target':.4}
        ready,writes,_=self.run_settlement(p)
        self.assertTrue(ready)
        self.assertEqual(writes[0][1]['reason'],'PLATFORM_MIN_BID')
        self.assertIn("status='skipped'",writes[0][0])

    def test_queued_running_and_inflight_dispatch_block_but_terminal_commands_allow_send(self):
        for state in ('queued','running','succeeded','failed','cancelled',None):
            p=proposal();p.update(command_id='command',execution_status=state)
            ready,writes,_=self.run_settlement(p)
            self.assertEqual(ready,state in ('succeeded','failed','cancelled'))
            self.assertEqual(writes,[])
        ready,writes,queries=self.run_settlement(proposal(),lock=False)
        self.assertFalse(ready);self.assertFalse(writes);self.assertEqual(len(queries),1)

    def test_enqueue_link_crash_recovers_exact_command_instead_of_declaring_no_execution(self):
        p=proposal();p['created_at']-=timedelta(minutes=10)
        ready,writes,queries=self.run_settlement(p,recover={'id':'existing','status':'running'})
        self.assertFalse(ready);self.assertEqual(len(writes),1)
        self.assertEqual(writes[0][1]['command'],'existing')
        params=next(params for sql,params in queries if 'FROM browser_commands' in sql)
        self.assertEqual(params['key'],str(uuid5(NAMESPACE_URL,'promotion-proposal:'+p['id'])))
        self.assertEqual((params['ws'],params['store'],params['agent']),('ws','store','bidder'))

    def test_unsubmitted_decision_is_finalized_once_with_a_reason(self):
        p=proposal();p['config']['mode']='suggest'
        ready,writes,_=self.run_settlement(p)
        self.assertTrue(ready);self.assertEqual(writes[0][1]['reason'],'AUTO_EXECUTION_DISABLED')
        p['status']='skipped'
        ready,writes,_=self.run_settlement(p)
        self.assertTrue(ready);self.assertEqual(writes,[])
        self.assertEqual(bid_summary({'operation':'decrease','execution_status':'skipped','non_execution_reason':'AUTO_EXECUTION_DISABLED'}),
                         ['本次未调价：自动执行未开启'])

    def test_request_lock_covers_enqueue_link_and_is_released_on_failure(self):
        owner=MagicMock();owner._request.side_effect=DomainError('BROWSER_BUSY','busy',409)
        one=Mock();execute=Mock()
        request=function('backend/app/promotion_execution.py','request',{'one':one,'execute':execute,'identifier':identifier})
        pid=str(uuid4())
        with self.assertRaises(DomainError):request(owner,{},'agent','proposal','key',1,pid,True)
        self.assertEqual(one.call_args.kwargs['key'],'promotion-proposal:'+pid)
        self.assertEqual(execute.call_args.kwargs['key'],'promotion-proposal:'+pid)
        owner._request.assert_called_once()

    def test_finalized_report_cannot_be_dispatched_after_no_execution_was_broadcast(self):
        owner=MagicMock();owner.ops.agent.return_value=({'id':'agent','kind':'bidder','current_version':1},{'id':'store'},{'config':{}})
        p=proposal();p['status']='skipped'
        request=function('backend/app/promotion_execution.py','_request',{'one':Mock(return_value=p),'configuration':configuration,
            'identifier':identifier,'DomainError':DomainError,'uuid5':uuid5,'NAMESPACE_URL':NAMESPACE_URL})
        with self.assertRaises(DomainError) as error:request(owner,{},'agent','proposal','key',1,p['id'],True)
        self.assertEqual(error.exception.code,'PROMOTION_FINALIZED');owner.browser.enqueue.assert_not_called()


class DeliveryGateTests(TestCase):
    def test_manual_and_automatic_delivery_wait_without_send_attempt_then_use_final_result(self):
        for automatic in (True,False):
            owner=MagicMock();owner.service=Mock()
            cfg={'enabled':True,'subscriptions':['traffic_halfhour']}
            owner.agent.return_value=({}, {'id':'store','physical_store_id':'physical','name':'店'}, {'config':cfg,'version':1})
            delivery={'id':'delivery','target_id':'target','requested_by':'owner','target_version':1,
                      'report_id':'report','automatic':automatic,'manager_version':1}
            report={'id':'report','workspace_id':'ws','channel_store_id':'store','kind':'traffic_halfhour',
                    'slot':datetime.now(timezone.utc),'content':{'workbook_state':'saved','table':{'ad_cost':5}}}
            def one(c,sql,**params):
                if 'FROM agent_deliveries' in sql:return delivery
                if 'FROM notification_targets' in sql:return {'enabled':True,'version':1,'agent_id':'manager','secret_cipher':'secret'}
                if 'FROM members' in sql:return {'id':'owner'}
                if 'FROM agent_reports' in sql:return report
                if 'FROM physical_stores' in sql:return {'timezone':'Asia/Shanghai'}
                raise AssertionError(sql)
            execute=Mock();send=Mock(return_value=('sent',None));render=Mock(return_value='已降价：1.70 → 1.60 元。转化率偏低。')
            deliver=method('deliver',{'one':one,'execute':execute,'send':send,'report_text':render,'in_broadcast_window':lambda *args:True})
            original=deepcopy(report)
            with patch('backend.app.promotion_settlement.settle_report',return_value=False),patch('backend.app.bid_presentation.delivery_bid_actions') as overlay:
                deliver(owner,'delivery');send.assert_not_called();render.assert_not_called();overlay.assert_not_called()
                self.assertIn('WAITING_BID_RESULT',execute.call_args.args[1])
                self.assertNotIn('attempts=attempts+1',execute.call_args.args[1])
            final=dict(report,content=dict(report['content'],bid_actions=[{'operation':'decrease','execution_status':'succeeded',
                'execution_result':{'before':1.7,'after':1.6}}]))
            with patch('backend.app.promotion_settlement.settle_report',return_value=True),patch('backend.app.bid_presentation.delivery_bid_actions',return_value=final):
                deliver(owner,'delivery');send.assert_called_once();self.assertEqual(render.call_args.args[1],final)
            self.assertEqual(report,original)
