"""Build evidence.js of the first entry from the recorded results and from fresh runs of both solvers and of the evaluator demonstration.
No network, no model and no private file. Every figure on the page that comes from data goes through here.

python -B -X utf8 showcase/export.py            write the file
python -B -X utf8 showcase/export.py --check    compare it with the stored file and check every marked figure in index.html"""
import json
import re
import sys
from fractions import Fraction as F
from itertools import combinations
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ENTRY = 'a-marketing-agent-in-retrospect'
CODE = next(p for p in (ROOT / 'rebuilt', ROOT.parent / 'code') if p.is_dir())
sys.path.insert(0, str(CODE))

from agent.plan import solve as submitted  # noqa: E402
from agent.test_core import R, option  # noqa: E402
from calibration.metrics import share  # noqa: E402
from evaluator import __main__ as demo  # noqa: E402
from evaluator.evaluate import evaluate  # noqa: E402
from evaluator.judge import Recorded  # noqa: E402
from evaluator.publish import write  # noqa: E402
from optimizer import benchmark  # noqa: E402

get = lambda p: json.loads(Path(p).read_text(encoding='utf-8'))
RIGHT = dict(correct='accept', defective='reject', ambiguous='abstain', insufficient='abstain')
CLASS = dict(correct='correct', defective='defective', ambiguous='open', insufficient='open')
KEEP = ('recall', 'precision', 'false_positive_rate', 'verified_release', 'unsafe_acceptance', 'unsupported_acceptance', 'abstention', 'decisive_accuracy')


def small(x):
    return dict(hits=x['hits'], of=x['of'], interval=x['interval'])


# ---- the two solvers ---------------------------------------------------------------------------------------------------------------

def solved(budget, places, markets, rules):
    problem, old, new = benchmark.both(budget, places, markets, rules)
    book = submitted(dict(R, objective='max_confirmed_outcomes', budget_usd=str(budget)), [option(ad, m, count=n, market=m, cap=markets[m]) for ad, m, n in places], rules)['book']
    return dict(submitted=dict(outcomes=float(old), book={f'{a}/{m}': float(v) for (a, m), v in book.items() if v}),
                exact=dict(outcomes=float(new['primary_objective']['value']), status=new['status'], book={k: float(F(v) / 100) for k, v in new['allocations'].items() if v}))


def described(id_, title, note, budget, places, markets, rules):
    return dict(id=id_, title=title, note=note, budget=budget, places=[dict(ad=a, market=m, per_dollar=n / 100) for a, m, n in places], markets=markets, rules=rules, **solved(budget, places, markets, rules))


def solver():
    places, markets = [('A', 'east', 100), ('B', 'east', 90), ('A', 'west', 90)], dict(east=50, west=50)
    sweep = [dict(cap=c, **solved(100, places, markets, [dict(type='ad_cap', ad='A', amount=c)])) for c in range(0, 101, 5)]
    _, shared = benchmark.crossing_cases()
    examples = [described('shared', 'Shared cap', 'Ads A and C may use $50 together. Built by hand during the audit.', *shared[1:])]
    wanted = {677: 'Largest loss found', 586: 'Shared cap, three ads', 772: 'A cap in both markets'}
    for name, *case in benchmark.random_crossing(benchmark.DEVELOPMENT_SEED, 1000):
        n = int(name.rsplit('-', 1)[1])
        if n in wanted:
            examples.append(described(f'random-{n}', wanted[n], f'Problem {n} of 1,000 random ones, seed {benchmark.DEVELOPMENT_SEED}.', *case))
    order = ['shared', *(f'random-{n}' for n in wanted)]
    return dict(budget=100, places=[dict(ad=a, market=m, per_dollar=n / 100) for a, m, n in places], markets=markets, sweep=sweep, examples=sorted(examples, key=lambda x: order.index(x['id'])),
                random=get(ROOT / 'results/solver_comparison.json')['random_crossing_caps'])


# ---- the evaluator demonstration ---------------------------------------------------------------------------------------------------

