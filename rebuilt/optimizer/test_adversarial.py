"""Attempts to break the optimizer. References come from referee.py, which shares no code with it."""

import hashlib
import json
import os
import random
import subprocess
import sys
import unittest
from collections import Counter
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path
from unittest import mock

from . import at_scale, model, program, search as search_module
from .benchmark import audit_group, both, canonical, crossing_cases, random_crossing
from .fixtures import DEVELOPMENT_SEED, OBJECTIVES, mixed
from .model import SIZING, Action, Audit, Cap, Choice, Gate, Limits, Problem, validate
from .referee import legal, ordered_optimum, referee
from .solve import second_optimum, solve
from .test_optimizer import SRC, buy, crossing
from .verify import verify

RATIO = "min_cost_per_outcome"


def sample(count=150):
    return [p for p in mixed(DEVELOPMENT_SEED, count) if not validate(p)]


class AgainstReferee(unittest.TestCase):
    def test_every_claim_on_mixed_problems(self):
        for sizing in SIZING:
            report = audit_group(DEVELOPMENT_SEED, 200, sizing)
            self.assertEqual(report["faults"], [])
            self.assertEqual(report["counts"]["verifier_disagreements"], 0)
            self.assertEqual(report["counts"]["repeat_mismatches"], 0)
            self.assertGreater(report["counts"]["claimed_optimal"], 100)
            self.assertGreater(report["counts"]["interrupted_runs"], 100)

    def test_referee_on_hand_solved_problems(self):
        # 0.9 * 100 = 90 for the crossing caps. The reference itself needs a known answer.
        self.assertEqual(referee(crossing(continuous=True))["primary"], 90)
        mixed_ratio = Problem("hand", 10, RATIO, (buy("a", 1, 4, F(1, 2), integer=False), buy("b", 6, 1, 4)), "rational")
        self.assertEqual(referee(mixed_ratio), dict(feasible=True, primary=F(3, 2), least_spend=6, most_outcomes=4))
        self.assertIsNone(referee(replace(mixed_ratio, actions=mixed_ratio.actions[:1]))["least_spend"])


class HistoricalDefect(unittest.TestCase):
    def test_greedy_returns_50_where_90_is_available(self):
        for name, *case in crossing_cases():
            with self.subTest(name):
                problem, old, new = both(*case)
                self.assertEqual((old, new["primary_objective"]["value"], new["status"]), (50, 90, "optimal"))
                self.assertEqual(new["allocations"], {"A/west": 5000, "B/east": 5000})

    def test_never_worse_than_greedy(self):
        for _, *case in random_crossing(DEVELOPMENT_SEED, 150):
            _, old, new = both(*case)
            if old is not None:
                self.assertEqual(new["status"], "optimal")
                self.assertGreaterEqual(new["primary_objective"]["value"], old)


