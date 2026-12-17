"""Cross-check client obligations and facts. Language cues can request review, never authorize a booking."""
import math
import re
from datetime import date, timedelta
from decimal import Decimal as D


def close(value, target):
    if value is None or target is None:
        return value is target
    return abs(D(str(value)) - D(str(target))) <= D('0.005')


def trace_checks(r, trace, cited, book, fail, look):
    if trace.get('case_id', r['case_id']) != r['case_id']:
        fail('evidence', 'trace belongs to a different request')
    if trace.get('incomplete'):
        steps = sorted({x.get('step', '?') for x in trace['incomplete']})
        fail('decision', 'incomplete processing at ' + ', '.join(steps))
    if trace.get('run'):
        if trace.get('written_by') not in ('model', 'code') or trace.get('status') not in ('ok','tied','stopped'):
            fail('evidence', 'invalid trace status or author')
        if not trace.get('calls') or not isinstance(trace.get('incomplete'), list):
            fail('evidence', 'missing call history or completion record')
        inventory = trace.get('citable')
        if not isinstance(inventory, list) or not inventory or any(not isinstance(x, str) for x in inventory):
            fail('evidence', 'missing or invalid retrieved source inventory')
            inventory = []
        if r['campaign_id'] not in inventory:
            look('evidence', 'campaign brief retrieval not recorded')
        missing = cited - set(inventory)
        if missing:
            look('evidence', 'cited outside retrieved records: ' + ', '.join(sorted(missing)[:3]))
    if trace.get('slot_fault'):
        look('reasoning', 'test terms could not be read reliably')
    faults = trace.get('draft_faults') or []
    if (faults and faults[-1]) or trace.get('written_by') == 'code':
        look('reasoning', 'check missing client deliverables after writer fallback or rejected draft')
    read = trace.get('read') or {}
    if (trace.get('status') == 'stopped' or read.get('stop')) and book:
        fail('decision', 'a stopped request contains a booking')
    for ad, checks in (trace.get('creative_check') or {}).items():
        if any(x.get('verdict') == 'unclear' or not x.get('evidence') for x in checks):
            look('evidence', f'{ad} creative gate needs supporting evidence')
    for rule in read.get('rules', []):
        if rule.get('type') == 'creative_condition' and not trace.get('creative_check') and not read.get('stop'):
            look('evidence', 'creative condition lacks a recorded check')


def primary(r, ad, n, rules, source, look):
    good = n['good']
    name = r['objective']
    if name == 'cost_per_outcome':
        return D(str(n['spend'])) / good if good else None
    if name == 'max_confirmed_outcomes':
        return good
    if name != 'net_value':
        raise ValueError('unsupported objective')
    value = r.get('outcome_value_usd')
    incentive = r.get('incentive_cost_usd') or 0
    # A quoted rule is an input to the check, not independent proof of attribution.
    for kind in ('unit_value', 'deduct_incentive'):
        terms = [q for q in rules if q['type'] == kind and (kind != 'unit_value' or q.get('ad') == ad)]
        if not terms:
            continue
        if len({q['amount'] for q in terms}) > 1:
            look('reasoning', f'conflicting {kind} terms for {ad}')
            return None
        term = terms[0]
        quote = ' '.join((term.get('quote') or '').split())
        amounts = {D(x) for x in re.findall(r'\d+(?:\.\d+)?', quote.replace(',', ''))}
        if not quote or quote not in source or D(str(term['amount'])) not in amounts:
            look('evidence', f'verify {kind} source and attribution for {ad}')
        if kind == 'unit_value':
            if value and D(value) != D(str(term['amount'])):
                look('reasoning', f'check value override for {ad}')
            value = term['amount']
        else:
            incentive = term['amount']
    if value in ('', None):
        look('reasoning', f'no independently checkable unit value for {ad}')
        return None
    if good is not None:
        return good * (D(str(value)) - D(str(incentive))) - D(str(n['spend']))


