"""Check matched reviews and rebuild timing.svg from the public receipts."""
import itertools
import json
from pathlib import Path
from statistics import median

root = Path(__file__).parent
rows = list(map(json.loads, (root / 'timing.jsonl').read_text().splitlines()))
arms = ['direct', 'custom', 'atlas']
assert len(rows) == 36
for seed, step in itertools.product(range(3), range(1, 5)):
    group = [r for r in rows if (r['seed'], r['step']) == (seed, step)]
    assert sorted(r['arm'] for r in group) == sorted(arms)
    for r in group:
        assert r['passed'] and r['exact'] and r['elapsed'] > 0
        assert sorted(r['answer']) == sorted(r['gold']) == sorted(group[0]['gold'])
        assert r['depth'] == group[0]['depth'] and r['model'] == rows[0]['model']


def times(arm, depth=None):
    return [r['elapsed'] for r in rows if r['arm'] == arm
            and (depth is None or r['depth'] == depth)]


print(rows[0]['model'])
for arm in arms:
    print(arm, sum(times(arm)), median(times(arm)))
print('total time reduction %', 100 * (1 - sum(times('atlas')) / sum(times('direct'))))
svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 820 310">',
       '<title>Median seconds to a verified answer by dependency depth</title>',
       '<rect width="820" height="310" fill="#11171b" rx="12"/>',
       '<g font-family="sans-serif" font-size="17" fill="#eef2f4">']
colors = ['#aabacc', '#ecb66f', '#58daba']
for i, label in enumerate(['One hop per call', 'Custom traversal', 'Atlas']):
    x = 118 + 230 * i
    svg.append(f'<circle cx="{x}" cy="31" r="6" fill="{colors[i]}"/>')
    svg.append(f'<text x="{x+14}" y="37">{label}</text>')
scale = 610 / max(median(times(a, h)) for a in arms for h in (1, 3, 7))
for j, depth in enumerate((1, 3, 7)):
    y = 65 + 84 * j
    values = [median(times(a, depth)) for a in arms]
    print(depth, values, 100 * (1 - values[2] / values[0]))
    label = '1 hop' if depth == 1 else f'{depth} hops'
    svg.append(f'<text x="22" y="{y+27}">{label}</text>')
    for i, value in enumerate(values):
        width = value * scale
        top = y + 22 * i
        svg.append(f'<rect x="112" y="{top}" width="{width:.2f}" height="11" fill="{colors[i]}"/>')
        svg.append(f'<text x="{122+width:.2f}" y="{top+11}">{value:.2f}s</text>')
svg.append('</g></svg>')
(root / 'timing.svg').write_text('\n'.join(svg) + '\n')
