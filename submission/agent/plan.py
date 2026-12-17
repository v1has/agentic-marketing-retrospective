"""Turn evidence and typed rules into a spending plan. No text is read here and no model is called."""
import math
from fractions import Fraction as F
from itertools import combinations, product

from .rules import note_rules, problems


def check(o, r, rules):
    """Why an option cannot be funded, or None. Also returns the rate used, which may be a worst case."""
    get = lambda t: [x for x in rules if x['type'] == t]
    if any(x['ad'] == o['ad'] and x.get('market') in (None, o['market']) for x in get('exclude')):
        return 'excluded by the request'
    if o['outcome']['pending']:
        return 'outcome pending'
    if not o['outcome']['count']:
        return 'no qualifying outcomes'
    if any(o['outcome']['count'] < x['count'] for x in get('min_outcomes')):
        return 'below the minimum outcome count'
    a = o['audits'][r['secondary_metric']]
    bad = a['bad']
    if a['pending']:
        worst = [x for x in get('assume_worst') if x.get('known') is not None and x.get('of') in (a['n'], a['n'] - x['count'])]
        if not worst:
            return 'secondary result pending'
        bad = F(str(worst[0]['known'])) + F(str(worst[0]['count']))
    if not a['n']:
        return 'secondary result unavailable'
    rate, limit = F(100) * F(str(bad)) / F(str(a['n'])), F(r['secondary_limit_pct'])
    low = r['secondary_operator'] == '<='
    if rate > limit if low else rate < limit:
        return 'misses the secondary limit'
    # Every placement is judged alone, so a limit stated per market only matters here when it is stricter.
    if any(rate > F(str(x['percent'])) if low else rate < F(str(x['percent'])) for x in get('rate_each_market')):
        return 'misses the limit in one market'
    if get('zero_tolerance'):
        others = {m: x for m, x in o['audits'].items() if m != r['secondary_metric']} or {r['secondary_metric']: a}
        if any(x['pending'] or not x['n'] or x['bad'] for x in others.values()):
            return 'fails the zero-tolerance check'
    return None


def solve(r, opts, request_rules, blocked=()):
    """Return a plan, or status 'stopped' with reasons. blocked holds ads that failed a creative check."""
    # A future test never holds up today's plan, so an incomplete test price is dropped here and not treated as a problem.
    rules = [x for x in request_rules if x['type'] != 'test_price' or None not in (x.get('per_arm'), x.get('setup'))] + note_rules(opts)
    stop = list(problems(rules, r, opts))
    get = lambda t: [x for x in rules if x['type'] == t]
    whole, one = bool(get('whole_only')), bool(get('one_option'))
    if whole and not get('quoted_option') and any(not o['limit'] for o in opts):      # a quoted offer carries its own price
        stop.append('an option sold whole has no signed price')
    if any(x.get('known') is None for x in get('assume_worst')):
        stop.append('worst case needs the known failures')
    why = {}
    if stop:
        return dict(status='stopped', reasons=stop, book={}, why=why, rules=rules)

    budget = F(r['budget_usd'])
    if get('quoted_option'):
        return _quoted(r, opts, rules, get, budget, blocked)
    values = {x['ad']: F(str(x['amount'])) for x in get('unit_value')}
    off = [F(str(x['amount'])) for x in get('deduct_incentive')]
    off = off[0] if off else F(r['incentive_cost_usd']) if values and r['incentive_cost_usd'] else F(0)
    if not values and r['objective'] == 'net_value':
        if not r['outcome_value_usd']:
            return dict(status='stopped', reasons=['net value requested without a value per outcome'], book={}, why=why, rules=rules)
        values = {o['ad']: F(r['outcome_value_usd']) for o in opts}
    live = []
    for o in opts:
        reason = 'creative condition' if o['ad'] in blocked else check(o, r, rules)
        why[o['ad'], o['scope']] = reason
        if reason:
            continue
        caps = [budget] + ([F(str(o['limit']['max_spend_usd']))] if o['limit'] else [])
        caps += [F(str(x['amount'])) for x in get('ad_cap') if x['ad'] == o['ad']]
        rate = F(o['outcome']['count']) / o['spend']
        worth = None if not values else rate * (values[o['ad']] - off) - 1     # net USD per USD of media
        live.append(dict(o, rate=rate, worth=worth, room=min(caps)))

    # Equal results are ordered by the protected metric, safer first. The plan still reports the tie.
    sign = 1 if r['secondary_operator'] == '<=' else -1
    live.sort(key=lambda o: sign * F(o['audits'][r['secondary_metric']]['bad'], o['audits'][r['secondary_metric']]['n'] or 1))
    if (get('one_in_market') or get('one_of')) and not (whole or one):
        book, tie = _one_each(live, budget, get)
    elif whole or one:
        book, tie = _one(live, budget, whole, bool(get('round_down')), values, off, get)
    else:
        book, tie = _split(live, budget, get, 1)
        tie = tie and _split(live, budget, get, -1)[0] != book
    for o in live:
        if (o['ad'], o['scope']) not in book:
            why[o['ad'], o['scope']] = 'the spending cap here is $0, so nothing can be booked however good the result' if min([o['room'], *_scope_room(o, get)]) <= 0 else \
                'it would cost more than it earns' if o['worth'] is not None and o['worth'] <= 0 else 'clears every check, but the funded options come first'
    left = budget - sum(book.values())
    out = dict(status='tied' if tie else 'ok', book=book, left=left, why=why, rules=rules, live=live)
    out['worth'] = {a: v - off for a, v in (values or {}).items()}       # net USD earned per outcome, before media
    out['forecast'] = _forecast(opts, book, whole or one, bool(get('round_down')), out['worth'], budget)
    return out