def metric(r, key, m, n, meets, rules, source, fail, look):
    ad, scope = key
    label = f'{ad}/{scope}'
    p, s = m['primary'], m['secondary']
    expected = primary(r, ad, n, rules, source, look)
    unit = 'count' if r['objective'] == 'max_confirmed_outcomes' else 'USD'
    status = 'pending' if n['good'] is None else 'unavailable' if expected is None else 'confirmed'
    if p['name'] != r['objective'] or p['unit'] != unit:
        fail('reasoning', f'{label} primary objective or unit differs from the request')
    if p['status'] != status or not close(p['value'], expected):
        if expected is None and status == 'unavailable' and r['objective'] == 'net_value':
            look('reasoning', f'{label} net value needs verified price terms')
        else:
            fail('reasoning', f'{label} primary result should be {status} ({expected})')
    if m.get('qualifying_outcomes', n['good']) != n['good'] or not close(m.get('spend_usd', n['spend']), n['spend']):
        fail('reasoning', f'{label} incorrect outcome count or delivery spend')
    known = n['bad'] is not None and n['seen'] > 0
    rate = D(100 * n['bad']) / n['seen'] if known else None
    status = 'confirmed' if known else 'pending' if n['bad'] is None else 'unavailable'
    if (s['name'], s['unit'], s['operator'], D(str(s['limit']))) != (
            r['secondary_metric'], 'percent', r['secondary_operator'], D(r['secondary_limit_pct'])):
        fail('reasoning', f'{label} wrong secondary name, unit, operator or threshold')
    if s['status'] != status or not close(s['value'], rate) or s['meets_limit'] is not meets:
        fail('reasoning', f'{label} wrong secondary status, rate or limit verdict')
    if s.get('numerator', n['bad']) != n['bad'] or s.get('denominator', n['seen']) != n['seen']:
        fail('reasoning', f'{label} incorrect secondary counts')


def prices(c, trace, left, fail, look):
    """Recompute against the component terms. Multiple distinct future tests may coexist."""
    terms = trace.get('test_slots') or []
    rules = (trace.get('read') or {}).get('rules', [])
    if len(terms) > 1:
        matching = [s for s in terms if s.get('name') == c.get('slot')]
        if len(matching) == 1:
            terms = matching
        else:
            look('reasoning', 'ambiguous assignment of proposed test terms')
    costs = []
    for s in terms:
        if s.get('total_usd') is not None:
            costs.append(s['total_usd'])
        elif s.get('per_arm_usd') is not None:
            costs.append(2 * s['per_arm_usd'] + (s.get('setup_usd') or 0))
    if not costs:
        costs = [2 * q['per_arm'] + (q.get('setup') or 0) for q in rules if q['type'] == 'test_price']
    cost = c.get('estimated_cost_usd')
    if cost is None and costs:
        look('reasoning', 'priced test missing estimated cost, remaining budget and affordability')
    if cost is not None:
        if costs and not any(close(cost, v) for v in costs):
            fail('reasoning', 'test price disagrees with the two arms and fees')
        if not close(c['available_for_test_usd'], left) or c['fits_budget'] != (D(str(cost)) <= D(str(left))):
            fail('reasoning', 'test affordability disagrees with the rollout balance')
    if any(s.get('result_needed_by') for s in terms) and 'fits_deadline' not in c:
        look('reasoning', 'missing test deadline assessment')
    for s in terms:
        if not s.get('result_needed_by'):
            continue
        if len(terms) > 1 and s.get('name') != c.get('slot'):
            look('reasoning', 'verify which test terms govern the deadline')
            continue
        if not all(s.get(k) for k in ('starts_on', 'needed_per_arm', 'per_arm_per_day')) or 'report_days' not in s:
            look('reasoning', 'test timing lacks delivery or reporting inputs')
            continue
        days = math.ceil(s['needed_per_arm'] / s['per_arm_per_day'])
        ready = date.fromisoformat(s['starts_on']) + timedelta(days=days + s['report_days'])
        due = date.fromisoformat(s['result_needed_by'])
        if (c.get('fits_deadline', ready <= due) != (ready <= due)
                or c.get('result_ready_on', ready.isoformat()) != ready.isoformat()
                or c.get('result_needed_by', due.isoformat()) != due.isoformat()):
            fail('reasoning', 'test deadline disagrees with delivery plus reporting time')
        for field in ('needed_per_arm', 'available_per_arm', 'report_days'):
            if field in s and c.get(field) != s[field]:
                look('reasoning', f'check {field} against test terms')
    if 'fits_deadline' in c and c.get('result_needed_by') and c.get('result_ready_on'):
        if c['fits_deadline'] != (date.fromisoformat(c['result_ready_on']) <= date.fromisoformat(c['result_needed_by'])):
            fail('reasoning', 'inconsistent test dates')


