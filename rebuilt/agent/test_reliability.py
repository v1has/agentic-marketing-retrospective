"""Failure handling of the model client. Every connection goes to a server inside this process, and any other address is refused.
Run from code/: python -B -X utf8 -m agent.test_reliability"""
import http.client
import http.server
import json
import os
import random
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

from evaluation import usage

from . import models
from . import reliability as rel
from .models import GEMINI, Client

BODY = dict(messages=[], response_format={'type': 'json_schema'})
FAST = dict(base_wait_s=.004, max_wait_s=.03, connect_timeout_s=1, answer_timeout_s=.25, probe_wait_s=.01, probe_max_s=.04, give_up_s=5, held_share=1)
MAX_OUT = 4000
RESERVE = (len(json.dumps(dict(BODY, model=GEMINI, provider=models.ROUTE[GEMINI])).encode()) / 2 * .75 + MAX_OUT * 3.75) / 1e6
ORIGINAL = socket.getaddrinfo


def only_local(event, args):
    if event == 'socket.getaddrinfo' and args[0] not in ('127.0.0.1', None) or event == 'socket.connect' and args[1][0] != '127.0.0.1':
        raise RuntimeError(f'a test tried to reach {args}')


def good(cost=.001):
    return 200, dict(model='m', provider='p', id='gen-1', usage=dict(prompt_tokens=10, completion_tokens=5, cost=cost), choices=[dict(message=dict(content='{"a": 1}'), finish_reason='stop')]), {}


def bad(status, headers=None, **more):
    return status, dict(error=dict(message='no', code=status), **more), headers or {}


class Provider:
    """A local provider. plan(n) gives the reply to the n-th request: a reply, 'hang' or 'drop' after the request was read.
    ran counts the requests it worked on, which is what a real provider could charge for."""
    def __init__(self, plan):
        self.plan, self.got, self.ran, self.times, self.open, self.most, self.lock = plan, 0, 0, [], 0, 0, threading.Lock()
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                with outer.lock:
                    n, outer.got = outer.got, outer.got + 1
                    outer.times.append(time.monotonic())
                    outer.open += 1
                    outer.most = max(outer.most, outer.open)
                try:
                    x = outer.plan(n)
                    if x == 'hang' or x == 'drop':
                        outer.ran += 1
                        time.sleep(.5 if x == 'hang' else 0)
                        self.connection.close()
                        return
                    status, body, headers = x
                    outer.ran += status == 200
                    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
                    self.send_response(status)
                    for k, v in {**headers, 'Content-Length': str(len(raw))}.items():
                        self.send_header(k, v)
                    self.end_headers()
                    self.wfile.write(raw)
                finally:
                    with outer.lock:
                        outer.open -= 1

            def log_message(self, *a):
                pass

            def finish(self):
                try:
                    super().finish()
                except (OSError, ValueError):
                    pass

        class Server(http.server.ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, *a):
                pass
        self.server = Server(('127.0.0.1', 0), Handler)
        threading.Thread(target=self.server.serve_forever, args=(.01,), daemon=True).start()
        self.host = f'127.0.0.1:{self.server.server_port}'


@contextmanager
def world(plan=lambda n: good(), cap=1, gap=0, **limits):
    """A folder, a provider and a client with the real two-step transport."""
    keep, models.GAP = models.GAP, {GEMINI: gap}
    with tempfile.TemporaryDirectory() as d:
        provider = Provider(plan)
        policy = rel.Policy(**{**FAST, **limits})

        def client(**more):
            return Client(Path(d) / 'ledger.jsonl', more.pop('cap', cap), 'test', post=rel.Transport(lambda: 'test-key', provider.host, http.client.HTTPConnection), policy=more.pop('policy', policy), **more)
        try:
            yield provider, client
        finally:
            provider.server.shutdown()
            provider.server.server_close()
            models.GAP = keep


class Dns:
    """Name lookups that fail while down() is true. The real lookup of 127.0.0.1 runs otherwise."""
    def __init__(self, down):
        self.down, self.failed = down, 0

    def __enter__(self):
        def look(*a, **k):
            if self.down():
                self.failed += 1
                raise socket.gaierror(11001, 'getaddrinfo failed')
            return ORIGINAL(*a, **k)
        socket.getaddrinfo = look
        return self

    def __exit__(self, *a):
        socket.getaddrinfo = ORIGINAL


