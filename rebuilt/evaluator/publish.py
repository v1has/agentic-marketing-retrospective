"""What may leave the system, and under which name.

Draft: anything can be generated, saved and inspected. Every open or failed check is printed as a warning, and the file says it is a draft.
Verified release: every critical and major finding has to be a PASS. There is no override switch. A person settles an open question with a signed resolution."""
import os
from dataclasses import dataclass, replace
from pathlib import Path

from .checks import backing
from .evaluate import CHECKS, dump
from .schema import Invalid, digest, overall

BLOCKED, DRAFT, VERIFIED, DEMONSTRATION = 'blocked', 'draft', 'verified', 'verified_demonstration'
TRUSTED = ('live', 'recorded')          # judgments a real release may rest on. A scripted one never counts outside a demonstration.


@dataclass(frozen=True)
class Resolution:
    """A person's decision on one open question. It is bound to the exact finding and the exact answer."""
    finding: str
    answer: str
    reviewer: str
    verdict: str
    reason: str
    sources: tuple = ()


def resolve(evaluation, resolutions):
    """Apply the decisions. A deterministic finding that is not open cannot be changed by anyone."""
    findings = {f.id: f for f in evaluation.findings}
    for x in resolutions:
        f = findings.get(x.finding)
        if f is None or x.answer != evaluation.answer:
            raise Invalid('the resolution belongs to another answer or finding')
        if f.method == 'deterministic' and f.verdict != 'UNKNOWN':
            raise Invalid('a deterministic result stands')
        if not x.reviewer.strip() or not x.reason.strip() or x.verdict not in ('PASS', 'FAIL') or (x.verdict == 'PASS' and not x.sources):
            raise Invalid('a resolution needs a reviewer, a reason and, for PASS, its sources')
        findings[x.finding] = replace(f, verdict=x.verdict, basis='supported' if x.verdict == 'PASS' else 'contradicted', method='human', judge=x.reviewer, explanation=f'{x.reason} (was {f.verdict}: {f.explanation})',
                                      evidence=f.evidence + tuple(backing(s, 'named by the reviewer') for s in x.sources))
    return replace(evaluation, findings=tuple(findings.values()))


@dataclass(frozen=True)
class Decision:
    status: str
    reasons: tuple
    warnings: tuple


def line(f):
    return f'{f.severity} {f.verdict} {f.check or f.category} at {f.location}: {f.explanation} [{f.id}]'


def decide(evaluation, mode='draft', row_digest=None, synthetic=False):
    """`synthetic` is set by whoever supplies the data, for invented cases only. It allows a demonstration and never a real release."""
    stale = row_digest is not None and row_digest != evaluation.answer
    open_ = [line(f) for f in evaluation.findings if f.material and f.verdict != 'PASS']
    notes = [line(f) for f in evaluation.findings if not f.material and f.verdict != 'PASS']
    if stale:
        open_.insert(0, 'The answer changed after it was evaluated')
    open_ += [f'The check {c} did not run' for c in CHECKS if c not in evaluation.ran]
    if not evaluation.findings:
        open_.append('Nothing was checked')
    if mode == 'draft':
        head = ['DRAFT. Not verified.'] if open_ or not evaluation.findings else ['DRAFT. All material checks passed, but nobody asked for a verified release.']
        return Decision(DRAFT, (), tuple(head + open_ + notes))
    if mode != 'verified':
        raise Invalid(f'unknown mode {mode}')
    # A judgment nobody made already shows as an open finding, which a person can settle.
    scripted = sorted(k for k, v in evaluation.provenance.items() if v not in (*TRUSTED, 'none'))
    if scripted and not synthetic:
        open_.append(f"Scripted judgments cannot support a real release: {', '.join(scripted)}")
    if open_:
        return Decision(BLOCKED, tuple(open_), tuple(notes))
    if synthetic:
        return Decision(DEMONSTRATION, (), (f"Demonstration on an invented case. Reader: {evaluation.provenance['reader']}, judge: {evaluation.provenance['judge']}. It shows how the checks work and not how well a model judges.", *notes))
    return Decision(VERIFIED, (), tuple(notes))


def write(path, evaluation, row, mode='draft', synthetic=False):
    """Save the answer with its findings. A blocked release writes nothing and leaves an earlier file as it is."""
    decision = decide(evaluation, mode, digest(row), synthetic)
    if decision.status == BLOCKED:
        return decision
    path = Path(path)
    temporary = path.with_name(path.name + '.part')
    temporary.write_text(dump(dict(status=decision.status, warnings=list(decision.warnings), verdict=overall(evaluation.findings), answer=row, evaluation=evaluation.to_json())), encoding='utf-8', newline='\n')
    os.replace(temporary, path)
    return decision
