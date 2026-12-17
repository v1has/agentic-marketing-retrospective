"""Core checks. Run from code/: python -m agent.test_core"""
import csv
import json
from fractions import Fraction as F

from .comparisons import completed
from .evidence import DATA, options, requests
from .gemini_reader import cover, decode, same
from .plan import solve
from .slots import work_out


def option(ad, scope='s1', count=10, spend=100, bad=0, n=100, limit=None, cap=None, market='M', **extra):
    a = {'rate': dict(bad=bad, n=n, pending=bad is None, refs=[], settles=None, window=7, seen=1)}
    a['rate']['bad'] = bad or 0
    a.update({k: dict(bad=v, n=100, pending=False, refs=[], settles=None, window=7, seen=1) for k, v in extra.items()})
    return dict(ad=ad, scope=scope, market=market, spend=F(spend), deliveries=[{}], audits=a, scope_cap=cap and F(cap),
                outcome=dict(count=count or 0, pending=count is None, refs=[], settles=None), limit=limit and dict(max_spend_usd=limit, reason=''))


R = dict(budget_usd='100', objective='cost_per_outcome', secondary_metric='rate', secondary_operator='<=', secondary_limit_pct='5',
         outcome_value_usd='', incentive_cost_usd='')


def book(opts, *rules, **r):
    p = solve(dict(R, **r), opts, rules)
    return p['status'], {a: int(v) for (a, _), v in p['book'].items()}


def test_rules():
    a, b = option('a', count=20, limit=60), option('b', count=10, limit=70)
    assert book([a, b]) == ('ok', {'a': 60, 'b': 40})
    assert book([a, b], {'type': 'shared_cap', 'ads': ['a', 'b'], 'amount': 75}) == ('ok', {'a': 60, 'b': 15})
    assert book([a, b], {'type': 'shared_cap', 'ads': ['a'], 'amount': 75})[0] == 'stopped'
    assert book([a, b], {'type': 'one_option'}) == ('ok', {'a': 60})
    assert book([a, b], {'type': 'ad_cap', 'ad': 'a', 'amount': 10}) == ('ok', {'a': 10, 'b': 70})
    assert book([a, b], {'type': 'market_cap', 'market': 'M', 'amount': 65}) == ('ok', {'a': 60, 'b': 5})
    assert book([a, b], {'type': 'market_cap', 'market': 'Mars', 'amount': 65})[0] == 'stopped'
    assert book([a, b], {'type': 'one_of', 'ads': ['a', 'b']}) == ('ok', {'a': 60})             # $60 on a gives 12 outcomes, $70 on b gives 7
    assert book([a, b, option('c', count=5)], {'type': 'one_of', 'ads': ['a', 'b']}) == ('ok', {'a': 60, 'c': 40})
    assert book([option('a', bad=4), option('b', bad=1, count=5)], {'type': 'rate_each_market', 'percent': 2}) == ('ok', {'b': 100})     # stricter than the 5% limit
    assert book([a, b], {'type': 'exclude', 'ad': 'a', 'market': 'M'}) == ('ok', {'b': 70})
    assert book([a, b], {'type': 'exclude', 'ad': 'a', 'market': 'Elsewhere'}) == ('ok', {'a': 60, 'b': 40})
    assert book([a, b], {'type': 'exclude', 'ad': 'a'}) == ('ok', {'b': 70})
    assert book([a, b], {'type': 'min_outcomes', 'count': 15}) == ('ok', {'a': 60})
    assert book([a, b], {'type': 'max_rate', 'percent': 4})[0] == 'stopped'
    assert book([a, b], {'type': 'mystery'})[0] == 'stopped'
    # one buy in market M: the ad with the larger total wins there, and the other market is not affected
    c = option('c', scope='s2', count=12, limit=20, market='N')
    single = {'type': 'one_in_market', 'market': 'M'}
    assert book([option('a', count=20, limit=30), option('b', count=15, limit=70), c], single) == ('ok', {'b': 70, 'c': 20})
    assert book([option('a', count=20, limit=30), b, c]) == ('ok', {'a': 30, 'c': 20, 'b': 50})
    assert book([a, b], dict(single, market='Mars'))[0] == 'stopped'
    # the better rate loses when the other whole booking delivers more in total
    assert book([option('a', count=20, limit=30), option('b', count=15, limit=90)], {'type': 'whole_only'}) == ('ok', {'b': 90})
    v = [{'type': 'unit_value', 'ad': 'a', 'amount': 6}, {'type': 'unit_value', 'ad': 'b', 'amount': 30}]
    assert book([a, b], *v) == ('ok', {'b': 70, 'a': 30})
    assert book([a, b], *v, {'type': 'deduct_incentive', 'amount': 2}) == ('ok', {'b': 70})
    assert book([a, b], v[0])[0] == 'stopped'
    assert book([a, b], {'type': 'deduct_incentive', 'amount': 2})[0] == 'stopped'


