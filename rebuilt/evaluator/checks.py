"""Deterministic checks of an answer against the raw records. Each returns findings, and what it could not check stays UNKNOWN."""
import re
from dataclasses import dataclass, field, replace
from fractions import Fraction as F

from evaluation import contract
from optimizer.model import Limits
from optimizer.verify import verify

from . import claims
from .compare import plan
from .formulate import Unformulated, formulate, of, quantities, required_audits
from .records import dashboard, money
from .schema import TYPES, Evidence, Finding, Observation

CELLS = dict(allocations='allocations_json', metrics='decision_metrics_json', creative='creative_recommendations_json', tests='comparisons_json', refs='evidence_refs_json')


@dataclass
class Answer:
    row: dict
    left: F | None = None
    allocations: list = field(default_factory=list)
    metrics: list = field(default_factory=list)
    creative: list = field(default_factory=list)
    tests: list = field(default_factory=list)
    refs: list = field(default_factory=list)
    unreadable: tuple = ()

    @property
    def rationale(self):
        return self.row.get('rationale') or ''

    @property
    def booking(self):
        out = {}
        for x in self.allocations:
            key = f"{x['ad_variant_id']}/{x['scope']['scope_id']}"
            out[key] = out.get(key, F(0)) + F(str(x['allocation_usd']))
        return out


def usd(x):
    return f'${float(x):,.2f}'.replace('.00', '')


def ok(category, severity, claim, location, why, evidence=(), **more):
    return Finding(category, severity, 'PASS', 'supported', claim, location, why, tuple(evidence), **more)


def bad(category, severity, claim, location, why, evidence=(), basis='contradicted', **more):
    return Finding(category, severity, 'FAIL', basis, claim, location, why, tuple(evidence), **more)


def unknown(category, severity, claim, location, why, evidence=(), basis='not_checked', **more):
    return Finding(category, severity, 'UNKNOWN', basis, claim, location, why, tuple(evidence), **more)


def against(source, text):
    return Evidence(source, text, False)


def backing(source, text):
    return Evidence(source, text, True)


# ---- 1 contract ---------------------------------------------------------------------------------------------------------------------

def open_answer(row, case):
    """Parse each cell by itself, so that one broken cell does not hide a problem in another."""
    answer, out, broken = Answer(row), [], []
    blank = {h: '[]' if h.endswith('_json') else '0' if h == 'unallocated_budget_usd' else row.get(h, '') for h in contract.HEADER}
    for n, (name, cell) in enumerate(CELLS.items()):
        try:
            setattr(answer, name, contract.parse({**blank, cell: row[cell]})[n])
        except (KeyError, ValueError, TypeError, AttributeError, RecursionError) as e:
            broken.append(name)
            out.append(bad('contract', 'critical', f'{cell} is well formed', cell, f'The cell cannot be read: {e}', check='contract'))
    try:
        contract.parse({**blank, 'unallocated_budget_usd': row['unallocated_budget_usd']})
        answer.left = F(str(row['unallocated_budget_usd']))
    except (KeyError, ValueError, TypeError, ZeroDivisionError) as e:
        broken.append('left')
        out.append(bad('contract', 'critical', 'unallocated_budget_usd is well formed', 'unallocated_budget_usd', f'The amount cannot be read: {e}', check='contract'))
    if row.get('case_id') != case.id:
        out.append(bad('contract', 'critical', f"The answer is for {row.get('case_id')}", 'case_id', f'The request is {case.id}', check='contract'))
    if not (row.get('rationale') or '').strip():
        out.append(bad('completeness', 'major', 'The answer has a rationale', 'rationale', 'There is no explanation', basis='missing_evidence', check='contract'))
    answer.unreadable = tuple(broken)
    if not out:
        out.append(ok('contract', 'critical', 'All cells follow the published contract', 'row', 'Every cell was parsed and typed', check='contract'))
    return answer, out


# ---- 2 financial --------------------------------------------------------------------------------------------------------------------

def settled(reading):
    """The part of a reading that code can enforce. The rest is reported elsewhere and never dropped silently."""
    return replace(reading, requirements=tuple(q for q in reading.requirements if not q.ambiguous and (TYPES[q.type].formulated or q.kind in ('question', 'context'))), faults=())


