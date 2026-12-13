"""Compare two completed holdout artifacts without making model calls."""
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import median
from math import ceil

cases = json.loads((Path(__file__).resolve().parents[1] / 'data/journey-holdout.json').read_text())


def summarize(report):
    rows = report['rows']
    expected = {(c['id'], trial) for c in cases for trial in range(1, 4)}
    if report['split'] != 'holdout' or len(rows) != len(expected) or {
            (r['case'], r['trial']) for r in rows} != expected:
        raise ValueError('Expected three unique trials per holdout case')
    scores = Counter(r['case'] for r in rows if r['passed'])
    times = sorted(r['model_ms'] for r in rows if r.get('model_ms') is not None)
    usage = [r['usage'] for r in rows if r.get('usage')]
    print(report['model'], 'correct', sum(scores.values()), 'all three correct',
          sum(n == 3 for n in scores.values()), 'agreement', report['agreement'],
          'exceptions', report['exceptions'])
    if times:
        print('Latency ms (n, median, nearest-rank P95):', len(times), median(times),
              times[ceil(len(times)*.95)-1])
    if len(usage) == len(rows):
        print('Tokens:', sum(u['total_tokens'] for u in usage))
    print('Field mismatches:', dict(Counter(k for r in rows for k in r.get('errors', []))))
    return scores


if __name__ == '__main__':
    a, b = [json.loads(Path(f).read_text()) for f in sys.argv[1:]]
    if a['model'] == b['model'] or any(a[k] != b[k] for k in ('temperature', 'prompt', 'threshold')):
        raise ValueError('Compare different models under matching settings')
    first, second = summarize(a), summarize(b)
    for c in cases:
        i = c['id']
        if min(first[i], second[i]) < 3:
            print(i, first[i], second[i], c['text'])
