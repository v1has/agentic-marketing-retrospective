"""Solve and explain a bounded exact allocation problem."""

from dataclasses import fields, is_dataclass
from fractions import Fraction as F

from .model import Limits, exact as model_exact, sizing_source, validate
from .program import Program
from .search import Work, dot, restrict, search
from .verify import verify

# No result of this package is permission to spend. A person or a booking system with its own approval decides that.
AUTHORITY = "recommendation_only"
UNITS = {"min_spend": "cents", "max_net_value": "cents", "max_outcomes": "outcomes",
         "min_cost_per_outcome": "cents_per_outcome"}


def jsonable(value):
    """Serialize exact decisions without floats, including constraint slacks."""
    if isinstance(value, F):
        return {"numerator": value.numerator, "denominator": value.denominator}
    if is_dataclass(value):
        result = {field.name: jsonable(getattr(value, field.name)) for field in fields(value)}
        if hasattr(value, "binding"):
            result.update(binding=value.binding, slack=jsonable(value.slack))
        return result
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    return value


def alternative(name, quantities, result):
    return dict(name=name, quantities=quantities, verification=result)


def order_for(problem):
    stages = list(problem.secondary)
    if problem.objective != "min_cost_per_outcome":
        stages.insert(0, problem.objective)
    elif sizing_source(problem) == "default_policy" and problem.sizing == "max_outcomes":
        stages.append("max_outcomes")
    if "min_spend" not in stages:
        stages.append("min_spend")
    return tuple(stages)


def unsolved(problem, status, reason, work=None):
    """A complete record for a problem that produced no verified plan, with the same keys as a solved one."""
    known = model_exact(problem.budget)
    return dict(
        status=status, termination=reason, authority=AUTHORITY, allocations={}, candidate_allocations={}, quantities={},
        budget=F(problem.budget) if known else None, unallocated_budget=F(problem.budget) if known else None,
        candidate_unallocated_budget=None, unallocated_reason="no_verified_plan",
        primary_objective=dict(name=problem.objective, value=None, units=UNITS.get(problem.objective), proven=False),
        secondary_objectives=[], incumbent=None,
        bound=dict(value=None, direction=None, units=UNITS.get(problem.objective), limitation=reason), gap=None,
        certification=dict(feasibility=None, objective=None, optimality=None, infeasibility=None),
        nodes_explored=work.nodes if work else 0, active_sets_examined=work.active_sets if work else 0,
        sizing={}, sizing_policy=sizing_policy(problem, False) if status not in ("invalid_input", "unsupported") else None, sizing_review_required=False, unresolved_evidence=[], alternatives=[],
        frontier=dict(coverage="none", points=[], dominance=None),
    )


def sizing_policy(problem, proven):
    """How the size of a cost-per-outcome plan was chosen, and whether that choice is proven. None for other objectives."""
    source = sizing_source(problem)
    if source is None:
        return None
    applied = next((s for s in problem.secondary if s in ("max_outcomes", "min_spend")), None) if source == "client" else problem.sizing
    return dict(source=source, applied="least_spend" if applied == "min_spend" else applied, proven=proven,
                basis="stated by the client" if source == "client" else "a business interpretation, not a consequence of minimizing unit cost")


