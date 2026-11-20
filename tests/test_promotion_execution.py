import ast
from datetime import datetime,timezone,timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock,Mock,patch
from uuid import uuid4
from backend.app.promotion import validate_payload,validate_result
from backend.app.domain import DomainError,identifier
from backend.app.agent_policy import configuration
from test_browser_continuation import function
from test_original_bid_policy import observation


class PromotionValidationTests(TestCase):
    def payload(self):return {'field':'base_bid','target':1.8,'expected_before':1.7,'automatic':False}
    def result(self):return {'field':'base_bid','target':1.8,'before':1.7,'after':1.8,'verified_at':datetime.now(timezone.utc).isoformat()}
    def test_only_typed_amounts_and_known_settings_cross_the_bridge(self):
        validate_payload(self.payload());validate_payload({},True)
        for delta in ({'target':True},{'target':0},{'target':1.234},{'field':'targeting'},{'url':'https://example.com'},{'automatic':'true'}):
            with self.assertRaises(DomainError):validate_payload(dict(self.payload(),**delta))
        with self.assertRaises(DomainError):validate_payload(self.payload(),True)
    def test_only_exact_fresh_readback_can_report_success(self):
        validate_result(self.result(),self.payload())
        validate_result(dict(self.result(),verified_at=datetime.now(timezone.utc).isoformat().replace('+00:00','Z')),self.payload())
        for delta in ({'after':1.9},{'before':1.6},{'target':1.9},{'field':'daily_budget'},{'cookie':'secret'},
                      {'verified_at':datetime.now().isoformat()},{'verified_at':(datetime.now(timezone.utc)-timedelta(minutes=6)).isoformat()}):
            with self.assertRaises(DomainError):validate_result(dict(self.result(),**delta),self.payload())
        validate_result(dict(self.result(),before=1.8),self.payload()) # already at target: no save
    def test_auto_mode_is_explicit_and_does_not_enable_budget_implicitly(self):
        cfg=configuration('bidder',{'mode':'auto','enabled':True})
        self.assertFalse(cfg['auto_budget'])
        with self.assertRaises(DomainError):configuration('bidder',{'auto_budget':'true'})


def service_method(name,namespace):
    tree=ast.parse(Path('backend/app/browser_service.py').read_text());cls=next(n for n in tree.body if isinstance(n,ast.ClassDef))
    node=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name==name)
    scope={'datetime':datetime,'timezone':timezone,'DomainError':DomainError,'identifier':identifier,**namespace}
    exec(compile(ast.Module(body=[node],type_ignores=[]),'browser_service.py','exec'),scope)
    return scope[name]

class SavePermitTests(TestCase):
    def test_one_use_permit_checks_ownership_lease_and_current_policy_before_marking_save(self):
        command={'kind':'agent.promotion_write','status':'running','lease_token':'lease',
                 'lease_until':datetime.now(timezone.utc)+timedelta(minutes=1),'write_started_at':None}
        events=[];owner=MagicMock();owner.service.fresh_actor.return_value={'workspace_id':'ws'}
        owner.authorize.side_effect=lambda *args:events.append('authorize')
        def execute(*args,**kwargs):events.append('mark');command['write_started_at']=datetime.now(timezone.utc)
        permit=service_method('permit_write',{'one':lambda *a,**k:command,'execute':execute})
        args=(owner,{},str(uuid4()),str(uuid4()),'lease')
        self.assertEqual(permit(*args),{'permitted':True});self.assertEqual(events,['authorize','mark'])
        owner.owned_host.assert_called_once()
        with self.assertRaisesRegex(DomainError,''):permit(*args)
        self.assertEqual(events.count('mark'),1)
    def test_revoked_policy_and_expired_or_wrong_lease_never_allow_save(self):
        base={'kind':'agent.promotion_write','status':'running','lease_token':'lease','write_started_at':None,
              'lease_until':datetime.now(timezone.utc)+timedelta(minutes=1)}
        for delta in ({'status':'failed'},{'lease_token':'different'},{'lease_until':datetime.now(timezone.utc)-timedelta(seconds=1)},{}):
            owner=MagicMock();owner.service.fresh_actor.return_value={'workspace_id':'ws'}
            if not delta:owner.authorize.side_effect=DomainError('CONFIG_CHANGED','changed',409)
            execute=Mock();permit=service_method('permit_write',{'one':lambda *a,**k:dict(base,**delta),'execute':execute})
            with self.assertRaises(DomainError):permit(owner,{},str(uuid4()),str(uuid4()),'lease')
            execute.assert_not_called()