class Regressions(unittest.TestCase):
    """Defects found during validation of the first implementation."""

    def test_undefined_ratio_is_not_infeasible(self):
        # The floor can be met, but only by a purchase that projects nothing.
        p = Problem("floor", 10, RATIO, (buy("a", 1, 10, 0),), minimum_spend=5)
        r = solve(p)
        self.assertEqual((r["status"], r["certification"]["infeasibility"]), ("no_supported_spend", None))
        self.assertEqual(solve(replace(p, minimum_spend=11))["status"], "infeasible")
        self.assertEqual(solve(p, Limits(nodes=1))["status"], "no_solution_found")

    def test_smallest_purchase_with_a_stated_minimum_is_attained(self):
        p = Problem("minimum", 50, RATIO, (buy("a", 2, 20, 1, integer=False, minimum=3),), "rational", sizing="least_spend")
        r = solve(p)
        self.assertEqual((r["status"], r["incumbent"].spend), ("optimal", 6))
        self.assertEqual(r["sizing"]["maximum_outcomes"]["verification"].spend, 40)

    def test_anchored_plan_can_win_a_client_tie_break(self):
        # Both cost 2 per outcome. Small purchases of a always lose value, while the booking breaks even.
        a, b = buy("a", 2, 10, 1, integer=False, value_per_outcome=1), buy("b", 50, 1, 25, value_per_outcome=2)
        p = Problem("anchored", 100, RATIO, (a, b), "rational", secondary=("max_net_value",), sizing="least_spend")
        r = solve(p)
        self.assertEqual((r["status"], r["quantities"]), ("optimal", {"b": 1}))
        self.assertEqual(ordered_optimum(p), (0, -50))
        # With break-even value on a, ever smaller purchases of a are better and no smallest one exists.
        r = solve(replace(p, actions=(replace(a, value_per_outcome=2), b)))
        self.assertEqual((r["status"], r["termination"]), ("optimal_primary", "tie_break_not_attained"))

    def test_a_client_size_preference_settles_the_size(self):
        # Every size costs the same per outcome. Only the client's own priority may release one without review.
        ad = buy("ad", 1, 8000, F(1, 200))
        p = Problem("size", 8000, RATIO, (ad,), sizing="review")
        for secondary, spend in ((("max_outcomes",), 8000), (("min_spend",), 1)):
            r = solve(replace(p, secondary=secondary))
            self.assertEqual((r["sizing_review_required"], r["allocations"]), (False, {"ad": spend}))
            self.assertEqual(r["sizing"]["least_spend"]["verification"].spend, 1)
            self.assertEqual(r["sizing"]["maximum_outcomes"]["verification"].spend, 8000)
        r = solve(replace(p, domain="rational", actions=(replace(ad, integer=False),), secondary=("max_outcomes",)))
        self.assertEqual((r["status"], r["allocations"]), ("optimal", {"ad": 8000}))
        # No preference, or a floor that several sizes meet, leaves the choice open.
        for open_size in (p, replace(p, minimum_outcomes=10)):
            self.assertEqual((solve(open_size)["sizing_review_required"], solve(open_size)["allocations"]), (True, {}))

    def test_released_money_always_balances(self):
        for p in sample(80):
            for limits in (Limits(), Limits(nodes=1), Limits(active_sets=20)):
                r = solve(p, limits)
                self.assertEqual(sum(r["allocations"].values()) + r["unallocated_budget"], p.budget)
                if r["status"] != "optimal" or r["sizing_review_required"]:
                    self.assertEqual(r["allocations"], {})

    def test_matching_bound_is_reported_as_a_proven_primary(self):
        for p in sample():
            for nodes in (1, 2, 4):
                r = solve(p, Limits(nodes=nodes))
                self.assertEqual(r["primary_objective"]["proven"], r["status"] in ("optimal", "optimal_primary"))
                self.assertEqual(r["gap"] == 0, r["primary_objective"]["proven"])

    def test_finished_root_bound_survives_interruption(self):
        p = Problem("limited", 37, "max_outcomes", (buy("a", 2, 30, 5), buy("b", 3, 17, 7)))
        for nodes in range(1, 8):
            r = solve(p, Limits(nodes=nodes))
            self.assertGreaterEqual(r["bound"]["value"], 92)
            self.assertLessEqual(r["bound"]["value"], 90 + F(7, 3))

    def test_unresolved_options_qualify_an_infeasibility_proof(self):
        a = buy("a", 1, 10, 1, gates=(Gate("approval", "unknown", SRC, "pending"),))
        r = solve(Problem("pending", 10, "min_spend", (a,), minimum_outcomes=5))
        self.assertEqual(r["status"], "infeasible")
        self.assertIn("unresolved", r["certification"]["infeasibility"])
        self.assertEqual(r["unresolved_evidence"][0]["constraint_id"], "approval")

    def test_every_status_has_the_same_fields(self):
        p = crossing()
        shapes = {frozenset(solve(*args)) for args in (
            (p,), (p, Limits(nodes=0)), (replace(p, objective="other"),), (replace(p, budget=1.5),), (replace(p, minimum_outcomes=1000),))}
        self.assertEqual(len(shapes), 1)


