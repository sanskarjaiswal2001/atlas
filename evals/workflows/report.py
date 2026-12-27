"""Offline receipt audit and figure. Run beside run.py."""
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from run import case, Graph, ingest

HERE = Path(__file__).parent
rows = [json.loads(s) for s in (HERE/'trials.jsonl').read_text().splitlines()]
depths = (1, 3, 7)
assert len(rows) == 36 and {(r['depth'],r['seed'],r['atlas']) for r in rows} == {(d,s,a) for d in depths for s in range(20,26) for a in (False,True)}
for r in rows:
    root, facts, live, expected = case(r['seed'],r['depth'])
    trace = r['trace']
    checked = set()
    for t in trace:
        if t['command'].startswith('status ') and isinstance(t['result'],dict):
            for j,v in t['result'].items():
                if j in live and live[j] == v:
                    checked.add(j)
    required = {s for s,k,o in facts if k=='depends_on' and s.startswith('job:')}
    answer = r['answer']
    assert expected == r['expected'] and r['passed'] == (required <= checked and answer == expected), (r['seed'],r['depth'],checked,required,answer,expected)
    alt = list(answer or [])
    if 'JOB' in alt:
        alt.remove('JOB')
    r['relaxed'] = required <= checked and alt == expected
    r['calls'] = sum(t['command'].split()[:1]!=['final'] for t in trace)
    for key in ('prompt','generated'):
        r[key] = sum(t[key] for t in trace)
    r['impact'] = any(t['command']=='impact '+root for t in trace)

# Same capability, no model: reverse traversal over the raw records.
def reverse(facts, root):
    seen = {root}
    for _ in range(12):
        seen |= {s for s,k,o in facts if o in seen and k=='depends_on'}
    return seen - {root}

with TemporaryDirectory() as tmp:
    for d in depths:
        for seed in range(100):
            root,facts,live,expected = case(seed,d)
            db = Path(tmp)/f'{seed}-{d}.db'
            ingest(db,'facts','fixture',{'facts':[f for f in facts if f[1]=='depends_on']})
            hits = {h['id'] for h in Graph(db).query('impact',root,12)['hits']}
            assert hits == reverse(facts,root)
            assert sorted(j for j in hits if live.get(j)=='enabled') == expected
print('300 scripted comparisons passed')
svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 474" font-family="system-ui,sans-serif" fill="#e7efff"><rect width="960" height="474" rx="18" fill="#0c1729"/>']
def text(x,y,label,size=17,color='#e7efff'):
    svg.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}">{label}</text>')
text(36,49,'Dependency review   /   Local model (huihui-qwen4-35b)',28)
colors = ['#a9b9fa','#4adcc3']
text(36,87,'●  Tools + skill',18,colors[0]); text(238,87,'●  Same setup + Atlas',18,colors[1])
text(130,138,'Strict passes / 6',19); text(395,138,'Median tool calls',19); text(655,138,'Median prompt tokens',19)
peak = max(median(r['prompt'] for r in rows if r['depth']==d and r['atlas']==a) for d in depths for a in (False,True))
print('depth atlas strict relaxed impact median: calls prompt generated seconds setup_ms')
for i,d in enumerate((*depths,None)):
    for a in (False,True):
        group = [r for r in rows if r['atlas']==a and d in (None,r['depth'])]
        counts = [sum(r[k] for r in group) for k in ('passed','relaxed','impact')]
        stats = [median(r[k] for r in group) for k in ('calls','prompt','generated','seconds','setup_ms')]
        print(d,a,*counts,*stats)
        if d is None:
            continue
        y = 162+i*85+a*29
        if not a:
            text(36,y+30,f'{d} hop'+('s' if d>1 else ''))
        for x,n,scale in [(130,counts[0],6),(395,stats[0],11),(655,stats[1],peak)]:
            for width,color in [(190,'#22324b'),(190*n/scale,colors[a])]:
                svg.append(f'<rect x="{x}" y="{y}" width="{width:.2f}" height="19" rx="4" fill="{color}"/>')
            text(x+202,y+16,f'{n:,g}')
text(36,447,'18 paired synthetic cases   ·   Cumulative input across turns   ·   Lower token counts are better',16,'#b6c7df')
(HERE/'results.svg').write_text('\n'.join(svg+['</svg>\n']))