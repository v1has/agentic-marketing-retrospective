"""Bounded exact vertex enumeration and branch-and-bound on rational relaxations."""

from dataclasses import dataclass
from fractions import Fraction as F
from itertools import combinations
from time import monotonic


class Interrupted(Exception):
    pass


class Work:
    def __init__(self, limits):
        self.limits = limits
        self.deadline = None if limits.seconds is None else monotonic() + limits.seconds
        self.nodes = self.active_sets = 0

    def clock(self):
        if self.deadline is not None and monotonic() >= self.deadline:
            raise Interrupted("wall_clock_limit")

    def node(self):
        self.clock()
        if self.nodes >= self.limits.nodes:
            raise Interrupted("node_limit")
        self.nodes += 1

    def active_set(self):
        self.clock()
        if self.active_sets >= self.limits.active_sets:
            raise Interrupted("active_set_limit")
        self.active_sets += 1


def dot(coefficients, values):
    return sum((a * v for a, v in zip(coefficients, values) if a and v), F())


def intersection(rows):
    """Exact elimination. A dependent row set is not a vertex certificate."""
    matrix = [[*coefficients, right] for coefficients, right in rows]
    n = len(matrix)
    for i in range(n):
        pivot = next((j for j in range(i, n) if matrix[j][i]), None)
        if pivot is None:
            return None
        matrix[i], matrix[pivot] = matrix[pivot], matrix[i]
        divisor = matrix[i][i]
        matrix[i] = [v / divisor for v in matrix[i]]
        for j in range(i + 1, n):
            factor = matrix[j][i]
            if factor:
                matrix[j] = [v - factor * w for v, w in zip(matrix[j], matrix[i])]
    answer = [F()] * n
    for i in reversed(range(n)):
        answer[i] = matrix[i][-1] - dot(matrix[i][i + 1:n], answer[i + 1:])
    return tuple(answer)


def independent(rows):
    """A maximal independent subset. Elimination keeps the first of any dependent rows."""
    kept, reduced = [], []
    for coefs, rhs in rows:
        rest = list(coefs)
        for pivot, row in reduced:
            if rest[pivot]:
                factor = rest[pivot]
                rest = [v - factor * w for v, w in zip(rest, row)]
        pivot = next((i for i, v in enumerate(rest) if v), None)
        if pivot is not None:
            reduced.append((pivot, [v / rest[pivot] for v in rest]))
            kept.append((coefs, rhs))
    return kept