def _forecast(opts, book, choice, floor, worth, budget):
    """What the past rate gives at the amount booked. Where the client chooses between offers, every settled offer is shown at its own price."""
    out = {}
    for o in opts:
        k = o['ad'], o['scope']
        spend = book.get(k) or (min(budget, F(str(o['limit']['max_spend_usd']))) if choice and o['limit'] else None)
        if not spend or o['outcome']['pending']:
            continue
        count = spend * o['outcome']['count'] / o['spend']
        count = F(math.floor(count)) if floor else count
        out[k] = dict(spend=spend, outcomes=count, net=count * worth[o['ad']] - spend if o['ad'] in worth else None)
    return out


def test_costs(plan):
    """Price of both arms with fees for every stated test, beside what the rollout leaves."""
    out = []
    for x in plan['rules']:
        if x['type'] == 'test_price' and 'left' in plan:
            arm, setup, left = F(str(x['per_arm'])), F(str(x['setup'])), plan['left']
            out.append(dict(per_arm=arm, setup=setup, cost=2 * arm + setup, room=left, fits=2 * arm + setup <= left))
    return out


def creative_matters(r, opts, rules):
    """Ads whose creative must be checked before money moves: those whose failure would change the plan."""
    asked = [x for x in rules if x['type'] == 'creative_condition']
    ads = sorted({a for x in asked for a in (x.get('ads') or [o['ad'] for o in opts])})
    plans = {b: solve(r, opts, rules, b) for k in range(len(ads) + 1) for b in combinations(ads, k)} if ads else {}
    seen = lambda p: (p['status'], sorted(p['book'].items()))
    return [a for a in ads if any(seen(p) != seen(plans[tuple(sorted({*b, a}))]) for b, p in plans.items() if a not in b)]


def _quoted(r, opts, rules, get, budget, blocked):
    """Fixed offers with the client's own forecast. Score every offer whole, and check its caps and projected rates."""
    by, offers, why, good = {(o['ad'], o['market']): o for o in opts}, {}, {}, []
    for x in get('quoted_option'):
        offers.setdefault(x['text'], []).append(x)
    limit = F(r['secondary_limit_pct'])
    over = lambda bad, n, top: not n or F(100) * F(str(bad)) / F(str(n)) > top
    for name, legs in offers.items():
        total = lambda f: sum(F(str(x[f])) for x in legs)
        fits = all(F(str(x['amount'])) <= min([budget, *_scope_room(by[x['ad'], x['market']], get)] + (
            [F(str(by[x['ad'], x['market']]['limit']['max_spend_usd']))] if by[x['ad'], x['market']]['limit'] else [])) for x in legs)
        why[name] = 'over a spending cap' if not fits or total('amount') > budget else \
            'creative condition' if any(x['ad'] in blocked for x in legs) else \
            'misses the secondary limit' if r['secondary_operator'] != '<=' or over(total('bad'), total('reviewed'), limit) else \
            'misses the limit in one market' if any(over(x['bad'], x['reviewed'], F(str(y['percent']))) for x in legs for y in get('rate_each_market')) else None
        if why[name] is None:
            good.append((total('outcomes'), name))
    # Offers are treated as alternatives. Buying two at once needs a request that allows it and money for both.
    sums = sorted(sum(F(str(x['amount'])) for x in legs) for legs in offers.values())
    if not get('one_option') and len(sums) > 1 and sums[0] + sums[1] <= budget:
        return _combine(r, offers, why, get, by, budget, rules, limit)
    good.sort(reverse=True)
    best = [g for g in good if g[0] == good[0][0]] if good else []
    book = {(x['ad'], by[x['ad'], x['market']]['scope']): F(str(x['amount'])) for x in offers[best[0][1]]} if best else {}
    return dict(status='tied' if len(best) > 1 else 'ok', book=book, left=budget - sum(book.values()), why={}, offers=why, rules=rules, live=[], forecast=_quoted_forecast(offers[best[0][1]] if best else (), by))


def _quoted_forecast(legs, by):
    """The client's own forecast for the offers that were bought."""
    return {(x['ad'], by[x['ad'], x['market']]['scope']): dict(spend=F(str(x['amount'])), outcomes=F(str(x['outcomes'])), net=None) for x in legs}


