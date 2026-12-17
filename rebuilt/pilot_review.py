"""Replay the stored replies of the pilot on the frozen evaluator and on the current one, and compare case by case.
No model is called, and nothing is written to the pilot folder.

Run from code/: python -B -X utf8 pilot_review.py PILOT_FOLDER DEVELOPMENT_CASES [--write]
--write stores case names, outcomes and layers in calibration/pilot_review.json, without any text of the cases.

The frozen evaluator is taken from the git tag, unpacked in a temporary folder, and runs this same file there. Its outcomes must equal the scores stored with the pilot."""
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import Counter
from pathlib import Path

from calibration import sessions as s
from calibration.cases import evaluator_hash, gold_reading
from calibration.metrics import outcome
from evaluator.evaluate import evaluate
from evaluator.judge import Offline
from evaluator.records import Case

HERE = Path(__file__).resolve().parent
TAG = 'evaluator-pilot-baseline'
RUNS = ('claude', 'codex', 'antigravity', 'flash')
RIGHT = dict(correct='accept', defective='reject', ambiguous='abstain', insufficient='abstain')
SHARES = ('recall', 'false_positive_rate', 'unsafe_acceptance', 'unsupported_acceptance', 'abstention', 'verified_release')


def layer(f, said):
    """Which part of the evaluator produced a finding that blocks a release."""
    failed = f.verdict in ('FAIL', 'PARTIAL')
    if f.method == 'semantic':
        raw = said.get(f.claim)
        return 'judging' if failed or raw not in ('PASS',) else 'grounding: a PASS was set aside'
    if failed:
        return 'deterministic check'
    return 'reading or formulation' if f.check in ('reading', 'requirements', 'constraints', 'objective', 'meaning') else 'open by rule'


def snapshot(pilot, source):
    """Outcomes and blocking layers of every run with the evaluator this process has loaded."""
    cases = s.cases_from(source)[0]
    by, key, out = {c.name: c for c in cases}, s.get(pilot / 'key.json'), {}
    for run in RUNS:
        kinds, reading, _, _ = s.measured(pilot, run, cases)
        replies = {t: {x['item']: x['reply'] for x in s.parsed(pilot, run, t)} for t in s.TASKS}
        rows = {}
        for item, name in key.items():
            c = by[name]
            asked = s.judging(c, Offline())[1]
            model = s.Imported(run, 'recorded', replies['read'][item], replies['judge'][item], asked)
            e = evaluate(c.request, c.row, c.store, observations=c.observations, reader=model, judge=model)
            judged = (replies['judge'][item] or {}).get('judgments') or []
            said = {dict(asked.claims).get(x.get('claim')): x.get('verdict') for x in judged if isinstance(x, dict)}
            blocking = [f for f in e.findings if f.material and f.verdict != 'PASS']
            assert outcome(e.findings) == kinds['reader_and_judge'][name].outcome
            rows[name] = dict(truth=c.truth, outcome=outcome(e.findings), fails=sorted({layer(f, said) for f in blocking if f.verdict in ('FAIL', 'PARTIAL')}), open=sorted({layer(f, said) for f in blocking if f.verdict == 'UNKNOWN'}),
                              reading_refused=name in reading['unusable_readings'])
        shares = {k: {m: (x['hits'], x['of']) for m in SHARES for x in [s.summary(list(kinds[k].values()))[m]]} for k in ('code_only', 'judge_with_labelled_reading', 'reader_and_judge')}
        out[run] = dict(cases=rows, shares=shares, outcomes={k: {n: x.outcome for n, x in v.items()} for k, v in kinds.items()}, labels_refused=reading['labels_the_evaluator_cannot_read'])
    return dict(evaluator=evaluator_hash(), runs=out)


def frozen(pilot, source):
    """The same snapshot by the evaluator of the pilot, in its own process and from its own source."""
    with tempfile.TemporaryDirectory() as d:
        data = subprocess.run(['git', 'archive', TAG, 'code'], cwd=HERE.parent, check=True, capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(data)) as t:
            t.extractall(d, filter='data')
        shutil.copy(__file__, Path(d) / 'code' / 'pilot_review.py')
        done = subprocess.run([sys.executable, '-B', '-X', 'utf8', 'pilot_review.py', str(pilot), str(source), '--snapshot'], cwd=Path(d) / 'code', check=True, capture_output=True)
        return json.loads(done.stdout.decode('utf-8'))


