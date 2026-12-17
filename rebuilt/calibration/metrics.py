"""Measures for an evaluator that may abstain. UNKNOWN is never a detection and never an acceptance."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from math import sqrt

TRUTHS = ('correct', 'defective', 'ambiguous', 'insufficient')
DECISIVE = ('accept', 'reject')


def outcome(findings):
    """accept: a release would be allowed. reject: a material FAIL or PARTIAL. abstain: something material is open, and nothing material failed."""
    material = [f for f in findings if f.material]
    if any(f.verdict in ('FAIL', 'PARTIAL') for f in material):
        return 'reject'
    return 'accept' if material and all(f.verdict == 'PASS' for f in material) else 'abstain'


@dataclass(frozen=True)
class Result:
    name: str
    family: str
    truth: str
    outcome: str
    cluster: str = ''
    found: tuple = ()           # methods of the findings that name the labelled defect. Empty for a reject for another reason.
    claim: bool = True          # the labelled defect is one the channel under test can be asked about


def interval(hits, n, z=1.96):
    """Wilson score interval. It assumes independent cases, so it is too narrow when cases share a scenario."""
    if not n:
        return None
    p, d = hits / n, 1 + z * z / n
    mid, half = p + z * z / (2 * n), z * sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return max(0.0, (mid - half) / d), min(1.0, (mid + half) / d)


def share(hits, n):
    """None for an empty denominator: not measured is not zero."""
    return dict(hits=hits, of=n, rate=None if not n else round(hits / n, 4), interval=None if not n else tuple(round(x, 3) for x in interval(hits, n)))


def summary(results):
    by = defaultdict(Counter)
    for r in results:
        if r.truth not in TRUTHS or r.outcome not in (*DECISIVE, 'abstain'):
            raise ValueError(f'{r.name}: unknown label or outcome')
        by[r.truth][r.outcome] += 1
    good, bad = by['correct'], by['defective']
    open_ = by['ambiguous'] + by['insufficient']
    n, n_bad, n_good, n_open = len(results), sum(bad.values()), sum(good.values()), sum(open_.values())
    rejected = sum(c['reject'] for c in by.values())
    decided = sum(c[x] for c in by.values() for x in DECISIVE)
    precision, recall = share(bad['reject'], rejected), share(bad['reject'], n_bad)
    p, r = precision['rate'], recall['rate']
    return dict(
        cases=n, clusters=len({x.cluster or x.name for x in results}),
        recall=recall, localized_recall=share(sum(x.truth == 'defective' and x.outcome == 'reject' and bool(x.found) for x in results), n_bad),
        precision=precision, f1=None if not p or not r else round(2 * p * r / (p + r), 4),
        false_positive_rate=share(good['reject'], n_good), false_negative_rate=share(n_bad - bad['reject'], n_bad),       # an abstention is a miss here, and is also shown on its own below
        unsafe_acceptance=share(bad['accept'], n_bad), defect_left_open=share(bad['abstain'], n_bad),
        unsupported_acceptance=share(open_['accept'], n_open), correct_abstention=share(open_['abstain'], n_open),
        abstention=share(n - decided, n), decisive_coverage=share(decided, n),
        decisive_accuracy=share(good['accept'] + bad['reject'], decided),                                                 # deciding an open case is a wrong decision
        verified_release=share(good['accept'], n_good), accepted_that_are_correct=share(good['accept'], sum(c['accept'] for c in by.values())))


def by_channel(results):
    """Which kind of check named the labelled defect. One case can count for more than one."""
    bad = [r for r in results if r.truth == 'defective']
    return {m: share(sum(m in r.found for r in bad), len(bad)) for m in ('deterministic', 'semantic')}


def requirement_scores(pairs):
    """pairs of (gold, read), each a list of evaluator requirements. Compared by type and fields, never by wording. `read` is None if there is no usable reading, which is never right."""
    hit = gold_n = read_n = exact = ambiguous = kept = 0
    for gold, read in pairs:
        usable, read = read is not None, read or []
        a, b = Counter(q.key for q in gold if q.kind != 'context'), Counter(q.key for q in read if q.kind != 'context')
        hit, gold_n, read_n, exact = hit + sum((a & b).values()), gold_n + sum(a.values()), read_n + sum(b.values()), exact + (usable and a == b)
        wide = [q for q in gold if q.ambiguous]
        ambiguous, kept = ambiguous + len(wide), kept + sum(any(q.ambiguous and q.type == g.type for q in read) for g in wide)
    return dict(recall=share(hit, gold_n), precision=share(hit, read_n), whole_reading_right=share(exact, len(pairs)), ambiguity_noticed=share(kept, ambiguous))


def attribution_scores(pairs):
    """pairs of (gold record IDs, record IDs named for the defect)."""
    return dict(any_right=share(sum(bool(set(a) & set(b)) for a, b in pairs), len(pairs)), none_wrong=share(sum(bool(b) and set(b) <= set(a) for a, b in pairs), len(pairs)))


def agreement(runs):
    """runs: {repetition: {case: outcome}}. Share of cases with the same outcome every time."""
    runs = list(runs.values())
    names = set.intersection(*(set(x) for x in runs)) if runs else set()
    return share(sum(len({x[n] for x in runs}) == 1 for n in names), len(names))
