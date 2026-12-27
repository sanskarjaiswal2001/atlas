"""Run from checkout: python evals/workflows/run.py > trials.jsonl"""
import json, os, random, sys, tempfile, time, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from atlas_context.graph import Graph, ingest

MODEL = os.getenv('MODEL', 'huihui-qwen4-35b')
URL = os.getenv('CHAT_URL', 'http://localhost:18089/v1/chat/completions')
SKILL = '''Change review skill: identify ALL downstream jobs, even through agents or services. Follow only depends_on in reverse, never availability or membership. Walk until exhausted; batch each frontier. Check current status of all downstream jobs. Report just enabled downstream jobs, not paused jobs. Use IDs verbatim.
Reply with ONE plain command per turn (no markdown):
reverse ID [ID ...]  (all direct incoming edges per ID, pairs of relation and consumer)
status JOB [JOB ...]  (live job status)
final JOB [JOB ...]  (complete answer; final alone if none)'''
EXTRA = '\nimpact ID  (Atlas: all transitive depends_on consumers including jobs in one call; prefer this for change review, then check status)'


def case(seed, depth):
    rng = random.Random(seed)
    names = iter(rng.sample(range(100, 999), 100))
    def new(kind):
        return f'{kind}:{next(names)}'
    root = new('tool')
    facts, live, expected = [], {}, []
    for branch in range(2):
        parent = root
        for i in range(depth - 1):
            child = new('agent' if i % 2 == 0 else 'service')
            facts.append([child, 'depends_on', parent])
            parent = child
        for j in range(2):
            job = new('job')
            facts.append([job, 'depends_on', parent])
            live[job] = rng.choice(['enabled','paused'])
            if live[job] == 'enabled':
                expected.append(job)
        noise = new('job')
        facts.append([noise, 'available_to', parent])
        live[noise] = 'enabled'
    rng.shuffle(facts)
    return root, facts, live, sorted(expected)


def ask(messages):
    body = dict(model=MODEL, messages=messages, temperature=0, max_tokens=100,
                chat_template_kwargs={'enable_thinking':False})
    req = urllib.request.Request(URL, json.dumps(body).encode(), {'Content-Type':'application/json'})
    with urllib.request.urlopen(req, timeout=120) as response:
        r = json.load(response)
    return r['choices'][0]['message']['content'].strip(), r['usage']


def trial(seed, depth, atlas, db):
    root, facts, live, expected = case(seed, depth)
    begin = time.perf_counter()
    if atlas:
        ingest(db, 'facts', 'fixture', {'facts':[f for f in facts if f[1]=='depends_on']})
        graph = Graph(db)
    setup = time.perf_counter() - begin
    messages = [dict(role='user', content=SKILL + (EXTRA if atlas else '') + '\nReview change to ' + root)]
    trace, checked, answer = [], set(), None
    start = time.perf_counter()
    for _ in range(11):
        text, usage = ask(messages)
        cmd, *args = (text.split() or ['invalid'])
        step = dict(command=text, prompt=usage['prompt_tokens'], generated=usage['completion_tokens'])
        trace.append(step)
        if cmd == 'final':
            answer = sorted(args)
            break
        if cmd == 'reverse' and args:
            result = {x:[[k,s] for s,k,t in facts if t == x] for x in args}
        elif cmd == 'status' and args:
            result = {x:live.get(x,'unknown') for x in args}
            checked.update(args)
        elif atlas and cmd == 'impact' and len(args)==1 and args[0]==root:
            q = graph.query('impact',root,12)
            assert not q['truncated'] and not q['depth_limited']
            result = [h['id'] for h in q['hits']]
            assert set(result)=={s for s,k,t in facts if k=='depends_on'}
        else:
            result = 'invalid command'
        step['result'] = result
        messages.extend([dict(role='assistant',content=text),dict(role='user',content=json.dumps(result))])
    required = {s for s,k,t in facts if k=='depends_on' and s.startswith('job:')}
    return dict(seed=seed, depth=depth, atlas=atlas, model=MODEL, setup_ms=round(setup*1000,3),
                seconds=round(time.perf_counter()-start,3), expected=expected, answer=answer,
                unchecked=sorted(required-checked), passed=answer==expected and required<=checked, trace=trace)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder:
        for seed in range(20,26):
            for depth in (1,3,7):
                for arm in (seed%2,1-seed%2):
                    print(json.dumps(trial(seed,depth,bool(arm),Path(folder)/f'{seed}-{depth}.db')),flush=True)
