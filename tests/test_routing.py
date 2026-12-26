import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from evals.fixtures import ABSTAIN, build_suite
from evals.routing import explicit_depth, parse_route, resolve_target, result_matches, route


class RoutingTests(unittest.TestCase):
    ids = {'svc:west/cache', 'svc:east/cache', 'agent:cache', 'svc:west/db', 'svc:west/DB', 'job:daily'}

    def test_literal_target_and_qualifiers(self):
        for question, expected in (
            ('Who needs cache?', None),
            ('Who needs the service cache?', None),
            ('Who needs West cache?', 'svc:west/cache'),
            ('Who needs west/cache?', 'svc:west/cache'),
            ('Who needs `svc:west/cache`?', 'svc:west/cache'),
            ('Who needs agent named Cache?', 'agent:cache'),
            ('What does the daily job need?', 'job:daily'),
            ('What needs daily, specifically job:daily?', 'job:daily'),
            ('What needs daily.', 'job:daily'),
            ('Who needs svc:west/DB?', 'svc:west/DB'),
            ('Who needs west/db?', None),
        ):
            with self.subTest(question=question):
                self.assertEqual(resolve_target(self.ids, question), expected)

    def test_unknown_and_multiple_targets(self):
        for question in (
            'Who uses west/cache or east/cache?', 'What uses west/cache and daily?',
            'Who uses svc:south/cache?', 'Who uses service:daily?', 'What needs nightly/daily?',
            'What needs daily-worker?', 'What needs pre.daily?', 'What needs daily.worker?',
            'Who uses cacheable?', 'Who uses a missing service?',
        ):
            with self.subTest(question=question):
                self.assertIsNone(resolve_target(self.ids, question))
                with patch('evals.routing.http.client.HTTPConnection') as conn:
                    self.assertEqual(route(SimpleNamespace(), self.ids, question), (ABSTAIN, None))
                    conn.assert_not_called()

    def test_parse_only_exact_route_or_explicit_abstention(self):
        target = 'svc:west/cache'
        valid = dict(direction='deps', target_id=target, depth=1)
        self.assertEqual(parse_route(json.dumps(valid), target), ('deps', target, 1))
        self.assertEqual(parse_route(f'```json\n{json.dumps(valid)}\n```', target), ('deps', target, 1))
        self.assertEqual(parse_route(json.dumps(dict.fromkeys(valid)), target), ABSTAIN)
        for update in (
            {'direction': 'search'}, {'target_id': 'svc:east/cache'}, {'target_id': None}, {'depth': True},
            {'depth': 1.0}, {'depth': '1'}, {'depth': 0}, {'depth': 13}, {'depth': None}, {'why': 'guess'},
        ):
            with self.subTest(update=update):
                self.assertIsNone(parse_route(json.dumps(valid | update), target))
        for text in (None, '[]', '{}', 'prefix ' + json.dumps(valid), json.dumps(valid) + '\n```',
                     '{"direction":"deps","target_id":"svc:west/cache","depth":1,"depth":1}'):
            with self.subTest(text=text):
                self.assertIsNone(parse_route(text, target))

    def test_explicit_hop_bounds(self):
        for question, count in (('immediate users', None), ('1 hop', 1), ('two-hop', 2), ('12 hops', 12)):
            self.assertEqual(explicit_depth(question), count)
        for scope in ('0 hops', 'zero hops', '-1 hop', '13 hops', 'thirteen hops', '2.5 hops', '.5 hops',
                      '1 hop or 2 hops'):
            with self.subTest(scope=scope):
                with self.assertRaises(ValueError):
                    explicit_depth(scope)
                with patch('evals.routing.http.client.HTTPConnection') as conn:
                    self.assertEqual(route(SimpleNamespace(), self.ids, f'Who needs daily within {scope}?'),
                                     (ABSTAIN, None))
                    conn.assert_not_called()

    def test_request_only_sends_candidate_to_loopback(self):
        question = 'Who relies on west/cache directly?'
        target = 'svc:west/cache'
        answer = dict(model='test-model', choices=[{'message': {'content': json.dumps(
            dict(direction='impact', target_id=target, depth=1))}}])
        with patch('evals.routing.http.client.HTTPConnection') as open_conn, patch(
                'evals.routing.json.load', return_value=answer):
            conn = open_conn.return_value
            conn.getresponse.return_value.status = 200
            self.assertEqual(route(SimpleNamespace(model='local', port=8080), self.ids, question),
                             (('impact', target, 1), 'test-model'))
            open_conn.assert_called_once_with('127.0.0.1', 8080, timeout=90)
            method, path, data, _ = conn.request.call_args.args
            self.assertEqual((method, path), ('POST', '/v1/chat/completions'))
            messages = json.loads(data)['messages']
            self.assertEqual([message['role'] for message in messages], ['system', 'user'])
            self.assertEqual(json.loads(messages[1]['content']), dict(candidate_id=target, question=question))
            conn.close.assert_called_once()
            self.assertEqual(route(SimpleNamespace(model='local', port=8080), self.ids,
                                   'Who relies on west/cache within 2 hops?'), (None, 'test-model'))

    def test_fixture_answers_against_real_graph_without_inference(self):
        with tempfile.TemporaryDirectory() as folder:
            for suite, count in [('smoke', 8), ('fixed', 40), ('heldout', 18)]:
                graph, cases = build_suite(Path(folder) / f'{suite}.sqlite', suite)
                self.assertEqual(len(cases), count)
                for question, expected, hits, limited in cases:
                    with self.subTest(suite=suite, question=question):
                        self.assertTrue(result_matches(graph, expected, hits, limited))
                        if expected != ABSTAIN:
                            self.assertEqual(resolve_target(graph.nodes, question), expected[1])


if __name__ == '__main__':
    unittest.main()
