"""Recompute candidate feasibility and scores from typed inputs, without the solver."""

from dataclasses import dataclass
from fractions import Fraction

from .model import Gate, exact, validate


@dataclass(frozen=True)
class Finding:
    id: str
    status: str
    observed: Fraction | None
    limit: Fraction | None
    operator: str | None
    sources: tuple[str, ...] = ()

    @property
    def slack(self):
        if self.observed is None or self.limit is None:
            return None
        return self.limit - self.observed if self.operator == "<=" else self.observed - self.limit

    @property
    def binding(self):
        return self.status == "satisfied" and self.slack == 0


@dataclass(frozen=True)
class Verification:
    feasible: bool
    objective_defined: bool
    spend: Fraction
    outcomes: Fraction
    net_value: Fraction | None
    placements: dict
    findings: tuple[Finding, ...]

    def value(self, objective):
        if objective == "max_outcomes":
            return self.outcomes
        if objective == "max_net_value":
            return self.net_value
        if objective == "min_spend":
            return self.spend
        if objective == "min_cost_per_outcome":
            return self.spend / self.outcomes if self.outcomes > 0 else None
        raise ValueError(objective)


def verify(problem, quantities):
    """Financial verification over original records. No claims about optimality."""
    findings = []
    spend, outcomes, net = Fraction(), Fraction(), Fraction()
    value_known, placements = True, {}

    def compare(key, left, operator, right, sources=(), active=True):
        if not active:
            status = "inactive"
        elif left is None:
            status = "unknown"
        else:
            passed = left <= right if operator == "<=" else left >= right
            status = "satisfied" if passed else "violated"
        findings.append(Finding(key, status, None if left is None else Fraction(left), Fraction(right), operator, sources))

    def evidence(key, status, sources, active):
        findings.append(Finding(key, status if active else "inactive", None, None, None, sources))

    issue = validate(problem)
    if issue:
        evidence(issue[1], "violated", (), True)
        return Verification(False, False, spend, outcomes, None, placements, tuple(findings))

    actions = {action.id: action for action in problem.actions}
    amounts = dict.fromkeys(actions, Fraction())
    for key, quantity in quantities.items():
        if key not in actions or not exact(quantity):
            evidence(f"quantity:{key}", "violated", (), True)
        else:
            amounts[key] = Fraction(quantity)
    for key, action in sorted(actions.items()):
        amount = amounts[key]
        active = amount > 0
        compare(f"nonnegative:{key}", amount, ">=", 0)
        compare(f"upper:{key}", amount, "<=", action.maximum, action.sources)
        if action.minimum:
            compare(f"minimum:{key}", amount, ">=", action.minimum, action.sources, active)
        if action.integer and amount.denominator != 1:
            evidence(f"whole_units:{key}", "violated", action.sources, True)
        if active:
            if action.outcomes is None or not action.sources:
                evidence(f"outcome_evidence:{key}", "unknown", action.sources, True)
            projection = amount * (action.outcomes or 0)
            if action.floor_outcomes:
                projection = projection // 1
            outcomes += projection
            if action.value_per_outcome is None:
                value_known = False
                if "max_net_value" in (problem.objective, *problem.secondary):
                    evidence(f"value_evidence:{key}", "unknown", action.sources, True)
            else:
                net += projection * action.value_per_outcome
        for placement, cents in action.legs:
            booked = amount * cents
            if booked:
                placements[placement] = placements.get(placement, Fraction()) + booked
                spend += booked
        for gate in action.gates:
            if isinstance(gate, Gate):
                status = {"approved": "satisfied", "rejected": "violated"}.get(gate.status, "unknown")
                evidence(f"{key}:{gate.id}", status if gate.sources else "unknown", gate.sources, active)
                continue
            rate = None
            if gate.sources and gate.numerator is not None and gate.denominator and gate.denominator[0] > 0:
                rate = (Fraction(gate.numerator[1]) / gate.denominator[0] if gate.operator == "<="
                        else Fraction(gate.numerator[0]) / gate.denominator[1])
            compare(f"{key}:{gate.id}", rate, gate.operator, gate.limit, gate.sources, active)
    compare("budget", spend, "<=", problem.budget)
    if problem.minimum_spend:
        compare("minimum_spend", spend, ">=", problem.minimum_spend)
    if problem.minimum_outcomes:
        compare("minimum_outcomes", outcomes, ">=", problem.minimum_outcomes)
    for cap in sorted(problem.caps, key=lambda c: c.id):
        compare(cap.id, sum(placements.get(key, 0) for key in cap.placements), "<=", cap.cents, cap.sources)
    for group in sorted(problem.choices, key=lambda g: g.id):
        used = sum(any(amounts[key] > 0 for key in member) for member in group.groups)
        compare(group.id, used, "<=", group.maximum)
    for left, right in sorted(problem.requires):
        evidence(f"requires:{left}:{right}", "satisfied" if amounts[right] > 0 else "violated", (), amounts[left] > 0)
    for pool in sorted(problem.pools, key=lambda p: p.id):
        active = [(amounts[key], audit) for key, audit in pool.terms if amounts[key] > 0]
        rate = None
        if active and pool.sources and all(a.sources and a.numerator is not None and a.denominator and a.denominator[0] > 0 for _, a in active):
            high = pool.operator == "<="
            numerator = sum(amount * audit.numerator[int(high)] for amount, audit in active)
            denominator = sum(amount * audit.denominator[int(not high)] for amount, audit in active)
            rate = Fraction(numerator) / denominator
        compare(pool.id, rate, pool.operator, pool.limit, pool.sources, bool(active))
    feasible = all(f.status not in ("violated", "unknown") for f in findings)
    defined = (problem.objective != "min_cost_per_outcome" or outcomes > 0) and (
        problem.objective != "max_net_value" or value_known
    )
    return Verification(feasible, defined, spend, outcomes, net - spend if value_known else None,
                        dict(sorted(placements.items())), tuple(findings))
