"""CPU-only handoff replay. Run python -m evals.workflows.revisions from root."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from atlas_context.graph import Graph, ingest

ROOT = 'svc:demo/db'


def fixture(t):
    facts, affected, enabled = [], set(), set()
    for i in range(20):
        active = (i + t) % 4 == 0
        provider = ROOT if active else 'svc:demo/other'
        for level in range(7):
            consumer = f'job:j{i}' if level == 6 else f'tool:t{i}-{level}'
            facts.append([consumer, 'depends_on', provider])
            provider = consumer
        if active:
            affected.add(consumer)
        if (i + t) % 3:
            enabled.add(consumer)
    return facts, affected, enabled


def reverse(facts, targets):
    return {a for a, _, b in facts if b in targets}


def recursive(facts):
    seen = frontier = {ROOT}
    while frontier:
        frontier = reverse(facts, frontier) - seen
        seen = seen | frontier
    return {x for x in seen if x.startswith('job:')}


def atlas(graph):
    result = graph.query('impact', ROOT, 12)
    if not result['known'] or result['truncated'] or result['depth_limited']:
        raise ValueError('Incomplete traversal')
    return {hit['id'] for hit in result['hits'] if hit['id'].startswith('job:')}


def replay(db):
    previous = None
    for t in range(101):
        facts, expected, enabled = fixture(t)
        rev = ingest(db, 'facts', 'demo', {'facts': facts})['revision']
        if previous:
            old_rev, old_expected = previous
            frontier = {ROOT}
            for _ in range(7):  # known fixed depth; batch all branches per call
                frontier = reverse(facts, frontier)
            answers = dict(batch=frontier, recursive=recursive(facts), atlas=atlas(Graph(db)))
            prior = atlas(Graph(db, revision=old_rev))
            if prior != old_expected or any(x != expected for x in answers.values()):
                raise ValueError(f'Incorrect impact at revision {rev}')
            yield dict(revision=rev, previous=sorted(prior), expected=sorted(expected),
                       enabled_impact=sorted(expected & enabled),
                       results={k: sorted(v) for k, v in answers.items()})
        previous = rev, expected


if __name__ == '__main__':
    with TemporaryDirectory() as folder:
        for row in replay(Path(folder) / 'demo.sqlite'):
            print(json.dumps(row, sort_keys=True))
