"""Compile typed constraints to a bounded relaxation and exact disjunctions."""

from fractions import Fraction as F
from math import ceil, floor

from .model import audit_bounds, blocked
from .search import dot, restrict


class Program:
    def __init__(self, problem):
        self.problem = problem
        self.actions = tuple(sorted(problem.actions, key=lambda action: (action.preference, action.id)))
        self.index = {action.id: i for i, action in enumerate(self.actions)}
        self.gates = {action.id: blocked(problem, action) for action in self.actions}
        self.last = 1  # -1 reverses only the final tie-break, to look for a second optimum.
        caps = sorted(problem.caps, key=lambda cap: cap.id)
        upper = [self.upper_bound(action, caps) for action in self.actions]
        bounds = [(F(), F(limit)) for limit in upper]
        self.integer = [i for i, action in enumerate(self.actions) if action.integer]
        self.floors = {}
        for i, action in enumerate(self.actions):
            if action.floor_outcomes and action.outcomes:
                self.floors[i] = len(bounds)
                self.integer.append(len(bounds))
                bounds.append((F(), F(floor(upper[i] * action.outcomes))))
        self.bounds = tuple(bounds)
        spend, outcomes, value = {}, {}, {}
        for i, action in enumerate(self.actions):
            spend[i] = action.cents
            outcome_index = self.floors.get(i, i)
            outcomes[outcome_index] = 1 if i in self.floors else (action.outcomes or 0)
            value[outcome_index] = outcomes[outcome_index] * (action.value_per_outcome or 0)
            value[i] = value.get(i, 0) - spend[i]
        self.spend = self.vector(spend)
        self.outcomes = self.vector(outcomes)
        self.net_value = self.vector(value)
        self.rows = [(self.spend, F(problem.budget))]
        if problem.minimum_spend:
            self.rows.append((tuple(-v for v in self.spend), -F(problem.minimum_spend)))
        if problem.minimum_outcomes:
            self.rows.append((tuple(-v for v in self.outcomes), -F(problem.minimum_outcomes)))
        for cap in caps:
            members = set(cap.placements)
            self.rows.append((self.vector({i: sum(c for key, c in action.legs if key in members)
                                           for i, action in enumerate(self.actions)}), F(cap.cents)))
        for i, outcome_index in self.floors.items():
            coef = F(self.actions[i].outcomes)
            self.rows.extend(((self.vector({outcome_index: 1, i: -coef}), F()),
                              (self.vector({outcome_index: -1, i: coef}), 1 - F(1, coef.denominator))))
        for pool in sorted(problem.pools, key=lambda pool: pool.id):
            coefs = {}
            for name, audit in pool.terms:
                if self.gates[name]:
                    continue
                if pool.operator == "<=":
                    margin = audit.numerator[1] - pool.limit * audit.denominator[0]
                else:
                    margin = pool.limit * audit.denominator[1] - audit.numerator[0]
                coefs[self.index[name]] = margin
            self.rows.append((self.vector(coefs), F()))
        self.requires = tuple(sorted(problem.requires))
        self.choices = tuple(sorted(problem.choices, key=lambda choice: choice.id))

    def upper_bound(self, action, caps):
        if self.gates[action.id]:
            return 0
        room = min(F(action.maximum), F(self.problem.budget) / action.cents)
        for cap in caps:
            covered = sum(cents for placement, cents in action.legs if placement in cap.placements)
            if covered:
                room = min(room, F(cap.cents) / covered)
        return floor(room) if action.integer else room

    def vector(self, coefficients):
        return tuple(F(coefficients.get(i, 0)) for i in range(len(self.bounds)))

    def quantities(self, point):
        return {action.id: amount for action, amount in zip(self.actions, point) if amount}

    def objective_values(self, point):
        return dot(self.spend, point), dot(self.outcomes, point), dot(self.net_value, point)

    def linear_rank(self, objectives, point):
        spending, outcomes, value = self.objective_values(point)
        scores = {"max_outcomes": outcomes, "max_net_value": value, "min_spend": -spending}
        return tuple(scores[name] for name in objectives) + self.order(point)

    def order(self, point):
        return point[:len(self.actions)] if self.last > 0 else tuple(-v for v in point[:len(self.actions)])

    def ratio_rank(self, point):
        spending, outcomes, _ = self.objective_values(point)
        return (-spending / outcomes, outcomes, -spending, *self.order(point)) if outcomes > 0 else None

    def branches(self, bounds, point):
        for i, action in enumerate(self.actions):
            if 0 < point[i] < action.minimum:
                return (restrict(bounds, i, high=0), restrict(bounds, i, low=F(action.minimum)))
        for choice in self.choices:
            groups = [tuple(sorted(self.index[name] for name in group)) for group in choice.groups]
            active = sorted(group for group in groups if any(point[i] > 0 for i in group))
            if len(active) > choice.maximum:
                return tuple(self.disable(bounds, group) for group in active[:choice.maximum + 1])
        for left, right in self.requires:
            i, j = self.index[left], self.index[right]
            if point[i] > 0 and not point[j]:
                action = self.actions[j]
                minimum = max(int(action.integer), action.minimum)
                return (restrict(bounds, i, high=0), restrict(bounds, j, low=F(minimum)))
        # A rounded count takes far fewer values than the cents behind it, so settle it first.
        for i in (*self.floors.values(), *self.integer):
            if point[i].denominator != 1:
                low = floor(point[i])
                return (restrict(bounds, i, high=low), restrict(bounds, i, low=low + 1))
        return None

    def tighten(self, bounds):
        """Bounds implied by count = floor(rate * units). Units are whole, so each side rounds inward."""
        for i, count in self.floors.items():
            rate = F(self.actions[i].outcomes)
            bounds = restrict(bounds, count, low=F(floor(bounds[i][0] * rate)), high=F(floor(bounds[i][1] * rate)))
            least, most = bounds[count]
            bounds = restrict(bounds, i, low=F(ceil(least / rate)), high=F(ceil((most + 1) / rate) - 1))
        return bounds

    @staticmethod
    def disable(bounds, group):
        for i in group:
            bounds = restrict(bounds, i, high=0)
        return bounds
