"""Time matched reviews. Run from repo root with OpenAI SDK and Responses credentials."""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from evals.workflows import longrun as w

MODEL = 'gpt-6.3-astra'
OUT = Path(__file__).with_name('timing.jsonl')


def run(client):
    def infer(messages):
        stream = client.responses.create(model=MODEL, instructions=messages[0]['content'],
            input=messages[1:], stream=True, store=False, reasoning={'effort': 'low'})
        for event in stream:
            if event.type == 'response.completed':
                response = event.response
                assert response.model == MODEL
                return response.output_text, {k: getattr(response.usage, k) for k in ('input_tokens', 'output_tokens', 'total_tokens')}
        raise RuntimeError('Incomplete response')

    w.infer = infer
    with OUT.open('x') as out, TemporaryDirectory() as tmp:
        for seed in range(3):
            history = {}
            db = Path(tmp) / f'{seed}.db'
            for arm in w.ARMS:
                extra = '' if arm == 'direct' else 'Prefer {"impact":["svc:demo/db"]} to fetch ALL downstream jobs in one call. '
                history[arm] = [dict(role='system', content=w.SKILL.format(extra=extra))]
            for step in range(1, 5):
                facts, flags, expected, depth = w.fixture(seed, step)
                shift = (seed + 2 * step) % 3
                for arm in list(w.ARMS[shift:]) + list(w.ARMS[:shift]):
                    graph = None
                    start = perf_counter()
                    if arm == 'atlas':
                        w.ingest(db, 'facts', 'demo', {'facts': facts})
                        graph = w.Graph(db)
                    ready = perf_counter()
                    row = w.review(history[arm], arm, step, facts, flags, expected, graph)
                    elapsed = perf_counter() - start
                    row.update(seed=seed, step=step, arm=arm, depth=depth, model=MODEL,
                               elapsed=elapsed, setup=ready-start)
                    print(json.dumps(row), file=out, flush=True)
                    print(seed, step, arm, round(elapsed, 2), row['passed'], flush=True)


if __name__ == '__main__':
    from openai import OpenAI
    run(OpenAI())
