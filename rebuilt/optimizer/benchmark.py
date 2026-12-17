"""Offline optimizer benchmark. No model calls, no network and no writes outside its own run folder.

Run from code/:
    python -B -X utf8 -m optimizer.benchmark hashes       verify the 301 preserved files
    python -B -X utf8 -m optimizer.benchmark synthetic    greedy, oracle and scaling experiments
    python -B -X utf8 -m optimizer.benchmark held_out     the frozen unseen synthetic group
    python -B -X utf8 -m optimizer.benchmark historical   500-case shadow run over recorded observations
    python -B -X utf8 -m optimizer.benchmark policy       a second unseen group, under each rollout policy

The reports of Phase 2, from before the rollout policy, stay in runs/optimizer_phase2.
"""

import csv
import hashlib
import json
import os
import platform
import random
import sys
import zipfile
from collections import Counter
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path
from statistics import median
from time import perf_counter

from .fixtures import DEVELOPMENT_SEED, HELD_OUT_SEED, POLICY_SEED, mixed, purchases
from .model import DEFAULT_SIZING, SIZING, Action, Cap, Limits, Problem, validate
from .referee import legal, ordered_optimum, referee
from .solve import jsonable, order_for, second_optimum, solve
from .verify import verify

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "code/runs/rollout_policy"
ARCHIVE = ROOT / "submission-stage/rehabilitation-baseline-v3.4/historical-release.zip"
RATIO = "min_cost_per_outcome"


def offline(event, _):
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        raise RuntimeError("network disabled for the benchmark")


def canonical(result):
    return json.dumps(jsonable(result), sort_keys=True, separators=(",", ":")).encode()


def spread(values, digits=3):
    values = sorted(values)
    at = lambda share: values[min(len(values) - 1, int(share * len(values)))]
    return dict(median=round(median(values), digits), p95=round(at(.95), digits), maximum=round(values[-1], digits)) if values else None


def plain(value):
    return None if value is None else round(float(value), 6)


def hashes():
    """Compare both the private archive and the live checkout with the recorded digests."""
    digest = lambda data: hashlib.sha256(data).hexdigest()
    with zipfile.ZipFile(ARCHIVE) as archive:
        expected = json.loads(archive.read("PRESERVATION.json"))["sha256"]
        inside = [name for name, value in expected.items() if digest(archive.read(name)) != value]
    live = [name for name, value in expected.items() if not (ROOT / name).is_file() or digest((ROOT / name).read_bytes()) != value]
    return dict(files=len(expected), changed_in_archive=inside, changed_in_checkout=live)


def crossing_cases():
    """The two audited counterexamples in the historical solver's own input format."""
    for name in ("ad_cap", "shared_cap"):
        places = [("A", "east", 100), ("B", "east", 90), ("A", "west", 90)] + ([("C", "west", 10)] if name == "shared_cap" else [])
        rule = dict(type=name, amount=50, **(dict(ad="A") if name == "ad_cap" else dict(ads=["A", "C"])))
        yield name, 100, places, dict(east=50, west=50), [rule]


def random_crossing(seed, count):
    """Divisible outcome maximization with market and ad-level limits. Both solvers can express all of it."""
    rng = random.Random(seed)
    for n in range(count):
        ads, markets = "ABC"[:rng.randint(2, 3)], ("east", "west")
        places = [(ad, m, rng.randint(5, 100)) for ad in ads for m in markets if rng.random() < .85]
        rules = [dict(type="ad_cap", ad=ad, amount=10 * rng.randint(1, 8)) for ad in ads if rng.random() < .5]
        if rng.random() < .5:
            rules.append(dict(type="shared_cap", ads=sorted(rng.sample(ads, 2)), amount=10 * rng.randint(1, 8)))
        if places:
            yield f"crossing-{seed}-{n}", 10 * rng.randint(3, 15), places, {m: 10 * rng.randint(1, 10) for m in markets}, rules