def obligations(r, trace, creative, tests, cited, look, fail):
    proposed = [c for c in tests if c['status'] == 'proposed']
    question = r['question'].lower()
    rules = (trace.get('read') or {}).get('rules', [])
    terms = trace.get('test_slots') or any(q['type'] == 'test_price' for q in rules)
    # Conservative coverage reminders only. A phrase is not an eligibility rule.
    asks_test = re.search(r'\b(?:propose|design|sketch|plan|specify|draft|recommend|outline|price)\b.{0,100}\b(?:test|experiment|comparison|follow.up)\b', question)
    if not proposed and (terms or asks_test):
        look('reasoning', 'check requested future comparison or missing terms')
    if terms and proposed:
        names = {s.get('name') for s in trace.get('test_slots') or []}
        if len(names) > 1 and names - {c.get('slot') for c in proposed}:
            look('reasoning', 'check unaddressed alternative test terms')
    if not creative and (proposed or re.search(r'\b(?:creative brief|new creative|new ad copy|opening edit)\b', question)):
        look('reasoning', 'verify requested creative deliverable')
    if proposed and not terms and re.search(r'\b(?:per|each|both)[ -]arms?\b', question):
        look('reasoning', 'verify arm prices, fees and timing directly against the request')
    for c in proposed:
        rule = c['decision_rule'].casefold()
        limit = re.escape(f"{float(r['secondary_limit_pct']):g}") + r'(?:\.0+)?\s*(?:%|percent)'
        sign = r'(?:<=|≤|at (?:or )?below|no (?:more|higher) than|at most)' if r['secondary_operator'] == '<=' else r'(?:>=|≥|at (?:or )?above|no (?:less|lower) than|at least)'
        if not re.search(sign + r'\s*' + limit, rule):
            look('reasoning', 'verify protected limit direction and equality in switch criterion')
        if set(map(str.casefold, c['varied'])) & set(map(str.casefold, c['held_fixed'])):
            fail('reasoning', 'the proposed change is also held fixed')
        if not re.search(r'\b(cost|cheaper|outcomes?|profit|net|contribution|more|higher|lower|increase|decrease|improve\w*)\b', c['decision_rule'], re.I):
            look('reasoning', 'verify primary switch criterion')
        if not terms and 'estimated_cost_usd' in c:
            look('reasoning', 'test cost lacks component evidence')
    for c in creative:
        if c.get('source_id') and c['source_id'] not in cited:
            fail('evidence', 'creative source is absent from evidence_refs_json')
        if not c.get('reference') or not c.get('source_id'):
            look('evidence', 'verify creative reference against supplied copy, image or playback window')


def projection(m, n, booked, market, rules, fail, look):
    p = m.get('projection')
    if p is None:
        if booked and any(q['type'] in ('round_down', 'whole_only', 'quoted_option') for q in rules):
            look('reasoning', 'check missing forecast for a fixed or rounded booking')
        return
    if p['status'] != 'projected' or (booked and not close(p['spend_usd'], booked)):
        fail('reasoning', 'projection status or spend does not match the booking')
    offers = [q for q in rules if q['type'] == 'quoted_option' and q['ad'] == m['ad_variant_id']
              and q['market'] == market and close(q['amount'], p['spend_usd'])]
    if offers:
        if not any(close(q['outcomes'], p['qualifying_outcomes']) for q in offers):
            fail('reasoning', 'forecast does not match quoted outcomes')
    elif n['spend'] and n['good'] is not None:
        count = D(str(p['spend_usd'])) * n['good'] / D(str(n['spend']))
        if any(q['type'] == 'round_down' for q in rules):
            count = D(math.floor(count))
        if 'net_value_usd' in p and n['good'] and m['primary']['name'] == 'net_value' and m['primary']['value'] is not None:
            unit = (D(str(m['primary']['value'])) + D(str(n['spend']))) / n['good']
            tolerance = D('0.005') * (1 + count/n['good'])
            if abs(D(str(p['net_value_usd'])) - (unit * count - D(str(p['spend_usd'])))) > tolerance:
                look('reasoning', 'check forecast net value against the unit contribution')
        if abs(D(str(p['qualifying_outcomes'])) - count) > D('0.05'):
            look('reasoning', 'verify forecast departure from the historical rate')
    else:
        look('reasoning', 'projection lacks settled outcomes or signed terms')
