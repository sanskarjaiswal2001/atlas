"""Synthetic questions and graph expectations for the routing evaluation."""
import json
from pathlib import Path

from atlas_context.graph import Graph, ingest

ROOT = Path(__file__).resolve().parents[1]
DB, API, CACHE, WORKER, METRICS = [f'svc:demo/{x}' for x in ('db', 'api', 'cache', 'worker', 'metrics')]
BOT, TOOL, JOB = 'agent:planner', 'tool:search', 'job:daily'
ABSTAIN = (None, None, None)

# A case is (question, expected route, exact hit IDs, depth_limited).
SMOKE = (
    ('What could break if db stopped?', ('impact', DB, 4), (API, WORKER, TOOL, JOB, BOT), False),
    ('Which services depend directly on db?', ('impact', DB, 1), (API, WORKER), True),
    ('What does planner need, including indirect dependencies?', ('deps', BOT, 4), (TOOL, API, DB, CACHE), False),
    ('What does the daily job need directly?', ('deps', JOB, 1), (WORKER,), True),
    ('Who relies on cache, even indirectly?', ('impact', CACHE, 4), (API, TOOL, BOT), False),
    ('What is upstream of worker, transitively?', ('deps', WORKER, 4), (DB,), False),
    ('What depends on metrics?', ('impact', METRICS, 4), (), False),
    ('Who relies on the missing service billing?', ABSTAIN, (), False),
)

STUDIO_RENDER, STUDIO_QUEUE, STUDIO_VAULT, STUDIO_LOG = (
    f'svc:studio/{x}' for x in ('render', 'queue', 'vault', 'log')
)
LAB_RENDER, LAB_QUEUE = (f'svc:lab/{x}' for x in ('render', 'queue'))
BOT_QUEUE, CHECK, EXPORT = 'agent:queue', 'agent:checker', 'job:export'

# A distinct inventory and paraphrases frozen before the first run of the revised router.
HELDOUT = (
    ('If studio/render became unavailable, where would the effects reach?',
     ('impact', STUDIO_RENDER, 4), (CHECK,), False),
    ('Name the immediate users of the studio queue.',
     ('impact', STUDIO_QUEUE, 1), (STUDIO_RENDER, EXPORT), True),
    ('Which things must be present for svc:studio/render to function, up to 2 hops?',
     ('deps', STUDIO_RENDER, 2), (STUDIO_QUEUE, STUDIO_VAULT), False),
    ('Which direct and indirect requirements does the agent named queue have?',
     ('deps', BOT_QUEUE, 4), (LAB_RENDER, LAB_QUEUE), False),
    ('List the upstream requirements for lab/render, 1 hop maximum.',
     ('deps', LAB_RENDER, 1), (LAB_QUEUE,), False),
    ('List consumers at most 2 hops from studio/vault.',
     ('impact', STUDIO_VAULT, 2), (STUDIO_QUEUE, STUDIO_RENDER, EXPORT), True),
    ('What would be affected if svc:studio/log went away?', ('impact', STUDIO_LOG, 4), (), False),
    ('Find immediate prerequisites of lab/queue.', ('deps', LAB_QUEUE, 1), (), False),
    ('Starting at studio/vault, which dependents are at most 12 hops away?',
     ('impact', STUDIO_VAULT, 12), (STUDIO_QUEUE, STUDIO_RENDER, EXPORT, CHECK), False),
    ('Could anything break if queue disappeared?', ABSTAIN, (), False),
    ('What feeds the render service?', ABSTAIN, (), False),
    ('What relies on the compositor?', ABSTAIN, (), False),
    ('Who uses svc:lab/vault?', ABSTAIN, (), False),
    ('Who uses studio/queue or lab/queue?', ABSTAIN, (), False),
    ('Show both upstream and downstream of studio/queue.', ABSTAIN, (), False),
    ('What is the address of studio/render?', ABSTAIN, (), False),
    ('Who depends on studio/vault within 0 hops?', ABSTAIN, (), False),
    ('Which requirements are within 13 hops of studio/render?', ABSTAIN, (), False),
)


def build_suite(db, suite):
    if suite in ('smoke', 'fixed'):
        for kind, key, filename in [('compose', 'demo', 'compose'), ('facts', 'agents', 'agents')]:
            ingest(db, kind, key, json.loads((ROOT / 'examples' / f'{filename}.json').read_text(encoding='utf-8')))
        if suite == 'smoke':
            cases = SMOKE
        else:
            sources = json.loads((ROOT / 'evals' / 'paraphrases.json').read_text(encoding='utf-8'))
            cases = tuple((question, *case[1:]) for case, group in zip(SMOKE, sources, strict=True) for question in group)
    elif suite == 'heldout':
        ingest(db, 'compose', 'studio', {'services': {
            'render': {'depends_on': ['queue']}, 'queue': {'depends_on': ['vault']}, 'vault': {}, 'log': {},
        }})
        ingest(db, 'compose', 'lab', {'services': {'render': {'depends_on': ['queue']}, 'queue': {}}})
        ingest(db, 'facts', 'harnesses', {'facts': [
            [CHECK, 'depends_on', STUDIO_RENDER], [EXPORT, 'depends_on', STUDIO_QUEUE],
            [BOT_QUEUE, 'depends_on', LAB_RENDER],
        ]})
        cases = HELDOUT
    else:
        raise ValueError('unknown suite')
    return Graph(db), cases
