"""Independent finite-domain oracle for synthetic benchmark fixtures."""

from fractions import Fraction as F
from itertools import product
from math import prod

from .model import Gate


def best(problem, maximum_grid=100_000):
    """Return (quantities, primary optimum, grid size). Exhaust every small integer grid."""
    actions = sorted(problem.actions, key=lambda action: (action.preference, action.id))
    if any(not action.integer for action in actions):
        raise ValueError("oracle needs an integer grid")
    size = prod(int(a.maximum) + 1 for a in actions)
    if size > maximum_grid:
        raise ValueError("oracle grid limit")
    best_values, winner, value = None, None, None
    for quantities in product(*(range(int(a.maximum) + 1) for a in actions)):
        selected = {a.id: q for a, q in zip(actions, quantities) if q}
        spend, outcomes, gross = F(), F(), F()
        placements = {}
        permitted = True
        for a, q in zip(actions, quantities):
            if q == 0:
                continue
            if q < a.minimum or a.outcomes is None or not a.sources:
                permitted = False
                break
            for gate in a.gates:
                if isinstance(gate, Gate):
                    permitted &= bool(gate.sources) and gate.status == "approved"
                elif gate.sources and gate.numerator is not None and gate.denominator and gate.denominator[0]:
                    if gate.operator == "<=":
                        permitted &= F(gate.numerator[1]) / gate.denominator[0] <= gate.limit
                    else:
                        permitted &= F(gate.numerator[0]) / gate.denominator[1] >= gate.limit
                else:
                    permitted = False
            amount = q * a.outcomes
            outcome = amount // 1 if a.floor_outcomes else amount
            if "max_net_value" in (problem.objective, *problem.secondary) and a.value_per_outcome is None:
                permitted = False
            gross += outcome * (a.value_per_outcome or 0)
            outcomes += outcome
            for place, price in a.legs:
                placements[place] = placements.get(place, F()) + q * price
                spend += q * price
        if not permitted or not problem.minimum_spend <= spend <= problem.budget or outcomes < problem.minimum_outcomes:
            continue
        if any(sum(placements.get(place, 0) for place in cap.placements) > cap.cents for cap in problem.caps):
            continue
        if any(sum(bool(set(g) & selected.keys()) for g in c.groups) > c.maximum for c in problem.choices):
            continue
        if any(left in selected and right not in selected for left, right in problem.requires):
            continue
        for pool in problem.pools:
            n, d, active = F(), F(), False
            for key, audit in pool.terms:
                if key not in selected:
                    continue
                active = True
                q = selected[key]
                if not pool.sources or not audit.sources or audit.numerator is None or not audit.denominator or not audit.denominator[0]:
                    permitted = False
                    break
                n += q * audit.numerator[1 if pool.operator == "<=" else 0]
                d += q * audit.denominator[0 if pool.operator == "<=" else 1]
            if active and (not d or (n / d > pool.limit if pool.operator == "<=" else n / d < pool.limit)):
                permitted = False
        if not permitted or (problem.objective == "min_cost_per_outcome" and not outcomes):
            continue
        scores = {"max_outcomes": outcomes, "min_spend": -spend, "max_net_value": gross - spend,
                  "min_cost_per_outcome": -spend / outcomes if outcomes else None}
        stages = [problem.objective, *problem.secondary]
        if problem.objective == "min_cost_per_outcome" and problem.sizing == "max_outcomes" and "min_spend" not in stages and "max_outcomes" not in stages:
            stages.append("max_outcomes")
        numeric = tuple(scores[o] for o in stages)
        rank = (*numeric, -spend, *quantities)
        if best_values is None or rank > best_values:
            best_values, winner = rank, selected
            value = -numeric[0] if problem.objective.startswith("min_") else numeric[0]
    return winner, value, size