def untouched(pilot):
    """Every stored file of the pilot still has the hash recorded before this work began."""
    want = json.loads((HERE / 'calibration/pilot_baseline.json').read_text(encoding='utf-8'))['files']
    have = {p.relative_to(pilot).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in pilot.rglob('*') if p.is_file()}
    return have == want


def agreement(runs, a, b):
    return sum(runs[a]['cases'][n]['outcome'] == x['outcome'] for n, x in runs[b]['cases'].items())


def main(argv=None):
    argv = argv or sys.argv[1:]
    pilot, source = Path(argv[0]), Path(argv[1])
    if '--snapshot' in argv:
        sys.stdout.buffer.write(json.dumps(snapshot(pilot, source)).encode())
        return 0
    if not untouched(pilot):
        raise SystemExit('the pilot folder differs from calibration/pilot_baseline.json')
    before, after = frozen(pilot, source), json.loads(json.dumps(snapshot(pilot, source)))
    for run in RUNS:
        stored = s.get(pilot / 'runs' / run / 'score.json')['outcomes']['reader_and_judge']
        if {n: x[1] for n, x in stored.items()} != before['runs'][run]['outcomes']['reader_and_judge']:
            raise SystemExit(f'{run}: the frozen evaluator does not give the stored outcomes')
    table, b, a = {}, before['runs'], after['runs']
    for n, x in sorted(b['claude']['cases'].items()):
        table[n] = dict(truth=x['truth'], right=RIGHT[x['truth']], before=[b[r]['cases'][n]['outcome'] for r in RUNS], after=[a[r]['cases'][n]['outcome'] for r in RUNS])
        print(f"{n}  {x['truth']:<13}", ' '.join(f"{o + ('' if o == p else ' > ' + p):<17}" for o, p in zip(table[n]['before'], table[n]['after'])))
    print(' ' * 21, *(f'{r:<17}' for r in RUNS))
    for kind in ('reader_and_judge', 'judge_with_labelled_reading', 'code_only'):
        print(kind)
        for m in SHARES:
            show = lambda x: '{}/{}'.format(*x)
            print(f'  {m:<24}', *(f"{show(b[r]['shares'][kind][m]) + ' > ' + show(a[r]['shares'][kind][m]):<17}" for r in RUNS))
    layers = {}
    for when, x in (('before', b), ('after', a)):
        for r in RUNS:
            wrong = [c for c in x[r]['cases'].values() if c['outcome'] != RIGHT[c['truth']]]
            layers[f'{when} {r}'] = dict(wrong=len(wrong), failed_by=Counter(y for c in wrong for y in c['fails']), open_by=Counter(y for c in wrong for y in c['open']))
            print(when, r, json.dumps(layers[f'{when} {r}']))
    shared = {when: dict(claude_codex_same=agreement(x, 'claude', 'codex'), rejected_by_code_for_both=sum('deterministic check' in x['claude']['cases'][n]['fails'] and 'deterministic check' in x['codex']['cases'][n]['fails'] for n in table),
                         judge_as_written_same=sum(x['claude']['outcomes']['judge_as_written'][n] == o for n, o in x['codex']['outcomes']['judge_as_written'].items()), judge_as_written_cases=len(x['codex']['outcomes']['judge_as_written'])) for when, x in (('before', b), ('after', a))}
    print(json.dumps(shared, indent=1))
    if '--write' in argv:
        s.save(HERE / 'calibration/pilot_review.json', dict(note='Development cases. The evaluator was changed after reading them, so the second column is no estimate for new cases.', tag=TAG, before=before['evaluator'], after=after['evaluator'], order=RUNS, cases=table,
                                                          shares={r: dict(before=b[r]['shares'], after=a[r]['shares']) for r in RUNS}, layers_of_wrong_outcomes=layers, claude_and_codex=shared))
    return 0


if __name__ == '__main__':
    sys.exit(main())
