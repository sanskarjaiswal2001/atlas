"""Replay recorded actions offline and regenerate the README chart."""
import json
import pathlib
import sys
import tempfile
from collections import Counter
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from evals.workflows import longrun as l


def score():
    totals = {arm: Counter() for arm in l.ARMS}
    remaining = {(seed, arm, step) for seed in range(9) for arm in l.ARMS for step in range(1, 13)}
    for line in l.OUT.read_text().splitlines():
        row = json.loads(line)
        seed, arm, step = row['seed'], row['arm'], row['step']
        remaining.remove((seed, arm, step))
        assert row['model'] == l.MODEL
        facts, flags, expected, depth = l.fixture(seed, step)
        assert row['depth'] == depth
        with tempfile.TemporaryDirectory() as folder:
            db = pathlib.Path(folder) / 'graph.db'
            l.ingest(db, 'facts', 'demo', {'facts': facts})
            graph = l.Graph(db)
            assert l.recursive(facts) == l.atlas(graph) == expected
            responses = [(e['raw'], e['usage']) for e in row['trace']]
            with patch.object(l, 'infer', side_effect=responses):
                got = l.review([], arm, step, facts, flags, expected, graph)
        c = totals[arm]
        for e in row['trace']:
            c['seconds'] += e.pop('seconds')
            c['tools'] += 'result' in e
            u = e['usage']
            c['prompt'] += u['prompt_tokens']
            c['cached'] += (u.get('prompt_tokens_details') or {}).get('cached_tokens', 0)
            c['output'] += u['completion_tokens']
            c[f'step{step}'] += u['prompt_tokens']
        for e in got['trace']:
            e.pop('seconds')
        for key in got:
            assert got[key] == row[key], (seed, arm, step, key)
        c['passed'] += row['passed']
        c['exact'] += row['exact']
        c['retry_pass'] += step in (4, 9) and row['passed']
        c['reset_pass'] += step == 7 and row['passed']
    assert not remaining
    return totals


def render(totals):
    peak = max(c['prompt'] for c in totals.values())
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 168" width="800" height="168">',
           '<title>Prompt tokens across 108 reviews per setup</title>',
           '<rect width="800" height="168" fill="#10151a"/>',
           '<g font-family="sans-serif" font-size="19" fill="#eef3f6">']
    for i, (arm, label) in enumerate([('direct', 'Direct'), ('custom', 'Recursive'), ('atlas', 'Atlas')]):
        n = totals[arm]['prompt']
        y = 36 + 48*i
        color = '#62deba' if arm == 'atlas' else '#8696aa'
        svg.extend([f'<text x="22" y="{y+7}">{label}</text>',
                    f'<rect x="140" y="{y-10}" width="{495*n/peak:.2f}" height="20" fill="{color}"/>',
                    f'<text x="778" y="{y+7}" text-anchor="end">{n:,}</text>'])
    l.OUT.with_suffix('.svg').write_text('\n'.join(svg + ['</g></svg>', '']))


if __name__ == '__main__':
    results = score()
    print(json.dumps(results, indent=2))
    render(results)
