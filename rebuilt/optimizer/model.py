"""Public input contract. Money is expressed in cents, including rational cents."""

from dataclasses import dataclass
from fractions import Fraction
from typing import Literal

Exact = int | Fraction
Objective = Literal["max_outcomes", "max_net_value", "min_spend", "min_cost_per_outcome"]
# Which size to recommend when every size has the same best cost per outcome and the client states no priority.
# This is a business reading of such a request. Minimizing unit cost alone does not settle it.
SIZING = ("max_outcomes", "least_spend", "review")
DEFAULT_SIZING = "max_outcomes"


@dataclass(frozen=True)
class Gate:
    id: str
    status: Literal["approved", "rejected", "unknown"]
    sources: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class Audit:
    id: str
    operator: Literal["<=", ">="]
    limit: Exact
    numerator: tuple[Exact, Exact] | None
    denominator: tuple[Exact, Exact] | None
    sources: tuple[str, ...]


@dataclass(frozen=True)
class Action:
    id: str
    # Each leg is (placement ID, cents per unit). Bundle selectors have maximum=1.
    legs: tuple[tuple[str, Exact], ...]
    maximum: Exact
    integer: bool
    outcomes: Exact | None
    sources: tuple[str, ...]
    value_per_outcome: Exact | None = None
    minimum: Exact = 0  # If used, purchase at least this many units.
    floor_outcomes: bool = False
    gates: tuple[Gate | Audit, ...] = ()
    preference: int = 0  # Among plans equal on every objective, lower numbers are filled first, then lower IDs.

    @property
    def cents(self) -> Exact:
        return sum(amount for _, amount in self.legs)


@dataclass(frozen=True)
class Cap:
    id: str
    placements: tuple[str, ...]
    cents: Exact
    sources: tuple[str, ...] = ()


@dataclass(frozen=True)
class Choice:
    id: str
    # One bundle can activate several groups when its legs authorize that structure.
    groups: tuple[tuple[str, ...], ...]
    maximum: int = 1


@dataclass(frozen=True)
class Pool:
    id: str
    operator: Literal["<=", ">="]
    limit: Exact
    # Only authorized additive counts per unit. Do not use historical proportions as volume.
    terms: tuple[tuple[str, Audit], ...]
    sources: tuple[str, ...]


@dataclass(frozen=True)
class Problem:
    id: str
    budget: Exact
    objective: Objective
    actions: tuple[Action, ...]
    domain: Literal["cents", "rational"] = "cents"
    minimum_spend: Exact = 0
    minimum_outcomes: Exact = 0
    caps: tuple[Cap, ...] = ()
    choices: tuple[Choice, ...] = ()
    requires: tuple[tuple[str, str], ...] = ()
    pools: tuple[Pool, ...] = ()
    secondary: tuple[Objective, ...] = ()
    sizing: str = DEFAULT_SIZING  # Used only for cost per outcome, and only if secondary states no size.


@dataclass(frozen=True)
class Limits:
    nodes: int = 256
    active_sets: int = 150_000
    seconds: float | None = None
    alternatives: int = 12


def exact(number):
    return type(number) in (int, Fraction)


def sizing_source(problem):
    """Who decides the size of a cost-per-outcome plan: the client's stated priority, the policy, or no one yet."""
    if problem.objective != "min_cost_per_outcome":
        return None
    if {"max_outcomes", "min_spend"} & set(problem.secondary):
        return "client"
    return "review" if problem.sizing == "review" else "default_policy"


def audit_bounds(audit):
    """Validate intervals and select the conservative corner for this operator."""
    if not audit.sources or audit.numerator is None or audit.denominator is None:
        return None
    if audit.denominator[0] <= 0:
        return None
    if audit.operator == "<=":
        return audit.numerator[1], audit.denominator[0]
    return audit.numerator[0], audit.denominator[1]


