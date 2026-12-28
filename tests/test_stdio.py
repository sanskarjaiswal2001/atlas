import asyncio
import importlib.util
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from atlas_context.graph import ingest


@unittest.skipUnless(importlib.util.find_spec('mcp'), 'install .[mcp]')
class Protocol(unittest.IsolatedAsyncioTestCase):
    async def test_stdio(self):
        await asyncio.wait_for(self.verify_stdio(), timeout=20)

    async def verify_stdio(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        with tempfile.TemporaryDirectory() as d:
            db = Path(d)/'demo.sqlite'
            demo = json.loads(Path('examples/compose.json').read_text())
            ingest(db, 'compose', 'demo', demo)
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute('UPDATE revisions SET checked=?', ('2000-01-01 00:00:00',))
            params = StdioServerParameters(command=sys.executable,
                args=['-m', 'atlas_context.cli', '--db', str(db), 'serve'])
            async with stdio_client(params) as streams, ClientSession(*streams) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                self.assertCountEqual([t.name for t in tools], ['search', 'deps', 'impact'])
                self.assertTrue(all(t.annotations.read_only_hint for t in tools))

                async def call(tool, **args):
                    reply = await session.call_tool(tool, args)
                    self.assertFalse(reply.is_error, reply.content)
                    self.assertEqual([item.type for item in reply.content], ['text'])
                    return json.loads(reply.content[0].text)

                result = await call('impact', target='svc:demo/db', depth=1)
                self.assertEqual([h['id'] for h in result['hits']], ['svc:demo/api', 'svc:demo/worker'])
                self.assertEqual(result['freshness']['stale_evidence'], ['compose:demo'])
                self.assertTrue(result['known'])
                self.assertFalse(result['truncated'])
                self.assertEqual(result['evidence']['compose:demo']['revision'], 1)
                result = await call('deps', target='svc:demo/api', depth=1)
                self.assertEqual([h['id'] for h in result['hits']], ['svc:demo/cache', 'svc:demo/db'])
                self.assertEqual(result['freshness']['stale_evidence'], ['compose:demo'])
                result = await call('search', text='metrics')
                self.assertEqual(result['matches'], ['svc:demo/metrics'])
                self.assertEqual(result['freshness']['stale_source_count'], 1)

                self.assertFalse(ingest(db, 'compose', 'demo', demo)['changed'])
                result = await call('impact', target='svc:demo/db', depth=1)
                self.assertEqual(result['freshness']['stale_source_count'], 0)
                self.assertEqual(result['evidence']['compose:demo']['revision'], 1)
                del demo['services']['api']['depends_on']
                self.assertTrue(ingest(db, 'compose', 'demo', demo)['changed'])
                result = await call('impact', target='svc:demo/db', depth=1)
                self.assertEqual([h['id'] for h in result['hits']], ['svc:demo/worker'])
                self.assertEqual(result['evidence']['compose:demo']['revision'], 2)
                result = await call('impact', target='svc:demo/db', since=1)
                self.assertEqual(result['revision'], 2)
                self.assertIn('svc:demo/api', [h['id'] for h in result['delta']['removed']])
