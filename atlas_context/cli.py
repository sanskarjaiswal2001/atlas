import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

from .discovery import discover, read_config
from .graph import Graph, ingest


def serve(path):
    from mcp.server import MCPServer
    from mcp.types import ToolAnnotations

    server = MCPServer('atlas', version='0.1.0', subscriptions=False)
    read = ToolAnnotations(readOnlyHint=True, openWorldHint=False)

    @server.tool(annotations=read)
    def search(text: str = '') -> dict:
        """Find known IDs by substring, at most 100. Check freshness before relying on absence."""
        return Graph(path).search(text)

    @server.tool(annotations=read)
    def impact(target: str, depth: int = 4, since: int | None = None) -> dict:
        """Declared dependents, not a safety verdict. Use since to compare a saved revision. Check known, limits, evidence and freshness."""
        return Graph(path).query('impact', target, depth, since=since)

    @server.tool(annotations=read)
    def deps(target: str, depth: int = 4, since: int | None = None) -> dict:
        """Find declared dependencies. Use since to compare a saved revision. Check known, limits, evidence and freshness."""
        return Graph(path).query('deps', target, depth, since=since)

    snapshot = Path(path).with_name('graph.json')
    if Path(path).name == 'context.sqlite' and snapshot.is_file():
        @server.tool(annotations=read)
        def topology(target: str) -> dict:
            """Snapshot status and Docker network membership by exact ID. Not observed traffic."""
            data = json.loads(snapshot.read_text())
            nearby = {target}
            for edge in data['edges']:
                ends = {edge['source'], edge['target']}
                if edge['kind'] == 'member' and target in ends:
                    nearby.update(ends)
            return dict(updated=data['updated'], warnings=data['warnings'],
                        nodes=[n for n in data['nodes'] if n['id'] in nearby])

    server.run(transport='stdio')


def main():
    parser = argparse.ArgumentParser(prog='atlas')
    parser.add_argument('--db', type=Path, default=Path.home()/'.atlas'/'context.sqlite')
    sub = parser.add_subparsers(dest='cmd', required=True)
    for cmd in ('facts', 'compose'):
        p = sub.add_parser(cmd, help='replace a source snapshot')
        p.add_argument('source')
        p.add_argument('file', nargs='?', default='-')
    p = sub.add_parser('discover-mcp', help='emit names-only facts from an explicit JSON MCP config')
    p.add_argument('harness', help='unique Atlas agent identifier component for this client or profile')
    p.add_argument('file', help='JSON config file, or - for stdin')
    for cmd in ('impact', 'deps', 'search', 'sources'):
        p = sub.add_parser(cmd)
        p.add_argument('--at', type=int, help='global revision')
        if cmd == 'search':
            p.add_argument('text', nargs='?', default='')
        elif cmd != 'sources':
            p.add_argument('target')
            p.add_argument('--depth', type=int, default=4)
            p.add_argument('--since', type=int, help='compare paths with a saved graph revision')
    sub.add_parser('serve', help='read-only MCP over stdio')
    a = parser.parse_args()
    try:
        if a.cmd in ('compose', 'facts'):
            os.umask(0o077)
            raw = sys.stdin.read() if a.file == '-' else Path(a.file).read_text(encoding='utf8')
            data = json.loads(raw)
            a.db.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            result = ingest(a.db, a.cmd, a.source, data)
        elif a.cmd == 'discover-mcp':
            try:
                if a.file == '-':
                    data = read_config(sys.stdin.buffer)
                else:
                    with Path(a.file).open('rb') as stream:
                        data = read_config(stream)
            except OSError:
                raise ValueError('could not read MCP config') from None
            result = discover(a.harness, data)
        else:
            graph = Graph(a.db, getattr(a, 'at', None))
            if a.cmd == 'serve':
                return serve(a.db)
            if a.cmd == 'sources':
                result = graph.sources
            elif a.cmd == 'search':
                result = graph.search(a.text)
            else:
                result = graph.query(a.cmd, a.target, a.depth, since=a.since)
        print(json.dumps(result, separators=(',', ':')))
    except (ValueError, OSError, sqlite3.Error, ImportError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
