"""Compare two interpretations by what they demand and by what they would buy."""
from dataclasses import dataclass, field
from fractions import Fraction as F

from optimizer.model import Limits, blocked
from optimizer.solve import solve

from .formulate import Unformulated, formulate
from .schema import TYPES

ASPECTS = ('eligibility', 'hard_constraints', 'feasibility', 'objective', 'sizing', 'allocations', 'projected_outcomes', 'safety')


@dataclass(frozen=True)
class Plan:
    problem: object = None
    result: dict | None = None
    fault: str = ''

    @property
    def solved(self):
        return self.result is not None and self.result['status'] in ('optimal', 'no_supported_spend')

    @property
    def booking(self):
        return {k: v / 100 for k, v in self.result['allocations'].items() if v} if self.solved else None

    @property
    def outcomes(self):
        return F(0) if not self.solved or self.result['incumbent'] is None else self.result['incumbent'].outcomes


@dataclass(frozen=True)
class Comparison:
    missing: tuple                  # requirements only the second reading has
    extra: tuple                    # requirements only the production reading has
    kind: str                       # same, harmless, material or undetermined
    aspects: dict = field(default_factory=dict)
    production: Plan = Plan()
    independent: Plan = Plan()
    note: str = ''


def plan(case, reading, observations=(), limits=Limits()):
    try:
        problem = formulate(case, reading, observations)
    except Unformulated as e:
        return Plan(fault=str(e))
    return Plan(problem, solve(problem, limits))


def constraints(problem):
    """Limits without their names, so that two ways of writing the same limit count as one."""
    return ({(tuple(sorted(c.placements)), c.cents) for c in problem.caps}, {(frozenset(c.groups), c.maximum) for c in problem.choices if len(c.groups) > c.maximum},
            {(a.id, a.maximum, a.cents, a.floor_outcomes) for a in problem.actions})


def barred(problem):
    return {a.id for a in problem.actions if blocked(problem, a)}


def compare(case, production, independent, observations=(), limits=Limits()):
    """The same optimizer solves both sides. That shows what a difference in reading is worth. It is not a second opinion on the optimizer."""
    mine, theirs = {q.key: q for q in independent.requirements if q.kind != 'context'}, {q.key: q for q in production.requirements}
    missing = tuple(q for k, q in mine.items() if k not in theirs and TYPES[q.type].kind != 'question')
    extra = tuple(q for k, q in theirs.items() if k not in mine and TYPES[q.type].kind != 'question')
    a, b = plan(case, production, observations, limits), plan(case, independent, observations, limits)
    if not missing and not extra:
        return Comparison((), (), 'same', dict.fromkeys(ASPECTS, False) if a.solved else {}, a, b)
    if not a.solved or not b.solved:
        why = '; '.join(f'{who}: {p.fault or p.result["status"]}' for who, p in (('production reading', a), ('second reading', b)) if not p.solved)
        return Comparison(missing, extra, 'undetermined', {}, a, b, why)
    shut_a, shut_b = barred(a.problem), barred(b.problem)
    unsafe = (set(a.booking) & shut_b) | (set(b.booking) & shut_a)
    aspects = dict(eligibility=shut_a != shut_b, hard_constraints=constraints(a.problem) != constraints(b.problem), feasibility=a.result['status'] != b.result['status'],
                   objective=a.problem.objective != b.problem.objective, sizing=(a.problem.secondary, a.problem.sizing) != (b.problem.secondary, b.problem.sizing) or a.problem.objective != b.problem.objective,
                   allocations=a.booking != b.booking, projected_outcomes=a.outcomes != b.outcomes, safety=bool(unsafe))
    material = aspects['allocations'] or aspects['safety'] or aspects['feasibility']
    return Comparison(missing, extra, 'material' if material else 'harmless', aspects, a, b)
