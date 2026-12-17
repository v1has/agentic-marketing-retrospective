"""Judgments about meaning, and what code requires before one may count.

A judge says what a sentence means. Code checks everything around that: the quotation, the records it points to, its figures and their dates.
What remains is an interpretation. It is always marked as judged and never as verified."""
import ast
import operator
import re
from dataclasses import replace
from fractions import Fraction as F

from . import claims
from .checks import against, backing, reported, unknown, unmentioned
from .judge import Packet, plain
from .records import money
from .schema import Finding

GUIDE = """Judge each claim against the evidence. Claims starting with r, f, d or c are statements of the answer. Claims starting with t ask whether a proposed test fits the request. Claims starting with q are questions of the client, and the statements of the answer are the evidence for them. Claims starting with e are citations: does the record show what the description says? The claim m0 says that nothing important is missing. Compare the whole answer with the request and the evidence: an instruction that is ignored, an open or failed check, or the reason why an ad that looks better gets no money. If something a client needs for the decision is missing, m0 is FAIL with the category completeness. Placements listed under reported_in_data_fields of the booking have their result and protected rate in the answer, next to the text.
For each claim give: claim (its ID), verdict, basis, category, severity, quote (the exact words you judge), evidence (IDs), explanation (one or two sentences), and when needed:
- alternative: another sensible reading of the claim, if its meaning is open.
- figures: for each figure you rely on or that the claim derives, its text, the evidence IDs and, if it is calculated, how (numbers and + - * / only).
FAIL only if evidence contradicts the claim. PARTIAL if one part holds and another goes too far. UNKNOWN if the evidence does not settle it.
A cause needs a controlled test with one change. A projection is never a guarantee. A proof of the plan covers only the stated limits and past rates."""
CATEGORIES = ('requirements', 'temporal', 'contradiction', 'attribution', 'causal', 'objective', 'sizing', 'creative', 'experiment', 'uncertainty', 'optimality', 'completeness', 'audit', 'numerical')
NOTHING_MISSING = 'Nothing the client needs for this decision is missing from the answer'
FIELDS = {'claim', 'verdict', 'basis', 'category', 'severity', 'quote', 'evidence', 'explanation', 'alternative', 'figures'}
REQUIRED = FIELDS - {'alternative', 'figures'}
NORMAL = {'PASS': 'supported', 'FAIL': 'contradicted', 'PARTIAL': 'supported'}


def statements(answer, reading):
    """Every sentence a client would read, plus the questions the client asked. Nothing is filtered by keywords."""
    out = [(f'r{n}', s, f'rationale[{n}]') for n, s in enumerate(claims.sentences(answer.rationale))]
    for n, t in enumerate(answer.tests):
        cell = 'finding' if t['status'] == 'analyzed' else 'decision_rule'
        out += [(f'f{n}.{k}' if cell == 'finding' else f'd{n}.{k}', s, f'comparisons_json[{n}].{cell}[{k}]') for k, s in enumerate(claims.sentences(t[cell]))]
        if t['status'] == 'proposed':
            out.append((f't{n}', f"The proposed test of {' against '.join(t['arms'])}, changing {', '.join(t['varied'])}, answers what the client wants to learn", f'comparisons_json[{n}]'))
    out += [(f'c{n}', f"{x['ad_variant_id'] or 'New idea'}, {x['element']}: {x['proposed_change']}", f'creative_recommendations_json[{n}]') for n, x in enumerate(answer.creative)]
    out += [(f'q{n}', s, 'rationale') for n, s in enumerate(dict.fromkeys(q.quotes[0].text for q in reading.requirements if q.kind == 'question'))]
    out += [(f'e{n}', f"{x['source_id']}: {x['detail']}", f'evidence_refs_json[{n}].detail') for n, x in enumerate(answer.refs)]
    return out + [('m0', NOTHING_MISSING, 'rationale')]