def _combine(r, offers, why, get, by, budget, rules, limit):
    """Offers that can be bought together, as long as they share no ad and market. Checks run on the whole purchase."""
    best = []
    for k in range(1, len(offers) + 1):
        for names in combinations(offers, k):
            legs = [x for n in names for x in offers[n]]
            total = lambda f, part=legs: sum(F(str(x[f])) for x in part)
            places = [(x['ad'], x['market']) for x in legs]
            if len(set(places)) < len(places) or total('amount') > budget or any(why[n] in ('over a spending cap', 'creative condition') for n in names):
                continue
            rate = lambda part: F(100) * total('bad', part) / total('reviewed', part)
            if r['secondary_operator'] != '<=' or rate(legs) > limit:
                continue
            if any(rate([x for x in legs if x['market'] == m]) > F(str(y['percent'])) for m in {x['market'] for x in legs} for y in get('rate_each_market')):
                continue
            best.append((total('outcomes'), names))
    best.sort(key=lambda b: b[0], reverse=True)
    book = {(x['ad'], by[x['ad'], x['market']]['scope']): F(str(x['amount'])) for n in best[0][1] for x in offers[n]} if best else {}
    return dict(status='tied' if len(best) > 1 and best[0][0] == best[1][0] else 'ok', book=book, left=budget - sum(book.values()), why={}, offers=why, rules=rules, live=[],
                forecast=_quoted_forecast([x for n in best[0][1] for x in offers[n]] if best else (), by))


def _scope_room(o, get):
    caps = [o['scope_cap']] if o['scope_cap'] is not None else []
    return caps + [F(str(x['amount'])) for x in get('market_cap') if x['market'] == o['market']]


def _one(live, budget, whole, floor, values, off, get):
    """At most one option is funded. Compare the totals each one would deliver."""
    totals = []
    for o in live:
        price = o['room']
        room = min([budget] + _scope_room(o, get) + [F(str(x['amount'])) for x in get('shared_cap') if o['ad'] in x['ads']])
        if whole and price > room:
            continue
        price = min(price, room)
        count = price * o['rate']
        count = F(math.floor(count)) if floor else count
        gain = count if not values else count * (values[o['ad']] - off) - price
        if price > 0 and gain > 0:
            totals.append((gain, (o['ad'], o['scope']), price))
    totals.sort(key=lambda x: x[0], reverse=True)
    if not totals:
        return {}, False
    return {totals[0][1]: totals[0][2]}, len(totals) > 1 and totals[0][0] == totals[1][0]


def _one_each(live, budget, get):
    """Some markets take a single ad, and some ads exclude each other. Try every choice and keep the plan with the best total."""
    groups = [[{(o['ad'], o['scope'])} for o in live if o['market'] == m] for m in sorted({x['market'] for x in get('one_in_market')})]
    groups += [[{(o['ad'], o['scope']) for o in live if o['ad'] == a} for a in x['ads'] if any(o['ad'] == a for o in live)] for x in get('one_of')]
    groups = [g for g in groups if g]
    rank = {(o['ad'], o['scope']): o['rate'] if o['worth'] is None else o['worth'] for o in live}
    plans = []
    for pick in product(*groups):
        dropped = set().union(*[k for g, kept in zip(groups, pick) for k in g if k != kept])
        book, tie = _split([o for o in live if (o['ad'], o['scope']) not in dropped], budget, get, 1)
        plans.append((sum(v * rank[k] for k, v in book.items()), book, tie))
    plans.sort(key=lambda p: p[0], reverse=True)
    if not plans:
        return {}, False
    return plans[0][1], plans[0][2] or any(p[0] == plans[0][0] and p[1] != plans[0][1] for p in plans[1:])


def _split(live, budget, get, order):
    """Divisible spend: fill the best rate first within every cap. Optimal while caps are nested or shared by one pool."""
    rank = lambda o: o['rate'] if o['worth'] is None else o['worth']
    queue = sorted([o for o in live if o['worth'] is None or o['worth'] > 0][::order], key=rank, reverse=True)
    tie = any(rank(a) == rank(b) for a, b in zip(queue, queue[1:]))
    book, left = {}, budget
    for o in queue:
        spent = lambda keep: sum((v for (ad, sc), v in book.items() if keep(ad, sc)), F(0))
        room = [left, o['room']]
        if o['scope_cap'] is not None:
            room.append(o['scope_cap'] - spent(lambda ad, sc: sc == o['scope']))
        here = {x['scope'] for x in live if x['market'] == o['market']}
        room += [F(str(x['amount'])) - spent(lambda ad, sc: sc in here) for x in get('market_cap') if x['market'] == o['market']]
        room += [F(str(x['amount'])) - spent(lambda ad, sc: ad in x['ads']) for x in get('shared_cap') if o['ad'] in x['ads']]
        room += [F(str(x['amount'])) - spent(lambda ad, sc: ad == o['ad']) for x in get('ad_cap') if x['ad'] == o['ad']]
        amount = min(room)
        if amount > 0:
            book[o['ad'], o['scope']] = amount
            left -= amount
    return book, tie
