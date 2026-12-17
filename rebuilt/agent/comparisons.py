"""Numbers behind each completed comparison a request can use. Whether the design supports a causal claim is not decided here."""
from fractions import Fraction as F

from .evidence import options, rows


def completed(r):
    """Comparisons whose deliveries belong to this request and were reported by the cutoff, with pooled results per arm."""
    found = rows("""select t.*, d.ad_id, d.scope_id, s.eligible from ab_tests_db.ab_tests t join delivery_report_db.delivery_report d using(delivery_id)
                    join case_scopes_db.case_scopes s using(scope_id) where s.case_id=? and t.reported_on<=? and d.delivery_date<=?
                    order by t.comparison_id, t.arm_id, d.delivery_id""", r['case_id'], r['as_of'], r['as_of'])
    by_delivery = {}
    for o in options(r, by='delivery'):
        by_delivery[o['deliveries'][0]['delivery_id']] = o
    out = {}
    for x in found:
        arm = out.setdefault(x['comparison_id'], {}).setdefault(x['arm_id'], dict(ads=[], scopes=[], deliveries=[], notes=[], outside=[], spend=F(0), count=0, bad=0, n=0, pending=[], settles={}))
        arm['ads'].append(x['ad_id'])
        arm['scopes'].append(x['scope_id'])
        arm['deliveries'].append(x['delivery_id'])
        arm['notes'].append({k: x[k] for k in ('assignment_method', 'changed_element', 'held_fixed')})
        o = by_delivery.get(x['delivery_id'])
        if o is None:
            arm['outside'].append(x['delivery_id'])       # shown beside the result, never added to it
            continue
        a = o['audits'][r['secondary_metric']]
        arm['spend'] += o['spend']
        arm['count'] += o['outcome']['count']
        arm['bad'] += a['bad']
        arm['n'] += a['n']
        arm['pending'] += ['outcome'] * o['outcome']['pending'] + ['secondary'] * a['pending']
        arm['settles'].update({k: v['settles'] for k, v in (('outcome', o['outcome']), ('secondary', a)) if v['pending'] and v['settles']})
    for arms in out.values():
        for arm in arms.values():
            limit = F(r['secondary_limit_pct'])
            arm['cost'] = arm['spend'] / arm['count'] if arm['count'] and 'outcome' not in arm['pending'] else None
            arm['rate'] = F(100 * arm['bad'], arm['n']) if arm['n'] and 'secondary' not in arm['pending'] else None
            arm['meets'] = None if arm['rate'] is None else bool(arm['rate'] <= limit if r['secondary_operator'] == '<=' else arm['rate'] >= limit)
    return out
