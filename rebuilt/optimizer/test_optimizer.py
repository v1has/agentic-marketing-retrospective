import random
import unittest
from dataclasses import replace
from fractions import Fraction as F

from .model import Action, Audit, Cap, Choice, Gate, Limits, Pool, Problem
from .oracle import best
from .solve import jsonable, solve
from .verify import verify

SRC = ("synthetic_signed_record",)


def buy(key, price, maximum, outcomes, **kwargs):
    return Action(key, ((key, price),), maximum, kwargs.pop("integer", True), outcomes, SRC, **kwargs)


def crossing(shared=False, continuous=False):
    # One unit is one cent. All caps and spend amounts are exact.
    actions = [buy(name, 1, 5000, rate, integer=not continuous) for name, rate in
               (("A/east", F(1, 100)), ("A/west", F(9, 1000)), ("B/east", F(9, 1000)))]
    if shared:
        actions.append(buy("C/west", 1, 5000, F(1, 1000), integer=not continuous))
    caps = (Cap("east", ("A/east", "B/east"), 5000),
            Cap("west", ("A/west", "C/west") if shared else ("A/west",), 5000),
            Cap("shared_A_C" if shared else "ad_A", ("A/east", "A/west", "C/west") if shared else ("A/east", "A/west"), 5000))
    return Problem("shared" if shared else "ad", 10_000, "max_outcomes", tuple(actions),
                   "rational" if continuous else "cents", caps=caps)


def development(seed=2026121601, count=64):
    rng = random.Random(seed)
    for i in range(count):
        actions = tuple(buy(k, rng.randint(1, 4), rng.randint(1, 4), F(rng.randint(0, 12), 3),
                            value_per_outcome=rng.randint(0, 5), floor_outcomes=rng.choice((False, True)))
                        for k in "abc")
        yield Problem(f"development-{i}", rng.randint(3, 14),
                      rng.choice(("max_outcomes", "max_net_value", "min_spend", "min_cost_per_outcome")), actions,
                      minimum_outcomes=rng.choice((0, 1, 3)),
                      caps=(Cap("ab", ("a", "b"), rng.randint(2, 10)), Cap("bc", ("b", "c"), rng.randint(2, 10))))


def held_out(seed=2026121699, count=64):
    """Distinct grouped fixture generator with bundles, permissions and dependencies."""
    rng = random.Random(seed)
    for i in range(count):
        direct = tuple(buy(k, rng.randint(1, 4), rng.randint(1, 4), F(rng.randint(0, 11), 4),
                           value_per_outcome=rng.randint(-1, 6),
                           gates=(Gate("approval", rng.choice(("approved", "approved", "unknown")), SRC, "fixture"),))
                       for k in "abc")
        bundle = Action("offer", (("a", rng.randint(1, 5)), ("c", rng.randint(1, 4))), 1, True,
                        rng.randint(1, 8), SRC, value_per_outcome=rng.randint(0, 5))
        yield Problem(f"held-out-{i}", rng.randint(5, 19),
                      ("max_outcomes", "min_cost_per_outcome", "max_net_value", "min_spend")[i % 4],
                      (*direct, bundle), minimum_outcomes=rng.randint(0, 4),
                      caps=(Cap("ab", ("a", "b"), rng.randint(4, 12)), Cap("ac", ("a", "c"), rng.randint(4, 13))),
                      choices=(Choice("alternate_a", (("a",), ("offer",))),), requires=(("b", "c"),))