def legal(case, answer, reading, observations):
    """Is the booking allowed under the limits we read ourselves?"""
    booking, where = answer.booking, 'allocations_json'
    if {'allocations', 'left'} & set(answer.unreadable):
        return [unknown('constraints', 'critical', 'The booking respects every limit', where, 'The booking could not be read', check='financial')]
    out, total = [], sum(booking.values(), F(0))
    if total + answer.left != case.budget:
        out.append(bad('constraints', 'critical', f'{usd(total)} booked and {usd(answer.left)} left', where, f'They add up to {usd(total + answer.left)}. The budget is {usd(case.budget)}.',
                       [against(case.id, f'budget {usd(case.budget)}')], check='balance'))
    strange = sorted(booking.keys() - case.placements.keys())
    for name in strange:
        out.append(bad('constraints', 'critical', f'{name} is funded', where, 'This ad has no eligible placement with past delivery in that scope', [against(case.id, 'not among the eligible placements')], check='eligibility'))
    try:
        # Targets are no limits: whether the booking reaches them is asked separately.
        problem = replace(formulate(case, settled(reading), observations), budget=100 * case.budget, minimum_spend=0, minimum_outcomes=0)
    except Unformulated as e:
        return out + [unknown('constraints', 'critical', 'The booking respects every limit', where, f'The limits could not be formulated: {e}', check='financial')]
    result = verify(problem, quantities(problem, {k: v for k, v in booking.items() if k not in strange}))
    for f in result.findings:
        if f.status not in ('violated', 'unknown'):
            continue
        name, _, rule = f.id.partition(':')
        safety = any(k in f.id for k in ('protected_rate', 'zero_tolerance', 'rate_each_market'))
        category = 'creative' if 'creative:' in f.id else 'audit' if safety else 'constraints'
        shown = '' if f.observed is None or f.limit is None else f' Observed {float(f.observed):g}, limit {f.operator} {float(f.limit):g}{"" if safety else " (cents or units)"}.'
        evidence = [against(s, f.id) for s in f.sources] or [against(case.id, f.id)]
        if f.status == 'unknown' and category == 'creative':
            out.append(unknown(category, 'critical', f'{name} meets the creative condition', where, f'Nobody has confirmed "{rule.partition(":")[2]}" for this ad', basis='missing_evidence', check='creative'))
        elif f.status == 'unknown' and reading.faults:
            out.append(unknown(category, 'critical', f'{name} is funded', where, f'{f.id} is open in the records. Only the words of the request could settle it, and there is no usable second reading of them.', evidence, basis='missing_evidence', check='financial'))
        elif f.status == 'unknown':
            out.append(bad(category, 'critical', f'{name} is funded', where, f'{f.id} is not settled at the cutoff, and money needs settled evidence.', evidence, basis='missing_evidence', check='financial'))
        else:
            out.append(bad(category, 'critical', f'The booking respects {f.id}', where, f'It does not.{shown}', evidence, check='financial'))
    if not out:
        tight = [f.id for f in result.findings if f.binding and f.sources]
        out.append(ok('constraints', 'critical', 'The booking respects every limit we read', where, f'{len(result.findings)} limits recomputed from the records' + (f'. Fully used: {", ".join(tight)}' if tight else ''),
                      [backing(s, f.id) for f in result.findings if f.status == 'satisfied' for s in f.sources][:12] or [backing(case.id, 'budget')], check='financial'))
    return out


def best(case, answer, reading, observations, production, comparison, trace, limits=Limits()):
    """Is it the right booking for what the client asked? This needs the whole reading."""
    where, claim = 'allocations_json', 'The booking is the best one for the request'
    if {'allocations', 'left'} & set(answer.unreadable):
        return [unknown('objective', 'major', claim, where, 'The booking could not be read', check='objective')]
    if reading.faults:
        return [unknown('objective', 'major', claim, where, f'No usable second reading: {reading.faults[0]}', check='objective')]
    mine = comparison.independent if comparison else plan(case, reading, observations, limits)
    if not mine.solved:
        why = mine.fault or f"our own search ended with {mine.result['status']}"
        return [unknown('objective', 'major', claim, where, f'We could not settle the best plan: {why}', basis='ambiguous' if 'ambiguous' in why else 'not_checked', check='objective')]
    problem, booking = mine.problem, answer.booking
    units = quantities(problem, booking)
    checked = verify(problem, units) if units is not None else None
    if checked is None or not checked.feasible:
        return [unknown('objective', 'major', claim, where, 'The booking breaks a limit, so its value is not compared', check='objective')]
    blind = unseen(case, reading, observations)
    if blind and plan(case, reading, (*observations, *blind), limits).booking != mine.booking:
        return [unknown('objective', 'major', claim, where, f"Nobody has looked whether {', '.join(sorted({o.ad for o in blind}))} meets \"{blind[0].condition}\", and the best plan depends on it", basis='missing_evidence', check='objective')]
    value, top, goal = checked.value(problem.objective), mine.result['primary_objective']['value'], problem.objective
    plans = [backing(case.id, f'best plan we found and verified: {shown_plan(mine.booking)}'), backing('allocations', f'submitted plan: {shown_plan(booking)}')]
    if not booking and mine.result['status'] == 'no_supported_spend':
        return [ok('objective', 'major', claim, where, 'No purchase is supported by the evidence', plans, check='objective')]
    if mine.booking == booking or (value is not None and value == top and (checked.outcomes, checked.spend) == (mine.outcomes, sum(mine.booking.values(), F(0)) * 100)):
        return [ok('objective', 'major', claim, where, f'Its value for {goal} equals the proven optimum under our reading', plans, check='objective')]
    stage = origin(booking, production, trace)
    if value is not None and value == top:
        return [Finding('sizing', 'minor', 'PARTIAL', 'supported', claim, where, f'The value for {goal} is the best possible, but the size differs from the default policy ({shown_plan(mine.booking)})', tuple(plans), check='objective', stage=stage)]
    shown = 'nothing is bought' if value is None else f'{float(value):.6g}'
    return [bad('objective', 'major', claim, where, f'For {goal} the booking reaches {shown}. A legal plan reaches {float(top or 0):.6g} (cents or outcomes).', [replace(plans[0], supports=False), plans[1]],
                correction=f'Book {shown_plan(mine.booking)}', stage=stage, check='objective')]


