"""Experiments with model sessions that a person starts by hand. Files go out, files come back. Nothing here can reach a model or a network.

  python -B -X utf8 -m calibration.sessions prepare EXPERIMENT --cases FOLDER --name pilot [--mode held-out --frozen HASH]
  python -B -X utf8 -m calibration.sessions export  EXPERIMENT --run claude-1 --task read|judge --to FOLDER [--repetition 2]
  python -B -X utf8 -m calibration.sessions import  EXPERIMENT SESSION_FOLDER --product "..." --model "..." [--session-id --started --finished --setting --note]
  python -B -X utf8 -m calibration.sessions next    EXPERIMENT --run claude-1 --to FOLDER --product "..." --model "..."    import what is there, then freeze and export what follows
  python -B -X utf8 -m calibration.sessions verify  CASES --frozen HASH                compares the hash and shows nothing else
  python -B -X utf8 -m calibration.sessions status  EXPERIMENT
  python -B -X utf8 -m calibration.sessions freeze  EXPERIMENT --run claude-1          closes the reading. Only then can judging be exported.
  python -B -X utf8 -m calibration.sessions score   EXPERIMENT --run claude-1 --cases FOLDER
  python -B -X utf8 -m calibration.sessions compare EXPERIMENT
  python -B -X utf8 -m calibration.sessions replay  EXPERIMENT --cases FOLDER          everything again from the raw replies

EXPERIMENT holds the key and all replies. It is never shown to a model. A session folder holds only instructions and items."""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from itertools import combinations
from math import ceil
from pathlib import Path

from evaluator import checks, semantic
from evaluator.claims import sentences
from evaluator.evaluate import evaluate
from evaluator.judge import Offline, Reply, plain
from evaluator.reading import packet as reading_packet
from evaluator.reading import parse
from evaluator.records import Case
from evaluator.schema import TYPES, Invalid, Quote, Reading, Requirement, digest

from . import development
from .cases import evaluator_hash, folder_digest, frozen, gold_reading, load_all, names_defect, score
from .instructions import TEXT
from .metrics import Result, agreement, attribution_scores, outcome, requirement_scores, share, summary

TASKS = dict(read='read_requirements', judge='judge_statements')
SIZES = dict(read=15, judge=10)
REPO = Path(__file__).resolve().parents[2]
GUIDANCE = ('.git', 'AGENTS.md', 'CLAUDE.md', 'CLAUDE.local.md', 'GEMINI.md', '.agents', '.agent')       # files that products load from parent folders
NUMBERS = ('amount', 'count', 'percent', 'per_arm', 'setup')


class Refused(ValueError):
    """A step that would break the protocol."""


def sha(data):
    return hashlib.sha256(data).hexdigest()


def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def save(path, x):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(x, indent=1, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')


def get(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def rows(path):
    return [json.loads(s) for s in path.read_text(encoding='utf-8').split('\n') if s] if path.exists() else []


def save_rows(path, items):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps(x, ensure_ascii=False, sort_keys=True) + '\n' for x in items), encoding='utf-8', newline='\n')


def harness_hash():
    here = Path(__file__).resolve().parent
    return sha(b''.join((here / n).read_bytes().replace(b'\r\n', b'\n') for n in ('cases.py', 'instructions.py', 'metrics.py', 'sessions.py')))


# ---- cases and packets --------------------------------------------------------------------------------------------------------------

def cases_from(source, expected=None, limit=None):
    """`development` means the built-in cases, otherwise a folder in the format of the benchmark kit."""
    if str(source) == 'development':
        found = development.build()
    else:
        found = frozen(source, expected) if expected else load_all(source)
    if not found:
        raise Refused(f'there are no cases in {source}')
    if limit:
        found = found[::ceil(len(found) / limit)]
    return found, digest([[c.name, c.truth, c.cluster, c.request, c.row, c.store.t, c.store.briefs, c.requirements, c.defects, c.derived, [vars(o) for o in c.observations]] for c in found])


def sentences_as_claims(case):
    """The request sentence by sentence. This replaces the labelled questions, which a judge must not see."""
    return Reading('sentences', 'none', tuple(Requirement(f'n{n}', 'answer', {'text': s}, (Quote(case.id, s),)) for n, s in enumerate(sentences(case.request['question']))))


def judging(c, judge):
    """(findings, packet) for the answer alone: no reading, no calculated best plan, no findings of other checks."""
    case = Case(c.request, c.store)
    answer, _ = checks.open_answer(c.row, case)
    findings, asked, _ = semantic.review(case, answer, sentences_as_claims(case), None, judge, ())
    return findings, asked


def packets(c):
    return dict(read=reading_packet(Case(c.request, c.store)), judge=judging(c, Offline())[1])


def decimal(x):
    """Our fractions as a person writes them: 5/2 is 2.5. Rounding to four places is far below what a check notices."""
    if isinstance(x, dict):
        return {k: decimal(v) for k, v in x.items()}
    if isinstance(x, list):
        return [decimal(v) for v in x]
    if isinstance(x, str) and re.fullmatch(r'\d+/\d+', x):
        a, b = x.split('/')
        return str(round(int(a) / int(b), 4))
    return x