class ExecutionRequestTests(TestCase):
    def test_request_resolves_amount_from_saved_config_and_rejects_wrong_role_or_version(self):
        from uuid import uuid5,NAMESPACE_URL
        agent={'id':'agent','kind':'bidder','current_version':4}
        owner=MagicMock();owner.ops.agent.return_value=(agent,{'id':'store'},{'config':{'base_bid':1.9}})
        owner.browser.enqueue.return_value={'id':'command','lease_token':'private'}
        request=function('backend/app/promotion_execution.py','_request',{'configuration':configuration,'identifier':identifier,
            'DomainError':DomainError,'uuid5':uuid5,'NAMESPACE_URL':NAMESPACE_URL,'one':Mock(),'execute':Mock()})
        result=request(owner,{'id':'actor'},'agent','base_bid',str(uuid4()),4,None,False)
        self.assertNotIn('lease_token',result)
        data=owner.browser.enqueue.call_args.args[3]
        self.assertEqual(data['payload'],{'field':'base_bid','target':1.9,'expected_before':None,'automatic':False})
        self.assertEqual(data['expected_config_version'],4)
        owner.browser.enqueue.reset_mock()
        with self.assertRaises(DomainError):request(owner,{},'agent','base_bid',str(uuid4()),3,None,False)
        agent['kind']='analyst'
        with self.assertRaises(DomainError):request(owner,{},'agent','base_bid',str(uuid4()),4,None,False)
        owner.browser.enqueue.assert_not_called()

