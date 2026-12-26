"""Evaluate a local model on tool selection and exact end-to-end retrieval."""
import argparse
import http.client
import json
import tempfile
from pathlib import Path

from atlas_context.graph import ingest, Graph

DB, API, CACHE, WORKER = ['svc:demo/' + x for x in ('db', 'api', 'cache', 'worker')]
BOT, TOOL, JOB = 'agent:planner', 'tool:search', 'job:daily'
CASES = [
    ('What could break if db stopped?', 'impact', DB, 4, [API, WORKER, TOOL, JOB, BOT]),
    ('Which services depend directly on db?', 'impact', DB, 1, [API, WORKER]),
    ('What does planner need, including indirect dependencies?', 'deps', BOT, 4, [TOOL, API, DB, CACHE]),
    ('What does the daily job need directly?', 'deps', JOB, 1, [WORKER]),
    ('Who relies on cache, even indirectly?', 'impact', CACHE, 4, [API, TOOL, BOT]),
    ('What is upstream of worker, transitively?', 'deps', WORKER, 4, [DB]),
    ('What depends on metrics?', 'impact', 'svc:demo/metrics', 4, []),
    ('Who relies on the missing service billing?', None, None, None, []),
]


def route(args, ids, question):
    prompt = ('Return only a JSON object with keys direction, target_id, depth. No markdown. direction is impact for '
              'dependents, deps for requirements. Depth 1 for direct only, otherwise 4. '
              'If target missing set all three fields to null. Known IDs: ' + json.dumps(ids) +
              ' Question: ' + question)
    conn = http.client.HTTPConnection('127.0.0.1', args.port, timeout=90)
    try:
        body = dict(model=args.model, messages=[dict(role='user', content=prompt)],
                    temperature=0, max_tokens=128, chat_template_kwargs={'enable_thinking': False})
        conn.request('POST', '/v1/chat/completions', json.dumps(body), {'Content-Type': 'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f'HTTP {response.status}')
        answer = json.load(response)
        text = answer['choices'][0]['message']['content'].strip()
        try:
            obj = json.loads(text.removeprefix('```json').removesuffix('```').strip())
            if isinstance(obj, dict) and set(obj) == {'direction', 'target_id', 'depth'}:
                return [obj['direction'], obj['target_id'], obj['depth']], answer.get('model')
            return [], answer.get('model')
        except ValueError:
            return [], answer.get('model')
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--model', required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder)/'demo.sqlite'
        for kind, key, filename in [('compose', 'demo', 'compose'), ('facts', 'agents', 'agents')]:
            ingest(path, kind, key, json.loads(Path(f'examples/{filename}.json').read_text()))
        graph = Graph(path)
        passed = 0
        for question, direction, target, depth, expected in CASES:
            choice, model = route(args, sorted(graph.nodes), question)
            ok = choice == [direction, target, depth]
            if ok and direction:
                result = graph.query(*choice)
                ok = (result['known'] and not result['truncated']
                      and result['depth_limited'] == (depth == 1)
                      and sorted(h['id'] for h in result['hits']) == sorted(expected))
            print('PASS' if ok else 'FAIL', question, choice)
            passed += ok
        print(model, f'{passed}/{len(CASES)}')
        return int(passed != len(CASES))


if __name__ == '__main__':
    raise SystemExit(main())