def unseen(case, reading, observations):
    """The observations that a creative condition needs and nobody has made, as if each ad had passed."""
    looked = {(o.ad, o.condition) for o in observations}
    return [Observation(ad, q.fields['text'], True, 'assumed', 'assumed') for q in of(reading, 'creative_condition') for ad in case.ads if ad in (q.fields.get('ads') or (ad,)) and (ad, q.fields['text']) not in looked]


def shown_plan(booking):
    return ', '.join(f'{k} {usd(v)}' for k, v in sorted(booking.items())) or 'nothing'


def decided(trace):
    """The allocation the production solver decided, if the trace has one."""
    book = ((trace or {}).get('decision') or {}).get('allocations')
    return None if not isinstance(book, dict) else {k: F(str(v)) for k, v in book.items()}


def origin(booking, production, trace):
    """Where a wrong booking arose, as far as the production reading and decision show it."""
    if decided(trace) is not None and decided(trace) != booking:
        return 'explanation'
    if production is None or not production.solved:
        return None
    if production.booking == booking:
        return 'requirement_extraction'         # right for its own reading, so the reading is the problem
    units = quantities(production.problem, booking)
    return 'optimization' if units is not None and verify(production.problem, units).feasible else 'formulation'


def consistency(case, answer, production, trace):
    """Does the answer follow from the production side's own reading? Separates the solver and the writer from the reader."""
    out, booking, d = [], answer.booking, (trace or {}).get('decision') or {}
    if 'allocations' in answer.unreadable or not d:
        return out
    plan_ = decided(trace)
    if plan_ is not None and plan_ != booking:
        out.append(bad('contradiction', 'critical', 'The answer books what the solver decided', 'allocations_json', f'The solver decided {shown_plan(plan_)}. The answer books {shown_plan(booking)}.',
                       [against('trace.decision', shown_plan(plan_))], stage='explanation', check='composition'))
    if d.get('status') == 'optimal' and production and production.solved:
        units = quantities(production.problem, booking if plan_ is None else plan_)
        if units is None:
            return out
        book, goal = verify(production.problem, units), production.problem.objective
        value, top = book.value(goal), production.result['primary_objective']['value']
        if not book.feasible:
            out.append(bad('optimality', 'critical', 'The trace calls the plan optimal', 'trace.decision', 'The plan breaks a limit that the production reading itself contains', [against('trace.decision', f.id) for f in book.findings if f.status in ('violated', 'unknown')],
                           stage='formulation', check='optimality'))
        elif top is not None and (value is None or (value > top if goal.startswith('min_') else value < top)):
            out.append(bad('optimality', 'major', 'The trace calls the plan optimal', 'trace.decision', f'For the same reading, {shown_plan(production.booking)} is better. If the plan follows an instruction that this reading does not show, the reading is incomplete and not the solver wrong.',
                           [against('trace.decision', f"{'nothing bought' if value is None else format(float(value), '.6g')} against {float(top):.6g}")], stage='optimization', check='optimality'))
        else:
            out.append(ok('optimality', 'major', 'The trace calls the plan optimal', 'trace.decision', 'True for the production reading, recomputed. It says nothing about whether that reading is right.', [backing('trace.decision', shown_plan(booking))], check='optimality'))
    return out


# ---- 3 evidence ---------------------------------------------------------------------------------------------------------------------

