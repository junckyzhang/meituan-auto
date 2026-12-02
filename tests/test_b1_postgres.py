"""Real PostgreSQL tests. Requires a migrated disposable database.

B1_TEST_DATABASE_URL must be set explicitly; these tests create and remove their
own workspaces. They never open merchant browsers or call external platforms.
"""
import json
import os
import unittest
from uuid import uuid4


@unittest.skipUnless(os.environ.get("B1_TEST_DATABASE_URL"), "PostgreSQL integration database not configured")
class PostgreSQLFoundationTests(unittest.TestCase):
    def setUp(self):
        from sqlalchemy import create_engine
        from backend.app.db import execute
        from backend.app.service import Service
        self.engine = create_engine(os.environ["B1_TEST_DATABASE_URL"])
        self.service = Service(self.engine)
        self.ws = uuid4()
        self.admin = {"id": uuid4(), "workspace_id": self.ws, "role": "admin", "name": "test-admin"}
        with self.engine.begin() as c:
            execute(c, "INSERT INTO workspaces(id,name) VALUES(:id,'integration-test')", id=self.ws)
            execute(c, "INSERT INTO members(id,workspace_id,name,role,token_hash) VALUES(:id,:ws,'test-admin','admin',:hash)",
                    id=self.admin["id"], ws=self.ws, hash=str(uuid4()))
        self.addCleanup(self.cleanup)
        self.a = self.service.create_physical(self.admin, {"name": "Store A"})
        self.b = self.service.create_physical(self.admin, {"name": "Store B"})
        self.ca = self.service.create_channel(self.admin, str(self.a["id"]), {"name": "Channel A", "platform": "meituan", "external_store_id": "test-a"})
        self.cb = self.service.create_channel(self.admin, str(self.b["id"]), {"name": "Channel B", "platform": "meituan", "external_store_id": "test-b"})

    def cleanup(self):
        from backend.app.db import execute
        with self.engine.begin() as c:
            execute(c, "DELETE FROM task_outbox WHERE run_id IN (SELECT id FROM job_runs WHERE workspace_id=:ws)", ws=self.ws)
            for table in ("merchant_orders", "agent_deliveries", "notification_targets", "promotion_proposals", "agent_reports", "agent_cycles", "collection_snapshots", "browser_commands", "relationship_events", "canvas_layouts", "job_steps", "job_runs", "local_schedules", "agent_config_versions", "agent_instances",
                          "active_session_bindings", "browser_sessions", "chrome_profiles", "chrome_hosts", "store_dataset_bindings", "channel_stores",
                          "operator_stores", "operators", "member_store_scopes", "audit_events", "physical_stores", "members"):
                execute(c, "DELETE FROM " + table + " WHERE workspace_id=:ws", ws=self.ws)
            execute(c, "DELETE FROM workspaces WHERE id=:ws", ws=self.ws)
        self.engine.dispose()

    def test_canvas_is_personal_scoped_and_optimistically_versioned(self):
        from backend.app.domain import DomainError
        member = self.service.create_member(self.admin, {"name": "viewer", "role": "viewer", "physical_store_ids": [str(self.a["id"])]})
        viewer = self.service.actor(member["token"])
        saved = self.service.canvas_layout(viewer)
        self.assertEqual(saved["layout"]["collapsed"], ["physical:" + str(self.a["id"])])
        saved["layout"]["positions"]["channel:" + str(self.ca["id"])] = {"x": -200, "y": 400}
        updated = self.service.canvas_layout(viewer, saved)
        self.assertEqual(updated["version"], 1)
        self.assertEqual(self.service.canvas_layout(self.admin)["version"], 0)
        with self.assertRaises(DomainError) as caught:
            self.service.canvas_layout(viewer, saved)
        self.assertEqual(caught.exception.status, 409)
        updated["layout"]["positions"]["channel:" + str(self.cb["id"])] = {"x": 0, "y": 0}
        with self.assertRaises(DomainError):
            self.service.canvas_layout(viewer, updated)

    def test_canvas_scope_revocation_filters_old_positions(self):
        member = self.service.create_member(self.admin, {"name": "operator", "role": "operator", "physical_store_ids": [str(self.a["id"])]})
        actor = self.service.actor(member["token"])
        saved = self.service.canvas_layout(actor)
        saved["layout"]["positions"]["channel:" + str(self.ca["id"])] = {"x": 10, "y": 20}
        self.service.canvas_layout(actor, saved)
        self.service.set_member_scopes(self.admin, str(actor["id"]), [])
        filtered = self.service.canvas_layout(actor)
        self.assertEqual(filtered["layout"]["positions"], {})
        self.assertEqual(filtered["layout"]["collapsed"], [])

    def test_scope_blocks_reads_mutations_and_queued_jobs(self):
        from backend.app.domain import DomainError
        member = self.service.create_member(self.admin, {"name": "operator", "role": "operator", "physical_store_ids": [str(self.a["id"])]})
        actor = self.service.actor(member["token"])
        result = self.service.overview(actor)
        self.assertEqual([x["id"] for x in result["channel_stores"]], [self.ca["id"]])
        for operation in (
            lambda: self.service.create_session(actor, str(self.cb["id"])),
            lambda: self.service.list_runs(actor, str(self.cb["id"])),
            lambda: self.service.enqueue(actor, str(self.cb["id"]), {"command_id": str(uuid4()), "kind": "dataset.inspect"}),
        ):
            with self.assertRaises(DomainError):
                operation()
        viewer = self.service.create_member(self.admin, {"name": "viewer", "role": "viewer", "physical_store_ids": [str(self.a["id"])]})
        with self.assertRaises(DomainError):
            self.service.create_session(self.service.actor(viewer["token"]), str(self.ca["id"]))

    def test_database_rejects_wrong_store_cookie_binding(self):
        from sqlalchemy.exc import IntegrityError
        from backend.app.db import execute
        session = self.service.create_session(self.admin, str(self.ca["id"]))
        with self.assertRaises(IntegrityError):
            with self.engine.begin() as c:
                # Remove active binding only in this transaction so uniqueness does
                # not mask the composite foreign-key protection being tested.
                execute(c, "DELETE FROM active_session_bindings WHERE cookie_id=:id", id=session["cookie_id"])
                execute(c, "INSERT INTO active_session_bindings(workspace_id,channel_store_id,cookie_id) VALUES(:ws,:store,:cookie)",
                        ws=self.ws, store=self.cb["id"], cookie=session["cookie_id"])

    def test_task_and_outbox_are_atomic_and_commands_idempotent(self):
        from backend.app.db import one
        from backend.app.domain import DomainError
        command = {"command_id": str(uuid4()), "kind": "dataset.inspect", "payload": {}}
        first = self.service.enqueue(self.admin, str(self.ca["id"]), command)
        duplicate = self.service.enqueue(self.admin, str(self.ca["id"]), command)
        self.assertEqual(first["id"], duplicate["id"])
        with self.engine.connect() as c:
            self.assertEqual(one(c, "SELECT count(*) AS n FROM task_outbox WHERE run_id=:id", id=first["id"])["n"], 1)
        with self.assertRaises(DomainError):
            self.service.enqueue(self.admin, str(self.cb["id"]), command)

    def test_agent_versions_and_archival_preserve_history(self):
        from backend.app.domain import DomainError
        from backend.app.db import execute
        agent = self.service.create_agent(self.admin, str(self.ca["id"]), "analyst")
        self.service.configure_agent(self.admin, str(agent["id"]), 1, {"note": "first update"}, 1)
        with self.assertRaises(DomainError):
            self.service.configure_agent(self.admin, str(agent["id"]), 1, {"note": "stale update"}, 1)
        self.service.schedule(self.admin, str(self.ca["id"]), {"enabled": True, "interval_minutes": 60})
        # Historical archived data is still guarded, even though new archival is disabled.
        with self.engine.begin() as c:
            execute(c, "UPDATE physical_stores SET archived=true WHERE id=:id", id=self.a["id"])
            execute(c, "UPDATE local_schedules SET enabled=false WHERE channel_store_id=:id", id=self.ca["id"])
        self.assertFalse(self.service.schedule(self.admin, str(self.ca["id"]))["enabled"])
        with self.assertRaises(DomainError):
            self.service.enqueue(self.admin, str(self.ca["id"]), {"command_id": str(uuid4()), "kind": "dataset.inspect"})
        self.assertEqual(len(self.service.overview(self.admin)["agents"]), 1)

    def test_archive_is_disabled_without_mutating_store_or_schedule(self):
        from backend.app.domain import DomainError
        self.service.schedule(self.admin, str(self.ca["id"]), {"enabled": True, "interval_minutes": 60})
        for kind, object_id in (("physical", self.a["id"]), ("channel", self.ca["id"])):
            with self.assertRaises(DomainError) as caught:
                self.service.archive(self.admin, kind, str(object_id))
            self.assertEqual(caught.exception.code, "ARCHIVING_DISABLED")
        overview = self.service.overview(self.admin)
        self.assertFalse(any(s["archived"] for s in overview["physical_stores"] + overview["channel_stores"]))
        self.assertTrue(self.service.schedule(self.admin, str(self.ca["id"]))["enabled"])

    def test_targeted_recovery_preserves_bindings_and_does_not_resume_tasks(self):
        from backend.app.db import execute, one
        from backend.app.store_recovery import restore_channel
        cookie = self.service.create_session(self.admin, str(self.ca["id"]))["cookie_id"]
        agent = self.service.create_agent(self.admin, str(self.ca["id"]), "analyst")
        layout = self.service.canvas_layout(self.admin)
        self.service.canvas_layout(self.admin, layout)
        self.service.schedule(self.admin, str(self.ca["id"]), {"enabled": False, "interval_minutes": 60})
        with self.engine.begin() as c:
            execute(c, "UPDATE channel_stores SET archived=true WHERE workspace_id=:ws", ws=self.ws)
            result = restore_channel(c, "Store A", "meituan")
            self.assertEqual(result["status"], "restored")
            self.assertFalse(one(c, "SELECT archived FROM channel_stores WHERE id=:id", id=self.ca["id"])["archived"])
            self.assertTrue(one(c, "SELECT archived FROM channel_stores WHERE id=:id", id=self.cb["id"])["archived"])
            self.assertEqual(one(c, "SELECT cookie_id FROM active_session_bindings WHERE channel_store_id=:id", id=self.ca["id"])["cookie_id"], cookie)
            self.assertEqual(one(c, "SELECT channel_store_id FROM agent_instances WHERE id=:id", id=agent["id"])["channel_store_id"], self.ca["id"])
            self.assertEqual(restore_channel(c, "Store A", "meituan")["status"], "already_active")
        self.assertFalse(self.service.schedule(self.admin, str(self.ca["id"]))["enabled"])
        self.assertNotIn("physical:" + str(self.a["id"]), self.service.canvas_layout(self.admin)["layout"]["collapsed"])

    def test_duplicate_delivery_and_expired_lease_cannot_commit_old_result(self):
        from backend.app.db import execute
        os.environ["DATABASE_URL"] = os.environ["B1_TEST_DATABASE_URL"]
        os.environ.setdefault("BOOTSTRAP_TOKEN", "integration-test-only-" + "0" * 32)
        from backend.app import runtime
        runtime.engine = self.engine
        run = self.service.enqueue(self.admin, str(self.ca["id"]), {"command_id": str(uuid4()), "kind": "dataset.inspect"})
        claimed = runtime.claim(str(run["id"]))
        self.assertIsNotNone(claimed)
        self.assertIsNone(runtime.claim(str(run["id"])))
        with self.engine.begin() as c:
            execute(c, "UPDATE job_runs SET lease_until=now()-interval '1 second' WHERE id=:id", id=run["id"])
        self.assertFalse(runtime.finish(claimed, result={"status": "compatible"}))
        runtime.scheduler_tick(publish=False)
        reclaimed = runtime.claim(str(run["id"]))
        self.assertNotEqual(reclaimed["lease_token"], claimed["lease_token"])
        self.assertFalse(runtime.finish(claimed, result={"status": "compatible"}))
        self.assertTrue(runtime.finish(reclaimed, result={"status": "no_data"}))

    def test_restore_by_id_ignores_display_name_and_restores_archived_parent(self):
        from backend.app.db import execute, one
        cookie = self.service.create_session(self.admin, str(self.ca["id"]))["cookie_id"]
        with self.engine.begin() as c:
            execute(c, "UPDATE physical_stores SET archived=true,name='任意名称' WHERE id=:id", id=self.a["id"])
            execute(c, "UPDATE channel_stores SET archived=true WHERE id=:id", id=self.ca["id"])
        result = self.service.restore_channel(self.admin, str(self.ca["id"]))
        self.assertEqual(result["status"], "restored")
        with self.engine.connect() as c:
            self.assertFalse(one(c, "SELECT archived FROM physical_stores WHERE id=:id", id=self.a["id"])["archived"])
            self.assertFalse(one(c, "SELECT archived FROM channel_stores WHERE id=:id", id=self.ca["id"])["archived"])
            self.assertEqual(one(c, "SELECT cookie_id FROM active_session_bindings WHERE channel_store_id=:id", id=self.ca["id"])["cookie_id"], cookie)

    def test_restore_active_channel_expands_existing_collapsed_layout(self):
        saved = self.service.canvas_layout(self.admin)
        self.service.canvas_layout(self.admin, saved)
        self.assertIn("physical:" + str(self.a["id"]), saved["layout"]["collapsed"])
        result = self.service.restore_channel(self.admin, str(self.ca["id"]))
        self.assertEqual(result["status"], "already_active")
        current = self.service.canvas_layout(self.admin)
        self.assertNotIn("physical:" + str(self.a["id"]), current["layout"]["collapsed"])
        self.assertIn("physical:" + str(self.b["id"]), current["layout"]["collapsed"])

    def test_restore_requires_admin_and_cannot_resolve_foreign_workspace(self):
        from backend.app.domain import DomainError
        for role in ("viewer", "operator"):
            member = self.service.create_member(self.admin, {"name": role, "role": role,
                "physical_store_ids": [str(self.a["id"])]})
            with self.assertRaises(DomainError) as caught:
                self.service.restore_channel(self.service.actor(member["token"]), str(self.ca["id"]))
            self.assertEqual(caught.exception.status, 403)
        with self.assertRaises(DomainError) as caught:
            self.service.restore_channel(self.admin, str(uuid4()))
        self.assertEqual(caught.exception.status, 404)


if __name__ == "__main__":
    unittest.main()
