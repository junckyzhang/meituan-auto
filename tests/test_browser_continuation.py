import ast
import logging
import unittest
from pathlib import Path
from unittest.mock import MagicMock,Mock,patch
from types import SimpleNamespace
from uuid import uuid4
from backend.app.continuation import resume_browser_work
from test_manual_operations import method


def function(path,name,namespace):
    tree=ast.parse(Path(path).read_text())
    node=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name==name)
    node.decorator_list=[]
    node.returns=None
    for arg in node.args.args:arg.annotation=None
    node.args.defaults=[]
    exec(compile(ast.Module(body=[node],type_ignores=[]),path,'exec'),namespace)
    return namespace[name]

class BrowserContinuationTests(unittest.TestCase):
    def test_redis_failure_does_not_skip_operations_tick(self):
        legacy=Mock(side_effect=ConnectionError('redis down'));legacy.__name__='scheduler_tick'
        operations=Mock();operations.__name__='operations_tick'
        promotion=Mock();promotion.__name__='promotion_tick'
        delivery=Mock();delivery.__name__='delivery_tick'
        run=function('backend/app/runtime.py','scheduler_once',{'scheduler_tick':legacy,'operations_tick':operations,'delivery_tick':delivery,'promotion_tick':promotion,'logging':Mock()})
        run();legacy.assert_called_once();operations.assert_called_once()
        promotion.assert_called_once()
        delivery.assert_called_once()

    def test_report_cycle_failure_does_not_prevent_delivery_dispatch(self):
        operations=Mock(side_effect=RuntimeError('report processing failed'));operations.__name__='operations_tick'
        delivery=Mock();delivery.__name__='delivery_tick'
        run=function('backend/app/runtime.py','scheduler_once',{'scheduler_tick':Mock(),'operations_tick':operations,
            'delivery_tick':delivery,'promotion_tick':Mock(),'logging':Mock()})
        run();delivery.assert_called_once()

    def test_committed_receipt_responds_before_background_continuation(self):
        events=[];ops=Mock();browser=Mock();background=Mock();payload=Mock()
        browser.complete.side_effect=lambda *args:events.append('commit') or {'ok':True}
        background.add_task.side_effect=lambda *args:events.append('schedule')
        complete=function('backend/app/main.py','complete_browser',{'browsers':browser,'operations':ops})
        result=complete('host','command',payload,background,{'id':'actor'})
        self.assertEqual(events,['commit','schedule']);self.assertEqual(result,{'ok':True})
        ops.resume_host.assert_not_called()
        self.assertEqual(background.add_task.call_args.args[1:],(ops,{'id':'actor'},'host','command'))
        browser.complete.side_effect=ValueError('bad receipt');background.reset_mock()
        with self.assertRaises(ValueError):complete('host','command',payload,background,{'id':'actor'})
        background.add_task.assert_not_called()

    def test_host_claim_resumes_persisted_cycle_before_fetching_next_command(self):
        events=[];ops=Mock();ops.resume_host.side_effect=lambda *args:events.append('advance')
        browser=Mock();browser.claim.side_effect=lambda *args,**kwargs:events.append('claim') or {'kind':'agent.collect_promo'}
        claim=function('backend/app/main.py','claim_browser',{'operations':ops,'browsers':browser})
        result=claim('host',MagicMock(),{'id':'actor'})
        self.assertEqual(events,['advance','claim']);self.assertEqual(result['kind'],'agent.collect_promo')

    def test_continuation_failure_cannot_turn_successful_receipt_into_failed_receipt(self):
        ops=Mock();ops.resume_host.side_effect=RuntimeError('private diagnostic')
        with self.assertLogs(level='WARNING') as log:resume_browser_work(ops,{},'host','command')
        self.assertNotIn('private diagnostic',''.join(log.output));self.assertIn('RuntimeError',''.join(log.output))

    def test_resumption_checks_host_ownership_and_filters_completed_bound_commands(self):
        service=MagicMock();service.fresh_actor.return_value={'id':'actor','workspace_id':'ws'}
        owner=MagicMock(service=service);browser=MagicMock();queries=[]
        def rows(c,sql,**params):queries.append((sql,params));return [{'id':'cycle'}]
        resume=method('resume_host',{'rows':rows})
        with patch.dict('sys.modules',{'backend.app.browser_service':SimpleNamespace(BrowserService=Mock(return_value=browser)),
                                      'backend.app.promotion_execution':SimpleNamespace(PromotionExecution=Mock())}):
            host=str(uuid4());command=str(uuid4());resume(owner,{},host,command)
            browser.owned_host.assert_called_once();owner.try_advance.assert_called_once()
            sql,params=queries[0]
            self.assertEqual(params,{'ws':'ws','host':host,'command':command})
            for scope in ('cy.workspace_id=:ws','p.host_id=:host',"b.status IN ('succeeded','failed','cancelled')",'cy.commands @>'):self.assertIn(scope,sql)
            browser.owned_host.side_effect=PermissionError();owner.try_advance.reset_mock()
            with self.assertRaises(PermissionError):resume(owner,{},host,command)
            owner.try_advance.assert_not_called()
