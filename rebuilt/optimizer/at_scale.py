"""Are the solver's claims still true on problems too large to finish? References for 6 to 14 placements.

The question is whether a work limit only costs a proof, or can also make a status, bound or proof wrong.
Nothing here uses the solver's corners, branches or bounds:
- continuous problems are settled by an exact simplex method with Bland's rule,
- whole-unit problems by trying every combination.

Run from code/: python -B -X utf8 -m optimizer.at_scale
"""

import json
import random
import sys
from collections import Counter
from fractions import Fraction as F
from itertools import product

from .model import Action, Cap, Limits, Problem
from .solve import solve

RATIO = "min_cost_per_outcome"
LIMITS = [Limits(nodes=n) for n in (1, 2, 5, 20)] + [Limits(active_sets=n) for n in (0, 1, 10, 100, 1000, 5000, 20_000)]


def simplex(gain, rows):
    """Exact maximum of gain.x over x >= 0 and rows (a, b) meaning a.x <= b, with every b >= 0."""
    n, m = len(gain), len(rows)
    table = [[F(v) for v in a] + [F(int(i == j)) for j in range(m)] + [F(b)] for i, (a, b) in enumerate(rows)]
    cost, basis, value = [F(v) for v in gain] + [F()] * m, list(range(n, n + m)), F()
    while True:
        enter = next((j for j, c in enumerate(cost) if c > 0), None)
        if enter is None:
            return value
        leave = min(((row[-1] / row[enter], basis[i], i) for i, row in enumerate(table) if row[enter] > 0), default=None)
        if leave is None:
            raise ValueError("unbounded")
        i = leave[2]
        pivot = table[i][enter]
        table[i] = [v / pivot for v in table[i]]
        for k, row in enumerate(table):
            if k != i and row[enter]:
                table[k] = [v - row[enter] * w for v, w in zip(row, table[i])]
        factor = cost[enter]
        cost, value = [v - factor * w for v, w in zip(cost, table[i])], value + factor * table[i][-1]
        basis[i] = enter


def system(problem):
    rows = [([a.cents for a in problem.actions], problem.budget)]
    rows += [([sum(c for p, c in a.legs if p in cap.placements) for a in problem.actions], cap.cents) for cap in problem.caps]
    return rows + [([int(i == j) for j in range(len(problem.actions))], a.maximum) for i, a in enumerate(problem.actions)]


def fluid_truth(problem):
    """(best value, largest outcomes at the best ratio). The ratio is found by repeated improvement and ends with its own proof."""
    rows, spend, made = system(problem), [a.cents for a in problem.actions], [F(a.outcomes) for a in problem.actions]
    if problem.objective == "max_outcomes":
        return simplex(made, rows), None
    if problem.objective == "max_net_value":
        return simplex([q * a.value_per_outcome - c for q, c, a in zip(made, spend, problem.actions)], rows), None
    # No cap here needs a purchase, so the cheapest single placement with room gives the best ratio.
    room = lambda i: min(b / F(a[i]) for a, b in rows if a[i])
    ratio = min(F(c) / q for i, (c, q) in enumerate(zip(spend, made)) if q and room(i) > 0)
    assert simplex([ratio * q - c for q, c in zip(made, spend)], rows) == 0
    return ratio, simplex(made, rows + [([c - ratio * q for c, q in zip(spend, made)], 0)])