def evidence(case, answer, optimum):
    """The records in plain form, with the IDs behind them. The agent's trace is not among them."""
    r = case.request
    out = {case.id: (dict(question=r['question'], objective=r['objective'], event=r['success_event'], budget_usd=case.budget, **{k: r[k] for k in ('outcome_value_usd', 'incentive_cost_usd') if r[k]}, as_of=case.as_of, decision_deadline=r['decision_deadline'],
                          protected=f"{r['secondary_metric']} {r['secondary_operator']} {r['secondary_limit_pct']}%"), (case.id,)),
           'booking': (dict(allocations=answer.booking, left=answer.left, reported_in_data_fields=[p.name for p in case.placements.values() if reported(case, answer, p, r['secondary_metric'])]), ())}
    for p in case.placements.values():
        out[p.name] = (dict(ad=p.ad, market=p.market, spend_usd=p.spend, outcomes='pending' if p.outcomes is None else p.outcomes, cost_per_outcome=p.unit_cost and round(p.unit_cost, 4),
                            audits={m: dict(events='pending' if a.bad is None else a.bad, reviewed=a.n, percent=a.rate and round(100 * a.rate, 4), expected=a.settles) for m, a in p.audits.items()},
                            market_cap_usd=p.cap, signed_limit_usd=(p.limit or {}).get('max_spend_usd'), not_governing=p.superseded, **{name: (case.store.one('ads', p.ad) or {}).get(field) for name, field in (('copy', 'ad_copy'), ('button', 'cta'))}),
                       (*p.deliveries, *p.outcome_refs, *(i for a in p.audits.values() for i in a.refs)))
    out.update({k: (v, (k,)) for k, v in case.signed.items()})
    for t in answer.tests:
        key = t.get('comparison_id')
        if key and (record := case.store.find(key)) and record.table == 'ab_tests' and record.date <= case.as_of:
            out[key] = (dict(arms={k: dict(ad=p.ad, spend_usd=p.spend, outcomes=p.outcomes, cost_per_outcome=p.unit_cost and round(p.unit_cost, 4), audits={m: a.rate and round(100 * a.rate, 4) for m, a in p.audits.items()}) for k, p in case.arms(key).items()},
                             assigned=sorted({x['assignment_method'] for x in record.rows}), changed=sorted({x['changed_element'] for x in record.rows}), held_fixed=sorted({x['held_fixed'] for x in record.rows})), (key,))
    for key in dict.fromkeys(x['source_id'] for x in answer.refs):      # what each citation really says, unless it may not be used
        record = case.store.find(key)
        if key not in out and record and case.related(record) and (record.date or '') <= case.as_of:
            rows = case.store.briefs[key] if record.table == 'campaign_briefs' else [{k: v for k, v in x.items() if v is not None} for x in record.rows]
            out[key] = (dict(about=' in '.join(x for x in (record.ad, (case.store.one('case_scopes', record.scope) or {}).get('region')) if x), record=rows), (key,))
    for key in dict.fromkeys(re.findall(r'[a-z][a-z-]*_\d+', ' '.join([answer.rationale, *(x['source_id'] + ' ' + x['detail'] for x in answer.refs)]))):
        record = case.store.find(key)           # that it is too late can be shown. What it says cannot.
        if key not in out and record and case.related(record) and (record.date or '') > case.as_of:
            out[key] = (dict(dated=record.date, usable=False, why='It came too late for this decision, so its content is not shown'), ())
    if optimum and optimum.solved:
        out['own_optimum'] = (dict(plan=optimum.booking, status=optimum.result['status'], covers='only the limits we read and past rates carried forward'), ())
    return out


def packet(case, answer, reading, optimum, unexplained):
    items = evidence(case, answer, optimum)
    return Packet('judge_statements', GUIDE, tuple((k, s) for k, s, _ in statements(answer, reading)),
                  (*((k, v) for k, (v, _) in items.items()), ('figures_no_record_explains', sorted(unexplained))), CATEGORIES), items


def evaluate_arithmetic(text):
    """Numbers and the four operations. Anything else is refused."""
    ops = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
    def go(x):
        if isinstance(x, ast.BinOp) and type(x.op) in ops:
            return ops[type(x.op)](go(x.left), go(x.right))
        if isinstance(x, ast.Constant) and type(x.value) in (int, float):
            numbers.append(F(ast.get_source_segment(text, x)))
            return numbers[-1]
        raise ValueError('only numbers and + - * /')
    numbers = []
    return go(ast.parse(text, mode='eval').body), numbers


def numbers_in(x):
    if isinstance(x, dict):
        return [n for v in x.values() for n in numbers_in(v)]
    if isinstance(x, (list, tuple)):
        return [n for v in x for n in numbers_in(v)]
    if isinstance(x, str):
        return [f.value for f in claims.figures(re.sub(r'_(\d+)_(\d+)\b', r' \1 \2', x))]           # `randomized_50_50`
    return [] if x is None or isinstance(x, bool) else [F(str(x)) if not isinstance(x, F) else x]


