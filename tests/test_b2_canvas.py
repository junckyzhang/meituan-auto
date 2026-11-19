import copy
import unittest
from uuid import uuid4

from backend.app.canvas import filter_layout, validate_layout, visible_nodes
from backend.app.domain import DomainError


class CanvasLayoutTests(unittest.TestCase):
    def setUp(self):
        self.allowed = {'physical:a': 'physical', 'channel:b': 'channel', 'agent:c': 'agent'}
        self.layout = {'positions': {'channel:b': {'x': -350, 'y': 400}},
                       'collapsed': ['physical:a'], 'viewport': {'x': 50, 'y': 50, 'zoom': .8}}

    def test_layout_changes_only_presentation(self):
        self.assertEqual(validate_layout(self.layout, self.allowed), self.layout)
        for field in ('edges', 'cookie_id', 'channel_store_id'):
            with self.assertRaises(DomainError):
                validate_layout(dict(self.layout, **{field: 'replacement'}), self.allowed)

    def test_invalid_coordinates_are_rejected_without_overflow(self):
        for value in (True, None, '10', float('nan'), float('inf'), -1000001, 10**1000):
            with self.subTest(value=str(value)[:30]):
                layout = copy.deepcopy(self.layout)
                layout['positions']['channel:b']['x'] = value
                with self.assertRaises(DomainError):
                    validate_layout(layout, self.allowed)

    def test_foreign_nodes_and_collapsed_channels_rejected(self):
        for field, value in (('positions', {'physical:foreign': {'x': 0, 'y': 0}}),
                             ('collapsed', ['channel:b']), ('collapsed', ['physical:foreign'])):
            with self.assertRaises(DomainError) as caught:
                validate_layout(dict(self.layout, **{field: value}), self.allowed)
            self.assertEqual(caught.exception.status, 409)

    def test_shape_and_zoom_limits(self):
        invalid = [dict(self.layout, collapsed=['physical:a', 'physical:a']),
                   dict(self.layout, collapsed=[{}]), dict(self.layout, positions=[])]
        for zoom in (0, .119, 2.01, True, float('nan')):
            invalid.append(dict(self.layout, viewport={'x': 0, 'y': 0, 'zoom': zoom}))
        invalid.append(dict(self.layout, positions={'channel:b': {'x': 1}}))
        for layout in invalid:
            with self.assertRaises(DomainError):
                validate_layout(layout, self.allowed)

    def test_revoked_scope_removes_stored_references_without_mutation(self):
        original = copy.deepcopy(self.layout)
        result = filter_layout(self.layout, {'agent:c': 'agent'})
        self.assertEqual(result['positions'], {})
        self.assertEqual(result['collapsed'], [])
        self.assertEqual(self.layout, original)
        validate_layout(result, {'agent:c': 'agent'})

    def test_uuid_nodes_and_large_store_layout(self):
        data = {key: [{'id': uuid4()} for _ in range(count)] for key, count in
                [('physical_stores', 50), ('channel_stores', 150), ('agents', 1050), ('operators', 10)]}
        allowed = visible_nodes(data)
        self.assertEqual(len(allowed), 1260)
        layout = {'positions': {key: {'x': index * 20, 'y': -index * 20}
                                for index, key in enumerate(allowed)},
                  'collapsed': [key for key in allowed if key.startswith('physical:')],
                  'viewport': {'x': 0, 'y': 0, 'zoom': .12}}
        validate_layout(layout, allowed)


if __name__ == '__main__':
    unittest.main()
