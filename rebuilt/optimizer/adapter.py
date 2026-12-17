"""Translate a read request into an optimization problem. Used by the agent and by the benchmark over recorded readings.

Nothing is guessed. A reading that cannot be represented faithfully raises Unsupported, and no money is planned."""

from collections import Counter
from dataclasses import replace
from fractions import Fraction as F
from itertools import product
from math import floor

from agent.gemini_reader import overreach, plain
from agent.rules import note_rules, problems

from .model import DEFAULT_SIZING, Action, Audit, Cap, Choice, Gate, Pool, Problem, audit_bounds

OBJECTIVES = {"net_value": "max_net_value", "max_confirmed_outcomes": "max_outcomes",
              "cost_per_outcome": "min_cost_per_outcome"}
TYPES = {"one_option", "whole_only", "min_outcomes", "shared_cap", "ad_cap", "market_cap", "max_rate",
         "min_rate", "zero_tolerance", "unit_value", "deduct_incentive", "round_down", "assume_worst",
         "test_price", "exclude", "one_in_market", "one_of", "rate_each_market", "quoted_option",
         "creative_condition"}
# How much the client wants to buy. Only the exact optimizer knows these, and the historical solver refuses them.
SIZES = {"fill_room": (), "least_spend": (), "spend_exactly": ("amount",), "target_outcomes": ("count",), "fund_markets": ("markets",)}


class Unsupported(ValueError):
    """The reading of the request is insufficient for faithful translation."""


def exact(value):
    return F(str(value))


def cents(value):
    return 100 * exact(value)


def placement(option):
    return f"{option['ad']}/{option['scope']}"


def recorded_rules(request, options, trace):
    rules = trace["read"]["rules"]
    context = [plain(request["question"]), *(plain(o["limit"]["reason"]) for o in options if o["limit"])]
    if trace["read"].get("stop") or trace.get("incomplete"):
        raise Unsupported("recorded interpretation incomplete")
    for rule in rules:
        quote = plain(rule.get("quote", ""))
        if rule["type"] not in TYPES | SIZES.keys() or not quote or not any(quote in line for line in context):
            raise Unsupported("unsupported or unanchored recorded rule")
        if overreach(rule, request, options):
            raise Unsupported("recorded rule outside its signed scope")
    rules = [q for q in rules if q["type"] != "test_price"] + note_rules(options)
    errors = list(problems([q for q in rules if q["type"] not in SIZES], request, options))
    if errors:
        raise Unsupported(errors[0])
    return rules


def conditions(request, options, trace, rules):
    request_id = request["case_id"]
    metric = request["secondary_metric"]
    worst = next((rule for rule in rules if rule["type"] == "assume_worst"), None)
    matched = []
    if worst and all(worst.get(key) is not None for key in ("known", "of", "count")):
        matched = [placement(o) for o in options if o["audits"][metric]["pending"] and
                   exact(worst["of"]) in (o["audits"][metric]["n"], o["audits"][metric]["n"] - exact(worst["count"]))]
    for option in options:
        name, ad, market = placement(option), option["ad"], option["market"]
        items = []
        for rule in rules:
            if rule["type"] == "exclude" and rule["ad"] == ad and rule.get("market", market) == market:
                items.append(Gate("signed_exclusion", "rejected", (request_id,), rule["quote"]))
            if rule["type"] == "min_outcomes" and option["outcome"]["count"] < rule["count"]:
                status = "unknown" if option["outcome"]["pending"] else "rejected"
                items.append(Gate("minimum_confirmed_history", status, tuple(option["outcome"]["refs"]), rule["quote"]))
            if rule["type"] == "creative_condition" and (not rule["ads"] or ad in rule["ads"]):
                seen = [x for x in (trace.get("creative_check") or {}).get(ad, ())
                        if plain(x.get("condition", "")) == plain(rule["text"]) and x.get("evidence")]
                verdicts = {x["verdict"] for x in seen}
                status = "rejected" if "fails" in verdicts else "approved" if verdicts == {"meets"} else "unknown"
                items.append(Gate(f"recorded_creative:{rule['text']}", status,
                                  (request_id, ad) if seen else (), "Recorded creative observation"))
        audit = option["audits"][metric]
        numerator = None if audit["pending"] else (audit["bad"],) * 2
        if matched == [name]:
            # Recorded counts may be JSON floats such as 2.0. Convert before any exact arithmetic.
            numerator = (exact(worst["known"]), exact(worst["known"]) + exact(worst["count"]))
        limit = exact(request["secondary_limit_pct"]) / 100
        items.append(Audit(metric, request["secondary_operator"], limit, numerator, (audit["n"],) * 2, tuple(audit["refs"])))
        for rule in rules:
            if rule["type"] == "rate_each_market":
                items.append(replace(items[-1], id="per_market_rate", limit=exact(rule["percent"]) / 100))
            if rule["type"] == "zero_tolerance":
                # Every other audited metric must show zero. If there is none, the protected metric itself must.
                others = {m: x for m, x in sorted(option["audits"].items()) if m != metric} or {metric: audit}
                items.extend(Audit(f"zero_tolerance:{m}", "<=", 0, None if x["pending"] else (x["bad"],) * 2, (x["n"],) * 2, tuple(x["refs"]))
                             for m, x in others.items())
        yield name, tuple(items)


