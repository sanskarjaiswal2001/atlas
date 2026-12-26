import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

from atlas_context.graph import Graph, ingest


class Inventory(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/'test.sqlite'
        self.demo = json.loads(Path('examples/compose.json').read_text())
        self.demo['services']['db']['environment'] = {'KEY': 'discard-this-marker'}
        ingest(self.path, 'compose', 'demo', self.demo)
        ingest(self.path, 'facts', 'team', json.loads(Path('examples/agents.json').read_text()))

    def test_projection(self):
        self.assertNotIn(b'discard-this-marker', self.path.read_bytes())
        self.assertFalse(ingest(self.path, 'compose', 'demo', self.demo)['changed'])

    def test_replacement(self):
        self.demo['services']['api'].pop('depends_on')
        ingest(self.path, 'compose', 'demo', self.demo)
        self.assertEqual(len(Graph(self.path).query('impact', 'svc:demo/db')['hits']), 2)
        self.assertEqual(len(Graph(self.path, 2).query('impact', 'svc:demo/db')['hits']), 5)
        self.assertEqual(len(Graph(self.path, 1).query('impact', 'svc:demo/db')['hits']), 2)

    def test_reject(self):
        for data in [{}, {'services': {'api': {'depends_on': 'db'}}},
                     {'services': {'api': {'depends_on': ['missing']}}}]:
            with self.assertRaises(ValueError):
                ingest(self.path, 'compose', 'demo', data)
        self.assertEqual(Graph(self.path).sources['compose:demo']['revision'], 1)
        with self.assertRaises(ValueError):
            ingest(self.path, 'facts', 'team', {'facts': [['a:x', 'exec', 'a:y']]})

    def test_cycle_and_provenance(self):
        ingest(self.path, 'facts', 'other', {'facts': [
            ['svc:demo/api', 'depends_on', 'svc:demo/db'],
            ['svc:demo/db', 'depends_on', 'svc:demo/api']]})
        result = Graph(self.path).query('impact', 'svc:demo/db')
        self.assertEqual(len(result['hits']), 5)
        self.assertEqual(result['hits'][0]['sources'], ['compose:demo', 'facts:other'])

    def test_unknown_and_bounds(self):
        g = Graph(self.path)
        self.assertFalse(g.query('deps', 'svc:demo/nope')['known'])
        self.assertTrue(g.query('deps', 'svc:demo/metrics')['known'])
        self.assertTrue(g.query('deps', 'agent:planner', 1)['depth_limited'])
        with self.assertRaises(ValueError):
            g.query('impact', 'agent:planner', 13)
        ingest(self.path, 'facts', 'big', {'facts': [
            [f'agent:a{i}', 'depends_on', 'tool:x'] for i in range(101)]})
        self.assertTrue(Graph(self.path).query('impact', 'tool:x')['truncated'])

    def test_concurrent_refresh(self):
        def refresh(i):
            data = self.demo if i % 2 else {'services': {'db': {}}}
            ingest(self.path, 'compose', 'demo', data)
            return len(Graph(self.path).query('impact', 'svc:demo/db')['hits'])
        with ThreadPoolExecutor(4) as pool:
            self.assertTrue(set(pool.map(refresh, range(20))) <= {0, 5})

    def set_checked(self, source, clock):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('UPDATE revisions SET checked=? WHERE source=?', (clock, source))

    def test_freshness_boundary_and_redundant_support(self):
        ingest(self.path, 'facts', 'alternate', {'facts': [
            ['svc:demo/api', 'depends_on', 'svc:demo/db']]})
        ingest(self.path, 'facts', 'empty', {'facts': []})
        self.set_checked('compose:demo', '2026-01-01 00:00:00')
        self.set_checked('facts:team', '2026-01-02 00:00:00')
        self.set_checked('facts:alternate', '2025-12-31 23:59:59')
        self.set_checked('facts:empty', '2025-12-31 23:59:59')
        clock = datetime(2026, 1, 2, tzinfo=timezone.utc)
        graph = Graph(self.path, now=clock)
        result = graph.query('impact', 'svc:demo/db', 1)
        self.assertEqual(result['hits'][0]['sources'], ['compose:demo', 'facts:alternate'])
        self.assertEqual(result['freshness'], {
            'max_age_seconds': 86400,
            'stale_source_count': 2,
            'unknown_age_source_count': 0,
            'stale_evidence': ['facts:alternate'],
            'unknown_age_evidence': [],
        })
        for target, known in [('svc:demo/missing', False), ('svc:demo/metrics', True)]:
            with self.subTest(target=target):
                result = graph.query('deps', target)
                self.assertEqual((result['known'], result['hits']), (known, []))
                self.assertEqual(result['freshness']['stale_source_count'], 2)
                self.assertEqual(result['freshness']['stale_evidence'], [])
        result = graph.search('missing')
        self.assertEqual(result['matches'], [])
        self.assertEqual(result['freshness']['stale_source_count'], 2)
        self.assertNotIn('stale_evidence', result['freshness'])
        self.assertNotIn('unknown_age_evidence', result['freshness'])

    def test_unknown_age_and_history(self):
        ingest(self.path, 'facts', 'empty', {'facts': []})
        self.set_checked('facts:empty', None)
        self.set_checked('compose:demo', '2026-01-02 00:00:01')
        self.set_checked('facts:team', 'not-a-timestamp')
        clock = datetime(2026, 1, 2, tzinfo=timezone.utc)
        current = Graph(self.path, now=clock).query('impact', 'svc:demo/db')
        self.assertEqual(current['freshness']['unknown_age_source_count'], 3)
        self.assertEqual(current['freshness']['unknown_age_evidence'], ['compose:demo', 'facts:team'])
        self.assertEqual(current['freshness']['stale_source_count'], 0)
        historical = Graph(self.path, 2, now=clock)
        result = historical.query('impact', 'svc:demo/db')
        self.assertEqual(result['hits'], current['hits'])
        self.assertEqual(result['evidence'], current['evidence'])
        self.assertIsNone(result['freshness'])
        self.assertIsNone(historical.search()['freshness'])

    def test_invalid_refresh_does_not_clear_stale_evidence(self):
        self.set_checked('compose:demo', '2000-01-01 00:00:00')
        with self.assertRaises(ValueError):
            ingest(self.path, 'compose', 'demo', {})
        before = Graph(self.path).query('impact', 'svc:demo/db')
        self.assertEqual(before['evidence']['compose:demo']['checked_utc'], '2000-01-01 00:00:00')
        self.assertEqual(before['freshness']['stale_evidence'], ['compose:demo'])
        self.assertEqual(ingest(self.path, 'compose', 'demo', self.demo), {
            'source': 'compose:demo', 'revision': 1, 'changed': False,
        })
        after = Graph(self.path).query('impact', 'svc:demo/db')
        self.assertEqual(after['hits'], before['hits'])
        self.assertEqual(after['freshness']['stale_evidence'], [])
        self.assertEqual(after['freshness']['unknown_age_evidence'], [])