def solve(problem, limits=Limits()):
    """Exact financial optimization. Incomplete searches preserve only proven bounds."""
    issue = validate(problem)
    if issue:
        return unsolved(problem, *issue)
    if any(action.floor_outcomes and not action.integer for action in problem.actions):
        return unsolved(problem, "unsupported", "floor of a continuous action is not supported")
    if any(type(value) is not int or value < 0 for value in (limits.nodes, limits.active_sets, limits.alternatives)) or (
        limits.seconds is not None and not 0 <= limits.seconds < float("inf")
    ):
        return unsolved(problem, "invalid_input", "invalid work limits")
    model, work = Program(problem), Work(limits)
    stage_order = order_for(problem)
    ratio = problem.objective == "min_cost_per_outcome"
    sample = {}

    def remember(point, score, funded=True):
        quantities = model.quantities(point)
        checked = verify(problem, quantities)
        expected = model.objective_values(point)
        if not checked.feasible or (funded and not checked.objective_defined) or (
            (checked.spend, checked.outcomes) != expected[:2] or
            (checked.net_value is not None and checked.net_value != expected[2])
        ):
            raise ArithmeticError("independent verification disagrees with optimization model")
        if len(sample) < limits.alternatives:
            sample.setdefault(tuple(quantities.items()), alternative("search_incumbent", quantities, checked))
        return checked

    zero = (F(),) * len(model.bounds)
    hold = verify(problem, {})
    sizing, tie_status, choice, undefined = {}, "complete", None, None
    try:
        rank = model.ratio_rank if ratio else lambda point: model.linear_rank(stage_order, point)
        primary = search(model, work, rank, remember, seed=zero if hold.feasible and not ratio else None)
        choice = primary.point
        if primary.complete and ratio and choice is None and not hold.feasible:
            # No funded ratio exists. Only an empty feasible region may be called infeasible.
            undefined = search(model, work, lambda point: model.linear_rank(("min_spend",), point),
                               lambda point, score: remember(point, score, funded=False))
        if primary.complete and ratio and choice is not None:
            max_plan = alternative("maximum_outcomes_at_optimal_ratio", model.quantities(choice), remember(choice, primary.score))
            sizing["maximum_outcomes"] = max_plan
            # The ratio search already orders equal ratios by outcomes, spend and placement.
            if stage_order != ("max_outcomes", "min_spend"):
                choice, tie_status = ratio_tie(model, work, choice, stage_order, remember, hold.feasible)
            if tie_status == "complete" and stage_order[0] == "min_spend":
                sizing["least_spend"] = alternative("least_spend_at_optimal_ratio", model.quantities(choice), remember(choice, None))
            elif tie_status == "complete":
                # The smallest plan at the same unit cost, for comparison. Failing to find it does not touch the recommendation.
                least, least_status = ratio_tie(model, work, primary.point, ("min_spend",), remember, hold.feasible)
                if least_status == "complete":
                    sizing["least_spend"] = alternative("least_spend_at_optimal_ratio", model.quantities(least), remember(least, None))
                sizing["least_spend_status"] = least_status
            else:
                sizing["least_spend_status"] = tie_status
        result = remember(choice, None) if choice is not None else (hold if hold.feasible else None)
    except ArithmeticError as exc:
        return unsolved(problem, "verification_failed", str(exc), work)

    quantities = model.quantities(choice) if choice is not None else {}
    direction = "lower" if problem.objective.startswith("min_") else "upper"
    units = UNITS[problem.objective]
    bound = primary.upper[0] if primary.upper is not None else None
    if bound is not None and direction == "lower":
        bound = -bound
    value = result.value(problem.objective) if result else None
    certified = value is not None and bound == value
    status, termination = status_for(primary, undefined, hold.feasible, choice, certified, tie_status)
    diagnostics = candidates(model, sample, sizing, quantities, result, limits.alternatives)
    if certified and any(entry["classification"] == "better_primary" for entry in diagnostics):
        return unsolved(problem, "verification_failed", "a verified alternative beats the claimed optimum", work)
    least = sizing.get("least_spend")
    greatest = sizing.get("maximum_outcomes")
    # At a fixed unit cost, spend and outcomes move together, so either client priority settles the size.
    settled = tie_status == "complete" and sizing_source(problem) != "review"
    ambiguous = bool(ratio and not settled and (tie_status != "complete" or
                     (least and greatest and least["verification"].spend != greatest["verification"].spend)
                     or sizing.get("least_spend_status", "complete") != "complete"))
    allocations = result.placements if status == "optimal" and not ambiguous else {}
    unallocated = F(problem.budget) - sum(allocations.values(), F())
    return dict(
        status=status, termination=termination, authority=AUTHORITY, allocations=allocations, candidate_allocations=result.placements if result else {},
        quantities=quantities, budget=F(problem.budget), unallocated_budget=unallocated,
        candidate_unallocated_budget=F(problem.budget) - result.spend if result else None,
        unallocated_reason=balance_reason(status, result, problem, model.gates, unallocated, ambiguous),
        primary_objective=dict(name=problem.objective, value=value, units=units, proven=certified),
        secondary_objectives=[dict(name=name, value=result.value(name) if result else None, units=UNITS[name],
                                   policy="client" if name in problem.secondary else "sizing_policy" if name == "max_outcomes" else "least_spend_tie_break",
                                   proven=choice is not None and primary.complete and tie_status == "complete")
                              for name in stage_order if name != problem.objective],
        incumbent=result, bound=dict(value=bound, direction=direction, units=units,
                                     limitation=missing_bound(primary, choice) if bound is None else None),
        gap=abs(bound - value) if value is not None and bound is not None else None,
        certification=dict(feasibility="independent_recomputation" if result else None,
                           objective="independent_recomputation" if value is not None else None,
                           optimality="exact_search_bound" if certified else None,
                           infeasibility=None if status != "infeasible" else "exhausted_exact_search"
                           if not any(kind == "unknown" for reasons in model.gates.values() for kind, _, _ in reasons)
                           else "exhausted_exact_search_while_unresolved_options_stay_blocked"),
        nodes_explored=work.nodes, active_sets_examined=work.active_sets, sizing=sizing,
        sizing_policy=sizing_policy(problem, bool(settled and primary.complete and choice is not None)),
        sizing_review_required=ambiguous, unresolved_evidence=[
            dict(action_id=key, constraint_id=rule, sources=sources)
            for key, reasons in model.gates.items() for kind, rule, sources in reasons if kind == "unknown"
        ],
        alternatives=diagnostics, frontier=frontier(diagnostics),
    )


