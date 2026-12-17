"""Metered OpenRouter client. Every attempt is written to a ledger before it is sent and again when it ends."""
import http.client
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

JEV, GEMINI = 'typesafe/jev-1.14', 'google/gemini-3.8-flash'
GAP = {GEMINI: 1.0}                                   # seconds between calls. A refusal for speed is retried after a wait
# The same model at half price when capacity allows, and the standard service otherwise.
ROUTE = {GEMINI: {'order': ['google-ai-studio/flex', 'google-ai-studio', 'google-vertex/global']}}
PRICE = {JEV: (.042, 0), GEMINI: (.75, 3.75)}       # USD per million input and output tokens
TRIES, WAIT = 5, 8                                    # attempts for one call in one process, and the first wait in seconds
REFUSED = (400, 401, 402, 403, 404, 422, 429)         # turned away before any work, so nothing is charged
FINAL = (400, 403, 404, 422)                          # the same request would be refused again
HALT = (401, 402)                                     # a bad key or no credit stops the whole run


def _key():
    if os.environ.get('OPENROUTER_API_KEY'):
        return os.environ['OPENROUTER_API_KEY']
    path = os.environ.get('OPENROUTER_CREDENTIAL_FILE')
    for line in Path(path).read_text(encoding='utf-8-sig').splitlines() if path else ():
        name, _, value = line.strip().removeprefix('export ').partition('=')
        if name.strip() == 'OPENROUTER_API_KEY':
            return value.strip().strip('"\'')
    raise RuntimeError('Set OPENROUTER_API_KEY or OPENROUTER_CREDENTIAL_FILE')


def _post(route, data):
    """Send one request. Returns the HTTP status and the raw body."""
    conn = http.client.HTTPSConnection('openrouter.ai', timeout=150)      # the slowest good answer so far took 101 s
    try:
        conn.request('POST', route, data, headers={'Authorization': 'Bearer ' + _key(), 'Content-Type': 'application/json'})
        res = conn.getresponse()
        return res.status, res.read()
    finally:
        conn.close()


def usable(row, typed=False):
    """Can this row stand as the answer? A cut-off answer can, because callers handle it. Empty or broken ones cannot."""
    if row.get('status') != 200 or not row.get('answer') or row.get('finish') == 'error':
        return False
    if typed and row.get('finish') != 'length':
        try:
            json.loads(row['answer'])
        except (ValueError, TypeError):
            return False
    return True


def read_ledger(path, repair=False):
    """Every parsed line. A crash can cut off the last one. With repair, that fragment is moved aside so later lines stay readable."""
    path, rows = Path(path), []
    if not path.exists():
        return rows
    raw = path.read_bytes()
    body, _, tail = raw.rpartition(b'\n')
    try:
        rows_tail = [json.loads(tail)] if tail.strip() else []
    except ValueError:
        rows_tail = []
        if repair:
            with path.with_name(path.name + '.damaged').open('ab') as f:
                f.write(tail + b'\n')
            with path.open('r+b') as f:
                f.truncate(len(raw) - len(tail))
    else:
        if tail and repair:
            with path.open('ab') as f:
                f.write(b'\n')
    return [json.loads(x) for x in body.splitlines() if x.strip()] + rows_tail


def _call_of(row):
    """The logical call behind a row. Rows from before version 2 only have the attempt's tag."""
    call, _, n = row['tag'].partition('#retry')
    return row.get('call', call), row.get('attempt', int(n or 0))


