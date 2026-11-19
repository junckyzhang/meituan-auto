"""Uses the same explicit disposable PostgreSQL database as the B1 suite."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import test_b1_postgres as foundation


# Reuse fixture setup without inheriting and re-running the foundation tests.
import os
import unittest


@unittest.skipUnless(os.environ.get('B1_TEST_DATABASE_URL'), 'PostgreSQL integration database not configured')
class PostgreSQLRelationTests(unittest.TestCase):
    setUp = foundation.PostgreSQLFoundationTests.setUp
    cleanup = foundation.PostgreSQLFoundationTests.cleanup

    def connect(self, parent, child, previous, version=1, actor=None):
        return self.service.connect_relation(actor or self.admin, {
            'parent': parent, 'child': child, 'expected_parent': previous, 'expected_version': version})

    def test_manual_operator_switch_is_exclusive_and_legacy_assignment_cannot_bypass(self):
        from backend.app.domain import DomainError
        from backend.app.db import rows, execute
        from sqlalchemy.exc import IntegrityError
        oa = self.service.create_operator(self.admin, {'name': 'A'})
        ob = self.service.create_operator(self.admin, {'name': 'B'})
        parent, other, child = 'operator:' + str(oa['id']), 'operator:' + str(ob['id']), 'physical:' + str(self.a['id'])
        self.connect(parent, child, None)
        with self.assertRaises(DomainError):
            self.service.assign_operator(self.admin, str(ob['id']), [str(self.a['id'])])
        with self.assertRaises(IntegrityError):
            with self.engine.begin() as c:
                execute(c, 'INSERT INTO operator_stores(workspace_id,operator_id,physical_store_id) VALUES(:ws,:op,:store)',
                        ws=self.ws, op=ob['id'], store=self.a['id'])
        self.connect(other, child, parent, 2)
        with self.engine.connect() as c:
            links = rows(c, 'SELECT operator_id FROM operator_stores WHERE workspace_id=:ws AND physical_store_id=:id', ws=self.ws, id=self.a['id'])
            self.assertEqual([r['operator_id'] for r in links], [ob['id']])
            history = rows(c, 'SELECT old_parent,new_parent FROM relationship_events WHERE workspace_id=:ws ORDER BY id', ws=self.ws)
            self.assertEqual(history[-1], {'old_parent': parent, 'new_parent': other})
        with self.assertRaises(DomainError):
            self.connect(parent, child, parent, 2)

    def test_concurrent_first_bind_has_one_winner(self):
        from backend.app.domain import DomainError
        operators = [self.service.create_operator(self.admin, {'name': name}) for name in ('A', 'B')]
        barrier = Barrier(2)
        def bind(operator):
            barrier.wait(timeout=10)
            try:
                return self.connect('operator:' + str(operator['id']), 'physical:' + str(self.a['id']), None)['changed']
            except DomainError as error:
                return error.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(bind, operators))
        self.assertEqual(results.count(True), 1)
        self.assertEqual(results.count('RELATION_CONFLICT'), 1)

    def test_channel_reparent_preserves_cookie_data_agent_and_rechecks_member_visibility(self):
        from backend.app.db import one
        cookie = self.service.create_session(self.admin, str(self.ca['id']))['cookie_id']
        agent = self.service.create_agent(self.admin, str(self.ca['id']), 'manager')
        member = self.service.create_member(self.admin, {'name': 'A-only', 'role': 'viewer', 'physical_store_ids': [str(self.a['id'])]})
        viewer = self.service.actor(member['token'])
        with self.engine.connect() as c:
            directory = one(c, 'SELECT relative_directory FROM store_dataset_bindings WHERE channel_store_id=:id', id=self.ca['id'])
        self.connect('physical:' + str(self.b['id']), 'channel:' + str(self.ca['id']), 'physical:' + str(self.a['id']))
        with self.engine.connect() as c:
            self.assertEqual(one(c, 'SELECT relative_directory FROM store_dataset_bindings WHERE channel_store_id=:id', id=self.ca['id']), directory)
            self.assertEqual(one(c, 'SELECT cookie_id FROM active_session_bindings WHERE channel_store_id=:id', id=self.ca['id'])['cookie_id'], cookie)
            self.assertEqual(one(c, 'SELECT channel_store_id FROM agent_instances WHERE id=:id', id=agent['id'])['channel_store_id'], self.ca['id'])
        self.assertEqual(self.service.overview(viewer)['channel_stores'], [])

    def test_agent_move_retains_composite_fk_and_rejects_used_or_duplicate_instances(self):
        from backend.app.db import one
        from backend.app.domain import DomainError
        agent = self.service.create_agent(self.admin, str(self.ca['id']), 'analyst')
        old, new, child = 'channel:' + str(self.ca['id']), 'channel:' + str(self.cb['id']), 'agent:' + str(agent['id'])
        self.connect(new, child, old)
        with self.engine.connect() as c:
            self.assertEqual(one(c, 'SELECT channel_store_id FROM agent_config_versions WHERE agent_id=:id', id=agent['id'])['channel_store_id'], self.cb['id'])
        # A form opened before the move must not write the old store's note to
        # the new owner, even though the config version is still 1.
        with self.assertRaises(DomainError):
            self.service.configure_agent(self.admin, str(agent['id']), 1, {'note': 'stale old-store note'}, 1)
        self.service.configure_agent(self.admin, str(agent['id']), 1, {'note': 'private store note'}, 2)
        with self.assertRaises(DomainError) as caught:
            self.connect(old, child, new, 2)
        self.assertEqual(caught.exception.code, 'AGENT_HAS_HISTORY')
        second = self.service.create_agent(self.admin, str(self.ca['id']), 'analyst')
        with self.assertRaises(DomainError) as caught:
            self.connect(new, 'agent:' + str(second['id']), old)
        self.assertEqual(caught.exception.code, 'AGENT_KIND_EXISTS')

    def test_permissions_foreign_nodes_archives_and_noop(self):
        from backend.app.domain import DomainError
        parent, child, previous = 'physical:' + str(self.b['id']), 'channel:' + str(self.ca['id']), 'physical:' + str(self.a['id'])
        for role in ('operator', 'viewer'):
            member = self.service.create_member(self.admin, {'name': role, 'role': role, 'physical_store_ids': [str(self.a['id']), str(self.b['id'])]})
            with self.assertRaises(DomainError) as caught:
                self.connect(parent, child, previous, actor=self.service.actor(member['token']))
            self.assertEqual(caught.exception.status, 403)
        self.assertFalse(self.connect(previous, child, previous)['changed'])
        with self.assertRaises(DomainError):
            self.connect('physical:' + str(uuid4()), child, previous)
        self.service.archive(self.admin, 'physical', str(self.b['id']))
        with self.assertRaises(DomainError):
            self.connect(parent, child, previous)