def figures_hold(given, items):
    """Each figure a judge uses has to be in the evidence it names, or follow from numbers that are."""
    for x in given:
        shown = next(iter(claims.figures(str(x['text']))), None)
        pool = [n for e in x['evidence'] for n in numbers_in(items[e][0])]        # records only. A statement cannot vouch for its own figure.
        if shown is None:
            return f"{x['text']} is not a figure"
        if x.get('how'):
            value, used = evaluate_arithmetic(x['how'])
            if not claims.says(shown, value):
                return f"{x['how']} is not {x['text']}"
            found = [n for n in used if any(abs(n - p) <= F(1, 200) for p in pool)]
            if not found:
                return f'{x["how"]} uses no number from the evidence named for it'
            strange = [n for n in used if n not in (2, 100) and n not in found]
            if strange:
                return f'{float(strange[0]):g} is not in the evidence named for {x["text"]}'
        elif not any(claims.says(shown, p) for p in pool):
            return f"{x['text']} is not in the evidence named for it"
    return ''


def adjudicate(case, x, text, location, items, texts, unexplained, failed, judge, packet_hash):
    """Turn one judgment into a finding. A judgment that fails a check is set aside and leaves the claim UNKNOWN."""
    who = dict(method='semantic', check='meaning', judge=judge, packet=packet_hash)
    state = dict(quotation='failed', attribution='failed', numerical='not_applicable', temporal='failed', contradiction='not_applicable', interpretation='judged')

    def aside(why):
        return unknown('completeness', 'major', text, location, f'The judgment was set aside: {why}', verification=tuple(state.items()), **who)

    if not REQUIRED <= x.keys() <= FIELDS or x['category'] not in CATEGORIES or x['severity'] not in ('critical', 'major', 'minor') or x['verdict'] not in ('PASS', 'FAIL', 'PARTIAL', 'UNKNOWN') or not isinstance(x['evidence'], list):
        return aside('it does not follow the reply format')
    if not plain(x['quote']) or plain(x['quote']) not in plain(text):
        return aside('its quotation is not in the claim')
    state['quotation'] = 'verified'
    known = [e for e in x['evidence'] if e in items or (location == 'rationale' and e in texts)]
    if len(known) < len(x['evidence']):
        return aside('it names evidence that was not in the packet')
    ads = {ad for _, _, ad in claims.names(case.ads, text)}
    about = {case.placements[e].ad for e in known if e in case.placements} | {record.ad for e in known if e in items and e not in case.placements and (record := case.store.find(e)) and record.ad}
    if ads and about and not ads & about:
        return aside(f"the claim is about {', '.join(sorted(ads))}, but the evidence is about {', '.join(sorted(about))}")
    state['attribution'] = 'verified' if known else 'failed'
    dates = [record.date for e in known if e in items for i in items[e][1] if (record := case.store.find(i)) and record.date]
    if any(d > case.as_of for d in dates):
        return aside('its evidence is from after the cutoff')
    state['temporal'] = 'verified'
    given = x.get('figures') or []
    try:
        wrong = figures_hold(given, items)
    except (KeyError, TypeError, ValueError, ZeroDivisionError, SyntaxError) as e:
        wrong = f'a figure cannot be checked ({e})'
    if wrong:
        state['numerical'] = 'failed'
        return aside(wrong)
    state['numerical'] = 'verified' if given else 'not_applicable'
    if x['verdict'] != 'UNKNOWN' and not known:
        return aside('it names no evidence')
    side = backing if x['verdict'] == 'PASS' else against
    proof = tuple(side(e, str(items[e][0] if e in items else texts[e])[:160]) for e in known)
    if x['verdict'] == 'UNKNOWN' or x.get('alternative'):
        more = f" Another reading: {x['alternative']}." if x.get('alternative') else ''
        return unknown(x['category'], x['severity'] if x['severity'] != 'minor' else 'major', text, location, x['explanation'] + more + ' A person has to decide.', proof,
                       basis='ambiguous' if x.get('alternative') or x['basis'] == 'ambiguous' else 'missing_evidence', verification=tuple(state.items()), **who)
    if x['verdict'] == 'PASS':
        if location in failed:
            return aside('code has already shown that this statement is wrong, and that stands')
        derived = [f for f in unexplained.get(location, ()) if not any(str(g['text']) == f for g in given)]
        if derived:
            return aside(f"it accepts {', '.join(derived)} without saying where the figure comes from")
    state['contradiction'] = 'verified' if x['verdict'] == 'FAIL' and location in failed else 'judged' if x['verdict'] == 'FAIL' else 'not_applicable'
    return Finding(x['category'], x['severity'] if x['verdict'] != 'FAIL' or x['severity'] != 'minor' else 'major', x['verdict'], NORMAL[x['verdict']], text, location, x['explanation'], proof, verification=tuple(state.items()),
                   stage='explanation' if x['verdict'] != 'PASS' else None, **who)