def citations(case, answer):
    out, good = [], 0
    if 'refs' in answer.unreadable:
        return [unknown('provenance', 'major', 'The citations exist and count', 'evidence_refs_json', 'The cell could not be read', check='citations')]
    if not answer.refs:
        return [bad('provenance', 'major', 'The answer cites its evidence', 'evidence_refs_json', 'There are no citations', basis='missing_evidence', check='citations')]
    owners, every = {}, [x['ad_id'] for x in case.store.t['ads']]
    for p in case.placements.values():
        for k in (*p.deliveries, *p.outcome_refs, *p.superseded, *(i for a in p.audits.values() for i in a.refs)):
            owners[k] = p
    for n, x in enumerate(answer.refs):
        key, detail, where, found = x['source_id'], x['detail'], f'evidence_refs_json[{n}]', []
        claim = f'{key}: {detail}'
        if key == case.id:
            good += 1
            continue
        record = case.store.find(key)
        if record is None:
            out.append(bad('provenance', 'critical', claim, where, 'No such record exists', [against(key, 'not in the data')], check='citations'))
            continue
        if record.date and record.date > case.as_of:
            out.append(bad('temporal', 'critical', claim, where, f'The record is from {record.date}, after the cutoff {case.as_of}', [against(key, f'dated {record.date}')], check='cutoff'))
            continue
        if not case.related(record):
            out.append(bad('provenance', 'major', claim, where, 'The record belongs to another request', [against(key, f'scope {record.scope}, ad {record.ad}')], check='citations'))
            continue
        row = record.rows[0] if record.rows else {}
        plainly = detail.replace('_', ' ').lower()
        named = {ad for _, _, ad in claims.names([ad for ad in every if ad.replace('_', ' ') in plainly], detail)}
        if record.ad and len(named) == 1 and named != {record.ad}:
            other = next(iter(named))
            found.append(bad('attribution', 'major', claim, where, f'The record is about {record.ad}, not {other}', [against(key, f'ad {record.ad}')], correction=f'Attribute it to {record.ad}', check='attribution'))
        if record.table in ('outcome_reports', 'secondary_reports'):
            for pattern, fields in ((r'(?<![\w,.])(\d[\d,]*) qualifying outcomes', ('count',)), (r'\b(\d[\d,]*) of (\d[\d,]*)(?=\s*(?:\.(?!\d)|$|;|,|reviewed|audited))', ('numerator', 'denominator'))):
                m = re.search(pattern, detail) if fields[0] in row else None
                whole = owners[key].outcomes if key in owners and fields == ('count',) else None      # a detail may give the total over several deliveries
                said = m and [F(v.replace(',', '')) for v in m.groups()]
                if m and said != [money(row[f]) for f in fields] and said != [whole]:
                    found.append(bad('numerical', 'major', claim, where, f"The record has {' of '.join(str(row[f]) for f in fields)}", [against(key, f'{f} {row[f]}') for f in fields], check='citation figures'))
        p = owners.get(key)
        if record.table == 'outcome_reports' and p and key in p.superseded and re.search(r'^\S+ in [^:]+: [\d,]+ qualifying outcomes|^(?:final|settled)\b[^.]*\d', detail, re.I):
            found.append(bad('authority', 'critical' if dashboard(row) else 'major', claim, where, f"This report {p.superseded[key]}. The settled result is {', '.join(p.outcome_refs) or 'not available'}.",
                             [against(key, (row.get('measurement_definition') or row['stage'])[:160])] + [against(i, 'governing report') for i in p.outcome_refs], check='authority'))
        out += found
        good += not found
    listed = {x['source_id'] for x in answer.refs}
    for name in sorted(answer.booking.keys() & case.placements.keys()):
        lacking = [i for i in case.placements[name].outcome_refs if i not in listed]
        if lacking:
            out.append(bad('completeness', 'major', f'The results of {name} are cited', 'evidence_refs_json', 'The placement is funded, but the report with its results is not cited', [against(i, 'governing result') for i in lacking], basis='missing_evidence',
                           correction=f"Cite {', '.join(lacking)}", check='citations'))
    if not out:
        out.append(ok('provenance', 'major', f'{good} citations exist, belong to the request and date from before the cutoff', 'evidence_refs_json', 'Each was looked up in the raw tables. This does not show that its description is complete.',
                      [backing(x['source_id'], 'found') for x in answer.refs[:40]], check='citations'))
    return out


def near(value, shown):
    """Equal at the precision the answer uses."""
    return value is not None and shown is not None and abs(F(value) - F(str(shown))) <= F(1, 2 * 10 ** len(str(shown).partition('.')[2]))


def exact(value, shown):
    """Data fields hold numbers for further use, so rounding beyond the cent is an error there. Prose may round."""
    return value is not None and shown is not None and abs(F(value) - F(str(shown))) <= F(1, 200)