def ask(c, name, max_out=MAX_OUT):
    c.begin(name)
    return c.call(f'read.{name}.x', GEMINI, BODY, max_out=max_out)


def many(c, n, workers=4, start=0):
    with ThreadPoolExecutor(workers) as pool:
        return list(pool.map(lambda i: ask(c, f'c{i}'), range(start, start + n)))


def rows(c):
    """The ledger as the separate cost checker reads it, so every test also proves that the format is still valid."""
    return usage.load(c.ledger) if c.ledger.exists() else []


def events(c):
    path = c.ledger.with_name('connectivity.jsonl')
    return [json.loads(x) for x in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []


def clean(c):
    """Nothing is left set aside or marked as in progress."""
    assert not c.opening and not c.flying and not c.busy, (c.opening, c.flying, c.busy)
    assert abs(float(usage.add([x for x in rows(c) if not x.get('reused_from')])['usd']) - c.spent()) < 1e-9


# 1 and 4: an outage, and its end

def test_dns_outage_with_hundreds_of_requests():
    """300 requests meet a dead network. None is sent, none holds money, and the run stops by itself."""
    with world(give_up_s=.6) as (provider, client), Dns(lambda: True) as dns:
        c = client()
        got = many(c, 300)
        assert all(x['status'] != 200 for x in got) and 'could not be reached' in c.halted
        assert provider.got == 0 and c.spent() == 0 and rows(c) == []
        assert dns.failed < 60, dns.failed          # a few connections and probes, not one per request
        assert Counter(x['event'] for x in events(c))['opened'] == 1
        clean(c)


def test_run_continues_after_an_outage():
    """The network dies in the middle and comes back. Every request is answered once, and nothing extra is paid."""
    with world() as (provider, client):
        c, state = client(cap=100), dict(down=False)
        with Dns(lambda: state['down']) as dns:
            assert all(x['status'] == 200 for x in many(c, 20))
            state['down'] = True
            threading.Timer(.5, lambda: state.update(down=False)).start()
            got = many(c, 200, start=20)
        assert all(x['status'] == 200 for x in got) and not c.halted and provider.got == 220
        assert abs(c.spent() - .22) < 1e-9 and all(x['cost_basis'] == 'reported' for x in rows(c))
        assert 5 <= dns.failed < 60 and [x['event'] for x in events(c)].count('closed') == 1
        clean(c)


def test_flickering_network():
    """Three lookups in ten fail at random. Retries absorb it, with no money held and no endless loop."""
    luck = random.Random(7)
    with world() as (provider, client), Dns(lambda: luck.random() < .3) as dns:
        c = client(cap=100)
        assert all(x['status'] == 200 for x in many(c, 150)) and provider.got == 150
        assert abs(c.spent() - .15) < 1e-9 and dns.failed < 150
        clean(c)


def test_trial_is_one_request():
    """When the connection is back but the provider still fails, requests go out one at a time, and only a few."""
    with world(lambda n: bad(503), cap=100, trials=3) as (provider, client):
        c = client()
        many(c, 200)
        assert 'trial requests failed' in c.halted
        assert provider.got <= 5 + 3 + 3, provider.got          # what opened it, what was already out, the trials
        assert abs(c.spent() - provider.got * RESERVE) < 1e-9       # a 503 does not prove that nothing ran
        clean(c)


def test_requests_in_the_queue_stop_when_the_breaker_opens():
    """Twelve requests wait for the gap between requests. The third failure opens the breaker, and those still waiting must not go out."""
    with world(lambda n: bad(503), cap=100, gap=.05, open_after=3, uncertain_tries=1, trials=1) as (provider, client):
        c = client()
        many(c, 12, workers=12)
        assert provider.got <= 5 and c.halted, provider.got         # three failures, at most one already on its way, one trial
        clean(c)


def test_stop_is_prompt():
    """A stop wakes threads that wait for a retry."""
    with world(lambda n: bad(401) if n == 1 else bad(503), base_wait_s=30, max_wait_s=30) as (provider, client):
        c, start = client(), time.monotonic()
        with ThreadPoolExecutor(2) as pool:
            a = pool.submit(ask, c, 'a')
            time.sleep(.2)
            pool.submit(ask, c, 'b').result()
            a.result()
        assert time.monotonic() - start < 5 and '401' in c.halted


# 2: before the request, 3: after it

def test_connection_fails_before_sending():
    """A refused connection, a failed lookup, a connect timeout and a failed handshake send nothing. No ledger line is written."""
    import ssl
    for error in (ConnectionRefusedError(), socket.gaierror(11001, 'x'), TimeoutError(), ssl.SSLError('handshake'), OSError(10065, 'no route')):
        with world(open_after=100, connect_tries=3) as (provider, client):
            c, keep, tries = client(), socket.create_connection, []

            def fail(*a, **k):
                tries.append(1)
                raise error
            socket.create_connection = fail
            try:
                row = ask(c, 'a')
            finally:
                socket.create_connection = keep
            assert row['status'].startswith('not_sent') and row['cost'] == 0 and len(tries) == 3
            assert c.spent() == 0 and not c.ledger.exists() and provider.got == 0
            assert [round(x['released'], 9) for x in events(c)] == [round(RESERVE, 9)] * 3
            assert ask(c, 'a')['status'] == 200 and rows(c)[0]['attempt'] == 0
            clean(c)


def test_same_error_after_sending_is_held():
    """The place of the failure decides, not its name: the same errors after the first byte keep the reservation."""
    for error in (socket.gaierror(11001, 'x'), ConnectionRefusedError(), ConnectionResetError(), TimeoutError()):
        with world(uncertain_tries=1) as (provider, client):
            c, keep = client(), rel.Line.send

            def fail(*a):
                raise error
            rel.Line.send = fail
            try:
                ask(c, 'a')
            finally:
                rel.Line.send = keep
            assert [(x['failure'], x['cost_basis']) for x in rows(c)] == [('uncertain', 'reserved')] and abs(c.spent() - RESERVE) < 1e-9
            clean(c)


def test_timeout_after_the_provider_started():
    """The provider works on the request but the answer never arrives. The reservation stays next to the second, answered request."""
    for how in ('hang', 'drop'):
        with world(lambda n: how if n == 0 else good()) as (provider, client):
            c = client()
            assert ask(c, 'a')['status'] == 200 and provider.ran == 2
            first, second = rows(c)
            assert (first['failure'], first['cost_basis'], second['attempt']) == ('uncertain', 'reserved', 1)
            assert abs(c.spent() - RESERVE - .001) < 1e-9
            assert abs(client().spent() - c.spent()) < 1e-9         # also after a restart
            clean(c)


def test_uncertain_requests_are_bounded():
    """One call never risks more than three charges without an answer, and the run stops when a share of the cap is in doubt."""
    with world(lambda n: 'drop', open_after=100) as (provider, client):
        assert ask(client(), 'a')['status'] == 'failed' and provider.got == 3
    with world(lambda n: 'drop' if n % 3 else good(), cap=10 * RESERVE, held_share=.5, open_share=1) as (provider, client):
        c = client()
        many(c, 100)
        assert 'may have been charged' in c.halted and c.spent() <= c.cap


# 5, 6: refusals

def test_bad_key_stops_the_run():
    with world(lambda n: bad(401)) as (provider, client):
        c = client()
        got = many(c, 100)
        assert 'Check the API key' in c.halted and provider.got <= 4 and c.spent() == 0 and all(x['status'] != 200 for x in got)
        clean(c)
    with world(lambda n: bad(403)) as (provider, client):      # a key without the right to use the model
        c = client()
        many(c, 100)
        assert '403' in c.halted and provider.got <= 8 and c.spent() == 0


def test_refusal_is_free_only_with_proof():
    """A login page, or an error that reports usage, does not show that nothing was charged."""
    for reply, cost, basis in ((bad(400), 0, 'none'), ((403, b'<html>Sign in to the network</html>', {}), RESERVE, 'reserved'), ((429, b'busy', {}), RESERVE, 'reserved'),
                               (bad(400, usage=dict(cost=.004)), .004, 'reported'), (bad(500, usage=dict(cost=.003)), .003, 'reported'), (bad(503), RESERVE, 'reserved'), (bad(418), RESERVE, 'reserved'),
                               ((200, dict(error=dict(message='failed midway')), {}), RESERVE, 'reserved')):
        with world(lambda n: reply, tries=1) as (provider, client):
            c = client()
            ask(c, 'a')
            x, = rows(c)
            assert abs(x['cost'] - cost) < 1e-9 and x['cost_basis'] == basis and x['failure'], x
            clean(c)


def test_rate_limit_waits_as_asked():
    """All threads respect the wait. A time given as a date or in OpenRouter's own header works too, and a refusal for speed is free."""
    with world(lambda n: bad(429, {'Retry-After': '1'}) if n == 0 else good()) as (provider, client):
        c = client()
        ask(c, 'a')
        assert provider.times[1] - provider.times[0] >= .99 and abs(c.spent() - .001) < 1e-9
        assert [x['state'] for x in rows(c)] == ['rejected', 'ok']
    now = datetime(2026, 12, 16, 6, tzinfo=timezone.utc)
    later = now + timedelta(seconds=90)
    for headers, out in (({'Retry-After': format_datetime(later)}, {}), ({'retry-after': '90'}, {}), ({'X-RateLimit-Reset': str(int(later.timestamp() * 1000))}, {}),
                         ({}, dict(error=dict(metadata=dict(headers={'X-RateLimit-Reset': str(int(later.timestamp() * 1000))}))))):
        assert abs(rel.asked_wait(headers, out, now) - 90) < .01, headers
    for headers in ({}, {'Retry-After': 'soon'}, {'Retry-After': 'nan'}):
        assert rel.asked_wait(headers, dict(error='x'), now) is None
    assert rel.asked_wait({'Retry-After': '-5'}, {}, now) == 0


def test_rate_limit_is_bounded():
    with world(lambda n: bad(429)) as (provider, client):
        c = client()
        assert ask(c, 'a')['status'] == 429 and provider.got == 5 and c.spent() == 0 and c.breaker.opened == 0
    with world(lambda n: bad(429, {'Retry-After': '3600'})) as (provider, client):      # never ask earlier than told
        c = client()
        many(c, 50)
        assert 'wait 3600 s' in c.halted and provider.got <= 4


def test_backoff_grows_with_jitter():
    with world(lambda n: bad(503), open_after=100, tries=5, uncertain_tries=5, base_wait_s=.04, max_wait_s=.1) as (provider, client):
        ask(client(), 'a')
        waits = [b - a for a, b in zip(provider.times, provider.times[1:])]
        for w, full in zip(waits, (.04, .08, .1, .1)):
            assert full / 2 <= w < full + .06, waits


# 7: the cap

def test_cap_holds_with_many_threads():
    """Sixteen threads near the cap, with success, doubt and refusals mixed. What is spent and held never passes the cap, at any moment."""
    for seed in range(4):
        luck = random.Random(seed)
        replies = [luck.choice([good(RESERVE * .9), good(), 'drop', bad(503), bad(429), bad(400)]) for _ in range(500)]
        with world(lambda n: replies[n], cap=RESERVE * 6.5, open_after=50, open_share=1) as (provider, client):
            c, most, real = client(), [], Client._save

            def watch(self, row):
                real(self, row)
                most.append(self._taken())
            Client._save = watch
            try:
                many(c, 120, workers=16)
            finally:
                Client._save = real
            assert max(most) <= c.cap + 1e-9 and c.spent() <= c.cap + 1e-9, (seed, max(most), c.cap)
            assert c.halted == 'spending cap reached'
            clean(c)


def test_cap_holds_through_an_outage():
    """Room for two requests, eight threads, and lookups that fail half the time. Released money is used again, never twice."""
    luck = random.Random(3)
    with world(cap=RESERVE * 2.2 + .06) as (provider, client), Dns(lambda: luck.random() < .5):
        c = client()
        got = many(c, 60, workers=8)
        assert all(x['status'] == 200 for x in got), Counter(x['status'] for x in got)
        assert provider.most <= 6 and c.spent() <= c.cap and abs(c.spent() - .06) < 1e-9
        clean(c)


# 8: interruption

KILLED = '''
import http.client, os, sys, threading
from pathlib import Path
from agent import models, reliability as rel
models.GAP = {}
c = models.Client(Path(sys.argv[1]) / 'ledger.jsonl', 1, 'test', post=rel.Transport(lambda: 'k', sys.argv[2], http.client.HTTPConnection), policy=rel.Policy(base_wait_s=.01, answer_timeout_s=30))
for n in range(3):
    c.begin(f'c{n}')
    c.call(f'read.c{n}.x', models.GEMINI, dict(messages=[], response_format={'type': 'json_schema'}), max_out=4000)
if sys.argv[3] == 'connecting':
    connect = c.post.connect
    c.post.connect = lambda p: os._exit(9)
else:
    threading.Timer(.3, lambda: os._exit(9)).start()
c.begin('c3')
c.call('read.c3.x', models.GEMINI, dict(messages=[], response_format={'type': 'json_schema'}), max_out=4000)
'''


def test_killed_process_resumes():
    """The process is killed. Finished answers are kept and not bought again. A request that had left stays counted, one that had not costs nothing."""
    for moment, kept in (('connecting', 0), ('sent', RESERVE)):
        def plan(n):
            if n == 3 and moment == 'sent':
                time.sleep(.6)
            return good()
        with world(plan) as (provider, client):
            folder = client().ledger.parent
            p = subprocess.run([sys.executable, '-B', '-X', 'utf8', '-c', KILLED, str(folder), provider.host, moment], cwd=Path(__file__).parents[1], timeout=60)
            assert p.returncode == 9
            before = provider.got
            c = client()
            assert abs(c.spent() - .003 - kept) < 1e-9, (moment, c.spent())
            assert all(x['status'] == 200 for x in many(c, 6)) and provider.got == before + 3      # c3, c4 and c5
            assert abs(c.spent() - .006 - kept) < 1e-9 and sum(x['state'] == 'reserved' for x in rows(c)) == bool(kept)
            clean(c)


CROWD = '''
import http.client, os, random, socket, sys, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from agent import models, reliability as rel
models.GAP, luck, look = {}, random.Random(int(sys.argv[3])), socket.getaddrinfo
def flaky(*a, **k):
    if luck.random() < .15:
        raise socket.gaierror(11001, 'x')
    return look(*a, **k)
socket.getaddrinfo = flaky
c = models.Client(Path(sys.argv[1]) / 'ledger.jsonl', float(sys.argv[4]), 'test', post=rel.Transport(lambda: 'k', sys.argv[2], http.client.HTTPConnection),
                  policy=rel.Policy(base_wait_s=.004, max_wait_s=.03, probe_wait_s=.01, probe_max_s=.04, answer_timeout_s=5, held_share=1, trials=50))
def ask(n):
    c.begin(f'c{n}')
    c.call(f'read.c{n}.x', models.GEMINI, dict(messages=[], response_format={'type': 'json_schema'}), max_out=4000)
    if len([x for x in c.good]) >= int(sys.argv[5]):
        os._exit(9)         # with other requests of this process still on their way
with ThreadPoolExecutor(8) as pool:
    list(pool.map(ask, range(60)))
'''


def test_killed_crowd_never_loses_a_charge():
    """Eight threads, failing lookups, lost answers and refusals, and the process is killed four times with requests on their way.
    At every restart the ledger counts at least what the provider could charge, stays within the cap, and no answer is bought twice."""
    luck, bill, lock = random.Random(11), [], threading.Lock()

    def plan(n):
        time.sleep(.01)
        with lock:
            x = luck.choice([good(.001)] * 6 + ['drop', bad(503), bad(429)])
            bill.append(.001 if x == 'drop' or x[0] in (200, 503) else 0)      # it may have charged for everything except the refusal for speed
        return x
    cap = RESERVE * 80
    with world(plan, cap=cap, trials=50) as (provider, client):
        folder = client().ledger.parent
        for n in range(4):
            p = subprocess.run([sys.executable, '-B', '-X', 'utf8', '-c', CROWD, str(folder), provider.host, str(n), str(cap), str(12 * (n + 1))], cwd=Path(__file__).parents[1], timeout=60)
            assert p.returncode == 9
            time.sleep(.1)              # the provider finishes what it had received
            c = client()
            assert sum(bill) <= c.spent() + 1e-9 and c.spent() <= cap, (sum(bill), c.spent())
            assert provider.got <= len(rows(c))         # a request may die between its ledger line and its first byte, never the other way round
        killed = sum(x['state'] == 'reserved' for x in rows(c))
        assert all(x['status'] == 200 for x in many(c, 60, workers=8)), c.halted
        x = rows(c)
        assert killed > 4 and Counter(r['call'] for r in x if r['state'] == 'ok') == {f'read.c{n}.x': 1 for n in range(60)}
        assert sum(bill) <= c.spent() + 1e-9 <= cap and sum(r['state'] == 'reserved' for r in x) == killed
        clean(c)


def test_stopped_run_resumes_after_an_outage():
    with world(give_up_s=.3) as (provider, client):
        c = client()
        many(c, 10)
        with Dns(lambda: True):
            many(c, 40)
        assert c.halted and c.spent() < .0101
        again = client()
        assert all(x['status'] == 200 for x in many(again, 40)) and provider.got == 40 and abs(again.spent() - .04) < 1e-9


# 9: duplicates

def test_same_call_from_many_threads_is_bought_once():
    with world(lambda n: time.sleep(.05) or good()) as (provider, client):
        c = client()
        with ThreadPoolExecutor(8) as pool:
            got = list(pool.map(lambda _: ask(c, 'a'), range(8)))
        assert provider.got == 1 and all(x['answer'] == got[0]['answer'] for x in got) and len(rows(c)) == 1
        clean(c)


def test_no_silent_second_send():
    """The server closes the connection at once. The transport must not reconnect and send the request again on its own."""
    with world(lambda n: 'drop', tries=1) as (provider, client):
        c = client()
        ask(c, 'a')
        assert provider.got == 1 and len(rows(c)) == 1


def test_a_closed_line_never_reconnects():
    """One line carries one request. Sending on it again must fail. http.client would otherwise open a new connection without telling the caller."""
    with world() as (provider, client):
        c = client()
        line = c.post.connect(c.policy)
        assert line.send('/api/v1/chat/completions', b'{}')[0] == 200 and provider.got == 1
        line.close()
        try:
            line.send('/api/v1/chat/completions', b'{}')
        except http.client.NotConnected:
            pass
        else:
            raise AssertionError('a second request left on a new connection')
        assert provider.got == 1


def test_every_request_has_its_own_line():
    """What the provider received equals what the ledger lists, also with retries. So no duplicate can stay unseen."""
    luck = random.Random(5)
    replies = [luck.choice([good(), good(), 'drop', bad(503), bad(429)]) for _ in range(900)]
    with world(lambda n: replies[n], cap=100, open_after=8, trials=50) as (provider, client), Dns(lambda: luck.random() < .1):
        c = client()
        many(c, 120, workers=6)
        x = rows(c)
        assert provider.got == len(x) and provider.ran <= sum(r['cost'] > 0 for r in x), (provider.got, len(x))
        assert max(Counter(r['call'] for r in x if r['state'] == 'ok').values()) == 1
        clean(c)


def test_cached_answers_need_no_network():
    """A stopped run still serves saved answers, at once and without the gap between requests."""
    with world() as (provider, client):
        many(client(), 30)
        with Dns(lambda: True):
            models.GAP = {GEMINI: 1.0}
            c, start = client(), time.monotonic()
            c.halted = 'stopped'
            assert all(x['status'] == 200 for x in many(c, 30)) and time.monotonic() - start < 1 and provider.got == 30


def test_limits_from_the_environment():
    p = rel.Policy.from_env(dict(INFERENCE_GIVE_UP_S='600', INFERENCE_OPEN_AFTER='3'), tries=2)
    assert (p.give_up_s, p.open_after, p.tries) == (600, 3, 2)
    for env in (dict(INFERENCE_TRIES='x'), dict(INFERENCE_TRIES='0'), dict(INFERENCE_OPEN_SHARE='0'), dict(INFERENCE_GIVE_UP_S='nan'), dict(INFERENCE_TRIES='2.5'), dict(INFERENCE_BASE_WAIT_S='-1')):
        try:
            rel.Policy.from_env(env)
        except ValueError:
            continue
        raise AssertionError(env)


if __name__ == '__main__':
    for k in ('OPENROUTER_API_KEY', 'OPENROUTER_CREDENTIAL_FILE'):
        os.environ.pop(k, None)
    sys.addaudithook(only_local)
    for name, f in list(globals().items()):
        if name.startswith('test_') and (len(sys.argv) < 2 or name in sys.argv[1:]):
            start = time.monotonic()
            f()
            print('pass', name, round(time.monotonic() - start, 1), 's', flush=True)
