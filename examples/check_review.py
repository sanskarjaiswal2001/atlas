#!/usr/bin/env python3
"""Standalone CLI: reads a JSON review result on stdin, calls assess, emits JSON.

Exit codes: 0 = unchanged, 1 = changed, 2 = unknown or malformed input.
"""

import json
import math
import sys

from atlas_context.review import assess

MAX_INPUT_BYTES = 1 << 20  # 1 MiB


def _reject_duplicates(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate key: {key!r}")
        obj[key] = value
    return obj


def _reject_nonfinite(value):
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("non-finite number encountered")
    if isinstance(value, dict):
        for v in value.values():
            _reject_nonfinite(v)
    elif isinstance(value, list):
        for v in value:
            _reject_nonfinite(v)


def main():
    try:
        data = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
        if len(data) > MAX_INPUT_BYTES:
            raise ValueError('oversize input')
        result = json.loads(data.decode('utf-8'), object_pairs_hook=_reject_duplicates)
        _reject_nonfinite(result)
        if not isinstance(result, dict):
            raise ValueError('expected object')
        report = assess(result)
        report.update(revision=result.get('revision'), delta=result.get('delta'))
        output = json.dumps(report, allow_nan=False)
    except (OSError, ValueError, RecursionError):
        print(json.dumps(dict(status='unknown', reasons=['invalid input'], revision=None, delta=None)))
        return 2
    print(output)
    return {'unchanged': 0, 'changed': 1, 'unknown': 2}[report['status']]


if __name__ == '__main__':
    sys.exit(main())
