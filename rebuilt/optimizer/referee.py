"""Second, separately written exact oracle for small problems, including continuous and mixed ones.

It imports nothing from this package and reads the problem only through its field names.
Whole quantities are enumerated. The continuous part is solved by Fourier-Motzkin elimination,
so no vertex, basis, branch or bound from the production solver is involved. Ratios use the
Charnes-Cooper change of variables, while the solver compares vertices directly. Elimination
can grow doubly exponentially, so keep inputs to about four continuous actions.
"""

from fractions import Fraction as F
from itertools import product


def eliminate(system, keep):
    """Project inequalities a.x <= b onto variable `keep`. Returns its (low, high) range, or None if empty."""
    size = len(system[0][0])
    for k in [j for j in range(size) if j != keep]:
        up, down, rest = [], [], []
        for a, b in system:
            (up if a[k] > 0 else down if a[k] < 0 else rest).append((a, b))
        for (a, b), (c, d) in product(up, down):
            rest.append((tuple(x / a[k] - y / c[k] for x, y in zip(a, c)), b / a[k] - d / c[k]))
        tight = {}
        for a, b in rest:
            lead = next((abs(x) for x in a if x), None)
            if lead is None:
                if b < 0:
                    return None
                continue
            key = tuple(x / lead for x in a)
            tight[key] = min(b / lead, tight.get(key, b / lead))
        system = list(tight.items())
    low = max((b / a[keep] for a, b in system if a[keep] < 0), default=None)
    high = min((b / a[keep] for a, b in system if a[keep] > 0), default=None)
    if low is not None and high is not None and low > high:
        return None
    return low, high


def extreme(system, cost, constant, sense):
    """Exact min or max of cost.x + constant over a compact system. None if the system is empty."""
    n = len(cost)
    rows = [((F(0), *a), F(b)) for a, b in system]
    rows += [((F(1), *(-F(c) for c in cost)), F(constant)), ((F(-1), *(F(c) for c in cost)), -F(constant))]
    if not n and any(b < 0 for _, b in system):
        return None
    found = eliminate(rows, 0)
    return None if found is None else found[0 if sense == "min" else 1]


def worst_rate(audit):
    """The least favourable (events, cohort) pair inside the stated bounds, or None when unproven."""
    if not audit.sources or not audit.numerator or not audit.denominator or audit.denominator[0] <= 0:
        return None
    return (audit.numerator[1], audit.denominator[0]) if audit.operator == "<=" else (audit.numerator[0], audit.denominator[1])


def passes(audit):
    pair = worst_rate(audit)
    if pair is None:
        return False
    events, cohort = pair
    return events <= audit.limit * cohort if audit.operator == "<=" else events >= audit.limit * cohort


def permitted(problem, action):
    """Whether any money may go to this action at all."""
    if action.outcomes is None or not action.sources:
        return False
    if "max_net_value" in (problem.objective, *problem.secondary) and action.value_per_outcome is None:
        return False
    return all(passes(g) if hasattr(g, "operator") else g.status == "approved" and bool(g.sources) for g in action.gates)


def legal(problem, amounts):
    """Definition of a legal purchase, written straight from the contract. Used to challenge verify()."""
    by = {a.id: a for a in problem.actions}
    if set(amounts) - set(by) or any(v < 0 for v in amounts.values()):
        return False
    bought = {k: F(v) for k, v in amounts.items() if v}
    money, total, made = {}, F(0), F(0)
    for k, v in bought.items():
        a = by[k]
        if v > a.maximum or v < a.minimum or (a.integer and v.denominator > 1) or not permitted(problem, a):
            return False
        made += (v * a.outcomes).__floor__() if a.floor_outcomes else v * a.outcomes
        for place, cents in a.legs:
            money[place] = money.get(place, F(0)) + v * cents
            total += v * cents
    if total > problem.budget or total < problem.minimum_spend or made < problem.minimum_outcomes:
        return False
    if any(sum(money.get(x, 0) for x in c.placements) > c.cents for c in problem.caps):
        return False
    if any(sum(1 for g in c.groups if set(g) & set(bought)) > c.maximum for c in problem.choices):
        return False
    if any(x in bought and y not in bought for x, y in problem.requires):
        return False
    for pool in problem.pools:
        members = [(bought[k], worst_rate(t)) for k, t in pool.terms if k in bought]
        if not members:
            continue
        if not pool.sources or any(pair is None for _, pair in members):
            return False
        bad, seen = sum(q * p[0] for q, p in members), sum(q * p[1] for q, p in members)
        if bad > pool.limit * seen if pool.operator == "<=" else bad < pool.limit * seen:
            return False
    return True