class SizingPolicy(unittest.TestCase):
    """Largest plan at the best unit cost, unless the client says otherwise."""
    ad = buy("ad", 1, 8000, F(1, 200))
    p = Problem("size", 8000, RATIO, (ad,))

    def test_default_recommends_the_largest_plan_and_shows_the_smallest(self):
        r = solve(self.p)
        self.assertEqual((r["status"], r["allocations"], r["sizing_review_required"]), ("optimal", {"ad": 8000}, False))
        self.assertEqual(r["sizing"]["least_spend"]["verification"].spend, 1)
        self.assertEqual({k: r["sizing_policy"][k] for k in ("source", "applied", "proven")}, dict(source="default_policy", applied="max_outcomes", proven=True))
        self.assertIn("business interpretation", r["sizing_policy"]["basis"])
        self.assertEqual([(s["name"], s["policy"], s["proven"]) for s in r["secondary_objectives"]], [("max_outcomes", "sizing_policy", True), ("min_spend", "least_spend_tie_break", True)])
        # Continuous spend has no smallest plan. That leaves the comparison open and the recommendation proven.
        r = solve(replace(self.p, domain="rational", actions=(replace(self.ad, integer=False),)))
        self.assertEqual((r["status"], r["allocations"], r["sizing"]["least_spend_status"]), ("optimal", {"ad": 8000}, "tie_break_not_attained"))

    def test_volume_never_raises_the_unit_cost(self):
        # b costs one cent per outcome more than a. Money is left over, and it stays unspent.
        a, b = buy("a", 1, 3000, F(1, 200)), buy("b", 1, 8000, F(1, 201))
        r = solve(replace(self.p, actions=(a, b)))
        self.assertEqual((r["allocations"], r["unallocated_budget"]), ({"a": 3000}, 5000))
        # At exactly the same unit cost both are used.
        self.assertEqual(solve(replace(self.p, actions=(a, replace(b, outcomes=F(1, 200)))))["allocations"], {"a": 3000, "b": 5000})

    def test_client_statements_come_first(self):
        for change, spend, source in ((dict(secondary=("min_spend",)), 1, "client"), (dict(secondary=("min_spend",), minimum_outcomes=10), 2000, "client"),
                                      (dict(secondary=("max_outcomes",)), 8000, "client"), (dict(caps=(Cap("limit", ("ad",), 3500),)), 3500, "default_policy"),
                                      (dict(budget=600), 600, "default_policy"), (dict(sizing="least_spend"), 1, "default_policy")):
            r = solve(replace(self.p, **change))
            self.assertEqual((r["status"], r["allocations"], r["sizing_policy"]["source"]), ("optimal", {"ad": spend}, source))
        r = solve(replace(self.p, sizing="review"))
        self.assertEqual((r["allocations"], r["sizing_review_required"], r["sizing_policy"]["proven"]), ({}, True, False))
        self.assertEqual(solve(replace(self.p, sizing="biggest"))["status"], "unsupported")
        # A minimum the client needs can force a worse unit cost. The plan is then the largest at the best cost that meets it.
        few = (buy("a", 1, 1000, F(1, 100)), buy("b", 1, 8000, F(1, 200)))
        r = solve(replace(self.p, actions=few, minimum_outcomes=20))
        self.assertEqual((r["status"], r["allocations"]), ("optimal", {"a": 1000, "b": 2000}))

    def test_volume_never_reaches_a_blocked_placement(self):
        good = buy("a", 1, 1000, F(1, 200))
        for gate in (Gate("approval", "unknown", SRC, "pending"), Gate("approval", "rejected", SRC, "no"), Gate("approval", "approved", (), "no record"),
                     Audit("rate", "<=", F(1, 50), (1, 3), (100, 100), SRC), Audit("rate", "<=", F(1, 50), None, (100, 100), SRC)):
            r = solve(replace(self.p, actions=(good, buy("b", 1, 8000, F(1, 100), gates=(gate,)))))
            self.assertEqual((r["status"], r["allocations"]), ("optimal", {"a": 1000}))

    def test_an_unproven_size_is_reported_and_not_released(self):
        seen = Counter()
        for p in (p for p in sample(600) if p.objective == RATIO):
            for nodes in range(8):
                r = solve(p, Limits(nodes=nodes))
                seen[r["status"]] += 1
                self.assertEqual(r["sizing_policy"]["proven"], r["status"] == "optimal")
                self.assertEqual(bool(r["allocations"]), r["status"] == "optimal")
        self.assertGreater(seen["optimal_primary"], 5)
        self.assertGreater(seen["feasible_unproven"], 3)

    def test_every_result_says_it_is_only_a_recommendation(self):
        for r in (solve(self.p), solve(self.p, Limits(nodes=0)), solve(replace(self.p, budget=1.5))):
            self.assertEqual(r["authority"], "recommendation_only")


