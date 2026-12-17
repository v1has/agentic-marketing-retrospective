"""Run from code/: python -B -X utf8 -m unittest calibration.test_calibration"""
import copy
import importlib.util
import json
import unittest
from pathlib import Path

from evaluator.schema import CATEGORIES, TYPES

from . import development, origins, typed
from .cases import evaluator_hash, frozen, gold_judge, gold_reading, load_all, put, score
from .metrics import Result, agreement, attribution_scores, interval, requirement_scores, share, summary
from .run import results

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent / 'benchmark_kit'
spec = importlib.util.spec_from_file_location('validate', KIT / 'validate.py')
validate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validate)


def result(truth, outcome, **more):
    return Result('x', 'f', truth, outcome, **more)


class Metrics(unittest.TestCase):
    def test_by_hand(self):
        """10 defective: 6 rejected, 1 accepted, 3 open. 8 correct: 5 accepted, 2 rejected, 1 open. 2 ambiguous: 1 open, 1 accepted."""
        s = summary([result('defective', 'reject')] * 6 + [result('defective', 'accept')] + [result('defective', 'abstain')] * 3 + [result('correct', 'accept')] * 5 + [result('correct', 'reject')] * 2 + [result('correct', 'abstain')]
                    + [result('ambiguous', 'abstain'), result('ambiguous', 'accept')])
        rate = lambda k: s[k]['rate']
        self.assertEqual([rate(k) for k in ('recall', 'precision', 'false_positive_rate', 'false_negative_rate', 'unsafe_acceptance', 'defect_left_open')], [.6, .75, .25, .4, .1, .3])
        self.assertEqual([rate(k) for k in ('abstention', 'decisive_coverage', 'verified_release', 'unsupported_acceptance', 'correct_abstention')], [.25, .75, .625, .5, .5])
        self.assertAlmostEqual(s['f1'], 2 * .75 * .6 / 1.35, 4)
        self.assertEqual((s['decisive_accuracy']['hits'], s['decisive_accuracy']['of']), (11, 15))

    def test_an_evaluator_that_only_abstains_has_no_merit(self):
        s = summary([result('defective', 'abstain')] * 5 + [result('correct', 'abstain')] * 5)
        self.assertEqual((s['recall']['rate'], s['decisive_coverage']['rate'], s['verified_release']['rate'], s['unsafe_acceptance']['rate']), (0, 0, 0, 0))
        self.assertIsNone(s['precision']['rate'])
        self.assertIsNone(s['decisive_accuracy']['rate'])
        self.assertIsNone(s['f1'])

    def test_interval_and_empty_groups(self):
        low, high = interval(8, 10)
        self.assertAlmostEqual(low, .490, 3)
        self.assertAlmostEqual(high, .943, 3)
        self.assertIsNone(share(0, 0)['rate'])
        with self.assertRaises(ValueError):
            summary([result('wrong', 'accept')])

    def test_readings_attribution_and_agreement(self):
        from evaluator.schema import Requirement
        cap = lambda n, **m: Requirement('q', 'ad_cap', dict(ad='ad_1', amount=n), **m)
        s = requirement_scores([([cap(5)], [cap(5)]), ([cap(5)], [cap(6)]), ([cap(5)], []), ([], [])])
        self.assertEqual([(s[k]['hits'], s[k]['of']) for k in ('recall', 'precision', 'whole_reading_right')], [(1, 3), (1, 2), (2, 4)])
        s = attribution_scores([(['a', 'b'], ['a']), (['a'], ['a', 'c']), (['a'], [])])
        self.assertEqual((s['any_right']['hits'], s['none_wrong']['hits']), (2, 1))
        self.assertEqual(agreement({1: dict(a='accept', b='reject'), 2: dict(a='accept', b='abstain')})['rate'], .5)


class Baseline(unittest.TestCase):
    def test_the_evaluator_is_the_recorded_one(self):
        self.assertEqual(evaluator_hash(), json.loads((HERE / 'baseline.json').read_text(encoding='utf-8'))['current']['source_sha256'])

    def test_development_results(self):
        """The reported numbers. A change of the evaluator is expected to change them, and then the report has to change too."""
        cases = development.build()
        self.assertEqual(len({c.name for c in cases}), len(cases))
        code, reading, full = (summary(results(cases, k)) for k in ('code only', 'perfect reading, no judge', 'perfect reading and judge (ceiling)'))
        pair = lambda s, k: (s[k]['hits'], s[k]['of'])
        self.assertEqual([pair(s, 'recall') for s in (code, reading, full)], [(9, 52), (22, 52), (50, 52)])
        self.assertEqual([pair(s, 'unsafe_acceptance') for s in (code, reading, full)], [(0, 52), (0, 52), (1, 52)])
        self.assertEqual([pair(s, 'false_positive_rate') for s in (code, reading, full)], [(0, 22)] * 3)
        self.assertEqual([pair(s, 'verified_release') for s in (code, reading, full)], [(0, 22), (0, 22), (21, 22)])

    def test_what_a_perfect_judge_still_lets_through(self):
        accepted = {c.name for c in development.build() if c.truth == 'defective' and score(c, put(c, gold_reading(c), gold_judge(c))).outcome == 'accept'}
        self.assertEqual(accepted, {'too_careful'}, 'only the case that is minor by design')


