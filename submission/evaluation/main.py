"""Evaluate the agent's plans. It reads the raw tables itself and shares no code with the agent.

python code/evaluation/main.py [--input marketing_requests] [--output output.csv] [--report code/evaluation/evaluation.md]

Each case gets PASS, REVIEW or FAIL on evidence, reasoning and decision. FAIL means a rule of the task is provably broken.
REVIEW means a person should look: the plan differs from a simple independent check, or the agent stopped.
"""
import argparse
from decimal import Decimal as D
import json
import os
import re
import sqlite3
from collections import Counter
from pathlib import Path

if __package__:
    from . import checks, contract
else:
    import checks, contract

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get('AGENT_DATASET') or ROOT / 'dataset')
TABLES = 'case_scopes delivery_report outcome_reports secondary_reports ad_limits ads ab_tests video_segment_metrics'.split()
DASH = 'operational dashboard'


class Data:
    def __init__(self):
        self.db = sqlite3.connect(':memory:', uri=True)
        self.db.row_factory = sqlite3.Row
        self.dates = {}
        self.briefs = {cid for p in (DATA / 'campaign_briefs').glob('*.md')
                       for cid in re.findall(r'Campaign ID\*\*\s*`([^`]+)`', p.read_text(encoding='utf8'))}
        for t in TABLES:
            self.db.execute(f'attach ? as {t}_', ((DATA / f'{t}.sqlite').as_uri() + '?mode=ro',))
        for t, key, date in (('outcome_reports', 'report_id', 'reported_on'), ('secondary_reports', 'report_id', 'reported_on'), ('ad_limits', 'limit_id', 'reported_on'),
                             ('video_segment_metrics', 'segment_report_id', 'reported_on'), ('delivery_report', 'delivery_id', 'delivery_date'), ('ab_tests', 'comparison_id', 'reported_on')):
            self.dates.update({x[0]: x[1] for x in self.q(f'select {key}, {date} from {t}_.{t}')})
        self.sources = {}
        for table, key in (('delivery_report', 'delivery_id'), ('outcome_reports','report_id'),
                           ('secondary_reports','report_id'), ('video_segment_metrics','segment_report_id'),
                           ('ab_tests','comparison_id')):
            join = '' if table == 'delivery_report' else f'join {table}_.{table} src using(delivery_id)'
            field = 'd.delivery_id' if not join else 'src.' + key
            for row in self.q(f'''select {field}, d.delivery_id, d.ad_id, d.scope_id, a.campaign_id, a.ad_source
                                   from delivery_report_.delivery_report d {join} join ads_.ads a using(ad_id)'''):
                self.sources.setdefault(row[0], []).append(tuple(row)[1:])
        self.campaigns = {a[0]: a[1] for a in self.q('select ad_id,campaign_id from ads_.ads')}
        self.limits = {a[0]: a[1] for a in self.q('select limit_id,scope_id from ad_limits_.ad_limits')}
        self.scopes = {x[0] for x in self.q('select scope_id from case_scopes_.case_scopes')}
        self.undated = set(self.campaigns) | self.scopes

    def q(self, sql, *a):
        return self.db.execute(sql, a).fetchall()


def numbers(d, r, ad, scope, delivery_ids=None):
    """Pooled settled results for one ad and scope at the cutoff. None marks a pending result."""
    t, spend, good, bad, seen, refs = r['as_of'], D(0), 0, 0, 0, []
    outcomes, secondary = [], []
    for x in d.q('select * from delivery_report_.delivery_report where ad_id=? and scope_id=? and delivery_date<=?', ad, scope, t):
        if delivery_ids is not None and x['delivery_id'] not in delivery_ids:
            continue
        refs.append(x['delivery_id'])
        # Convert each SQLite amount before pooling. Binary sums can move a half-cent tie.
        spend += D(str(x['spend_usd']))
        y = [v for v in d.q("select * from outcome_reports_.outcome_reports where delivery_id=? and event=? and stage='outcome' and reported_on<=? order by reported_on desc, report_id desc",
                            x['delivery_id'], r['success_event'], t) if DASH not in (v['measurement_definition'] or '').lower()]
        s = d.q('select * from secondary_reports_.secondary_reports where delivery_id=? and metric=? and reported_on<=? order by reported_on desc, report_id desc', x['delivery_id'], r['secondary_metric'], t)
        if y:
            outcomes.append(y[0]['report_id'])
        if s:
            secondary.append(s[0]['report_id'])
        good = None if good is None or not y or y[0]['count'] is None else good + y[0]['count']
        bad = None if bad is None or not s or s[0]['numerator'] is None else bad + s[0]['numerator']
        seen += (s[0]['denominator'] or 0) if s else 0
    return dict(refs=refs, outcomes=outcomes, secondary=secondary, spend=spend, good=good, bad=bad, seen=seen)