class AutomaticExecutionTests(TestCase):
    def test_floor_hold_does_not_dispatch_and_old_proposal_is_finalized_without_browser(self):
        from uuid import uuid5,NAMESPACE_URL
        from backend.app.agent_policy import bid_decision
        now,report=observation(3,0,1,bid=.5)
        decision=bid_decision(configuration('bidder',{'min_bid':.1}),report,now)
        agent={'id':str(uuid4()),'current_version':1,'created_by':'owner','workspace_id':'ws',
               'timezone':'Asia/Shanghai','config':{'enabled':True,'mode':'auto','min_bid':.1},'kind':'bidder'}
        proposal={'id':str(uuid4()),'command_id':None,'status':'suggested','config_version':1,'decision':decision}
        owner=MagicMock()
        get=Mock(side_effect=lambda c,sql,**k:proposal if 'promotion_proposals' in sql else {'id':'owner'})
        advance=function('backend/app/promotion_execution.py','advance',{'configuration':configuration,'datetime':datetime,
            'timezone':timezone,'ZoneInfo':__import__('zoneinfo').ZoneInfo,'one':get,'uuid4':uuid4})
        advance(owner,agent);owner.request.assert_not_called()
        # A pre-upgrade proposal must be finalized rather than enqueued below 0.5.
        proposal['decision']={'operation':'decrease','before':.5,'target':.4}
        owner.ops.agent.return_value=(agent,{'id':'store'},{'config':agent['config']})
        writes=Mock()
        request=function('backend/app/promotion_execution.py','_request',{'configuration':configuration,'identifier':identifier,
            'DomainError':DomainError,'uuid5':uuid5,'NAMESPACE_URL':NAMESPACE_URL,'one':get,'execute':writes})
        result=request(owner,{'id':'owner'},agent['id'],'proposal',str(uuid4()),1,proposal['id'],True)
        self.assertEqual(result['status'],'skipped')
        self.assertEqual(result['non_execution_reason'],'PLATFORM_MIN_BID')
        owner.browser.enqueue.assert_not_called()
        writes.assert_called_once()
        self.assertEqual(writes.call_args.kwargs['reason'],'PLATFORM_MIN_BID')

    def test_latest_proposal_is_not_replayed_and_disabled_mode_does_not_dispatch(self):
        agent={'id':str(uuid4()),'current_version':1,'created_by':'owner','workspace_id':'ws','timezone':'Asia/Shanghai',
               'config':{'enabled':True,'mode':'auto'}}
        owner=MagicMock();owner.request=Mock()
        proposal={'id':str(uuid4()),'command_id':None,'status':'suggested','decision':{'operation':'increase'}}
        get=Mock(side_effect=lambda c,sql,**k:proposal if 'promotion_proposals' in sql else {'id':'owner'})
        advance=function('backend/app/promotion_execution.py','advance',{'configuration':configuration,'datetime':datetime,'timezone':timezone,'ZoneInfo':__import__('zoneinfo').ZoneInfo,'one':get,'uuid4':uuid4})
        advance(owner,agent);owner.request.assert_called_once();self.assertTrue(owner.request.call_args.args[-1])
        proposal['command_id']='already-submitted';owner.request.reset_mock();advance(owner,agent);owner.request.assert_not_called()
        proposal['command_id']=None;agent['config']['mode']='suggest';advance(owner,agent);owner.request.assert_not_called()
        agent['config']['mode']='auto';proposal['decision']={'operation':'hold','reason':'window_mismatch'}
        advance(owner,agent);owner.request.assert_not_called()

    def test_save_rechecks_disabled_automation_ambiguous_prior_save_and_stale_report(self):
        from backend.app.agent_policy import bid_decision
        cfg=configuration('bidder',{'enabled':True,'mode':'auto'})
        now,report=observation(3,1,1)
        state={'uncertain':False,'cfg':cfg}
        def one(c,sql,**params):
            if 'agent_config_versions' in sql:return {'config':state['cfg']}
            if 'PROMOTION_RESULT_UNKNOWN' in sql:return {'id':'uncertain'} if state['uncertain'] else None
            if 'promotion_proposals' in sql:return {'config_version':1,'content':report}
            if 'physical_stores' in sql:return {'timezone':'Asia/Shanghai'}
            raise AssertionError(sql)
        validate=function('backend/app/promotion_execution.py','validate_execution',{'configuration':configuration,'one':one,
            'datetime':datetime,'timezone':timezone,'identifier':identifier,'DomainError':DomainError,'bid_decision':bid_decision,
            'history':lambda *a:{'last_action':None,'daily_count':0}})
        command={'id':str(uuid4()),'agent_id':'agent','agent_config_version':1,
                 'payload':{'automatic':True,'field':'base_bid','target':1.8,'expected_before':1.7,'proposal_id':str(uuid4())}}
        channel={'id':'store','physical_store_id':'physical'}
        validate(None,command,channel)
        cfg['enabled']=False
        with self.assertRaises(DomainError) as error:validate(None,command,channel)
        self.assertEqual(error.exception.code,'AUTO_EXECUTION_DISABLED')
        cfg['enabled']=True;state['uncertain']=True
        with self.assertRaises(DomainError) as error:validate(None,command,channel)
        self.assertEqual(error.exception.code,'PROMOTION_RECHECK_REQUIRED')
        state['uncertain']=False;report['datasets']['promo']['collected_at']=(now-timedelta(hours=1)).isoformat()
        with self.assertRaises(DomainError) as error:validate(None,command,channel)
        self.assertEqual(error.exception.code,'PROMOTION_DECISION_EXPIRED')
