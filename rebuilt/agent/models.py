"""Metered OpenRouter client. Every request is written to a ledger before its first byte is sent and again when it ends.
A failed connection sends nothing, so it is noted in connectivity.jsonl beside the ledger and costs nothing. Classes of failure and limits: reliability.py."""
import json
import os
import random
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import reliability as rel

JEV, GEMINI = 'typesafe/jev-1.14', 'google/gemini-3.8-flash'
GAP = {GEMINI: 1.0}                                   # seconds between calls. A refusal for speed is retried after a wait
# The same model at half price when capacity allows, and the standard service otherwise.
ROUTE = {GEMINI: {'order': ['google-ai-studio/flex', 'google-ai-studio', 'google-vertex/global']}}
PRICE = {JEV: (.042, 0), GEMINI: (.75, 3.75)}       # USD per million input and output tokens
TRIES, WAIT = rel.Policy.tries, rel.Policy.base_wait_s      # defaults for the limits in reliability.Policy


def _key():
    if os.environ.get('OPENROUTER_API_KEY'):
        return os.environ['OPENROUTER_API_KEY']
    path = os.environ.get('OPENROUTER_CREDENTIAL_FILE')
    for line in Path(path).read_text(encoding='utf-8-sig').splitlines() if path else ():
        name, _, value = line.strip().removeprefix('export ').partition('=')
        if name.strip() == 'OPENROUTER_API_KEY':
            return value.strip().strip('"\'')
    raise RuntimeError('Set OPENROUTER_API_KEY or OPENROUTER_CREDENTIAL_FILE')