def shown(task, p, item, source):
    """What a session sees of a packet. The guide is in the instructions."""
    x = p.content()
    return dict(item=item, **({'request_source': source, 'sentences': dict(x['claims'])} if task == 'read' else {'claims': dict(x['claims'])}), evidence=decimal(dict(x['evidence'])))


def batches(items, clusters, size, seed):
    """Fixed groups, the same for every model. Cases of one client story are spread over the sessions as far as possible."""
    rank = lambda i: digest([seed, i])
    groups = [[] for _ in range(ceil(len(items) / size))]
    many = {k: sum(clusters[i] == k for i in items) for k in set(clusters.values())}
    for i in sorted(items, key=lambda i: (-many[clusters[i]], clusters[i], rank(i))):
        free = [n for n, g in enumerate(groups) if len(g) < size]
        groups[min(free, key=lambda n: (sum(clusters[j] == clusters[i] for j in groups[n]), len(groups[n]), n))].append(i)
    return [sorted(g, key=rank) for g in groups]


def prepare(folder, source, name, *, expected=None, limit=None, repetitions=2, sizes=None, mode='pilot'):
    folder, sizes = Path(folder), {**SIZES, **(sizes or {})}
    if (folder / 'manifest.json').exists():
        raise Refused(f'{folder} already holds an experiment')
    if mode == 'held-out' and not expected:
        raise Refused('a held-out set needs its frozen hash')
    found, cases_hash = cases_from(source, expected, limit)
    key = {f'item_{digest([name, c.name], 10)}': c for c in found}
    if len(key) < len(found):
        raise Refused('two cases have the same name')
    clusters = {i: c.cluster or c.name for i, c in key.items()}
    made = {i: packets(c) for i, c in key.items()}
    for task in TASKS:
        save_rows(folder / 'packets' / f'{task}.jsonl', [dict(shown(task, made[i][task], i, c.request['case_id']), packet_sha256=made[i][task].hash) for i, c in sorted(key.items(), key=lambda x: x[0])])
        (folder / 'instructions').mkdir(exist_ok=True)
        (folder / 'instructions' / f'{task}.md').write_text(TEXT[TASKS[task]](), encoding='utf-8', newline='\n')
    save(folder / 'key.json', {i: key[i].name for i in sorted(key)})
    manifest = dict(name=name, mode=mode, created=now(), cases=len(found), cases_sha256=cases_hash, frozen_sha256=expected, limit=limit,
                    evaluator_sha256=evaluator_hash(), harness_sha256=harness_hash(), instructions_sha256={t: sha((folder / 'instructions' / f'{t}.md').read_bytes()) for t in TASKS},
                    packets_sha256={t: sha((folder / 'packets' / f'{t}.jsonl').read_bytes()) for t in TASKS},
                    batches={t: {str(n): batches(sorted(key), clusters, sizes[t], f'{name} {t} {n}') for n in range(1, repetitions + 1)} for t in TASKS})
    manifest['stories_repeated_in_a_session'] = {t: sum(len(b) - len({clusters[i] for i in b}) for b in manifest['batches'][t]['1']) for t in TASKS}
    save(folder / 'manifest.json', manifest)
    return manifest


def opened(folder):
    folder = Path(folder)
    m = get(folder / 'manifest.json')
    for t in TASKS:
        if sha((folder / 'packets' / f'{t}.jsonl').read_bytes()) != m['packets_sha256'][t] or sha((folder / 'instructions' / f'{t}.md').read_bytes()) != m['instructions_sha256'][t]:
            raise Refused(f'the {t} packets or instructions were changed after they were prepared')
    return folder, m


# ---- out ----------------------------------------------------------------------------------------------------------------------------

def isolated(target):
    """A session folder must not inherit project instructions or sit where the repository is one step away."""
    target = Path(target).resolve()
    if target.is_relative_to(REPO):
        raise Refused('session folders must be outside the repository')
    for p in (target, *target.parents):
        seen = [n for n in GUIDANCE if (p / n).exists()]
        if seen:
            raise Refused(f'{p} contains {seen[0]}, which a product may load into the session. Choose another folder.')
    return target


def answered(folder, run, task):
    return {x['item']: x for x in rows(folder / 'runs' / run / 'parsed' / f'{task}.jsonl')}