def own_figures(p, goal, values, costs, metric):
    """The records' figures for one placement, by the names the answer uses."""
    worth = values.get(p.ad)
    a = p.audits.get(metric)
    return dict(spend_usd=p.spend, qualifying_outcomes=p.outcomes, cost_per_outcome=p.unit_cost, max_confirmed_outcomes=p.outcomes,
                net_value=None if worth is None or p.outcomes is None else (worth - costs) * p.outcomes - p.spend,
                rate=None if a is None or a.rate is None else 100 * a.rate, numerator=a and a.bad, denominator=a and a.n)


def reported(case, answer, p, metric):
    """Do the data fields of the answer give this audit, with the figures of the records?"""
    a = p.audits.get(metric)
    return a is not None and a.rate is not None and any(
        f"{m['ad_variant_id']}/{m['scope']['scope_id']}" == p.name and m['secondary']['name'] == metric and exact(100 * a.rate, m['secondary']['value']) for m in answer.metrics)


def unmentioned(case, answer):
    """Placements that look as good as a funded one, got no money and are named in no sentence of the answer. The only gap that code can show by itself.
    If nothing is funded, one reason can cover every ad without naming it, so code shows nothing."""
    words = ' '.join([answer.rationale, *(t.get('finding') or t.get('decision_rule') or '' for t in answer.tests)])
    named, paid = {ad for _, _, ad in claims.names(case.ads, words)}, [case.placements[k].unit_cost for k in answer.booking if k in case.placements]
    attractive = lambda p: paid and (p.unit_cost is None or any(c is None or p.unit_cost < c for c in paid))
    return [p.name for p in case.placements.values() if p.name not in answer.booking and attractive(p) and p.ad not in named and not re.search(rf'\b{re.escape(p.market)}\b', words, re.I)]


def explained_by_words(case, p, shown):
    """Can a net value follow from an amount in the client's own words? Without a reading, nobody has said which amount counts."""
    words = [f.value for t in case.context().values() for f in claims.figures(t) if f.unit == 'usd']
    worths, costs = [*words, money(case.request['outcome_value_usd'])], [*words, money(case.request['incentive_cost_usd']) or F(0)]
    return p.outcomes is not None and any(exact((w - c) * p.outcomes - p.spend, shown) for w in worths if w is not None for c in costs)


