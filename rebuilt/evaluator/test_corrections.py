"""One group of tests for each of the seven corrections after Phase 3. They fail on the tag evaluator-phase3-baseline.
Below them, one for each structural defect that the independent pilot showed. Those fail on the tag evaluator-pilot-baseline. All cases are invented and share nothing with the benchmark.
Run from code/: python -B -X utf8 -m unittest evaluator.test_corrections"""
import json
import unittest

from .claims import worded
from .evaluate import evaluate
from .fixtures import answer, approve, q, reader, world
from .judge import Offline, Scripted
from .reading import from_production
from .records import Case, Store
from .schema import Observation

TEXT = 'ad_3 gets $120 in East.'
PLAN = {'ad_3/scope_1': 120}


def run(ask='Where do we put the money?', plan=PLAN, text=TEXT, need=(), judged=approve, trace=None, change=None, **row):
    request, store = world(ask, budget=200, caps=(120, 90), ads=[('ad_3', 1, 50, 2), ('ad_8', 2, 40, 3)])
    a = answer(request, store, plan, text, **row)
    if change:
        change(a)
    seen = Scripted({'judge_statements': judged})
    return evaluate(request, a, store, reader=Scripted({'read_requirements': reader(*need, question=ask)}), judge=seen, trace=trace), seen.seen[0]


def cite(*refs):
    return lambda a: a.update(evidence_refs_json=json.dumps([dict(source_id=i, detail=d) for i, d in refs]))


def material(e, *verdicts):
    return [f for f in e.findings if f.material and f.verdict in verdicts]


class Corrections(unittest.TestCase):
    def test_1_the_judge_sees_what_a_citation_claims(self):
        false = 'ad_3 closed 90 sales'
        refs = cite(('outcome-report_1', false), ('case_1', 'The request'))
        e, packet = run(change=refs)
        self.assertIn(f'outcome-report_1: {false}', dict(packet.claims).values())
        self.assertEqual(dict(packet.evidence)['outcome-report_1']['record'][0]['count'], 50)
        claim = f'outcome-report_1: {false}'
        e, _ = run(change=refs, judged=lambda p: approve(p, **{claim: dict(verdict='FAIL', basis='contradicted', category='numerical', severity='major', explanation='It shows 50.')}))
        self.assertTrue([f for f in material(e, 'FAIL') if f.location == 'evidence_refs_json[0].detail'])

    def test_1_a_record_after_the_cutoff_is_not_shown(self):
        request, store = world('Where do we put the money?', budget=200, caps=(120, 90), ads=[('ad_3', 1, 50, 2), ('ad_8', 2, 40, 3)])
        seen, a = Scripted({}), answer(request, store, {}, 'Nothing is booked.')
        request = dict(request, as_of='2030-01-20')         # the outcome reports are from February
        cite(('outcome-report_1', '50 sales'))(a)
        evaluate(request, a, store, judge=seen)
        self.assertEqual(dict(seen.seen[-1].evidence)['outcome-report_1'].keys(), {'dated', 'usable', 'why'}, 'only that it is too late')

    def test_2_a_gap_has_a_place(self):
        gap = 'Nothing the client needs for this decision is missing from the answer'
        e, packet = run()
        self.assertEqual(dict(packet.claims)['m0'], gap)
        e, _ = run(judged=lambda p: approve(p, **{gap: dict(verdict='FAIL', basis='missing_evidence', category='completeness', severity='major', explanation='The open check is not mentioned.')}))
        self.assertEqual([f.category for f in material(e, 'UNKNOWN')], ['completeness'])
        e, _ = run(judged=lambda p: dict(judgments=[x for x in approve(p)['judgments'] if x['claim'] != 'm0']))
        self.assertEqual(e.verdict, 'UNKNOWN', 'a judge that skips the question leaves it open')

    def test_3_a_funded_result_is_cited(self):
        e, _ = run(change=cite(('case_1', 'The request'), ('secondary-report_1', 'ad_3 in East'), ('secondary-report_2', 'ad_8 in West')))
        f, = material(e, 'FAIL')
        self.assertEqual((f.check, f.correction), ('citations', 'Cite outcome-report_1'))

    def test_4_metrics_are_exact_to_the_cent(self):
        def put(value):
            def change(a):
                x = json.loads(a['decision_metrics_json'])
                next(m for m in x if m['ad_variant_id'] == 'ad_8')['primary']['value'] = value
                a['decision_metrics_json'] = json.dumps(x)
            return [f for f in material(run(change=change)[0], 'FAIL') if f.check == 'metrics']
        self.assertTrue(put(3) and put(2) and put(2.4))
        self.assertFalse(put(2.5) or put(2.504))

    def test_5_the_judge_can_name_the_cutoff_and_a_missed_request(self):
        for category in ('temporal', 'requirements'):
            e, _ = run(judged=lambda p: approve(p, **{TEXT: dict(verdict='FAIL', basis='contradicted', category=category, severity='major', explanation='x')}))
            self.assertEqual([f.category for f in material(e, 'FAIL')], [category])

    def test_6_an_answer_can_pass_without_a_trace(self):
        e, _ = run()
        self.assertFalse(material(e, 'UNKNOWN', 'FAIL', 'PARTIAL'))
        self.assertEqual([f.check for f in e.findings if f.verdict != 'PASS'], ['comparison'], 'one note remains: nobody compared the readings')
        room = 'Use all the room the caps allow.'
        e, _ = run(ask=room, plan={'ad_3/scope_1': 120, 'ad_8/scope_2': 80}, text='ad_3 gets $120 and ad_8 gets $80.', need=[q('fill_room', room)])
        self.assertFalse(material(e, 'UNKNOWN', 'FAIL'), 'our own plan shows that the instruction is followed')

    def test_7_blame_names_our_own_reading_as_a_possible_cause(self):
        cap = 'Cap ad_3 at $70 overall.'
        e, _ = run(ask=cap, need=[q('ad_cap', cap, ad='ad_3', amount=70)])
        wrong = [f for f in material(e, 'FAIL') if f.method == 'semantic']
        self.assertTrue(wrong and all('only if our own reading' in f.explanation for f in wrong))