class Client:
    def __init__(self, ledger, cap_usd, run=None, reuse=(), post=_post):
        """reuse lists earlier ledgers. Their usable answers are copied instead of bought again, the last ledger first."""
        self.ledger, self.cap, self.lock, self.post = Path(ledger), cap_usd, threading.Lock(), post
        self.run, self.halted, self.flying = run or self.ledger.stem, None, {}
        self.done, self.good, self.tried, self.next, self.local = {}, {}, {}, {}, threading.local()
        self.room = threading.Condition(self.lock)
        for x in read_ledger(self.ledger, repair=True):
            self._note(x)
        self.old, self.all_old = {}, {}         # the last usable answer to each call, and every one of them
        for path in map(Path, reuse or ()):
            if not path.exists():
                raise FileNotFoundError(f'no ledger to reuse at {path}')
            for x in read_ledger(path):
                if usable(x):
                    call, x = _call_of(x)[0], dict(x, reused_from=x.get('reused_from') or f'{path.parent.name}/{path.name}')
                    self.old[call] = x
                    same = self.all_old.setdefault(call, [])
                    same += [x] * all((x['answer'], x['cost']) != (y['answer'], y['cost']) for y in same)

    def adopt(self, wanted):
        """Copy earlier answers that serve every request, so that their tokens are reported too. They belong to no case.
        If a call was answered more than once, all answers are copied in order. A resumed run adds nothing."""
        self.begin(None)
        with self.lock:
            for call in filter(wanted, self.all_old):
                for x in self.all_old[call][self.tried.get(call, 0):]:
                    self._copy(call, x)

    def begin(self, case_id):
        """Link the calls this thread makes from now on to one case."""
        self.local.case, self.local.used = case_id, []

    def used(self):
        return list(getattr(self.local, 'used', ()))

    def spent(self):
        """What this run paid, with the reserved amount where the charge is unknown. Reused answers were paid for earlier."""
        return sum(x['cost'] for x in self.done.values() if not x.get('reused_from'))

    def _note(self, row):
        call, attempt = _call_of(row)
        self.done[row['tag']] = row         # the last row for a tag wins: reserved, then final
        self.tried[call] = max(self.tried.get(call, 0), attempt + 1)
        if usable(row):
            self.good[call] = row

    def _save(self, row):
        self._note(row)
        with self.ledger.open('a', encoding='utf-8', newline='\n') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
            f.flush()
            os.fsync(f.fileno())

    def call(self, tag, model, body, max_out=0, max_in=None):
        """Returns the ledger row. Status 200 means a usable answer, which is never bought twice. Every attempt gets its own tag."""
        route = '/api/alpha/decisions' if model == JEV else '/api/v1/chat/completions'
        data = json.dumps(dict(body, model=model, **({'provider': ROUTE[model]} if model in ROUTE else {})), ensure_ascii=False).encode()
        reserve = ((max_in or len(data) / 2) * PRICE[model][0] + max_out * PRICE[model][1]) / 1e6
        typed, row, unsure = 'response_format' in body, None, 0
        for n in range(TRIES):
            with self.room:
                # Near the cap, a call waits for those in progress, which usually cost far less than they reserve. The cap is never passed.
                while self.flying and not self.halted and not self._known(tag, typed) and self.spent() + reserve > self.cap >= self.spent() - sum(self.flying.values()) + reserve:
                    self.room.wait()
                found = self._known(tag, typed)
                if found:
                    return self._use(found)
                if not self.halted and self.post is _post:
                    try:
                        _key()
                    except (RuntimeError, OSError):     # nothing can be sent, so nothing is reserved
                        self.halted = 'no API key is set'
                if not self.halted and self.spent() + reserve > self.cap:
                    self.halted = 'spending cap reached'
                if self.halted:
                    return row or dict(tag=tag, status=self.halted, cost=0)
                attempt = self.tried.get(tag, 0)
                base = dict(tag=f'{tag}#retry{attempt}' if attempt else tag, call=tag, attempt=attempt, step=tag.split('.')[0], case_id=getattr(self.local, 'case', None), run=self.run, model=model)
                self._save(dict(base, at=_now(), state='reserved', status='reserved', cost=reserve, cost_basis='reserved'))
                self.flying[base['tag']] = reserve
            self._wait(model)
            try:
                row = self._send(base, route, data, reserve, typed)
            finally:
                with self.room:
                    self.flying.pop(base['tag'], None)
                    self.room.notify_all()
            if row['status'] == 200:
                return self._use(row)
            unsure += row['state'] != 'rejected'
            if row['status'] in HALT:
                self.halted = f"the service refused the account ({row['status']})"
            if row['status'] in FINAL or row['status'] in HALT or unsure == 3:      # each unsure attempt may have been charged
                break
            if n < TRIES - 1:
                time.sleep(WAIT * 2 ** n)
        return row

    def _known(self, call, typed):
        """A usable answer from this ledger, or one copied from the earlier ledger."""
        row = self.good.get(call)
        if row and usable(row, typed):
            return row
        old = self.old.get(call)
        if old and usable(old, typed):
            return self._copy(call, old)

    def _copy(self, call, old):
        attempt = self.tried.get(call, 0)
        keep = {k: old[k] for k in ('model', 'served', 'via', 'tokens', 'cached', 'cost', 'finish', 'seconds', 'answer') if k in old}
        self._save(dict(tag=f'{call}#retry{attempt}' if attempt else call, call=call, attempt=attempt, step=call.split('.')[0], case_id=getattr(self.local, 'case', None), run=self.run, at=_now(),
                        state='ok', status=200, cost_basis=old.get('cost_basis', 'reported'), reused_from=old['reused_from'], **keep))
        return self.good[call]

    def _use(self, row):
        if hasattr(self.local, 'used') and row['tag'] not in self.local.used:
            self.local.used.append(row['tag'])
        return row

    def _wait(self, model):
        with self.lock:
            start = max(time.monotonic(), self.next.get(model, 0))
            self.next[model] = start + GAP.get(model, 0)
        time.sleep(max(0, start - time.monotonic()))

    def _send(self, base, route, data, reserve, typed):
        row, start = dict(base, state='failed', status='failed', cost=reserve, cost_basis='reserved'), time.monotonic()
        try:
            status, raw = self.post(route, data)
            if status in REFUSED:
                row.update(state='rejected', status=status, cost=0, cost_basis='none')
            elif status != 200:
                row['status'] = status
            else:
                row.update(state='malformed', status='malformed')       # until the body proves usable
            out = json.loads(raw)
            if 'error' in out:
                row['error'] = str((out.get('error') or {}).get('message', ''))[:300]
                if status == 200:
                    row.update(state='failed', status='error')
            elif status == 200:
                self._fill(row, out, base['model'], typed)
        except Exception as e:                      # what is already in the row stands, and an unknown charge stays reserved
            row['error'] = f'{type(e).__name__}' if row['state'] != 'rejected' else row.get('error', '')
        if row.get('error'):
            row['error'] = re.sub(r'sk-[\w-]{6,}', '[redacted]', row['error'])
        row.update(at=_now(), seconds=round(time.monotonic() - start, 2))
        with self.lock:
            self._save(row)
        return row

    @staticmethod
    def _fill(row, out, model, typed):
        """Copy usage first, so that a charge is recorded even when the answer turns out to be empty."""
        u = out.get('usage') or {}
        tokens = [u.get('input_tokens', u.get('prompt_tokens')), u.get('output_tokens', u.get('completion_tokens'))]
        row.update(served=out.get('model'), via=out.get('provider'), cached=(u.get('prompt_tokens_details') or {}).get('cached_tokens'))
        if None not in tokens:
            row['tokens'] = tokens
        if u.get('cost') is not None:
            row.update(cost=float(u['cost']), cost_basis='reported')
        if model == JEV:
            row['answer'] = out.get('answers')
        else:
            choice = (out.get('choices') or [{}])[0]
            row.update(answer=(choice.get('message') or {}).get('content'), finish=choice.get('finish_reason'))
        if usable(dict(row, status=200), typed):
            row.update(state='ok', status=200)
        else:
            row['error'] = 'the answer was empty or not readable'


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
