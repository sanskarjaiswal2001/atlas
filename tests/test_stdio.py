import importlib.util
import sys
import json
import tempfile
import unittest
from pathlib import Path

from atlas_context.graph import ingest


@unittest.skipUnless(importlib.util.find_spec('mcp'), 'install .[mcp]')
class Protocol(unittest.IsolatedAsyncioTestCase):
    async def test_stdio(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        with tempfile.TemporaryDirectory() as d:
            db = Path(d)/'demo.sqlite'
            ingest(db, 'compose', 'demo', json.loads(Path('examples/compose.json').read_text()))
            params = StdioServerParameters(command=sys.executable,
                args=['-m', 'atlas_context.cli', '--db', str(db), 'serve'])
            async with stdio_client(params) as streams, ClientSession(*streams) as session:
                await session.initialize()
                self.assertEqual({t.name for t in (await session.list_tools()).tools},
                                 {'search', 'deps', 'impact'})
                for tool, args, match in [('impact', {'target': 'svc:demo/db'}, 'svc:demo/api'),
                                          ('deps', {'target': 'svc:demo/api'}, 'svc:demo/cache'),
                                          ('search', {'text': 'metrics'}, 'svc:demo/metrics')]:
                    reply = await session.call_tool(tool, args)
                    self.assertIn(match, str(reply.content))