def regions(problem, grid=200_000):
    """Every legal pattern of whole quantities and active continuous actions, as a closed linear system."""
    whole = [a for a in problem.actions if a.integer]
    fluid = [a for a in problem.actions if not a.integer]
    sizes = [int(min(F(a.maximum), F(problem.budget) / sum(c for _, c in a.legs))) + 1 for a in whole]
    count = 2 ** len(fluid)
    for s in sizes:
        count *= s
    if count > grid:
        raise ValueError("referee grid limit")
    for picks in product(*map(range, sizes)):
        for on in product((False, True), repeat=len(fluid)):
            fixed = {a.id: F(q) for a, q in zip(whole, picks) if q}
            live = [a for a, used in zip(fluid, on) if used]
            active = set(fixed) | {a.id for a in live}
            if any(not permitted(problem, a) for a in problem.actions if a.id in active):
                continue
            if any(fixed[a.id] < a.minimum for a in whole if a.id in fixed):
                continue
            if any(sum(1 for g in c.groups if set(g) & active) > c.maximum for c in problem.choices):
                continue
            if any(x in active and y not in active for x, y in problem.requires):
                continue
            by = {a.id: a for a in problem.actions}
            price = lambda a, places=None: sum(F(c) for p, c in a.legs if places is None or p in places)
            made = {k: F((q * by[k].outcomes).__floor__()) if by[k].floor_outcomes else q * F(by[k].outcomes) for k, q in fixed.items()}
            spend = [price(a) for a in live], sum(q * price(by[k]) for k, q in fixed.items())
            output = [F(a.outcomes) for a in live], sum(made.values(), F(0))
            worth = ([F(a.outcomes) * (a.value_per_outcome or 0) - price(a) for a in live],
                     sum((made[k] * (by[k].value_per_outcome or 0) - q * price(by[k]) for k, q in fixed.items()), F(0)))
            system = []
            for i, a in enumerate(live):
                unit = tuple(F(int(i == j)) for j in range(len(live)))
                system += [(unit, F(a.maximum)), (tuple(-u for u in unit), -F(a.minimum))]
            system.append((tuple(spend[0]), problem.budget - spend[1]))
            system.append((tuple(-c for c in spend[0]), spend[1] - problem.minimum_spend))
            system.append((tuple(-c for c in output[0]), output[1] - problem.minimum_outcomes))
            for c in problem.caps:
                system.append((tuple(price(a, c.placements) for a in live), c.cents - sum(q * price(by[k], c.placements) for k, q in fixed.items())))
            unproven = False
            for pool in problem.pools:
                terms = {k: t for k, t in pool.terms if k in active}
                if not terms:
                    continue
                if not pool.sources or any(worst_rate(t) is None for t in terms.values()):
                    unproven = True
                    break
                sign = 1 if pool.operator == "<=" else -1
                excess = {k: sign * (F(worst_rate(t)[0]) - pool.limit * worst_rate(t)[1]) for k, t in terms.items()}
                system.append((tuple(excess.get(a.id, F(0)) for a in live), -sum((q * excess.get(k, 0) for k, q in fixed.items()), F(0))))
            if unproven or (not live and any(b < 0 for _, b in system)):
                continue
            yield dict(funded=bool(active), system=system, spend=spend, outcomes=output, value=worth)