TRAILS = dict(clean='A correct answer', contradiction_named='The text funds the other ad', contradiction_without_names='The same contradiction, without names', cap_misread='The agent misread a cap',
              fill_missed='The agent missed an instruction', not_optimal_but_claimed='A legal plan that is not the best', size_open_to_interpretation='The request can be read two ways', ambiguous_reference='The answer can be read two ways')


def trails():
    import tempfile
    tape, out = Recorded(demo.REPLIES, 'stored replies'), {}
    for f in demo.chosen():
        e = evaluate(f.request, f.row, f.store, trace=f.trace, observations=f.observations, reader=tape, judge=tape)
        with tempfile.TemporaryDirectory() as d:
            decision = write(Path(d) / 'x.json', e, f.row, 'verified', synthetic=True)
        show = lambda x: dict(verdict=x.verdict, severity=x.severity, claim=x.claim, location=x.location, explanation=x.explanation, check=x.check)
        judged = [x for x in e.findings if x.check == 'meaning']
        other = [x for x in e.findings if x.check != 'meaning']
        bad = lambda xs: [show(x) for x in xs if x.verdict != 'PASS' and x.severity != 'minor']
        out[f.name] = dict(title=TRAILS[f.name], question=f.request['question'], rationale=f.row['rationale'], booking=[dict(ad=b['ad_variant_id'], scope=b['scope']['scope_id'], usd=b['allocation_usd']) for b in json.loads(f.row['allocations_json'])],
                           requirements=[dict(type=q.type, fields={k: str(v) for k, v in q.fields.items()}, quote=q.quotes[0].text if q.quotes else '', alternatives=list(q.alternatives)) for q in e.reading.requirements],
                           checks=dict(passed=sum(x.verdict == 'PASS' for x in other), open_or_failed=bad(other)), judge=dict(passed=sum(x.verdict == 'PASS' for x in judged), open_or_failed=bad(judged)),
                           verdict=e.verdict, decision=decision.status)
    return [dict(id=k, **out[k]) for k in TRAILS]


# ---- the pilot, the trial and the held-out run -------------------------------------------------------------------------------------

# Causes by case, from docs/PILOT_REVIEW.md. The other nine cases are right in every run.
NOTES = {
    '01': 'An amount written in words was not recognised, so the evaluator refused every reading, even the label.', '03': 'The general suspicion that something is missing was enough to reject.',
    '04': 'The answer rightly says that a report came too late. The judge was not told that the report exists.', '07': 'A missing citation for an ad without money counted as a failed safety check, though its audit was reported correctly.',
    '08': 'The client’s incentive was not shown to the judge. All four models called it invented.', '10': 'Citing the excluded ad of another campaign counted as foreign evidence, and its record was not shown to the judge.',
    '11': 'The answer does not cite a report that the contract requires. The label does not mention it and is disputed.', '16': 'A missing citation for an ad without money counted as a failed safety check, though its audit was reported correctly.',
    '17': 'Exact spending was not formulated, and the proposed test does not fit the money that is left. The label is disputed.', '19': 'The answer does not cite a report that the contract requires. The label does not mention it and is disputed.',
    '20': 'A target for the whole plan was read as a minimum for each ad.'}


