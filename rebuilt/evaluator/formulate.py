"""From requirements and raw records to an optimization problem. It shares nothing with the agent's adapter."""
from fractions import Fraction as F

from optimizer.model import Action, Audit, Cap, Choice, Gate, Problem

from .records import money
from .schema import TYPES

GOALS = {'cost_per_outcome': 'min_cost_per_outcome', 'max_confirmed_outcomes': 'max_outcomes', 'net_value': 'max_net_value'}


class Unformulated(ValueError):
    """The requirements cannot be turned into one problem. The reason is reported, and nothing is guessed."""


def amount(q, name='amount'):
    return F(str(q.fields[name]))


def of(reading, kind):
    return [q for q in reading.requirements if q.type == kind]


def gates(case, p, reading, observations):
    """Which conditions this placement has to pass, from the records."""
    r, out = case.request, []
    for q in of(reading, 'exclude'):
        if q.fields['ad'] == p.ad and q.fields.get('market', p.market) == p.market:
            out.append(Gate('excluded', 'rejected', (case.id,), q.quotes[0].text))
    for q in of(reading, 'min_history'):
        out.append(Gate('minimum_history', 'unknown' if p.outcomes is None else 'approved' if p.outcomes >= amount(q, 'count') else 'rejected', p.outcome_refs, q.quotes[0].text))
    for q in of(reading, 'creative_condition'):
        if p.ad in (q.fields.get('ads') or (p.ad,)):
            seen = [o for o in observations if o.ad == p.ad and o.condition == q.fields['text']]
            states = {o.holds for o in seen}
            out.append(Gate(f"creative:{q.fields['text']}", 'rejected' if False in states else 'approved' if states == {True} else 'unknown', tuple(o.source for o in seen), q.quotes[0].text))
    audit = p.audits[r['secondary_metric']]
    bad = None if audit.bad is None else (audit.bad, audit.bad)
    worst = next(iter(of(reading, 'assume_worst')), None)
    if worst and audit.bad is None and audit.n and all(worst.fields.get(k) is not None for k in ('known', 'of', 'count')):
        known, count = amount(worst, 'known'), amount(worst, 'count')
        fits = [x for x in case.placements.values() if x.audits[r['secondary_metric']].bad is None and x.audits[r['secondary_metric']].n in (amount(worst, 'of'), amount(worst, 'of') + count)]
        if fits == [p]:
            bad = (known, known + count)
    cohort = None if audit.n is None else (audit.n, audit.n)
    protected = [('protected_rate', case.limit)] + [('rate_each_market', amount(q, 'percent') / 100) for q in of(reading, 'rate_each_market')]
    out += [Audit(f"{name}:{r['secondary_metric']}", r['secondary_operator'], limit, bad, cohort, audit.refs) for name, limit in protected]
    for metric in required_audits(case, p, reading):
        a = p.audits.get(metric)
        out.append(Audit(f'zero_tolerance:{metric}', '<=', F(0), None if a is None or a.bad is None else (a.bad, a.bad), None if a is None or a.n is None else (a.n, a.n), a.refs if a else ()))
    return tuple(out)


def required_audits(case, p, reading):
    """Audits beyond the protected metric that the client asks for. If no placement has one on file, the name stays open."""
    if not of(reading, 'zero_tolerance'):
        return ()
    named = [q.fields['metric'] for q in of(reading, 'zero_tolerance') if q.fields.get('metric')]
    known = {m for x in case.placements.values() for m in x.audits if m != case.request['secondary_metric']}
    return tuple(sorted(set(named) or known or {'unnamed second audit'}))