def referee(problem):
    """Exact optimum. For ratios also the largest outcome total and the smallest spend at that ratio.

    least_spend is None when arbitrarily small purchases keep the ratio, so no smallest one exists.
    """
    found = [r for r in regions(problem) if not r["system"] or extreme(r["system"], *r["spend"], "min") is not None]
    result = dict(feasible=bool(found), primary=None, least_spend=None, most_outcomes=None)
    if not found:
        return result
    if problem.objective != "min_cost_per_outcome":
        key, sense = {"max_outcomes": ("outcomes", "max"), "max_net_value": ("value", "max"), "min_spend": ("spend", "min")}[problem.objective]
        pick = max if sense == "max" else min
        best = result["primary"] = pick(extreme(r["system"], *r[key], sense) for r in found)
        sign = -1 if sense == "max" else 1
        ends = []
        for r in found:
            cost, base = r[key]
            at = r["system"] + [(tuple(sign * c for c in cost), sign * (best - base))]
            if extreme(at, *r["spend"], "min") is not None:
                ends.append(extreme(at, *r["spend"], "min"))
        result["least_spend"] = min(ends)
        return result
    ratios = []
    for r in found:
        (c, c0), (q, q0) = r["spend"], r["outcomes"]
        # y = x*t and Q(x)*t = 1. Minimize C(x)*t. The last variable is t.
        rows = [((*a, -F(b)), F(0)) for a, b in r["system"]]
        rows += [((*q, q0), F(1)), ((*(-v for v in q), -q0), F(-1)), ((*(F(0) for _ in q), F(-1)), F(0))]
        low = extreme(rows, (*c, c0), 0, "min")
        if low is not None:
            ratios.append(low)
    if not ratios:
        return result
    best = result["primary"] = min(ratios)
    spends, totals = [], []
    for r in found:
        (c, c0), (q, q0) = r["spend"], r["outcomes"]
        face = tuple(x - best * y for x, y in zip(c, q))
        at = r["system"] + [(face, best * q0 - c0), (tuple(-v for v in face), c0 - best * q0)]
        top = extreme(at, q, q0, "max")
        if top:  # a region whose optimal face is only the empty purchase cannot supply a funded plan
            totals.append(top)
            spends.append(extreme(at, c, c0, "min"))
    result["most_outcomes"] = max(totals)
    result["least_spend"] = min(spends) or None
    return result


def ladder(region, system, stages):
    """Best attainable value of each stage in turn within one closed region, larger is better."""
    reached = []
    for name in stages:
        (cost, base), sign = {"max_outcomes": (region["outcomes"], 1), "max_net_value": (region["value"], 1),
                              "min_spend": (region["spend"], -1)}[name]
        gain, start = tuple(sign * c for c in cost), sign * base
        top = extreme(system, gain, start, "max")
        if top is None:
            return None
        reached.append(top)
        system = system + [(tuple(-g for g in gain), start - top)]
    return tuple(reached)


def ordered_optimum(problem):
    """The best attainable vector of client priorities, the sizing policy and least spend. None if no plan attains one."""
    stages = [s for s in (problem.objective, *problem.secondary) if s != "min_cost_per_outcome"]
    if problem.objective == "min_cost_per_outcome" and problem.sizing == "max_outcomes" and not {"max_outcomes", "min_spend"} & set(stages):
        stages.append("max_outcomes")
    stages += [] if "min_spend" in stages else ["min_spend"]
    found = list(regions(problem))
    if problem.objective != "min_cost_per_outcome":
        return max(filter(None, (ladder(r, r["system"], stages) for r in found)), default=None)
    best = referee(problem)["primary"]
    if best is None:
        return None
    by = {a.id: a for a in problem.actions}
    anchored, small = [], []
    for r in found:
        (c, c0), (q, q0) = r["spend"], r["outcomes"]
        face = tuple(x - best * y for x, y in zip(c, q))
        at = r["system"] + [(face, best * q0 - c0), (tuple(-v for v in face), c0 - best * q0)]
        if not extreme(at, q, q0, "max"):
            continue
        # A region that also contains the empty purchase has plans of every smaller size.
        (anchored if extreme(at, c, c0, "min") else small).append((r, at))
    champion = max((ladder(r, at, stages) for r, at in anchored), default=None)
    for r, at in small:
        # Any funded plan here that ties every earlier stage and exceeds this one beats the champion.
        # Scaling such a plan down approaches zero in every stage, so a negative champion stage loses.
        if champion is None:
            top = ladder(r, at, stages)
            if top[0] > 0:
                champion = top
                continue
            return None
        system = at
        for name, reached in zip(stages, champion):
            (cost, base), sign = {"max_outcomes": (r["outcomes"], 1), "max_net_value": (r["value"], 1),
                                  "min_spend": (r["spend"], -1)}[name]
            gain = tuple(sign * v for v in cost)
            if not extreme(system, *r["outcomes"], "max"):
                break
            if extreme(system, gain, sign * base, "max") > reached:
                if reached < 0:
                    return None
                champion = ladder(r, at, stages)
                break
            system = system + [(tuple(-g for g in gain), sign * base - reached)]
    return champion