def both(budget, places, markets, rules):
    """Projected outcomes from the historical greedy solver and from the new one. Yields are per $100 spent."""
    from agent.plan import solve as greedy
    from agent.test_core import R, option

    opts = [option(ad, m, count=n, market=m, cap=markets[m]) for ad, m, n in places]
    old = greedy(dict(R, objective="max_confirmed_outcomes", budget_usd=str(budget)), opts, rules)
    yields = {f"{ad}/{m}": F(n, 100) for ad, m, n in places}
    actions = tuple(Action(key, ((key, 1),), 100 * budget, True, rate / 100, ("synthetic",)) for key, rate in yields.items())
    caps = [Cap(m, tuple(k for k in yields if k.endswith(m)), 100 * cap) for m, cap in markets.items()]
    for i, rule in enumerate(rules):
        members = tuple(k for k in yields if k.split("/")[0] in rule.get("ads", [rule.get("ad")]))
        caps.append(Cap(f"{rule['type']}{i}", members, 100 * rule["amount"]))
    problem = Problem("synthetic", 100 * budget, "max_outcomes", actions, caps=tuple(c for c in caps if c.placements))
    if old["status"] not in ("ok", "tied"):
        return problem, None, None
    book = {f"{ad}/{m}": 100 * v for (ad, m), v in old["book"].items()}
    assert verify(problem, book).feasible
    return problem, verify(problem, book).outcomes, solve(problem)


def continuous_twin(problem):
    """Relax unit-cent purchases to true continuous spend. Its exact optimum bounds the cent optimum."""
    if any(a.floor_outcomes and a.maximum > 1 for a in problem.actions):
        return None
    return replace(problem, domain="rational", actions=tuple(a if a.maximum == 1 else replace(a, integer=False) for a in problem.actions))


def audit_group(seed, count, sizing=DEFAULT_SIZING):
    """Every claim the solver makes about small problems, checked against exhaustive references."""
    tally, seconds, nodes, problems = Counter(), [], [], []
    for problem in mixed(seed, count):
        problem = replace(problem, sizing=sizing)
        if validate(problem):
            tally["generator_rejected"] += 1
            continue
        tally["problems"] += 1
        for amounts in purchases(problem, seed):
            tally["verifier_checks"] += 1
            tally["verifier_disagreements"] += verify(problem, amounts).feasible != legal(problem, amounts)
        truth, started = referee(problem), perf_counter()
        result = solve(problem)
        seconds.append(perf_counter() - started)
        nodes.append(result["nodes_explored"])
        status, value = result["status"], result["primary_objective"]["value"]
        tally[f"status:{status}"] += 1
        tally["repeat_mismatches"] += canonical(solve(replace(problem, actions=problem.actions[::-1], caps=problem.caps[::-1]))) != canonical(result)
        faults = []
        if status in ("optimal", "optimal_primary"):
            tally["claimed_optimal"] += 1
            faults += ["objective_gap"] * (value != truth["primary"])
            faults += ["illegal_plan"] * (not legal(problem, result["quantities"]))
            best = ordered_optimum(problem)
            reached = tuple(-result["incumbent"].spend if s == "min_spend" else result["incumbent"].value(s) for s in order_for(problem))
            faults += ["tie_break"] * ((best is not None) if status == "optimal_primary" else best != reached)
            if problem.objective == RATIO:
                faults += ["sizing"] * (result["sizing"]["maximum_outcomes"]["verification"].outcomes != truth["most_outcomes"])
                least = result["sizing"].get("least_spend")
                faults += ["sizing"] * ((least and least["verification"].spend) != truth["least_spend"])
        faults += ["false_infeasible"] * (status == "infeasible" and truth["feasible"])
        faults += ["false_hold"] * (status == "no_supported_spend" and (truth["primary"] is not None or not truth["feasible"]))
        faults += ["unexpected_status"] * (status not in ("optimal", "optimal_primary", "infeasible", "no_supported_spend"))
        for limits in (Limits(nodes=1), Limits(nodes=3), Limits(active_sets=15), Limits(active_sets=60)):
            cut = solve(problem, limits)
            bound, upper = cut["bound"]["value"], cut["bound"]["direction"] == "upper"
            tally["interrupted_runs"] += cut["status"] in ("feasible_unproven", "no_solution_found")
            faults += ["false_claim_when_stopped"] * (
                cut["status"] in ("optimal", "optimal_primary") and cut["primary_objective"]["value"] != truth["primary"]
                or cut["status"] == "infeasible" and truth["feasible"]
                or cut["status"] == "no_supported_spend" and truth["primary"] is not None)
            faults += ["invalid_bound"] * (bound is not None and truth["primary"] is not None and
                                           (bound < truth["primary"] if upper else bound > truth["primary"]))
        tally.update(f"fault:{name}" for name in faults)
        problems += [dict(id=problem.id, faults=faults)] if faults else []
    return dict(seed=seed, sizing=sizing, counts=dict(sorted(tally.items())), faults=problems,
                milliseconds=spread([1000 * s for s in seconds]), nodes=spread(nodes))