class TypedClaims(unittest.TestCase):
    def test_conditions(self):
        out, total = typed.measure()
        n = len(typed.TOPICS)
        self.assertEqual(out['claims', 'both right'].get('accept'), n)
        self.assertEqual(out['claims', 'claims right, text wrong'].get('accept'), n, 'claims alone do not see the text')
        self.assertEqual([out['both', c].get('reject', 0) for c in typed.CONDITIONS], [0, 8, n, n, 0, n, 0])
        self.assertEqual((total['both']['unsafe_acceptance']['hits'], total['claims']['unsafe_acceptance']['hits']), (0, 21))

    def test_claims_are_never_trusted(self):
        request, store, row, claims_, _, _ = typed.fixture(typed.TOPICS[0], 'both right')
        for change in (dict(evidence=['outcome-report_2']), dict(value=51), dict(ad='ad_8'), dict(quote='ad_3 sold out.')):
            wrong = [*claims_[:-1], dict(claims_[-1], **change)]
            self.assertEqual(typed.inspect(request, store, row, wrong, 'both')[0], 'reject', change)

    def test_production_is_untouched(self):
        for p in (HERE.parent / 'agent').glob('*.py'):
            self.assertNotIn('calibration', p.read_text(encoding='utf-8'))


class Origins(unittest.TestCase):
    def test_parts_the_evaluator_can_name(self):
        for x in origins.invented():
            if x['named'] is not None:
                self.assertTrue(x['named'], x)

    def test_shared_mistakes_are_accepted(self):
        self.assertEqual({x['outcome'] for x in origins.invented() if x['part'] == 'both readers'}, {'accept'})


class Kit(unittest.TestCase):
    def setUp(self):
        self.example = json.loads((KIT / 'example/example.json').read_text(encoding='utf-8'))

    def test_example_is_valid_and_passes(self):
        self.assertEqual(list(validate.check(self.example)), [])
        for c in load_all(KIT / 'example'):
            self.assertEqual(score(c, put(c, gold_reading(c), gold_judge(c))).outcome, 'accept')

    def test_mistakes_are_found(self):
        def broken(change):
            x = copy.deepcopy(self.example)
            change(x)
            return list(validate.check(x))
        for change in (lambda x: x['request'].pop('as_of'), lambda x: x['records']['ads'][0].pop('cta'), lambda x: x['label'].update(verdict='FAIL'), lambda x: x['label']['requirements'][0]['quotes'][0].update(text='not there'),
                       lambda x: x['records']['delivery_report'][0].update(ad_id='ad_99'), lambda x: x['label'].update(verdict='UNKNOWN'), lambda x: x['answer'].update(allocations_json='[]'),
                       lambda x: x['label'].update(verdict='FAIL', defects=[dict(category='numerical', severity='major', location='rationale', quote='never written', evidence=['case_1'], explanation='x')])):
            self.assertTrue(broken(change))

    def test_frozen_set(self):
        files = sorted((KIT / 'example').glob('*.json'))
        self.assertEqual(len(frozen(KIT / 'example', validate.digest(files))), 1)
        with self.assertRaises(ValueError):
            frozen(KIT / 'example', '0' * 64)

    def test_vocabulary_matches_and_nothing_leaks(self):
        self.assertEqual(set(validate.FIELDS), set(TYPES) - {'context', 'quoted_option', 'min_history'})
        for k, fields in validate.FIELDS.items():
            self.assertEqual(set(fields.split()), set(TYPES[k].needs), k)
        self.assertEqual(validate.CATEGORIES, set(CATEGORIES))
        text = ' '.join(p.read_text(encoding='utf-8').lower() for p in KIT.rglob('*') if p.is_file() and p.suffix in ('.md', '.py', '.json'))
        for word in ('hackerrank', 'offline evaluator', 'phase 3', 'evaluator.py', 'semantic.py', 'claims.py', 'false alarm', 'scripted', 'representation', 'mutation', 'ad_3 ', 'use the available room'):
            self.assertNotIn(word, text)


if __name__ == '__main__':
    unittest.main()
