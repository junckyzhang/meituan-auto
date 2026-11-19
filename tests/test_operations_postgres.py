"""Requires explicitly configured disposable PostgreSQL migrated to head; never sends externally."""
import os
import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
import test_b1_postgres as foundation

@unittest.skipUnless(os.environ.get('B1_TEST_DATABASE_URL'),'PostgreSQL integration database not configured')
class OperationsPostgresTests(unittest.TestCase):
    cleanup=foundation.PostgreSQLFoundationTests.cleanup
    def setUp(self):
        foundation.PostgreSQLFoundationTests.setUp(self)
        from backend.app.operations import Operations
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.ops=Operations(self.service,self.tmp.name)
        self.analyst=self.service.create_agent(self.admin,str(self.ca['id']),'analyst')
        self.manager=self.service.create_agent(self.admin,str(self.ca['id']),'manager')

    def automatic_cycle(self):
        from backend.app.agent_policy import slot_at
        with self.engine.begin() as c:
            a,_,_=self.ops.agent(c,self.admin,str(self.analyst['id']),True)
            return self.ops.create_cycle(c,a,'traffic_halfhour',slot_at(datetime.now(timezone.utc),'Asia/Shanghai'),self.admin['id'])

    def test_role_history_pages_all_same_timestamp_rows_and_isolates_date_and_agent(self):
        from backend.app.agent_history import history_page
        from backend.app.db import execute
        from uuid import uuid4
        at=datetime.fromisoformat('2026-11-19T09:00:00+08:00')
        with self.engine.begin() as c:
            for index in range(13):
                execute(c,'''INSERT INTO agent_cycles(id,workspace_id,channel_store_id,agent_id,kind,slot,
                    config_version,requested_by,trigger_source,request_id)
                    VALUES(:id,:ws,:store,:agent,'traffic_halfhour',:at,1,:actor,'manual',:request)''',
                    id=uuid4(),ws=self.ws,store=self.ca['id'],agent=self.analyst['id'],
                    at=at if index<12 else at-timedelta(days=1),actor=self.admin['id'],request=uuid4())
        first=history_page(self.ops,self.admin,str(self.analyst['id']),'2026-11-19')
        self.assertEqual(len(first['items']),10)
        second=history_page(self.ops,self.admin,str(self.analyst['id']),'2026-11-19',first['next_cursor'])
        self.assertEqual(len(second['items']),2);self.assertIsNone(second['next_cursor'])
        self.assertEqual(len({str(x['id']) for x in first['items']+second['items']}),12)
        self.assertEqual(len(history_page(self.ops,self.admin,str(self.analyst['id']),'2026-11-18')['items']),1)
        for agent in (self.manager,self.service.create_agent(self.admin,str(self.ca['id']),'bidder')):
            self.assertEqual(history_page(self.ops,self.admin,str(agent['id']),'2026-11-19')['items'],[])

    def test_same_slot_idempotency_reports_and_scope(self):
        from backend.app.domain import DomainError
        first=self.automatic_cycle()
        again=self.automatic_cycle()
        self.assertEqual(first['id'],again['id'])
        viewer=self.service.create_member(self.admin,{'name':'viewer','role':'viewer','physical_store_ids':[str(self.a['id'])]})
        with self.assertRaises(DomainError):self.ops.cycle(self.service.actor(viewer['token']),str(self.analyst['id']))
        other=self.service.create_member(self.admin,{'name':'other','role':'operator','physical_store_ids':[str(self.b['id'])]})
        with self.assertRaises(DomainError):self.ops.detail(self.service.actor(other['token']),str(self.analyst['id']))
        self.ops.advance(str(first['id']),first['slot']+timedelta(minutes=11))
        detail=self.ops.detail(self.admin,str(self.manager['id']))
        self.assertEqual(detail['cycles'][0]['state'],'missed')
        self.assertEqual(len(detail['reports']),1)
        self.ops.advance(str(first['id']),first['slot']+timedelta(minutes=12))
        self.assertEqual(len(self.ops.detail(self.admin,str(self.manager['id']))['reports']),1)

    def test_note_edits_preserve_business_config_and_version_conflicts(self):
        from backend.app.domain import DomainError
        aid=str(self.analyst['id'])
        self.service.configure_agent(self.admin,aid,1,{'enabled':True},self.analyst['relation_version'])
        self.service.configure_agent(self.admin,aid,2,{'note':'new'},self.analyst['relation_version'])
        self.assertTrue(self.ops.detail(self.admin,aid)['config']['enabled'])
        with self.assertRaises(DomainError):self.service.configure_agent(self.admin,aid,1,{},self.analyst['relation_version'])

    def test_secret_is_encrypted_target_rotation_skips_queue_and_unknown_does_not_resend(self):
        from backend.app.db import one
        aid=str(self.manager['id'])
        secret={'mode':'webhook','webhook':'https://open.feishu.cn/open-apis/bot/v2/hook/'+'a'*32}
        target=self.ops.target(self.admin,aid,{'name':'test','enabled':True,'secret':secret})
        detail=self.ops.detail(self.admin,aid)
        self.assertNotIn('secret_cipher',detail['targets'][0]);self.assertNotIn('secret',detail['targets'][0])
        with self.engine.connect() as c:
            stored=one(c,'SELECT secret_cipher FROM notification_targets WHERE id=:id',id=target['id'])
        self.assertNotIn(secret['webhook'],stored['secret_cipher'])
        d=self.ops.queue_message(self.admin,aid,str(target['id']))
        with patch('backend.app.operations.send',return_value=('unknown','DELIVERY_UNCONFIRMED')) as sender:
            self.ops.deliver(str(d['id']));self.ops.deliver(str(d['id']))
            self.assertEqual(sender.call_count,1)
        self.assertEqual(self.ops.detail(self.admin,aid)['deliveries'][0]['status'],'unknown')
        pending=self.ops.queue_message(self.admin,aid,str(target['id']))
        self.ops.target(self.admin,aid,{'id':str(target['id']),'expected_version':1,'name':'changed','enabled':True})
        with patch('backend.app.operations.send') as sender:
            self.ops.deliver(str(pending['id']));sender.assert_not_called()

    def test_materialization_failure_blocks_delivery_then_retry_uses_same_table(self):
        from backend.app.datasets import dataset_directory
        from backend.app.halfhour import TABLE_SHEET
        from openpyxl import load_workbook
        first=self.automatic_cycle()
        self.ops.advance(str(first['id']),first['slot']+timedelta(minutes=11))
        report=self.ops.detail(self.admin,str(self.manager['id']))['reports'][0]
        self.assertEqual(report['content']['workbook_state'],'pending')
        target=self.ops.target(self.admin,str(self.manager['id']),{'name':'test','enabled':True,'secret':{'mode':'webhook','webhook':'https://open.feishu.cn/open-apis/bot/v2/hook/'+'a'*32}})
        delivery=self.ops.queue_message(self.admin,str(self.manager['id']),str(target['id']),str(report['id']))
        with patch('backend.app.operations.send') as sender:
            self.ops.deliver(str(delivery['id']));sender.assert_not_called()
        with patch('backend.app.collection_export.export_workbook',side_effect=OSError('disk unavailable')):
            self.ops.sync_workbooks()
        detail=self.ops.detail(self.admin,str(self.manager['id']))
        self.assertEqual(detail['reports'][0]['content']['workbook_state'],'failed')
        self.assertEqual(detail['deliveries'][0]['attempts'],0)
        self.ops.sync_workbooks()
        detail=self.ops.detail(self.admin,str(self.manager['id']))
        self.assertEqual(detail['reports'][0]['content']['workbook_state'],'saved')
        path=dataset_directory(self.tmp.name,self.ws,str(self.ca['id']))/'meituan_data.xlsx'
        book=load_workbook(path);self.assertEqual(book[TABLE_SHEET].max_row,2);book.close()
        with patch('backend.app.operations.send',return_value=('sent',None)) as sender:
            self.ops.deliver(str(delivery['id']));self.ops.deliver(str(delivery['id']))
            self.assertEqual(sender.call_count,1)
            self.assertEqual(sender.call_args.args[1],report['content']['broadcast_text'])

    def test_manual_requests_do_not_deduplicate_by_slot_but_retry_keys_do(self):
        from uuid import uuid4
        with patch.object(self.ops,'try_advance') as dispatch:
            key=str(uuid4())
            first=self.ops.cycle(self.admin,str(self.analyst['id']),request_id=key)
            retry=self.ops.cycle(self.admin,str(self.analyst['id']),request_id=key)
            another=self.ops.cycle(self.admin,str(self.analyst['id']))
            self.assertEqual(first['id'],retry['id']);self.assertNotEqual(first['id'],another['id'])
            self.assertEqual(first['trigger_source'],'manual');self.assertEqual(dispatch.call_count,3)
        automatic=self.automatic_cycle();self.assertNotEqual(first['id'],automatic['id'])
        self.assertEqual(automatic['trigger_source'],'automatic')

    def test_delivery_waits_for_proposal_and_persists_non_execution_before_sending(self):
        from uuid import uuid4
        from backend.app.db import one,execute
        from backend.app.promotion_execution import PromotionExecution
        from backend.app.domain import DomainError
        # Build the report first so its synthetic proposal is the sole bidder.
        cycle=self.automatic_cycle()
        self.ops.advance(str(cycle['id']),cycle['slot']+timedelta(minutes=11))
        report=self.ops.detail(self.admin,str(self.manager['id']))['reports'][0]
        bidder=self.service.create_agent(self.admin,str(self.ca['id']),'bidder')
        self.service.configure_agent(self.admin,str(bidder['id']),1,{'enabled':True,'mode':'auto'},bidder['relation_version'])
        pid=uuid4()
        with self.engine.begin() as c:
            agent,_,_=self.ops.agent(c,self.admin,str(bidder['id']))
            execute(c,"UPDATE agent_reports SET content=jsonb_set(content,'{workbook_state}','\"saved\"'::jsonb) WHERE id=:id",id=report['id'])
            execute(c,'''INSERT INTO promotion_proposals(id,workspace_id,channel_store_id,agent_id,report_id,config_version,decision)
                VALUES(:id,:ws,:store,:agent,:report,:version,'{"operation":"decrease","before":1.7,"target":1.6}'::jsonb)''',
                id=pid,ws=self.ws,store=self.ca['id'],agent=bidder['id'],report=report['id'],version=agent['current_version'])
        target=self.ops.target(self.admin,str(self.manager['id']),{'name':'test','enabled':True,'secret':{'mode':'webhook',
            'webhook':'https://open.feishu.cn/open-apis/bot/v2/hook/'+'a'*32}})
        delivery=self.ops.queue_message(self.admin,str(self.manager['id']),str(target['id']),str(report['id']))
        with patch('backend.app.operations.send',return_value=('sent',None)) as sender:
            self.ops.deliver(str(delivery['id']));sender.assert_not_called()
            with self.engine.begin() as c:
                waiting=one(c,'SELECT status,error_code,attempts FROM agent_deliveries WHERE id=:id',id=delivery['id'])
                self.assertEqual((waiting['status'],waiting['error_code'],waiting['attempts']),('pending','WAITING_BID_RESULT',0))
                execute(c,"UPDATE promotion_proposals SET created_at=now()-interval '3 minutes' WHERE id=:id",id=pid)
            self.ops.deliver(str(delivery['id']));self.ops.deliver(str(delivery['id']))
            sender.assert_called_once();self.assertIn('本次未调价：调价任务未能在时限内派发',sender.call_args.args[1])
            self.assertNotIn('调价执行中',sender.call_args.args[1])
        with self.engine.connect() as c:
            self.assertEqual(one(c,'SELECT status FROM promotion_proposals WHERE id=:id',id=pid)['status'],'skipped')
        with self.assertRaises(DomainError) as error:
            PromotionExecution(self.ops).request(self.admin,str(bidder['id']),'proposal',str(uuid4()),agent['current_version'],str(pid),True)
        self.assertEqual(error.exception.code,'PROMOTION_FINALIZED')

    def test_manual_summary_is_generated_on_click_and_repeat_click_creates_new_report(self):
        first=self.ops.cycle(self.admin,str(self.analyst['id']),'business_daily')
        second=self.ops.cycle(self.admin,str(self.analyst['id']),'business_daily')
        self.assertEqual(first['state'],'complete');self.assertEqual(second['state'],'complete')
        self.assertNotEqual(first['id'],second['id'])
        self.assertEqual(len(self.ops.detail(self.admin,str(self.analyst['id']))['reports']),2)

    def test_latest_broadcast_manual_priority_per_click_delivery_and_request_retry(self):
        import json
        from uuid import uuid4
        from backend.app.db import one
        from backend.app.domain import DomainError
        with self.assertRaises(DomainError):self.ops.broadcast_latest(self.admin,str(self.manager['id']),str(uuid4()))
        target=self.ops.target(self.admin,str(self.manager['id']),{'name':'test','enabled':True,'secret':{'mode':'webhook','webhook':'https://open.feishu.cn/open-apis/bot/v2/hook/'+'a'*32}})
        with self.assertRaises(DomainError):self.ops.broadcast_latest(self.admin,str(self.manager['id']),str(uuid4()))
        def insert(source,age):
            at=datetime.now(timezone.utc)-timedelta(hours=age)
            content={'trigger_source':source,'window_end':at.isoformat(),'datasets':{'traffic':{'status':'ready','collected_at':at.isoformat()}}}
            with self.engine.begin() as c:
                cycle=one(c,"""INSERT INTO agent_cycles(id,workspace_id,channel_store_id,agent_id,kind,slot,config_version,requested_by,trigger_source,state)
                    VALUES(:id,:ws,:store,:agent,'traffic_halfhour',:at,1,:actor,:source,'complete') RETURNING *""",
                    id=uuid4(),ws=self.ws,store=self.ca['id'],agent=self.analyst['id'],at=at,actor=self.admin['id'],source=source)
                return one(c,"""INSERT INTO agent_reports(id,workspace_id,channel_store_id,agent_id,cycle_id,kind,slot,content)
                    VALUES(:id,:ws,:store,:agent,:cycle,'traffic_halfhour',:at,CAST(:content AS jsonb)) RETURNING *""",
                    id=uuid4(),ws=self.ws,store=self.ca['id'],agent=self.analyst['id'],cycle=cycle['id'],at=at,content=json.dumps(content))
        auto=insert('automatic',0)
        self.assertEqual(self.ops.broadcast_latest(self.admin,str(self.manager['id']),str(uuid4()))['report_id'],str(auto['id']))
        manual=insert('manual',1);key=str(uuid4())
        first=self.ops.broadcast_latest(self.admin,str(self.manager['id']),key)
        retry=self.ops.broadcast_latest(self.admin,str(self.manager['id']),key)
        second=self.ops.broadcast_latest(self.admin,str(self.manager['id']),str(uuid4()))
        self.assertEqual(first['report_id'],str(manual['id']));self.assertEqual(first['source'],'manual')
        self.assertEqual(first['deliveries'][0]['id'],retry['deliveries'][0]['id'])
        self.assertNotEqual(first['deliveries'][0]['id'],second['deliveries'][0]['id'])
        self.assertEqual(first['deliveries'][0]['status'],'pending')