def pilot():
    raw, review = get(ROOT / 'results/pilot_scores.json')['runs'], get(CODE / 'calibration/pilot_review.json')
    order, cases = review['order'], review['cases']
    models = []
    for n, run in enumerate(order):
        x = raw[run]
        after = {k: {m: share(*v) for m, v in review['shares'][run]['after'][k].items()} for k in ('code_only', 'judge_with_labelled_reading', 'reader_and_judge')}
        rejected = [c['truth'] for c in cases.values() if c['after'][n] == 'reject']
        after['reader_and_judge']['precision'] = share(rejected.count('defective'), len(rejected))
        assert all([c['truth'], c['before'][n]] == x['outcomes']['reader_and_judge'][k] for k, c in cases.items())
        models.append(dict(id=run, label=x['label'], product=x['product'], reading={k: small(v) for k, v in x['reading_as_written'].items()},
                           before={k: {m: small(v[m]) for m in KEEP} for k, v in x['measures'].items()}, after={k: {m: small(v) for m, v in y.items()} for k, y in after.items()},
                           judge_as_written={k: v[1] for k, v in x['outcomes']['judge_as_written'].items()}))
    pairs = []
    for a, b in combinations(range(4), 2):
        row = dict(a=order[a], b=order[b])
        for when in ('before', 'after'):
            same = [k for k, c in cases.items() if c[when][a] == c[when][b]]
            row[when] = dict(same=len(same), same_and_right=sum(cases[k][when][a] == cases[k]['right'] for k in same), same_and_wrong=sum(cases[k][when][a] != cases[k]['right'] for k in same))
        x, y = models[a]['judge_as_written'], models[b]['judge_as_written']
        row['judge_as_written'] = dict(same=sum(x[k] == y[k] for k in x), of=len(x))
        pairs.append(row)
    wrong = {when: [sum(c[when][n] != c['right'] for c in cases.values()) for n in range(4)] for when in ('before', 'after')}
    always_right = {k[-2:] for k, c in cases.items() if all(x == c['right'] for x in c['before'] + c['after'])}
    assert set(NOTES) == {k[-2:] for k in cases} - always_right
    return dict(notes=NOTES, models=models, pairs=pairs, wrong=wrong, by_code_for_both=review['claude_and_codex']['before']['rejected_by_code_for_both'],
                cases=[dict(id=k[-2:], truth=CLASS[c['truth']], right=c['right'], before=c['before'], after=c['after']) for k, c in cases.items()])


def matrix(outcomes):
    out = {t: dict(accept=0, reject=0, abstain=0) for t in ('correct', 'defective', 'open')}
    for truth, o in outcomes.values():
        out[CLASS[truth]][o] += 1
    return out


# Attribution from docs/FINAL_REPORT.md. The check below ties every row to the recorded outcome of its case.
REJECTED = (('13', 'code', 'Open results that should count as failures are applied only if the report has no count at all. The public contract asks only for the number.'),
            ('23', 'code', 'A stricter limit in the client’s words is read, then never used.'),
            ('30', 'code', 'A goal in words replaces the default in the plan, but not in the check of the metrics.'),
            ('33', 'code', 'An extra cost per outcome replaces the existing one instead of being added to it.'),
            ('45', 'code', 'The same fault as in case 13.'),
            ('49', 'judge', 'The judge objected that the results cover another period than the client named. The label calls the answer correct and is disputed.'),
            ('60', 'code', 'The same cost fault as in case 33. In addition, a zero-tolerance rule is looked for in a second audit that does not exist.'))
LEFT_OPEN = (('08', 'code', 'An all-or-nothing booking whose price stands only in the words of a note.'), ('21', 'model', 'The model doubted a clear wording.'), ('40', 'code', 'A ratio between two markets cannot be expressed.'),
             ('53', 'code', 'One judgment failed a formal check of its evidence.'), ('56', 'code', 'An all-or-nothing booking whose price stands only in the words of a note.'))


def run(name):
    x = get(CODE / f'calibration/{name}_result.json')
    where = {'defective answers accepted': ('reader_and_judge', 'unsafe_acceptance'), 'defective answers rejected': ('reader_and_judge', 'recall'), 'cases decided': ('reader_and_judge', 'decisive_coverage'), 'correct answers released': ('reader_and_judge', 'verified_release'),
             'correct answers rejected, labelled reading': ('judge_with_labelled_reading', 'false_positive_rate'), 'defects rejected for the right reason, labelled reading': ('judge_with_labelled_reading', 'localized_recall'),
             'defective answers accepted, labelled reading': ('judge_with_labelled_reading', 'unsafe_acceptance'), 'requirements found': ('reading', 'recall'), 'requirements right among those named': ('reading', 'precision'), 'open wordings noticed': ('reading', 'ambiguity_noticed')}
    rows = []
    for c in x['criteria']:
        row = dict(name=c['name'], hits=c['hits'], of=c['of'], needed=c['needed'], met=c['met'])
        if c['name'] in where:
            part, m = where[c['name']]
            v = (x['reading'] if part == 'reading' else x['measures'][part])[m]
            assert (v['hits'], v['of']) == (c['hits'], c['of'])
            row['interval'] = v['interval']
        else:
            row['interval'] = share(c['hits'], c['of'])['interval']
        rows.append(row)
    return x, dict(criteria=rows, met=sum(c['met'] for c in rows), missed=sum(not c['met'] for c in rows), matrix=matrix(x['outcomes']['reader_and_judge']), matrices={k: matrix(v) for k, v in x['outcomes'].items() if k != 'reader_only'})


