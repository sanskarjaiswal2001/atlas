import json
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from atlas_context.graph import Graph, ingest
from atlas_context.review import assess


class ReviewTests(unittest.TestCase):
    def setUp(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / 'test.db'
            ingest(db, 'facts', 'one', {'facts': [['job:a', 'depends_on', 'tool:b']]})
            ingest(db, 'facts', 'two', {'facts': [['agent:c', 'depends_on', 'job:a']]})
            graph = Graph(db)
            self.changed = graph.query('impact', 'tool:b', since=1)
            self.same = graph.query('impact', 'tool:b', since=2)

    def test_status(self):
        self.assertEqual(assess(self.changed)['status'], 'changed')
        self.assertEqual(assess(self.same)['status'], 'unchanged')

    def test_uncertain(self):
        for path, value in [('known', False), ('truncated', True), ('depth_limited', True),
                            ('revision', True), ('evidence', {}), ('evidence.facts:one', None),
            ('evidence.facts:one.revision', 3), ('evidence.facts:one.checked_utc', 'bad'),
            ('freshness.max_age_seconds', False), ('delta.since', 3), ('delta.since', 0),
                            ('delta.complete', False), ('delta.issues', ['missing']),
                            ('delta.added', {}), ('delta.changed', [None]),
                            ('freshness.stale_source_count', 1), ('freshness.unknown_age_source_count', 1),
                            ('freshness.stale_evidence', ['facts:one'])]:
            with self.subTest(path=path, value=value):
                result = deepcopy(self.same)
                obj = result
                for key in path.split('.')[:-1]:
                    obj = obj[key]
                obj[path.split('.')[-1]] = value
                self.assertEqual(assess(result)['status'], 'unknown')

    def test_malformed(self):
        for value in [None, [], 1, 'bad', {}, *({k:v for k,v in self.same.items() if k != key} for key in self.same)]:
            with self.subTest(value=str(value)[:50]):
                self.assertEqual(assess(value)['status'], 'unknown')

    def test_demo(self):
        demo = json.loads(subprocess.check_output([sys.executable, '-m', 'examples.handoff']))
        self.assertEqual(demo['path'], ['job:nightly', 'svc:demo/api', 'svc:demo/db'])
        self.assertEqual(demo['before'], demo['review']['delta']['since'])
        self.assertEqual(assess(demo['review'])['status'], 'changed')
        self.assertEqual(assess(demo['repeat'])['status'], 'unchanged')

    def test_gate(self):
        for data, code in [(json.dumps(self.same).encode(), 0), (json.dumps(self.changed).encode(), 1),
                           (b'{', 2), (b'\xff', 2), (b' ' * 1048577 + json.dumps(self.same).encode(), 2),
                           (b'{"revision":3,' + json.dumps(self.same).encode()[1:], 2),
                           (b'{"x":NaN,' + json.dumps(self.same).encode()[1:], 2)]:
            with self.subTest(data=data[:20]):
                p = subprocess.run([sys.executable, '-m', 'examples.check_review'], input=data, capture_output=True)
                self.assertEqual(p.returncode, code, p.stderr[:300])
                out = json.loads(p.stdout)
                self.assertEqual(out['status'], ['unchanged', 'changed', 'unknown'][code])
                self.assertTrue({'revision', 'delta', 'reasons'} <= out.keys())
