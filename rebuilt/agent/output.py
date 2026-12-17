"""Render a plan as one output.csv row and check it against the published contract."""
import csv
import json
from fractions import Fraction as F

HEADER = ['case_id', 'allocations_json', 'unallocated_budget_usd', 'decision_metrics_json', 'creative_recommendations_json',
          'comparisons_json', 'evidence_refs_json', 'rationale']
dump = lambda x: json.dumps(x, ensure_ascii=False, separators=(',', ':'))


def num(x, places=2):
    x = round(float(x), places)
    return int(x) if x == int(x) else x


def scope(o):
    return {'scope_id': o['scope']}


def unit_worth(r, o, plan):
    """Net USD per outcome for this ad: the client's signed contribution for the ad if it gave one, or the value in the request record."""
    if o['ad'] in plan.get('worth', {}):
        return plan['worth'][o['ad']]
    return F(r['outcome_value_usd']) - F(r['incentive_cost_usd'] or 0) if r['outcome_value_usd'] else None


def metrics(r, opts, plan):
    """Both metrics for every eligible option. null marks a result that is not settled, 0 a measured zero.
    A projection is added only where the client chooses between offers with a price, because then the choice rests on it."""
    out, offered = [], any(x['type'] in ('whole_only', 'round_down', 'quoted_option') for x in plan.get('rules', []))
    for o in opts:
        y, a = o['outcome'], o['audits'][r['secondary_metric']]
        if r['objective'] == 'max_confirmed_outcomes':
            primary = dict(name='max_confirmed_outcomes', value=None if y['pending'] else y['count'], unit='count')
        elif r['objective'] == 'net_value':
            worth = unit_worth(r, o, plan)
            net = None if y['pending'] or worth is None else num(y['count'] * worth - o['spend'])
            primary = dict(name='net_value', value=net, unit='USD')
        else:
            primary = dict(name='cost_per_outcome', value=None if y['pending'] or not y['count'] else num(o['spend'] / y['count']), unit='USD')
        primary['status'] = 'pending' if y['pending'] else 'unavailable' if primary['value'] is None else 'confirmed'
        known = not a['pending'] and a['n']
        rate, limit = F(100 * a['bad'], a['n']) if known else None, F(r['secondary_limit_pct'])
        out.append(dict(ad_variant_id=o['ad'], scope=scope(o), spend_usd=num(o['spend']), qualifying_outcomes=None if y['pending'] else y['count'],
                        primary=primary, secondary=dict(
                            name=r['secondary_metric'], value=num(rate) if known else None, unit='percent',
                            numerator=None if a['pending'] else a['bad'], denominator=a['n'],
                            status='confirmed' if known else 'pending' if a['pending'] else 'unavailable',
                            operator=r['secondary_operator'], limit=num(limit),
                            meets_limit=None if not known else bool(rate <= limit if r['secondary_operator'] == '<=' else rate >= limit))))
        ahead = plan.get('forecast', {}).get((o['ad'], o['scope']))
        if offered and ahead:
            out[-1]['projection'] = dict(spend_usd=num(ahead['spend']), qualifying_outcomes=num(ahead['outcomes'], 1), **({} if ahead['net'] is None else {'net_value_usd': num(ahead['net'])}), status='projected')
    return out


def evidence(r, opts, plan=None):
    name = r['secondary_metric'].replace('_', ' ')
    out = [(r['case_id'], f"${num(F(r['budget_usd']))} budget, evidence cutoff {r['as_of']}, {name} {r['secondary_operator']} {num(F(r['secondary_limit_pct']))}%")]
    for s in {o['scope']: o for o in opts}.values():
        out.append((s['scope'], f"Eligible placement in {s['where']}" + (f", spend cap ${num(s['scope_cap'])}" if s['scope_cap'] is not None else '')))
    has_zt = bool(plan and any(x['type'] == 'zero_tolerance' for x in plan.get('rules', ())))
    for o in opts:
        y, a = o['outcome'], o['audits'][r['secondary_metric']]
        for d in o['deliveries']:
            out.append((d['delivery_id'], f"{o['ad']} ran in {o['where']} on {d['delivery_date']} and spent ${num(d['spend_usd'])}"))
        pooled = ' in total across its deliveries' if len(o['deliveries']) > 1 else ''
        out += [(x, f"{o['ad']} in {o['where']}: " + ('qualifying outcomes pending' if y['pending'] else f"{y['count']} qualifying outcomes{pooled}")) for x in y['refs']]
        out += [(x, f"{o['ad']} in {o['where']}: {name} " + (f"pending, expected {a['settles']}" if a['pending'] else f"{a['bad']} of {a['n']}{pooled}")) for x in a['refs']]
        if has_zt:
            for m, ax in sorted(o['audits'].items()):
                if m != r['secondary_metric'] and ax['refs']:
                    mname = m.replace('_', ' ')
                    out += [(x, f"{o['ad']} in {o['where']}: {mname} " + (f"pending, expected {ax['settles']}" if ax['pending'] else f"{ax['bad']} of {ax['n']}{pooled}")) for x in ax['refs']]
        if o['limit']:
            out.append((o['limit']['limit_id'], f"{o['ad']} limited to ${num(o['limit']['max_spend_usd'])} in {o['where']}, effective {o['limit']['effective_on']}"))
    return [dict(source_id=i, detail=d) for i, d in out]