def second_optimum(problem, result, limits=Limits()):
    """A different plan that is equal on every objective, {} if the plan is the only one, or None if that is not known.

    Only the last tie-break is reversed. If the first and the last plan in that order are the same, there is no other.
    """
    if result["status"] != "optimal" or result["sizing_review_required"]:
        return None
    model, work, stages = Program(problem), Work(limits), order_for(problem)
    model.last = -1
    ratio = problem.objective == "min_cost_per_outcome"
    ignore = lambda *args, **kwargs: None
    zero = (F(),) * len(model.bounds)
    hold = verify(problem, {}).feasible
    found = search(model, work, model.ratio_rank if ratio else lambda p: model.linear_rank(stages, p), ignore, seed=zero if hold and not ratio else None)
    point, status = found.point, "complete" if found.complete else found.stop
    if ratio and found.complete and stages != ("max_outcomes", "min_spend"):
        point, status = ratio_tie(model, work, point, stages, ignore, hold)
    if status != "complete" or point is None:
        return None
    other = model.quantities(point)
    if other == result["quantities"]:
        return {}
    checked = verify(problem, other)
    plan = result["incumbent"]
    if not checked.feasible or any(checked.value(name) != plan.value(name) for name in (problem.objective, *stages)):
        raise ArithmeticError("the second optimum is not equal to the first")
    return checked.placements


def ratio_tie(program, work, maximum, stages, remember, origin_feasible):
    """Apply the tie-break order to funded plans at the proven ratio, or say why no plan attains it.

    When buying nothing is legal, the optimal face also contains the empty purchase, whose ratio is
    undefined. Funded plans on that face fall into two groups. Anchored plans use a whole unit or a
    purchase with a stated minimum, so they cannot shrink to nothing. Scalable plans use neither and
    stay legal at any smaller size.
    """
    spend, outcomes, _ = program.objective_values(maximum)
    ratio = spend / outcomes
    face = tuple(c - ratio * q for c, q in zip(program.spend, program.outcomes))
    rows = [(face, F()), (tuple(-v for v in face), F())]
    order = lambda point: program.linear_rank(stages, point)
    if not origin_feasible:
        tied = search(program, work, order, remember, rows=rows, seed=maximum)
        return tied.point, "complete" if tied.complete else tied.stop

    smallest = {i: max(F(int(action.integer)), F(action.minimum)) for i, action in enumerate(program.actions)}
    scalable = program.bounds
    for i, least in smallest.items():
        if least:
            scalable = restrict(scalable, i, high=0)

    def shrinkable(extra):
        return search(program, work, program.ratio_rank, remember, rows=(*rows, *extra), bounds=scalable)

    free = shrinkable(())
    if not free.complete:
        return maximum, free.stop
    if free.point is not None:
        # The empty purchase stands in for arbitrarily small plans. It wins only if funded plans approach it.
        tied = search(program, work, order, lambda p, s: remember(p, s, funded=False), rows=rows, seed=maximum)
        if not tied.complete:
            return maximum, tied.stop
        if program.objective_values(tied.point)[1] > 0:
            return tied.point, "complete"
    anchor = (program.vector({i: -1 / least for i, least in smallest.items() if least}), -F(1))
    tied = search(program, work, order, remember, rows=(*rows, anchor),
                  seed=maximum if dot(anchor[0], maximum) <= anchor[1] else None)
    if not tied.complete:
        return maximum, tied.stop
    if free.point is None:
        return tied.point, "complete"
    if tied.point is None:
        return maximum, "tie_break_not_attained"
    # An anchored plan still wins if every small plan is worse at an earlier stage.
    vectors = {"max_outcomes": program.outcomes, "max_net_value": program.net_value,
               "min_spend": tuple(-v for v in program.spend)}
    level = []
    for name, reached in zip(stages, order(tied.point)):
        if reached < 0:
            return maximum, "tie_break_not_attained"
        level.append((tuple(-v for v in vectors[name]), F()))
        rival = shrinkable(level)
        if not rival.complete:
            return maximum, rival.stop
        if rival.point is None:
            return tied.point, "complete"
    return maximum, "tie_break_not_attained"