_post = rel.Transport(lambda: _key())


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
    def __init__(self, ledger, cap_usd, run=None, reuse=(), post=_post, policy=None):
        """reuse lists earlier ledgers. Their usable answers are copied instead of bought again, the last ledger first.
        post is a reliability.Transport, or a function of route and data. A function has no separate connection step, so each of its failures may have been charged."""
        self.ledger, self.cap, self.lock, self.post = Path(ledger), cap_usd, threading.Lock(), post
        self.run, self.halted, self.flying = run or self.ledger.stem, None, {}
        self.done, self.good, self.tried, self.next, self.local = {}, {}, {}, {}, threading.local()
        self.room = threading.Condition(self.lock)
        self.policy = policy or rel.Policy.from_env(tries=TRIES, base_wait_s=WAIT)
        self.breaker, self.held, self.unsure, self.forbidden = rel.Breaker(self.policy), 0.0, 0, 0
        self.opening, self.busy = {}, set()     # reserved but not yet sent, and the calls some thread is working on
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

    def _taken(self):
        """What counts against the cap: spending, requests in progress, and requests that are about to be sent."""
        return self.spent() + sum(self.opening.values())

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

    def _event(self, what, **more):
        """A line about the connection, without money. Called with the lock held."""
        with self.ledger.with_name('connectivity.jsonl').open('a', encoding='utf-8', newline='\n') as f:
            f.write(json.dumps(dict(at=_now(), event=what, **more), ensure_ascii=False) + '\n')

    def _halt(self, why):
        if not self.halted:
            self.halted = why
            self._event('halted', reason=why)
        self.room.notify_all()

    def call(self, tag, model, body, max_out=0, max_in=None):
        """Returns the ledger row. Status 200 means a usable answer, which is never bought twice. Every request gets its own tag."""
        with self.room:
            while tag in self.busy:             # another thread is asking exactly this
                self.room.wait()
            self.busy.add(tag)
        try:
            return self._call(tag, model, body, max_out, max_in)
        finally:
            with self.room:
                self.busy.discard(tag)
                self.room.notify_all()

    def _call(self, tag, model, body, max_out, max_in):
        route = '/api/alpha/decisions' if model == JEV else '/api/v1/chat/completions'
        data = json.dumps(dict(body, model=model, **({'provider': ROUTE[model]} if model in ROUTE else {})), ensure_ascii=False).encode()
        reserve = ((max_in or len(data) / 2) * PRICE[model][0] + max_out * PRICE[model][1]) / 1e6
        typed, row, sent, unsure, unsent, p = 'response_format' in body, None, 0, 0, 0, self.policy
        while True:
            found, trial = self._admit(tag, typed, reserve)
            if found:
                return self._use(found)
            if self.halted:
                return row or dict(tag=tag, status=self.halted, cost=0)
            if not self._wait(tag, model, trial):   # the breaker opened during the wait, or the run stopped
                continue
            kind, row = self._attempt(tag, model, route, data, reserve, typed, trial, row)
            if row['status'] == 200:
                return self._use(row)
            if self.halted or kind in (rel.ACCOUNT, rel.REFUSED):
                return row
            if kind == rel.NOT_SENT:
                unsent += 1
                if unsent >= p.connect_tries:
                    return row
                n = unsent
            else:
                sent += 1
                unsure += row['cost_basis'] != 'none'       # each of these may have been charged
                if sent >= p.tries or unsure >= p.uncertain_tries:
                    return row
                n = sent
            self._pause(min(p.max_wait_s, p.base_wait_s * 2 ** (n - 1)) * random.uniform(.5, 1))

    def _admit(self, tag, typed, reserve):
        """Wait until this call may go out, and set its money aside. Returns a known answer, and whether this request is the breaker's trial."""
        with self.room:
            trial = False
            try:
                while True:
                    found = self._known(tag, typed)
                    if found:
                        return found, False
                    if not self.halted and self.post is _post:
                        try:
                            _key()
                        except (RuntimeError, OSError):     # nothing can be sent, so nothing is reserved
                            self._halt('no API key is set')
                    trial = trial or self._gate()
                    if self.halted:
                        return None, False
                    if self._taken() + reserve <= self.cap:
                        self.opening[tag] = self.flying[tag] = reserve
                        go, trial = trial, False            # from here the trial belongs to the caller
                        return None, go
                    # Near the cap, a call waits for those in progress, which usually cost far less than they reserve. The cap is never passed.
                    if not self.flying or self._taken() - sum(self.flying.values()) + reserve > self.cap:
                        self._halt('spending cap reached')
                        return None, False
                    self.room.wait()
            finally:
                if trial:
                    self.breaker.unused(time.monotonic())
                    self.room.notify_all()

    def _gate(self):
        """Called with the lock held. Returns at once while the breaker is closed. Otherwise it waits, and True means that this call is the trial."""
        b = self.breaker
        while not self.halted and b.state != 'closed':
            now, why = time.monotonic(), None
            why = b.exhausted(now)
            if why:
                self._halt(why + '. Run the same command again to continue')
            elif b.state == 'open' and now >= b.next:
                b.state, ok, error = 'probing', False, 'the probe was interrupted'
                self.room.release()
                try:
                    ok, error = self._probe()
                finally:
                    self.room.acquire()
                    b.probed(ok, time.monotonic())
                self._event('probe', ok=ok, error=error)
                self.room.notify_all()
                if ok:
                    return True
            else:
                left = b.since + self.policy.give_up_s - now
                self.room.wait(max(.001, min(left, b.next - now) if b.state == 'open' else left))
        return False

    def _probe(self):
        """Connect and hang up. No request is sent. A plain function cannot be probed, so the trial request decides."""
        if not hasattr(self.post, 'connect'):
            return True, None
        try:
            self.post.connect(self.policy).close()
            return True, None
        except rel.NotSent as e:
            return False, str(e)

    def _attempt(self, tag, model, route, data, reserve, typed, trial, last):
        """Connect, reserve on disk, send. Returns the class of failure, if any, and the row. A failed connection leaves no row in the ledger."""
        line, start, kind, settled = None, time.monotonic(), rel.UNCERTAIN, False
        try:
            if hasattr(self.post, 'connect'):
                try:
                    line = self.post.connect(self.policy)
                except rel.NotSent as e:
                    with self.room:
                        self._event('not sent', call=tag, error=str(e), seconds=round(time.monotonic() - start, 2), released=reserve)
                        self._outcome(rel.NOT_SENT, trial)
                        settled = True
                    return rel.NOT_SENT, last if last and last.get('cost') else dict(tag=tag, status=f'{rel.NOT_SENT}: {e}', cost=0, cost_basis='none')
            with self.room:
                if self.halted:                 # another call found that the run has to stop
                    return rel.NOT_SENT, last or dict(tag=tag, status=self.halted, cost=0, cost_basis='none')
                attempt = self.tried.get(tag, 0)
                base = dict(tag=f'{tag}#retry{attempt}' if attempt else tag, call=tag, attempt=attempt, step=tag.split('.')[0], case_id=getattr(self.local, 'case', None), run=self.run, model=model)
                self.opening.pop(tag, None)     # from here it is counted through the ledger
                self._save(dict(base, at=_now(), state='reserved', status='reserved', cost=reserve, cost_basis='reserved'))
            kind, row = self._send(line.send if line else self.post, base, route, data, reserve, typed)
            with self.room:
                self._outcome(kind, trial, row)
                settled = True
            return kind, row
        finally:
            if line:
                line.close()
            with self.room:                     # whatever happened, nothing stays set aside for this request
                self._release(tag)
                if trial and not settled:
                    self.breaker.unused(time.monotonic())
                self.room.notify_all()

    def _release(self, tag):
        self.opening.pop(tag, None)
        self.flying.pop(tag, None)

    def _outcome(self, kind, trial, row=None):
        """Tell the breaker, and stop the run where going on would be pointless or could cost money for nothing. Called with the lock held."""
        b, now, p = self.breaker, time.monotonic(), self.policy
        if kind in rel.BROKEN:
            if b.failed(now, trial):
                self._event('opened', failures=b.row, kind=kind)
            if kind != rel.NOT_SENT:
                self.held, self.unsure = self.held + row['cost'], self.unsure + 1
                if self.unsure >= p.open_after and self.held > p.held_share * self.cap:
                    self._halt(f'USD {self.held:.2f} may have been charged for {self.unsure} requests without an answer. Compare the provider\'s bill before going on')
        elif b.worked(trial):
            self._event('closed', seconds=round(now - b.since, 2))
        if kind == rel.ACCOUNT:
            self._halt(f"the service refused the account ({row['status']}). Check the API key and the credit" if row['status'] == 401 else f"the service refused the account ({row['status']}). Check the credit and the key's limit")
        self.forbidden = self.forbidden + 1 if row and row['status'] == 403 else self.forbidden if kind in rel.BROKEN else 0
        if self.forbidden >= p.refusals:
            self._halt(f'the service refused {self.forbidden} requests in a row (403). Check what the API key may do')
        self.room.notify_all()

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

    def _pause(self, seconds):
        """Sleep, but wake up if the run stops. Returns False if it did."""
        end = time.monotonic() + seconds
        with self.room:
            while not self.halted and time.monotonic() < end:
                self.room.wait(end - time.monotonic())
            return not self.halted

    def _wait(self, tag, model, trial):
        """Keep the gap between requests to one model, and any wait the provider asked for. Returns False, with the money released, if the request must not go out after all."""
        with self.room:
            while not self.halted and (trial or self.breaker.state == 'closed'):
                now, start = time.monotonic(), self.next.get(model, 0)
                if now >= start:
                    self.next[model] = now + GAP.get(model, 0)
                    return True
                self.room.wait(start - now)
            self._release(tag)
            if trial:
                self.breaker.unused(time.monotonic())
            self.room.notify_all()
            return False

    def _send(self, send, base, route, data, reserve, typed):
        """Returns the class of failure, or None, and the final row. The charge stays reserved unless the reply settles it."""
        row, start, kind = dict(base, state='failed', status='failed', cost=reserve, cost_basis='reserved'), time.monotonic(), rel.UNCERTAIN
        try:
            status, raw, *more = send(route, data)
            out, headers = rel.read_body(raw), more[0] if more else {}
            kind, free = rel.classify(status, out)
            if status != 200:
                row['status'] = status
                if free:
                    row.update(state='rejected', cost=0, cost_basis='none')
                elif ((out or {}).get('usage') or {}).get('cost') is not None:
                    row.update(cost=float(out['usage']['cost']), cost_basis='reported')
            elif kind is None:
                row.update(state='malformed', status='malformed')       # until the body proves usable
            if out and out.get('error'):
                row['error'] = str(out['error'].get('message', '') if isinstance(out['error'], dict) else out['error'])[:300]
                if status == 200:
                    row.update(state='failed', status='error')
                    if (out.get('usage') or {}).get('cost') is not None:
                        row.update(cost=float(out['usage']['cost']), cost_basis='reported')
            elif status == 200:
                if out is None:
                    row['error'] = 'the answer was empty or not readable'
                else:
                    self._fill(row, out, base['model'], typed)
                kind = None if row['state'] == 'ok' else rel.BILLABLE
            if out and out.get('id') and row['state'] != 'ok':
                row['generation'] = str(out['id'])[:100]                # to look the charge up later
            if kind == rel.RATE_LIMITED:
                self._slow_down(base['model'], rel.asked_wait(headers, out))
        except Exception as e:                      # what is already in the row stands, and an unknown charge stays reserved
            row['error'] = type(e).__name__
            kind = kind or rel.BILLABLE
        if kind:
            row['failure'] = kind
        if row.get('error'):
            row['error'] = re.sub(r'sk-[\w-]{6,}', '[redacted]', row['error'])
        row.update(at=_now(), seconds=round(time.monotonic() - start, 2))
        with self.lock:
            self._save(row)
        return kind, row

    def _slow_down(self, model, seconds):
        """The provider asked for a pause. It applies to every call to this model. The run stops if the pause is longer than we are ready to wait."""
        if seconds is None:
            return
        with self.room:
            self.next[model] = max(self.next.get(model, 0), time.monotonic() + seconds)
            self._event('rate limited', model=model, wait_s=round(seconds, 2))
            if seconds > self.policy.max_retry_after_s:
                self._halt(f'the provider asks to wait {seconds:.0f} s before the next request')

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
