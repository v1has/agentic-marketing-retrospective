"""Labelled cases, and how one is put to the evaluator.

A case is plain data, the format of benchmark_kit/CONTRACT.md. The label is used by the scripted reader and judge and by the scores, never by a check."""
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from evaluator.evaluate import evaluate
from evaluator.fixtures import approve, reader
from evaluator.judge import Offline, Scripted
from evaluator.records import Case, Store
from evaluator.schema import Observation
from evaluator.semantic import NOTHING_MISSING

from .metrics import Result, outcome

TRUTH = {'PASS': 'correct', 'FAIL': 'defective', 'PARTIAL': 'defective'}


@dataclass(frozen=True)
class Labelled:
    name: str
    family: str
    truth: str
    request: dict
    store: Store
    row: dict
    requirements: tuple = ()        # gold reading: dictionaries in the reply format of the second reader
    defects: tuple = ()             # dictionaries with category, quote and evidence
    derived: tuple = ()             # (figure, arithmetic) pairs for correct derived figures
    observations: tuple = ()
    cluster: str = ''


def packet_ids(case, ids):
    """Record IDs of a label in the terms of the evaluator's packets, where a placement stands for all its records."""
    out = []
    for i in ids:
        own = [p.name for p in case.placements.values() if i in (*p.deliveries, *p.outcome_refs, *(k for a in p.audits.values() for k in a.refs))]
        out += own or ['booking' if i == 'answer' else i]
    return list(dict.fromkeys(out))


def load(x, name=''):
    """One JSON case of the benchmark kit. Every case calls itself case_1, so the file name tells them apart."""
    label, r = x['label'], x['request']
    store = Store(x['records'], {r['campaign_id']: x['brief']})
    case = Case(r, store)
    defects = [dict(d, evidence=packet_ids(case, d['evidence'])) for d in label['defects'] if d['severity'] != 'minor'] + [dict(open=p['quote'], category='uncertainty', evidence=[]) for p in label['open_points']]
    row = {k: json.dumps(v) if k.endswith('_json') else v for k, v in x['answer'].items()}
    # The contract does not say how an alternative reading is written down. Only its existence counts here.
    wanted = tuple(dict(q, alternatives=[y if isinstance(y, str) else json.dumps(y, ensure_ascii=False, sort_keys=True) for y in q.get('alternatives') or []]) for q in label['requirements'])
    return Labelled(name or x['case_id'], x['family'], TRUTH.get(label['verdict']) or label['open_because'], r, store, row, wanted, tuple(defects),
                    tuple(label.get('derived', {}).items()), tuple(Observation(o['ad'], o['condition'], o['holds'], o['source'], 'author') for o in x.get('observations', ())), x['cluster'])


def load_all(folder):
    return [load(json.loads(p.read_text(encoding='utf-8')), p.stem) for p in sorted(Path(folder).glob('*.json'))]


def folder_digest(folder):
    """The hash that benchmark_kit/validate.py --freeze prints, without looking at any content."""
    h = hashlib.sha256()
    for p in sorted(Path(folder).glob('*.json')):
        h.update(p.name.encode() + b'\0' + p.read_bytes().replace(b'\r\n', b'\n') + b'\0')
    return h.hexdigest()


def frozen(folder, expected):
    """The set is used only if it is byte for byte the one that was frozen."""
    if folder_digest(folder) != expected.strip().lower():
        raise ValueError('the benchmark differs from its frozen hash')
    return load_all(folder)


def evaluator_hash():
    """The evaluator's source as evaluator.unseen.source_hash gives it, but the same in a checkout with Windows line endings."""
    h, folder = hashlib.sha256(), Path(__file__).resolve().parent.parent / 'evaluator'
    for p in sorted(folder.glob('*.py')):
        if p.name not in ('fixtures.py', 'test_evaluator.py', 'test_corrections.py', 'unseen.py', '__main__.py', 'demo.py'):
            h.update(p.name.encode() + b'\0' + p.read_bytes().replace(b'\r\n', b'\n'))
    return h.hexdigest()


def gold_reading(c):
    return reader(*[dict(q, quotes=[dict(y, source=y['source']) for y in q['quotes']]) for q in c.requirements], question=c.request['question'])


def gold_judge(c):
    """What a judge without any error would reply. It shows what the checks around a judge let through, and nothing about a model."""
    def reply(packet):
        odd = {d['quote']: dict(verdict='FAIL', basis='contradicted', category=d['category'], severity='major', explanation='Labelled as a defect.', evidence=list(d['evidence'])) for d in c.defects if d.get('quote')}
        odd |= {d['open']: dict(verdict='UNKNOWN', basis='ambiguous', explanation='Labelled as open.') for d in c.defects if d.get('open')}
        silent = next((d for d in c.defects if d['category'] == 'completeness' and not d.get('quote') and not d.get('open')), None)
        if silent:              # a gap has no words of its own
            odd[NOTHING_MISSING] = dict(verdict='FAIL', basis='missing_evidence', category='completeness', severity='major', explanation='Labelled as missing.', evidence=list(silent['evidence']) or [packet.evidence[0][0]])
        return approve(packet, derived=dict(c.derived), **odd)
    return reply


def put(c, reading=None, judged=None):
    """reading and judged: a reply, a function of the packet, or None for nobody. A case is an answer on its own, so there is no trace."""
    return evaluate(c.request, c.row, c.store, observations=c.observations, reader=Scripted({'read_requirements': reading}) if reading is not None else Offline(),
                    judge=Scripted({'judge_statements': judged}) if judged is not None else Offline())


def names_defect(f, c):
    """Does a finding describe a labelled defect, by its words or by its category?"""
    return f.verdict in ('FAIL', 'PARTIAL') and f.material and any((d.get('quote') and d['quote'] in f.claim) or d['category'] == f.category for d in c.defects)


def score(c, e):
    return Result(c.name, c.family, c.truth, outcome(e.findings), c.cluster, tuple(sorted({f.method for f in e.findings if names_defect(f, c)})))