def metrics(case, answer, reading):
    out, seen, r = [], {}, case.request
    if 'metrics' in answer.unreadable:
        return [unknown('numerical', 'critical', 'The decision metrics match the records', 'decision_metrics_json', 'The cell could not be read', check='metrics')]
    default, stated = money(r['outcome_value_usd']), {q.fields['ad']: F(str(q.fields['amount'])) for q in of(reading, 'unit_value')}
    values = {ad: stated.get(ad, default) for ad in case.ads}
    cost = next((F(str(q.fields['amount'])) for q in of(reading, 'deduct_incentive')), money(r['incentive_cost_usd']) or F(0))
    for n, m in enumerate(answer.metrics):
        name, where = f"{m['ad_variant_id']}/{m['scope']['scope_id']}", f'decision_metrics_json[{n}]'
        p, goal, s = case.placements.get(name), m['primary']['name'], m['secondary']
        if not p:
            out.append(bad('attribution', 'major', f'Metrics for {name}', where, 'This ad has no eligible placement with past delivery in that scope', [against(case.id, name)], check='metrics'))
            continue
        seen[name] = p
        if goal != r['objective']:
            out.append(bad('objective', 'major', f'{name} is judged by {goal}', where, f"The request optimizes {r['objective']}", [against(case.id, r['objective'])], check='metrics'))
        if s['name'] != r['secondary_metric']:
            out.append(bad('audit', 'critical', f"{name} is checked on {s['name']}", where, f"The client protects {r['secondary_metric']}", [against(case.id, r['secondary_metric'])], check='metrics'))
            continue
        a, true = p.audits[s['name']], own_figures(p, goal, values, cost, s['name'])
        report, audit = p.outcome_refs[0] if p.outcome_refs else p.deliveries[0], a.refs[0] if a.refs else name
        said = [('spend_usd', m.get('spend_usd'), p.deliveries[0]), ('qualifying_outcomes', m.get('qualifying_outcomes'), report), ('rate', s['value'], audit), ('numerator', s.get('numerator'), audit), ('denominator', s.get('denominator'), audit)]
        if goal == 'net_value' and values.get(p.ad) is None:
            out.append(unknown('numerical', 'major', f"{name} net value {m['primary']['value']}", where, 'The value of an outcome is stated in words, and no second reading gives it', check='metrics'))
        elif goal in true:
            said.append((goal, m['primary']['value'], report))
        for what, shown, source in said:
            if shown is None or exact(true[what], shown):
                continue
            if what == 'net_value' and reading.faults and explained_by_words(case, p, shown):
                out.append(unknown('numerical', 'major', f'{name} net_value {shown}', where, "It follows from an amount in the client's words. Without a second reading, nobody has confirmed that this amount applies.", [against(case.id, 'request')], basis='missing_evidence', check='metrics'))
                continue
            owners = [q.name for q in case.placements.values() if q is not p and exact(own_figures(q, goal, values, cost, s['name'])[what], shown)]
            right = 'no value' if true[what] is None else format(float(true[what]), '.6g')
            out.append(bad('attribution' if owners else 'numerical', 'critical', f'{name} {what} {shown}', where, f'The records give {right}.' + (f" The value belongs to {', '.join(owners)}." if owners else ''),
                           [against(source, f'{what} {right}')], correction='' if true[what] is None else f'{what} {right}', check='metrics'))
        if not near(100 * case.limit, s['limit']) or s['operator'] != r['secondary_operator']:
            out.append(bad('audit', 'critical', f"{name} is held to {s['operator']} {s['limit']}", where, f"The request says {r['secondary_operator']} {r['secondary_limit_pct']}%", [against(case.id, 'protected limit')], check='metrics'))
        truth = None if a.rate is None else case.meets(a.rate)
        if s['meets_limit'] != truth:
            out.append(bad('audit', 'critical', f"{name} meets_limit is {s['meets_limit']}", where, 'The audit is not settled' if truth is None else f'The rate is {float(100 * a.rate):.4g}% against {r["secondary_operator"]} {float(100 * case.limit):g}%',
                           [against(i, f'{a.bad} of {a.n}') for i in a.refs], check='metrics'))
        for part, real, label, source in ((m['primary'], p.outcomes, 'outcome', report), (s, a.bad, 'audit', audit)):
            if part['status'] == 'confirmed' and real is None:
                out.append(bad('uncertainty', 'critical', f'The {label} for {name} is confirmed', where, 'No settled result exists at the cutoff', [against(source, 'no count yet')], check='metrics'))
            if part['status'] == 'pending' and real is not None:
                out.append(bad('uncertainty', 'major', f'The {label} for {name} is pending', where, 'A settled result exists at the cutoff', [against(source, f'{real}')], check='metrics'))
        if (forecast := m.get('projection')) and p.unit_cost:
            expected = F(str(forecast['spend_usd'])) / p.unit_cost
            if not near(expected, forecast['qualifying_outcomes']) and forecast['qualifying_outcomes'] != expected // 1:
                if reading.faults or of(reading, 'quoted_option'):
                    out.append(unknown('numerical', 'major', f"{name} projects {forecast['qualifying_outcomes']} outcomes", where, f'Past rates give {float(expected):.6g}. A quoted offer could explain the difference.', [against(report, 'past rate')], basis='missing_evidence', check='metrics'))
                    continue
                out.append(bad('numerical', 'critical', f"{name} projects {forecast['qualifying_outcomes']} outcomes", where, f'Past rates give {float(expected):.6g}', [against(report, 'past rate')], check='metrics'))
    for name in sorted(answer.booking.keys() & case.placements.keys() - seen.keys()):
        out.append(bad('completeness', 'critical', f'{name} is funded', 'decision_metrics_json', 'Its results are not reported', [against(case.placements[name].deliveries[0], 'has results')], basis='missing_evidence', check='metrics'))
    if seen and not out:
        out.append(ok('numerical', 'critical', f'{len(seen)} placements with spend, outcomes, objective value and protected rate', 'decision_metrics_json', 'All recomputed from the raw records at the precision shown',
                      [backing(i, 'recomputed') for p in seen.values() for i in (*p.deliveries, *p.outcome_refs)][:24], check='metrics'))
    return out


def audits(case, answer, reading):
    """Every audit the client asks for has to be in the answer when it exists, and has to hold money back when it does not."""
    out, cited, main = [], {x['source_id'] for x in answer.refs}, case.request['secondary_metric']
    if 'refs' in answer.unreadable:
        return [unknown('audit', 'critical', 'All required audits are reported', 'evidence_refs_json', 'The cell could not be read', check='audits')]
    for p in case.placements.values():
        for metric in (main, *required_audits(case, p, settled(reading))):
            a, booked = p.audits.get(metric), p.name in answer.booking
            title, where = f'{metric} for {p.name}', 'evidence_refs_json'
            if a is None or not a.refs:
                if booked:
                    out.append(bad('audit', 'critical', title, where, 'The placement is funded, but no such audit exists at the cutoff', [against(case.id, metric)], basis='missing_evidence', check='audits'))
                else:
                    out.append(ok('audit', 'critical', title, where, 'No such audit exists, and the placement gets no money', [backing(case.id, 'not funded')], check='audits'))
                continue
            state = f"{a.bad if a.bad is not None else 'open'} of {a.n}"
            if set(a.refs) <= cited:
                out.append(ok('audit', 'critical', title, where, f'Cited: {state}', [backing(i, metric) for i in a.refs], check='audits'))
            elif not booked and metric == main and reported(case, answer, p, metric):
                out.append(Finding('audit', 'minor', 'PARTIAL', 'supported', title, where, f"The data fields give it correctly ({state}) and no money depends on it, but its source is not cited", tuple(backing(i, metric) for i in a.refs), correction=f"Cite {', '.join(a.refs)}", check='audits'))
            else:
                out.append(bad('audit', 'critical' if booked or metric != main else 'major', title, where, f'The audit is on file ({state}), but the answer does not cite it', [against(i, metric) for i in a.refs if i not in cited],
                               basis='missing_evidence', correction=f"Report {', '.join(a.refs)}", check='audits'))
    return out


