import unittest
from uuid import uuid4

from backend.app.domain import DomainError
from backend.app.relation_policy import relation_request, check_relation_version, require_unused_agent


class RelationPolicyTests(unittest.TestCase):
    def request(self, parent='operator', child='physical'):
        return {'parent': parent + ':' + str(uuid4()), 'child': child + ':' + str(uuid4()),
                'expected_parent': None, 'expected_version': 1}

    def test_only_three_adjacent_directed_relations(self):
        valid = {('operator', 'physical'), ('physical', 'channel'), ('channel', 'agent')}
        for parent in ('operator', 'physical', 'channel', 'agent'):
            for child in ('operator', 'physical', 'channel', 'agent'):
                with self.subTest(parent=parent, child=child):
                    if (parent, child) in valid:
                        relation_request(self.request(parent, child))
                    else:
                        with self.assertRaises(DomainError):
                            relation_request(self.request(parent, child))

    def test_request_requires_canonical_ids_and_correct_old_parent_kind(self):
        for patch in ({'parent': 'operator:../../file'}, {'child': 'unknown:' + str(uuid4())},
                      {'expected_parent': 'channel:' + str(uuid4())}, {'expected_version': True},
                      {'expected_version': 0}, {'expected_version': '1'}):
            with self.assertRaises(DomainError):
                relation_request(dict(self.request(), **patch))

    def test_stale_owner_or_aba_version_cannot_overwrite(self):
        check_relation_version(None, 1, None, 1)
        check_relation_version('a', 3, 'a', 3)
        for actual, version, expected, snapshot in [('b', 2, 'a', 1), ('a', 3, 'a', 1), ('a', 2, None, 1)]:
            with self.assertRaises(DomainError) as caught:
                check_relation_version(actual, version, expected, snapshot)
            self.assertEqual(caught.exception.status, 409)

    def test_used_agent_config_is_not_transplanted(self):
        agent = {'lifecycle': 'disabled', 'current_version': 1}
        initial = [{'version': 1, 'config': {'note': ''}}]
        require_unused_agent(agent, initial)
        for a, configs in [(dict(agent, lifecycle='paused'), initial), (dict(agent, current_version=2), initial),
                           (agent, [{'version': 1, 'config': {'note': 'private store note'}}]),
                           (agent, []), (agent, initial * 2)]:
            with self.assertRaises(DomainError):
                require_unused_agent(a, configs)
