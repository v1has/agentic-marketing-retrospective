"""One case from raw request to verdict. The order matters: the request and the records are read before the answer is opened."""
import json
from dataclasses import dataclass, replace
from fractions import Fraction as F

from optimizer.model import Limits

from . import checks, requirements, semantic
from .compare import compare, plan
from .judge import Offline
from .reading import from_production, packet, read, unsupported
from .records import Case
from .schema import VERSION, canonical, digest, overall

CHECKS = ('contract', 'financial', 'objective', 'requirements', 'citations', 'metrics', 'audits', 'text', 'experiments', 'meaning')


@dataclass(frozen=True)
class Evaluation:
    case_id: str
    findings: tuple
    ran: tuple                      # which checks were carried out, including those that had to leave something open
    reading: object
    comparison: object
    provenance: dict                # who read the request and who judged the text
    answer: str                     # digest of the evaluated row. A later change to the row makes every conclusion void.
    inputs: str                     # digest of the request and records
    packet: object = None

    @property
    def verdict(self):
        return overall(self.findings)

    def to_json(self):
        c = self.comparison
        shown = lambda p: None if not p.solved else {k: f'{float(v):.2f}' for k, v in sorted(p.booking.items())}
        return canonical(dict(
            version=VERSION, case_id=self.case_id, verdict=self.verdict, provenance=self.provenance, answer=self.answer, inputs=self.inputs, checks=list(self.ran),
            findings=[f.to_json() for f in self.findings],
            comparison=None if c is None else dict(kind=c.kind, differs=c.aspects, only_second_reading=[q.type for q in c.missing], only_production=[q.type for q in c.extra], production_plan=shown(c.production), second_plan=shown(c.independent), note=c.note)))


def evaluate(request, row, store, *, reader=Offline(), judge=Offline(), trace=None, observations=(), limits=Limits()):
    """`trace` is optional. It can add a comparison with the production side and can never settle a question."""
    case = Case(request, store)
    reading = read(case, reader)
    own = None if reading.faults else plan(case, reading, observations, limits)

    answer, findings = checks.open_answer(row, case)
    comparison, production = None, None
    rules = ((trace or {}).get('read') or {}).get('rules')
    if isinstance(rules, list) and not reading.faults:
        recorded = from_production(rules, case)
        if recorded.faults:
            findings.append(checks.unknown('requirements', 'minor', 'The production reading can be compared', 'trace.read', recorded.faults[0], check='comparison'))
        else:
            comparison = compare(case, recorded, reading, observations, limits)
            production = comparison.production
    asked = packet(case)
    found = requirements.check(case, answer, reading, f'{reading.reader} ({reading.provenance})', asked.hash, comparison, observations, own)
    money = checks.legal(case, answer, reading, observations)
    best = checks.best(case, answer, reading, observations, production, comparison or (own and _alone(own)), trace, limits)
    if comparison and comparison.missing and all(q in unsupported(case, reading) for q in comparison.missing):
        best = [replace(f, stage='requirement_representation') if f.stage == 'requirement_extraction' else f for f in best]
    findings += found
    unread = replace(reading, requirements=(), faults=reading.faults or ('not used',))
    findings += resting(money, checks.legal(case, answer, unread, observations), reading, asked.hash) + resting(best, (), reading, asked.hash)
    findings += checks.consistency(case, answer, production, trace) + checks.citations(case, answer)
    for check in (checks.metrics, checks.audits, checks.text, checks.experiments):
        findings += resting(check(case, answer, reading), check(case, answer, unread), reading, asked.hash)
    judged, review, source = semantic.review(case, answer, reading, own, judge, findings)
    findings += judged
    return Evaluation(case.id, tuple(findings), CHECKS, reading, comparison, dict(reader=reading.provenance if not reading.faults else 'none', judge=source), digest(row), digest([case.request, facts(case)]), review)


def resting(findings, unread, reading, packet):
    """Mark what depends on the second reading. `unread` is the same check without any reading, and only what it also finds is free of interpretation.
    The calculation is exact either way, but a wrong reading makes it the answer to another question. So it counts as a judgment, and a person may correct it."""
    free, judged = {f.id for f in unread}, dict(method='semantic', judge=f'{reading.reader} ({reading.provenance})', packet=packet)
    state = (('quotation', 'verified'), ('numerical', 'verified'), ('interpretation', 'judged'))
    caution = lambda f: f'{f.explanation} This holds only if our own reading of the request is right.' if f.verdict in ('FAIL', 'PARTIAL') else f.explanation
    return [f if f.id in free or f.verdict == 'UNKNOWN' or reading.faults else replace(f, explanation=caution(f), verification=f.verification or state, **judged) for f in findings]


class _alone:
    """The second reading without anything to compare it with."""
    def __init__(self, own):
        self.independent = own


def facts(case):
    return {k: [p.spend, p.outcomes, p.outcome_refs, p.cap, p.limit, {m: [a.bad, a.n, a.refs] for m, a in p.audits.items()}] for k, p in case.placements.items()}


def dump(x):
    return json.dumps(canonical(x), indent=1, ensure_ascii=False, sort_keys=True) + '\n'