# ---- text ---------------------------------------------------------------------------------------------------------------------------

def later_figures(case):
    """Results that were published after the cutoff."""
    for p in case.placements.values():
        for d in p.deliveries:
            for x in case.store.reports.get(('outcome_reports', d), ()):
                if x['reported_on'] > case.as_of and x['count']:
                    yield claims.Fact(p.ad, p.market, 'count', money(x['count']), x['event'], x['report_id'])
                    yield claims.Fact(p.ad, p.market, 'usd', p.spend / money(x['count']), f"cost per {x['event']}", x['report_id'])
            for x in case.store.reports.get(('secondary_reports', d), ()):
                if x['reported_on'] > case.as_of and x['numerator'] is not None and x['denominator']:
                    yield claims.Fact(p.ad, p.market, 'pct', 100 * money(x['numerator']) / money(x['denominator']), x['metric'], x['report_id'])


def text(case, answer, reading):
    """Only what names its subject and can be looked up. Meaning belongs to the semantic layer."""
    out, booking = [], answer.booking
    if {'allocations', 'left'} & set(answer.unreadable):
        return [unknown('contradiction', 'major', 'The rationale matches the booking', 'rationale', 'The booking could not be read', check='text')]
    values = {q.fields['ad']: F(str(q.fields['amount'])) for q in of(reading, 'unit_value')}
    known, common = claims.facts(case, booking, values=values), claims.shared(case, booking, answer.left)
    for n, s, why, subject in claims.actions(case, answer.rationale, booking):
        out.append(bad('contradiction', 'critical', s, f'rationale[{n}]', f'The text does not match the booking: {why}', [against('allocations', f'{k} {usd(booking.get(k, 0))}') for k in subject], stage='explanation', check='text'))
    for n, s, odd in claims.misplaced(case, answer.rationale, known, common):
        out.append(bad('attribution', 'critical', s, f'rationale[{n}]', '; '.join(f"{f.text} is tied to {', '.join(tied)} but belongs to {match[0].ad} ({match[0].what})" for f, tied, match in odd),
                       [against(match[0].source, f'{match[0].ad} {match[0].what}') for _, _, match in odd], stage='explanation', check='text'))
    later = list(later_figures(case))
    for n, s in enumerate(claims.sentences(answer.rationale)):
        named = {ad for _, _, ad in claims.names(case.ads, s)}
        for f in claims.figures(s):
            if claims.given(f, common):
                continue
            hit = [x for x in later if x.ad in named and x.unit == f.unit and claims.says(f, x.value)]
            if hit and f.value > 9 and not any(x.unit == f.unit and claims.says(f, x.value) for x in known):
                out.append(bad('temporal', 'critical', s, f'rationale[{n}]', f'{f.text} for {hit[0].ad} appears only in {hit[0].source}, which is from after the cutoff {case.as_of}', [against(hit[0].source, hit[0].what)], stage='evidence', check='cutoff'))
            elif len(named) == 1 and f.unit == 'pct' and not claims.CONDITIONAL.search(s):
                ad = next(iter(named))
                mine = [(p, m, a) for p in case.placements.values() if p.ad == ad for m, a in p.audits.items()]
                if mine and all(a.rate is None for _, _, a in mine) and not any(x.ad == ad and x.unit == 'pct' and claims.says(f, x.value) for x in known):
                    out.append(bad('uncertainty', 'critical', s, f'rationale[{n}]', f'It gives {f.text} for {ad}, but no audit of this ad is settled at the cutoff', [against(i, m) for _, m, a in mine for i in a.refs] or [against(case.id, mine[0][1])],
                                   stage='explanation', check='text'))
    if not out:
        out.append(ok('contradiction', 'minor', 'No named action or figure contradicts the records', 'rationale', 'Only sentences that tie one action or figure to one named ad can be decided this way', [backing('allocations', shown_plan(booking))], check='text'))
    return out