def test_gates():
    assert book([option('a', bad=5), option('b', count=5, bad=6)]) == ('ok', {'a': 100})        # exactly at the limit passes
    assert book([option('a', bad=None), option('b', count=None)]) == ('ok', {})
    assert book([option('a', safety=1), option('b', count=5, safety=0)], {'type': 'zero_tolerance'}) == ('ok', {'b': 100})
    assert book([option('a'), option('b')])[0] == 'tied'
    assert book([option('a', bad=4), option('b', bad=1)]) == ('tied', {'b': 100})           # equal results: the safer ad


def test_blocked_offers():
    """An offer with any ad that failed its creative check is never bought, alone or in combination."""
    a, b = option('a', market='X', scope='x'), option('b', market='Y', scope='y')
    leg = lambda ad, market, outcomes, name, bad=0: dict(type='quoted_option', ad=ad, market=market, amount=50, outcomes=outcomes, bad=bad, reviewed=10, text=name)
    buy = lambda rules, blocked=(): {k[0]: int(v) for k, v in solve(R, [a, b], rules, blocked)['book'].items()}
    apart = [leg('a', 'X', 10, 'one'), leg('b', 'Y', 8, 'two')]
    assert buy(apart) == {'a': 50, 'b': 50} and buy(apart, {'a'}) == {'b': 50}
    bundle = [leg('a', 'X', 10, 'both'), leg('b', 'Y', 8, 'both')]
    assert buy(bundle) == {'a': 50, 'b': 50} and buy(bundle, {'a'}) == {}


def test_same():
    """Readings agree on meaning, not wording."""
    read = lambda *rules: dict(rules=list(rules), stop=False)
    wants = lambda text, quote='q': dict(type='creative_condition', ads=['a'], text=text, quote=quote)
    opts = [option('a'), option('b')]
    assert same(read(wants('black upper')), read(wants('must show the black upper', 'other words')), opts)
    assert not same(read(wants('black upper')), read(wants('white upper')), opts)
    leg = lambda ad, name: dict(type='quoted_option', ad=ad, market='M', amount=5, outcomes=1, bad=0, reviewed=9, text=name)
    assert same(read(leg('a', 'x'), leg('b', 'x')), read(leg('a', 'the x'), leg('b', 'the x')), opts)
    assert not same(read(leg('a', 'x'), leg('b', 'x')), read(leg('a', 'x'), leg('b', 'y')), opts)


def test_shared_notes():
    """A note carried by two ads binds both, even if the reader names one. A rule in the request keeps the ads the reader gave it."""
    note = dict(reason='The cut must show the cup.', max_spend_usd=9)
    opts = [option('a', limit=9), option('b', limit=9), option('c', limit=9)]
    for o in opts:
        o['limit'] = dict(note, reason=note['reason'] if o['ad'] != 'c' else 'No condition.')
    wants = lambda *ads: dict(type='creative_condition', ads=list(ads), text='shows the cup', quote='must show the cup')
    got = lambda question, *rules: [x['ads'] for x in cover(list(rules), dict(question=question), opts)]
    assert got('', wants('a')) == [['a', 'b']]
    assert got('', wants('a'), wants('b')) == [['a'], ['b']] and got('', wants()) == [[]]
    assert got('Ad a must show the cup.', wants('a')) == [['a']]