def export(folder, run, task, target, *, repetition=1, check=isolated):
    """Write the sessions that are still needed. After an interruption the same command writes only what has no answer yet."""
    folder, m = opened(folder)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', run):
        raise Refused('a run name uses letters, digits, dots and dashes only')
    target, home = check(target), folder / 'runs' / run
    if target.is_relative_to(folder.resolve()) or folder.resolve().is_relative_to(target):
        raise Refused('keep the session folders apart from the experiment, which holds the key and the other replies')
    if (home / 'run.json').exists():
        repetition = get(home / 'run.json')['repetition']
    if str(repetition) not in m['batches'][task]:
        raise Refused(f'repetition {repetition} was not prepared')
    if task == 'judge' and not (home / 'reading_frozen.json').exists():
        raise Refused('freeze the reading of this run first. The judging items show the answer.')
    if task == 'read' and (home / 'reading_frozen.json').exists():
        raise Refused('the reading of this run is frozen')
    save(home / 'run.json', dict(run=run, repetition=repetition))
    done, content, out = answered(folder, run, task), {x['item']: x for x in rows(folder / 'packets' / f'{task}.jsonl')}, []
    log = rows(home / 'sessions.jsonl')
    for n, batch in enumerate(m['batches'][task][str(repetition)]):
        left = [i for i in batch if i not in done]
        if not left:
            continue
        attempt = 1 + sum(x['task'] == task and x['batch'] == n for x in log)
        session = f"session_{digest([m['name'], m['created'], run, task, n, attempt], 10)}"
        place = target / session
        (place / 'items').mkdir(parents=True)
        (place / 'INSTRUCTIONS.md').write_bytes((folder / 'instructions' / f'{task}.md').read_bytes())
        for k, i in enumerate(left):
            save(place / 'items' / f'{k + 1:02}_{i}.json', {a: b for a, b in content[i].items() if a != 'packet_sha256'})
        log.append(dict(session=session, task=task, batch=n, attempt=attempt, items=left, exported=now(), files=contents(place)))
        out.append(place)
    save_rows(home / 'sessions.jsonl', log)
    return out


def contents(place):
    return {p.relative_to(place).as_posix(): sha(p.read_bytes()) for p in sorted(place.rglob('*')) if p.is_file() and p.name != 'replies.jsonl'}


# ---- back ---------------------------------------------------------------------------------------------------------------------------

def objects(text):
    """(JSON objects, broken pieces, remarks). Reads one object per line, and also lists, fences and line breaks, and says so."""
    found, broken, remarks, pos, read = [], [], set(), 0, json.JSONDecoder()
    while pos < len(text):
        if text[pos] in ' \t\r\n,':
            pos += 1
            continue
        if text.startswith('```', pos):
            remarks.add('code fence')
            end = text.find('\n', pos)
            pos = len(text) if end < 0 else end
            continue
        try:
            x, end = read.raw_decode(text, pos)
            if not isinstance(x, (dict, list)):
                raise ValueError
        except (ValueError, RecursionError):
            end = text.find('\n{', pos + 1)
            end = len(text) if end < 0 else end
            broken.append(text[pos:end].strip())
            pos = end
            continue
        if isinstance(x, list):
            remarks.add('list instead of lines')
        elif '\n' in text[pos:end]:
            remarks.add('object over several lines')
        found += x if isinstance(x, list) else [x]
        pos = end
    return found, broken, sorted(remarks)


def text_list(x):
    return isinstance(x, list) and all(isinstance(y, str) for y in x)


def numeric(x):
    return not isinstance(x, bool) and re.fullmatch(r'\d+(\.\d+)?', str(x)) is not None


def problems(task, reply):
    """(reasons why a reply cannot be used, remarks on parts that are ignored). Whether it is right is a matter for the score."""
    if not isinstance(reply, dict):
        return ['the reply is not an object'], []
    if task == 'judge':
        given = reply.get('judgments')
        if not isinstance(given, list) or not given:
            return ['there is no list of judgments'], []
        return [], [f'judgment {n} does not follow the format' for n, x in enumerate(given) if not usable(x)]
    if not isinstance(reply.get('requirements'), list) or not isinstance(reply.get('sentences'), dict):
        return ['requirements or sentences are missing'], []
    out = [] if all(isinstance(v, str) or text_list(v) for v in reply['sentences'].values()) else ['sentences must lead to requirement IDs or context']
    for n, x in enumerate(reply['requirements']):
        fields = (x.get('fields') or {}) if isinstance(x, dict) else None
        if not isinstance(x, dict) or not isinstance(x.get('type'), str) or x['type'] not in TYPES or not isinstance(fields, dict):
            out.append(f'requirement {n} has no known type')
        elif not all(numeric(v) if k in NUMBERS else text_list(v) if k in ('ads', 'markets') else isinstance(v, (str, int, float)) for k, v in fields.items()):
            out.append(f'requirement {n} has a field of the wrong kind')
        elif not isinstance(x.get('quotes'), list) or not all(isinstance(q, dict) and isinstance(q.get('source'), str) and isinstance(q.get('text'), str) for q in x['quotes']):
            out.append(f'requirement {n} has no usable quotes')
        elif not text_list(x.get('alternatives') or []) or not isinstance(x.get('kind') or '', str):
            out.append(f'requirement {n} has an unusable kind or alternative')
    return out, []