def validate(problem):
    objectives = {"max_outcomes", "max_net_value", "min_spend", "min_cost_per_outcome"}
    order = (problem.objective, *problem.secondary)
    if set(order) - objectives or "min_cost_per_outcome" in problem.secondary:
        return "unsupported", "unsupported objective or secondary ratio"
    if len(set(order)) != len(order):
        return "invalid_input", "duplicate objective stages"
    if problem.sizing not in SIZING:
        return "unsupported", "unknown sizing policy"
    if problem.domain not in ("cents", "rational"):
        return "unsupported", "unknown monetary domain"
    amounts = (problem.budget, problem.minimum_spend, *(cap.cents for cap in problem.caps))
    if any(not exact(value) or value < 0 for value in (*amounts, problem.minimum_outcomes)):
        return "invalid_input", "amounts and minimum outcomes must be exact and nonnegative"
    if problem.domain == "cents" and any(Fraction(value).denominator != 1 for value in amounts):
        return "invalid_input", "bookable amounts must use whole cents"
    ids = {action.id for action in problem.actions}
    if len(ids) != len(problem.actions) or "" in ids:
        return "invalid_input", "action IDs must be nonempty and unique"
    global_ids = [cap.id for cap in problem.caps] + [choice.id for choice in problem.choices] + [pool.id for pool in problem.pools]
    if len(set(global_ids)) != len(global_ids) or not all(global_ids):
        return "invalid_input", "constraint IDs must be nonempty and unique"
    for action in problem.actions:
        fields = (action.maximum, action.minimum, *(cents for _, cents in action.legs))
        if any(not exact(value) or value < 0 for value in fields) or not action.legs or any(
            not placement or cents <= 0 for placement, cents in action.legs
        ):
            return "invalid_input", f"{action.id} has invalid quantity or cost"
        if type(action.preference) is not int:
            return "invalid_input", f"{action.id} has an invalid preference"
        if action.maximum < action.minimum or len(dict(action.legs)) != len(action.legs):
            return "invalid_input", f"{action.id} has incompatible bounds or duplicate legs"
        if action.integer and any(Fraction(value).denominator != 1 for value in (action.minimum, action.maximum)):
            return "invalid_input", f"{action.id} has a fractional integer quantity bound"
        if problem.domain == "cents" and (not action.integer or any(
            Fraction(cents).denominator != 1 for _, cents in action.legs
        )):
            return "invalid_input", f"{action.id} does not use integer quantities and cent-denominated legs"
        if action.outcomes is not None and (not exact(action.outcomes) or action.outcomes < 0):
            return "invalid_input", f"{action.id} has invalid projected outcomes"
        if action.value_per_outcome is not None and not exact(action.value_per_outcome):
            return "invalid_input", f"{action.id} has invalid value per outcome"
    placements = {placement for action in problem.actions for placement, _ in action.legs}
    if any(set(cap.placements) - placements or len(set(cap.placements)) != len(cap.placements) for cap in problem.caps):
        return "invalid_input", "cap includes an unknown or duplicate placement"
    for choice in problem.choices:
        if type(choice.maximum) is not int or choice.maximum < 0 or any(
            not group or set(group) - ids for group in choice.groups
        ):
            return "invalid_input", f"{choice.id} has invalid choice groups"
    by_id = {action.id: action for action in problem.actions}
    for left, right in problem.requires:
        if left not in ids or right not in ids or left == right:
            return "invalid_input", "invalid purchase prerequisite"
        if not by_id[right].integer and not by_id[right].minimum:
            return "unsupported", f"{right} needs an explicit minimum for continuous activation"
    for pool in problem.pools:
        members = [name for name, _ in pool.terms]
        if not members or set(members) - ids or len(members) != len(set(members)):
            return "invalid_input", f"{pool.id} has invalid pool members"
    audits = [g for a in problem.actions for g in a.gates if isinstance(g, Audit)]
    audits += [audit for pool in problem.pools for _, audit in pool.terms]
    for operator, limit in [(a.operator, a.limit) for a in (*audits, *problem.pools)]:
        if operator not in ("<=", ">=") or not exact(limit) or not 0 <= limit <= 1:
            return "invalid_input", "invalid protective rate or threshold"
    for audit in audits:
        for bounds in (audit.numerator, audit.denominator):
            if bounds is not None and (len(bounds) != 2 or any(not exact(n) or n < 0 for n in bounds) or bounds[0] > bounds[1]):
                return "invalid_input", f"{audit.id} has invalid observation bounds"
        if audit.numerator and audit.denominator and audit.numerator[1] > audit.denominator[1]:
            return "invalid_input", f"{audit.id} allows more events than its largest cohort"
    return None


def blocked(problem, action):
    """Compilation-side gate policy. The verifier recomputes it separately."""
    reasons = []
    if action.outcomes is None or not action.sources:
        reasons.append(("unknown", "outcome_evidence", ()))
    if "max_net_value" in (problem.objective, *problem.secondary) and action.value_per_outcome is None:
        reasons.append(("unknown", "value_evidence", ()))
    for gate in action.gates:
        if isinstance(gate, Gate):
            status = gate.status if gate.sources else "unknown"
            if status != "approved":
                reasons.append((status, gate.id, gate.sources))
        else:
            bounds = audit_bounds(gate)
            if bounds is None:
                reasons.append(("unknown", gate.id, gate.sources))
            else:
                numerator, denominator = bounds
                if (numerator > gate.limit * denominator if gate.operator == "<=" else numerator < gate.limit * denominator):
                    reasons.append(("rejected", gate.id, gate.sources))
    for pool in problem.pools:
        for name, audit in pool.terms:
            if name == action.id and (not pool.sources or audit_bounds(audit) is None):
                reasons.append(("unknown", pool.id, pool.sources))
    return reasons
