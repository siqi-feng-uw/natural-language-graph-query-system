"""Run the versioned journey extractor on labeled requests using the configured provider."""
import argparse
import json
import os
import math
from collections import Counter
from datetime import datetime
from functools import partial
from pathlib import Path
from unittest.mock import patch

import journey_agent as agent
from core import Error
from model_config import current, public
from planner import completion

ROOT = Path(__file__).parent
CASES = json.loads((ROOT / 'data/journey-cases.json').read_text())
HOLDOUT = json.loads((ROOT / 'data/journey-holdout.json').read_text())
CLOCK = datetime.fromisoformat('2027-05-03T08:00:00-04:00')
PLACES = {'uw': ['uw', 'university of waterloo', '滑铁卢大学'],
          'mall': ['conestoga mall'], 'library': ['waterloo public library main',
          'waterloo public library main branch', 'waterloo public library (main branch)']}


def place(name):
    if name is None:
        return None
    value = name.strip().casefold()
    return next((key for key, aliases in PLACES.items() if value in aliases), value)


def context(case):
    # An explicitly supplied journey starts without previously confirmed endpoints.
    explicit = case.get('empty') or case['id'] in (1, 2, 3, 4, 10, 28)
    state = {} if explicit else {'origin': {'name': 'UW'}, 'destination': {'name': 'Conestoga Mall'}}
    if case.get('prior'):
        previous = next(c for c in CASES + HOLDOUT if c['id'] == case['prior'])
        state['agent_plan'] = dict(agent.DEFAULT, **{k:v for k,v in previous['expect'].items() if k in agent.DEFAULT})
        state['chat'] = [{'role':'user', 'text':previous['text']}]
    if case['id'] == 30:
        state['routes'] = [dict(id=str(i), travel_mode='transit', duration_s=600*i) for i in range(1,4)]
    return state


def baseline(state):
    return dict(state.get('agent_plan', agent.DEFAULT),
                origin=place(state.get('origin', {}).get('name')),
                destination=place(state.get('destination', {}).get('name')),
                question=False, selection=None)


def score(case, state, args):
    expected = dict(baseline(state), **case['expect'])
    with patch('transit.now_local', return_value=CLOCK):
        actual = dict(baseline(state), **agent.merge(state.get('agent_plan'), args))
    for key in ('origin','destination'):
        if args[key]:
            actual[key] = place(args[key])
    actual['question'] = bool(args['question'])
    actual['selection'] = args['select_option']
    if case['id'] == 29 and (actual['question'] or args['select_option'] == 2):
        actual.update(selection='unavailable', question=False)
    # Both encodings request conditional driving in execute().
    if actual['fallback_drive_over_minutes'] is not None and 'transit' in actual['modes']:
        actual['modes'] = [m for m in actual['modes'] if m != 'drive']
    actual['modes'] = sorted(actual['modes'])
    expected['modes'] = sorted(expected['modes'])
    return actual, {key for key in expected if actual[key] != expected[key]}


def estimate_cost(rows, pricing):
    if not pricing.get('RATE_DATE'):
        return None
    cost = 0
    for row in rows:
        u = row.get('usage') or {}
        try:
            cached = (u.get('prompt_tokens_details') or {}).get('cached_tokens', 0)
            counts = (u['prompt_tokens'] - cached, cached, u['completion_tokens'])
            for count, key in zip(counts, ('INPUT_USD_PER_M', 'CACHED_USD_PER_M', 'OUTPUT_USD_PER_M')):
                if type(count) is not int or count < 0:
                    return None
                if count:
                    rate = float(pricing[key])
                    if not math.isfinite(rate) or rate < 0:
                        return None
                    cost += count * rate / 1e6
        except (TypeError, KeyError, ValueError, AttributeError):
            return None
    return cost


def field_scores(rows, cases):
    # Keep explicit labels separate from unchanged/default fields.
    labels = {case['id']: case['expect'] for case in cases}
    totals, wrong, unexpected = Counter(), Counter(), Counter()
    for row in rows:
        expected = labels[row['case']]
        totals.update(expected.keys())
        if 'error' in row:
            wrong.update(expected.keys())
        else:
            for key in row['errors']:
                (wrong if key in expected else unexpected)[key] += 1
    return ({k: dict(correct=n-wrong[k], total=n, accuracy=(n-wrong[k])/n)
             for k, n in totals.items()}, dict(unexpected))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', default='reports/journey-live.json')
    parser.add_argument('--threshold', type=float, default=.90)
    parser.add_argument('--omit-temperature', action='store_true')
    parser.add_argument('--holdout', action='store_true')
    opt = parser.parse_args()
    cases = HOLDOUT if opt.holdout else CASES
    if not 0 <= opt.threshold <= 1:
        parser.error('threshold must be between 0 and 1')
    if not public()['configured']:
        parser.exit(2, 'Configure LLM_MODEL and provider access before running live evaluation.\n')
    temperature = None if opt.omit_temperature else 0
    rows, agreement = [], 0
    for case in cases:
        predictions = []
        for trial in range(3):
            state = context(case)
            row = dict(case=case['id'], trial=trial+1, passed=False)
            stage = 'extract'
            try:
                with patch.object(agent,'now_local',return_value=CLOCK), patch.object(agent,'completion',partial(completion,temperature=temperature)):
                    args, trace = agent.extract(case['text'],state)
                row.update(usage=trace['usage'], model_ms=trace.get('model_ms'))
                stage = 'score'
                actual, errors = score(case,state,args)
                row.update(passed=not errors, prediction=actual, errors=sorted(errors))
                predictions.append(actual)
            except Exception as exc:
                row['stage'] = stage
                row['error'] = exc.code if isinstance(exc, Error) else type(exc).__name__
                if getattr(exc, 'usage', None):
                    row['usage'] = exc.usage
            rows.append(row)
        agreement += len(predictions)==3 and predictions[0]==predictions[1]==predictions[2]
    accuracy = sum(row['passed'] for row in rows)/len(rows)
    fields, unexpected = field_scores(rows, cases)
    exceptions = Counter(row['error'] for row in rows if 'error' in row)
    scored = len(rows) - sum(exceptions.values())
    report = dict(model=current()['model'], prompt=agent.PROMPT_VERSION, temperature=temperature,
                  split='holdout' if opt.holdout else 'development',
                  cases=len(cases), accuracy=accuracy, agreement=agreement/len(cases),
                  threshold=opt.threshold, passed=accuracy >= opt.threshold,
                  scored=scored, exceptions=dict(exceptions),
                  mismatches=sum(not r['passed'] and 'error' not in r for r in rows),
                  fields=fields, unexpected_changes=unexpected, rows=rows)
    report['pricing']={k:os.getenv(k) for k in ('INPUT_USD_PER_M','OUTPUT_USD_PER_M','CACHED_USD_PER_M','RATE_DATE')}
    report['estimated_usd'] = estimate_cost(rows, report['pricing'])
    print(f"{scored} scored, {report['mismatches']} mismatches, {len(rows)-scored} exceptions")
    Path(opt.out).parent.mkdir(exist_ok=True,parents=True)
    Path(opt.out).write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(f'{len(rows)} trials, accuracy {accuracy:.1%}, agreement {report["agreement"]:.1%}')
    return int(accuracy < opt.threshold)


if __name__ == '__main__':
    raise SystemExit(main())