def passes(r, n):
    if n['bad'] is None or not n['seen']:
        return None
    lhs, rhs = D(100) * D(str(n['bad'])), D(str(r['secondary_limit_pct'])) * D(str(n['seen']))
    return lhs <= rhs if r['secondary_operator'] == '<=' else lhs >= rhs


def ad_limit(d, r, ad, scope):
    x = d.q('select * from ad_limits_.ad_limits where ad_id=? and scope_id=? and reported_on<=? and effective_on<=? order by effective_on desc, reported_on desc, limit_id desc', ad, scope, r['as_of'], r['as_of'])
    return x[0]['max_spend_usd'] if x else None


def changed(d, one, two, cutoff):
    """Fields that differ between two deliveries and the ads they ran."""
    get = lambda i: d.q('select a.ad_copy, a.cta, a.media_path, d.*, s.* from delivery_report_.delivery_report d join ads_.ads a using(ad_id) join case_scopes_.case_scopes s using(scope_id) where delivery_id=?', i)[0]
    span = lambda i: tuple(d.q('select min(segment_start_ms), max(segment_end_ms) from video_segment_metrics_.video_segment_metrics where delivery_id=? and reported_on<=?', i, cutoff)[0])
    a, b = get(one), get(two)
    fields = ['ad_copy', 'cta', 'media_path', 'delivery_date', 'region', 'audience', 'platform', 'channel', 'os', 'language']
    return [f for f in fields if a[f] != b[f]] + (['playback window'] if span(one) != span(two) else [])


def evaluate(d, r, x, trace):
    try:
        return _evaluate(d, r, x, trace)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, ArithmeticError) as exc:
        why = str(exc) if type(exc) is ValueError and len(str(exc)) < 120 else type(exc).__name__
        return dict(evidence=[('FAIL', 'invalid row or trace: ' + why)], reasoning=[], decision=[])


