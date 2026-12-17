"""Reconcile OpenRouter attempts independently of the producer. Never alter the ledger."""
import argparse
import re
from collections import Counter, defaultdict
from decimal import Decimal as D
from pathlib import Path

if __package__:
    from .contract import loads, number, require, text
else:
    from contract import loads, number, require, text


def validate(x):
    state, status, basis = x['state'], x['status'], x['cost_basis']
    require(text(x['tag']) and text(x['model']) and number(x['cost']) and x['cost'] >= 0, 'invalid attempt or cost')
    require(basis in ('reported', 'reserved', 'none'), 'invalid cost basis')
    if basis == 'none':
        require(x['cost'] == 0 and state == 'rejected', 'invalid zero-charge refusal')
    if state == 'ok':
        require(status == 200 and x.get('answer') and not x.get('error'), 'unusable successful response')
    elif state == 'reserved':
        require(status == 'reserved' and basis == 'reserved', 'invalid reservation')
    elif state == 'rejected':
        require(isinstance(status, int) and 400 <= status < 500 and basis == 'none', 'invalid refusal')
    elif state == 'malformed':
        require(status == 'malformed', 'invalid malformed response')
    else:
        require(state == 'failed' and status not in (200, 'reserved'), 'invalid attempt state')
    if 'reused_from' in x:
        require(text(x['reused_from']) and state == 'ok', 'invalid reuse')
    tokens = x.get('tokens')
    if tokens is not None:
        require(isinstance(tokens, list) and len(tokens) == 2 and all(type(n) is int and n >= 0 for n in tokens),
                'invalid token counts')
    if x.get('cached') is not None:
        require(type(x['cached']) is int and 0 <= x['cached'] and (not tokens or x['cached'] <= tokens[0]),
                'invalid cached token count')


def load(path):
    """One row per attempt. A reservation can only be replaced by its own terminal event."""
    rows, next_attempt, runs = {}, Counter(), set()
    with Path(path).open(encoding='utf8') as f:
        for line, raw in enumerate(f, 1):
            try:
                x = loads(raw)
                tag = x['tag']
                old = rows.get(tag)
                if 'state' not in x:
                    # Legacy ledgers do not prove charge provenance. Preserve repeated
                    # reservations under a reused tag instead of erasing paid work.
                    require(not rows or runs == {None}, 'mixed ledger versions')
                    status = x['status']
                    refused = status in (400, 401, 402, 403, 404, 422, 429) and x['cost'] == 0
                    state = ('reserved' if status == 'reserved' else 'ok' if status == 200
                             else 'rejected' if refused else 'failed')
                    x.update(state=state, cost_basis='none' if refused else 'reserved', legacy=True)
                    if old and old['state'] != 'reserved' and state == 'reserved':
                        rows[('legacy', line)] = rows.pop(tag)
                        old = None
                else:
                    call, attempt = x['call'], x['attempt']
                    require(text(x['run']) and text(call) and type(attempt) is int and attempt >= 0, 'bad run or attempt')
                    require(tag == (call if attempt == 0 else f'{call}#retry{attempt}'), 'tag mismatch')
                    require(call.split('.')[0] == x['step'], 'step mismatch')
                    if not old:
                        require(next_attempt[call] == attempt, 'missing or reordered attempt')
                        next_attempt[call] += 1
                validate(x)
                if old:
                    require(old['state'] == 'reserved' and x['state'] != 'reserved' and not x.get('reused_from'),
                            'duplicate or reversed attempt')
                    require(all(x.get(k) == old.get(k) for k in ('model', 'call', 'attempt', 'case_id', 'step', 'run')),
                            'reservation identity changed')
                elif not x.get('legacy') and x['state'] != 'reserved' and not x.get('reused_from'):
                    # Accept standalone terminal events for accounting, but do not
                    # certify a production run that lost its pre-dispatch record.
                    x['missing_reservation'] = True
                runs.add(x.get('run'))
                require(len(runs) == 1, 'mixed runs')
                rows[tag] = x
            except (KeyError, IndexError, TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f'Invalid ledger line {line} ({type(exc).__name__}). Preserve it for recovery.') from exc
    return list(rows.values())


def add(rows):
    money = lambda basis: sum((D(str(x['cost'])) for x in rows if x['cost_basis'] == basis), D(0))
    tokens = [sum(x['tokens'][i] for x in rows if x.get('tokens')) for i in (0, 1)]
    return dict(calls=sum(x['state'] != 'reserved' for x in rows),
                failed=sum(x['state'] not in ('ok', 'reserved') for x in rows),
                open=sum(x['state'] == 'reserved' for x in rows), input=tokens[0], output=tokens[1],
                total=sum(tokens), reported=money('reported'), uncertain=money('reserved'),
                usd=money('reported') + money('reserved'))


def groups(rows, n, label, key):
    grouped = defaultdict(list)
    for x in rows:
        grouped[str(key(x)).replace('|', '/').replace('\n', ' ')].append(x)
    out = [f'| {label} | Calls | Failed | Open | Input | Output | Total tokens | Reported USD | Estimated or uncertain USD | Total USD | Tokens/request | USD/request |',
           '| --- |' + ' ---: |' * 11]
    for name, items in sorted(grouped.items()) + [('**Total**', rows)]:
        a = add(items)
        out.append(f"| {name} | {a['calls']} | {a['failed']} | {a['open']} | {a['input']} | {a['output']} | "
                   f"{a['total']} | {a['reported']:.8f} | {a['uncertain']:.8f} | {a['usd']:.8f} | "
                   f"{a['total']/n:.3f} | {a['usd']/n:.8f} |")
    return out


