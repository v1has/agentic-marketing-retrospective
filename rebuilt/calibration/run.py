"""Offline measurements on the development cases.
  python -B -X utf8 -m calibration.run            summary
  python -B -X utf8 -m calibration.run --cases    every case that did not end as labelled"""
import json
import sys
from collections import Counter

from . import development
from .cases import gold_judge, gold_reading, put, score
from .metrics import by_channel, summary

# What each setup may conclude. Only the first is a measurement of something that exists today.
SETUPS = {'code only': lambda c: put(c), 'perfect reading, no judge': lambda c: put(c, gold_reading(c)), 'perfect reading and judge (ceiling)': lambda c: put(c, gold_reading(c), gold_judge(c))}


def results(cases, setup):
    return [score(c, SETUPS[setup](c)) for c in cases]


def main():
    cases = development.build()
    print('cases', len(cases), dict(Counter(c.truth for c in cases)))
    for name in SETUPS:
        found = results(cases, name)
        print(f'\n== {name}')
        for k, v in summary(found).items():
            print(f'  {k:28}', v if not isinstance(v, dict) else f"{v['hits']}/{v['of']}  {v['rate']}  {v['interval']}")
        print('  named by', {k: f"{v['hits']}/{v['of']}" for k, v in by_channel(found).items()})
        if '--cases' in sys.argv:
            good = dict(correct='accept', defective='reject')
            for r in found:
                if r.outcome != good.get(r.truth, 'abstain') or (r.truth == 'defective' and not r.found):
                    print('   ', r.family, '|', r.name, r.truth, '->', r.outcome, r.found)


if __name__ == '__main__':
    main()
