"""The Gemini 3.8 Flash run of the calibration pilot, by direct API calls. Run from code/:

  python -B -X utf8 flash_pilot.py --free-tier-confirmed

It uses the sessions, checks and scores of calibration.sessions unchanged. One session is one request. The same command continues after a stop.
Only INSTRUCTIONS.md and the items of a session are sent. Labels are read on this computer, after the last reply is stored."""
import argparse
import http.client
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from calibration import sessions as s

MODEL = 'gemini-3.8-flash'
URL = f'https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent'
CONFIG = dict(maxOutputTokens=65536, thinkingConfig=dict(thinkingLevel='HIGH'))
FROZEN = '2360dc98ef81fb45f57286a33c65fb8b942c1c58a68ec668474108b862457b5f'       # the development set. No other set is accepted.
RUN = 'flash'
TRIES, ROUNDS = 4, 2                # requests for one session, and sessions for one group of items: the second asks only for items without a reply
WAIT, LONGEST, TIMEOUT = 20, 120, 900       # seconds
PROMPT = """Follow INSTRUCTIONS.md exactly. It and all item files are given below. This is a direct API call: you cannot open or write files. Instead of writing replies.jsonl, give its content as your answer: one JSON object per line, one line per item, no other text and no closing remark.
"""


class Stop(Exception):
    """The run cannot go on now. Everything received so far is stored."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None         # the key must not travel to another address


def post(body, key):
    """(HTTP status, raw answer). Raises OSError if there is no answer at all."""
    request = urllib.request.Request(URL, data=body, headers={'Content-Type': 'application/json', 'x-goog-api-key': key}, method='POST')
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=TIMEOUT) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def parsed(raw):
    try:
        x = json.loads(raw)
    except ValueError:
        return {}
    return x if isinstance(x, dict) else {}


def prompt(place, session):
    """The text of one session, only from files the harness wrote and nobody changed."""
    if s.contents(place) != session['files']:
        raise Stop(f'{place} is not as it was exported')
    return PROMPT + ''.join(f'\n===== {n} =====\n{(place / n).read_text(encoding="utf-8")}' for n in sorted(session['files']))


def answer(x):
    """(text, finish reason) as the model gave it. Thoughts are no part of the answer."""
    first = (x.get('candidates') or [{}])[0]
    parts = (first.get('content') or {}).get('parts') or []
    return ''.join(p.get('text', '') for p in parts if not p.get('thought')), first.get('finishReason') or (x.get('promptFeedback') or {}).get('blockReason')


def refusal(status, raw):
    """(must the run stop, seconds to wait as the API asks) for an answer without a reply."""
    error = parsed(raw).get('error') or {}
    details = [d for d in error.get('details') or [] if isinstance(d, dict)]
    quotas = [str(v.get('quotaId') or '') for d in details for v in d.get('violations') or []]
    delay = next((float(str(d['retryDelay']).rstrip('s')) for d in details if d.get('retryDelay')), None)
    message = f"HTTP {status} {error.get('status', '')}: {str(error.get('message', ''))[:300]}"
    if status == 429 and any(quotas) and not any('freetier' in q.lower() for q in quotas):
        raise Stop(f'The quota named by the API is not a free-tier quota. Check the billing of this key. {message}')
    if status == 429 and any('perday' in q.lower() for q in quotas):
        raise Stop(f'The daily quota is used up. It resets at midnight Pacific time. Run the same command again after that. {message}')
    if status not in (408, 429) and status < 500 and status != 200:
        raise Stop(message)
    if delay and delay > LONGEST:
        raise Stop(f'The API asks to wait {delay:.0f} seconds. Run the same command again later. {message}')
    return delay


def ask(home, session, body, key, send, sleep):
    """The stored answer to a session, or a new one. Every try is recorded, and the raw answer is written before anything reads it."""
    log, folder = home / 'api' / 'calls.jsonl', home / 'api'
    for x in s.rows(log):
        if x['session'] == session and x['answered']:
            return x, (folder / x['response_file']).read_bytes()
    for n in range(1, TRIES + 1):
        calls = s.rows(log)
        started, clock, status, raw, error = s.now(), time.monotonic(), None, b'', None
        try:
            status, raw = send(body, key)
        except (OSError, http.client.HTTPException) as e:          # no connection, no answer in time, or an answer that breaks off
            error = f'{type(e).__name__}: {e}'
        raw, error = raw.replace(key.encode(), b'[key removed]'), error and error.replace(key, '[key removed]')
        x, name = parsed(raw), f'{len(calls) + 1:03}_{session}.json'
        row = dict(
            session=session, n=n, url=URL, model=MODEL, config=CONFIG, request_sha256=s.sha(body), started=started, finished=s.now(), seconds=round(time.monotonic() - clock, 1), http_status=status, error=error or x.get('error'),
            answered=status == 200 and ('candidates' in x or 'promptFeedback' in x), response_file=name, response_sha256=s.sha(raw), model_version=x.get('modelVersion'), response_id=x.get('responseId'), finish_reason=answer(x)[1], usage=x.get('usageMetadata'))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(raw)
        s.save_rows(log, [*calls, row])
        if row['answered']:
            return row, raw
        delay = refusal(status, raw) if status else None
        print(f'  try {n} of {TRIES}: {error or f"HTTP {status}"}')
        if n < TRIES:
            sleep(max(delay or 0, WAIT * 2 ** (n - 1)) + random.uniform(0, 3))
    raise Stop(f'No answer after {TRIES} tries. Run the same command again later.')


def one(folder, place, session, key, send, sleep):
    home = folder / 'runs' / RUN
    body = json.dumps(dict(contents=[dict(role='user', parts=[dict(text=prompt(place, session))])], generationConfig=CONFIG), ensure_ascii=False).encode()
    row, raw = ask(home, session['session'], body, key, send, sleep)
    if not str(row['model_version'] or MODEL).startswith(MODEL):
        raise Stop(f"The API answered with {row['model_version']} instead of {MODEL}. Nothing was imported.")
    (place / 'replies.jsonl').write_bytes(answer(parsed(raw))[0].encode('utf-8', 'surrogatepass'))
    x = s.take(folder, place, product='Gemini API', model=MODEL, session_id=row['response_id'] or '', started=row['started'], finished=row['finished'], setting=json.dumps(CONFIG),
               note=f"Direct API call, no manual step. Reported version: {row['model_version']}. Finish reason: {row['finish_reason']}. The user confirmed the free tier.")
    x.update(tokens=row['usage'] or 'not reported', temperature='not set', api_response=row['response_file'])      # the harness writes fixed words for interactive sessions here
    s.save(home / 'imports' / f"{x['n']:03}.json", x)
    odd = {k: x[k] for k in ('problems', 'duplicates', 'unknown', 'broken', 'remarks') if x[k]}
    print(f"{x['session']}: {x['task']}, {x['completion']}, {sum(v == 'ok' for v in x['status'].values())} of {x['batch_size']} usable, {row['seconds']} s, finish reason {row['finish_reason']}", odd or '')


def run(folder, rooms, cases, key, *, send=post, sleep=time.sleep, check=s.isolated, frozen=FROZEN):
    folder, m = s.opened(folder)
    if m['frozen_sha256'] != frozen or m['mode'] == 'held-out':
        raise Stop('this is not the experiment with the 20 development cases')
    if s.evaluator_hash() != m['evaluator_sha256'] or s.harness_hash() != m['harness_sha256']:
        raise Stop('the evaluator or the harness has changed since the pilot was prepared')
    s.cases_from(cases, frozen, m['limit'])        # fails now and not after the last request, if the cases are not there
    home, rooms = folder / 'runs' / RUN, Path(rooms)
    for task in s.TASKS:
        if task == 'judge' and not (home / 'reading_frozen.json').exists():
            s.freeze(folder, RUN, incomplete=True)
        while True:
            log, taken = [x for x in s.rows(home / 'sessions.jsonl') if x['task'] == task], {s.get(p)['session'] for p in (home / 'imports').glob('*.json')}
            waiting = [x for x in log if x['session'] not in taken]
            for x in waiting:
                one(folder, rooms / x['session'], x, key, send, sleep)
            if waiting:
                continue
            closed = task == 'read' and (home / 'reading_frozen.json').exists()
            if closed or len(s.answered(folder, RUN, task)) == m['cases'] or max((x['attempt'] for x in log), default=0) >= ROUNDS:
                break
            s.export(folder, RUN, task, rooms, check=check)
    calls = s.rows(home / 'api' / 'calls.jsonl')
    total = lambda k: sum((x['usage'] or {}).get(k) or 0 for x in calls)
    print(f"\n{len(calls)} requests, {sum(x['seconds'] for x in calls):.0f} s, tokens: {total('promptTokenCount')} prompt, {total('thoughtsTokenCount')} thinking, {total('candidatesTokenCount')} answer\n")
    x = s.write_score(folder, RUN, cases)
    print('\n'.join(s.lines(x)))
    return x


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--free-tier-confirmed', action='store_true', help='you have checked that the project of this key has no billing')
    p.add_argument('--experiment', default='D:/evaluation-private/pilot')
    p.add_argument('--rooms', default='D:/evaluation-rooms/pilot-flash')
    p.add_argument('--cases', default='D:/evaluation-private/development')
    a = p.parse_args(argv)
    key = os.environ.get('GEMINI_API_KEY', '').strip()
    try:
        if not a.free_tier_confirmed:
            raise Stop('check first that the project of this key has no billing, then add --free-tier-confirmed')
        if not key:
            raise Stop('GEMINI_API_KEY is not set in this window')
        run(a.experiment, a.rooms, a.cases, key)
    except (Stop, s.Refused, OSError, ValueError) as e:
        print(f'Stopped: {e}'.replace(key or '\0', '[key removed]'), file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
