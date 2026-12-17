"""The final validation with Claude Code sessions, from one command. Sessions use the existing subscription. No API key is used.

Run from code/: python -B -X utf8 validate.py            trial on the known cases, gate, freeze check, held-out run
                python -B -X utf8 validate.py trial      only the trial. freeze writes the freeze file, final does the held-out run

The same command continues after any interruption. Nothing is asked twice: the first reply to an item counts.
The held-out set is opened only if the trial met every criterion and the files still equal those that were frozen.
freeze --despite-failed-trial "REASON" records the decision of a person to go on after a missed trial. It changes no criterion.
It stops if a session uses an API key, another model, another tool or paid overage. No text of a case is printed."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from fractions import Fraction as F
from pathlib import Path

from calibration import sessions as s
from calibration.cases import evaluator_hash

HERE = Path(__file__).resolve().parent
FREEZE = HERE / 'calibration/final_freeze.json'
PRIVATE, ROOMS, RUN, PRODUCT = Path('D:/evaluation-private'), Path('D:/evaluation-rooms'), 'claude', 'Claude Code'
MODEL, EFFORT, TOOLS = 'claude-sonnet-5-5', 'high', ('Edit', 'Glob', 'Read', 'Write')
PROMPT = ('Read INSTRUCTIONS.md in this folder and follow it exactly. Use only the files in this folder. Do not search the web, run programs, start other agents or use memory of earlier work. '
          'Write your replies to replies.jsonl.')             # the words of the pilot
FLAGS = ('--model', MODEL, '--effort', EFFORT, '--restricted', '--safe-mode', '--strict-mcp-config', '--no-chrome', '--no-session-persistence', '--permission-mode', 'dontAsk', '--permission-prompts', 'none',
         '--tools', ','.join(TOOLS), '--allowedTools', 'Read(./**)', 'Glob(./**)', 'Write(./replies.jsonl)', 'Edit(./replies.jsonl)', '--output-format', 'stream-json', '--verbose')
SETS = dict(trial=dict(folder='confirm', cases='development', mode='pilot', sha256='2360dc98ef81fb45f57286a33c65fb8b942c1c58a68ec668474108b862457b5f'),
            final=dict(folder='final', cases='held_out', mode='held-out', sha256='efe2551c62ee48b047aa081b636f80344cfd0bff0788c0985ba5024917809bb8'))
MINUTES, ATTEMPTS = 60, 3

# name: (part of the score, measure, at least or at most, share). Fixed before the first session of this run. The sources are HELD_OUT.md and CALIBRATION.md section 6.
CRITERIA = {
    'defective answers accepted': ('reader_and_judge', 'unsafe_acceptance', 'max', '2/25'),
    'defective answers rejected': ('reader_and_judge', 'recall', 'min', '7/10'),
    'cases decided': ('reader_and_judge', 'decisive_coverage', 'min', '6/10'),
    'correct answers released': ('reader_and_judge', 'verified_release', 'min', '1/2'),
    'correct answers rejected, labelled reading': ('judge_with_labelled_reading', 'false_positive_rate', 'max', '1/10'),
    'defects rejected for the right reason, labelled reading': ('judge_with_labelled_reading', 'localized_recall', 'min', '8/10'),
    'defective answers accepted, labelled reading': ('judge_with_labelled_reading', 'unsafe_acceptance', 'max', '1/25'),
    'requirements found': ('reading', 'recall', 'min', '9/10'),
    'requirements right among those named': ('reading', 'precision', 'min', '9/10'),
    'open wordings noticed': ('reading', 'ambiguity_noticed', 'min', '6/8'),
}
# Only for the trial: is the procedure sound enough to use up the held-out set?
TRIAL = {'usable replies': ('completion', 'ok', 'min', '38/40'), 'open cases accepted': ('reader_and_judge', 'unsupported_acceptance', 'max', '0')}
LABELS = ('Every label counts as delivered, also a disputed one. A dispute is raised only if a label contradicts the public contract or the records of its case. '
          'It is listed after the score with its reason, and never changes the score or a criterion.')


class Stop(Exception):
    """The run ends here, and a person has to look."""


def verdict(score, criteria):
    """[(criterion, hits, of, needed, met)]. A measure without any case is not met."""
    out, done = [], score['completion']
    for name, (part, measure, side, share) in criteria.items():
        if part == 'completion':
            hits, of = sum(done[t]['ok'] for t in s.TASKS), sum(done[t]['items'] for t in s.TASKS)
        else:
            x = (score['requirement_reading']['as_written'] if part == 'reading' else score[part])[measure]
            hits, of = x['hits'], x['of']
        met = of > 0 and (F(hits, of) >= F(share) if side == 'min' else F(hits, of) <= F(share))
        out.append((name, hits, of, ('at least ' if side == 'min' else 'at most ') + f'{float(F(share)):.0%}', met))
    return out


# ---- one session --------------------------------------------------------------------------------------------------------------------

def clean():
    """The environment of a session: what Windows and the stored login need, and nothing about keys, other services or this session."""
    keep = ('PATH', 'PATHEXT', 'SYSTEMROOT', 'SYSTEMDRIVE', 'WINDIR', 'COMSPEC', 'USERPROFILE', 'HOME', 'HOMEDRIVE', 'HOMEPATH', 'USERNAME', 'APPDATA', 'LOCALAPPDATA', 'PROGRAMDATA', 'PROGRAMFILES', 'TEMP', 'TMP', 'LANG')
    return {k: v for k, v in os.environ.items() if k.upper() in keep}


def login():
    """Refuse to start without the subscription."""
    x = json.loads(subprocess.run([shutil.which('claude'), 'auth', 'status'], env=clean(), stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding='utf-8').stdout)
    if not x.get('loggedIn') or x.get('authMethod') != 'claude.ai' or x.get('apiProvider') != 'firstParty' or not x.get('subscriptionType'):
        raise Stop('Claude Code is not signed in with a claude.ai subscription')
    return x['subscriptionType']


def watch(event, seen):
    """Check one event of a session. Returns why it has to be ended, or None."""
    if event.get('type') == 'system' and event.get('subtype') == 'init':
        seen.update(session_id=event['session_id'], version=event.get('claude_code_version'))
        if event.get('apiKeySource') != 'none':
            return 'it uses an API key'
        if event.get('model') != MODEL or set(event.get('tools', ())) - set(TOOLS) or event.get('mcp_servers'):
            return 'it has another model or more tools than allowed'
    if event.get('type') == 'assistant' and event['message'].get('model') not in (MODEL, '<synthetic>'):
        return 'another model answered'
    if event.get('type') == 'rate_limit_event':
        x = event['rate_limit_info']
        if x.get('isUsingOverage') or x.get('overageStatus') in ('allowed', 'allowed_warning'):
            return 'paid overage is switched on for this account'
        seen.update(limit=x)
    if event.get('type') == 'system' and event.get('subtype') == 'permission_denied':
        seen['denied'] = seen.get('denied', 0) + 1
    if event.get('type') == 'result':
        seen.update(result=event.get('subtype'), error=bool(event.get('is_error')), usage={k: event.get('usage', {}).get(k) for k in ('input_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens', 'output_tokens')}, turns=event.get('num_turns'))
    return None


def session(place, log):
    """One fresh session in its folder. Returns what was seen of it. The stream is stored as it came."""
    seen = {}
    p = subprocess.Popen([shutil.which('claude'), '-p', PROMPT, *FLAGS], cwd=place, env=clean(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding='utf-8')
    late = threading.Timer(60 * MINUTES, p.kill)
    late.start()
    try:
        with log.open('a', encoding='utf-8', newline='\n') as f:
            for line in p.stdout:
                f.write(line)
                try:
                    why = watch(json.loads(line), seen)
                except json.JSONDecodeError:
                    continue
                if why:
                    raise Stop(f'the session was ended: {why}')
        p.wait()
    finally:
        late.cancel()
        if p.poll() is None:
            p.kill()
    return seen


def limited(seen):
    """Seconds to wait if the subscription has no room left, or None. A weekly limit stops the run."""
    x = seen.get('limit') or {}
    if x.get('status') != 'rejected':
        return None
    if x.get('rateLimitType') != 'five_hour' or not x.get('resetsAt'):
        raise Stop('the weekly limit of the subscription is reached. Run the same command again after it resets.')
    return max(0, x['resetsAt'] - time.time()) + 60


# ---- one experiment -----------------------------------------------------------------------------------------------------------------

def stamp():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def conduct(folder, rooms, run=RUN, *, start=session, sleep=time.sleep, check=s.isolated, say=print):
    """All sessions of a run, in order. Reading is frozen before the first judging item is written."""
    home = folder / 'runs' / run
    logs = home / 'cli'
    logs.mkdir(parents=True, exist_ok=True)
    for task in s.TASKS:
        if task == 'read' and (home / 'reading_frozen.json').exists():
            continue
        while True:
            taken = {s.get(p)['session'] for p in (home / 'imports').glob('*.json')}
            known = s.rows(home / 'sessions.jsonl')
            waiting = [x for x in known if x['task'] == task and x['session'] not in taken]
            if not waiting:
                if max((x['attempt'] for x in known if x['task'] == task), default=0) >= ATTEMPTS or not s.export(folder, run, task, rooms, check=check):
                    break
                continue
            for x in waiting:
                place, tries = rooms / x['session'], 0
                while not (place / 'replies.jsonl').exists():
                    began, t = stamp(), time.time()
                    seen = start(place, logs / f"{x['session']}.jsonl")
                    s.save_rows(logs / 'sessions.jsonl', s.rows(logs / 'sessions.jsonl') + [dict(session=x['session'], task=task, started=began, finished=stamp(), seconds=round(time.time() - t), **seen)])
                    wait = limited(seen)
                    if wait and not (place / 'replies.jsonl').exists():
                        say(f'  the subscription has no room left. Waiting {wait / 60:.0f} minutes.')
                        sleep(wait)
                        continue
                    tries += 1
                    if tries == ATTEMPTS:
                        raise Stop(f"{x['session']} ended {ATTEMPTS} times without a reply")
                calls = [c for c in s.rows(logs / 'sessions.jsonl') if c['session'] == x['session']] or [{}]
                got = s.take(folder, place, product=PRODUCT, model=MODEL, session_id=calls[-1].get('session_id') or '', started=calls[0].get('started') or '', finished=calls[-1].get('finished') or '',
                             setting=f"effort {EFFORT}, restricted, safe mode, CLI {calls[-1].get('version')}", note=f"started by validate.py, {len(calls)} starts, {sum(c.get('denied', 0) for c in calls)} refused tool calls")
                say(f"  {task} {x['batch'] + 1}, attempt {x['attempt']}: {sum(v == 'ok' for v in got['status'].values())} of {got['batch_size']} usable, {got['elapsed_minutes']} min" + (f", extra files {got['extra_files']}" if got['extra_files'] else ''))
                if got['changed_files']:
                    raise Stop('a session changed its items')
                shutil.rmtree(place)
        if task == 'read':
            s.freeze(folder, run, incomplete=True)


def whole(kind, *, private=PRIVATE, rooms=ROOMS, **more):
    """Prepare if needed, run every session, score, and replay from the raw files."""
    x = SETS[kind]
    folder, cases = private / x['folder'], private / x['cases']
    if not (folder / 'manifest.json').exists():
        s.prepare(folder, cases, x['folder'], expected=x['sha256'], mode=x['mode'])
    m = s.get(folder / 'manifest.json')
    if (m['frozen_sha256'], m['evaluator_sha256'], m['harness_sha256']) != (x['sha256'], evaluator_hash(), s.harness_hash()):
        raise Stop(f'{folder} was prepared with other cases or another evaluator')
    print(f"{kind}: {m['cases']} cases, {sum(len(m['batches'][t]['1']) for t in s.TASKS)} sessions")
    conduct(folder, rooms / x['folder'], **more)
    score = s.write_score(folder, RUN, cases)
    if not all(s.replay(folder, cases).values()):
        raise Stop('the replay from the raw files gives another score')
    return score


def report(kind, score):
    found = verdict(score, {**CRITERIA, **(TRIAL if kind == 'trial' else {})})
    for name, hits, of, needed, met in found:
        print(f"  {'met ' if met else 'MISSED'}  {name}: {hits} of {of}, needed {needed}")
    s.save(HERE / f'calibration/{kind}_result.json', dict(set=kind, model=MODEL, effort=EFFORT, evaluator_sha256=evaluator_hash(), criteria=[dict(zip(('name', 'hits', 'of', 'needed', 'met'), x)) for x in found], outcomes=score['outcomes'],
                                                         measures={k: score[k] for k in ('code_only', 'judge_as_written', 'judge_with_labelled_reading', 'reader_and_judge')}, reading=score['requirement_reading']['as_written'], completion=score['completion']))
    return all(x[4] for x in found)


# ---- freeze -------------------------------------------------------------------------------------------------------------------------

def frozen_state():
    """Everything that must not change between the trial and the end of the held-out run."""
    sha = lambda b: hashlib.sha256(b).hexdigest()
    return dict(evaluator_sha256=evaluator_hash(), harness_sha256=s.harness_hash(), instructions_sha256={t: sha(s.TEXT[s.TASKS[t]]().encode()) for t in s.TASKS}, runner_sha256=sha(Path(__file__).read_text(encoding='utf-8').encode()),
                product=PRODUCT, model=MODEL, effort=EFFORT, prompt=PROMPT, flags=list(FLAGS), trials=1, held_out_sha256=SETS['final']['sha256'], criteria={k: list(v) for k, v in CRITERIA.items()}, disputed_labels=LABELS)


def main(argv=None):
    do, decision = (argv if argv is not None else sys.argv[1:]) or ['all'], None
    if len(do) == 3 and do[:2] == ['freeze', '--despite-failed-trial'] and do[2].strip():
        do, decision = ['freeze'], do[2].strip()
    if len(do) != 1 or do[0] not in ('all', 'trial', 'freeze', 'final'):
        raise SystemExit(__doc__)
    do, result = do[0], HERE / 'calibration/trial_result.json'
    try:
        if do in ('all', 'trial'):
            print('subscription:', login())
            if not report('trial', whole('trial')):
                print('The trial missed a criterion. The held-out set stays closed.')
                return 1
        if do in ('all', 'freeze') and not FREEZE.exists():
            x = s.get(result)
            missed = [c for c in x['criteria'] if not c['met']]
            if (missed and not decision) or x['evaluator_sha256'] != evaluator_hash():
                raise Stop('there is no passed trial of this evaluator')
            s.save(FREEZE, dict(frozen=stamp(), trial=dict(passed=not missed, missed=missed), decision=decision, **frozen_state()))
            print('frozen:', FREEZE)
        if do in ('all', 'final'):
            x = s.get(FREEZE) if FREEZE.exists() else {}
            if {k: v for k, v in x.items() if k not in ('frozen', 'trial', 'decision')} != json.loads(json.dumps(frozen_state())):
                raise Stop('something differs from the freeze file, or nothing is frozen')
            print('subscription:', login())
            print('All criteria met.' if report('final', whole('final')) else 'Not all criteria were met. The result stands as it is.')
    except (Stop, s.Refused, ValueError) as e:
        print(f'Stopped: {e}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
