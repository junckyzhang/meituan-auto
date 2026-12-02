"""Real receipt transaction tests; only an explicitly supplied disposable DB."""
import os
import unittest
from copy import deepcopy
from datetime import date,datetime,timedelta,timezone
from uuid import uuid4
from io import BytesIO
import test_b1_postgres as foundation
from test_orders import order

@unittest.skipUnless(os.environ.get('B1_TEST_DATABASE_URL'),'PostgreSQL integration database not configured')
class OrdersPostgresTests(unittest.TestCase):
    cleanup=foundation.PostgreSQLFoundationTests.cleanup

    def setUp(self):
        foundation.PostgreSQLFoundationTests.setUp(self)
        from backend.app.browser_service import BrowserService
        self.browser=BrowserService(self.service);self.host=str(uuid4());self.agents={}
        profiles=[{'directory':'Profile 2','name':'Order fixture A'},{'directory':'Profile 3','name':'Order fixture B'}]
        self.browser.host(self.admin,self.host,'Order test',profiles)
        for channel,profile in zip((self.ca,self.cb),profiles):
            login=self.browser.enqueue(self.admin,str(channel['id']),'login',{'host_id':self.host,'source_directory':profile['directory']})
            claimed=self.browser.claim(self.admin,self.host,supports_existing=True)
            self.browser.complete(self.admin,self.host,str(login['id']),{'lease_token':str(claimed['lease_token']),'source_directory':profile['directory']})
            self.agents[str(channel['id'])]=self.service.create_agent(self.admin,str(channel['id']),'analyst')

    def collect(self,channel,cancelled=True,invalid=False):
        command=self.browser.agent_command(self.admin,str(self.agents[str(channel['id'])]['id']),'orders',str(uuid4()))
        claimed=self.browser.claim(self.admin,self.host,supports_existing=True,supports_desktop=True,
          supports_page_header_identity=True,supports_collection=True,supports_orders=True)
        today=command['payload']['target_date']
        snapshot={'dataset':'orders','observed_store_id':channel['external_store_id'],'parts':['orders'],'collected_at':datetime.now(timezone.utc).isoformat(),
            'metrics':{'target_date':today,'errors':[],'days':[
                {'date':today,'orders':[order(today)],'cancelled_sequences':['3'] if cancelled else [],'all_complete':True,'cancelled_complete':not invalid}]}}
        data={'lease_token':str(claimed['lease_token']),'source_directory':claimed['source_directory'],'observed_store_id':channel['external_store_id'],
              'collection':snapshot,'identity_evidence':{'method':'page_header','observed_store_id':channel['external_store_id'],'observed_at':snapshot['collected_at'],'parts':['orders']}}
        result=self.browser.complete(self.admin,self.host,str(command['id']),data)
        return command,data,result

    def test_failed_command_keeps_authorized_progress_for_export_and_rejects_late_writes(self):
        from backend.app.orders import export_orders
        from backend.app.domain import DomainError
        from openpyxl import load_workbook
        cmd=self.browser.agent_command(self.admin,str(self.agents[str(self.ca['id'])]['id']),'orders',str(uuid4()))
        claimed=self.browser.claim(self.admin,self.host,supports_existing=True,supports_desktop=True,
            supports_page_header_identity=True,supports_collection=True,supports_orders=True)
        command_id=str(cmd['id'])
        day=cmd['payload']['target_date']
        data=dict(order=order(day,sequence='2'),phase='expanded',revision=1,error_code=None,
            lease_token=str(claimed['lease_token']),source_directory=claimed['source_directory'],
            observed_store_id=self.ca['external_store_id'])
        def write(**changes):
            return self.browser.save_order_progress(self.admin,self.host,command_id,dict(data,**changes))
        with self.assertRaises(DomainError):write(observed_store_id=self.cb['external_store_id'])
        with self.assertRaises(DomainError):write(lease_token=str(uuid4()))
        self.assertTrue(write()['saved'])
        self.browser.complete(self.admin,self.host,command_id,dict(lease_token=data['lease_token'],
            error_stage='page',error_code='DESKTOP_OPERATION_TIMEOUT'))
        with self.assertRaises(DomainError):write(revision=2)
        with self.assertRaises(DomainError):export_orders(self.service,self.admin,str(self.cb['id']),day,command_id)
        book=load_workbook(BytesIO(export_orders(self.service,self.admin,str(self.ca['id']),day,command_id)))
        row=dict(zip(*list(book.active.values)[:2]))
        self.assertEqual(row['订单序号'],'2')
        self.assertEqual(row['任务错误码'],'DESKTOP_OPERATION_TIMEOUT')
        book.close()

    def test_daily_replacement_isolates_identical_order_ids(self):
        from backend.app.db import rows
        from backend.app.orders import export_orders
        from openpyxl import load_workbook
        a,data,result=self.collect(self.ca,False);self.collect(self.cb,False)
        self.assertEqual(self.browser.complete(self.admin,self.host,str(a['id']),data),result)
        latest,_,_=self.collect(self.ca,True)
        with self.engine.connect() as c:
            records=rows(c,'SELECT channel_store_id,validity,fields,items FROM merchant_orders WHERE workspace_id=:ws',ws=self.ws)
        self.assertEqual(len(records),2)
        for r in records:
            self.assertEqual(r['validity'],'无效订单' if r['channel_store_id']==self.ca['id'] else '有效订单')
            self.assertEqual(r['fields']['商家预计收入（扣除运费）'],15.44)
            self.assertEqual(len(r['items']),2)
        book=load_workbook(BytesIO(export_orders(self.service,self.admin,str(self.ca['id']),data['collection']['metrics']['target_date'])))
        self.assertEqual(book.active.max_row,3);book.close()
        from backend.app.orders import export_order_collection
        for command,validity in [(a,'有效'),(latest,'无效订单')]:
            with BytesIO(export_order_collection(self.service,self.admin,str(self.ca['id']),str(command['id']))) as buf:
                book=load_workbook(buf)
                self.assertEqual(book.active['Z2'].value,validity)
                book.close()
        other=self.service.create_member(self.admin,{'name':'other','role':'operator','physical_store_ids':[str(self.b['id'])]})
        from backend.app.domain import DomainError
        scoped_actor=self.service.actor(other['token'])
        with self.assertRaises(DomainError):export_orders(self.service,scoped_actor,str(self.ca['id']),data['collection']['metrics']['target_date'])
        with self.assertRaises(DomainError):export_order_collection(self.service,scoped_actor,str(self.ca['id']),str(a['id']))

    def test_invalid_scan_does_not_modify_orders_or_persist_snapshot(self):
        from backend.app.db import one
        self.collect(self.ca,False)
        command,_,result=self.collect(self.ca,True,invalid=True)
        self.assertEqual(result['error_code'],'INVALID_ORDER_COLLECTION')
        with self.engine.connect() as c:
            self.assertEqual(one(c,"SELECT count(*) n FROM merchant_orders WHERE workspace_id=:ws AND validity='有效订单'",ws=self.ws)['n'],1)
            self.assertIsNone(one(c,'SELECT command_id FROM collection_snapshots WHERE command_id=:id',id=command['id']))
