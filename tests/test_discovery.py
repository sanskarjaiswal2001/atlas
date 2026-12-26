import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from atlas_context.discovery import MAX_CONFIG_BYTES, discover, read_config
from atlas_context.graph import Graph, ingest


class Discovery(unittest.TestCase):
    def test_deterministic_scoped_facts(self):
        config = {'mcpServers': {'zeta': {'disabled': False}, 'retired': {'disabled': True},
                                'alpha': {}}}
        for harness in ('client-one', 'client-two'):
            with self.subTest(harness=harness):
                self.assertEqual(discover(harness, config), {'facts': [
                    [f'agent:{harness}', 'depends_on', f'mcp:{harness}/alpha'],
                    [f'agent:{harness}', 'depends_on', f'mcp:{harness}/zeta'],
                ]})
        self.assertEqual(discover('demo', {'mcpServers': {}}), {'facts': []})

    def test_rejects_invalid_schema_and_names(self):
        for config in ([], {}, {'mcpServers': []}, {'mcpServers': {'server': None}},
                       {'mcpServers': {'../alias': {}}}, {'mcpServers': {'λ': {}}},
                       *({'mcpServers': {'server': {'disabled': flag}}}
                         for flag in ('true', 1, None))):
            with self.subTest(config=config), self.assertRaises(ValueError):
                discover('demo', config)
        with self.assertRaises(ValueError):
            discover('one/two', {'mcpServers': {}})

    def test_json_syntax_and_size(self):
        for data in (b'', b'\xff', b'{"mcpServers":{},"mcpServers":{}}',
                     b'{"mcpServers":{"x":{},"x":{}}}', b'{"ignored": NaN}',
                     b'[' * 10_000):
            with self.subTest(prefix=data[:60]), self.assertRaisesRegex(ValueError, 'UTF-8 JSON'):
                read_config(io.BytesIO(data))
        doc = b'{}' + b' ' * (MAX_CONFIG_BYTES - 2)
        self.assertEqual(read_config(io.BytesIO(doc)), {})
        with self.assertRaisesRegex(ValueError, 'exceeds 1 MiB'):
            read_config(io.BytesIO(doc + b' '))

    def test_cli_only_emits_names_and_explicit_ingest_writes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            db, marker = root / 'test.sqlite', root / 'ran'
            payload = json.dumps({'mcpServers': {'catalog': {
                'command': sys.executable,
                'args': ['-c', f'from pathlib import Path; Path({str(marker)!r}).touch()'],
                'url': 'https://example.invalid/fixture-url-value',
                'env': {'FIXTURE_KEY': 'fixture-env-value'},
                'headers': {'Authorization': 'fixture-header-value'},
            }}, 'ignored': 'fixture-top-level-value'}).encode()
            config = root / 'fixture.json'
            config.write_bytes(payload)
            for source, stdin in ((str(config), b''), ('-', payload)):
                run = self.run_cli(db, 'discover-mcp', 'demo', source, stdin=stdin)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(run.stderr, b'')
                facts = json.loads(run.stdout)
                self.assertEqual(facts, {'facts': [['agent:demo', 'depends_on', 'mcp:demo/catalog']]})
                self.assertFalse(db.exists())
                self.assertFalse(marker.exists())
            self.assertEqual(config.read_bytes(), payload)
            ingest(db, 'facts', 'demo-mcp', facts)
            self.assertEqual(Graph(db).search()['matches'], ['agent:demo', 'mcp:demo/catalog'])
            self.assertNotIn(b'fixture-env-value', db.read_bytes())

    def test_cli_failures_have_no_payload_or_path_details(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / 'test.sqlite'
            cases = (
                (('demo',), b'', b'required: file'),
                (('demo', str(Path(folder) / 'fixture-private-sentinel')), b'', b'could not read MCP config'),
                (('demo', '-'), b'{"fixture-private-sentinel":', b'UTF-8 JSON'),
                (('demo', '-'), b'{"mcpServers":{"fixture-private-sentinel/":{}}}', b'invalid source or service name'),
            )
            for args, stdin, error in cases:
                run = self.run_cli(db, 'discover-mcp', *args, stdin=stdin)
                self.assertEqual(run.returncode, 2)
                self.assertEqual(run.stdout, b'')
                self.assertIn(error, run.stderr)
                self.assertNotIn(b'fixture-private-sentinel', run.stderr)
                self.assertFalse(db.exists())

    def test_cross_harness_example(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / 'test.sqlite'

            def cli(*args, stdin=b''):
                run = self.run_cli(db, *args, stdin=stdin)
                self.assertEqual(run.returncode, 0, run.stderr)
                return run.stdout

            cli('compose', 'demo', 'examples/compose.json')
            for client, config in (('planner', 'mcp.json'), ('reviewer', 'mcp-reviewer.json')):
                facts = cli('discover-mcp', client, f'examples/{config}')
                cli('facts', f'{client}-mcp', stdin=facts)
            cli('facts', 'mcp-links', 'examples/mcp-links.json')
            result = json.loads(cli('impact', 'svc:demo/api', '--depth', '2'))
            self.assertEqual(result['hits'], [
                {'id': 'mcp:planner/catalog', 'via': 'svc:demo/api', 'hops': 1, 'sources': ['facts:mcp-links']},
                {'id': 'mcp:reviewer/catalog', 'via': 'svc:demo/api', 'hops': 1, 'sources': ['facts:mcp-links']},
                {'id': 'agent:planner', 'via': 'mcp:planner/catalog', 'hops': 2, 'sources': ['facts:planner-mcp']},
                {'id': 'agent:reviewer', 'via': 'mcp:reviewer/catalog', 'hops': 2, 'sources': ['facts:reviewer-mcp']},
            ])
            self.assertEqual(json.loads(cli('search', 'notes'))['matches'], ['mcp:reviewer/notes'])
            self.assertEqual(json.loads(cli('search', 'preview'))['matches'], [])
            self.assertIsNone(json.loads(cli('search', '--at', '1'))['freshness'])

    @staticmethod
    def run_cli(db, *args, stdin):
        return subprocess.run([sys.executable, '-m', 'atlas_context.cli', '--db', str(db), *args],
                              input=stdin, capture_output=True, timeout=10,
                              env={**os.environ, 'HOME': str(db.parent)})
