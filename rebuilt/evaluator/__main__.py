"""Command line of the evaluator. It never uses a network or a key.
  python -B -X utf8 -m evaluator demo                          invented cases with recorded replies, every publication outcome
  python -B -X utf8 -m evaluator check --dataset DIR --requests CSV --answers CSV --case ID [--trace JSON] [--replies JSON] [--mode draft|verified] [--out FILE]
A draft always works and prints its warnings. A blocked release writes nothing and ends with code 2."""
import argparse
import csv
import json
import sys
import tempfile
from pathlib import Path

from . import fixtures
from .evaluate import evaluate
from .judge import Offline, Recorded, Scripted, record
from .publish import BLOCKED, write
from .reading import packet
from .records import Case, Store

REPLIES = Path(__file__).parent / 'recorded' / 'demo.json'
SHOWN = ('clean', 'contradiction_named', 'contradiction_without_names', 'fill_missed', 'cap_misread', 'not_optimal_but_claimed', 'size_open_to_interpretation', 'ambiguous_reference')


def chosen():
    return [f for f in fixtures.build() if f.name in SHOWN]


def make_demo(path=REPLIES):
    """Write the replies of the demonstration again. They are scripted, and the file says so."""
    packets, answers = [], {}
    for f in chosen():
        e = evaluate(f.request, f.row, f.store, trace=f.trace, observations=f.observations, **f.judges())
        first = packet(Case(f.request, f.store))
        answers[first.hash], answers[e.packet.hash] = f.reading, f.judged(e.packet)
        packets += [first, e.packet]
    pick = lambda p: answers[p.hash]
    path.parent.mkdir(exist_ok=True)
    record(path, Scripted({'read_requirements': pick, 'judge_statements': pick}, 'written by hand for the demonstration'), list({p.hash: p for p in packets}.values()))


def show(title, decision, evaluation):
    print(f'{title}: {decision.status.upper()} ({evaluation.verdict})')
    for x in decision.reasons or decision.warnings:
        print('   -', x)


def demo():
    tape = Recorded(REPLIES, 'demo replies')
    print('Invented cases. The replies were written by hand, so this shows how the checks work and not how well a model judges.\n')
    with tempfile.TemporaryDirectory() as d:
        for f in chosen():
            e = evaluate(f.request, f.row, f.store, trace=f.trace, observations=f.observations, reader=tape, judge=tape)
            show(f'{f.name}, release', write(Path(d) / 'release.json', e, f.row, 'verified', synthetic=True), e)
        f = next(f for f in chosen() if f.name == 'clean')
        e = evaluate(f.request, f.row, f.store, trace=f.trace)
        print('\nThe correct answer again, with no reader and no judge available:')
        show('clean, draft', write(Path(d) / 'draft.json', e, f.row), e)
        show('clean, release', write(Path(d) / 'release.json', e, f.row, 'verified', synthetic=True), e)
    return 0


def rows(path):
    with open(path, encoding='utf-8', newline='') as f:
        return {x['case_id']: x for x in csv.DictReader(f)}


def check(a):
    requests, answers = rows(a.requests), rows(a.answers)
    if a.case not in requests or a.case not in answers:
        print(f'{a.case} is not in both files', file=sys.stderr)
        return 1
    tape = Recorded(a.replies) if a.replies else Offline()
    trace = json.loads(Path(a.trace).read_text(encoding='utf-8')).get(a.case) if a.trace else None
    e = evaluate(requests[a.case], answers[a.case], Store.open(a.dataset), reader=tape, judge=tape, trace=trace)
    with tempfile.TemporaryDirectory() as d:
        decision = write(a.out or Path(d) / 'x.json', e, answers[a.case], a.mode)
    show(a.case, decision, e)
    return 2 if decision.status == BLOCKED else 0


def main(argv=None):
    p = argparse.ArgumentParser(prog='evaluator', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='command', required=True)
    sub.add_parser('demo')
    c = sub.add_parser('check')
    for name in ('dataset', 'requests', 'answers', 'case'):
        c.add_argument(f'--{name}', required=True)
    for name in ('trace', 'replies', 'out'):
        c.add_argument(f'--{name}')
    c.add_argument('--mode', choices=('draft', 'verified'), default='draft')
    a = p.parse_args(argv)
    return demo() if a.command == 'demo' else check(a)


if __name__ == '__main__':
    sys.exit(main())
