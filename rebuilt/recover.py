"""Finish single cases of a run and keep every other saved row and trace as it is.

python code/recover.py --run full --cap 10.3 --reuse LEDGER ...            the cases that are incomplete
python code/recover.py --run full --cap 10.3 --cases case_12 --reuse ...   only these, for example after a code fix

main.py answers a request, checks it and publishes. This module only recovers the named or incomplete requests.
Each goes through: saved answers again (free after an outage or a code fix), forgetting truncated or failed cached
replies on the failing step, a fresh answer for the failing step, then a new draft with more thinking. Every draft
gets the full review, and a completed review's known defect is never forgotten. The new result replaces the saved one
only if it is complete. Nothing is published while any case is incomplete, failed, or halted.
"""
import argparse
import csv
import hashlib
import io
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import main
from agent import output
from agent.evidence import options, requests
from agent.models import read_ledger

EFFORTS = ('low', 'medium', 'high')


def saved(home):
    """The rows and traces of the run, exactly as last saved."""
    run_file = home / 'run.json'
    if not run_file.exists():
        raise SystemExit(f'{run_file} does not exist. Wait for the run to finish or resume with main.py.')
    meta = json.loads(run_file.read_text(encoding='utf-8'))
    if meta.get('optimizer', 'historical') != 'historical' or (home / 'settings.json').exists():
        raise SystemExit('This run used the exact optimizer. Recovery plans with the historical solver only, so it would change the solver. Run the same main.py command again instead.')
    for name, digest in meta['sha256'].items():
        if hashlib.sha256((home / name).read_bytes()).hexdigest() != digest:
            raise SystemExit(f'{home / name} was changed after the run. Restore it first.')
    with (home / 'output.csv').open(encoding='utf-8', newline='') as f:
        rows = {x['case_id']: x for x in csv.DictReader(f)}
    return meta, rows, json.loads((home / 'output.trace.json').read_text(encoding='utf-8'))


def prior_spend(home, meta):
    """Cumulative live spend already recorded for this run (max of run.json and live ledger)."""
    done = {x['tag']: x for x in read_ledger(home / 'ledger.jsonl')}
    ledger_usd = sum(x['cost'] for x in done.values() if not x.get('reused_from'))
    return max(float(meta.get('spent_usd', 0)), float(ledger_usd))


def forget(client, case, steps=(), *, only_truncated=False, calls=None, max_ok=None):
    """Ask matching cached calls again. Earlier ledger rows stay preserved; new calls become retries."""
    want = set(calls) if calls is not None else None
    dropped = set()
    with client.lock:                           # other cases are using the same ledger
        ok_counts = Counter(
            x.get('call', x['tag'].partition('#retry')[0])
            for x in client.done.values()
            if x.get('state') == 'ok'
        )
        for known in (client.good, client.old):
            for call, row in list(known.items()):
                match = (call in want) if want is not None else (call.split('.')[:2] in [[s, case] for s in steps])
                if not match:
                    continue
                if only_truncated and row.get('finish') != 'length':
                    continue
                if max_ok is not None and ok_counts[call] >= max_ok:
                    continue
                del known[call]
                dropped.add(call)
    return len(dropped)


def finish(client, r):
    """Try one case until it is complete. Returns the row, the trace, and what was tried."""
    tried, effort, retried = [], 'auto', set()
    case = r['case_id']
    opts = options(r)
    while True:
        row, trace = main.one(r, 'gemini', client, effort, opts)
        gaps = trace['incomplete'] or [
            dict(step='contract', kind='draft', detail=str(x))
            for x in output.check([row], {case: r}, {case: opts})
        ]
        level = trace['effort']
        tried.append(dict(effort=level, incomplete=gaps))
        if not gaps or (client and client.halted) or any(x['kind'] == 'service' for x in gaps):
            return row, trace, tried

        step = gaps[0]['step']
        used_calls = [t.partition('#retry')[0] for t in trace.get('calls', ())]

        def step_calls(s):
            return [c for c in used_calls if c.startswith(f'{s}.{case}.')]

        if step == 'review':
            # First recover truncated review or ruling calls without discarding completed review findings.
            if ('review_trunc', level) not in retried and forget(
                client, case, steps=['review'], calls=step_calls('review') or None, only_truncated=True, max_ok=2
            ):
                retried.add(('review_trunc', level))
                continue
            if ('ruling_trunc', level) not in retried and forget(
                client, case, steps=['ruling'], calls=step_calls('ruling') or None, only_truncated=True, max_ok=2
            ):
                retried.add(('ruling_trunc', level))
                continue
            outcome = (trace.get('second_look') or {}).get('outcome')
            if ('correct', level) not in retried and outcome != 'not reviewed':
                if forget(client, case, steps=['correct'], calls=step_calls('correct') or None, max_ok=2):
                    retried.add(('correct', level))
                    continue
            if level in EFFORTS[:-1]:
                effort = EFFORTS[EFFORTS.index(level) + 1]
                continue
            return row, trace, tried

        if step == 'write':
            if level in EFFORTS[:-1]:
                w_calls = step_calls('write')
                fix_last = [c for c in w_calls if f'.{case}.fix.' in c or f'.{case}.last.' in c]
                if fix_last:
                    forget(client, case, calls=fix_last, max_ok=2)
                forget(client, case, steps=['write'], calls=w_calls or None, only_truncated=True, max_ok=2)
                effort = EFFORTS[EFFORTS.index(level) + 1]
                continue
            if len(tried) == 1 and ('write', 'high') not in retried and forget(
                client, case, steps=['write'], calls=step_calls('write') or None, max_ok=2
            ):
                retried.add(('write', 'high'))
                continue
            return row, trace, tried

        if step in ('read', 'gate', 'slots'):
            if (f'{step}_trunc', level) not in retried and forget(
                client, case, steps=[step], calls=step_calls(step) or None, only_truncated=True, max_ok=2
            ):
                retried.add((f'{step}_trunc', level))
                continue
            if (step, level) not in retried and forget(
                client, case, steps=[step], calls=step_calls(step) or None, max_ok=2
            ):
                retried.add((step, level))
                continue
            return row, trace, tried

        if step == 'contract' and level in EFFORTS[:-1]:
            effort = EFFORTS[EFFORTS.index(level) + 1]
            continue

        return row, trace, tried