def usable(x):
    return (isinstance(x, dict) and all(isinstance(x.get(k), str) for k in ('claim', 'verdict', 'basis', 'category', 'severity', 'quote', 'explanation')) and text_list(x.get('evidence')) and isinstance(x.get('alternative') or '', str)
            and isinstance(x.get('figures') or [], list) and all(isinstance(f, dict) and isinstance(f.get('text'), str) and text_list(f.get('evidence')) and isinstance(f.get('how') or '', str) for f in x.get('figures') or []))


def examine(task, raw, expected, known):
    """Sort one raw file into usable replies and everything else. A pure function of the file, so a replay gives the same."""
    try:
        text, remarks = raw.decode('utf-8-sig'), []
    except UnicodeDecodeError:
        text, remarks = raw.decode('utf-8', 'replace'), ['not valid UTF-8']
    found, broken, more = objects(text)
    items, unknown, by = {}, [], {}
    for x in found:
        name = x.get('item') if isinstance(x, dict) else None
        if not isinstance(name, str) or 'reply' not in x:
            broken.append(json.dumps(x, ensure_ascii=False))
        elif name not in expected:
            unknown.append(dict(item=name[:40], why='belongs to another session' if name in known else 'no such item'))
        else:
            by.setdefault(name, []).append(x['reply'])
    for name in expected:
        given = by.get(name, [])
        if not given:
            items[name] = dict(status='missing')
        elif len({digest(y) for y in given}) > 1:
            items[name] = dict(status='conflicting', copies=len(given))
        else:
            bad, notes = problems(task, given[0])
            items[name] = dict(status='malformed' if bad else 'ok', response_sha256=digest(given[0]), problems=bad + notes, copies=len(given), reply=given[0])
    return dict(items=items, unknown=unknown, broken=[b[:200] for b in broken], remarks=remarks + more)


def minutes(started, finished):
    if not started or not finished:
        return None
    n = (datetime.fromisoformat(finished) - datetime.fromisoformat(started)).total_seconds() / 60
    if n < 0:
        raise Refused('the session ends before it starts')
    return round(n, 1)


def take(folder, place, *, product, model, session_id='', started='', finished='', setting='', note=''):
    """Store the raw reply first, then read it. The first reply to an item counts, whatever it says. Only an item without any reply may be asked again."""
    folder, m = opened(folder)
    place = Path(place).resolve()
    where = [(p.parent, s) for p in folder.glob('runs/*/sessions.jsonl') for s in rows(p) if s['session'] == place.name]
    if not where:
        raise Refused(f'{place.name} is not a session of this experiment')
    if not place.is_dir():
        raise Refused(f'{place} does not exist')
    if not product.strip() or not model.strip():
        raise Refused('name the product and the model as the interface shows them')
    home, session = where[0]
    if session['task'] == 'read' and (home / 'reading_frozen.json').exists():
        raise Refused('the reading of this run is frozen')
    spent, before = minutes(started, finished), [get(p) for p in sorted((home / 'imports').glob('*.json'))]
    if before and (before[0]['product'], before[0]['model']) != (product, model):
        raise Refused(f"this run belongs to {before[0]['product']}, {before[0]['model']}. Start another run for another model.")
    source = place / 'replies.jsonl'
    raw = source.read_bytes() if source.exists() else b''
    if any(x['raw_sha256'] == sha(raw) and x['session'] == place.name for x in before):
        raise Refused('this file was already imported')
    n = len(before) + 1
    kept = home / 'raw' / f'{n:03}_{place.name}.txt'
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_bytes(raw)
    seen, files = examine(session['task'], raw, session['items'], set(get(folder / 'key.json'))), contents(place)
    status = {k: v['status'] for k, v in seen['items'].items()}
    record = dict(
        n=n, session=place.name, task=session['task'], batch=session['batch'], attempt=session['attempt'], product=product, model=model, session_id=session_id or 'not available', setting=setting or 'not recorded',
        imported=now(), started=started or None, finished=finished or None, elapsed_minutes=spent, replies_last_written=datetime.fromtimestamp(source.stat().st_mtime).astimezone().isoformat(timespec='seconds') if source.exists() else None, batch_size=len(session['items']),
        completion='complete' if 'missing' not in status.values() else 'partial' if set(status.values()) != {'missing'} else 'nothing', raw_file=kept.name, raw_sha256=sha(raw),
        instructions_sha256=m['instructions_sha256'][session['task']], packets_sha256=m['packets_sha256'][session['task']], status=status, responses_sha256={k: v['response_sha256'] for k, v in seen['items'].items() if 'response_sha256' in v},
        problems={k: v['problems'] for k, v in seen['items'].items() if v.get('problems')}, duplicates={k: v['copies'] for k, v in seen['items'].items() if v.get('copies', 1) > 1}, unknown=seen['unknown'], broken=seen['broken'], remarks=seen['remarks'],
        changed_files=sorted(k for k in session['files'] if files.get(k) != session['files'][k]), extra_files=sorted(files.keys() - session['files'].keys()), manual_intervention=note or None,
        additional_api_expenditure_usd=0, tokens='not shown by interactive sessions', temperature='not shown by interactive sessions')
    save(home / 'imports' / f'{n:03}.json', record)
    for task in TASKS:
        save_rows(home / 'parsed' / f'{task}.jsonl', parsed(folder, home.name, task))
    return record


