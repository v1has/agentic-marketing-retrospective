"""The failed run of 13 December again, in a simulation: the released client against the new one. Nothing is sent and no historical file is written.

python -B -X utf8 -m experiment.outage_replay [SPEED]        SPEED is how many recorded seconds pass in one real second, 100 by default

The 500 requests, their calls, reservations, charges and answer times come from the two recorded production ledgers. The breaks come from the first one:
connections dropped after 369, 1041 and 1775 seconds, one request lost after 1131 seconds, and no name lookups from second 1776 on.
main.run, its four threads and its three passes are the real ones. Only the network and the work between calls are simulated."""
import importlib.util
import json
import socket
import sys
import tempfile
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path

import main
from agent import models, reliability as rel
from agent.gemini_reader import Outage

CODE = Path(__file__).resolve().parents[1]
RUNS, OUT = CODE / 'runs', CODE / 'runs/inference_reliability'
SPEED = float(sys.argv[1]) if len(sys.argv) > 1 else 100
DROPS, LOST, DOWN, CAP, RELEASED = (369, 1041, 1775), 1131, 1776, 10.3, 4116       # RELEASED: ledger lines of the v3.1 run
BODY = dict(messages=[], response_format={'type': 'json_schema'})


def ledger(name, lines=None):
    """Last line and first reservation of every attempt."""
    last, held = {}, {}
    for raw in (RUNS / name / 'ledger.jsonl').read_text(encoding='utf-8').splitlines()[:lines]:
        x = json.loads(raw)
        last[x['tag']] = x
        if x['state'] == 'reserved':
            held[x['call']] = x['cost']
    return last, held


def workload():
    """For each case, the calls of the finished run in order: name, reservation, charge and seconds. Answers that the first run already had for free stay free."""
    first, held1 = ledger('full')
    second, held2 = ledger('full_v2', RELEASED)
    held, plan = {**held2, **held1}, defaultdict(list)
    for x in second.values():
        if x['state'] != 'ok' or not x.get('case_id') or x['attempt']:
            continue
        free = bool(x.get('reused_from')) and not x['reused_from'].startswith('full/')
        plan[x['case_id']].append((x['call'], 0 if free else held.get(x['call'], .02), x['cost'], x.get('seconds') or 5))
    return plan


class Net:
    """The recorded network. up_again is the second at which name lookups work again, or None."""
    def __init__(self, up_again=None):
        self.start, self.up_again, self.lost, self.lock = time.monotonic(), up_again, False, threading.Lock()
        self.lookups = self.failed = self.sent = self.dropped = 0
        self.calls = {}

    def now(self):
        return (time.monotonic() - self.start) * SPEED

    def look(self):
        with self.lock:
            self.lookups += 1
            down = DOWN <= self.now() and not (self.up_again is not None and self.now() >= self.up_again)
            self.failed += down
        if down:
            raise socket.gaierror(11001, 'getaddrinfo failed')

    def answer(self, data):
        cost, seconds = self.calls[json.loads(data)['messages'][0]]
        begin = self.now()
        with self.lock:
            self.sent += 1
        end = next((t for t in DROPS if begin < t < begin + seconds), begin + seconds)
        time.sleep((end - begin) / SPEED)
        with self.lock:
            lose = end < begin + seconds or not self.lost and begin < LOST <= end
            self.lost |= begin < LOST <= end
            self.dropped += lose
        if lose:
            raise ConnectionResetError()
        return 200, json.dumps(dict(model='m', usage=dict(prompt_tokens=1, completion_tokens=1, cost=cost), choices=[dict(message=dict(content='{"a": 1}'), finish_reason='stop')])).encode()

    def __call__(self, route, data):            # the released client: lookup and request in one step
        self.look()
        return self.answer(data)


class TwoStep:
    def __init__(self, net):
        self.net = net

    def connect(self, policy):
        try:
            self.net.look()
        except OSError as e:
            raise rel.NotSent(type(e).__name__) from e
        net = self.net

        class Line:
            send = staticmethod(lambda route, data: net.answer(data))
            close = staticmethod(lambda: None)
        return Line


def released():
    spec = importlib.util.spec_from_file_location('released_models', RUNS / 'candidate_v3_4/source/agent/models.py')
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    return old


