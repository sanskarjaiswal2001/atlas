"""Paired rolling reviews. Run from repository root with ATLAS_MODEL_URL set."""
import json, os, pathlib, random, sys, tempfile, time, urllib.request
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from evals.workflows.revisions import ROOT, reverse, recursive, atlas, ingest, Graph

MODEL = 'huihui-qwen4-35b'
OUT = pathlib.Path(__file__).with_name('rolling.jsonl')
ARMS = ['direct', 'custom', 'atlas']
SKILL = '''Review each new revision independently. Return ONE JSON object per turn, no prose. Find all downstream jobs of svc:demo/db on the current revision. Use fresh lookups every review, never reuse earlier evidence. {extra}You may use {{"reverse":["svc:demo/db"]}} to get immediate consumers; batch all returned intermediate nodes into the next reverse call until reaching job: nodes (leaves). Then call {{"status":["job:..."]}} with ALL affected jobs to check live enabled flags. Retry transient errors. Finally return {{"final":["job:..."]}} listing exactly the enabled affected jobs, [] if none.'''


def fixture(seed, step):
    rng = random.Random(seed)
    jobs = rng.sample(range(1000, 9999), 12)
    nodes = rng.sample(range(10000, 99999), 72)
    rng = random.Random(seed * 100 + step)
    affected = set(rng.sample(jobs, 3 + step % 2))
    depth = [1, 3, 7][(seed + step) % 3]
    facts, flags = [], {}
    for i, j in enumerate(jobs):
        parent = ROOT if j in affected else 'svc:demo/other'
        for n in nodes[i*6:i*6+depth-1]:
            node = f'svc:demo/{n}'
            facts.append([node, 'depends_on', parent])
            parent = node
        facts.append([f'job:{j}', 'depends_on', parent])
        flags[f'job:{j}'] = rng.random() < .65
    return facts, flags, {f'job:{j}' for j in affected}, depth


def infer(messages):
    data = json.dumps(dict(model=MODEL, messages=messages, temperature=0, max_tokens=180,
                           chat_template_kwargs={'enable_thinking': False})).encode()
    for attempt in range(3):
        try:
            req = urllib.request.Request(os.environ['ATLAS_MODEL_URL'] + '/chat/completions', data, {'Content-Type':'application/json'})
            with urllib.request.urlopen(req, timeout=90) as response:
                result = json.load(response)
            return result['choices'][0]['message']['content'] or '', result['usage']
        except Exception:
            if attempt == 2:
                raise
            time.sleep(4)


def review(messages, arm, step, facts, flags, expected, graph):
    trace, seen, checked = [], set(), set()
    fault = step in (4, 9)
    answer = None
    prompt = f'Revision {step}. Review svc:demo/db now.'
    messages.append(dict(role='user', content=prompt))
    for turn in range(12):
        start = time.monotonic()
        raw, usage = infer(messages)
        event = dict(raw=raw, usage=usage, seconds=round(time.monotonic()-start, 3))
        trace.append(event)
        messages.append(dict(role='assistant', content=raw))
        result = {'error':'Invalid action. Use one JSON object with an array of IDs.'}
        try:
            action = json.loads(raw)
            if isinstance(action, dict) and len(action) == 1:
                key, ids = next(iter(action.items()))
                if isinstance(ids, list) and all(isinstance(x, str) for x in ids):
                    if key == 'final':
                        answer = ids
                        break
                    if key == 'impact' and arm != 'direct' and ids == [ROOT]:
                        result = sorted(atlas(graph) if arm == 'atlas' else recursive(facts))
                        seen.update(result)
                    elif key == 'reverse' and set(ids) <= seen | {ROOT}:
                        result = sorted(reverse(facts, set(ids)))
                        seen.update(result)
                    elif key == 'status' and set(ids) <= flags.keys():
                        if fault:
                            result = {'error':'Transient failure. Retry status.'}
                            fault = False
                        else:
                            result = {j:flags[j] for j in ids}
                            checked.update(ids)
        except json.JSONDecodeError:
            pass
        event['result'] = result
        messages.append(dict(role='user', content=json.dumps(result, sort_keys=True)))
    gold = sorted(j for j in expected if flags[j])
    exact = answer is not None and sorted(answer) == gold
    return dict(prompt=prompt, trace=trace, affected=sorted(expected), gold=gold, answer=answer,
                exact=exact, passed=exact and expected <= seen and expected <= checked)


def main():
    prior = {}
    if OUT.exists():
        for line in OUT.read_text().splitlines():
            row = json.loads(line)
            prior[row['seed'], row['arm'], row['step']] = row
    for seed in range(9):
        for arm in ARMS[seed%3:] + ARMS[:seed%3]:
            extra = '' if arm == 'direct' else 'Prefer {"impact":["svc:demo/db"]} to fetch ALL downstream jobs in one call. '
            with tempfile.TemporaryDirectory() as tmp:
                db = pathlib.Path(tmp) / 'graph.db'
                for step in range(1, 13):
                    if step in (1, 7):
                        messages = [dict(role='system', content=SKILL.format(extra=extra))]
                    facts, flags, expected, depth = fixture(seed, step)
                    ingest(db, 'facts', 'demo', {'facts':facts})
                    graph = Graph(db)
                    assert recursive(facts) == atlas(graph) == expected
                    if (seed, arm, step) in prior:
                        old = prior[seed, arm, step]
                        messages.append(dict(role='user', content=old['prompt']))
                        for event in old['trace']:
                            messages.append(dict(role='assistant', content=event['raw']))
                            if 'result' in event:
                                messages.append(dict(role='user', content=json.dumps(event['result'], sort_keys=True)))
                        continue
                    row = review(messages, arm, step, facts, flags, expected, graph)
                    row.update(model=MODEL, seed=seed, arm=arm, step=step, depth=depth)
                    with OUT.open('a') as out:
                        print(json.dumps(row), file=out)
                    print(seed, arm, step, len(row['trace']), row['passed'], flush=True)


if __name__ == '__main__':
    main()