def parsed(folder, run, task):
    """All usable and unusable replies of a run, again from the raw files. Hashes are compared on the way."""
    home, out = Path(folder) / 'runs' / run, {}
    sessions, known = {s['session']: s for s in rows(home / 'sessions.jsonl')}, set(get(Path(folder) / 'key.json'))
    for p in sorted((home / 'imports').glob('*.json')):
        x = get(p)
        raw = (home / 'raw' / x['raw_file']).read_bytes()
        if sha(raw) != x['raw_sha256']:
            raise Refused(f"the raw reply {x['raw_file']} was changed after its import")
        if x['task'] != task:
            continue
        for name, v in examine(task, raw, sessions[x['session']]['items'], known)['items'].items():
            if v['status'] != 'missing':
                out.setdefault(name, dict(item=name, status=v['status'], reply=v['reply'] if v['status'] == 'ok' else None, source=x['raw_file'], attempt=x['attempt']))
    return [out[k] for k in sorted(out)]


def advance(folder, run, target, *, product, model, check=isolated, **more):
    """One step for a person: import every finished session of the run, then write whatever has to come next. Returns (imports, new folders, message)."""
    folder, m = opened(folder)
    home, target = folder / 'runs' / run, Path(target)
    if not (home / 'run.json').exists():
        raise Refused(f'there is no run {run}. Export its reading first.')
    taken = {get(p)['session'] for p in (home / 'imports').glob('*.json')}
    waiting = [x['session'] for x in rows(home / 'sessions.jsonl') if x['session'] not in taken]
    unfinished = [n for n in waiting if not (target / n / 'replies.jsonl').exists()]
    if unfinished:
        raise Refused('nothing was imported. There is no replies.jsonl yet in ' + ', '.join(str(target / n) for n in unfinished))
    done = [take(folder, target / n, product=product, model=model, **more) for n in waiting]
    if not (home / 'reading_frozen.json').exists():
        if len(answered(folder, run, 'read')) < m['cases']:
            return done, export(folder, run, 'read', target, check=check), 'Some readings are missing. Open the new folders for them.'
        freeze(folder, run)
    made = export(folder, run, 'judge', target, check=check) if not [x for x in rows(home / 'sessions.jsonl') if x['task'] == 'judge'] or any(x['task'] == 'judge' for x in done) else []
    return done, made, 'Open the new folders, each in a fresh session.' if made else 'This run is complete. It can be scored.'


def freeze(folder, run, *, incomplete=False):
    folder, _ = opened(folder)
    home = folder / 'runs' / run
    if (home / 'reading_frozen.json').exists():
        raise Refused('the reading is already frozen')
    path = home / 'parsed' / 'read.jsonl'
    if not path.exists():
        raise Refused('nothing was imported for this run')
    lacking = sorted(set(get(folder / 'key.json')) - answered(folder, run, 'read').keys())
    if lacking and not incomplete:
        raise Refused(f'{len(lacking)} items have no reading yet. Export again, or accept the gap with --incomplete.')
    save(home / 'reading_frozen.json', dict(parsed_sha256=sha(path.read_bytes()), without_reply=lacking, frozen=now()))
    return len(lacking)


# ---- score --------------------------------------------------------------------------------------------------------------------------

class Imported:
    """Imported replies in the evaluator's terms. The evaluator asks about the client's questions by their quotation, and the sessions judged whole sentences."""
    def __init__(self, name, provenance, read=None, judged=None, asked=None):
        self.name, self.provenance, self.read, self.judged = name, provenance, read, judged
        self.sentences = [(k, plain(s)) for k, s in asked.claims if k[0] == 'q'] if asked else []

    def ask(self, packet):
        if packet.task == 'read_requirements':
            return None if self.read is None else Reply(self.read, self.provenance, self.name)
        if self.judged is None:
            return None
        given = [x for x in self.judged['judgments'] if usable(x)]
        out = [x for x in given if x['claim'][:1] != 'q']
        for key, text in packet.claims:
            if key[0] == 'q':
                same = [k for k, s in self.sentences if plain(text) in s or s in plain(text)]
                out += [dict(x, claim=key, quote=text) for x in given if x['claim'] in same]
        return Reply(dict(judgments=out), self.provenance, self.name)


def as_written(body):
    """The requirements of a reply or label without the evaluator's checks of quotes and figures. So a limit of those checks is not counted against a reader."""
    out = []
    for n, x in enumerate((body or {}).get('requirements') or ()):
        try:
            out.append(Requirement(f'w{n}', x['type'], x.get('fields') or {}, tuple(Quote(q['source'], q['text']) for q in x.get('quotes') or ()), x.get('kind') or '', tuple(x.get('alternatives') or ())))
        except (Invalid, KeyError):
            pass
    return out