class OptimizerTests(unittest.TestCase):
    def test_crossing_caps(self):
        for shared in (False, True):
            for continuous in (False, True):
                r = solve(crossing(shared, continuous))
                self.assertEqual(r["status"], "optimal")
                self.assertEqual(r["allocations"], {"A/west": 5000, "B/east": 5000})
                self.assertEqual(r["primary_objective"]["value"], 90)
                self.assertEqual(r["gap"], 0)

    def test_equal_ratio_and_volume_target(self):
        problem = Problem("ratio", 8000, "min_cost_per_outcome", (buy("ad", 1, 8000, F(1, 200)),), sizing="review")
        r = solve(problem)
        self.assertEqual(r["primary_objective"]["value"], 200)
        self.assertEqual(r["sizing"]["least_spend"]["verification"].spend, 1)
        self.assertEqual(r["sizing"]["maximum_outcomes"]["verification"].spend, 8000)
        self.assertTrue(r["sizing_review_required"])
        self.assertEqual(r["allocations"], {})
        self.assertEqual(solve(replace(problem, minimum_outcomes=10))["quantities"], {"ad": 2000})
        self.assertEqual(solve(replace(problem, secondary=("max_outcomes",)))["quantities"], {"ad": 8000})

    def test_continuous_ratio_and_mixed_ratio(self):
        a = buy("a", 1, 80, F(1, 2), integer=False)
        b = buy("b", 50, 1, 25)
        problem = Problem("ratio", 80, "min_cost_per_outcome", (a, b), "rational", sizing="review")
        r = solve(problem)
        self.assertEqual((r["status"], r["termination"]), ("optimal_primary", "tie_break_not_attained"))
        self.assertEqual(r["primary_objective"]["value"], 2)
        self.assertTrue(r["sizing_review_required"])
        fixed = solve(replace(problem, minimum_outcomes=F(7, 3)))
        self.assertEqual(fixed["incumbent"].spend, F(14, 3))
        forced_discrete = solve(replace(problem, actions=(replace(a, outcomes=F(1, 4)), b)))
        self.assertEqual(forced_discrete["quantities"], {"b": 1})

    def test_mixed_whole_booking_and_continuous(self):
        actions = (buy("a", 1, 50, F(2, 3), integer=False), Action("offer", (("a", 20), ("b", 30)), 1, True, 40, SRC))
        problem = Problem("mixed", F(141, 2), "max_outcomes", actions, "rational", caps=(Cap("a_cap", ("a",), F(71, 2)),))
        r = solve(problem)
        self.assertEqual(r["quantities"], {"offer": 1, "a": F(31, 2)})
        self.assertEqual(r["allocations"], {"a": F(71, 2), "b": 30})
        self.assertEqual(r["unallocated_budget"], 5)

    def test_thresholds_and_pending(self):
        audit = Audit("routing", "<=", F(1, 50), (0, 2), (100, 100), SRC)
        action = buy("x", 1, 20, 1, gates=(audit,))
        p = Problem("bound", 20, "max_outcomes", (action,))
        self.assertEqual(solve(p)["allocations"], {"x": 20})
        self.assertTrue(next(f for f in solve(p)["incumbent"].findings if f.id == "x:routing").binding)
        for updated in (replace(audit, numerator=(1, 3)), replace(audit, denominator=None),
                        replace(audit, denominator=(0, 100)), replace(audit, sources=()),
                        Gate("restricted", "unknown", SRC, "approval pending")):
            revised = replace(p, actions=(replace(action, gates=(updated,)),))
            self.assertEqual(solve(revised)["allocations"], {})
            self.assertFalse(verify(revised, {"x": 1}).feasible)
        floor = Audit("success", ">=", F(47, 50), (94, 96), (100, 100), SRC)
        self.assertEqual(solve(replace(p, actions=(replace(action, gates=(floor,)),)))["allocations"], {"x": 20})

    def test_authorized_pool_and_target(self):
        pool = Pool("pool", "<=", F(1, 10), (
            ("a", Audit("a", "<=", F(1, 10), (3, 3), (20, 20), SRC)),
            ("b", Audit("b", "<=", F(1, 10), (1, 1), (20, 20), SRC))), SRC)
        p = Problem("pooled", 2, "max_outcomes", (buy("a", 1, 1, 10), buy("b", 1, 1, 8)), pools=(pool,))
        self.assertEqual(solve(p)["allocations"], {"a": 1, "b": 1})
        self.assertFalse(verify(p, {"a": 1}).feasible)
        self.assertEqual(solve(replace(p, minimum_outcomes=19))["status"], "infeasible")

    def test_nonpositive_value_and_undefined_ratio(self):
        p = Problem("held", 10, "min_cost_per_outcome", (buy("a", 1, 10, 0, value_per_outcome=1),))
        r = solve(p)
        self.assertEqual(r["status"], "no_supported_spend")
        self.assertIsNone(r["primary_objective"]["value"])
        self.assertEqual(solve(replace(p, objective="max_net_value"))["allocations"], {})

    def test_nonoptimal_termination_and_unsupported(self):
        a = buy("a", 2, 30, 5)
        b = buy("b", 3, 17, 7)
        p = Problem("limited", 37, "max_outcomes", (a, b))
        r = solve(p, Limits(nodes=1))
        self.assertEqual(r["status"], "feasible_unproven")
        # Whole-unit limits are 18 and 12, so the relaxation buys 18 of a and spends the last cent on b.
        self.assertEqual(r["bound"]["value"], 90 + F(7, 3))
        self.assertEqual(r["incumbent"].outcomes, 0)
        self.assertIsNone(solve(p, Limits(active_sets=0))["bound"]["value"])
        self.assertEqual(solve(replace(p, objective="undefined"))["status"], "unsupported")
        self.assertEqual(solve(replace(p, budget=F(7, 2)))["status"], "invalid_input")
        self.assertEqual(solve(replace(p, domain="rational", actions=(replace(a, integer=False, floor_outcomes=True),)))["status"], "unsupported")
        self.assertEqual(solve(replace(p, objective="min_cost_per_outcome"), Limits(nodes=0))["status"], "no_solution_found")

    def test_large_limited_search_and_metamorphic_properties(self):
        p = crossing(shared=True)
        reverse = replace(p, actions=p.actions[::-1], caps=p.caps[::-1])
        self.assertEqual(jsonable(solve(p)), jsonable(solve(reverse)))
        relaxed = replace(p, budget=p.budget + 500)
        self.assertGreaterEqual(solve(relaxed)["primary_objective"]["value"], 90)
        bigger = Problem("large", 120, "max_outcomes", tuple(buy(str(i), 2, 40, i + 1) for i in range(20)))
        r = solve(bigger, Limits(active_sets=50, nodes=2))
        self.assertEqual((r["status"], r["termination"]), ("feasible_unproven", "active_set_limit"))
        self.assertIsNone(r["bound"]["value"])
        tied = Problem("tie", 1, "max_outcomes", (buy("y", 1, 1, 1), buy("x", 1, 1, 1)))
        self.assertEqual(solve(tied)["allocations"], {"x": 1})

    def test_development_against_oracle(self):
        for problem in development():
            with self.subTest(problem=problem.id):
                book, value, _ = best(problem)
                result = solve(problem)
                if book is None:
                    self.assertIn(result["status"], ("infeasible", "no_supported_spend"))
                else:
                    self.assertEqual(result["status"], "optimal")
                    self.assertEqual(result["primary_objective"]["value"], value)
                    self.assertEqual(result["quantities"], book)


if __name__ == "__main__":
    unittest.main()
