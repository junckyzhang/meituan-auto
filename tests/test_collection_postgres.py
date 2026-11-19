"""Requires explicitly configured, disposable PostgreSQL migrated to head."""
import io
import os
import tempfile
import unittest
from uuid import uuid4

import test_b1_postgres as foundation
from test_collection import snapshot


@unittest.skipUnless(os.environ.get("B1_TEST_DATABASE_URL"),"PostgreSQL integration database not configured")
class CollectionPostgresTests(unittest.TestCase):
    cleanup=foundation.PostgreSQLFoundationTests.cleanup

    def setUp(self):
        foundation.PostgreSQLFoundationTests.setUp(self)
        from backend.app.browser_service import BrowserService
        from backend.app.db import execute
        self.browser=BrowserService(self.service)
        self.host_id=str(uuid4())
        self.browser.host(self.admin,self.host_id,"Collection test")
        login=self.browser.enqueue(self.admin,str(self.ca["id"]),"login",{"host_id":self.host_id,"profile_name":"Store A"})
        claim=self.browser.claim(self.admin,self.host_id)
        self.browser.complete(self.admin,self.host_id,str(login["id"]),{"lease_token":str(claim["lease_token"])})
        with self.engine.begin() as c:
            execute(c,"UPDATE browser_sessions SET status='ready',last_verified_at=now() WHERE cookie_id=:id",id=login["cookie_id"])
        self.agent=self.service.create_agent(self.admin,str(self.ca["id"]),"analyst")

    def start(self,command_id=None):
        return self.browser.agent_command(self.admin,str(self.agent["id"]),"traffic",command_id or str(uuid4()))

    def finish(self,command,observed="test-a"):
        claimed=self.browser.claim(self.admin,self.host_id,supports_collection=True)
        payload={"lease_token":str(claimed["lease_token"]),"observed_store_id":observed,
                 "collection":snapshot(observed_store_id=observed)}
        return self.browser.complete(self.admin,self.host_id,str(command["id"]),payload),payload

    def test_command_and_completion_retries_do_not_duplicate_snapshots(self):
        from backend.app.db import one
        key=str(uuid4())
        command=self.start(key)
        self.assertEqual(self.start(key)["id"],command["id"])
        result,payload=self.finish(command)
        self.assertEqual(result["collection"]["quality"],"complete")
        self.assertEqual(self.browser.complete(self.admin,self.host_id,str(command["id"]),payload),result)
        with self.engine.connect() as c:
            row=one(c,"SELECT * FROM collection_snapshots WHERE command_id=:id",id=command["id"])
            self.assertEqual(row["channel_store_id"],self.ca["id"])
            self.assertEqual(row["cookie_id"],command["cookie_id"])
            self.assertEqual(one(c,"SELECT count(*) AS n FROM collection_snapshots WHERE command_id=:id",id=command["id"])["n"],1)

    def test_wrong_store_has_no_snapshot(self):
        from backend.app.db import one
        command=self.start()
        result,_=self.finish(command,"test-b")
        self.assertEqual(result["status"],"failed")
        with self.engine.connect() as c:
            self.assertIsNone(one(c,"SELECT command_id FROM collection_snapshots WHERE command_id=:id",id=command["id"]))

    def test_expired_collection_cannot_commit_and_legacy_worker_cannot_claim(self):
        from backend.app.db import execute,one
        from backend.app.domain import DomainError
        command=self.start()
        self.assertIsNone(self.browser.claim(self.admin,self.host_id))
        self.assertEqual(self.browser.get(self.admin,str(command["id"]))["error_code"],"BROWSER_WORKER_UPDATE_REQUIRED")
        command=self.start()
        claimed=self.browser.claim(self.admin,self.host_id,supports_collection=True)
        with self.engine.begin() as c:
            execute(c,"UPDATE browser_commands SET lease_until=now()-interval '1 second' WHERE id=:id",id=command["id"])
        with self.assertRaises(DomainError):
            self.browser.complete(self.admin,self.host_id,str(command["id"]),{"lease_token":str(claimed["lease_token"]),
                "observed_store_id":"test-a","collection":snapshot(observed_store_id="test-a")})
        with self.engine.connect() as c:
            self.assertIsNone(one(c,"SELECT command_id FROM collection_snapshots WHERE command_id=:id",id=command["id"]))

    def test_unsupported_agent_viewer_and_other_store_scope_are_rejected(self):
        from backend.app.domain import DomainError
        unsupported=self.service.create_agent(self.admin,str(self.ca["id"]),"customer_service")
        with self.assertRaises(DomainError):
            self.browser.agent_command(self.admin,str(unsupported["id"]),"traffic",str(uuid4()))
        for role,store in (("viewer",self.a),("operator",self.b)):
            member=self.service.create_member(self.admin,{"name":role,"role":role,"physical_store_ids":[str(store["id"])]})
            with self.assertRaises(DomainError):
                self.browser.agent_command(self.service.actor(member["token"]),str(self.agent["id"]),"traffic",str(uuid4()))

    def test_export_is_per_store_preserves_schema_and_existing_product_rows(self):
        from openpyxl import load_workbook
        from backend.app.collection_export import export_workbook
        from backend.app.datasets import dataset_directory
        from backend.app.domain import DomainError
        from pathlib import Path
        command=self.start();self.finish(command)
        with tempfile.TemporaryDirectory() as root:
            content=export_workbook(self.service,self.admin,str(self.ca["id"]),Path(root))
            book=load_workbook(io.BytesIO(content))
            self.assertEqual([book[name].max_column for name in ("流量数据","推广数据","商品数据")],[15,19,6])
            self.assertEqual(book["流量数据"].max_row,2)
            self.assertIsNone(book["流量数据"].cell(2,9).value)
            book["商品数据"].append(["old","date","sku-1","product",1,2])
            file=dataset_directory(Path(root),self.ws,self.ca["id"])/"meituan_data.xlsx"
            book.save(file);book.close()
            content=export_workbook(self.service,self.admin,str(self.ca["id"]),Path(root))
            book=load_workbook(io.BytesIO(content))
            self.assertEqual(book["流量数据"].max_row,2)
            self.assertEqual(book["商品数据"].cell(2,3).value,"sku-1")
            book.close()
            with self.assertRaises(DomainError):
                export_workbook(self.service,self.admin,str(self.cb["id"]),Path(root))

    def test_host_poll_dispatches_promotion_after_traffic_without_scheduler(self):
        from backend.app.operations import Operations
        from backend.app.db import one
        with tempfile.TemporaryDirectory() as root:
            ops=Operations(self.service,root)
            cycle=ops.cycle(self.admin,str(self.agent['id']))
            with self.engine.connect() as c:
                traffic=one(c,'SELECT * FROM browser_commands WHERE id=:id',id=cycle['commands']['traffic'])
            self.finish(traffic)
            ops.resume_host(self.admin,self.host_id,str(traffic['id']))
            with self.engine.connect() as c:
                updated=one(c,'SELECT * FROM agent_cycles WHERE id=:id',id=cycle['id'])
                promo=one(c,'SELECT * FROM browser_commands WHERE id=:id',id=updated['commands']['promo'])
            self.assertEqual(promo['kind'],'agent.collect_promo');self.assertEqual(promo['status'],'queued')
            ops.resume_host(self.admin,self.host_id)
            with self.engine.connect() as c:
                self.assertEqual(one(c,'SELECT commands FROM agent_cycles WHERE id=:id',id=cycle['id'])['commands'],updated['commands'])