def comparable(case, q):
    """Free text in a requirement is compared by the sentence it comes from, and numbers by their value."""
    own, quote = [plain(s) for s in sentences(case.request['question'])], plain(q.quotes[0].text) if q.quotes else ''
    where = ' '.join(str(n) for n, s in enumerate(own) if quote and (quote in s or s in quote)) or (q.quotes[0].source if q.quotes else '')
    fields = {k: f'sentence {where}' if k == 'text' else format(float(v), '.6g') if k in NUMBERS else v for k, v in q.fields.items()}
    return Requirement(q.id, q.type, fields, q.quotes, q.kind, q.alternatives)


def judge_can_see(c, asked):
    """Can this case be decided from the answer's words alone? A wrong plan or a wrong data field is found by code."""
    texts = [plain(s) for k, s in asked.claims if k[0] not in 'qm']
    inside = lambda words: bool(words) and any(plain(words) in s for s in texts)
    if c.truth == 'correct':
        return True
    if c.truth == 'defective':
        return any(inside(d.get('quote')) or d['category'] == 'completeness' for d in c.defects)
    return any(inside(d.get('open')) for d in c.defects)


def verdicts_as_written(c, asked, body):
    """The judge's own verdicts, without the evaluator's checks of quotes, evidence and figures. The worst one decides, and a claim left out is open."""
    texts = dict(asked.claims)
    given = {x['claim']: x for x in (body or {}).get('judgments') or () if usable(x) and x['claim'] in texts}
    bad = [x for x in given.values() if x['verdict'] in ('FAIL', 'PARTIAL') and x['severity'] != 'minor']
    settled = len(given) == len(texts) and all(x['verdict'] in ('PASS', 'FAIL', 'PARTIAL') for x in given.values())
    named = any((d.get('quote') and plain(d['quote']) in plain(texts[x['claim']])) or d['category'] == x['category'] for x in bad for d in c.defects)
    return Result(c.name, c.family, c.truth, 'reject' if bad else 'accept' if settled else 'abstain', c.cluster, ('semantic',) if named else ())


def measured(folder, run, cases):
    """Outcomes of one run. An item without a usable reply is an abstention, never a success."""
    folder, m = opened(folder)
    home, key = folder / 'runs' / run, get(folder / 'key.json')
    read, judged = ({x['item']: x['reply'] for x in parsed(folder, run, t) if x['status'] == 'ok'} for t in TASKS)
    closed = home / 'reading_frozen.json'
    if closed.exists() and sha((home / 'parsed' / 'read.jsonl').read_bytes()) != get(closed)['parsed_sha256']:
        raise Refused('the reading was changed after it was frozen')
    by, provenance = {c.name: c for c in cases}, 'scripted' if m['mode'] == 'mock' else 'recorded'
    imports = [get(p) for p in sorted((home / 'imports').glob('*.json'))]
    name = imports[0]['model'] if imports else run
    kinds = dict(code_only={}, reader_only={}, judge_as_written={}, judge_alone={}, judge_with_labelled_reading={}, reader_and_judge={})
    pairs, written, faults, sources, refused = [], [], {}, [], []
    for item, case_name in key.items():
        c = by[case_name]
        case, asked = Case(c.request, c.store), judging(c, Offline())[1]
        model, label = Imported(name, provenance, read.get(item), judged.get(item), asked), Imported('label', 'scripted', gold_reading(c))
        gold = parse(case, label.read, 'label', 'scripted')
        own = parse(case, model.read, name, provenance) if model.read else Reading(name, provenance, faults=('no usable reply',))
        if own.faults:
            faults[case_name] = list(own.faults)
        if gold.faults:
            refused.append(case_name)
        wanted = [comparable(case, q) for q in as_written(label.read)]
        written.append((wanted, None if model.read is None else [comparable(case, q) for q in as_written(model.read)]))
        pairs.append((wanted, None if own.faults else [comparable(case, q) for q in own.requirements]))
        for kind, reader, judge in (('code_only', Offline(), Offline()), ('reader_only', model, Offline()), ('judge_with_labelled_reading', label, model), ('reader_and_judge', model, model)):
            kinds[kind][case_name] = score(c, evaluate(c.request, c.row, c.store, observations=c.observations, reader=reader, judge=judge))
        if judge_can_see(c, asked):
            kinds['judge_as_written'][case_name] = verdicts_as_written(c, asked, model.judged)
            found = judging(c, model)[0]
            named = [f for f in found if names_defect(f, c)]
            kinds['judge_alone'][case_name] = Result(c.name, c.family, c.truth, outcome(found), c.cluster, ('semantic',) if named else ())
            evidence = {i for d in c.defects if d.get('quote') for i in d['evidence']}
            if named and evidence:
                sources.append((evidence, {s for f in named for s in f.sources}))
    return kinds, dict(requirement_scores(pairs), unusable_readings=faults, as_written=requirement_scores(written), labels_the_evaluator_cannot_read=refused), attribution_scores(sources), imports