def _csv_text(rows):
    buf = io.StringIO(newline='')
    writer = csv.DictWriter(buf, output.HEADER, lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def start():
    now = lambda: datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--run', default='full')
    p.add_argument('--cap', type=float, required=True, help='the most the whole run may spend, including what it spent before')
    p.add_argument('--cases', nargs='*', help='default: every incomplete case')
    p.add_argument('--reuse', nargs='*', default=[])
    a = p.parse_args()

    home = main.ROOT / 'runs' / a.run
    meta, rows, traces = saved(home)
    already = prior_spend(home, meta)
    if a.cap < already - 1e-6:
        raise SystemExit(
            f'--cap {a.cap} is below prior live spend ({already:.6f}). '
            'Pass the cumulative cap for the whole run.'
        )

    reqs = requests(meta['input'])
    todo = list(dict.fromkeys(a.cases)) if a.cases else [c for c in rows if traces[c]['incomplete']]
    if not todo or set(todo) - set(rows):
        raise SystemExit(
            f'not in this run: {sorted(set(todo) - set(rows))}'
            if todo else 'Every case is complete. Nothing to recover.'
        )

    started = now()
    full = meta['input'] == 'marketing_requests' and set(rows) == set(reqs)
    client = main.Client(home / 'ledger.jsonl', a.cap, a.run, a.reuse)
    if full:
        client.adopt(main.media.used_for_catalog())

    changed, failed = [], []
    with ThreadPoolExecutor(4) as pool:
        for c, (row, trace, tried) in zip(todo, pool.map(lambda cid: finish(client, reqs[cid]), todo)):
            good = not tried[-1]['incomplete']
            print(
                c,
                'complete' if good else 'still incomplete, the saved result is kept: ' + tried[-1]['incomplete'][0]['detail'][:200],
                f'after {len(tried)} tries',
            )
            if good:
                rows[c] = row
                traces[c] = dict(trace, recovered=dict(before=traces[c]['incomplete'], tries=tried))
                changed.append(c)
            else:
                failed.append(c)

    order = list(rows)
    ordered_rows = [rows[c] for c in order]
    bad = output.check(ordered_rows, {c: reqs[c] for c in order}, {c: options(reqs[c]) for c in order})
    gaps = {c: x['incomplete'] for c, x in traces.items() if x['incomplete']}
    spent_now = round(client.spent(), 6)

    if failed and not changed and abs(spent_now - float(meta.get('spent_usd', 0))) <= 1e-6:
        print(
            f"Not published: {len(failed)} recovery cases failed"
            f"{', halted: ' + client.halted if client.halted else ''}. "
            "No new spend occurred, so saved run files and published output are unchanged."
        )
        return 1

    main.save(home / 'output.csv', _csv_text(ordered_rows))
    main.save(
        home / 'output.trace.json',
        json.dumps(traces, indent=1, ensure_ascii=False, default=lambda v: float(v)),
    )
    target = main.ROOT.parent / 'output.csv' if full else None
    publish = bool(target and not gaps and not bad and not failed and not client.halted)
    files = {n: (home / n).read_bytes() for n in ('output.csv', 'output.trace.json')}
    main.save(
        home / 'run.json',
        json.dumps(
            dict(
                run=a.run,
                input=meta['input'],
                started=started,
                finished=now(),
                requests=len(ordered_rows),
                incomplete=gaps,
                contract_problems=bad,
                published=publish,
                halted=client.halted,
                cap_usd=a.cap,
                spent_usd=spent_now,
                sha256={n: hashlib.sha256(b).hexdigest() for n, b in files.items()},
            ),
            indent=1,
        ),
    )
    print(
        len(ordered_rows),
        'rows',
        dict(Counter(x['status'] for x in traces.values())),
        'written by',
        dict(Counter(x['written_by'] for x in traces.values())),
        'creative checks:',
        sum(bool(x['creative_check']) for x in traces.values()),
        'contract problems:',
        bad[:10] or 'none',
        'spent:',
        round(client.spent(), 4),
    )
    if publish:
        main.save(target.with_suffix('.trace.json'), files['output.trace.json'])
        main.save(target, files['output.csv'])
        print('published', target)
        text, total = main.evaluator.report(*main.evaluator.run(meta['input'], str(target)))
        main.save(main.ROOT / 'evaluation/evaluation.md', text)
        main.save(
            main.ROOT / 'evaluation/usage_report.md',
            main.usage.report(main.usage.load(home / 'ledger.jsonl'), len(ordered_rows)),
        )
        print('evaluation:', dict(total))
    else:
        for c, why in list(gaps.items())[:20]:
            print('incomplete', c, '; '.join(f"{x['step']}: {x['detail'][:200]}" for x in why))
        if gaps or bad or failed or client.halted:
            print(
                f"Not published: {len(gaps)} incomplete, {len(failed)} recovery failed, {len(bad)} contract problems"
                f"{', halted: ' + client.halted if client.halted else ''}. Earlier published files are unchanged."
            )
    return int(bool(gaps or bad or failed or client.halted))


if __name__ == '__main__':
    sys.exit(start())