def fixed_options(request, options, rules, gates):
    """Quoted bundle forecasts and explicit pooled rollout rules."""
    offers = {}
    for rule in rules:
        if rule["type"] == "quoted_option":
            offers.setdefault(rule["text"], []).append(rule)
    if "using its combined projected" not in request["question"]:
        raise Unsupported("quoted offers lack an explicit pooled rollout rule")
    request_id = request["case_id"]
    sources = (request_id,)
    operator = request["secondary_operator"]
    limit = exact(request["secondary_limit_pct"]) / 100
    local = next((exact(r["percent"]) / 100 for r in rules if r["type"] == "rate_each_market"), None)
    actions, terms, for_market = [], [], {}
    for name, legs in sorted(offers.items()):
        prices, offer_gates = [], []
        for leg in legs:
            matched = [o for o in options if (o["ad"], o["market"]) == (leg["ad"], leg["market"])]
            if len(matched) != 1:
                raise Unsupported("quoted leg does not uniquely identify a delivery scope")
            key = placement(matched[0])
            prices.append((key, cents(leg["amount"])))
            offer_gates.extend(g for g in gates[key] if isinstance(g, Gate))
        actions.append(Action(name, tuple(prices), 1, True, sum(exact(q["outcomes"]) for q in legs), sources,
                              gates=tuple(offer_gates)))
        for market in sorted({leg["market"] for leg in legs}):
            members = [leg for leg in legs if leg["market"] == market]
            bad = sum(exact(q["bad"]) for q in members)
            cohort = sum(exact(q["reviewed"]) for q in members)
            for_market.setdefault(market, []).append((name, Audit(market, operator, local or 0, (bad, bad), (cohort, cohort), sources)))
        bad, cohort = (sum(exact(q[field]) for q in legs) for field in ("bad", "reviewed"))
        terms.append((name, Audit(name, operator, limit, (bad, bad), (cohort, cohort), sources)))
    pools = [Pool("pooled_rollout_rate", operator, limit, tuple(terms), sources)]
    if local is not None:
        pools.extend(Pool(f"pooled_market:{market}", operator, local, tuple(terms), sources)
                     for market, terms in sorted(for_market.items()))
    choices = []
    for key in sorted({p for action in actions for p, _ in action.legs}):
        members = tuple((action.id,) for action in actions if key in dict(action.legs))
        if len(members) > 1:
            choices.append(Choice(f"overlapping_offer:{key}", members))
    return actions, choices, pools