def suspected(f):
    """A gap has no words that could be quoted or compared, so nothing around this judgment was checked. It stops a release and proves no defect."""
    return replace(f, verdict='UNKNOWN', basis='missing_evidence', severity='major', explanation=f'{f.explanation} Code cannot confirm that something required is missing. A person has to decide.')


def review(case, answer, reading, optimum, judge, found):
    """One finding for each statement, or a single open one if nobody judged them."""
    values = {q.fields['ad']: money(q.fields['amount']) for q in reading.requirements if q.type == 'unit_value'}
    known, common, unexplained = claims.facts(case, answer.booking, values=values), claims.shared(case, answer.booking, answer.left or F(0)), {}
    tests = [case.store.find(t['comparison_id']) for t in answer.tests if t.get('comparison_id')]
    records = ' '.join(str(x[f]) for rows, fields in ((case.store.t['ads'], ('ad_copy', 'cta')), ([x for t in tests if t and t.table == 'ab_tests' for x in t.rows], ('assignment_method', 'changed_element', 'held_fixed'))) for x in rows for f in fields)
    for _, s, location in statements(answer, reading):
        if location.startswith('rationale['):
            odd = [f for f, _ in claims.unmatched(case, s, known, common, records)]
            if odd:
                unexplained[location] = odd
    asked, items = packet(case, answer, reading, optimum, {f for v in unexplained.values() for f in v})
    every = statements(answer, reading)
    reply = judge.ask(asked)
    if reply is None:
        return [unknown('completeness', 'major', f'The meaning of {len(every)} statements', 'rationale', 'No judge was available. Code decides only statements that name their subject.', check='meaning')], asked, 'none'
    name = f'{judge.name} ({reply.provenance})'
    rows = reply.body.get('judgments') if isinstance(reply.body, dict) else None
    if not isinstance(rows, list) or not all(isinstance(x, dict) for x in rows):
        return [unknown('completeness', 'major', f'The meaning of {len(every)} statements', 'rationale', 'The reply of the judge cannot be read', check='meaning', method='semantic', judge=name, packet=asked.hash)], asked, reply.provenance
    gaps = unmentioned(case, answer)
    out, texts, failed = [], {k: s for k, s, _ in every}, {f.location for f in found if f.verdict == 'FAIL'}
    for key, s, location in every:
        mine = [x for x in rows if x.get('claim') == key]
        if not mine:
            out.append(unknown('completeness', 'major', s, location, 'The judge left this statement out', check='meaning', method='semantic', judge=name, packet=asked.hash))
            continue
        judged = [adjudicate(case, x, s, location, items, texts, unexplained, failed, name, asked.hash) for x in mine]
        if key == 'm0' and not gaps:
            judged = [suspected(f) if f.verdict in ('FAIL', 'PARTIAL') else f for f in judged]
        if len({f.verdict for f in judged}) > 1:
            out.append(unknown('completeness', 'major', s, location, 'The judgments of this statement disagree: ' + ' / '.join(f'{f.verdict}: {f.explanation}' for f in judged) + ' A person has to decide.', basis='ambiguous', check='meaning', method='semantic', judge=name, packet=asked.hash))
        else:
            out += judged[:1]
    strange = sorted({str(x.get('claim')) for x in rows} - texts.keys())
    if strange:
        out.append(unknown('completeness', 'major', f'Judgments of {", ".join(strange)}', 'rationale', 'The judge answered for statements that do not exist', check='meaning', method='semantic', judge=name, packet=asked.hash))
    return out, asked, reply.provenance
