"""Reader A: the phrase parser from the rule study, adapted to the shared rule format. A baseline, not the proposed reader."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'research'))
import booking_rules as B  # noqa: E402


def read(r):
    """Return {'rules': [...], 'stop': bool, 'reasons': [...], 'creative': [...]}."""
    s = B.compile_request(r)
    rules, why = [], [f'unexplained: {x}' for x in s['left']] + list(B.extraction_errors(s, r))
    if s.get('fixed'):
        rules += [{'type': 'one_option'}, {'type': 'whole_only'}]
    if s.get('floor'):
        rules.append({'type': 'round_down'})
    if s.get('min_count'):
        rules.append({'type': 'min_outcomes', 'count': s['min_count']})
    if s.get('shared_caps') and len(s.get('shared_ads', [])) > 1:
        now = [c for c in s['shared_caps'] if c[0] <= r['as_of']]
        if now:
            rules.append({'type': 'shared_cap', 'ads': s['shared_ads'], 'amount': max(now)[1]})
    if s.get('rate_floor') is not None:
        rules.append({'type': 'min_rate', 'percent': s['rate_floor']})
    if s.get('zero_metric'):
        rules.append({'type': 'zero_tolerance'})
    if s.get('unit_value'):
        if s['unit_value_on'] > r['as_of']:
            why.append('contribution terms not yet effective')
        rules += [{'type': 'unit_value', 'ad': a, 'amount': v} for a, v in s['unit_value'].items()]
    if {'n', 'open', 'seen'} <= set(s.get('bound', ())):
        b = s['bound']
        rules.append({'type': 'assume_worst', 'count': b['open'], 'known': b['seen'], 'of': b['n']})
    if s.get('test_parts'):
        rules.append({'type': 'test_price', 'per_arm': s['test_parts'][0], 'setup': s['test_parts'][1]})
    return dict(rules=rules, stop=bool(why), reasons=why, creative=s.get('creative', []))