def report(rows, n):
    require(type(n) is int and n > 0, 'positive request count required')
    live = [x for x in rows if not x.get('reused_from')]
    copies = [x for x in rows if x.get('reused_from')]
    media = [x for x in copies if x.get('step') == 'media']
    media_note = ('Earlier media calls below include paid truncations and retries. Each is counted once across all requests.'
                  if media else 'The media catalog is precomputed. This ledger includes no prior media calls.')
    missing = sum(x['state'] not in ('reserved', 'rejected') and not x.get('tokens') for x in live)
    model = lambda x: f"{x.get('via') or 'OpenRouter (route unspecified)'} / {x.get('served') or x['model']}"
    out = ['# Token usage and cost', '', f"Run {rows[0].get('run', 'legacy') if rows else 'empty'}. Requests in the run: {n}. Provider: OpenRouter.",
           'Calls count completed attempts, including failures and retries. Open reservations have unknown dispatch status. '
           'Totals use provider token counts and include cached input once. Costs combine reported charges with provisional estimates.',
           f'Attempts with unknown token counts: {missing}. Unknown tokens are excluded. '
           f"Provider-cached input tokens reported: {sum(x.get('cached') or 0 for x in live)}.",
           media_note, '',
           '## Live usage', '', *groups(live, n, 'Provider / model', model), '',
           *groups(live, n, 'Step', lambda x: x['tag'].split('.')[0]), '',
           f'## Earlier answers reused ({len(copies)})', '',
           'These are prior calls shown for reproducibility. They incur no new calls or charges in this run.']
    if copies:
        unknown = sum(not x.get('tokens') for x in copies)
        out += [f'Prior calls with unknown token counts excluded from token totals: {unknown}.', '',
                *groups(copies, n, 'Original provider / model', model), '',
                *groups(copies, n, 'Step', lambda x: x['tag'].split('.')[0]),
                '', '## All work behind the output', '',
                'Live and reused calls recorded in this ledger. Only the live usage above counts against this run’s cap.',
                '', *groups(rows, n, 'Provider / model', model)]
    return '\n'.join(out) + '\n'


def shared_media(x, catalog):
    """A copied description of a file in the shipped catalog. It serves every request, so it has no case."""
    match = re.fullmatch(r'media\.v2\.([0-9a-f]{16})(?:\.again[1-9][0-9]*)?', x['call'])
    return ('case_id' in x and x['case_id'] is None and x['step'] == 'media'
            and text(x.get('reused_from')) and x['state'] == 'ok' and x.get('finish') != 'error'
            and match is not None and match[1] in catalog)


def reconcile(rows, traces, run, spent, catalog=()):
    """Verify identities and totals against the runner without taking its spend as authoritative.
    catalog holds the file digests of the media catalog. Without it, every row must belong to a case."""
    index = {x['tag']: x for x in rows}
    require(len(index) == len(rows) and rows, 'empty or duplicate attempt set')
    warnings = []
    used = set()
    for case, t in traces.items():
        require(t.get('run') == run and t.get('case_id') == case, f'{case} trace run or identity mismatch')
        calls = t.get('calls')
        require(isinstance(calls, list) and calls and len(calls) == len(set(calls)), f'{case} invalid call history')
        for tag in calls:
            x = index.get(tag)
            require(x and x['case_id'] == case and x['state'] == 'ok', f'{case} unverified call')
            used.add(tag)
        steps = {index[tag]['step'] for tag in calls if index[tag].get('finish') != 'length'}
        if t.get('test_slots'):
            require('slots' in steps, f'{case} missing slot extraction call')
        if t.get('creative_check'):
            require('gate' in steps, f'{case} missing creative check call')
        require('read' in steps and (t.get('written_by') != 'model' or 'write' in steps),
                f'{case} missing reader or writer call')
    for x in rows:
        require(x.get('run') == run, 'foreign ledger run')
        if x.get('step') == 'media':
            require(shared_media(x, catalog), 'foreign or invalid media ledger record')
        else:
            require(x.get('case_id') in traces, 'foreign ledger record')
            require(x['call'].startswith(f"{x['step']}.{x['case_id']}."), 'case and logical call disagree')
        require(not x.get('missing_reservation'), 'missing attempt reservation')
        if x['state'] == 'ok' and x.get('finish') != 'length':
            # Production calls use structured replies. A successful HTTP code
            # with an empty or unreadable body cannot justify the trace.
            answer = x.get('answer')
            require(isinstance(answer, str) and isinstance(loads(answer), dict),
                    'invalid structured success in production ledger')
        if x['state'] == 'ok' and x['step'] != 'media' and x['tag'] not in used:
            warnings.append('success absent from final trace')
        if x['cost_basis'] == 'reserved':
            warnings.append('unresolved charge')
        if x['state'] in ('ok', 'malformed') and not x.get('tokens'):
            warnings.append('missing token counts')
    total = add([x for x in rows if not x.get('reused_from')])
    require(number(spent) and abs(total['usd'] - D(str(spent))) <= D('0.000001'), 'runner and ledger spend differ')
    return Counter(warnings)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--ledger', required=True)
    p.add_argument('--requests', type=int, required=True)
    p.add_argument('--report', default=str(Path(__file__).with_name('usage_report.md')))
    a = p.parse_args()
    Path(a.report).write_text(report(load(a.ledger), a.requests), encoding='utf8', newline='\n')