def _evaluate(d, r, x, trace):
    """Return {'evidence', 'reasoning', 'decision'} with the problems found in each, as (severity, text)."""
    out, t = dict(evidence=[], reasoning=[], decision=[]), r['as_of']
    fail = lambda part, text: out[part].append(('FAIL', text))
    look = lambda part, text: out[part].append(('REVIEW', text))
    book, metrics, creative, tests, refs = contract.parse(x)
    cited = {e['source_id'] for e in refs}
    if not isinstance(trace, dict) or x['case_id'] != r['case_id']:
        raise ValueError('incorrect case or trace')
    checks.trace_checks(r, trace, cited, book, fail, look)
    checks.obligations(r, trace, creative, tests, cited, look, fail)
    if r['campaign_id'] not in d.briefs:
        fail('evidence', 'campaign brief not found')
    scopes = {s['scope_id']: s for s in d.q('select * from case_scopes_.case_scopes where case_id=?', r['case_id'])}
    options = {(v['ad_id'], v['scope_id']) for v in d.q("select distinct d.ad_id, d.scope_id from delivery_report_.delivery_report d join case_scopes_.case_scopes s using(scope_id) join ads_.ads a using(ad_id) "
                                                       "where s.case_id=? and s.eligible=1 and a.ad_source='campaign' and a.campaign_id=? and d.delivery_date<=?", r['case_id'], r['campaign_id'], t)}
    num = {k: numbers(d, r, *k) for k in sorted(options)}

    # Evidence: records exist, were known at the cutoff, and cover what was funded.
    for i in sorted(cited - {r['case_id'], r['campaign_id']}):
        origins = d.sources.get(i, [])
        if origins and all(d.dates[did] > t for did, *_ in origins):
            fail('evidence', f'{i} refers to a delivery after the cutoff')
        if origins and not any(did in r['question'] or (d.dates[did] <= t and
                (scope in scopes or (campaign == r['campaign_id'] and kind == 'peer')))
                for did, ad, scope, campaign, kind in origins):
            look('evidence', f'{i} outside the request scope, verify historical or peer comparison')
        if i in d.campaigns and d.campaigns[i] != r['campaign_id'] and i not in r['question']:
            look('evidence', f'{i} belongs to another campaign')
        if (i in d.limits and d.limits[i] not in scopes) or (i in d.scopes and i not in scopes):
            look('evidence', f'{i} belongs to another request')
        if i in d.dates:
            if d.dates[i] > t:
                fail('evidence', f'{i} was not available at the cutoff')
        elif i not in d.undated:
            fail('evidence', f'{i} does not exist')
    if r['case_id'] not in cited:
        fail('evidence', 'the request is not cited')
    rules = (trace.get('read') or {}).get('rules', [])
    notes = d.q('''select l.reason from ad_limits_.ad_limits l join case_scopes_.case_scopes s using(scope_id)
                   where s.case_id=? and l.reported_on<=? and l.effective_on<=?''', r['case_id'], t, t)
    source = ' '.join((' '.join([r['question'], *(z[0] or '' for z in notes)])).split())
    metric_keys = {(m['ad_variant_id'], m['scope']['scope_id']) for m in metrics}
    for a in book:
        k = a['ad_variant_id'], a['scope']['scope_id']
        if k not in metric_keys:
            fail('reasoning', f'missing funded metrics for {k}')
        if k not in num:
            continue
        n = num[k]
        required = n['outcomes'] + n['secondary']
        if trace.get('run') or len(n['refs']) != len(n['outcomes']) or len(n['refs']) != len(n['secondary']):
            required += n['refs']
        missing = set(required) - cited
        if missing:
            fail('evidence', f'{k} missing contributing records {sorted(missing)}')
        for ref in n['outcomes'] + n['secondary']:
            # Multiple notes for one record are allowed. Check explicit placement
            # identifiers rather than requiring the writer's exact phrasing.
            details = [e['detail'] for e in refs if e['source_id'] == ref]
            linked = [set(re.findall(r'\b(?:ad|scope)_\w+\b', s)) for s in details]
            if linked and all(ids and not ids <= set(k) for ids in linked):
                look('evidence', f'{ref} describes a different placement than {k}')
            if ref in n['secondary'] and n['bad'] is not None:
                pairs = {(int(a), int(b)) for note in details for a,b in re.findall(r'\b(\d+) of (\d+)\b', note)}
                if pairs and (n['bad'], n['seen']) not in pairs:
                    look('evidence', f'{ref} counts differ from the scoped total for {k}')
            for dim in ('region', 'os', 'device'):
                own = scopes[k[1]][dim]
                others = {scopes[s][dim] for ad, s in options if ad == k[0]} - {own, None, ''}
                if own and details and all(own not in note and any(v in note for v in others) for note in details):
                    look('evidence', f'{ref} check {dim} attribution for {k}')
    booked = {(a['ad_variant_id'], a['scope']['scope_id']): a['allocation_usd'] for a in book}
    for m in metrics:
        k = m['ad_variant_id'], m['scope']['scope_id']
        if k not in num:
            look('reasoning', f'metrics reported outside eligible scope {k}')
            continue
        checks.metric(r, k, m, num[k], passes(r, num[k]), rules, source, fail, look)
        checks.projection(m, num[k], booked.get(k), scopes[k[1]]['region'], rules, fail, look)
    if num and not metrics:
        fail('reasoning', 'decision metrics missing for all eligible placements')
    if trace.get('run') and set(num) - metric_keys:
        look('reasoning', 'check missing candidate metrics for ' + str(sorted(set(num) - metric_keys)[:3]))
    known = {}
    for v in d.q('select t.* from ab_tests_.ab_tests t join delivery_report_.delivery_report d using(delivery_id) join case_scopes_.case_scopes s using(scope_id) where s.case_id=? and t.reported_on<=? and d.delivery_date<=? order by t.comparison_id, t.arm_id, d.delivery_id', r['case_id'], t, t):
        known.setdefault(v['comparison_id'], {}).setdefault(v['arm_id'], []).append(v['delivery_id'])
    analyzed = [c['comparison_id'] for c in tests if c['status'] == 'analyzed']
    if len(set(analyzed)) != len(analyzed):
        fail('reasoning', 'duplicate completed comparison')
    arm_notes = []
    for c in tests:
        if c['status'] == 'analyzed':
            arms = known.get(c['comparison_id'])
            if not arms:
                fail('reasoning', f"{c['comparison_id']} is not a completed comparison for this case")
                continue
            if sorted(c['arms']) != sorted(arms):
                fail('reasoning', f"{c['comparison_id']} arms do not match the record")
            if c['comparison_id'] not in cited:
                look('evidence', 'completed comparison missing its source ID')
            for arm, ids in sorted(arms.items()):
                # Pool only within one recorded arm. Never include an unrelated
                # delivery of the same ad/scope when reconstructing arm results.
                groups = {tuple(d.q('select ad_id, scope_id from delivery_report_.delivery_report where delivery_id=?', i)[0]) for i in ids}
                pieces = [numbers(d, r, *k, ids) for k in sorted(groups)]
                if len(ids) > 1 and not all(i in c['finding'] or i in cited for i in ids):
                    look('evidence', f'{arm} does not identify all contributing deliveries')
                if not groups <= options or any(p['good'] is None or passes(r, p) is None for p in pieces):
                    look('reasoning', f'check pending or ineligible results for {arm}')
                else:
                    good = sum(p['good'] for p in pieces)
                    spend = sum(p['spend'] for p in pieces)
                    bad, seen = sum(p['bad'] for p in pieces), sum(p['seen'] for p in pieces)
                    arm_notes.append(f'{arm} {good} outcomes on ${spend:g}, protected {bad}/{seen}')
            if len(arms) == 2:
                diff = changed(d, *[v[0] for v in arms.values()], t)
                if len(c['varied']) < len(diff):
                    look('reasoning', f"{c['comparison_id']} verify differences {diff}")
            if not re.search(r'\d', c['finding']):
                look('reasoning', 'completed comparison lacks quantified arm results')
        else:
            if len(c['varied']) != 1:
                look('reasoning', 'a proposed test changes more than one thing')
            if not re.search(rf"(?<![\d.]){float(r['secondary_limit_pct']):g}\s*%", c['decision_rule']):
                look('reasoning', 'the decision rule leaves out the secondary limit')
            checks.prices(c, trace, float(x['unallocated_budget_usd']), fail, look)
    for c in sorted(set(known) - set(analyzed)):
        look('reasoning', f'completed comparison {c} is not reported')
    for c in creative:
        if c['ad_variant_id'] and c['ad_variant_id'] not in {k[0] for k in options}:
            look('reasoning', f"creative advice is about {c['ad_variant_id']}, which is not an option here")

    # Decision: eligibility, limits and arithmetic, then a simple search for a better use of the money.
    spent = {}
    offers = [q for q in rules if q['type'] == 'quoted_option']
    selected = []
    for a in book:
        k, v = (a['ad_variant_id'], a['scope']['scope_id']), a['allocation_usd']
        if k not in options:
            fail('decision', f'{k} is not an eligible client placement')
            continue
        spent[k] = spent.get(k, 0) + v
        cap = ad_limit(d, r, *k)
        if cap is not None and v > cap + .005:
            fail('decision', f'{k[0]} exceeds its ${cap:g} limit')
        if offers:
            matches = [q for q in offers if q['ad'] == k[0] and q['market'] == scopes[k[1]]['region']
                       and checks.close(v, q['amount'])]
            if not matches:
                fail('decision', f'{k} not purchased at an offered amount')
            elif len(matches) > 1:
                look('decision', f'{k} ambiguous offer attribution')
            else:
                selected.append(matches[0])
            continue
        if num[k]['good'] is None or not num[k]['good']:
            fail('decision', f'{k[0]} is funded without a settled qualifying outcome')
        ok = passes(r, num[k])
        if any(num[k]['seen'] and num[k]['bad'] is not None and
               (D(100 * num[k]['bad']) > D(str(q['percent'])) * num[k]['seen']
                if r['secondary_operator'] == '<=' else D(100 * num[k]['bad']) < D(str(q['percent'])) * num[k]['seen'])
               for q in rules if q['type'] == 'rate_each_market'):
            fail('decision', f'{k} violates its per-market limit')
        if ok is False:
            fail('decision', f'{k[0]} is funded but misses the secondary limit')
        if ok is None:
            look('decision', f'{k[0]} is funded while its secondary result is pending')
    if selected:
        bundles = {q['text'] for q in selected}
        if any(q['text'] in bundles and q not in selected for q in offers):
            fail('decision', 'partial purchase of a quoted bundle')
        if len(bundles) > 1 and any(q['type'] == 'one_option' for q in rules):
            fail('decision', 'multiple quoted offers purchased where only one is allowed')
        pooled = dict(bad=sum(q['bad'] for q in selected), seen=sum(q['reviewed'] for q in selected))
        if not passes(r, pooled):
            fail('decision', 'quoted purchase does not clear the protected limit')
        look('decision', 'verify signed offer terms and permission to pool across placements')
    for s, v in scopes.items():
        if v['max_spend_usd'] is not None and sum(u for k, u in spent.items() if k[1] == s) > v['max_spend_usd'] + .005:
            fail('decision', f'{s} exceeds its cap')
    left = float(r['budget_usd']) - sum(spent.values())
    exact = sum(D(str(a['allocation_usd'])) for a in book)
    if D(r['budget_usd']) - exact != D(str(x['unallocated_budget_usd'])):
        fail('decision', 'the budget does not add up')
    if trace.get('status') == 'stopped':
        look('decision', 'the agent stopped: ' + '; '.join(trace.get('stopped_because') or [])[:160])
    get = lambda kind: [q for q in rules if q['type'] == kind]
    market = lambda k: scopes[k[1]]['region']
    blocked = {a for a, v in (trace.get('creative_check') or {}).items() if any(q['verdict'] != 'meets' for q in v)}
    off = lambda k: k[0] in blocked or any(q['ad'] == k[0] and q.get('market') in (None, market(k)) for q in get('exclude'))
    for a in sorted({k[0] for k in spent if k in options and off(k)}):
        fail('decision', f'{a} is funded although the request or the creative check rules it out')
    pools = [(q['amount'], lambda k, m=q['market']: market(k) == m, q['market']) for q in get('market_cap')] \
        + [(q['amount'], lambda k, a=q['ad']: k[0] == a, q['ad']) for q in get('ad_cap')] + [(q['amount'], lambda k, a=q['ads']: k[0] in a, 'the shared cap') for q in get('shared_cap')]
    for cap, covers, name in pools:
        if sum(u for k, u in spent.items() if covers(k)) > cap + .005:
            fail('decision', f'spending on {name} exceeds a stated ${cap:g} limit')
    if get('one_option') and len(spent) > 1 and not get('quoted_option'):
        fail('decision', 'more than one ad is funded where the request allows one')
    for q in get('one_of'):
        if len({k[0] for k in spent} & set(q['ads'])) > 1:
            fail('decision', 'ads that exclude each other are both funded')
    for q in get('one_in_market'):
        if sum(market(k) == q['market'] for k in spent) > 1:
            fail('decision', f"more than one ad is funded in {q['market']}")
    searchable = {'market_cap', 'ad_cap', 'shared_cap', 'exclude', 'creative_condition', 'test_price'}
    if {q['type'] for q in rules} <= searchable and trace.get('status') != 'stopped' and (r['objective'] != 'net_value' or r.get('outcome_value_usd')):
        worth = D(r['outcome_value_usd']) - D(r['incentive_cost_usd'] or 0) if r['objective'] == 'net_value' and r['outcome_value_usd'] else None

        def room(k):
            """What could still go to one placement under its own, its market's and the request's limits."""
            cap, top = ad_limit(d, r, *k), scopes[k[1]]['max_spend_usd']
            out = [] if cap is None else [cap - spent.get(k, 0)]
            out += [] if top is None else [top - sum(u for j, u in spent.items() if j[1] == k[1])]
            return out + [c - sum(u for j, u in spent.items() if covers(j)) for c, covers, _ in pools if covers(k)]

        good = [k for k in sorted(options) if num[k]['spend'] and num[k]['good'] and passes(r, num[k]) and not off(k) and (worth is None or num[k]['good'] * worth > num[k]['spend'])]
        rate = lambda k: num[k]['good'] / num[k]['spend']
        for k in good:
            if min(room(k) + [left]) > .5:
                look('decision', f'${min(room(k) + [left]):.0f} could still go to {k[0]}, which clears every check')
            # Moving money from a weaker ad frees any limit the two share.
            for j in list(spent):
                if j in num and j != k and num[j]['spend'] and num[j]['good'] and rate(k) > rate(j) + D('1e-9'):
                    kept = spent.pop(j)
                    free = min(room(k) + [kept])
                    spent[j] = kept
                    if free > .5:
                        look('decision', f'{k[0]} earns more per dollar than funded {j[0]}')
                        break
    elif trace.get('status') != 'stopped' and left > .5 and len(spent) < sum(bool(num[k]['good']) and bool(passes(r, num[k])) for k in options):
        look('decision', 'money is left because of a stated rule: ' + '; '.join(str(q.get('quote')) for q in rules if q['type'] not in searchable)[:200])
    if get('min_outcomes'):
        minimum = max(q['count'] for q in get('min_outcomes'))
        for k in spent:
            if (num[k]['good'] or 0) < minimum:
                fail('decision', f'{k} below confirmed outcome minimum')
    if not x['rationale'].strip():
        fail('reasoning', 'there is no rationale')
    out['evidence'].append(('INFO', f"{r['campaign_id']} through {t}, {len(cited)} sources"))
    out['reasoning'].append(('INFO', f"{r['objective']}, {len(metrics)} metric rows, {r['secondary_metric']} {r['secondary_operator']} {r['secondary_limit_pct']}%"))
    out['reasoning'].extend(('INFO', a) for a in arm_notes)
    out['decision'].append(('INFO', f"{len(spent)} placements, ${exact} booked, ${x['unallocated_budget_usd']} left"))
    return out


