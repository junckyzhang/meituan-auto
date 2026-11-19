"""Disposable database only. No real browser writes or notifications."""
import os
import tempfile
import unittest
from uuid import uuid4
from datetime import datetime,timezone
import test_b1_postgres as foundation
from test_collection import identity_evidence


@unittest.skipUnless(os.environ.get('B1_TEST_DATABASE_URL'),'PostgreSQL integration database not configured')
class PromotionPostgresTests(unittest.TestCase):
    cleanup=foundation.PostgreSQLFoundationTests.cleanup
    def setUp(self):
        foundation.PostgreSQLFoundationTests.setUp(self)
        from backend.app.browser_service import BrowserService
        from backend.app.operations import Operations
        from backend.app.promotion_execution import PromotionExecution
        from backend.app.db import execute
        self.browser=BrowserService(self.service);self.host=str(uuid4())
        self.browser.host(self.admin,self.host,'Test',[{'directory':'Profile 2','name':'Store A'}])
        command=self.browser.enqueue(self.admin,str(self.ca['id']),'login',{'host_id':self.host,'source_directory':'Profile 2'})
        claimed=self.browser.claim(self.admin,self.host,supports_existing=True)
        self.browser.complete(self.admin,self.host,str(command['id']),{'lease_token':str(claimed['lease_token']),'source_directory':'Profile 2'})
        with self.engine.begin() as c:execute(c,"UPDATE browser_sessions SET status='ready',last_verified_at=now() WHERE cookie_id=:id",id=command['cookie_id'])
        self.agent=self.service.create_agent(self.admin,str(self.ca['id']),'bidder')
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.ops=Operations(self.service,self.tmp.name);self.execution=PromotionExecution(self.ops)

    def request(self,action='base_bid',key=None):
        return self.execution.request(self.admin,str(self.agent['id']),action,key or str(uuid4()),1)

    def claim(self):
        return self.browser.claim(self.admin,self.host,supports_existing=True,supports_desktop=True,
                                  supports_page_header_identity=True,supports_promotion_write=True)

    def receipt(self,command,read=False):
        stamp=datetime.now(timezone.utc).isoformat()
        return {'lease_token':str(command['lease_token']),'source_directory':'Profile 2','observed_store_id':'test-a',
                'identity_evidence':identity_evidence('test-a',parts=[]),
                'promotion_result':{'base_bid':1,'daily_budget':100,'verified_at':stamp} if read else
                 {'field':command['payload']['field'],'before':2,'after':command['payload']['target'],'target':command['payload']['target'],'verified_at':stamp}}

    def test_saved_amount_command_retry_and_permitted_receipt_are_idempotent(self):
        from backend.app.domain import DomainError
        key=str(uuid4());first=self.request(key=key);self.assertEqual(first['id'],self.request(key=key)['id'])
        command=self.claim();self.assertEqual(command['payload']['target'],1)
        self.assertTrue(self.browser.permit_write(self.admin,self.host,str(command['id']),str(command['lease_token']))['permitted'])
        with self.assertRaises(DomainError):self.browser.permit_write(self.admin,self.host,str(command['id']),str(command['lease_token']))
        receipt=self.receipt(command)
        first=self.browser.complete(self.admin,self.host,str(command['id']),receipt)
        self.assertEqual(first,self.browser.complete(self.admin,self.host,str(command['id']),receipt))
        self.assertEqual(self.ops.detail(self.admin,str(self.agent['id']))['executions'][0]['status'],'succeeded')

    def test_missing_permit_and_ambiguous_save_never_report_success(self):
        self.request();command=self.claim()
        result=self.browser.complete(self.admin,self.host,str(command['id']),self.receipt(command))
        self.assertEqual(result['error_code'],'PROMOTION_RESULT_UNKNOWN')
        self.request();command=self.claim()
        self.browser.permit_write(self.admin,self.host,str(command['id']),str(command['lease_token']))
        self.browser.complete(self.admin,self.host,str(command['id']),{'lease_token':str(command['lease_token']),'error_code':'DESKTOP_OPERATION_TIMEOUT'})
        self.assertEqual(self.browser.get(self.admin,str(command['id']))['error_code'],'PROMOTION_RESULT_UNKNOWN')
        self.assertIsNone(self.claim())

    def test_config_or_permission_changes_prevent_save_and_old_worker_is_rejected(self):
        from backend.app.domain import DomainError
        command=self.request()
        self.assertIsNone(self.browser.claim(self.admin,self.host,supports_existing=True,supports_desktop=True,supports_page_header_identity=True))
        self.assertEqual(self.browser.get(self.admin,str(command['id']))['error_code'],'BROWSER_WORKER_UPDATE_REQUIRED')
        self.request();command=self.claim()
        self.service.configure_agent(self.admin,str(self.agent['id']),1,{'base_bid':1.5},self.agent['relation_version'])
        with self.assertRaises(DomainError):self.browser.permit_write(self.admin,self.host,str(command['id']),str(command['lease_token']))
        with self.assertRaises(DomainError):self.browser.permit_write(self.admin,str(uuid4()),str(command['id']),str(command['lease_token']))

    def test_readback_is_separate_and_read_only(self):
        self.request('read');command=self.claim()
        self.assertEqual(command['payload'],{})
        result=self.browser.complete(self.admin,self.host,str(command['id']),self.receipt(command,True))
        self.assertEqual(result['promotion_result']['daily_budget'],100)

    def test_daily_budget_is_once_per_day_and_can_be_disabled_before_claim(self):
        self.service.configure_agent(self.admin,str(self.agent['id']),1,{'enabled':True,'auto_budget':True,'budget_time':'00:00'},self.agent['relation_version'])
        self.execution.tick();self.execution.tick()
        commands=self.ops.detail(self.admin,str(self.agent['id']))['executions']
        self.assertEqual(len(commands),1);self.assertTrue(commands[0]['payload']['automatic'])
        self.service.configure_agent(self.admin,str(self.agent['id']),2,{'auto_budget':False},self.agent['relation_version'])
        self.assertIsNone(self.claim())
        self.assertEqual(self.browser.get(self.admin,str(commands[0]['id']))['error_code'],'CONFIG_CHANGED')
