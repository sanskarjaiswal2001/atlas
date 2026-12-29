"""Pure-function review of Graph.query results for change assessment."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from .graph import MAX_SOURCE_AGE_SECONDS


def assess(result: Any) -> Dict[str, Any]:
    """Assess a Graph.query result dict.

    Returns {"status": "changed"|"unchanged"|"unknown", "reasons": [...]}.
    Fails closed: any missing, malformed, incomplete, stale, or ambiguous
    field yields status "unknown" with a descriptive reason.
    """
    reasons: List[str] = []

    if not isinstance(result, dict):
        return {"status": "unknown", "reasons": ["result is not a dict"]}

    target = result.get("target")
    if not isinstance(target, str) or not target:
        reasons.append("missing or invalid target")

    if result.get("known") is not True:
        reasons.append("target not known in graph")

    direction = result.get("direction")
    if direction not in ("impact", "deps"):
        reasons.append("missing or invalid direction")

    revision = result.get("revision")
    if type(revision) is not int or revision < 1:
        reasons.append("missing or invalid revision")

    for key in ('truncated', 'depth_limited'):
        if result.get(key) is not False:
            reasons.append(key)
    fresh = result.get('freshness')
    if not isinstance(fresh, dict) or any(
        type(fresh.get(k)) is not int or fresh[k] != 0
        for k in ('stale_source_count', 'unknown_age_source_count')
    ) or fresh.get('stale_evidence') != [] or fresh.get('unknown_age_evidence') != []:
        reasons.append('missing or uncertain freshness')
    elif type(fresh.get('max_age_seconds')) is not int or fresh['max_age_seconds'] != MAX_SOURCE_AGE_SECONDS:
        reasons.append('invalid freshness threshold')
    delta = result.get('delta')
    if not isinstance(delta, dict):
        return {'status': 'unknown', 'reasons': reasons + ['missing delta']}
    since = delta.get('since')
    if type(since) is not int or type(revision) is not int or not 1 <= since <= revision:
        reasons.append('invalid revision range')
    if delta.get('complete') is not True or delta.get('issues') != []:
        reasons.append('incomplete comparison')
    if not isinstance(result.get('evidence'), dict):
        reasons.append('missing evidence')

    def hit(row):
        return (isinstance(row, dict) and all(isinstance(row.get(k), str) and row[k] for k in ('id', 'via'))
                and type(row.get('hops')) is int and row['hops'] > 0
                and isinstance(row.get('sources'), list) and bool(row['sources'])
                and all(isinstance(s, str) and s for s in row['sources']))

    for rows in (result.get('hits'), delta.get('added'), delta.get('removed')):
        if not isinstance(rows, list) or not all(map(hit, rows)):
            reasons.append('invalid hits')
    changes = delta.get('changed')
    if not isinstance(changes, list) or not all(
        isinstance(c, dict) and hit(c.get('before')) and hit(c.get('after')) for c in changes
    ):
        reasons.append('invalid changes')
    if reasons:
        return {'status': 'unknown', 'reasons': reasons}
    evidence = result['evidence']
    used = {s for row in result['hits'] for s in row['sources']}
    if set(evidence) != used:
        return {'status': 'unknown', 'reasons': ['inconsistent evidence']}
    for meta in evidence.values():
        if (not isinstance(meta, dict) or type(meta.get('revision')) is not int
                or not 1 <= meta['revision'] <= revision):
            return {'status': 'unknown', 'reasons': ['invalid evidence revision']}
        try:
            datetime.strptime(meta.get('checked_utc'), '%Y-%m-%d %H:%M:%S')
        except (TypeError, ValueError):
            return {'status': 'unknown', 'reasons': ['invalid evidence timestamp']}
    changed = any(delta[k] for k in ('added', 'removed', 'changed'))
    return {'status': 'changed' if changed else 'unchanged', 'reasons': []}