def safer_first(actions, audits, operator):
    """Among plans equal on every objective, fill the placement with the better protected rate first, as the historical solver did."""
    def rate(action):
        bounds = audit_bounds(audits[action.id]) if action.id in audits else None
        return None if bounds is None else F(bounds[0]) / bounds[1] * (1 if operator == "<=" else -1)
    rates = {a.id: rate(a) for a in actions}
    order = sorted({r for r in rates.values() if r is not None})
    return [replace(a, preference=len(order) if rates[a.id] is None else order.index(rates[a.id])) for a in actions]


def sized(problem, rules, markets):
    """Apply the size the client asked for. A size that would change the meaning of the goal is refused and never approximated."""
    asked = {}
    for rule in rules:
        if rule["type"] in SIZES:
            if any(rule.get(field) in (None, [], "") for field in SIZES[rule["type"]]):
                raise Unsupported(f"{rule['type']} is missing a field")
            asked.setdefault(rule["type"], []).append(rule)
    single = {}
    for kind, field in (("spend_exactly", "amount"), ("target_outcomes", "count")):
        values = {exact(rule[field]) for rule in asked.get(kind, ())}
        if len(values) > 1:
            raise Unsupported(f"more than one {kind}")
        single[kind] = min(values, default=None)
    if any(set(rule["markets"]) - markets for rule in asked.get("fund_markets", ())):
        raise Unsupported("fund_markets names an unknown market")
    if "least_spend" in asked and ("fill_room" in asked or "spend_exactly" in asked):
        raise Unsupported("the least spend and a larger size are both requested")
    if "fill_room" in asked:
        if any(rule.get("markets") and set(rule["markets"]) != markets for rule in asked["fill_room"]):
            raise Unsupported("the room of only some markets is to be filled")
        if problem.objective == "max_net_value":
            raise Unsupported("filling the room can cost net value, and the request does not say which comes first")
        # At past rates, the plan with the most outcomes uses the room and starts with the cheapest.
        problem = replace(problem, objective="max_outcomes")
    if single["spend_exactly"] is not None:
        amount = 100 * single["spend_exactly"]
        if amount > problem.budget:
            raise Unsupported("the requested spend is above the budget")
        everything = tuple(sorted({p for action in problem.actions for p, _ in action.legs}))
        if everything:
            problem = replace(problem, minimum_spend=amount, caps=(*problem.caps, Cap("exact_spend", everything, amount, (problem.id,))))
    if single["target_outcomes"] is not None:
        problem = replace(problem, minimum_outcomes=single["target_outcomes"])
    if "least_spend" in asked:          # with a stated result, the least money that reaches it is the goal
        problem = replace(problem, objective="min_spend") if "target_outcomes" in asked else replace(problem, secondary=("min_spend",))
    return problem


