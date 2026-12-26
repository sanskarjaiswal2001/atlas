"""Exercise a non-editable install from outside the source tree."""
import argparse
import asyncio
import importlib.util
import json
import os
import sqlite3
import subprocess
import sysconfig
import tempfile
import unittest
from contextlib import closing
from pathlib import Path


EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'
IMPACT = ('impact', 'svc:demo/api', '--depth', '2')
IMPACT_IDS = ['mcp:planner/catalog', 'mcp:reviewer/catalog', 'agent:planner', 'agent:reviewer']


class InstalledSmoke(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        workdir = tempfile.TemporaryDirectory()
        self.addCleanup(workdir.cleanup)
        self.root = Path(workdir.name)
        self.db = self.root / 'demo.sqlite'
        self.atlas = Path(sysconfig.get_path('scripts')) / ('atlas.exe' if os.name == 'nt' else 'atlas')
        self.assertTrue(self.atlas.is_file(), 'atlas console script is not installed')
        self.env = {'HOME': str(self.root), 'PYTHONPATH': '', 'PYTHONNOUSERSITE': '1'}
        if os.name == 'nt':
            self.env.update(SystemRoot=os.environ['SystemRoot'], USERPROFILE=str(self.root))

    def cli(self, *args, stdin=b''):
        run = subprocess.run([self.atlas, '--db', self.db, *args], cwd=self.root,
                             env=self.env, input=stdin, capture_output=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stderr, b'')
        return json.loads(run.stdout)

    def seed(self):
        planner = self.cli('discover-mcp', 'planner', EXAMPLES / 'mcp.json')
        reviewer = self.cli('discover-mcp', 'reviewer', '-',
                            stdin=(EXAMPLES / 'mcp-reviewer.json').read_bytes())
        self.assertFalse(self.db.exists())
        self.assertEqual(planner, {'facts': [['agent:planner', 'depends_on', 'mcp:planner/catalog']]})
        self.assertEqual(reviewer, {'facts': [
            ['agent:reviewer', 'depends_on', 'mcp:reviewer/catalog'],
            ['agent:reviewer', 'depends_on', 'mcp:reviewer/notes'],
        ]})
        self.cli('compose', 'demo', EXAMPLES / 'compose.json')
        for name, snapshot in (('planner-mcp', planner), ('reviewer-mcp', reviewer)):
            self.cli('facts', name, stdin=json.dumps(snapshot).encode('utf-8'))
        return self.cli('facts', 'mcp-links', EXAMPLES / 'mcp-links.json')['revision']

    def test_core(self):
        self.assertIsNone(importlib.util.find_spec('mcp'), 'use a clean venv with only the core install')
        revision = self.seed()
        self.assertEqual(set(self.cli('sources')), {
            'compose:demo', 'facts:mcp-links', 'facts:planner-mcp', 'facts:reviewer-mcp',
        })
        self.assertEqual([hit['id'] for hit in self.cli(*IMPACT)['hits']], IMPACT_IDS)
        self.assertIsNone(self.cli(*IMPACT, '--at', str(revision))['freshness'])
        self.assertEqual([hit['id'] for hit in self.cli('deps', 'agent:reviewer', '--depth', '1')['hits']],
                         ['mcp:reviewer/catalog', 'mcp:reviewer/notes'])
        self.assertEqual(self.cli('search', 'notes')['matches'], ['mcp:reviewer/notes'])

    async def test_mcp(self):
        self.assertIsNotNone(importlib.util.find_spec('mcp'), 'install the MCP extra first')
        revision = await asyncio.to_thread(self.seed)
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute('UPDATE revisions SET checked=? WHERE source=?',
                         ('2000-01-01 00:00:00', 'facts:mcp-links'))
        await asyncio.wait_for(self.verify_stdio(revision), timeout=20)

    async def verify_stdio(self, revision):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(command=str(self.atlas), args=['--db', str(self.db), 'serve'],
                                       cwd=str(self.root), env=self.env)
        async with stdio_client(params) as streams, ClientSession(*streams) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            self.assertCountEqual([tool.name for tool in tools], ['search', 'deps', 'impact'])
            self.assertTrue(all(tool.annotations.read_only_hint for tool in tools))

            async def call(tool, **args):
                reply = await session.call_tool(tool, args)
                self.assertFalse(reply.is_error, reply.content)
                self.assertEqual([block.type for block in reply.content], ['text'])
                return json.loads(reply.content[0].text)

            result = await call('impact', target='svc:demo/api', depth=2)
            self.assertEqual(result, self.cli(*IMPACT))
            self.assertEqual([hit['id'] for hit in result['hits']], IMPACT_IDS)
            self.assertEqual(result['freshness']['stale_evidence'], ['facts:mcp-links'])
            self.assertEqual(await call('deps', target='agent:reviewer', depth=1),
                             self.cli('deps', 'agent:reviewer', '--depth', '1'))
            self.assertEqual(await call('search', text='notes'), self.cli('search', 'notes'))

            refresh = self.cli('facts', 'mcp-links', EXAMPLES / 'mcp-links.json')
            self.assertFalse(refresh['changed'])
            self.assertEqual(refresh['revision'], revision)
            result = await call('impact', target='svc:demo/api', depth=2)
            self.assertEqual(result, self.cli(*IMPACT))
            self.assertEqual([hit['id'] for hit in result['hits']], IMPACT_IDS)
            self.assertEqual(result['freshness']['stale_source_count'], 0)
            self.assertEqual(result['freshness']['stale_evidence'], [])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('core', 'mcp'))
    test = InstalledSmoke(f'test_{parser.parse_args().mode}')
    result = unittest.TextTestRunner(verbosity=2).run(unittest.TestSuite([test]))
    raise SystemExit(0 if result.wasSuccessful() else 1)