class SecondOptimum(unittest.TestCase):
    def test_against_every_plan_on_small_grids(self):
        from itertools import product
        from .solve import order_for
        tied, unique, rng = 0, 0, random.Random(5)
        few = [Problem(f"few-{n}", rng.randint(2, 9), rng.choice(OBJECTIVES), tuple(buy(k, rng.randint(1, 2), rng.randint(1, 3), rng.randint(1, 2), value_per_outcome=rng.randint(1, 2),
                       preference=rng.randint(0, 1)) for k in "abc"), minimum_outcomes=rng.choice((0, 2)), caps=(Cap("ab", ("a", "b"), rng.randint(2, 8)),), sizing=rng.choice(SIZING[:2])) for n in range(200)]
        for p in (*few, *(p for p in mixed(DEVELOPMENT_SEED, 300, continuous=False) if not validate(p))):
            r = solve(p)
            if r["status"] != "optimal":
                continue
            stages = (p.objective, *order_for(p))
            mine = tuple(r["incumbent"].value(s) for s in stages)
            grid = product(*(range(int(a.maximum) + 1) for a in p.actions))
            plans = [{a.id: q for a, q in zip(p.actions, x) if q} for x in grid]
            equal = [x for x in plans if legal(p, x) and tuple(verify(p, x).value(s) for s in stages) == mine]
            other = second_optimum(p, r)
            self.assertEqual(len(equal) > 1, bool(other), (p.id, equal, other))
            tied, unique = tied + bool(other), unique + (other == {})
        self.assertGreater(tied, 20)
        self.assertGreater(unique, 100)

    def test_preference_decides_between_equals_only(self):
        a, b = buy("a", 1, 5000, F(1, 100), preference=1), buy("b", 1, 5000, F(1, 100))
        p = Problem("tie", 4000, "max_outcomes", (a, b))
        r = solve(p)
        self.assertEqual((r["allocations"], second_optimum(p, r)), ({"b": 4000}, {"a": 4000}))
        better = replace(p, actions=(replace(a, outcomes=F(2, 100)), b))
        self.assertEqual((solve(better)["allocations"], second_optimum(better, solve(better))), ({"a": 4000}, {}))
        self.assertIsNone(second_optimum(p, r, Limits(nodes=0)))


