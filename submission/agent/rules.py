"""Typed rules, the only thing a request reader hands to the solver. Their meaning is in reading_guide.md."""
import re
from fractions import Fraction as F

FIELDS = {'one_option': (), 'whole_only': (), 'min_outcomes': ('count',), 'shared_cap': ('ads', 'amount'), 'ad_cap': ('ad', 'amount'),
          'market_cap': ('market', 'amount'), 'max_rate': ('percent',), 'min_rate': ('percent',), 'zero_tolerance': (),
          'unit_value': ('ad', 'amount'), 'deduct_incentive': ('amount',), 'round_down': (), 'assume_worst': ('count',),
          'test_price': ('per_arm', 'setup'), 'exclude': ('ad',)}
# Rules found in real requests that the reading experiment's format did not cover.
EXTRA = {'one_in_market': ('market',), 'one_of': ('ads',), 'rate_each_market': ('percent',), 'quoted_option': ('ad', 'market', 'amount', 'outcomes', 'bad', 'reviewed', 'text'), 'creative_condition': ('text',)}


def note_rules(opts):
    """Rules stated in the signed limit notes rather than in the request."""
    out, seen = [], set()
    for o in opts:
        note = (o['limit'] or {}).get('reason') or ''
        if re.search(r'indivisible|for this full \$', note, re.I):
            seen.add('whole')
        m = re.search(r'Contribution is \$([\d.]+) per', note)
        if m:
            out.append({'type': 'unit_value', 'ad': o['ad'], 'amount': F(m[1])})
    return out + ([{'type': 'whole_only'}] if seen else [])


def problems(rules, r, opts):
    """Reasons the rules cannot be applied safely. Any reason stops the request."""
    ads, markets = {o['ad'] for o in opts}, {o['market'] for o in opts}
    by = {}
    for x in rules:
        if x['type'] not in FIELDS and x['type'] not in EXTRA:
            yield f"unknown rule type {x['type']}"
            continue
        if any(x.get(f) in (None, [], '') for f in (FIELDS.get(x['type']) or EXTRA.get(x['type'], ()))):
            yield f"{x['type']} is missing a field"
        by.setdefault(x['type'], []).append(x)
    for t in ('rate_each_market', 'min_outcomes', 'max_rate', 'min_rate', 'deduct_incentive', 'assume_worst', 'shared_cap'):      # several test prices are fine: none of them limits today's spending
        if len({str(sorted(x.items(), key=str)) for x in by.get(t, [])}) > 1:
            yield f'more than one {t}'
    for t, f in (('unit_value', 'ad'), ('ad_cap', 'ad'), ('market_cap', 'market')):
        for k in {x.get(f) for x in by.get(t, [])}:
            if len({F(str(x['amount'])) for x in by[t] if x.get(f) == k and x.get('amount') is not None}) > 1:
                yield f'conflicting {t} for {k}'
    for x in by.get('shared_cap', []):
        if len(set(x.get('ads') or ())) < 2:
            yield 'shared cap names fewer than two ads'
        elif not set(x['ads']) & ads:
            yield 'shared cap covers none of the eligible ads'
    if by.get('unit_value') and ads - {x['ad'] for x in by['unit_value']}:
        yield 'some eligible ads have no unit value'
    if by.get('deduct_incentive') and not by.get('unit_value') and not r['outcome_value_usd']:
        yield 'an incentive is deducted but no earnings per outcome were found'
    if by.get('quoted_option'):
        if {x['type'] for x in rules} - {'quoted_option', 'one_option', 'whole_only', 'max_rate', 'rate_each_market', 'test_price', 'creative_condition'}:
            yield 'quoted offers are mixed with rules that cannot be applied to them'
        if any((x['ad'], x['market']) not in {(o['ad'], o['market']) for o in opts} for x in by['quoted_option']):
            yield 'a quoted offer is not an eligible ad and market'
    for x in by.get('market_cap', []) + by.get('one_in_market', []):
        if x.get('market') not in markets:
            yield f"{x['type']} names an unknown market"
    for t, op in (('max_rate', '<='), ('min_rate', '>=')):
        for x in by.get(t, []):
            if x.get('percent') is not None and r['secondary_operator'] == op and F(str(x['percent'])) != F(r['secondary_limit_pct']):
                yield f'{t} disagrees with the secondary limit in the request record'
            if r['secondary_operator'] != op:
                yield f'{t} has no matching audited metric'
    for x in by.get('deduct_incentive', []):
        if r['incentive_cost_usd'] and x.get('amount') is not None and F(str(x['amount'])) != F(r['incentive_cost_usd']):
            yield 'incentive disagrees with the request record'
