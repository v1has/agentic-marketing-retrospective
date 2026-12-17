"""Plan every request, then evaluate the plans and report token use.

python code/main.py --cap 12                    the full run: output.csv, traces, evaluation and usage report
python code/main.py --input sample_marketing_requests --only case_01 case_32 --run try --cap 0.2
python code/main.py --optimizer exact --cap 12  the same run with the exact optimizer instead of the historical solver. It publishes only with --output

Needs OPENROUTER_API_KEY. --cap is the most this run may spend, in USD. Everything is first written to runs/<run>/.
The published files are replaced only if no case is incomplete. Run the same command again to resume without paying twice.
"""
import argparse
import hashlib
import json
import os
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from fractions import Fraction as F
from pathlib import Path

from agent import dossier, gemini_reader, media, output, review, slots, writer
from agent.evidence import options, requests
from agent.gemini_reader import Outage
from agent.models import Client
from agent.plan import solve
from evaluation import main as evaluator, usage

ROOT = Path(__file__).resolve().parent


def plan_one(r, opts, read, client=None, exact=None):
    """Code decides the money. A creative condition is judged first, because it can rule an ad out.
    exact holds the settings of the exact optimizer. Without them the historical solver plans, and neither ever stands in for the other."""
    if read['stop']:
        return dict(status='stopped', reasons=read['reasons'] or ['the request states a rule that was not understood'], book={}, why={}, rules=read['rules'])
    verdicts, fault = writer.gate(client, r, opts, read['rules']) if client else ({}, None)
    if fault:
        return dict(status='stopped', reasons=['the creative condition could not be checked'], book={}, why={}, rules=read['rules'], fault=fault)
    plan = exact.plan(r, opts, read, verdicts) if exact else solve(r, opts, read['rules'], {a for a, v in verdicts.items() if any(x['verdict'] != 'meets' for x in v)})
    if verdicts:
        plan['creative_check'] = verdicts
    return plan


def one(r, reader, client, effort, opts=None, exact=None):
    """One request, start to finish. Returns the row and a trace of every step.
    A step without a usable answer marks the case incomplete and ends it there, so nothing is built on a gap."""
    opts = options(r) if opts is None else opts
    model, incomplete, more = reader == 'gemini', [], (exact,) if exact else ()
    if client:
        client.begin(r['case_id'])

    def gap(step, fault):
        if fault:
            incomplete.append(dict(step=step, kind='service' if isinstance(fault, Outage) else 'draft', detail=str(fault)))

    if model:
        read = gemini_reader.read(client, f"read.{r['case_id']}", r, opts)
    else:
        from agent import phrase_reader         # the baseline reader, the only user of research/booking_rules.py
        read = phrase_reader.read(r)
    gap('read', read.get('fault'))
    sizes = []
    if exact and model and not incomplete and not read['stop']:         # the competition reader has no words for the size of a plan
        sizes, fault = exact.read_size(client, r, opts)
        gap('size', fault)
        read = dict(read, rules=read['rules'] + sizes, **(dict(stop=True, reasons=['how much to buy could not be read']) if fault else {}))
    plan = plan_one(r, opts, read, None if incomplete else client, *more)
    gap('gate', plan.get('fault'))
    if model and not incomplete and plan['status'] == 'tied' and not plan.get('creative_check'):
        again = gemini_reader.read_tie(client, f"read.{r['case_id']}", r, opts, read)
        if again is not read:
            again = dict(again, rules=again['rules'] + sizes) if sizes else again
            read, plan = again, plan_one(r, opts, again, None if again.get('fault') else client, *more)
            gap('read', again.get('fault'))
            gap('gate', plan.get('fault'))
    if exact:
        plan.setdefault('decision', exact.unplanned(plan.get('reasons') or ()))
        gap('optimizer', plan.get('defect'))
    facts, slot_fault = dossier.build(r, opts, plan), None
    if plan.get('sizing'):
        facts['plan']['sizing'] = plan['sizing']
    guide = (writer.GUIDE + exact.guide,) if exact else ()
    if plan.get('creative_check'):
        facts['plan']['creative_check'] = plan['creative_check']
    if model and not incomplete and slots.stated(r, opts):
        found, slot_fault = slots.read(client, r, opts)
        gap('slots', slot_fault)
        if found:
            facts['plan']['test_slots'] = slots.work_out(found, F(r['budget_usd']) - sum(plan['book'].values()))
    if effort == 'auto':
        effort = writer.depth(r, facts)
    draft, faults = writer.write(client, r, facts, effort, *guide) if client and effort != 'none' and not incomplete else (None, [])
    if faults and not draft:
        gap('write', faults[-1][0] if isinstance(faults[-1][0], Outage) else '; '.join(faults[-1]))
    second_look = None
    if draft:
        blocked = {a for a, v in (plan.get('creative_check') or {}).items() if any(x['verdict'] != 'meets' for x in v)}
        again = (lambda r, opts, *_: exact.plan(r, opts, read, plan.get('creative_check') or {})) if exact else solve
        truths = review.established(r, opts, plan, facts, read['rules'], blocked, again)
        draft, second_look, fault = review.polish(writer.ask, client, r, draft, facts, truths, *(guide or (writer.GUIDE,)), writer.SCHEMA, writer.slim, lambda a: writer.faults(a, facts, dossier.citable(r, facts), r['question']))
        gap('review', fault)
    creative, tests = writer.cells(draft, facts) if draft else ((), ())
    row = output.row(r, opts, plan, creative, tests, draft and draft['rationale'], [*(dossier.grounded(draft['sources'], facts) if draft else ()), *dossier.needed_sources(r, opts, facts), *dossier.excluded_sources(r)])
    wrong = exact.confirm(row, plan['decision'], r['budget_usd']) if exact else []
    if wrong:           # money that differs from the verified plan never leaves, not even as a draft
        gap('final check', '; '.join(wrong))
        row = output.row(r, opts, dict(status='stopped', reasons=['the booking did not pass its final check'], book={}, why={}, rules=plan['rules']))
    trace = dict(case_id=r['case_id'], run=client.run if client else None, read=read, status=plan['status'], stopped_because=plan.get('reasons'), creative_check=plan.get('creative_check'),
                 test_slots=facts['plan'].get('test_slots'), slot_fault=slot_fault, effort=effort, draft_faults=faults, second_look=second_look, written_by='model' if draft else 'code',
                 incomplete=incomplete, calls=client.used() if client else [], citable=sorted(dossier.citable(r, facts)))
    if exact:
        trace['decision'] = exact.trace(plan['decision'], wrong)
    return row, trace