def vertices(rows, bounds, work):
    """Enumerate every vertex of a compact polytope after substituting fixed variables.

    At a vertex, k general rows hold with equality and the other n-k variables sit on a bound.
    Equality rows are active everywhere, so only supersets of them are tried.
    """
    work.clock()
    if any(lo > hi for lo, hi in bounds):
        return
    live = tuple(i for i, (lo, hi) in enumerate(bounds) if lo < hi)
    fixed = [lo if lo == hi else F() for lo, hi in bounds]
    box = [bounds[i] for i in live]
    reduced = {}
    for coefs, rhs in rows:
        rhs -= dot(coefs, fixed)
        coefs = tuple(coefs[i] for i in live)
        minimum = sum(c * (lo if c >= 0 else hi) for c, (lo, hi) in zip(coefs, box))
        if minimum > rhs:
            return
        maximum = sum(c * (hi if c >= 0 else lo) for c, (lo, hi) in zip(coefs, box))
        if maximum > rhs:
            scale = abs(next(c for c in coefs if c))
            key, rhs = tuple(c / scale for c in coefs), rhs / scale
            reduced[key] = min(rhs, reduced.get(key, rhs))
    n, general = len(live), sorted(reduced.items())
    # A row and its negation with opposite limits are one equality. Crossed limits leave nothing.
    opposite = {key: reduced.get(tuple(-c for c in key)) for key in reduced}
    if any(opposite[key] is not None and opposite[key] < -rhs for key, rhs in general):
        return
    equal = independent([(key, rhs) for key, rhs in general if opposite[key] == -rhs])
    loose = [(key, rhs) for key, rhs in general if opposite[key] != -rhs]
    ends = [[tuple(sorted((c * lo, c * hi))) for c, (lo, hi) in zip(key, box)] for key, _ in general]
    start = [(sum((e[0] for e in row), F()), sum((e[1] for e in row), F())) for row in ends]
    limits = [rhs for _, rhs in general]
    seen = set()

    def place(i, chosen, span, tight, active):
        """Put variable i on a bound or leave it to the active rows. Abandon partial sets that cannot reach a vertex."""
        work.active_set()
        need = len(active) - chosen.count(None)
        if i == n:
            free = [j for j, v in enumerate(chosen) if v is None]
            point = list(chosen)
            if free:
                solved = intersection([(tuple(key[j] for j in free), rhs - sum((c * v for c, v in zip(key, chosen) if c and v), F()))
                                       for key, rhs in active])
                if solved is None:
                    return
                for j, value in zip(free, solved):
                    if not box[j][0] <= value <= box[j][1]:
                        return
                    point[j] = value
            point = tuple(point)
            if point not in seen and all(dot(key, point) <= rhs for key, rhs in general):
                seen.add(point)
                yield point
            return
        if need:
            yield from place(i + 1, (*chosen, None), span, tight, active)
        if n - i > need:
            for value in box[i]:
                after = []
                for row, key_rhs in enumerate(general):
                    low, high = span[row]
                    c = key_rhs[0][i]
                    if c:
                        low, high = low - ends[row][i][0] + c * value, high - ends[row][i][1] + c * value
                        if low > limits[row] or (row in tight and high < limits[row]):
                            break
                    after.append((low, high))
                else:
                    yield from place(i + 1, (*chosen, value), after, tight, active)

    position = {key: row for row, (key, _) in enumerate(general)}
    for k in range(len(equal), min(n, len(equal) + len(loose)) + 1):
        for extra in combinations(loose, k - len(equal)):
            active = (*equal, *extra)
            for point in place(0, (), start, {position[key] for key, _ in active}, active):
                for i, value in zip(live, point):
                    fixed[i] = value
                yield tuple(fixed)


def restrict(bounds, i, low=None, high=None):
    lo, hi = bounds[i]
    return bounds[:i] + ((lo if low is None else max(lo, low), hi if high is None else min(hi, high)),) + bounds[i + 1:]


@dataclass
class Search:
    point: tuple | None
    score: tuple | None
    upper: tuple | None
    stop: str

    @property
    def complete(self):
        return self.stop == "exhausted"


def search(program, work, rank, accept, rows=(), bounds=None, seed=None):
    """Each queued subtree inherits a proven relaxation bound, if one is available."""
    stack = [(program.bounds if bounds is None else bounds, None)]
    best, best_score = seed, None if seed is None else rank(seed)
    unfinished = ()  # bound of the node being examined, until its children or its solution are recorded
    try:
        while stack:
            unfinished = ()
            work.clock()
            bounds, inherited = stack.pop()
            if inherited is not None and best_score is not None and inherited <= best_score:
                continue
            unfinished = (inherited,)
            work.node()
            bounds = program.tighten(bounds)
            point, upper = None, None
            for vertex in vertices((*program.rows, *rows), bounds, work):
                score = rank(vertex)
                if score is not None and (upper is None or score > upper):
                    point, upper = vertex, score
            if point is None or (best_score is not None and upper <= best_score):
                continue
            branches = program.branches(bounds, point)
            if branches is not None:
                stack.extend((branch, upper) for branch in reversed(branches))
            else:
                accept(point, upper)
                best, best_score = point, upper
    except Interrupted as exc:
        pending = [*unfinished, *(bound for _, bound in stack)]
        upper = None if None in pending else max([*pending, *([best_score] if best_score is not None else [])])
        return Search(best, best_score, upper, str(exc))
    return Search(best, best_score, best_score, "exhausted")