def formulate(case, reading, observations=()):
    """One problem for one reading. Cents are the smallest unit of spend."""
    hard = [q for q in reading.requirements if not TYPES[q.type].formulated and q.kind in ('hard_constraint', 'objective', 'sizing', 'preference')]
    if hard:
        raise Unformulated('; '.join(f'{q.type}: "{q.quotes[0].text if q.quotes else ""}"' for q in hard))
    open_ = [q for q in reading.requirements if q.ambiguous and q.kind in ('hard_constraint', 'objective', 'sizing', 'evidence')]
    if open_:
        raise Unformulated('; '.join(f'ambiguous: "{q.quotes[0].text if q.quotes else q.type}"' for q in open_))
    r = case.request
    goals = {q.fields['name'] for q in of(reading, 'objective')} or {r['objective']}
    if len(goals) != 1 or not goals <= GOALS.keys():
        raise Unformulated(f'objective {sorted(goals)}')
    goal, secondary = GOALS[goals.pop()], ()
    targets = {kind: {amount(q, name) for q in of(reading, kind)} for kind, name in (('min_outcomes', 'count'), ('spend_exactly', 'amount'))}
    if any(len(v) > 1 for v in targets.values()) or any(q.kind == 'preference' for kind in targets for q in of(reading, kind)):
        raise Unformulated('a target for size is only a wish, or there are several')
    if of(reading, 'least_spend'):
        if of(reading, 'fill_room') or targets['spend_exactly']:
            raise Unformulated('the request asks for the least spend and for a larger one')
        if targets['min_outcomes']:
            goal = 'min_spend'              # with a stated result, the least money that reaches it is the goal
        else:
            secondary = ('min_spend',)
    if of(reading, 'fill_room'):
        if any(q.fields.get('markets') and set(q.fields['markets']) != set(case.markets) for q in of(reading, 'fill_room')):
            raise Unformulated('fill the room of some markets only')
        if goal == 'max_net_value':
            raise Unformulated('fill the room and maximize net value can disagree')
        # With past rates carried forward, buying the most outcomes uses the room cheapest first.
        goal = 'max_outcomes'
    values = {q.fields['ad']: 100 * amount(q) for q in of(reading, 'unit_value')}
    default = None if not r['outcome_value_usd'] else 100 * money(r['outcome_value_usd'])
    incentive = next((100 * amount(q) for q in of(reading, 'deduct_incentive')), 100 * (money(r['incentive_cost_usd']) or F(0)))
    if targets['spend_exactly'] and max(targets['spend_exactly']) > case.budget:
        raise Unformulated('the request asks to spend more than the budget')
    budget, whole, actions, caps, scopes = 100 * min(targets['spend_exactly'] or {case.budget}), bool(of(reading, 'whole_only')), [], [], {}
    for p in case.placements.values():
        price, most = F(1), budget
        signed = None if p.limit is None else money(p.limit['max_spend_usd'])
        if whole:
            if not signed:
                raise Unformulated('a whole booking has no signed price')
            price, most = 100 * signed, F(1)
        outcome = None if p.outcomes is None or not p.spend else p.outcomes * price / (100 * p.spend)
        worth = values.get(p.ad, default)
        actions.append(Action(p.name, ((p.name, price),), most, True, outcome, p.outcome_refs, None if worth is None else worth - incentive,
                              floor_outcomes=bool(of(reading, 'round_down')), gates=gates(case, p, reading, observations)))
        if p.cap is not None:
            scopes.setdefault(p.scope, []).append(p.name)
        if signed is not None:
            caps.append(Cap(f'signed_limit:{p.name}', (p.name,), 100 * signed, (p.limit['limit_id'],)))
            units = money(p.limit['remaining_capacity'])
            if units is not None and p.outcomes:
                caps.append(Cap(f'capacity:{p.name}', (p.name,), F(int(units * 100 * p.spend / p.outcomes)), (p.limit['limit_id'],)))
    caps += [Cap(f'market_limit:{s}', tuple(names), 100 * money(case.scopes[s]['max_spend_usd']), (s,)) for s, names in sorted(scopes.items())]
    choices, every = [], list(case.placements.values())
    for q in reading.requirements:
        member = {'ad_cap': lambda p: p.ad == q.fields['ad'], 'shared_cap': lambda p: p.ad in q.fields['ads'], 'market_cap': lambda p: p.market == q.fields['market']}.get(q.type)
        if member and (names := tuple(p.name for p in every if member(p))):
            caps.append(Cap(f'{q.type}:{q.id}', names, 100 * amount(q), (case.id,)))
        groups = {'one_option': lambda: [(p.name,) for p in every], 'one_in_market': lambda: [(p.name,) for p in every if p.market == q.fields['market']],
                  'one_of': lambda: [g for ad in q.fields['ads'] if (g := tuple(p.name for p in every if p.ad == ad))]}.get(q.type)
        if groups and groups():
            choices.append(Choice(f'{q.type}:{q.id}', tuple(groups())))
    return Problem(case.id, budget, goal, tuple(actions), caps=tuple(caps), choices=tuple(choices), secondary=secondary,
                   minimum_spend=100 * max(targets['spend_exactly'], default=F(0)), minimum_outcomes=max(targets['min_outcomes'], default=F(0)))


def quantities(problem, booking):
    """The booking in units of the problem, or None if it uses something the problem does not have."""
    price = {a.id: a.cents for a in problem.actions}
    return {k: 100 * v / price[k] for k, v in booking.items()} if booking.keys() <= price.keys() else None