def report(folder, run, source, *, expected=None):
    folder, m = opened(folder)
    if evaluator_hash() != m['evaluator_sha256'] or harness_hash() != m['harness_sha256']:
        raise Refused('the evaluator or the harness has changed since this experiment was prepared')
    if not (folder / 'runs' / run / 'run.json').exists():
        raise Refused(f'there is no run {run}')
    cases, h = cases_from(source, expected or m['frozen_sha256'], m['limit'])
    if h != m['cases_sha256']:
        raise Refused('these are not the cases of this experiment')
    kinds, reading, attribution, imports = measured(folder, run, cases)

    def states(task):
        have, mine = parsed(folder, run, task), [x for x in imports if x['task'] == task]
        return dict(items=m['cases'], **{s: sum(x['status'] == s for x in have) for s in ('ok', 'malformed', 'conflicting')}, without_reply=m['cases'] - len(have), sessions=len(mine), sessions_to_fill_gaps=sum(x['attempt'] > 1 for x in mine))
    return dict(
        experiment=m['name'], mode=m['mode'], run=run, repetition=get(folder / 'runs' / run / 'run.json')['repetition'], product=imports[0]['product'] if imports else None, model=imports[0]['model'] if imports else None,
        warning=dict(mock='Mock replies. These numbers say nothing about any model.', rehearsal='Rehearsal with cases by the author of the evaluator. No evidence about a model.').get(m['mode']), hashes={k: m[k] for k in ('evaluator_sha256', 'harness_sha256', 'cases_sha256', 'instructions_sha256', 'packets_sha256')},
        completion={t: states(t) for t in TASKS}, additional_api_expenditure_usd=0, requirement_reading=reading, evidence_attribution=attribution, **{k: summary(list(v.values())) for k, v in kinds.items()},
        outcomes={k: {n: [r.truth, r.outcome] for n, r in sorted(v.items())} for k, v in kinds.items()})


def write_score(folder, run, source, *, expected=None):
    x = report(folder, run, source, expected=expected)
    save(Path(folder) / 'runs' / run / 'score.json', x)
    return x


def wrong(truth, out):
    return out != dict(correct='accept', defective='reject').get(truth, 'abstain')


def compared(scores, kind='reader_and_judge'):
    """Pairs of runs: same model means repeatability, different models mean shared errors. `by_chance` assumes independent errors."""
    out = []
    for a, b in combinations(scores, 2):
        x, y = a['outcomes'][kind], b['outcomes'][kind]
        names = sorted(x.keys() & y.keys())
        e, f = {n for n in names if wrong(*x[n])}, {n for n in names if wrong(*y[n])}
        out.append(dict(runs=[a['run'], b['run']], same_model=(a['product'], a['model']) == (b['product'], b['model']), same_outcome=agreement({1: {n: x[n][1] for n in names}, 2: {n: y[n][1] for n in names}}),
                        both_not_right=share(len(e & f), len(names)), by_chance=round(len(e) * len(f) / len(names) ** 2, 4) if names else None, both_accept_a_defect=[n for n in names if x[n] == y[n] == ['defective', 'accept']]))
    return out


def replay(folder, source, *, expected=None):
    """Parse and score again from the raw files and compare with what was stored."""
    out = {}
    for p in sorted(Path(folder).glob('runs/*/score.json')):
        run = p.parent.name
        for t in TASKS:
            if parsed(folder, run, t) != rows(p.parent / 'parsed' / f'{t}.jsonl'):
                raise Refused(f'{run}: the parsed {t} replies do not follow from the raw files')
        out[run] = json.loads(json.dumps(report(folder, run, source, expected=expected))) == get(p)
    return out


def state(folder):
    folder, m = opened(folder)
    out = []
    for p in sorted(folder.glob('runs/*/run.json')):
        home, run = p.parent, p.parent.name
        imported = {get(x)['session'] for x in (home / 'imports').glob('*.json')}
        out.append(dict(run=run, repetition=get(p)['repetition'], **{t: f"{len(answered(folder, run, t))} of {m['cases']}" for t in TASKS}, reading='frozen' if (home / 'reading_frozen.json').exists() else 'open', scored=(home / 'score.json').exists(),
                        waiting=[s['session'] for s in rows(home / 'sessions.jsonl') if s['session'] not in imported]))
    return out


def lines(x):
    part = lambda v: '-' if v['rate'] is None else f"{v['hits']}/{v['of']} ({v['rate']:.0%})"
    if x['warning']:
        yield x['warning']
    yield f"{x['run']}: {x['product']}, {x['model']}, repetition {x['repetition']}"
    for t, v in x['completion'].items():
        yield f'  {t}: ' + ', '.join(f"{k.replace('_', ' ')} {n}" for k, n in v.items())
    r = x['requirement_reading']
    for title, v in (('as the model wrote it', r['as_written']), ('after the checks of the evaluator', r)):
        yield f'  requirement reading, {title}: ' + ', '.join(f"{k.replace('_', ' ')} {part(v[k])}" for k in r['as_written'])
    yield f"  readings the evaluator refuses: {len(r['unusable_readings'])}, labels it refuses: {len(r['labels_the_evaluator_cannot_read'])}"
    yield '  evidence named for a defect: ' + ', '.join(f"{k.replace('_', ' ')} {part(v)}" for k, v in x['evidence_attribution'].items())
    names = ('recall', 'localized_recall', 'precision', 'false_positive_rate', 'false_negative_rate', 'unsafe_acceptance', 'unsupported_acceptance', 'abstention', 'decisive_coverage', 'decisive_accuracy', 'verified_release')
    kinds = ('code_only', 'reader_only', 'judge_as_written', 'judge_alone', 'judge_with_labelled_reading', 'reader_and_judge')
    yield f"  {'':24}" + ''.join(f"{k.replace('_', ' '):>29}" for k in kinds)
    for n in names:
        yield f"  {n.replace('_', ' '):24}" + ''.join(f'{part(x[k][n]):>29}' for k in kinds)


