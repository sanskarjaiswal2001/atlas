import json
import tempfile
import unittest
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