def verdict(found):
    kinds = {k for part in found.values() for k, _ in part if k != 'INFO'}
    return 'FAIL' if 'FAIL' in kinds else 'REVIEW' if kinds else 'PASS'


read = contract.read


def run(name, output, traces=None):
    reqs, rows = read(DATA / f'{name}.csv'), read(output, output=True)
    path = Path(traces) if traces else Path(output).with_suffix('.trace.json')
    log = contract.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    return evaluate_rows(reqs, rows, log)


def evaluate_rows(reqs, rows, log):
    """Check the supplied rows against an independently selected request set."""
    contract.require(isinstance(log, dict), 'trace must be a case mapping')
    contract.require(not set(log) - set(reqs), 'unexpected trace IDs')
    missing = [c for c in reqs if c not in rows]
    d, found = Data(), {}
    try:
        for c, r in reqs.items():
            if c not in rows:
                continue
            trace = log.get(c)
            result = evaluate(d, r, rows[c], trace or {})
            if not isinstance(trace, dict) or trace.get('case_id') != c or not trace.get('status') or not isinstance(trace.get('read'), dict):
                result['evidence'].append(('FAIL', 'missing, incomplete or mismatched case trace'))
            found[c] = result
    finally:
        d.db.close()
    return found, missing, sorted(set(rows) - set(reqs))