def main(argv=None):
    p = argparse.ArgumentParser(prog='calibration.sessions', description='Experiments with model sessions started by hand. No network.')
    sub = p.add_subparsers(dest='do', required=True)

    def command(name, *flags):
        s = sub.add_parser(name)
        s.add_argument('experiment')
        for f in flags:
            s.add_argument(f, required=f in ('--cases', '--name', '--run', '--task', '--to', '--product', '--model'), **({'choices': list(TASKS)} if f == '--task' else {'type': int} if f in ('--repetition', '--limit', '--read-size', '--judge-size') else {}))
        return s
    command('prepare', '--cases', '--name', '--frozen', '--limit', '--read-size', '--judge-size').add_argument('--mode', choices=('rehearsal', 'pilot', 'held-out', 'mock'), default='pilot')
    command('export', '--run', '--task', '--to', '--repetition')
    command('import', '--product', '--model', '--session-id', '--started', '--finished', '--setting', '--note').add_argument('session')
    command('next', '--run', '--to', '--product', '--model', '--setting', '--note')
    command('verify', '--frozen')
    command('status')
    command('freeze', '--run').add_argument('--incomplete', action='store_true')
    command('score', '--run', '--cases')
    command('compare')
    command('replay', '--cases')
    a = p.parse_args(argv)
    folder = Path(a.experiment)
    try:
        if a.do == 'prepare':
            m = prepare(folder, a.cases, a.name, expected=a.frozen, limit=a.limit, mode=a.mode, sizes={k: v for k, v in (('read', a.read_size), ('judge', a.judge_size)) if v})
            print(f"{m['cases']} cases. Sessions for each run: {len(m['batches']['read']['1'])} reading, {len(m['batches']['judge']['1'])} judging. Keep {folder} away from every model session.")
        elif a.do == 'export':
            print('\n'.join(map(str, export(folder, a.run, a.task, a.to, repetition=a.repetition or 1))) or 'Every item has a reply.')
        elif a.do == 'import':
            x = take(folder, a.session, product=a.product, model=a.model, session_id=a.session_id or '', started=a.started or '', finished=a.finished or '', setting=a.setting or '', note=a.note or '')
            print(json.dumps({k: x[k] for k in ('session', 'completion', 'status', 'problems', 'duplicates', 'unknown', 'broken', 'remarks', 'changed_files', 'extra_files')}, indent=1, ensure_ascii=False))
        elif a.do == 'next':
            done, made, message = advance(folder, a.run, a.to, product=a.product, model=a.model, setting=a.setting or '', note=a.note or '')
            for x in done:
                odd = {k: x[k] for k in ('problems', 'duplicates', 'unknown', 'broken', 'remarks', 'changed_files', 'extra_files') if x[k]}
                print(f"{x['session']}: {x['task']}, {x['completion']}, {sum(v == 'ok' for v in x['status'].values())} of {x['batch_size']} usable", odd or '')
            if done:
                print('\nImported. Delete these folders now:', *(f"Remove-Item -Recurse '{Path(a.to) / x['session']}'" for x in done), sep='\n')
            print(f'\n{message}', *made, sep='\n')
        elif a.do == 'verify':
            found = folder_digest(folder)
            print(f"{len(list(folder.glob('*.json')))} files, sha256 {found}", '' if not a.frozen else 'MATCH' if found == a.frozen.strip().lower() else 'DIFFERENT')
            return 0 if not a.frozen or found == a.frozen.strip().lower() else 1
        elif a.do == 'status':
            print(json.dumps(state(folder), indent=1))
        elif a.do == 'freeze':
            print(f'The reading of {a.run} is frozen. Items without a reply: {freeze(folder, a.run, incomplete=a.incomplete)}')
        elif a.do == 'score':
            print('\n'.join(lines(write_score(folder, a.run, a.cases))))
        elif a.do == 'compare':
            print(json.dumps(compared([get(x) for x in sorted(folder.glob('runs/*/score.json'))]), indent=1))
        else:
            found = replay(folder, a.cases)
            print(json.dumps(found))
            return 0 if found and all(found.values()) else 1
    except (Refused, OSError, ValueError) as e:
        print(f'Refused: {e}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
