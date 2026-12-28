"""Single-file inventory: immutable revisions, one current view per source."""
import json
import re
import sqlite3
from collections import defaultdict, deque
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

MAX_SOURCE_AGE_SECONDS = 86400


def name(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}', value):
        raise ValueError('invalid source or service name')
    return value


def entity(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,31}:[A-Za-z0-9_][A-Za-z0-9_./-]{0,256}', value):
        raise ValueError('expected type:identifier')
    return value


def project(kind, key, data):
    name(key)
    nodes, edges = set(), set()
    if not isinstance(data, dict):
        raise ValueError('expected a JSON object')
    if kind == 'compose':
        services = data.get('services')
        if not isinstance(services, dict) or not services:
            raise ValueError('expected nonempty services object')

        def ref(service):
            return f'svc:{key}/{name(service)}'

        for service, spec in services.items():
            nodes.add(ref(service))
            if not isinstance(spec, dict):
                raise ValueError('invalid service')
            deps = spec.get('depends_on', [])
            if not isinstance(deps, (list, dict)):
                raise ValueError('invalid depends_on')
            for dep in deps:
                target = ref(dep)
                if dep not in services:
                    raise ValueError('undeclared dependency')
                edges.add((ref(service), target))
    elif kind == 'snapshot':
        nodes.update(entity(n['id']) for n in data['nodes'])
        for link in data['edges']:
            a, b = link['source'], link['target']
            if a not in nodes or b not in nodes or link['kind'] not in ('member', 'depends'):
                raise ValueError('invalid snapshot edge')
            if link['kind'] == 'depends':
                edges.add((a, b))
    elif kind == 'facts':
        if set(data) != {'facts'} or not isinstance(data['facts'], list):
            raise ValueError('expected facts array')
        for row in data['facts']:
            if not isinstance(row, list) or len(row) != 3 or row[1] != 'depends_on':
                raise ValueError('expected [subject, depends_on, object]')
            left, right = entity(row[0]), entity(row[2])
            nodes.update((left, right))
            edges.add((left, right))
    else:
        raise ValueError('unknown adapter')
    return {'nodes': sorted(nodes), 'edges': sorted(edges)}


def ingest(path, kind, key, data):
    payload = json.dumps(project(kind, key, data), separators=(',', ':'))
    source = f'{kind}:{key}'
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('''CREATE TABLE IF NOT EXISTS revisions(
            id INTEGER PRIMARY KEY, source TEXT NOT NULL, payload TEXT NOT NULL,
            checked TEXT DEFAULT CURRENT_TIMESTAMP)''')
        db.execute('CREATE INDEX IF NOT EXISTS lookup ON revisions(source,id)')
        last = db.execute('SELECT id,payload FROM revisions WHERE source=? ORDER BY id DESC LIMIT 1', (source,)).fetchone()
        changed = not last or last[1] != payload
        if changed:
            revision = db.execute('INSERT INTO revisions(source,payload) VALUES(?,?)', (source, payload)).lastrowid
        else:
            revision = last[0]
            db.execute('UPDATE revisions SET checked=CURRENT_TIMESTAMP WHERE id=?', (revision,))
        return {'source': source, 'revision': revision, 'changed': changed}