def report(found, missing, extra):
    total = Counter(verdict(f) for f in found.values())
    total['FAIL'] += len(missing)
    out = ['# Evaluation', '', f"{len(found)+len(missing)} requests, {total['PASS']} pass, {total['REVIEW']} need review, {total['FAIL']} fail. Missing rows {len(missing)}. Unknown rows {len(extra)}.", '',
           'PASS means no issue detected by the automated checks. REVIEW requires judgment. FAIL indicates a contract or evidence error.',
           'Figures and eligibility are recomputed from cutoff records. The case ID links to the scored trace. Reader rules and test terms are checked inputs. Free-form explanations and creative or causal claims still require human review.', '',
           '| Case | Verdict | Evidence | Reasoning | Decision | Notes |', '| --- | --- | --- | --- | --- | --- |']
    for c, f in found.items():
        marks = [verdict({'x': f[p]}) for p in ('evidence', 'reasoning', 'decision')]
        notes = ' · '.join(dict.fromkeys(t for kind in ('FAIL','REVIEW','INFO') for p in f.values() for h,t in p if h == kind))
        notes = ' '.join(notes.split()).replace('|', '/').replace('<', '&lt;')
        out.append(f"| {c} | {verdict(f)} | {' | '.join(marks)} | {notes} |")
    return '\n'.join(out + [f'| {c} | FAIL | FAIL | REVIEW | REVIEW | missing output row |' for c in missing]) + '\n', total


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--input', default='marketing_requests')
    p.add_argument('--output', default=str(ROOT / 'output.csv'))
    p.add_argument('--traces')
    p.add_argument('--report', default=str(Path(__file__).with_name('evaluation.md')))
    a = p.parse_args()
    text, total = report(*run(a.input, a.output, a.traces))
    Path(a.report).write_text(text, encoding='utf-8', newline='\n')
    print(dict(total))