def whole_truth(problem):
    rows, best, most = system(problem), None, None
    for x in product(*(range(int(a.maximum) + 1) for a in problem.actions)):
        if any(sum(c * v for c, v in zip(a, x) if v) > b for a, b in rows):
            continue
        spend = sum(a.cents * v for a, v in zip(problem.actions, x) if v)
        each = [(a.outcomes * v // 1 if a.floor_outcomes else a.outcomes * v) for a, v in zip(problem.actions, x)]
        made = sum(each)
        if problem.objective == RATIO:
            if made and (best is None or (-F(spend) / made, made) > best):
                best = (-F(spend) / made, made)
        else:
            value = made if problem.objective == "max_outcomes" else sum(q * a.value_per_outcome for q, a in zip(each, problem.actions)) - spend
            best = (value, None) if best is None or value > best[0] else best
    if best is None:
        return None, None
    return (-best[0], best[1]) if problem.objective == RATIO else best


def problems(seed):
    """Crossed caps, about half as many as placements, as in the published scaling table."""
    for kind, sizes, count in (("continuous", (6, 8, 10, 12, 14), 6), ("bookings", (6, 8, 10, 12), 6), ("few_units", (6, 8), 4), ("rounded_units", (6, 8), 4)):
        for size in sizes:
            for n in range(count):
                rng = random.Random(f"{seed}/{kind}/{size}/{n}")
                names = [f"p{i:02}" for i in range(size)]
                fluid = kind == "continuous"
                price = lambda: 1 if fluid else rng.randint(500, 6000)
                top = 10_000 if fluid else 1 if kind == "bookings" else 2
                actions = []
                for name in names:
                    cents = price()
                    actions.append(Action(name, ((name, cents),), top, not fluid, cents * F(rng.randint(20, 400), rng.randint(8000, 30_000)), ("synthetic",),
                                          value_per_outcome=rng.randint(20, 400), floor_outcomes=kind == "rounded_units"))
                caps = tuple(Cap(f"c{i}", tuple(rng.sample(names, size // 2)), rng.randint(2000, 9000)) for i in range(size // 2))
                yield kind, size, Problem(f"{kind}-{size}-{n}", 15_000, ("max_outcomes", RATIO, "max_net_value")[n % 3], tuple(actions), "rational" if fluid else "cents", caps=caps)


def faults(problem, result, truth):
    """Everything in one result that contradicts the reference."""
    best, most = truth
    status, bound, value = result["status"], result["bound"]["value"], result["primary_objective"]["value"]
    claimed = status in ("optimal", "optimal_primary")
    upper = result["bound"]["direction"] == "upper"
    out = ["wrong optimum claimed"] * (claimed and value != best)
    out += ["proof flag disagrees with status"] * (result["primary_objective"]["proven"] != claimed)
    out += ["bound excludes the optimum"] * (bound is not None and best is not None and (bound < best if upper else bound > best))
    out += ["plan beats the optimum"] * (value is not None and (value > best if upper else value < best))
    out += ["false statement that nothing is possible"] * (status in ("infeasible", "no_supported_spend") and best is not None)
    top = result["sizing"].get("maximum_outcomes")
    out += ["wrong largest size"] * bool(top and top["verification"].outcomes != most)
    out += ["money released without a proof"] * bool(result["allocations"] and not claimed)
    return out


def run(seed=2026121612, limits=LIMITS, chosen=None, default=True):
    table, found, tally = {}, [], Counter()
    for kind, size, problem in chosen or problems(seed):
        truth = (fluid_truth if kind == "continuous" else whole_truth)(problem)
        row = table.setdefault(f"{kind}, {size} placements", Counter())
        for limit in (*[Limits()] * default, *limits):
            result = solve(problem, limit)
            wrong = faults(problem, result, truth)
            found += [dict(problem=problem.id, limit=str(limit), faults=wrong)] if wrong else []
            tally["results"] += 1
            tally["stopped early"] += result["status"] in ("feasible_unproven", "no_solution_found")
            tally["claimed optimal"] += result["status"] in ("optimal", "optimal_primary")
            tally["bounds checked"] += result["bound"]["value"] is not None
            if limit == Limits():
                row["problems"] += 1
                row["proven"] += result["primary_objective"]["proven"]
                row["no bound"] += result["bound"]["value"] is None
    return dict(seed=seed, counts=dict(tally), contradictions=found, at_default_limits={k: dict(v) for k, v in table.items()})


if __name__ == "__main__":
    report = run(*map(int, sys.argv[1:2]))
    print(json.dumps(report, indent=1))
    sys.exit(bool(report["contradictions"]))
