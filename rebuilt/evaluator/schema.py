"""Typed requirements, findings and verdicts."""
import hashlib
import json
from dataclasses import dataclass, field
from fractions import Fraction as F

VERSION = 'evaluator-3'

# ---- requirements -------------------------------------------------------------------------------------------------------------------

KINDS = ('hard_constraint', 'preference', 'objective', 'sizing', 'evidence', 'question', 'context')


@dataclass(frozen=True)
class Kind:
    """What one requirement type needs and who can represent it.

    production: the type of the production reader that can carry it, or None. This is the gap behind the missed sizing instructions.
    formulated: the evaluator can turn it into an optimization problem. If not, code checks the answer directly or a person has to look."""
    kind: str
    needs: tuple = ()
    production: str | None = None
    formulated: bool = True


TYPES = {
    'one_option': Kind('hard_constraint', (), 'one_option'),
    'one_in_market': Kind('hard_constraint', ('market',), 'one_in_market'),
    'one_of': Kind('hard_constraint', ('ads',), 'one_of'),
    'whole_only': Kind('hard_constraint', (), 'whole_only'),
    'exclude': Kind('hard_constraint', ('ad',), 'exclude'),
    'ad_cap': Kind('hard_constraint', ('ad', 'amount'), 'ad_cap'),
    'market_cap': Kind('hard_constraint', ('market', 'amount'), 'market_cap'),
    'shared_cap': Kind('hard_constraint', ('ads', 'amount'), 'shared_cap'),
    'min_outcomes': Kind('hard_constraint', ('count',), None),              # the plan as a whole has to reach this many projected outcomes
    'min_history': Kind('hard_constraint', ('count',), 'min_outcomes'),     # an ad needs this many confirmed results before it may get money
    'rate_each_market': Kind('hard_constraint', ('percent',), 'rate_each_market'),
    'protected_rate': Kind('hard_constraint', ('percent',), 'max_rate'),
    'assume_worst': Kind('hard_constraint', ('count',), 'assume_worst'),
    'creative_condition': Kind('hard_constraint', ('text',), 'creative_condition'),
    'zero_tolerance': Kind('evidence', (), 'zero_tolerance'),
    'unit_value': Kind('objective', ('ad', 'amount'), 'unit_value'),
    'deduct_incentive': Kind('objective', ('amount',), 'deduct_incentive'),
    'round_down': Kind('objective', (), 'round_down'),
    'objective': Kind('objective', ('name',), None),
    'quoted_option': Kind('hard_constraint', ('ad', 'market', 'amount'), 'quoted_option', False),
    # How much to buy. The production reader has no type for any of these.
    'fill_room': Kind('sizing', (), None),                                  # use what budget and caps allow. markets is optional
    'fund_markets': Kind('sizing', ('markets',), None, False),              # each named market gets a booking if one is supportable, amount open
    'spend_exactly': Kind('sizing', ('amount',), None),
    'least_spend': Kind('sizing', (), None),
    'test_price': Kind('question', ('per_arm', 'setup'), 'test_price', False),
    'test_deadline': Kind('question', ('by',), None, False),
    'answer': Kind('question', ('text',), None, False),                     # something the client asks to be told
    'context': Kind('context', (), None, False),
    # The honest answer when the client asks for something that has no type. It is never dropped and never forced into another type.
    'other': Kind('hard_constraint', ('text',), None, False),
}


class Invalid(ValueError):
    pass


def canonical(x):
    if isinstance(x, F):
        return str(x)
    if isinstance(x, dict):
        return {str(k): canonical(v) for k, v in sorted(x.items())}
    if isinstance(x, (list, tuple)):
        return [canonical(v) for v in x]
    if isinstance(x, (set, frozenset)):
        return sorted(canonical(v) for v in x)
    return x