def run(name, reader, client=None, only=None, effort='auto', passes=3, pause=60, exact=None):
    """Plan every request. Cases that an outage left incomplete are tried again after a pause, unless the whole run had to halt."""
    reqs, done = {c: r for c, r in requests(name).items() if not only or c in only}, {}
    for n in range(passes):
        todo = [c for c in reqs if c not in done or any(x['kind'] == 'service' for x in done[c][1]['incomplete'])]
        if not todo or client and client.halted:
            break
        if n:
            print(f'{len(todo)} cases had no answer. Trying again in {pause} s.', flush=True)
            time.sleep(pause)
        with ThreadPoolExecutor(4 if client else 1) as pool:
            done.update(zip(todo, pool.map(lambda c: one(reqs[c], reader, client, effort, *([None, exact] if exact else [])), todo)))
    rows = [done[c][0] for c in reqs]
    return rows, {c: done[c][1] for c in reqs}, output.check(rows, reqs, {c: options(r) for c, r in reqs.items()})


def save(path, text):
    """Replace a file in one step, so that a crash never leaves half of it."""
    path = Path(path)
    part = path.with_name(path.name + '.part')
    part.write_bytes(text if isinstance(text, bytes) else text.encode('utf-8'))
    os.replace(part, path)


def main():
    now = lambda: datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
    p = argparse.ArgumentParser()
    p.add_argument('--input', default='marketing_requests')
    p.add_argument('--output', help='where a complete run is published. The full run publishes output.csv at the repository root')
    p.add_argument('--run', help='name of the run and of its folder in runs/. The same name resumes it')
    p.add_argument('--reuse', nargs='*', default=[], metavar='LEDGER', help='earlier ledgers whose answers to exactly the same prompts are copied instead of bought again')
    p.add_argument('--reader', default='gemini', choices=('gemini', 'phrases'))
    p.add_argument('--cap', type=float, default=.15)
    p.add_argument('--only', nargs='*')
    p.add_argument('--optimizer', default='historical', choices=('historical', 'exact'), help='which solver decides the money. historical is the competition solver. Neither ever replaces the other during a run')
    p.add_argument('--sizing', choices=('max_outcomes', 'least_spend', 'review'), help='exact only: which size to recommend when every size has the same best cost per outcome and the request names none. Default: max_outcomes')
    p.add_argument('--effort', default='auto', choices=('none', 'low', 'medium', 'high', 'auto'), help='how hard the writer thinks; none leaves the explanation to code')
    a = p.parse_args()
    exact = None
    if a.optimizer == 'exact':
        if a.reader != 'gemini':
            p.error('the exact optimizer needs the quote behind every rule, which only --reader gemini gives')
        from agent import allocate          # only here, so that the competition path needs no optimizer package
        exact = allocate.Settings(**{'sizing': a.sizing} if a.sizing else {})
    elif a.sizing:
        p.error('--sizing needs --optimizer exact. The historical solver has no such choice')
    everything = a.input == 'marketing_requests' and not a.only and a.reader == 'gemini' and a.effort == 'auto'
    full = everything and not exact         # only the competition path replaces the published files by itself
    a.run = a.run or ('exact_' if exact else '') + ('full' if everything else 'trial')
    home, started = ROOT / 'runs' / a.run, now()
    chosen, mark = dict(optimizer=a.optimizer, sizing=exact.sizing) if exact else None, home / 'settings.json'
    before = json.loads(mark.read_text(encoding='utf-8')) if mark.exists() else None        # only runs of the exact optimizer have one
    if before != chosen and (before or (home / 'ledger.jsonl').exists() or (home / 'run.json').exists()):
        p.error(f'runs/{a.run} belongs to a run with other settings. Choose another --run')
    home.mkdir(parents=True, exist_ok=True)
    if exact:
        save(mark, json.dumps(chosen))
    client = Client(home / 'ledger.jsonl', a.cap, a.run, a.reuse) if a.reader == 'gemini' else None
    if client and everything:
        client.adopt(media.used_for_catalog())        # the media catalog was described once, ahead of the run
    rows, traces, bad = run(a.input, a.reader, client, a.only, a.effort, **({'exact': exact} if exact else {}))
    output.write(home / 'output.csv', rows)
    save(home / 'output.trace.json', json.dumps(traces, indent=1, ensure_ascii=False, default=lambda v: float(v)))
    gaps = {c: x['incomplete'] for c, x in traces.items() if x['incomplete']}
    target = Path(a.output) if a.output else ROOT.parent / 'output.csv' if full else None
    publish = bool(target and not gaps and not bad)
    files = {n: (home / n).read_bytes() for n in ('output.csv', 'output.trace.json')}
    save(home / 'run.json', json.dumps(dict(run=a.run, input=a.input, optimizer=a.optimizer, **({'sizing': exact.sizing} if exact else {}), started=started, finished=now(), requests=len(rows), incomplete=gaps, contract_problems=bad, published=publish, halted=client and client.halted,
                                            cap_usd=a.cap, spent_usd=round(client.spent(), 6) if client else 0, sha256={n: hashlib.sha256(b).hexdigest() for n, b in files.items()}), indent=1))
    print(len(rows), 'rows', dict(Counter(x['status'] for x in traces.values())), 'written by', dict(Counter(x['written_by'] for x in traces.values())),
          'creative checks:', sum(bool(x['creative_check']) for x in traces.values()), 'contract problems:', bad[:10] or 'none', 'spent:', round(client.spent(), 4) if client else 0)
    if publish:
        save(target.with_suffix('.trace.json'), files['output.trace.json'])
        save(target, files['output.csv'])
        print('published', target)
        if full:
            text, total = evaluator.report(*evaluator.run(a.input, str(target)))
            save(ROOT / 'evaluation/evaluation.md', text)
            save(ROOT / 'evaluation/usage_report.md', usage.report(usage.load(home / 'ledger.jsonl'), len(rows)))
            print('evaluation:', dict(total))
    for c, why in list(gaps.items())[:20]:
        print('incomplete', c, '; '.join(f"{x['step']}: {x['detail'][:200]}" for x in why))
    if gaps or bad:
        print(f"Not published: {len(gaps)} incomplete, {len(bad)} contract problems{', halted: ' + client.halted if client and client.halted else ''}. Earlier published files are unchanged.")
    return int(bool(gaps or bad))


if __name__ == '__main__':
    sys.exit(main())
