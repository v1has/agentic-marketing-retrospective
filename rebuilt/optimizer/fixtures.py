"""Seeded synthetic problems that mix every supported feature. No client data.

DEVELOPMENT_SEED was used while finding and fixing defects. HELD_OUT_SEED was run once
after the solver was frozen. See docs/rehabilitation/OPTIMIZER.md for the protocol.
"""

import random
from fractions import Fraction as F

from .model import Action, Audit, Cap, Choice, Gate, Pool, Problem

DEVELOPMENT_SEED = 2026121701
HELD_OUT_SEED = 2026121799
POLICY_SEED = 2026121688      # first used on 2026-12-16, after the rollout policy was finished and its source hashed
SOURCE = ("synthetic_record",)
OBJECTIVES = ("max_outcomes", "max_net_value", "min_spend", "min_cost_per_outcome")


def audit(rng, key, operator="<="):
    """Counts near the limit, so that equality, one over, pending and missing cohorts all occur."""
    cohort = rng.choice((20, 50, 100))
    edge = cohort // 10 if operator == "<=" else cohort - cohort // 10
    known = max(0, min(cohort, edge + rng.choice((-2, -1, 0, 0, 1))))
    spread = rng.choice((0, 0, 1, 2))
    denominator = rng.choice(((cohort, cohort),) * 5 + (None, (0, cohort)))
    return Audit(key, operator, F(1, 10) if operator == "<=" else F(9, 10),
                 (known, min(cohort, known + spread)), denominator, SOURCE if rng.random() < .95 else ())


def mixed(seed, count, continuous=True):
    """Small enough for exhaustive checking, with whole, continuous, bundled and gated purchases."""
    rng = random.Random(seed)
    for n in range(count):
        rational = continuous and rng.random() < .6
        actions = []
        for key in "abcd"[:rng.randint(1, 4)]:
            whole = not rational or rng.random() < .5
            legs = [(rng.choice("wxyz"), rng.randint(1, 5) if not rational else F(rng.randint(1, 10), rng.choice((1, 2, 3))))]
            if whole and rng.random() < .3:
                other = rng.choice([p for p in "wxyz" if p != legs[0][0]])
                legs.append((other, rng.randint(1, 4)))
            most = rng.randint(1, 4) if whole else F(rng.randint(2, 16), rng.choice((1, 2, 3)))
            least = 0 if rng.random() < .7 else rng.randint(1, int(most)) if most >= 1 else 0
            gates = []
            if rng.random() < .25:
                gates.append(audit(rng, "protected_rate", rng.choice(("<=", ">="))))
            if rng.random() < .15:
                gates.append(Gate("approval", rng.choice(("approved", "rejected", "unknown")), SOURCE, "fixture"))
            actions.append(Action(key, tuple(legs), most, whole, None if rng.random() < .04 else F(rng.randint(0, 9), rng.choice((1, 2, 3))),
                                  SOURCE, rng.choice((None, 1, 2, 3, 5, 8)) if rng.random() < .3 else rng.randint(-1, 8),
                                  least, whole and rng.random() < .3, tuple(gates)))
        places = sorted({p for a in actions for p, _ in a.legs})
        names = [a.id for a in actions]
        caps = tuple(Cap(f"cap{i}", tuple(sorted(rng.sample(places, rng.randint(1, len(places))))), rng.randint(0, 24)) for i in range(rng.randint(0, 3)))
        choices, requires, pools = (), (), ()
        if len(names) > 1 and rng.random() < .35:
            groups = tuple((k,) for k in names) if rng.random() < .6 else (tuple(names[:2]), tuple(names[-1:]))
            choices = (Choice("pick", groups, rng.choice((1, 1, 2))),)
        if len(names) > 1 and rng.random() < .25:
            left, right = rng.sample(names, 2)
            needed = next(a for a in actions if a.id == right)
            if needed.integer or needed.minimum:
                requires = ((left, right),)
        if rng.random() < .25:
            operator = rng.choice(("<=", ">="))
            pools = (Pool("pool", operator, F(1, 10) if operator == "<=" else F(9, 10),
                          tuple((k, audit(rng, f"pool_{k}", operator)) for k in names), SOURCE),)
        objective = rng.choice(OBJECTIVES)
        others = [o for o in OBJECTIVES[:3] if o != objective]
        yield Problem(f"mixed-{seed}-{n}", rng.randint(1, 30), objective, tuple(actions), "rational" if rational else "cents",
                      rng.choice((0,) * 5 + (1, 3)), rng.choice((0,) * 4 + (1, 2, F(7, 3))), caps, choices, requires, pools,
                      (rng.choice(others),) if rng.random() < .25 else ())


def purchases(problem, seed, count=20):
    """Random quantities around the legal region, to compare the verifier with an independent definition."""
    rng = random.Random(seed)
    for _ in range(count):
        yield {a.id: rng.choice((0, a.minimum, a.maximum, rng.randint(0, 5), F(rng.randint(0, 9), 2), F(a.maximum) / 2))
               for a in problem.actions if rng.random() < .75}