def status_for(primary, undefined, hold_feasible, point, certified, tie_status):
    if not primary.complete:
        if certified:
            return "optimal_primary", primary.stop
        return "feasible_unproven" if point is not None else "no_solution_found", primary.stop
    if point is None:
        if undefined is not None and not undefined.complete and undefined.point is None:
            return "no_solution_found", undefined.stop
        if hold_feasible or (undefined is not None and undefined.point is not None):
            return "no_supported_spend", "no_positive_outcome_plan"
        return "infeasible", "exhausted_exact_search"
    if tie_status != "complete":
        return "optimal_primary", tie_status
    return "optimal", "exhausted_exact_search"


def missing_bound(primary, point):
    if primary.complete and point is None:
        return "no feasible plan gives this objective a value"
    return "no proved bound for all unexplored nodes"


def balance_reason(status, result, problem, gates, balance, ambiguous):
    if status == "no_supported_spend":
        return "no_verified_feasible_purchase_with_positive_outcomes"
    if result is None:
        return "no_verified_plan"
    if status in ("no_solution_found", "feasible_unproven"):
        return "search_unresolved"
    if ambiguous:
        return "rollout_size_requires_review"
    if status == "optimal_primary":
        return "tie_break_unresolved"
    if balance == 0:
        return "budget_fully_allocated"
    if problem.objective == "max_net_value" and result.net_value == 0 and result.spend == 0:
        return "no_positive_net_value_with_the_applied_constraints"
    if result.spend == 0 and gates and all(gates.values()):
        return "all_options_blocked_by_evidence"
    if problem.objective == "min_spend":
        return "minimum_feasible_spend"
    return "more_spend_cannot_improve_the_proven_objective_sequence"


def candidates(model, sample, sizing, quantities, selected, limit):
    options = dict(sample)
    for entry in (e for e in sizing.values() if isinstance(e, dict)):
        options[tuple(entry["quantities"].items())] = entry
    if limit:
        options[()] = alternative("no_spend", {}, verify(model.problem, {}))
        for action, (_, maximum) in zip(model.actions[:limit], model.bounds):
            amounts = {action.id: maximum or min(action.maximum, 1)}
            if next(iter(amounts.values())):
                options.setdefault(tuple(amounts.items()), alternative("single_action_probe", amounts, verify(model.problem, amounts)))
    result = []
    for key, entry in options.items():
        assessed = entry["verification"]
        if not assessed.feasible:
            classification = "infeasible" if any(f.status == "violated" for f in assessed.findings) else "unresolved_evidence"
        elif key == tuple(quantities.items()):
            classification = "selected"
        elif not assessed.objective_defined:
            classification = "objective_undefined"
        elif selected and selected.objective_defined:
            objective = model.problem.objective
            difference = assessed.value(objective) - selected.value(objective)
            if difference == 0:
                classification = "equal_primary"
            elif (difference > 0) == objective.startswith("max_"):
                classification = "better_primary"
            else:
                classification = "inferior_primary"
        else:
            classification = "feasible"
        result.append(dict(entry, classification=classification,
                           failure_ids=[f.id for f in assessed.findings if f.status in ("violated", "unknown")]))
    return result


def frontier(alternatives):
    feasible = [candidate for candidate in alternatives if candidate["verification"].feasible]
    pairs = sorted({(c["verification"].spend, c["verification"].outcomes) for c in feasible})
    last_outcomes = None
    points = []
    for spend in sorted({spend for spend, _ in pairs}):
        outcomes = max(q for cost, q in pairs if cost == spend)
        if last_outcomes is None or outcomes > last_outcomes:
            points.append(dict(spend=spend, outcomes=outcomes))
            last_outcomes = outcomes
    return dict(coverage="sampled", points=points, dominance="within_verified_sample")