def rationale(r, opts, plan):
    if plan['status'] == 'stopped':
        return 'No spend is recommended. ' + '; '.join(plan['reasons'][:2]) + '. Resolve this before booking.'
    name, by = r['secondary_metric'].replace('_', ' '), {(o['ad'], o['scope']): o for o in opts}
    parts = []
    for k, usd in plan['book'].items():
        o = by[k]
        a = o['audits'][r['secondary_metric']]
        parts.append(f"Book ${num(usd)} on {o['ad']} in {o['where']}: {o['outcome']['count']} qualifying outcomes from ${num(o['spend'])}, {name} "
                     + (f"{num(F(100 * a['bad'], a['n']))}%." if not a['pending'] else 'within the limit even in the worst case.'))
    out = [f"{by[k]['ad']} in {by[k]['where']}: {v}" for k, v in plan['why'].items() if v and k not in plan['book']]
    if plan['status'] == 'tied':
        parts.append('The leading ads tie on the numbers.')
    if out:
        parts.append('Not funded: ' + '; '.join(out[:4]) + '.')
    if not plan['book']:
        parts.insert(0, 'No option clears every check today.')
    elif plan['left']:
        parts.append(f"${num(plan['left'])} stays unallocated because {plan.get('unspent') or 'the remaining caps or checks leave no supported use for it'}.")
    return ' '.join(parts)


def row(r, opts, plan, creative=(), comparisons=(), text=None, sources=()):
    book = plan['book']
    return dict(zip(HEADER, [
        r['case_id'], dump([dict(ad_variant_id=a, scope={'scope_id': s}, allocation_usd=num(v)) for (a, s), v in book.items()]),
        num(F(r['budget_usd']) - sum(book.values())), dump(metrics(r, opts, plan)), dump(list(creative)), dump(list(comparisons)),
        dump(_merge(evidence(r, opts, plan), [*sources, *_behind(creative, comparisons, evidence(r, opts, plan), sources)])), ' '.join((text or rationale(r, opts, plan)).split())]))


def _behind(creative, comparisons, refs, sources):
    """Records that creative advice and test findings rest on, for those not cited yet."""
    cited = {x['source_id'] for x in [*refs, *sources]}
    more = [(x['comparison_id'], 'Completed comparison: ' + x['finding']) for x in comparisons if x['comparison_id']]
    more += [(x['source_id'], f"Behind the advice on {x['element']}: {x['reference']}") for x in creative]
    return [dict(source_id=i, detail=d) for i, d in more if i not in cited]


def _merge(refs, more):
    """Add the records the writer relied on, one entry per record. A record already cited keeps its factual note and gains the new one."""
    out = {}
    for x in [*refs, *more]:
        notes = out.setdefault(x['source_id'], [])
        if x['detail'].strip(' .') not in [n.strip(' .') for n in notes]:
            notes.append(x['detail'])
    return [dict(source_id=i, detail=' '.join(n if n.endswith('.') or n is notes[-1] else n + '.' for n in notes)) for i, notes in out.items()]


def check(rows, requests, options):
    """Independent contract check on the rendered rows. It rereads the JSON and does not reuse the solver."""
    bad = []
    if [x['case_id'] for x in rows] != list(requests):
        bad.append('case IDs do not match the requests in order')
    for x in rows:
        r, c = requests[x['case_id']], x['case_id']
        cells = {k: json.loads(x[k]) for k in HEADER if k.endswith('_json')}
        if any(not isinstance(v, list) or any(not isinstance(e, dict) for e in v) for v in cells.values()) or '\n' in ''.join(map(str, x.values())):
            bad.append(f'{c}: cell shape')
        opts = {(o['ad'], o['scope']): o for o in options[c]}
        spent = {}
        for a in cells['allocations_json']:
            k, v = (a['ad_variant_id'], a['scope']['scope_id']), F(str(a['allocation_usd']))
            if k not in opts or v <= 0 or k in spent:
                bad.append(f'{c}: allocation {k}')
                continue
            spent[k] = v
            if opts[k]['limit'] and v > F(str(opts[k]['limit']['max_spend_usd'])):
                bad.append(f'{c}: ad limit exceeded')
        for s, cap in {o['scope']: o['scope_cap'] for o in opts.values()}.items():
            if cap is not None and sum(v for k, v in spent.items() if k[1] == s) > cap:
                bad.append(f'{c}: scope cap exceeded')
        if abs(F(r['budget_usd']) - sum(spent.values()) - F(str(x['unallocated_budget_usd']))) > F(1, 100) or sum(spent.values()) > F(r['budget_usd']):
            bad.append(f'{c}: budget does not add up')
        refs = {e['source_id'] for e in cells['evidence_refs_json']}
        for k in spent:
            if not {d['delivery_id'] for d in opts[k]['deliveries']} <= refs:
                bad.append(f'{c}: funded delivery not cited')
    return bad


def write(path, rows):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, HEADER, lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