def held_out():
    """Two unseen groups: the one written with the first implementation, and the broader mixed one."""
    from .oracle import best
    from .test_optimizer import held_out as bundled

    tally = Counter()
    for problem in bundled():
        book, value, _ = best(problem)
        result, truth = solve(problem), referee(problem)
        tally["problems"] += 1
        tally[f"status:{result['status']}"] += 1
        tally["oracles_disagree"] += truth["primary"] != value
        if book is None:
            tally["faults"] += result["status"] not in ("infeasible", "no_supported_spend") or (result["status"] == "infeasible") == truth["feasible"]
        else:
            tally["faults"] += (result["status"], result["primary_objective"]["value"], result["quantities"]) != ("optimal", value, book)
    return dict(bundled_group=dict(tally), mixed_group=audit_group(HELD_OUT_SEED, 600))


def policy():
    """Problems nobody looked at while the rollout policy was written."""
    return dict(groups=[audit_group(POLICY_SEED, 400, sizing) for sizing in SIZING])


def scaling():
    """Crossed problems of growing size under the default limits. Yields and caps use a fixed seed."""
    table = []
    for kind in ("continuous", "divisible_cents", "whole_bookings", "rounded_cents"):
        for size in (2, 4, 6, 8, 10, 12):
            runs = []
            for seed in range(5):
                rng = random.Random(f"{DEVELOPMENT_SEED}/{kind}/{size}/{seed}")
                actions = []
                for i in range(size):
                    price = rng.randint(500, 6000) if kind == "whole_bookings" else 1
                    actions.append(Action(f"p{i:02}", ((f"p{i:02}", price),), 1 if price > 1 else 10_000, kind != "continuous",
                                          price * F(rng.randint(20, 400), rng.randint(8000, 30000)), ("synthetic",), floor_outcomes=kind == "rounded_cents"))
                names = [a.id for a in actions]
                caps = tuple(Cap(f"c{i}", tuple(rng.sample(names, max(1, size // 2))), rng.randint(2000, 9000)) for i in range(max(1, size // 2)))
                started = perf_counter()
                result = solve(Problem("scale", 15_000, "max_outcomes", tuple(actions), "rational" if kind == "continuous" else "cents", caps=caps))
                runs.append((result["status"] == "optimal", perf_counter() - started, result["nodes_explored"], result["active_sets_examined"]))
            table.append(dict(kind=kind, placements=size, proven=sum(r[0] for r in runs), runs=len(runs), seconds=spread([r[1] for r in runs]),
                              nodes=spread([r[2] for r in runs]), active_sets=spread([r[3] for r in runs])))
    return table


def synthetic():
    report = dict(counterexamples={}, development=audit_group(DEVELOPMENT_SEED, 600), scaling=scaling())
    for name, *case in crossing_cases():
        problem, old, new = both(*case)
        report["counterexamples"][name] = dict(historical=plain(old), optimizer=plain(new["primary_objective"]["value"]),
                                               referee=plain(referee(continuous_twin(problem))["primary"]), status=new["status"],
                                               allocations_cents={k: int(v) for k, v in new["allocations"].items()})
    tally, lost = Counter(), []
    for _, *case in random_crossing(DEVELOPMENT_SEED, 1000):
        problem, old, new = both(*case)
        if old is None:
            tally["rejected_by_historical_solver"] += 1
            continue
        best = new["primary_objective"]["value"]
        tally["compared"] += 1
        tally["optimizer_worse"] += best < old
        tally["optimizer_unproven"] += new["status"] != "optimal"
        if len(problem.actions) <= 4:  # Elimination grows too fast beyond this for a reference run.
            tally["referee_checked"] += 1
            tally["referee_disagrees"] += referee(continuous_twin(problem))["primary"] != best
        if best > old:
            tally["historical_suboptimal"] += 1
            lost.append(float(1 - old / best))
    report["historical_greedy_on_random_crossing_caps"] = dict(tally, shortfall_when_suboptimal=spread(lost))
    return report


def historical():
    """Recorded reader and creative observations, original tables and the submitted CSV. All read-only."""
    from agent.evidence import options, requests
    from agent.plan import solve as greedy
    from .adapter import Unsupported, build_problem, quantities_for

    traces = json.loads((ROOT / "output.trace.json").read_bytes())
    with (ROOT / "output.csv").open(encoding="utf-8-sig", newline="") as stream:
        submitted = {r["case_id"]: json.loads(r["allocations_json"], parse_float=F, parse_int=F) for r in csv.DictReader(stream)}
    tally, cases, seconds, nodes, sets, bytes_seen = Counter(), [], [], [], [], hashlib.sha256()
    dollars = Counter()
    for key, request in requests().items():
        tally["cases"] += 1
        opts, trace = options(request), traces[key]
        book = {f"{a['ad_variant_id']}/{a['scope']['scope_id']}": 100 * a["allocation_usd"] for a in submitted[key]}
        case = dict(case_id=key)
        cases.append(case)
        try:
            problem = build_problem(request, opts, trace)
        except Unsupported as exc:
            tally["unsupported"] += 1
            case["unsupported"] = str(exc)
            continue
        tally["adapted"] += 1
        tally[f"objective:{problem.objective}"] += 1
        blocked = {a for a, seen in (trace["creative_check"] or {}).items() if any(x["verdict"] != "meets" for x in seen)}
        rerun = greedy(request, opts, trace["read"]["rules"], blocked)["book"]
        tally["historical_solver_reproduces_submission"] += {f"{a}/{s}": 100 * v for (a, s), v in rerun.items()} == book

        old_amounts = quantities_for(problem, book)
        old = verify(problem, old_amounts) if old_amounts is not None else None
        tally["submitted_plan_not_representable"] += old is None
        tally["submitted_plan_feasible"] += bool(old and old.feasible)
        if old and not old.feasible:
            case["submitted_findings"] = [f.id for f in old.findings if f.status in ("violated", "unknown")]

        # The historical splitter filled the best rate first until a limit bound. For a cost-per-outcome
        # request that maximizes outcomes, so that is the objective on which the two solvers are comparable.
        policy = "max_outcomes" if problem.objective == RATIO else problem.objective
        same = solve(replace(problem, objective=policy))
        approved, timed = None, []
        for repeat in range(3):
            variant = problem if repeat < 2 else replace(problem, actions=problem.actions[::-1], caps=problem.caps[::-1])
            started = perf_counter()
            result = solve(variant)
            timed.append(perf_counter() - started)
            approved = approved or result
            tally["repeat_mismatches"] += canonical(result) != canonical(approved)
        bytes_seen.update(canonical(approved))
        seconds.append(median(timed))
        nodes.append(approved["nodes_explored"])
        sets.append(approved["active_sets_examined"])
        tally[f"status:{approved['status']}"] += 1
        tally[f"same_policy_status:{same['status']}"] += 1
        tally["verification_failures"] += "verification_failed" in (approved["status"], same["status"])

        twin = continuous_twin(problem)
        if twin is None:
            tally["no_independent_reference"] += 1
        else:
            reference, linear = referee(twin)["primary"], referee(replace(twin, objective=policy))["primary"]
            tally["independent_optimum_matches"] += reference == approved["primary_objective"]["value"] and linear == same["primary_objective"]["value"]

        if old and old.feasible and same["status"] == "optimal":
            gain = same["primary_objective"]["value"] - old.value(policy)
            tally["solver_correctness:" + ("improved" if gain > 0 else "worse" if gain < 0 else "equal_value")] += 1
            tally["solver_correctness:same_booking"] += same["allocations"] == {k: v for k, v in book.items() if v}
        plan = approved["incumbent"]
        least = approved["sizing"].get("least_spend")
        released = {k: v for k, v in approved["allocations"].items() if v}
        tally["released_without_review"] += bool(released)
        tally["same_optimum_elsewhere"] += bool(second_optimum(problem, approved))
        if twin is not None and problem.objective == RATIO and plan:
            sizes = referee(twin)
            tally["largest_size_matches_reference"] += plan.outcomes == sizes["most_outcomes"]
        before = solve(replace(problem, sizing="review"))       # the Phase 2 behavior before the sizing decision
        tally["sizing_decision:released_before"] += bool(before["allocations"])
        tally["sizing_decision:newly_released"] += bool(released and not before["allocations"])
        tally["sizing_decision:changed_objective_value"] += before["primary_objective"]["value"] != approved["primary_objective"]["value"]
        case.update(objective=problem.objective, status=approved["status"], submitted_spend=plain(old and old.spend), submitted_outcomes=plain(old and old.outcomes),
                    submitted_value=plain(old and old.value(problem.objective)), optimal_value=plain(approved["primary_objective"]["value"]),
                    same_policy_value=plain(same["primary_objective"]["value"]), recommended_spend=plain(plan and plan.spend), recommended_outcomes=plain(plan and plan.outcomes),
                    least_spend=plain(least and least["verification"].spend), least_outcomes=plain(least and least["verification"].outcomes),
                    sizing=approved["sizing_policy"], nodes=approved["nodes_explored"], active_sets=approved["active_sets_examined"])
        if released == {k: v for k, v in book.items() if v}:
            label = "both_withhold_all" if not released else "identical_to_submission"
        elif problem.objective == RATIO and plan and old.value(RATIO) > plan.value(RATIO):
            label = "lower_unit_cost_and_less_volume"
            for name, value in dict(submitted_spend=old.spend, submitted_outcomes=old.outcomes, recommended_spend=plan.spend, recommended_outcomes=plan.outcomes).items():
                dollars[name] += value
        else:
            label = "other_difference"
        case["against_submission"] = label
        tally[f"against_submission:{label}"] += 1
        for name, value in dict(all_submitted_spend=old.spend, all_submitted_outcomes=old.outcomes, all_recommended_spend=plan.spend if plan else 0, all_recommended_outcomes=plan.outcomes if plan else 0).items():
            dollars[name] += value
    return dict(counts=dict(sorted(tally.items())), milliseconds=spread([1000 * s for s in seconds]), nodes=spread(nodes), active_sets=spread(sets),
                decisions_sha256=bytes_seen.hexdigest(),
                totals={k: plain(v / 100 if "spend" in k else v) for k, v in dollars.items()}, cases=cases)


def main():
    sys.addaudithook(offline)
    for name in ("OPENROUTER_API_KEY", "OPENROUTER_CREDENTIAL_FILE"):
        os.environ.pop(name, None)
    jobs = dict(hashes=hashes, synthetic=synthetic, held_out=held_out, historical=historical, policy=policy)
    if len(sys.argv) != 2 or sys.argv[1] not in jobs:
        sys.exit(__doc__)
    name = sys.argv[1]
    report = dict(job=name, python=platform.python_version(), system=platform.system(), **jobs[name]())
    RUN.mkdir(parents=True, exist_ok=True)
    (RUN / f"{name}.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}, indent=1))


if __name__ == "__main__":
    main()