def test_slots():
    """Hand-worked test timing: 24 people at 12 a day is 2 days, plus 2 to report, so a Feb 22 start is ready on Feb 26."""
    s = dict(name='standard', per_arm_usd=None, setup_usd=None, total_usd=28, starts_on='2026-02-22', needed_per_arm=24, available_per_arm=30, per_arm_per_day=12, report_days=2, result_needed_by='2026-02-25')
    fast = dict(s, name='fast', total_usd=22, needed_per_arm=16, available_per_arm=17, per_arm_per_day=16)
    a, b, c, d = work_out([s, fast, dict(fast, available_per_arm=15), dict(fast, total_usd=None, per_arm_usd=22, setup_usd=6)], F(30))
    assert a['result_ready_on'] == '2026-02-26' and not a['fits_deadline'] and not a['feasible']
    assert b['result_ready_on'] == '2026-02-25' and b['feasible'] and b['spare_or_short_usd'] == 8
    assert not c['enough_people'] and not c['feasible']
    assert d['cost_usd'] == 50 and not d['fits_budget']
    assert book([option('a', bad=None)], {'type': 'assume_worst', 'count': 2})[0] == 'stopped'
    assert book([option('a', bad=None)], {'type': 'assume_worst', 'count': 2, 'known': 3, 'of': 100}) == ('ok', {'a': 100})
    assert book([option('a', bad=None)], {'type': 'assume_worst', 'count': 2, 'known': 4, 'of': 100}) == ('ok', {})



def test_quoted_offers():
    """Hand-worked offers: the best single market fails the limit, and the bundle clears both limits."""
    q = lambda name, ad, m, *n: dict(type='quoted_option', text=name, ad=ad, market=m, **dict(zip(('amount', 'outcomes', 'bad', 'reviewed'), n)))
    opts = [option('a', 's1', market='X'), option('b', 's2', market='Y', limit=60)]
    offers = [q('one', 'a', 'X', 60, 12, 2, 20), q('two', 'b', 'Y', 50, 8, 1, 25), q('both', 'a', 'X', 45, 10, 1, 24), q('both', 'b', 'Y', 55, 7, 1, 36)]
    assert book(opts, *offers) == ('ok', {'a': 45, 'b': 55})
    assert book(opts, *offers, {'type': 'rate_each_market', 'percent': 4}) == ('ok', {'b': 50})
    assert book(opts, *offers[:2], {'type': 'one_option'}) == ('ok', {'b': 50})
    assert book(opts, *offers[:2], budget_usd='200', secondary_limit_pct='7') == ('ok', {'a': 60, 'b': 50})
    assert book(opts, q('bad', 'b', 'X', 10, 1, 0, 5))[0] == 'stopped'
    assert book(opts, *offers, {'type': 'rate_each_market', 'percent': 4}, {'type': 'whole_only'}) == ('ok', {'b': 50})      # opts[0] has no limit of its own


def test_decode():
    """Malformed model answers must never become rules."""
    opts = [option('a', market='X'), option('b', market='Y')]
    rule = lambda t, ads=(), market='', nums=(), text='': dict(type=t, ads=list(ads), market=market, nums=list(nums), text=text)
    ok, bad = decode(dict(rules=[rule('shared_cap', 'ab', nums=[70]), rule('market_cap', market='X', nums=[5])]), opts)
    assert not bad and ok == [{'type': 'shared_cap', 'amount': 70, 'ads': ['a', 'b']}, {'type': 'market_cap', 'amount': 5, 'market': 'X'}]
    for x in (rule('shared_cap', 'a', nums=[70]), rule('ad_cap', 'c', nums=[5]), rule('ad_cap', 'a'), rule('market_cap', market='Z', nums=[5]),
              rule('test_price', nums=[5]), rule('creative_condition'), rule('min_outcomes', nums=[-5])):
        assert decode(dict(rules=[x]), opts)[1], x


if __name__ == '__main__':
    for name, f in list(globals().items()):
        if name.startswith('test_'):
            f()
            print('pass', name)