def build_problem(request, options, trace, sizing=DEFAULT_SIZING):
    rules = recorded_rules(request, options, trace)
    mode = {r["type"] for r in rules}
    sources = (request["case_id"],)
    budget = cents(request["budget_usd"])
    gates = dict(conditions(request, options, trace, rules))
    if "quoted_option" in mode:
        if request["objective"] != "max_confirmed_outcomes":
            raise Unsupported("quoted offers have an unsupported objective")
        actions, choices, pools = fixed_options(request, options, rules, gates)
        actions = safer_first(actions, dict(pools[0].terms), pools[0].operator)
    else:
        actions, choices, pools = [], [], []
        values = {r["ad"]: cents(r["amount"]) for r in rules if r["type"] == "unit_value"}
        default = cents(request["outcome_value_usd"]) if request["outcome_value_usd"] else None
        incentive = next((cents(r["amount"]) for r in rules if r["type"] == "deduct_incentive"),
                         cents(request["incentive_cost_usd"] or 0))
        for o in options:
            key = placement(o)
            price, maximum = F(1), budget
            if "whole_only" in mode:
                if not o["limit"] or not o["limit"]["max_spend_usd"]:
                    raise Unsupported("whole booking has no verified price")
                price, maximum = cents(o["limit"]["max_spend_usd"]), 1
            q = o["outcome"]
            outcome = None if q["pending"] or not o["spend"] else q["count"] * price / cents(o["spend"])
            worth = values.get(o["ad"], default)
            actions.append(Action(key, ((key, price),), maximum, True, outcome, tuple(q["refs"]),
                                  None if worth is None else worth - incentive, floor_outcomes="round_down" in mode,
                                  gates=gates[key]))
        audits = {key: gate for key, items in gates.items() for gate in items if isinstance(gate, Audit) and gate.id == request["secondary_metric"]}
        actions = safer_first(actions, audits, request["secondary_operator"])
    if "one_option" in mode and actions:
        choices.append(Choice("one_booking", tuple((a.id,) for a in actions)))
    caps, scopes = [], {}
    for o in options:
        if o["scope_cap"] is not None:
            scopes.setdefault(o["scope"], []).append(o)
        if o["limit"]:
            caps.append(Cap(f"ad_scope:{placement(o)}", (placement(o),), cents(o["limit"]["max_spend_usd"]),
                            (o["limit"]["limit_id"],)))
            # Signed stock, slots or other capacity. Every outcome uses at least one unit, so it limits projected outcomes.
            units, q = o["limit"].get("remaining_capacity"), o["outcome"]
            if units is not None and "quoted_option" in mode and units > 0:
                raise Unsupported("a signed remaining capacity cannot be compared with a quoted offer")
            if units is not None and not q["pending"] and q["count"]:
                caps.append(Cap(f"capacity:{placement(o)}", (placement(o),), F(floor(exact(units) * cents(o["spend"]) / q["count"])),
                                (o["limit"]["limit_id"],)))
    for scope, members in sorted(scopes.items()):
        caps.append(Cap(f"scope:{scope}", tuple(placement(o) for o in members), cents(members[0]["scope_cap"]), (scope,)))
    for n, rule in enumerate(rules):
        kind = rule["type"]
        if kind in ("shared_cap", "ad_cap", "market_cap"):
            members = [placement(o) for o in options if
                       o["market"] == rule["market"]] if kind == "market_cap" else [
                           placement(o) for o in options if o["ad"] in rule.get("ads", [rule.get("ad")])]
            if members:
                caps.append(Cap(f"{kind}:{n}", tuple(members), cents(rule["amount"]), sources))
        if kind == "one_in_market":
            members = tuple((placement(o),) for o in options if o["market"] == rule["market"])
            if members:
                choices.append(Choice(f"market_choice:{n}", members))
        if kind == "one_of":
            groups = tuple(tuple(placement(o) for o in options if o["ad"] == ad) for ad in rule["ads"])
            if any(groups):
                choices.append(Choice(f"ad_choice:{n}", tuple(g for g in groups if g)))
    if "quoted_option" in mode:
        available = {p for action in actions for p, _ in action.legs}
        caps = [replace(cap, placements=tuple(p for p in cap.placements if p in available))
                for cap in caps if set(cap.placements) & available]
    problem = Problem(request["case_id"], budget, OBJECTIVES[request["objective"]], tuple(actions),
                      caps=tuple(caps), choices=tuple(choices), pools=tuple(pools), sizing=sizing)
    return sized(problem, rules, {o["market"] for o in options}) if mode & SIZES.keys() else problem


def quantities_for(problem, book):
    """Recover a booking representation when the historical row supplies only placement totals."""
    if all(len(action.legs) == 1 and action.id == action.legs[0][0] for action in problem.actions):
        price = {action.id: action.cents for action in problem.actions}
        return {key: amount / price[key] for key, amount in book.items()} if book.keys() <= price.keys() else None
    for bits in product((0, 1), repeat=len(problem.actions)):
        spent = Counter()
        for action, chosen in zip(problem.actions, bits):
            if chosen:
                for key, amount in action.legs:
                    spent[key] += amount
        if dict(spent) == book:
            return {action.id: 1 for action, chosen in zip(problem.actions, bits) if chosen}
    return None