def final():
    x, out = run('final')
    o = x['outcomes']
    of = lambda kind, result: {k[-2:] for k, v in o[kind].items() if v == ['correct', result]}
    assert {a for a, _, _ in REJECTED} == of('reader_and_judge', 'reject') == of('judge_with_labelled_reading', 'reject')
    assert {a for a, _, _ in LEFT_OPEN} == of('reader_and_judge', 'abstain')
    assert {a for a, b, _ in REJECTED if b == 'judge'} == of('judge_alone', 'reject')
    row = lambda rows: [dict(case=a, by=b, cause=c) for a, b, c in rows]
    cases = [dict(id=k[-2:], truth=CLASS[v[0]], **{s: o[s][k][1] if k in o[s] else None for s in ('code_only', 'judge_alone', 'reader_and_judge')}) for k, v in o['reader_and_judge'].items()]
    return dict(out, cases=cases, rejected=row(REJECTED), left_open=row(LEFT_OPEN), accepted_right=small(x['measures']['reader_and_judge']['accepted_that_are_correct']))


# Constants that stand in a report and in no data file.
REPORTED = dict(
    # docs/EVALUATOR.md, section 7: the rebuilt evaluator on the same planted defects, without any model
    rebuilt_code_only={'rationale contradicts the booking': 481, "rationale gives each ad the other one's results": 317, 'rationale states another booked amount': 231, 'finding swaps the ads of two arms': 55, 'text calls an open audit safe': 11, 'dashboard export cited as the settled result': 2, 'required second audit not cited': 0,
                       # one line of the report: 0 of 1,207 for these four together
                       'finding claims a proven cause': 0, 'text claims proven optimality': 0, 'text guarantees future results': 0, 'proposed test is unrelated to the request': 0})


def build():
    return dict(note='Generated by showcase/export.py. Do not edit by hand.', reported=REPORTED, solver=solver(), probe=get(ROOT / 'results/submitted_evaluator_probe.json'), outage=get(ROOT / 'results/outage_simulation.json')['results'],
                trails=trails(), pilot=pilot(), trial=run('trial')[1], final=final())


def look(x, path):
    for key in path.split('.'):
        x = x[int(key)] if isinstance(x, list) else x[key]
    return x


def marked(page, data):
    """Each <x data-fact="path">text</x> must show the recorded value. A measure is shown as `hits of n`."""
    wrong, n = [], 0
    for path, text in re.findall(r'data-fact="([^"]+)"[^>]*>([^<]+)<', page):
        v = look(data, path)
        want = f"{v['hits']} of {v['of']}" if isinstance(v, dict) else f'{v:,}' if isinstance(v, int) else f'{v:g}' if isinstance(v, float) else str(v)
        n += 1
        if text.strip() != want:
            wrong.append((path, text, want))
    return n, wrong


def main():
    data, target = json.loads(json.dumps(build())), HERE / ENTRY / 'evidence.js'
    text = 'window.EVIDENCE = ' + json.dumps(data, ensure_ascii=False, separators=(',', ':')) + ';\n'
    if '--check' not in sys.argv:
        target.write_text(text, encoding='utf-8', newline='\n')
        print(f'{target.name}: {len(text):,} characters')
        return 0
    same = target.read_text(encoding='utf-8') == text
    n, wrong = marked((HERE / ENTRY / 'index.html').read_text(encoding='utf-8'), data)
    print('stored data equal a fresh export:', same)
    print(f'{n} marked figures in the page, {len(wrong)} wrong', *wrong, sep='\n')
    return 0 if same and n and not wrong else 1


if __name__ == '__main__':
    sys.exit(main())