GAP = 'Nothing the client needs for this decision is missing from the answer'
missing = lambda p: approve(p, **{GAP: dict(verdict='FAIL', basis='missing_evidence', category='completeness', severity='major', explanation='Something is missing.')})


def put(request, store, plan, text, need=(), judged=approve, observations=(), change=None, read=True, **row):
    a = answer(request, store, plan, text, **row)
    if change:
        change(a)
    seen = Scripted({'judge_statements': judged})
    e = evaluate(request, a, store, observations=observations, reader=Scripted({'read_requirements': reader(*need, question=request['question'])}) if read else Offline(), judge=seen)
    return e, dict(seen.seen[0].evidence)


def two(ask='Where do we put the money?', **more):
    return world(ask, **{**dict(budget=200, caps=(120, 90), ads=[('ad_3', 1, 50, 2), ('ad_8', 2, 40, 3)]), **more})


class PilotDefects(unittest.TestCase):
    def test_numbers_in_words_are_numbers(self):
        for text, n in (('thirty dollars', 30), ('sixty-five percent', 65), ('one hundred and twenty', 120), ('two thousand five hundred', 2500), ('a hundred', 100)):
            self.assertIn(n, worded(text), text)
        self.assertEqual(worded('five, ten or twenty'), {5, 10, 20})
        self.assertEqual(worded('no more than this'), set())
        ask = 'Cap ad_3 at seventy dollars.'
        for amount, faults in ((70, 0), (80, 1)):
            e, _ = put(*two(ask), {'ad_3/scope_1': 70, 'ad_8/scope_2': 0}, 'ad_3 gets $70.', [q('ad_cap', ask, ad='ad_3', amount=amount)])
            self.assertEqual(len(e.reading.faults), faults)

    def test_an_ad_from_our_markets_may_be_cited_as_excluded(self):
        def other(where):
            request, store = two()
            t = {**store.t, 'ads': [*store.t['ads'], dict(store.t['ads'][0], ad_id='ad_9', campaign_id='campaign_7', ad_source='partner')],
                 'delivery_report': [*store.t['delivery_report'], dict(store.t['delivery_report'][0], delivery_id='delivery_9', ad_id='ad_9', scope_id=where)]}
            e, seen = put(request, Store(t, store.briefs), PLAN, TEXT, refs=[dict(source_id='ad_9', detail='Partner ad, not bookable')])
            return [f for f in material(e, 'FAIL') if f.check == 'citations'], seen
        failed, seen = other('scope_1')
        self.assertEqual((failed, seen['ad_9']['record'][0]['campaign_id']), ([], 'campaign_7'))
        failed, seen = other('scope_77')
        self.assertTrue(failed and 'ad_9' not in seen, 'an ad that never ran here stays out')

    def test_the_judge_sees_the_facts_that_the_answer_may_use(self):
        request, store = two(objective='net_value', value='10')
        request['incentive_cost_usd'] = '3'
        _, seen = put(request, store, PLAN, TEXT)
        self.assertEqual((seen['case_1']['outcome_value_usd'], seen['case_1']['incentive_cost_usd'], seen['ad_3/scope_1']['button']), ('10', '3', 'Buy'))
        self.assertEqual(seen['booking']['reported_in_data_fields'], ['ad_3/scope_1', 'ad_8/scope_2'])
        _, seen = put(request, store, PLAN, TEXT, change=lambda a: a.update(decision_metrics_json='[]'))
        self.assertEqual(seen['booking']['reported_in_data_fields'], [])
        _, seen = put(*two(later=[(1, 77)]), PLAN, 'ad_3 gets $120. outcome-report_19 came too late.')
        self.assertFalse(seen['outcome-report_19']['usable'])
        self.assertNotIn('77', str(seen['outcome-report_19']))

    def test_numbers_inside_names(self):
        """The share of a split and the size of a pack are in the records, only joined to other characters."""
        request, store = two(tests=[('arm_1', 'delivery_1', 'picture'), ('arm_2', 'delivery_2', 'picture')])
        for x in store.t['ab_tests']:
            x['assignment_method'] = 'randomized_60_40'
        store.t['ads'][0]['ad_copy'] = 'The 24-pack.'
        tests = [dict(status='analyzed', comparison_id='ab-test_1', arms=['arm_1', 'arm_2'], varied=['picture'], held_fixed=['spend'], finding='The split was 60/40.')]
        text = 'ad_3 gets $120 in East. The split was 60/40. ad_3 sells the 24-pack.'
        e, seen = put(request, store, PLAN, text, tests=tests)
        self.assertEqual((seen['figures_no_record_explains'], material(e, 'UNKNOWN', 'FAIL')), ([], []))
        e, _ = put(request, store, PLAN, text, tests=tests, judged=lambda p: dict(judgments=[dict(x, evidence=['ab-test_1'], figures=[dict(text='60/40', evidence=['ab-test_1'])]) if 'split' in x['quote'] else x for x in approve(p)['judgments']]))
        self.assertFalse(material(e, 'UNKNOWN', 'FAIL'))
        _, seen = put(request, store, PLAN, 'ad_3 gets $120 in East. It sold 24 packs at 70/30.', tests=tests)
        self.assertEqual(seen['figures_no_record_explains'], ['24', '30', '70'], 'a number that only looks similar is still asked about')

    def test_exact_spend(self):
        ask = 'Spend exactly $150.'
        need = [q('spend_exactly', ask, amount=150)]
        e, _ = put(*two(ask), {'ad_3/scope_1': 120, 'ad_8/scope_2': 30}, 'ad_3 gets $120 and ad_8 gets $30.', need)
        self.assertFalse(material(e, 'UNKNOWN', 'FAIL', 'PARTIAL'))
        for plan in ({'ad_3/scope_1': 120}, {'ad_3/scope_1': 60, 'ad_8/scope_2': 90}, {'ad_3/scope_1': 120, 'ad_8/scope_2': 40}):
            self.assertTrue(material(put(*two(ask), plan, 'See the table.', need)[0], 'FAIL'), plan)
        ask = 'Spend exactly $900.'
        e, _ = put(*two(ask), PLAN, TEXT, [q('spend_exactly', ask, amount=900)])
        self.assertEqual((e.verdict, material(e, 'FAIL')), ('UNKNOWN', []), 'a target that nobody can reach is a question to the client')
        e, _ = put(*two('Try to spend $150.'), PLAN, TEXT, [q('spend_exactly', 'Try to spend $150.', as_kind='preference', amount=150)])
        self.assertEqual((e.verdict, material(e, 'FAIL')), ('UNKNOWN', []), 'a wish is no target')

    def test_a_stated_result_with_the_least_money(self):
        ask = 'We need at least 30 sales for as little money as possible.'
        need = [q('min_outcomes', ask, count=30), q('least_spend', ask)]
        world_ = two(ask, objective='max_confirmed_outcomes')
        e, _ = put(*world_, {'ad_3/scope_1': 60}, 'ad_3 gets $60.', need)
        self.assertFalse(material(e, 'UNKNOWN', 'FAIL', 'PARTIAL'))
        for spend in (50, 120):
            self.assertTrue(material(put(*world_, {'ad_3/scope_1': spend}, f'ad_3 gets ${spend}.', need)[0], 'FAIL'), spend)

    def test_a_minimum_of_past_results_is_another_rule(self):
        """Production means results that an ad already has. The public contract means the projection of the plan."""
        ask = 'Only use ads with at least 45 sales.'
        e, _ = put(*two(ask), PLAN, TEXT, [q('min_history', ask, count=45)])
        self.assertFalse(material(e, 'UNKNOWN', 'FAIL'))
        self.assertTrue(material(put(*two(ask), {'ad_8/scope_2': 90}, 'ad_8 gets $90.', [q('min_history', ask, count=45)])[0], 'FAIL'))
        self.assertEqual([x.type for x in from_production([dict(type='min_outcomes', count=45, quote=ask)], Case(*two(ask))).requirements], ['min_history'])

    def test_a_suspected_gap_is_open_and_a_shown_gap_fails(self):
        e, _ = put(*two(), PLAN, TEXT, judged=missing)
        self.assertEqual((e.verdict, material(e, 'FAIL')), ('UNKNOWN', []))
        # ad_5 is cheaper than the funded ad and fails its audit, and the text is silent about it.
        ads = [('ad_3', 1, 50, 2), ('ad_5', 2, 80, 30)]
        e, _ = put(*two(ads=ads), PLAN, TEXT, judged=missing)
        self.assertEqual([f.category for f in material(e, 'FAIL')], ['completeness'])
        e, _ = put(*two(ads=ads), PLAN, TEXT + ' ad_5 had too many refunds.', judged=missing)
        self.assertEqual(material(e, 'FAIL'), [])

    def test_a_correct_audit_without_its_source(self):
        """Where no money depends on it and the data fields are right, the missing citation is minor. With money it stays a failed safety check."""
        e, _ = put(*two(), PLAN, TEXT, drop=['secondary-report_2'])
        self.assertEqual(([f.severity for f in e.findings if f.check == 'audits' and f.verdict != 'PASS'], material(e, 'FAIL', 'PARTIAL')), (['minor'], []))
        self.assertTrue(material(put(*two(), PLAN, TEXT, drop=['secondary-report_1'])[0], 'FAIL'))
        e, _ = put(*two(), PLAN, TEXT, drop=['secondary-report_2'], change=lambda a: a.update(decision_metrics_json=json.dumps(json.loads(a['decision_metrics_json'])[:1])))
        self.assertTrue(material(e, 'FAIL'), 'reported nowhere')

    def test_nobody_has_looked_at_the_ad(self):
        ask = 'Only use ads that show a dog.'
        need = [q('creative_condition', ask, text='shows a dog')]
        e, _ = put(*two(ask), {}, 'Nobody has looked at the ads, so nothing is booked.', need)
        self.assertEqual((e.verdict, material(e, 'FAIL')), ('UNKNOWN', []), 'booking nothing is safe, and whether it is right depends on the picture')
        seen = lambda a, b: [Observation('ad_3', 'shows a dog', a, 'ad_3', 'human'), Observation('ad_8', 'shows a dog', b, 'ad_8', 'human')]
        self.assertEqual(material(put(*two(ask), {}, 'No ad shows a dog.', need, observations=seen(False, False))[0], 'UNKNOWN', 'FAIL'), [])
        self.assertTrue(material(put(*two(ask), {}, 'No ad shows a dog.', need, observations=seen(True, False))[0], 'FAIL'))

    def test_code_alone_does_not_decide_which_stated_value_counts(self):
        ask = 'Count each ad_8 sale as $20.'
        def value(n):
            def change(a):
                x = json.loads(a['decision_metrics_json'])
                x[1]['primary']['value'] = n
                a['decision_metrics_json'] = json.dumps(x)
            e, _ = put(*two(ask, objective='net_value', value='10'), {'ad_8/scope_2': 90}, 'ad_8 gets $90.', change=change, read=False)
            return [f.verdict for f in e.findings if f.check == 'metrics' and f.verdict != 'PASS']
        self.assertEqual((value(700), value(300), value(555)), (['UNKNOWN'], [], ['FAIL']))


if __name__ == '__main__':
    unittest.main()