class AtScale(unittest.TestCase):
    """A work limit may cost a proof. It must never make a claim wrong."""

    def test_every_stopping_point(self):
        for p in (crossing(), crossing(shared=True), replace(crossing(), objective=RATIO), next(p for k, n, p in at_scale.problems(1) if k == "bookings")):
            truth = solve(p)["primary_objective"]["value"]
            work = solve(p)["active_sets_examined"]
            for n in range(0, work + 2, max(1, work // 150)):
                r = solve(p, Limits(active_sets=n))
                bound, value = r["bound"]["value"], r["primary_objective"]["value"]
                up = r["bound"]["direction"] == "upper"
                self.assertTrue(bound is None or (bound >= truth if up else bound <= truth))
                self.assertTrue(not r["primary_objective"]["proven"] or value == truth)

    def test_large_problems_against_references(self):
        small = [x for x in at_scale.problems(2) if x[1] <= 8 or x[0] == "continuous"]
        report = at_scale.run(2, [Limits(active_sets=n) for n in (0, 50, 400, 2000)], small, default=False)
        self.assertEqual(report["contradictions"], [])
        self.assertGreater(report["counts"]["stopped early"], 50)
        self.assertGreater(report["counts"]["bounds checked"], 20)


class Boundaries(unittest.TestCase):
    def test_protective_limit_is_inclusive_and_one_unit_fails(self):
        for operator, limit, inside, outside in (("<=", F(1, 50), 2, 3), (">=", F(47, 50), 94, 93)):
            for events, funded in ((inside, 10), (outside, 0)):
                gate = Audit("rate", operator, limit, (events, events), (100, 100), SRC)
                r = solve(Problem("edge", 10, "max_outcomes", (buy("a", 1, 10, 1, gates=(gate,)),)))
                self.assertEqual(sum(r["allocations"].values()), funded)

    def test_a_limit_that_decimals_cannot_represent(self):
        # 1/3 as a float admits 33334/100000. The exact comparison does not.
        for events, funded in ((33333, True), (33334, False)):
            gate = Audit("rate", "<=", F(1, 3), (events, events), (100000, 100000), SRC)
            self.assertEqual(verify(Problem("third", 1, "max_outcomes", (buy("a", 1, 1, 1, gates=(gate,)),)), {"a": 1}).feasible, funded)

    def test_one_cent_changes_the_booking(self):
        offer = buy("offer", 2000, 1, 10)
        self.assertEqual(solve(Problem("cent", 2000, "max_outcomes", (offer,)))["allocations"], {"offer": 2000})
        self.assertEqual(solve(Problem("cent", 1999, "max_outcomes", (offer,)))["allocations"], {})

    def test_cent_optimum_is_not_a_rounded_continuous_optimum(self):
        # The continuous optimum uses 10/3 units of b. Rounding it down loses to a different whole plan.
        actions = (buy("a", 2, 5, 3), buy("b", 3, 5, 5))
        whole = solve(Problem("grid", 10, "max_outcomes", actions))
        fluid = solve(Problem("grid", 10, "max_outcomes", tuple(replace(a, integer=False) for a in actions), "rational"))
        self.assertEqual(fluid["primary_objective"]["value"], F(50, 3))
        self.assertEqual((whole["quantities"], whole["primary_objective"]["value"]), ({"a": 2, "b": 2}, 16))

    def test_floats_never_enter(self):
        for p in (replace(crossing(), budget=100.0), Problem("f", 5, "max_outcomes", (buy("a", 1.0, 1, 1),)),
                  Problem("f", 5, "max_outcomes", (buy("a", 1, 1, .5),)), replace(crossing(), minimum_outcomes=float("nan"))):
            self.assertEqual(solve(p)["status"], "invalid_input")
        self.assertFalse(verify(crossing(), {"A/east": 1.0}).feasible)


class CorrelatedDefects(unittest.TestCase):
    """Break the solver on purpose. The verifier must notice every change that makes a plan illegal or misvalued."""

    def expect_caught(self, problem, patches):
        healthy = solve(problem)
        self.assertEqual(healthy["status"], "optimal")
        with patches:
            broken = solve(problem)
        self.assertEqual((broken["status"], broken["allocations"]), ("verification_failed", {}))

    def edited(self, change):
        original = program.Program.__init__

        def build(compiled, problem):
            original(compiled, problem)
            change(compiled)
        return mock.patch.object(program.Program, "__init__", build)

    def test_dropped_shared_caps(self):
        def drop(compiled):
            compiled.rows = compiled.rows[:1]
            compiled.bounds = tuple((lo, F(5000)) for lo, _ in compiled.bounds)
        self.expect_caught(crossing(), self.edited(drop))

    def test_misread_yield(self):
        def inflate(compiled):
            compiled.outcomes = tuple(2 * v for v in compiled.outcomes)
        self.expect_caught(crossing(), self.edited(inflate))

    def test_ignored_exclusivity(self):
        p = Problem("one", 10, "max_outcomes", (buy("a", 1, 5, 2), buy("b", 1, 5, 1)), choices=(Choice("one", (("a",), ("b",))),))
        self.expect_caught(p, self.edited(lambda compiled: setattr(compiled, "choices", ())))

    def test_ignored_gates(self):
        gate = Audit("rate", "<=", F(1, 50), (3, 3), (100, 100), SRC)
        p = Problem("gate", 10, "max_outcomes", (buy("a", 1, 5, 2, gates=(gate,)), buy("b", 1, 5, 1)))
        self.expect_caught(p, mock.patch.object(program, "blocked", lambda problem, action: []))

    def test_ignored_whole_units(self):
        p = Problem("whole", 37, "max_outcomes", (buy("a", 2, 30, 5), buy("b", 3, 17, 7)))
        self.expect_caught(p, self.edited(lambda compiled: setattr(compiled, "integer", [])))

    def test_wrong_gate_bound_in_shared_helper(self):
        # model.audit_bounds serves the solver only. Optimistic corners there must not reach a decision.
        gate = Audit("rate", "<=", F(1, 50), (0, 3), (100, 100), SRC)
        p = Problem("corner", 10, "max_outcomes", (buy("a", 1, 5, 2, gates=(gate,)), buy("b", 1, 5, 1)))
        self.expect_caught(p, mock.patch.object(model, "audit_bounds", lambda audit: (audit.numerator[0], audit.denominator[1])))

    def test_overpruning_is_invisible_to_the_verifier_but_not_to_the_referee(self):
        # A legal, correctly valued, inferior plan passes verification. This is why a reference solver exists.
        original = search_module.vertices

        def lossy(rows, bounds, work):
            yield from (v for i, v in enumerate(original(rows, bounds, work)) if i % 2 == 0)
        wrong = caught = 0
        with mock.patch.object(search_module, "vertices", lossy):
            for p in sample():
                r = solve(p)
                if r["status"] in ("optimal", "optimal_primary", "infeasible", "no_supported_spend"):
                    truth = referee(p)
                    value = r["primary_objective"]["value"] if r["status"].startswith("optimal") else None
                    wrong += value != truth["primary"]
                caught += r["status"] == "verification_failed"
        self.assertGreater(wrong, 0)
        self.assertGreater(caught, 0)  # Some claims lose to a verified alternative the solver already holds.


class Metamorphic(unittest.TestCase):
    def test_unit_of_money_does_not_matter(self):
        for p in sample():
            k = 7
            scaled = replace(p, budget=k * p.budget, minimum_spend=k * p.minimum_spend, caps=tuple(replace(c, cents=k * c.cents) for c in p.caps),
                             actions=tuple(replace(a, legs=tuple((q, k * c) for q, c in a.legs),
                                                   value_per_outcome=None if a.value_per_outcome is None else k * a.value_per_outcome) for a in p.actions))
            one, many = solve(p), solve(scaled)
            self.assertEqual((one["status"], one["quantities"]), (many["status"], many["quantities"]))

    def test_relaxing_a_limit_never_hurts(self):
        for p in sample():
            before, after = solve(p), solve(replace(p, budget=p.budget + 3, caps=tuple(replace(c, cents=c.cents + 2) for c in p.caps)))
            if before["status"].startswith("optimal"):
                self.assertTrue(after["status"].startswith("optimal"))
                low, high = before["primary_objective"]["value"], after["primary_objective"]["value"]
                self.assertTrue(low <= high if p.objective.startswith("max_") else low >= high)

    def test_redundant_and_restated_constraints_change_nothing(self):
        for p in sample(100):
            places = tuple(sorted({q for a in p.actions for q, _ in a.legs}))
            more = replace(p, caps=(*p.caps, Cap("zz_restated_budget", places, p.budget), Cap("zz_slack", places, 10 * p.budget)))
            a, b = solve(p), solve(more)
            self.assertEqual((a["status"], a["quantities"], a["primary_objective"]), (b["status"], b["quantities"], b["primary_objective"]))

    def test_cents_never_beat_continuous_spend(self):
        for p in sample():
            if p.domain == "cents" and not any(a.floor_outcomes for a in p.actions) and not p.requires:
                fluid = solve(replace(p, domain="rational", actions=tuple(replace(a, integer=False) for a in p.actions)))
                whole = solve(p)
                if whole["status"].startswith("optimal"):
                    low, high = whole["primary_objective"]["value"], fluid["primary_objective"]["value"]
                    self.assertTrue(low <= high if p.objective.startswith("max_") else low >= high)


class Determinism(unittest.TestCase):
    def test_same_bytes_in_fresh_processes(self):
        code = ("import hashlib;from optimizer.fixtures import *;from optimizer.benchmark import canonical;from optimizer.solve import solve;"
                "print(hashlib.sha256(b''.join(canonical(solve(p)) for p in mixed(DEVELOPMENT_SEED, 60))).hexdigest())")
        home = Path(__file__).resolve().parents[1]
        prints = {subprocess.run([sys.executable, "-B", "-c", code], cwd=home, check=True, capture_output=True, text=True,
                                 env={**os.environ, "PYTHONHASHSEED": seed}).stdout.strip() for seed in ("0", "1", "77")}
        here = hashlib.sha256(b"".join(canonical(solve(p)) for p in mixed(DEVELOPMENT_SEED, 60))).hexdigest()
        self.assertEqual(prints, {here})

    def test_decisions_are_plain_json(self):
        for p in sample(40):
            self.assertEqual(json.loads(canonical(solve(p)))["status"], solve(p)["status"])

    def test_work_limits_bound_the_work(self):
        big = Problem("big", 5000, "max_outcomes", tuple(buy(f"p{i:02}", 3 + i, 400, 7 + i) for i in range(24)),
                      caps=tuple(Cap(f"c{i}", tuple(f"p{j:02}" for j in range(24) if j % 5 != i), 900 + i) for i in range(5)))
        r = solve(big, Limits(nodes=40, active_sets=5000))
        self.assertLessEqual((r["nodes_explored"], r["active_sets_examined"]), (40, 5000))
        self.assertEqual((r["status"], r["termination"], r["allocations"]), ("feasible_unproven", "active_set_limit", {}))
        self.assertTrue(legal(big, r["quantities"]))
        self.assertEqual(canonical(r), canonical(solve(big, Limits(nodes=40, active_sets=5000))))


class HistoricalAdapter(unittest.TestCase):
    def test_recorded_counts_stored_as_floats_stay_exact(self):
        from agent.test_core import R, option
        from .adapter import build_problem, conditions

        for known, expected in ((0.0, (0, 2)), (1.0, (1, 3))):
            opts = [option("a", bad=None, n=100)]
            rule = dict(type="assume_worst", count=2.0, known=known, of=98.0, quote="two are unresolved")
            request = dict(R, case_id="synthetic", question="Two are unresolved.", objective="cost_per_outcome", secondary_limit_pct="2", as_of="2026-01-01")
            (_, gates), = conditions(request, opts, {}, [rule])
            audit = next(g for g in gates if isinstance(g, Audit))
            self.assertEqual(audit.numerator, expected)
            self.assertTrue(all(type(v) is F for v in audit.numerator))
            opts[0]["outcome"]["refs"], opts[0]["audits"]["rate"]["refs"] = ["r1"], ["r2"]
            problem = build_problem(request, opts, dict(read=dict(rules=[rule]), creative_check=None))
            self.assertEqual(solve(problem)["status"], "optimal" if known == 0 else "no_supported_spend")


if __name__ == "__main__":
    unittest.main()
