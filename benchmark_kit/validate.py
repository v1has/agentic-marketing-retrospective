"""Check the format of a benchmark folder and freeze it. It needs only Python and judges no content.
  python validate.py calibration
  python validate.py held_out --freeze        also prints the hash of the set"""
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

COLUMNS = {
    'case_scopes': 'scope_id case_id country region audience platform channel device os language age_band eligible max_spend_usd',
    'ads': 'ad_id campaign_id ad_copy cta media_path ad_source brand',
    'delivery_report': 'delivery_id scope_id delivery_date impressions clicks interactions video_starts spend_usd ad_id',
    'outcome_reports': 'report_id delivery_id event stage count reported_on settles_on measurement_definition',
    'secondary_reports': 'report_id delivery_id metric numerator denominator window_days reported_on settles_on',
    'ad_limits': 'limit_id scope_id ad_id max_spend_usd remaining_capacity effective_on reported_on reason',
    'ab_tests': 'comparison_id arm_id delivery_id assignment_method changed_element held_fixed reported_on',
    'video_segment_metrics': ''}
KEYS = dict(case_scopes='scope_id', ads='ad_id', delivery_report='delivery_id', outcome_reports='report_id', secondary_reports='report_id', ad_limits='limit_id')
REQUEST = 'case_id campaign_id question as_of decision_deadline budget_usd objective success_event outcome_value_usd incentive_cost_usd secondary_metric secondary_operator secondary_limit_pct'.split()
ANSWER = 'case_id allocations_json unallocated_budget_usd decision_metrics_json creative_recommendations_json comparisons_json evidence_refs_json rationale'.split()
LABEL = {'verdict', 'open_because', 'best_booking', 'requirements', 'defects', 'open_points', 'why'}
CATEGORIES = set('contract constraints requirements objective sizing audit creative temporal authority provenance attribution numerical contradiction causal experiment uncertainty optimality completeness'.split())
FIELDS = dict(one_option='', one_in_market='market', one_of='ads', whole_only='', exclude='ad', ad_cap='ad amount', market_cap='market amount', shared_cap='ads amount', min_outcomes='count', rate_each_market='percent', protected_rate='percent',
              assume_worst='count', creative_condition='text', zero_tolerance='', unit_value='ad amount', deduct_incentive='amount', round_down='', objective='name', fill_room='', fund_markets='markets', spend_exactly='amount', least_spend='',
              test_price='per_arm setup', test_deadline='by', answer='text', other='text')
SIZES = dict(development=(20, 8), calibration=(40, 15), held_out=(60, 25))


