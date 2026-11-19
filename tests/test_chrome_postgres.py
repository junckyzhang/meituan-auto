"""Run against an explicitly configured disposable database migrated to head."""
import os
import unittest
from uuid import uuid4

import test_b1_postgres as foundation


@unittest.skipUnless(os.environ.get("B1_TEST_DATABASE_URL"), "PostgreSQL integration database not configured")
class ChromePostgresTests(unittest.TestCase):
    cleanup = foundation.PostgreSQLFoundationTests.cleanup

    def setUp(self):
        foundation.PostgreSQLFoundationTests.setUp(self)
        from backend.app.browser_service import BrowserService
        self.browser = BrowserService(self.service)
        self.host_id = str(uuid4())
        self.browser.host(self.admin, self.host_id, "Test desktop")

    def login(self, channel=None):
        channel = channel or self.ca
        return self.browser.enqueue(self.admin, str(channel["id"]), "login",
                                    {"host_id": self.host_id, "profile_name": "Profile " + str(uuid4())})

    def complete(self, observed=None):
        command = self.browser.claim(self.admin, self.host_id, supports_existing=True)
        self.assertIsNotNone(command)
        result = self.browser.complete(self.admin, self.host_id, str(command["id"]),
                                       {"lease_token": str(command["lease_token"]), "observed_store_id": observed,
                                        "source_directory": command.get("source_directory")})
        return command, result

    def test_login_verify_agent_uses_same_profile_and_cookie(self):
        login = self.login()
        _, result = self.complete()
        self.assertEqual(result["session_status"], "login_required")
        agent = self.service.create_agent(self.admin, str(self.ca["id"]), "analyst")
        from backend.app.domain import DomainError
        with self.assertRaises(DomainError):
            self.browser.agent_command(self.admin, str(agent["id"]))
        self.browser.enqueue(self.admin, str(self.ca["id"]), "verify")
        _, result = self.complete("test-a")
        self.assertEqual(result["session_status"], "ready")
        run = self.browser.agent_command(self.admin, str(agent["id"]))
        self.assertEqual(run["cookie_id"], login["cookie_id"])
        self.assertEqual(run["chrome_profile_id"], login["chrome_profile_id"])
        self.complete("test-a")
        # Agent cannot carry any browser history into another store.
        with self.assertRaises(DomainError):
            self.service.connect_relation(self.admin, {"parent": "channel:" + str(self.cb["id"]),
                "child": "agent:" + str(agent["id"]), "expected_parent": "channel:" + str(self.ca["id"]),
                "expected_version": 1})

    def test_profile_cannot_be_bound_to_other_store_even_via_sql(self):
        from backend.app.domain import DomainError
        from backend.app.db import execute
        from sqlalchemy.exc import IntegrityError
        login = self.login()
        self.complete()
        self.assertFalse(self.browser.options(self.admin, str(self.cb["id"]))["profiles"])
        with self.assertRaises(DomainError):
            self.browser.enqueue(self.admin, str(self.cb["id"]), "login", {"profile_id": str(login["chrome_profile_id"])})
        other = self.service.create_session(self.admin, str(self.cb["id"]))
        with self.assertRaises(IntegrityError):
            with self.engine.begin() as c:
                execute(c, "UPDATE browser_sessions SET chrome_profile_id=:profile WHERE cookie_id=:cookie",
                        profile=login["chrome_profile_id"], cookie=other["cookie_id"])

    def test_wrong_identity_does_not_enable_agents(self):
        from backend.app.domain import DomainError
        self.login()
        self.complete()
        self.browser.enqueue(self.admin, str(self.ca["id"]), "verify")
        _, result = self.complete("test-b")
        self.assertEqual(result["session_status"], "store_mismatch")
        agent = self.service.create_agent(self.admin, str(self.ca["id"]), "manager")
        with self.assertRaises(DomainError):
            self.browser.agent_command(self.admin, str(agent["id"]))

    def test_guided_verification_lease_allows_human_selection(self):
        from datetime import datetime, timezone
        from backend.app.browser_policy import command_timeout
        self.login()
        self.complete()
        self.browser.enqueue(self.admin, str(self.ca['id']), 'verify')
        claimed = self.browser.claim(self.admin, self.host_id)
        remaining = (claimed['lease_until'] - datetime.now(timezone.utc)).total_seconds()
        self.assertGreater(remaining, command_timeout('verify'))
        result = self.browser.complete(self.admin, self.host_id, str(claimed['id']), {
            'lease_token': str(claimed['lease_token']), 'error_code': 'IDENTITY_SETUP_CANCELLED'})
        self.assertEqual(result['status'], 'failed')
        channel = next(c for c in self.service.overview(self.admin)['channel_stores'] if c['id'] == self.ca['id'])
        self.assertEqual(channel['session_status'], 'identity_unverified')

    def test_overview_verification_failure_is_scoped_to_active_cookie(self):
        first = self.login()
        self.complete()
        self.browser.enqueue(self.admin, str(self.ca['id']), 'verify')
        command = self.browser.claim(self.admin, self.host_id, supports_existing=True)
        self.browser.complete(self.admin, self.host_id, str(command['id']), {
            'lease_token': str(command['lease_token']), 'error_code': 'IDENTITY_RULE_MISSING'})

        def channel():
            return next(c for c in self.service.overview(self.admin)['channel_stores'] if c['id'] == self.ca['id'])

        self.assertEqual(channel()['verification_status'], 'failed')
        self.assertEqual(channel()['verification_error'], 'IDENTITY_RULE_MISSING')
        second = self.login()
        self.complete()
        self.assertNotEqual(first['cookie_id'], second['cookie_id'])
        self.assertIsNone(channel()['verification_status'])
        self.assertIsNone(channel()['verification_error'])

    def test_busy_expired_and_old_completion_after_rebind_rejected(self):
        from backend.app.domain import DomainError
        from backend.app.db import execute
        self.login()
        old = self.browser.claim(self.admin, self.host_id)
        with self.assertRaises(DomainError):
            self.login()
        with self.engine.begin() as c:
            execute(c, "UPDATE browser_commands SET lease_until=now()-interval '1 second' WHERE id=:id", id=old["id"])
        new = self.login()
        self.assertNotEqual(new["cookie_id"], old["cookie_id"])
        with self.assertRaises(DomainError):
            self.browser.complete(self.admin, self.host_id, str(old["id"]), {"lease_token": str(old["lease_token"])})

    def test_viewer_wrong_scope_other_host_owner_and_archived_store_rejected(self):
        from backend.app.domain import DomainError
        from backend.app.db import execute
        viewer = self.service.create_member(self.admin, {"name": "v", "role": "viewer", "physical_store_ids": [str(self.a["id"])]})
        actor = self.service.actor(viewer["token"])
        with self.assertRaises(DomainError):
            self.browser.options(actor, str(self.ca["id"]))
        operator = self.service.create_member(self.admin, {"name": "o", "role": "operator", "physical_store_ids": [str(self.b["id"])]})
        with self.assertRaises(DomainError):
            self.browser.options(self.service.actor(operator["token"]), str(self.ca["id"]))
        another = self.service.create_member(self.admin, {"name": "a2", "role": "admin", "physical_store_ids": []})
        with self.assertRaises(DomainError):
            self.browser.claim(self.service.actor(another["token"]), self.host_id)
        self.login()
        with self.engine.begin() as c:
            execute(c, "UPDATE channel_stores SET archived=true WHERE id=:id", id=self.ca["id"])
        self.assertIsNone(self.browser.claim(self.admin, self.host_id))

    def test_existing_profile_inventory_binding_claim_and_reuse(self):
        self.browser.host(self.admin,self.host_id,"Mac",[{"directory":"Profile 2","name":"重庆001"}])
        options=self.browser.options(self.admin,str(self.ca["id"]))
        self.assertEqual(options["existing_profiles"][0]["name"],"重庆001")
        first=self.browser.enqueue(self.admin,str(self.ca["id"]),"login",
                                   {"host_id":self.host_id,"source_directory":"Profile 2"})
        claimed,result=self.complete()
        self.assertEqual(claimed["source_directory"],"Profile 2")
        self.assertEqual(claimed["chrome_profile_name"],"重庆001")
        self.assertEqual(result["session_status"],"login_required")
        second=self.browser.enqueue(self.admin,str(self.ca["id"]),"login",
                                    {"host_id":self.host_id,"source_directory":"Profile 2"})
        self.assertEqual(first["cookie_id"],second["cookie_id"])
        self.assertEqual(first["chrome_profile_id"],second["chrome_profile_id"])
        other=self.browser.options(self.admin,str(self.cb["id"]))['existing_profiles']
        self.assertEqual(len(other),1)
        self.assertEqual(other[0]['name'],'重庆001')
        self.assertEqual(other[0]['unavailable_reason'],'PROFILE_ALREADY_BOUND')
        from backend.app.domain import DomainError
        with self.assertRaises(DomainError) as caught:
            self.browser.enqueue(self.admin,str(self.cb["id"]),"login",
                                 {"host_id":self.host_id,"source_directory":"Profile 2"})
        self.assertEqual(caught.exception.code,"PROFILE_ALREADY_BOUND")

    def test_unknown_source_cannot_replace_existing_binding(self):
        from backend.app.domain import DomainError
        from backend.app.db import one
        login=self.login()
        self.complete()
        for source in ("Profile 2","../../Default"):
            with self.assertRaises(DomainError):
                self.browser.enqueue(self.admin,str(self.ca["id"]),"login",
                                     {"host_id":self.host_id,"source_directory":source})
        with self.engine.connect() as c:
            self.assertEqual(one(c,"SELECT cookie_id FROM active_session_bindings WHERE channel_store_id=:id",
                                 id=self.ca["id"])["cookie_id"],login["cookie_id"])
        self.browser.host(self.admin,self.host_id,"Mac",[{"directory":"Profile 2","name":"重庆001"}])
        other=self.service.create_channel(self.admin,str(self.a["id"]),{"name":"淘宝","platform":"taobao_flash"})
        with self.assertRaises(DomainError) as caught:
            self.browser.enqueue(self.admin,str(other["id"]),"login",{"host_id":self.host_id,"source_directory":"Profile 2"})
        self.assertEqual(caught.exception.code,"EXISTING_CHROME_UNSUPPORTED")

    def test_switched_profile_can_bind_another_store_without_changing_history(self):
        from backend.app.db import one
        self.browser.host(self.admin,self.host_id,'Mac',[{'directory':'Profile 3','name':'002店'},{'directory':'Profile 4','name':'003店'}])
        old=self.browser.enqueue(self.admin,str(self.ca['id']),'login',{'host_id':self.host_id,'source_directory':'Profile 3'})
        self.complete()
        replacement=self.browser.enqueue(self.admin,str(self.ca['id']),'login',{'host_id':self.host_id,'source_directory':'Profile 4'})
        self.complete()
        options=self.browser.options(self.admin,str(self.cb['id']))['existing_profiles']
        self.assertIsNone(next(p for p in options if p['directory']=='Profile 3')['unavailable_reason'])
        rebound=self.browser.enqueue(self.admin,str(self.cb['id']),'login',{'host_id':self.host_id,'source_directory':'Profile 3'})
        self.assertNotEqual(rebound['chrome_profile_id'],old['chrome_profile_id'])
        with self.engine.connect() as c:
            retained=one(c,'SELECT channel_store_id,chrome_profile_id,status FROM browser_commands WHERE id=:id',id=old['id'])
            self.assertEqual(retained['chrome_profile_id'],old['chrome_profile_id'])
            self.assertEqual(retained['channel_store_id'],self.ca['id'])
            self.assertEqual(retained['status'],'succeeded')
            self.assertIsNone(one(c,'SELECT source_directory FROM chrome_profiles WHERE id=:id',id=old['chrome_profile_id'])['source_directory'])
            self.assertEqual(one(c,'SELECT cookie_id FROM active_session_bindings WHERE channel_store_id=:id',id=self.ca['id'])['cookie_id'],replacement['cookie_id'])

    def test_database_prevents_one_source_assigned_to_two_stores(self):
        from backend.app.db import execute
        from sqlalchemy.exc import IntegrityError
        self.browser.host(self.admin,self.host_id,"Mac",[{"directory":"Profile 2","name":"重庆001"}])
        self.browser.enqueue(self.admin,str(self.ca["id"]),"login",{"host_id":self.host_id,"source_directory":"Profile 2"})
        with self.assertRaises(IntegrityError):
            with self.engine.begin() as c:
                execute(c,"""INSERT INTO chrome_profiles(id,workspace_id,host_id,channel_store_id,name,source_directory)
                    VALUES(:id,:ws,:host,:store,'Other','Profile 2')""",id=uuid4(),ws=self.ws,host=self.host_id,store=self.cb["id"])

    def test_old_worker_cannot_claim_existing_profile_and_wrong_ack_cannot_succeed(self):
        self.browser.host(self.admin,self.host_id,"Mac",[{"directory":"Profile 2","name":"重庆001"}])
        command=self.browser.enqueue(self.admin,str(self.ca["id"]),"login",{"host_id":self.host_id,"source_directory":"Profile 2"})
        self.assertIsNone(self.browser.claim(self.admin,self.host_id))
        failed=self.browser.get(self.admin,str(command["id"]))
        self.assertEqual(failed["error_code"],"BROWSER_WORKER_UPDATE_REQUIRED")
        self.browser.enqueue(self.admin,str(self.ca["id"]),"login",{"profile_id":str(command["chrome_profile_id"])})
        claimed=self.browser.claim(self.admin,self.host_id,supports_existing=True)
        result=self.browser.complete(self.admin,self.host_id,str(claimed["id"]),
                                     {"lease_token":str(claimed["lease_token"]),"source_directory":"Profile 1"})
        self.assertEqual(result["error_code"],"SOURCE_PROFILE_ACK_MISMATCH")

    def test_cookie_copy_worker_cannot_claim_desktop_verification(self):
        self.browser.host(self.admin,self.host_id,'Mac',[{'directory':'Profile 2','name':'重庆001'}])
        self.browser.enqueue(self.admin,str(self.ca['id']),'login',{'host_id':self.host_id,'source_directory':'Profile 2'})
        self.complete()
        old=self.browser.enqueue(self.admin,str(self.ca['id']),'verify')
        self.assertIsNone(self.browser.claim(self.admin,self.host_id,supports_existing=True,supports_collection=True))
        self.assertEqual(self.browser.get(self.admin,str(old['id']))['error_code'],'BROWSER_WORKER_UPDATE_REQUIRED')
        old_response=self.browser.enqueue(self.admin,str(self.ca['id']),'verify')
        self.assertIsNone(self.browser.claim(self.admin,self.host_id,supports_existing=True,supports_desktop=True,supports_response_identity=True))
        self.assertEqual(self.browser.get(self.admin,str(old_response['id']))['error_code'],'BROWSER_WORKER_UPDATE_REQUIRED')
        self.browser.enqueue(self.admin,str(self.ca['id']),'verify')
        current=self.browser.claim(self.admin,self.host_id,supports_existing=True,supports_desktop=True,supports_page_header_identity=True)
        self.assertEqual(current['source_directory'],'Profile 2')

    def desktop_store(self):
        self.browser.host(self.admin,self.host_id,'Mac',[{'directory':'Profile 2','name':'重庆001'}])
        self.browser.enqueue(self.admin,str(self.ca['id']),'login',{'host_id':self.host_id,'source_directory':'Profile 2'})
        self.complete()
        return self.service.create_agent(self.admin,str(self.ca['id']),'analyst')

    def desktop_claim(self):
        return self.browser.claim(self.admin,self.host_id,supports_existing=True,supports_desktop=True,
                                  supports_page_header_identity=True,supports_collection=True)

    def test_unverified_desktop_collection_commits_only_with_fresh_matching_evidence(self):
        from test_collection import snapshot, identity_evidence
        from backend.app.db import one
        agent=self.desktop_store()
        command=self.browser.agent_command(self.admin,str(agent['id']),'traffic',str(uuid4()))
        claimed=self.desktop_claim()
        data={'lease_token':str(claimed['lease_token']),'source_directory':'Profile 2',
              'observed_store_id':'test-a','identity_evidence':identity_evidence('test-a'),
              'collection':snapshot(observed_store_id='test-a')}
        result=self.browser.complete(self.admin,self.host_id,str(command['id']),data)
        self.assertEqual(result['session_status'],'ready')
        self.assertEqual(result['identity_evidence']['method'],'page_header')
        self.assertEqual(self.browser.complete(self.admin,self.host_id,str(command['id']),data),result)
        with self.engine.connect() as c:
            self.assertEqual(one(c,'SELECT count(*) AS n FROM collection_snapshots WHERE command_id=:id',id=command['id'])['n'],1)
        channel=next(c for c in self.service.overview(self.admin)['channel_stores'] if c['id']==self.ca['id'])
        self.assertEqual(channel['identity_evidence']['observed_store_id'],'test-a')

    def test_desktop_missing_evidence_and_wrong_store_never_insert_or_change_profile_binding(self):
        from test_collection import snapshot, identity_evidence
        from backend.app.db import one
        agent=self.desktop_store()
        for observed,evidence,expected in [('test-a',None,'INVALID_IDENTITY_EVIDENCE'),
                                            ('test-a',identity_evidence('test-a',method='data_response'),'INVALID_IDENTITY_EVIDENCE'),
                                            ('test-b',identity_evidence('test-b'),'STORE_MISMATCH')]:
            command=self.browser.agent_command(self.admin,str(agent['id']),'traffic',str(uuid4()))
            claimed=self.desktop_claim()
            result=self.browser.complete(self.admin,self.host_id,str(command['id']),{
                'lease_token':str(claimed['lease_token']),'source_directory':'Profile 2',
                'observed_store_id':observed,'identity_evidence':evidence,'collection':snapshot(observed_store_id=observed)})
            self.assertEqual(result['error_code'],expected)
            with self.engine.connect() as c:
                self.assertIsNone(one(c,'SELECT command_id FROM collection_snapshots WHERE command_id=:id',id=command['id']))
                session=self.browser.binding(c,self.admin,str(self.ca['id']))
                self.assertEqual(session['source_directory'],'Profile 2')
                self.assertEqual(session['status'],'store_mismatch' if expected=='STORE_MISMATCH' else 'identity_unverified')

    def test_desktop_verification_probe_saves_evidence_without_business_rows(self):
        from test_collection import identity_evidence
        from backend.app.db import one
        self.desktop_store()
        command=self.browser.enqueue(self.admin,str(self.ca['id']),'verify')
        claimed=self.desktop_claim()
        result=self.browser.complete(self.admin,self.host_id,str(command['id']),{
            'lease_token':str(claimed['lease_token']),'source_directory':'Profile 2','observed_store_id':'test-a',
            'identity_evidence':identity_evidence('test-a',parts=[])})
        self.assertEqual(result['session_status'],'ready')
        with self.engine.connect() as c:
            self.assertIsNone(one(c,'SELECT command_id FROM collection_snapshots WHERE command_id=:id',id=command['id']))

    def test_failed_desktop_identity_comparison_reaches_overview_and_never_changes_store_id(self):
        from backend.app.db import one
        agent=self.desktop_store()
        command=self.browser.agent_command(self.admin,str(agent['id']),'traffic',str(uuid4()))
        claimed=self.desktop_claim()
        diagnostic={'expected_store_id':'test-a','part':'header','candidates':[
            {'source':'page_header','field':'store_id','value':'12345'}]}
        result=self.browser.complete(self.admin,self.host_id,str(command['id']),{
            'lease_token':str(claimed['lease_token']),'error_code':'STORE_MISMATCH','error_stage':'identity',
            'identity_diagnostic':diagnostic})
        self.assertEqual(result['identity_diagnostic'],diagnostic)
        channel=next(c for c in self.service.overview(self.admin)['channel_stores'] if c['id']==self.ca['id'])
        self.assertEqual(channel['identity_diagnostic'],diagnostic)
        self.assertEqual(channel['external_store_id'],'test-a')
        self.assertEqual(channel['source_directory'],'Profile 2')
        with self.engine.connect() as c:
            self.assertIsNone(one(c,'SELECT command_id FROM collection_snapshots WHERE command_id=:id',id=command['id']))


if __name__ == "__main__":
    unittest.main()
