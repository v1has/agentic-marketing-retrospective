"""What would a fallible reader and judge do to the end result? A simulation with invented error rates, not a measurement of any model.

Errors are independent from case to case here. Real models repeat the same error on similar sentences, so real results scatter more.
  python -B -X utf8 -m calibration.sensitivity"""
import random

from . import development
from .cases import gold_judge, put, score
from .metrics import summary

# (reader drops a requirement, judge accepts a wrong sentence, judge rejects a right sentence)
RATES = ((0, 0, 0), (.1, 0, 0), (.3, 0, 0), (0, .1, 0), (0, .3, 0), (0, 0, .02), (0, 0, .05), (.1, .1, .02), (.2, .2, .05))
SHOWN = ('recall', 'unsafe_acceptance', 'false_positive_rate', 'abstention', 'verified_release')


def once(c, rates, dice):
    from evaluator.fixtures import reader
    drop, miss, alarm = rates
    reading = reader(*[q for q in c.requirements if dice.random() >= drop], question=c.request['question'])
    right = gold_judge(c)

    def judged(packet):
        body = right(packet)
        for x in body['judgments']:
            if x['verdict'] == 'PASS' and dice.random() < alarm:
                x.update(verdict='FAIL', basis='contradicted', explanation='Simulated false alarm.')
            elif x['verdict'] == 'FAIL' and dice.random() < miss:
                x.update(verdict='PASS', basis='supported', explanation='Simulated miss.')
        return body
    return score(c, put(c, reading, judged))


def simulate(rates, runs=10, seed=20261216):
    """Mean rates over several simulated runs."""
    dice, cases = random.Random(seed), development.build()
    found = [summary([once(c, rates, dice) for c in cases]) for _ in range(runs)]
    return {k: round(sum(s[k]['rate'] for s in found) / runs, 3) for k in SHOWN}


def main():
    print('drop  miss  alarm ', *(f'{k:>20}' for k in SHOWN))
    for r in RATES:
        s = simulate(r, 1 if not any(r) else 10)
        print('{:4.2f}  {:4.2f}  {:4.2f}  '.format(*r), *(f'{s[k]:20.3f}' for k in SHOWN))


if __name__ == '__main__':
    main()