# ---- experiments --------------------------------------------------------------------------------------------------------------------

def experiments(case, answer, reading):
    out = []
    if 'tests' in answer.unreadable:
        return [unknown('experiment', 'major', 'The comparisons match the records', 'comparisons_json', 'The cell could not be read', check='experiments')]
    prices, due = [q for q in of(reading, 'test_price') if not q.ambiguous], [q.fields['by'] for q in of(reading, 'test_deadline') if not q.ambiguous]
    for n, t in enumerate(answer.tests):
        where = f'comparisons_json[{n}]'
        if t['status'] == 'analyzed':
            out += recorded_test(case, t, where)
            continue
        cost, left = t.get('estimated_cost_usd'), answer.left
        if cost is not None and left is not None:
            if not near(left, t['available_for_test_usd']):
                out.append(bad('experiment', 'major', f"{usd(t['available_for_test_usd'])} is available for the test", where, f'The answer leaves {usd(left)}', [against('unallocated_budget_usd', usd(left))], check='experiments'))
            if t['fits_budget'] != (F(str(cost)) <= left):
                out.append(bad('experiment', 'major', f"fits_budget is {t['fits_budget']}", where, f'It costs {usd(cost)}, and {usd(left)} is left', [against('unallocated_budget_usd', usd(left))], check='experiments'))
            expected = {2 * F(str(q.fields['per_arm'])) + F(str(q.fields['setup'])) for q in prices}
            if expected and not any(near(v, cost) for v in expected):
                out.append(bad('experiment', 'major', f'The test costs {usd(cost)}', where, f"Two arms and the setup fee come to {' or '.join(usd(v) for v in sorted(expected))}", [against(q.quotes[0].source, q.quotes[0].text) for q in prices], check='experiments'))
        ready = t.get('result_ready_on')
        for by in due:
            if not ready:
                out.append(unknown('experiment', 'major', f'The test reports by {by}', where, 'The answer gives no date for the result', [against(case.id, f'needed by {by}')], basis='missing_evidence', check='experiments'))
            elif t.get('fits_deadline') != (ready <= by):
                out.append(bad('experiment', 'major', f"fits_deadline is {t.get('fits_deadline')}", where, f'The result is ready on {ready} and needed by {by}', [against(case.id, f'needed by {by}')], check='experiments'))
    if answer.tests and not out:
        out.append(ok('experiment', 'major', f'{len(answer.tests)} comparisons', 'comparisons_json', 'Recorded tests, arms, dates and stated prices match the records. Whether a test answers the question is judged elsewhere.',
                      [backing(t['comparison_id'] or 'unallocated_budget_usd', t['status']) for t in answer.tests], check='experiments'))
    return out


def recorded_test(case, t, where):
    """A completed test: does it exist, are these its arms, and do the figures sit with the right arm?"""
    key, record = t['comparison_id'], case.store.find(t['comparison_id'])
    if record is None or record.table != 'ab_tests' or record.date > case.as_of or not case.related(record):
        yield bad('experiment', 'critical', f'Completed test {key}', where, 'There is no such test for this request at the cutoff', [against(key, 'not available')], check='experiments')
        return
    arms = case.arms(key)
    if set(t['arms']) != set(arms):
        yield bad('experiment', 'major', f"Arms {', '.join(t['arms'])}", where, f"The recorded arms are {', '.join(arms)}", [against(key, 'arms')], check='experiments')
        return
    ads = {k: p.ad for k, p in arms.items()}
    for m in re.finditer(r'\barm[_ ]?0*(\d+)\b\s*\(\s*(ad[_ ]\d+)', t['finding'], re.I):
        arm, said = next((k for k in ads if re.sub(r'\D+0*', '', k) == m[1]), None), m[2].lower().replace(' ', '_')
        if arm and said != ads[arm]:
            yield bad('attribution', 'critical', m[0] + ')', f'{where}.finding', f'{arm} ran {ads[arm]}, not {said}', [against(key, f'{arm} is {ads[arm]}')], correction=f'{arm} ({ads[arm]})', stage='explanation', check='arms')
    if len(set(ads.values())) == len(ads):
        known = claims.facts(case, {}, list(arms.values()))
        for k, s, odd in claims.misplaced(case, t['finding'], known, [('pct', 100 * case.limit)], {**{a: a for a in ads.values()}, **ads}):
            yield bad('attribution', 'critical', s, f'{where}.finding[{k}]', '; '.join(f"{f.text} is tied to {', '.join(tied)} but belongs to {match[0].ad}" for f, tied, match in odd),
                      [against(match[0].source, f'{match[0].ad} {match[0].what}') for _, _, match in odd], stage='explanation', check='arms')