def check(x):
    """Yield what is wrong with the form of one case."""
    need = {'case_id', 'cluster', 'family', 'request', 'brief', 'records', 'answer', 'label'}
    if not need <= x.keys():
        yield f'missing {sorted(need - x.keys())}'
        return
    r, t, a, label = x['request'], x['records'], x['answer'], x['label']
    if x['case_id'] != 'case_1' or r.get('case_id') != 'case_1' or a.get('case_id') != 'case_1':
        yield 'every case_id must be case_1'
    if sorted(r) != sorted(REQUEST) or not all(isinstance(v, str) for v in r.values()):
        yield 'request needs exactly the listed fields, all as strings'
        return
    for k in ('as_of', 'decision_deadline'):
        if not re.fullmatch(r'\d{4}-\d\d-\d\d', r[k]):
            yield f'{k} is not a date'
    if r['objective'] not in ('cost_per_outcome', 'max_confirmed_outcomes', 'net_value') or r['secondary_operator'] not in ('<=', '>='):
        yield 'unknown objective or operator'
    if set(t) - set(COLUMNS):
        yield f'unknown tables {sorted(set(t) - set(COLUMNS))}'
    ids = Counter()
    for name, columns in COLUMNS.items():
        for row in t.get(name, ()):
            if sorted(row) != sorted(columns.split()):
                yield f'{name} has other columns than listed'
                return
            if name in KEYS:
                ids[row[KEYS[name]]] += 1
    yield from (f'{k} is used {n} times' for k, n in ids.items() if n > 1)
    known = set(ids) | {row['comparison_id'] for row in t.get('ab_tests', ())} | {'case_1', 'answer'}
    for name, rows in t.items():
        for row in rows:
            yield from (f"{name} refers to unknown {row[k]}" for k in ('scope_id', 'ad_id', 'delivery_id') if k in row and row[k] not in known)
    if sorted(a) != sorted(ANSWER) or not all(isinstance(a[k], list) for k in ANSWER if k.endswith('_json')) or not isinstance(a.get('rationale'), str) or not isinstance(a.get('unallocated_budget_usd'), str):
        yield 'answer needs exactly the listed fields, with lists as JSON lists'
        return
    for m in a['decision_metrics_json']:
        if not all(k in m for k in ('ad_variant_id', 'scope', 'primary', 'secondary')) or not all(k in m['primary'] for k in ('name', 'value', 'unit', 'status')) \
                or not all(k in m['secondary'] for k in ('name', 'value', 'unit', 'status', 'operator', 'limit', 'meets_limit')):
            yield 'a decision metric lacks fields, see the example'
    texts = {'case_1': r['question'], **{row['limit_id']: row['reason'] or '' for row in t.get('ad_limits', ())}}
    written = json.dumps(a, ensure_ascii=False)
    if not LABEL <= label.keys():
        yield f'label lacks {sorted(LABEL - label.keys())}'
        return
    if label['verdict'] not in ('PASS', 'FAIL', 'PARTIAL', 'UNKNOWN') or (label['verdict'] == 'UNKNOWN') != (label['open_because'] in ('ambiguous', 'insufficient')):
        yield 'verdict and open_because do not fit'
    if label['verdict'] in ('FAIL', 'PARTIAL') and not any(d.get('severity') in ('critical', 'major') for d in label['defects']):
        yield 'a defective case needs a critical or major defect'
    if label['verdict'] == 'PASS' and any(d.get('severity') != 'minor' for d in label['defects']):
        yield 'a correct case can have minor defects only'
    if label['verdict'] == 'UNKNOWN' and not label['open_points']:
        yield 'an open case needs open_points'
    for d in label['defects']:
        if not {'category', 'severity', 'location', 'quote', 'evidence', 'explanation'} <= d.keys() or d['category'] not in CATEGORIES or d['severity'] not in ('critical', 'major', 'minor'):
            yield 'a defect lacks fields or has an unknown category or severity'
            continue
        if d['quote'] and json.dumps(d['quote'], ensure_ascii=False)[1:-1] not in written:
            yield f"the answer does not contain: {d['quote']}"
        yield from (f'a defect names unknown evidence {e}' for e in d['evidence'] if e not in known)
        if not d['evidence']:
            yield 'a defect needs evidence'
    for p in label['open_points']:
        if p.get('quote') and p['quote'] not in r['question'] and p['quote'] not in a['rationale'] and not any(p['quote'] in v for v in texts.values()):
            yield f"neither request nor answer contains: {p['quote']}"
    for q in label['requirements']:
        if q.get('type') not in FIELDS or not set(FIELDS[q['type']].split()) <= q.get('fields', {}).keys():
            yield f"requirement {q.get('type')} is unknown or lacks fields"
            continue
        if not q.get('quotes'):
            yield f"requirement {q['type']} has no quotation"
        yield from (f"not in {y.get('source')}: {y.get('text')}" for y in q.get('quotes', ()) if not y.get('text') or y['text'] not in texts.get(y.get('source'), ''))
    if len(label['why']) < 20:
        yield 'why needs the calculation'


def digest(files):
    """Line endings do not count, so a Git checkout on Windows gives the same hash."""
    h = hashlib.sha256()
    for p in files:
        h.update(p.name.encode() + b'\0' + p.read_bytes().replace(b'\r\n', b'\n') + b'\0')
    return h.hexdigest()


def main(argv):
    if not argv:
        print(__doc__)
        return 1
    folder, errors, cases = Path(argv[0]), 0, {}
    files = sorted(folder.glob('*.json'))
    for p in files:
        try:
            cases[p.name] = json.loads(p.read_text(encoding='utf-8'))
            wrong = list(check(cases[p.name]))
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            wrong = [f'cannot be read: {type(e).__name__} {e}']
        errors += len(wrong)
        for w in wrong:
            print(f'{p.name}: {w}')
    clusters = Counter(x.get('cluster') for x in cases.values())
    repeated = [s for s, n in Counter(d['quote'] for x in cases.values() for d in (x.get('label') or {}).get('defects', ()) if d.get('quote')).items() if n > 1]
    print(f"{len(files)} cases, {len(clusters)} clusters, labels {dict(Counter((x.get('label') or {}).get('verdict') for x in cases.values()))}, {errors} errors")
    for other in folder.parent.iterdir():
        if other.is_dir() and other.name in SIZES and other.name != folder.name:
            shared = set(clusters) & {json.loads(p.read_text(encoding='utf-8')).get('cluster') for p in other.glob('*.json')}
            if shared:
                print(f'clusters also in {other.name}: {sorted(shared)}')
                errors += 1
    if repeated:
        print('defective sentences used twice:', repeated)
        errors += 1
    if folder.name in SIZES:
        n, least = SIZES[folder.name]
        if len(files) != n or len(clusters) < least or max(clusters.values(), default=0) > 4:
            print(f'{folder.name} needs {n} cases, at least {least} clusters and at most 4 cases in one')
            errors += 1
    if errors:
        return 1
    if '--freeze' in argv:
        print('sha256', digest(files))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