def digest(x, length=64):
    return hashlib.sha256(json.dumps(canonical(x), sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:length]


@dataclass(frozen=True)
class Quote:
    source: str         # the case ID for the request itself, or the ID of a signed record
    text: str


@dataclass(frozen=True)
class Requirement:
    id: str
    type: str
    fields: dict = field(default_factory=dict)
    quotes: tuple = ()
    kind: str = ''                  # defaults to the kind of the type. A reader may call an `other` a preference or a sizing instruction.
    alternatives: tuple = ()        # other readings the words allow. Not empty means ambiguous.

    def __post_init__(self):
        if self.type not in TYPES:
            raise Invalid(f'unknown requirement type {self.type}')
        if not self.kind:
            object.__setattr__(self, 'kind', TYPES[self.type].kind)
        if self.kind not in KINDS:
            raise Invalid(f'unknown requirement kind {self.kind}')
        missing = [f for f in TYPES[self.type].needs if self.fields.get(f) in (None, '', (), [])]
        if missing:
            raise Invalid(f"{self.type} needs {', '.join(missing)}")

    @property
    def ambiguous(self):
        return bool(self.alternatives)

    @property
    def key(self):
        """What it demands, without its wording."""
        return self.type, json.dumps(canonical({k: sorted(v) if isinstance(v, (list, tuple)) else v for k, v in self.fields.items() if v not in (None, (), [])}), sort_keys=True)


@dataclass(frozen=True)
class Reading:
    """One interpretation of a request. `accounted` maps every sentence of the request to the requirements that came from it."""
    reader: str
    provenance: str
    requirements: tuple = ()
    accounted: dict = field(default_factory=dict)
    faults: tuple = ()              # why it cannot be relied on. A reading with faults settles nothing.


@dataclass(frozen=True)
class Observation:
    """What an ad shows, as described by someone. `provenance` says by whom: human, or the production trace, which counts as unverified."""
    ad: str
    condition: str
    holds: bool | None
    source: str
    provenance: str


# ---- findings -----------------------------------------------------------------------------------------------------------------------

VERDICTS = ('PASS', 'FAIL', 'PARTIAL', 'UNKNOWN')
SEVERITIES = ('critical', 'major', 'minor')
BASES = ('supported', 'contradicted', 'missing_evidence', 'ambiguous', 'not_checked')
# Where in the pipeline a defect arose.
STAGES = ('requirement_extraction', 'requirement_representation', 'formulation', 'optimization', 'explanation', 'evidence', None)
# A quotation that exists says nothing about the others. `interpretation` can only be judged, never verified.
DIMENSIONS = ('quotation', 'attribution', 'numerical', 'temporal', 'contradiction', 'interpretation')
STATES = ('verified', 'failed', 'judged', 'not_applicable')
CATEGORIES = ('contract', 'requirements', 'objective', 'constraints', 'sizing', 'optimality', 'temporal', 'authority', 'audit', 'attribution', 'numerical',
              'contradiction', 'causal', 'creative', 'experiment', 'uncertainty', 'completeness', 'provenance')


@dataclass(frozen=True)
class Evidence:
    source: str
    text: str
    supports: bool


@dataclass(frozen=True)
class Finding:
    category: str
    severity: str
    verdict: str
    basis: str
    claim: str
    location: str                   # cell and item, such as rationale[2] or allocations_json[0]
    explanation: str
    evidence: tuple = ()
    correction: str = ''
    method: str = 'deterministic'
    stage: str | None = None
    check: str = ''
    verification: tuple = ()        # (dimension, state) pairs
    judge: str = ''                 # name and provenance of the judge
    packet: str = ''

    def __post_init__(self):
        for value, known in ((self.category, CATEGORIES), (self.severity, SEVERITIES), (self.verdict, VERDICTS), (self.basis, BASES), (self.stage, STAGES), (self.method, ('deterministic', 'semantic', 'human'))):
            if value not in known:
                raise Invalid(f'{value!r} is not one of {known}')
        if self.verdict == 'PASS' and self.basis != 'supported':
            raise Invalid('a PASS needs supporting evidence')
        if self.verdict == 'FAIL' and self.basis not in ('contradicted', 'missing_evidence'):
            raise Invalid('a FAIL needs a contradiction or a missing answer')
        if self.basis == 'not_checked' and self.verdict != 'UNKNOWN':
            raise Invalid('a check that did not run is UNKNOWN')
        for dimension, state in self.verification:
            if dimension not in DIMENSIONS or state not in STATES or (dimension == 'interpretation' and state == 'verified'):
                raise Invalid(f'invalid verification {dimension}: {state}')
        if self.method == 'semantic' and (not self.judge or not self.packet):
            raise Invalid('a semantic finding names its judge and packet')

    @property
    def id(self):
        return f'{self.check or self.category}:{digest([self.category, self.location, self.claim, self.explanation, self.method], 10)}'

    @property
    def sources(self):
        return tuple(dict.fromkeys(e.source for e in self.evidence))

    @property
    def material(self):
        return self.severity in ('critical', 'major')

    def to_json(self):
        return dict(id=self.id, check=self.check, category=self.category, severity=self.severity, verdict=self.verdict, basis=self.basis, stage=self.stage, claim=self.claim, location=self.location,
                    evidence=[dict(source=e.source, text=e.text, supports=e.supports) for e in self.evidence], sources=list(self.sources), explanation=self.explanation, correction=self.correction,
                    method=self.method, verification=dict(self.verification), judge=self.judge, packet=self.packet)


def overall(findings):
    """The case verdict. First match wins. There is no score, and nothing at all is not a PASS."""
    material = [f for f in findings if f.material]
    if any(f.verdict == 'FAIL' for f in material):
        return 'FAIL'
    if not material or any(f.verdict == 'UNKNOWN' for f in material):
        return 'UNKNOWN'
    return 'PASS' if all(f.verdict == 'PASS' for f in findings) else 'PARTIAL'