class Graph:
    def __init__(self, path, revision=None, *, now=None):
        self.path = Path(path).resolve()
        self.nodes = set()
        self.sources = {}
        self.forward = defaultdict(lambda: defaultdict(list))
        self.reverse = defaultdict(lambda: defaultdict(list))
        uri = self.path.as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True)) as db:
            if revision is not None and not db.execute('SELECT 1 FROM revisions WHERE id=?', (revision,)).fetchone():
                raise ValueError('unknown revision')
            for idx, source, payload, checked in db.execute("""
                SELECT * FROM revisions WHERE id IN (
                    SELECT max(id) FROM revisions WHERE (? IS NULL OR id<=?) GROUP BY source
                ) ORDER BY source""", (revision, revision)):
                doc = json.loads(payload)
                self.sources[source] = {'revision': idx, 'checked_utc': checked}
                self.nodes.update(doc['nodes'])
                for a, b in doc['edges']:
                    self.forward[a][b].append(source)
                    self.reverse[b][a].append(source)
        self.revision = max((v['revision'] for v in self.sources.values()), default=0)
        self._source_ages = self._assess_source_ages(now) if revision is None else None

    def _assess_source_ages(self, now):
        now = datetime.now(timezone.utc) if now is None else now
        stale, unknown = set(), set()
        for source, metadata in self.sources.items():
            try:
                # SQLite writes CURRENT_TIMESTAMP in UTC, without a zone suffix.
                checked = datetime.strptime(metadata['checked_utc'], '%Y-%m-%d %H:%M:%S')
            except (TypeError, ValueError):
                unknown.add(source)
                continue
            age = (now - checked.replace(tzinfo=timezone.utc)).total_seconds()
            if age < 0:
                unknown.add(source)
            elif age > MAX_SOURCE_AGE_SECONDS:
                stale.add(source)
        return stale, unknown

    def _freshness(self, used=None):
        if self._source_ages is None:
            return None  # A historical view has no historical check-time data.
        stale, unknown = self._source_ages
        result = dict(max_age_seconds=MAX_SOURCE_AGE_SECONDS,
                      stale_source_count=len(stale), unknown_age_source_count=len(unknown))
        if used is not None:
            result.update(stale_evidence=sorted(stale.intersection(used)),
                          unknown_age_evidence=sorted(unknown.intersection(used)))
        return result

    def search(self, text=''):
        hits = sorted(x for x in self.nodes if text.lower() in x.lower())
        return dict(matches=hits[:100], truncated=len(hits) > 100, freshness=self._freshness())

    def query(self, direction, target, depth=4, since=None):
        entity(target)
        if not 1 <= depth <= 12 or direction not in ('impact', 'deps'):
            raise ValueError('use impact or deps and depth 1..12')
        adj = self.forward if direction == 'deps' else self.reverse
        seen = {target}
        queue = deque([(target, 0)])
        hits = []
        truncated = depth_limited = False
        used = set()
        while queue:
            node, level = queue.popleft()
            for other, sources in sorted(adj.get(node, {}).items()):
                if other in seen:
                    continue
                if level >= depth:
                    depth_limited = True
                    continue
                if len(hits) >= 100:
                    truncated = True
                    continue
                seen.add(other)
                used.update(sources)
                hits.append(dict(id=other, via=node, hops=level + 1, sources=sources))
                queue.append((other, level + 1))
        result = dict(target=target, known=target in self.nodes, direction=direction,
                      revision=self.revision,
                    hits=hits, truncated=truncated, depth_limited=depth_limited,
                    evidence={k: self.sources[k] for k in sorted(used)},
                    freshness=self._freshness(used))
        if since is not None:
            if type(since) is not int or not 1 <= since <= self.revision:
                raise ValueError('since must be a positive revision no later than the current snapshot')
            before = Graph(self.path, since).query(direction, target, depth)
            result['delta'] = self._delta(before, result)
        return result

    @staticmethod
    def _delta(before, after):
        """Compare returned paths only when both traversals are complete."""
        issues = []
        for side, view in [('before', before), ('after', after)]:
            if not view['known']:
                issues.append(side + ':unknown')
            for flag in ('truncated', 'depth_limited'):
                if view[flag]:
                    issues.append(side + ':' + flag)
        delta = dict(since=before['revision'], complete=not issues, issues=issues)
        if not issues:
            old, new = ({h['id']: h for h in view['hits']} for view in (before, after))
            delta.update(added=[new[k] for k in sorted(new.keys() - old.keys())],
                         removed=[old[k] for k in sorted(old.keys() - new.keys())],
                         changed=[dict(before=old[k], after=new[k])
                                  for k in sorted(old.keys() & new.keys()) if old[k] != new[k]])
        return delta
