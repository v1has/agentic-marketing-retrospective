"""Print how the solver reaches two decisions. Run from code/: python -B -m optimizer.walkthrough"""

from dataclasses import replace
from fractions import Fraction as F

from .model import Action, Cap, Limits, Problem
from .program import Program
from .search import Work, vertices
from .solve import solve

SOURCE = ("synthetic_record",)


def usd(cents):
    return f"${float(cents) / 100:,.2f}"


def book(amounts):
    return ", ".join(f"{k} {usd(v)}" for k, v in amounts.items()) or "nothing"


def corners(problem, count):
    """The best corners of the first relaxation, in the order the solver ranks them."""
    compiled = Program(problem)
    ratio = problem.objective == "min_cost_per_outcome"
    rank = compiled.ratio_rank if ratio else lambda p: compiled.linear_rank((problem.objective, "min_spend"), p)
    found = [p for p in vertices(compiled.rows, compiled.bounds, Work(Limits())) if rank(p) is not None]
    found.sort(key=rank, reverse=True)
    print(f"  {len(found)} corners can be ranked. Best {min(count, len(found))}:")
    for p in found[:count]:
        spend, outcomes, _ = compiled.objective_values(p)
        each = f", {usd(spend / outcomes)} each" if outcomes else ""
        print(f"    {book(compiled.quantities(p))} -> {float(outcomes):g} outcomes{each}")


def report(result):
    plan, bound = result["incumbent"], result["bound"]
    print(f"  status {result['status']} ({result['termination']}), {result['nodes_explored']} nodes, {result['active_sets_examined']} active sets")
    print(f"  objective {float(result['primary_objective']['value']):g} {result['primary_objective']['units']}, "
          f"{bound['direction']} bound {float(bound['value']):g}, gap {float(result['gap']):g}")
    print(f"  recomputed by the verifier: {usd(plan.spend)} for {float(plan.outcomes):g} outcomes")
    print(f"  binding limits: {', '.join(f.id for f in plan.findings if f.binding and not f.id.startswith('nonnegative')) or 'none'}")
    print(f"  released allocation: {book(result['allocations'])}. Unallocated: {usd(result['unallocated_budget'])} ({result['unallocated_reason']})")


def place(key, rate, most=10_000):
    return Action(key, ((key, 1),), most, True, rate, SOURCE)


def main():
    print("1. Crossing caps: $100, East and West hold $50 each, ad A is capped at $50 in total")
    crossing = Problem("crossing", 10_000, "max_outcomes",
                       (place("A/east", F(1, 100)), place("A/west", F(9, 1000)), place("B/east", F(9, 1000))),
                       caps=(Cap("east", ("A/east", "B/east"), 5000), Cap("west", ("A/west",), 5000), Cap("ad_A", ("A/east", "A/west"), 5000)))
    corners(crossing, 3)
    report(solve(crossing))

    print("\n2. Equal unit cost: one ad, 10 outcomes per $20 at every size, $80 budget")
    sizing = Problem("sizing", 8000, "min_cost_per_outcome", (place("ad", F(1, 200), 8000),))
    corners(sizing, 3)
    result = solve(sizing)
    report(result)
    for name in ("least_spend", "maximum_outcomes"):
        option = result["sizing"][name]["verification"]
        print(f"  {name}: {usd(option.spend)} for {float(option.outcomes):g} outcomes at {usd(option.spend / option.outcomes)} each")
    policy = result["sizing_policy"]
    print(f"  size set by {policy['source']}: {policy['applied']}, proven {policy['proven']}, {policy['basis']}")
    for label, change in (("client wants the least spend", dict(secondary=("min_spend",))), ("client requires 10 outcomes and the least spend", dict(secondary=("min_spend",), minimum_outcomes=10)),
                          ("policy least_spend", dict(sizing="least_spend")), ("policy review", dict(sizing="review"))):
        settled = solve(replace(sizing, **change))
        print(f"  {label}: {book(settled['allocations']) if settled['allocations'] else 'review, smallest plan ' + book(settled['candidate_allocations'])}")


if __name__ == "__main__":
    main()