def policy():
    base = rel.Policy()
    return rel.Policy(**{f: getattr(base, f) / SPEED if f.endswith('_s') else getattr(base, f) for f in base.__dataclass_fields__})


def play(which, plan, up_again=None, folder=None):
    """One run, or the same folder resumed. Returns what it cost and what it finished."""
    net, module = Net(up_again), models if which == 'new' else released()
    if folder and up_again == 0:                # a resumed run on a working network
        net.start -= DROPS[-1] * 10 / SPEED
    net.calls = {name: (cost, seconds) for calls in plan.values() for name, _, cost, seconds in calls}
    module.GAP, module.PRICE = {models.GEMINI: 1 / SPEED}, {models.GEMINI: (0, 1)}       # the reservation is passed as a number of output tokens
    path = Path(folder) / 'ledger.jsonl'
    if which == 'new':
        client = models.Client(path, CAP, 'sim', post=TwoStep(net), policy=policy())
    else:
        module.WAIT = 8 / SPEED
        client = module.Client(path, CAP, 'sim', post=net)

    def one(r, reader, c, effort):
        c.begin(r['case_id'])
        gap = []
        for name, reserve, cost, seconds in plan.get(r['case_id'], ()):
            if reserve:
                row = c.call(name, models.GEMINI, dict(BODY, messages=[name]), max_out=reserve * 1e6)
                if row['status'] != 200:
                    gap = [dict(step=name.split('.')[0], kind='service', detail=Outage(row['status']))]
                    break
        return dict(case_id=r['case_id']), dict(incomplete=gap)
    keep = main.one, main.output.check
    main.one, main.output.check = one, lambda *a: []
    try:
        _, traces, _ = main.run('marketing_requests', 'gemini', client, pause=60 / SPEED)
    finally:
        main.one, main.output.check = keep
    minutes = net.now() / 60
    last = list({x['tag']: x for x in map(json.loads, path.read_text(encoding='utf-8').splitlines())}.values())
    lookup = [x for x in last if x.get('error') == 'gaierror']
    other = [x for x in last if x['cost_basis'] == 'reserved' and x not in lookup]
    side = path.with_name('connectivity.jsonl')
    return dict(client=which, complete=sum(not t['incomplete'] for t in traces.values()), of=len(traces), stopped=client.halted, minutes=round(minutes, 1),
                counted_usd=round(client.spent(), 4), confirmed_usd=round(sum(x['cost'] for x in last if x['cost_basis'] == 'reported'), 4),
                held_for_failed_lookups_usd=round(sum(x['cost'] for x in lookup), 4), ledger_rows_for_failed_lookups=len(lookup),
                held_uncertain_usd=round(sum(x['cost'] for x in other), 4), uncertain=len(other), failed_lookups=net.failed, requests_sent=net.sent, dropped=net.dropped,
                answered=sum(x['state'] == 'ok' for x in last), most_answers_to_one_call=max(Counter(x['call'] for x in last if x['state'] == 'ok').values()),
                events=dict(Counter(json.loads(x)['event'] for x in side.read_text(encoding='utf-8').splitlines())) if side.exists() else {})


if __name__ == '__main__':
    plan, prices = workload(), models.PRICE
    print(len(plan), 'cases,', sum(bool(c[1]) for x in plan.values() for c in x), 'paid calls, USD', round(sum(c[2] for x in plan.values() for c in x if c[1]), 4), flush=True)
    out = {}
    for label, which, up in (('network stays down', 'released', None), ('network stays down', 'new', None), ('back after 20 minutes', 'released', DOWN + 1200), ('back after 20 minutes', 'new', DOWN + 1200)):
        with tempfile.TemporaryDirectory() as d:
            out[f'{which}, {label}'] = x = play(which, plan, up, d)
            print(label, json.dumps(x), flush=True)
            if up is None:
                out[f'{which}, {label}, then the same command again'] = y = play(which, plan, 0, d)
                print('resumed', json.dumps(y), flush=True)
    models.PRICE = prices
    OUT.mkdir(exist_ok=True)
    (OUT / 'outage_replay.json').write_text(json.dumps(dict(speed=SPEED, results=out), indent=1), encoding='utf-8', newline='\n')
