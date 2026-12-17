"""The independent evaluator on invented cases. No network, no key and no private file is needed.
Run from code/: python -B -X utf8 -m unittest evaluator.test_evaluator"""
import ast
import contextlib
import csv
import io
import json
import random
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path

from optimizer.oracle import best as oracle

from . import semantic, unseen
from .__main__ import REPLIES, main, make_demo
from .checks import near
from .compare import compare, plan
from .evaluate import CHECKS, dump, evaluate
from .fixtures import ASK, EAST, GOOD, ONE, WEST, answer, approve, build, judge, q, reader, rule, trace, world
from .judge import Offline, Recorded, Scripted, record
from .publish import BLOCKED, DEMONSTRATION, DRAFT, VERIFIED, Resolution, decide, resolve, write
from .reading import from_production, packet, parse
from .records import Case
from .schema import BASES, SEVERITIES, TYPES, VERDICTS, Finding, Invalid, Quote, Reading, Requirement, overall

HERE = Path(__file__).resolve().parent
FIXTURES = build()


def run(f, offline=False, **more):
    return evaluate(f.request, f.row, f.store, **dict(dict(trace=f.trace, observations=f.observations, **f.judges(offline)), **more))


def named(name):
    return next(f for f in FIXTURES if f.name == name)


def finding(**more):
    return Finding(**dict(dict(category='constraints', severity='critical', verdict='PASS', basis='supported', claim='c', location='l', explanation='e'), **more))


class Fixtures(unittest.TestCase):
    def test_expected_verdicts_and_findings(self):
        for f in FIXTURES:
            with self.subTest(f.name):
                e = run(f)
                have = [(x.check, x.category, x.verdict) for x in e.findings]
                self.assertEqual(e.verdict, f.verdict)
                for x in f.expects:
                    self.assertIn(x, have)
                if f.stage:
                    self.assertIn(f.stage, [x.stage for x in e.findings if (x.check, x.category, x.verdict) == f.expects[0]])

    def test_offline_only_code_decides(self):
        for f in FIXTURES:
            with self.subTest(f.name):
                e = run(f, offline=True)
                self.assertEqual(e.verdict, f.offline)
                self.assertFalse([x for x in e.findings if x.method == 'semantic'])

    def test_correct_answers_get_no_complaint_from_code(self):
        clean = [f for f in FIXTURES if f.clean]
        self.assertGreater(len(clean), 12)
        for f in clean:
            for offline in (False, True):
                with self.subTest(f.name, offline=offline):
                    self.assertEqual([x.explanation for x in run(f, offline).findings if x.verdict in ('FAIL', 'PARTIAL')], [])

    def test_the_base_case_is_what_the_text_says(self):
        """Hand arithmetic: $60 at $4 is 15 sales. $40 more at $5 is 8."""
        request, store = world()
        case = Case(request, store)
        self.assertEqual([case.placements[k].unit_cost for k in (EAST, WEST)], [4, 5])
        plain = plan(case, Reading('r', 'scripted'))
        self.assertEqual((plain.booking, plain.outcomes), ({EAST: 60}, 15))
        full = plan(case, Reading('r', 'scripted', (Requirement('q', 'fill_room', quotes=(Quote('case_1', ASK),)),)))
        self.assertEqual((full.booking, full.outcomes), ({EAST: 60, WEST: 40}, 23))


class Verdicts(unittest.TestCase):
    def test_a_finding_cannot_claim_more_than_its_basis(self):
        for more in (dict(basis='missing_evidence'), dict(verdict='FAIL'), dict(verdict='FAIL', basis='ambiguous'), dict(verdict='PARTIAL', basis='not_checked'), dict(verification=(('interpretation', 'verified'),)),
                     dict(method='semantic'), dict(severity='high'), dict(category='style'), dict(verdict='ok')):
            with self.subTest(more), self.assertRaises(Invalid):
                finding(**more)

    def test_order_of_verdicts(self):
        good, bad, open_ = finding(), finding(verdict='FAIL', basis='contradicted'), finding(verdict='UNKNOWN', basis='not_checked')
        small = finding(severity='minor', verdict='UNKNOWN', basis='not_checked')
        self.assertEqual([overall(x) for x in ([], [small], [good], [good, small], [good, open_], [open_, bad])], ['UNKNOWN', 'UNKNOWN', 'PASS', 'PARTIAL', 'UNKNOWN', 'FAIL'])

    def test_every_finding_is_complete_and_has_its_own_id(self):
        for f in FIXTURES:
            found = run(f).findings
            self.assertEqual(len({x.id for x in found}), len(found), f.name)
            for x in found:
                self.assertTrue(x.claim and x.location and x.explanation and x.check, f.name)
                self.assertTrue(x.verdict in VERDICTS and x.severity in SEVERITIES and x.basis in BASES)
                if x.verdict in ('PASS', 'FAIL'):
                    self.assertTrue(x.evidence or x.check in ('contract',), (f.name, x))
                if x.method == 'semantic':
                    self.assertTrue(x.judge and x.packet)
                json.dumps(x.to_json())


class Independence(unittest.TestCase):
    def test_imports(self):
        allowed = {'optimizer.model', 'optimizer.solve', 'optimizer.verify', 'evaluation'}
        for p in sorted(HERE.glob('*.py')):
            if p.name.startswith('test_'):
                continue
            for x in ast.walk(ast.parse(p.read_text(encoding='utf-8'))):
                names = [a.name for a in x.names] if isinstance(x, ast.Import) else [x.module or ''] if isinstance(x, ast.ImportFrom) and not x.level else []
                for n in names:
                    if n.split('.')[0] in ('agent', 'optimizer', 'evaluation', 'main', 'experiment'):
                        self.assertIn(n if n in allowed else n.rsplit('.', 1)[0] if n.startswith('evaluation.contract') else n, allowed | {'evaluation'}, p.name)

    def test_the_agent_is_never_loaded(self):
        code = "import sys, evaluator.evaluate, evaluator.publish, evaluator.fixtures; print([m for m in sys.modules if m.split('.')[0] in ('agent','main','experiment') or m in ('optimizer.adapter','evaluation.main','evaluation.checks')])"
        self.assertEqual(subprocess.run([sys.executable, '-B', '-X', 'utf8', '-c', code], cwd=HERE.parent, capture_output=True, text=True, check=True).stdout.strip(), '[]')

    def test_the_trace_reaches_only_the_comparison(self):
        lies = trace(rule('ad_cap', 'anything', ad='ad_1', amount=1), decision={WEST: 1})
        for f in FIXTURES:
            with self.subTest(f.name):
                own = lambda e: sorted(dump({k: v for k, v in x.to_json().items() if k != 'stage'}) for x in e.findings if x.check not in ('comparison', 'representation', 'composition', 'optimality'))
                usual = own(run(f))
                self.assertEqual(usual, own(run(f, trace=None)))
                self.assertEqual(usual, own(run(f, trace=lies)))

    def test_no_trace_and_no_rules_in_any_packet(self):
        secret = 'SECRET-TRACE'
        for f in FIXTURES[:12]:
            ears = Scripted({'read_requirements': f.reading, 'judge_statements': f.judged})
            run(f, reader=ears, judge=ears, trace=dict(read=dict(rules=[rule('ad_cap', secret, ad='ad_1', amount=7)], reasons=[secret]), second_look=secret))
            self.assertEqual(len(ears.seen), 2)
            self.assertNotIn(secret, json.dumps([p.content() for p in ears.seen]))
            self.assertNotIn(f.row['rationale'], json.dumps(ears.seen[0].content()), 'the reader must not see the answer')

    def test_the_request_is_read_before_the_answer(self):
        f, order = named('clean'), []

        class Row(dict):
            def __getitem__(self, k):
                order.append('answer')
                return super().__getitem__(k)

        def read(p):
            order.append('reader')
            return f.reading
        evaluate(f.request, Row(f.row), f.store, reader=Scripted({'read_requirements': read}))
        self.assertEqual(order[0], 'reader')

    def test_production_vocabulary_is_the_real_one(self):
        """The table of what production can express is a copy. It has to match the source."""
        sys.path.insert(0, str(HERE.parent))
        from agent.rules import EXTRA, FIELDS
        self.assertEqual({k.production for k in TYPES.values() if k.production} | {'min_rate'}, {*FIELDS, *EXTRA})


class Requirements(unittest.TestCase):
    def case(self, question=ASK, **more):
        return Case(*world(question, **more))

    def faults(self, case, body):
        return parse(case, body, 'r', 'scripted').faults

    def test_a_reading_that_cannot_be_checked_settles_nothing(self):
        text = 'Spend at most $50 on ad_1. Keep it simple.'
        case, good = self.case(text), q('ad_cap', 'Spend at most $50 on ad_1.', ad='ad_1', amount=50)
        self.assertEqual(self.faults(case, reader(good, question=text)), ())
        for name, x in dict(number=dict(good, fields=dict(ad='ad_1', amount=80)), ad=dict(good, fields=dict(ad='ad_9', amount=50)), source=dict(good, quotes=[dict(source='case_2', text='Spend')]), quote=dict(good, quotes=[]),
                            type=dict(good, type='budget_cap'), field=dict(good, fields=dict(ad='ad_1')), market=q('market_cap', 'Spend at most $50 on ad_1.', market='North', amount=50)).items():
            with self.subTest(name):
                r = parse(case, reader(x, question=text), 'r', 'scripted')
                self.assertTrue(r.faults)
                self.assertEqual(r.requirements, ())
        for name, body in dict(nothing=None, words='fine', no_account=dict(requirements=[]), gap=reader(good, question=text, forget=(1,)), unknown=dict(reader(good, question=text), sentences=dict(s0=['q7'], s1=['context']))).items():
            with self.subTest(name):
                self.assertTrue(self.faults(case, body))

    def test_amounts_match_by_value(self):
        text = 'Spend at most $6.30 on ad_1 and $1,200 on ad_2.'
        case = self.case(text)
        for amount, fine in ((6.3, True), (1200, True), (6, False), (30, False), (200, False)):
            self.assertEqual(not self.faults(case, reader(q('ad_cap', text, ad='ad_1', amount=amount), question=text)), fine, amount)

    def test_what_rests_on_a_reading_is_never_called_deterministic(self):
        """A wrong second reading would call a right booking wrong. So the result has to say what it rests on, and a person has to be able to correct it."""
        for name, check in (('fill_missed', 'objective'), ('cap_misread', 'financial'), ('audit_left_out', 'audits'), ('test_too_late', 'experiments')):
            x = next(x for x in run(named(name)).findings if x.check == check and x.verdict == 'FAIL')
            self.assertEqual((x.method, dict(x.verification)['interpretation']), ('semantic', 'judged'), name)
            self.assertIn('scripted', x.judge)
        for f in FIXTURES:
            for x in run(f).findings:
                if x.check == 'objective' and x.verdict != 'UNKNOWN':
                    self.assertEqual(x.method, 'semantic')
        e = run(named('money_does_not_add_up'))
        self.assertEqual(next(x for x in e.findings if x.verdict == 'FAIL').method, 'deterministic')

    def test_an_open_size_is_reported_as_ambiguous(self):
        x = next(x for x in run(named('size_open_to_interpretation')).findings if x.check == 'representation')
        self.assertEqual((x.verdict, x.basis), ('UNKNOWN', 'ambiguous'))
        self.assertIn('A person has to choose', x.explanation)

    def test_signed_notes_can_be_quoted(self):
        case = self.case(limits=[('ad_1', 'scope_1', 55, 'This booking is indivisible.'), ('ad_2', 'scope_2', 45, 'This booking is indivisible.')])
        r = parse(case, reader(q('whole_only', 'This booking is indivisible.', source='ad-limit_1')), 'r', 'scripted')
        self.assertEqual(r.faults, ())
        self.assertEqual(plan(case, r).booking, {EAST: 55})

    def test_the_same_limit_in_other_words_is_no_difference(self):
        text = 'Spend at most $40 on ad_1.'
        case = self.case(text)
        a = Reading('a', 'trace', (Requirement('a', 'ad_cap', dict(ad='ad_1', amount=40.0), (Quote('case_1', text),)),))
        b = Reading('b', 'scripted', (Requirement('b', 'market_cap', dict(market='East', amount=40), (Quote('case_1', text),)),))
        c = compare(case, a, b)
        self.assertEqual((c.kind, any(c.aspects.values())), ('harmless', False))

    def test_material_difference_names_its_aspects(self):
        text = 'Never use ad_1.'
        case = self.case(text)
        c = compare(case, Reading('a', 'trace'), Reading('b', 'scripted', (Requirement('b', 'exclude', dict(ad='ad_1'), (Quote('case_1', text),)),)))
        self.assertEqual(c.kind, 'material')
        self.assertTrue(c.aspects['eligibility'] and c.aspects['allocations'] and c.aspects['safety'] and c.aspects['projected_outcomes'])
        self.assertFalse(c.aspects['objective'] or c.aspects['sizing'])

    def test_two_readers_who_share_the_gap_still_report_it(self):
        """Agreement does not hide a missing type. Even an answer that follows the instruction shows the limitation."""
        e = run(named('fill_followed'))
        self.assertTrue([x for x in e.findings if x.stage == 'requirement_representation' and x.verdict == 'PARTIAL'])

    def test_formulation_against_an_exhaustive_reference(self):
        """Random small cases. The reference enumerates every whole-dollar plan by itself, straight from the records."""
        dice = random.Random(3103)
        for n in range(60):
            a, b, most = dice.randint(5, 40), dice.randint(5, 40), dice.randint(2, 9)
            caps, budget = (dice.randint(2, 9), dice.randint(2, 9)), dice.randint(3, 14)
            fill, bad = dice.random() < .5, dice.randint(0, 8)
            text = f'Spend at most ${most} on ad_1. Use all the room.'
            case = self.case(text, budget=budget, sales=((a, bad), (b, 4)), caps=caps)
            found = [Requirement('q0', 'ad_cap', dict(ad='ad_1', amount=most), (Quote('case_1', text),))] + ([Requirement('q1', 'fill_room', quotes=(Quote('case_1', text),))] if fill else [])
            got = plan(case, Reading('r', 'scripted', tuple(found)))
            plans = []
            for x in range(budget + 1):
                for y in range(budget + 1 - x):
                    if x <= min(caps[0], most) and y <= caps[1] and (not x or bad <= 5):
                        out = F(x * a + y * b, 100)
                        if out:
                            plans.append(((out,) if fill else (-(x + y) / out, out), x, y))
            value, x, y = max(plans) if plans else (None, 0, 0)
            booked = got.booking or {}
            self.assertEqual(got.outcomes, value[-1] if value else 0, (n, text, caps, budget))
            self.assertEqual(sum(booked.values()), x + y)
            problem = got.problem
            small = replace(problem, budget=problem.budget / 100, actions=tuple(replace(p, maximum=p.maximum / 100, outcomes=p.outcomes * 100) for p in problem.actions), caps=tuple(replace(c, cents=c.cents / 100) for c in problem.caps))
            if got.booking:
                self.assertEqual(sum(oracle(small)[0].values()), x + y)


class Judgments(unittest.TestCase):
    def ask(self, change=None, rationale=GOOD, edit=None, **more):
        request, store = world()
        row = answer(request, store, ONE, rationale)

        def reply(p):
            body = approve(p, **(change or {}))
            return edit(body) if edit else body
        return evaluate(request, row, store, reader=Scripted({'read_requirements': reader()}), judge=Scripted({'judge_statements': reply}), trace=trace(), **more)

    def test_a_judgment_needs_more_than_a_quotation(self):
        """The sentence is quoted exactly in every variant. Something else is wrong each time, and none may pass or fail the claim."""
        part = 'ad_2 costs $5.00 per sale'
        wrong = dict(verdict='FAIL', basis='contradicted', category='numerical', explanation='The price is different.')
        for name, more, dimension in (('no evidence', dict(evidence=[]), 'attribution'), ('unknown evidence', dict(evidence=['delivery_77']), 'attribution'), ('one unknown among known', dict(evidence=[WEST, 'delivery_77']), 'attribution'), ('other ad', dict(evidence=[EAST]), 'attribution'),
                                      ('figure not there', dict(evidence=[WEST], figures=[dict(text='$9', evidence=[WEST])]), 'numerical'), ('bad arithmetic', dict(evidence=[WEST], figures=[dict(text='$5', evidence=[WEST], how='100 / 25')]), 'numerical'),
                                      ('code in arithmetic', dict(evidence=[WEST], figures=[dict(text='$5', evidence=[WEST], how='__import__("os")')]), 'numerical')):
            with self.subTest(name):
                e = self.ask({part: dict(wrong, **more)})
                mine = [x for x in e.findings if x.check == 'meaning' and part in x.claim][0]
                self.assertEqual((mine.verdict, mine.basis, e.verdict), ('UNKNOWN', 'not_checked', 'UNKNOWN'))
                self.assertEqual(dict(mine.verification)['quotation'], 'verified')
                self.assertEqual(dict(mine.verification)[dimension], 'failed')

    def test_wrong_quotation(self):
        e = self.ask({'ad_2 costs': dict(quote='ad_2 costs $6.00', verdict='FAIL', basis='contradicted', evidence=[WEST])})
        self.assertEqual(e.verdict, 'UNKNOWN')

    def test_an_accepted_failure_is_marked_as_a_judgment(self):
        e = run(named('contradiction_without_names'))
        x = next(x for x in e.findings if x.check == 'meaning' and x.verdict == 'FAIL')
        self.assertEqual(dict(x.verification), dict(quotation='verified', attribution='verified', numerical='not_applicable', temporal='verified', contradiction='judged', interpretation='judged'))
        self.assertIn('scripted', x.judge)

    def test_derived_figures_need_their_arithmetic(self):
        text = GOOD + ' ad_1 is $1.00 cheaper per sale than ad_2.'
        self.assertEqual(self.ask(rationale=text).verdict, 'UNKNOWN')
        self.assertEqual(self.ask(dict(derived={'$1.00': '5 - 4'}), rationale=text).verdict, 'PASS')
        self.assertEqual(self.ask(dict(derived={'$1.00': '3 - 2'}), rationale=text).verdict, 'UNKNOWN')

    def test_a_statement_cannot_vouch_for_its_own_figure(self):
        text = GOOD + ' That is a margin of $50.'
        for how, evidence in ((None, ['r3']), ('100 / 2', ['case_1']), ('100 / 2', [EAST])):
            x = dict(text='$50', evidence=evidence, **(dict(how=how) if how else {}))
            e = self.ask({'That is a margin': dict(figures=[x])}, rationale=text)
            self.assertEqual(e.verdict, 'PASS' if how and evidence != ['r3'] else 'UNKNOWN', x)        # $100 is in the request and in the records
        e = self.ask({'That is a margin': dict(figures=[dict(text='$50', evidence=['delivery_77'], how='100 / 2')])}, rationale=text)
        self.assertEqual(e.verdict, 'UNKNOWN')
        self.assertTrue(semantic.figures_hold([dict(text='$50', evidence=['x'], how='100 / 2')], dict(x=(dict(spend=70), ()))))

    def test_a_judge_cannot_overrule_code(self):
        e = run(named('contradiction_named'))
        self.assertEqual(e.verdict, 'FAIL')
        self.assertIn('UNKNOWN', [x.verdict for x in e.findings if x.check == 'meaning' and x.location == 'rationale[0]'])

    def test_another_reading_leaves_it_open(self):
        e = self.ask({'ad_2 costs': dict(verdict='FAIL', basis='contradicted', category='numerical', evidence=[WEST], alternative='the price of one click')})
        self.assertEqual(e.verdict, 'UNKNOWN')
        self.assertIn('ambiguous', [x.basis for x in e.findings if x.check == 'meaning'])

    def test_broken_replies_never_pass(self):
        def twice(body):
            return dict(judgments=body['judgments'] + [dict(body['judgments'][0], verdict='FAIL', basis='contradicted')])
        for name, edit in dict(none=lambda b: None, text=lambda b: 'PASS', empty=lambda b: {}, list=lambda b: dict(judgments='PASS'), short=lambda b: dict(judgments=b['judgments'][1:]), strings=lambda b: dict(judgments=['PASS'] * 3),
                               extra=lambda b: dict(judgments=b['judgments'] + [dict(b['judgments'][0], claim='r99')]), field=lambda b: dict(judgments=[dict(x, thoughts='...') for x in b['judgments']]),
                               verdict=lambda b: dict(judgments=[dict(x, verdict='APPROVED') for x in b['judgments']]), disagree=twice).items():
            with self.subTest(name):
                self.assertEqual(self.ask(edit=edit).verdict, 'UNKNOWN')

    def test_records_after_the_cutoff_are_not_evidence(self):
        """The packet never holds them, and a judge who names one is set aside."""
        request, store = world(later=[(1, 47)])
        ears = Scripted({'read_requirements': reader(), 'judge_statements': judge(**{'Fund ad_1': dict(evidence=['outcome-report_19'])})})
        e = evaluate(request, answer(request, store, ONE, GOOD), store, reader=ears, judge=ears, trace=trace())
        self.assertEqual(e.verdict, 'UNKNOWN')
        self.assertNotIn('47', json.dumps([p.content()['evidence'] for p in ears.seen]))

    def test_every_sentence_reaches_the_judge(self):
        for f in FIXTURES:
            ears = Scripted({'read_requirements': f.reading})
            run(f, reader=ears, judge=ears)
            sent = ' '.join(t for _, t in ears.seen[-1].claims)
            for word in f.row['rationale'].split():
                self.assertIn(word, sent)

    def test_arithmetic(self):
        self.assertEqual(semantic.evaluate_arithmetic('(60 + 40) / 4')[0], 25)
        self.assertEqual(semantic.evaluate_arithmetic('0.1 * 3')[0], F(3, 10))
        for text in ('2 ** 9', 'x + 1', '"a" * 3', '(1).real', 'True + 1'):
            with self.subTest(text), self.assertRaises((ValueError, SyntaxError)):
                semantic.evaluate_arithmetic(text)


class Replay(unittest.TestCase):
    def test_recorded_replies_reproduce_the_evaluation(self):
        with tempfile.TemporaryDirectory() as d:
            for f in (named('clean'), named('cause_with_two_changes'), named('fill_missed')):
                live = f.judges()
                first = evaluate(f.request, f.row, f.store, trace=f.trace, **live)
                path = Path(d) / f'{f.name}.json'
                record(path, Scripted({**live['reader'].answers, **live['judge'].answers}), [packet(Case(f.request, f.store)), first.packet])
                tape = Recorded(path, 'scripted')
                again = evaluate(f.request, f.row, f.store, trace=f.trace, reader=tape, judge=tape)
                self.assertEqual(dump(first.to_json()), dump(again.to_json()))
                self.assertEqual(again.provenance, dict(reader='scripted', judge='scripted'), 'a recording must not hide where it came from')

    def test_any_change_to_the_packet_has_no_answer(self):
        f = named('clean')
        with tempfile.TemporaryDirectory() as d:
            path, case = Path(d) / 'tape.json', Case(f.request, f.store)
            record(path, f.judges()['reader'], [packet(case)])
            self.assertIsNotNone(Recorded(path).ask(packet(case)))
            for more in (dict(guide='other'), dict(version='other'), dict(allowed=())):
                self.assertIsNone(Recorded(path).ask(replace(packet(case), **more)))
            path.write_text(json.dumps([dict(packet='x', body={}, model='m', origin='unknown')]), encoding='utf-8')
            with self.assertRaises(ValueError):
                Recorded(path)

    def test_same_bytes_in_fresh_processes(self):
        code = 'from evaluator.fixtures import build\nfrom evaluator.evaluate import evaluate, dump\nimport hashlib\nprint(hashlib.sha256("".join(dump(evaluate(f.request, f.row, f.store, trace=f.trace, observations=f.observations, **f.judges()).to_json()) for f in build()).encode()).hexdigest())'
        seen = {subprocess.run([sys.executable, '-B', '-X', 'utf8', '-c', code], cwd=HERE.parent, capture_output=True, text=True, check=True, env=dict(PYTHONHASHSEED=s, SYSTEMROOT=r'C:\Windows', PATH='')).stdout for s in ('1', '2', '77')}
        self.assertEqual(len(seen), 1)
        self.assertRegex(seen.pop(), r'^[0-9a-f]{64}\s*$')

    def test_order_of_records_does_not_matter(self):
        for name in ('clean', 'crossing_caps_solved', 'dashboard_as_settled', 'test_arms_swapped'):
            f = named(name)
            turned = type(f.store)({k: v[::-1] for k, v in f.store.t.items()}, f.store.briefs)
            self.assertEqual(run(f).verdict, evaluate(f.request, f.row, turned, trace=f.trace, **f.judges()).verdict)


class Publication(unittest.TestCase):
    def test_draft_always_works_and_always_warns(self):
        with tempfile.TemporaryDirectory() as d:
            for f in FIXTURES:
                e = run(f, offline=True)
                out = write(Path(d) / 'draft.json', e, f.row)
                saved = json.loads((Path(d) / 'draft.json').read_text(encoding='utf-8'))
                self.assertEqual((out.status, saved['status'], saved['verdict']), (DRAFT, DRAFT, e.verdict))
                self.assertIn('DRAFT', saved['warnings'][0])
                self.assertGreater(len(saved['warnings']), 1)
                self.assertEqual(saved['answer'], f.row)

    def test_release_needs_every_material_check(self):
        for f in FIXTURES:
            with self.subTest(f.name):
                e = run(f)
                open_ = [x for x in e.findings if x.material and x.verdict != 'PASS']
                self.assertEqual(decide(e, 'verified', synthetic=True).status, BLOCKED if open_ else DEMONSTRATION)
                self.assertEqual(decide(run(f, offline=True), 'verified', synthetic=True).status, BLOCKED)
        self.assertEqual(decide(run(named('guaranteed_optimum')), 'verified', synthetic=True).status, BLOCKED)

    def test_scripted_judgments_never_release_a_real_case(self):
        e = run(named('clean'))
        self.assertEqual(decide(e, 'verified').status, BLOCKED)
        self.assertEqual(decide(replace(e, provenance=dict(reader='live', judge='recorded')), 'verified').status, VERIFIED)
        self.assertEqual(decide(replace(e, provenance=dict(reader='live', judge='scripted')), 'verified').status, BLOCKED)
        self.assertIn('Demonstration', decide(e, 'verified', synthetic=True).warnings[0])

    def test_a_blocked_release_leaves_the_earlier_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'release.json'
            good, bad = named('clean'), named('contradiction_named')
            self.assertEqual(write(path, run(good), good.row, 'verified', synthetic=True).status, DEMONSTRATION)
            before = path.read_bytes()
            self.assertEqual(write(path, run(bad), bad.row, 'verified', synthetic=True).status, BLOCKED)
            self.assertEqual((path.read_bytes(), [p.name for p in Path(d).iterdir()]), (before, ['release.json']))

    def test_a_changed_answer_or_a_skipped_check_blocks(self):
        f = named('clean')
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(write(Path(d) / 'x.json', run(f), dict(f.row, rationale='Something else.'), 'verified', synthetic=True).status, BLOCKED)
        for c in CHECKS:
            self.assertEqual(decide(replace(run(f), ran=tuple(x for x in CHECKS if x != c)), 'verified', synthetic=True).status, BLOCKED)
        self.assertEqual(decide(replace(run(f), findings=()), 'verified', synthetic=True).status, BLOCKED)

    def test_a_person_settles_what_is_open_and_nothing_else(self):
        e = run(named('preference_no_type'))
        open_ = [x for x in e.findings if x.material and x.verdict != 'PASS']
        yes, *rest = [Resolution(x.id, e.answer, 'A. Reviewer', 'PASS', 'The client agreed that price comes first.', ('case_1',)) for x in open_]
        self.assertEqual(resolve(e, [yes]).verdict, 'UNKNOWN', 'every open question needs its own decision')
        done = resolve(e, [yes, *rest])
        self.assertEqual((done.verdict, {y.judge for y in done.findings if y.method == 'human'}), ('PASS', {'A. Reviewer'}))
        self.assertIn('was UNKNOWN', next(y for y in done.findings if y.method == 'human').explanation)
        for change in (dict(answer='other'), dict(finding='other'), dict(reviewer=' '), dict(reason=''), dict(sources=()), dict(verdict='UNKNOWN')):
            with self.subTest(change), self.assertRaises(Invalid):
                resolve(e, [replace(yes, **change)])
        e = run(named('contradiction_named'))
        x = next(x for x in e.findings if x.verdict == 'FAIL' and x.method == 'deterministic')
        with self.assertRaises(Invalid):
            resolve(e, [Resolution(x.id, e.answer, 'A. Reviewer', 'PASS', 'It is fine.', ('ad_1',))])


class CommandLine(unittest.TestCase):
    def test_demo_uses_the_stored_replies(self):
        """Every demonstration case must find its recorded replies, and the file says that they are scripted."""
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as out:
            make_demo(Path(d) / 'demo.json')
            self.assertEqual((Path(d) / 'demo.json').read_text(encoding='utf-8'), REPLIES.read_text(encoding='utf-8'))        # text, because Git may change line endings
            self.assertEqual(main(['demo']), 0)
        self.assertEqual({x['origin'] for x in json.loads(REPLIES.read_text(encoding='utf-8'))}, {'scripted'})
        text = out.getvalue()
        for status in ('clean, release: VERIFIED_DEMONSTRATION (PASS)', 'fill_missed, release: BLOCKED (FAIL)', 'ambiguous_reference, release: BLOCKED (UNKNOWN)', 'clean, draft: DRAFT (UNKNOWN)', 'clean, release: BLOCKED (UNKNOWN)'):
            self.assertIn(status, text)

    def test_check_on_files(self):
        f = named('clean')
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as out:
            d = Path(d)
            for name, t in f.store.t.items():
                with contextlib.closing(sqlite3.connect(d / f'{name}.sqlite')) as db, db:
                    columns = list(t[0]) if t else ['empty']
                    db.execute(f"create table {name} ({', '.join(columns)})")
                    db.executemany(f"insert into {name} values ({', '.join('?' * len(columns))})", [tuple(x[c] for c in columns) for x in t])
            for name, row in (('requests', f.request), ('answers', f.row)):
                with open(d / f'{name}.csv', 'w', encoding='utf-8', newline='') as file:
                    w = csv.DictWriter(file, row.keys())
                    w.writeheader()
                    w.writerow(row)
            args = ['check', '--dataset', str(d), '--requests', str(d / 'requests.csv'), '--answers', str(d / 'answers.csv'), '--case', 'case_1', '--out', str(d / 'out.json')]
            self.assertEqual(main([*args, '--mode', 'verified']), 2)
            self.assertFalse((d / 'out.json').exists())
            self.assertEqual(main(args), 0)
            self.assertEqual(json.loads((d / 'out.json').read_text(encoding='utf-8'))['status'], DRAFT)
        self.assertIn('DRAFT. Not verified.', out.getvalue())


class Unseen(unittest.TestCase):
    """Written after the evaluator was frozen. They are regression cases from now on."""
    def test_nothing_got_worse(self):
        out = unseen.run()
        self.assertEqual([x[:2] for x in out['mechanisms']], [(n, v) for n, _, v, _ in out['mechanisms']])
        self.assertEqual([t for t, v, _ in out['right'] if v == 'FAIL'], [])
        self.assertEqual([t for t, v, _ in out['wrong'] if v not in ('FAIL', 'UNKNOWN')], [])
        self.assertGreaterEqual(sum(v == 'FAIL' for _, v, _ in out['wrong']), 2)


class Text(unittest.TestCase):
    """Sentences that look suspicious and are right, and sentences that are wrong in other words."""
    def found(self, text, booking=ONE, **more):
        request, store = world(**more)
        e = evaluate(request, answer(request, store, booking, text), store)
        return [(x.category, x.verdict) for x in e.findings if x.check == 'text' and x.verdict != 'PASS']

    def test_correct_sentences(self):
        for s in ("ad_2's $5.00 per sale is more than the $4.00 of ad_1.", 'At $4.00, ad_1 beats ad_2 at $5.00.', 'We would fund ad_2 in West with $40 if the client wanted more volume.', 'Do not fund ad_2 yet.', 'A test of ad_1 is held back until April.',
                  'ad_1 and ad_2 cost $4.00 and $5.00 per sale respectively.', 'Book $60 for ad_1 in East, leaving $40 for later.', 'Nothing is funded in West.', 'Ad 1 gets all of the $60 that East allows.', 'ad_1 costs $4 a sale; ad_2 costs $5.'):
            with self.subTest(s):
                self.assertEqual(self.found(s), [])
        self.assertEqual(self.found('Fund $60 to ad_1 in East and $40 to ad_2 in West.', {EAST: 60, WEST: 40}), [])

    def test_wrong_sentences(self):
        for s, kind in (('Book $75 for ad_1 in East.', 'contradiction'), ('Nothing is funded.', 'contradiction'), ('ad_1 is held back.', 'contradiction'), ('Allocate $60 to ad_2.', 'contradiction'), ('Fund all eligible ads.', 'contradiction'),
                        ('ad_1 costs $5.00 a sale; ad_2 costs $4.00.', 'attribution')):
            with self.subTest(s):
                self.assertIn((kind, 'FAIL'), self.found(s))

    def test_what_code_cannot_see_is_open_and_not_passed(self):
        for s in ('The dearer ad runs.', 'Put everything on the second ad.', 'This is mathematically certain to repeat.'):
            with self.subTest(s):
                request, store = world()
                self.assertEqual(evaluate(request, answer(request, store, ONE, s), store).verdict, 'UNKNOWN')

    def test_rounding(self):
        self.assertTrue(near(F(1, 3), .33) and near(F(2, 3), .7) and near(F(4), 4))
        self.assertFalse(near(F(1, 3), .34) or near(None, 1) or near(F(4), 5))


class Extras(unittest.TestCase):
    def test_unit_values_in_words(self):
        text = 'A sale of ad_1 earns $9 and one of ad_2 earns $12.'
        request, store = world(text, objective='net_value', value='10')
        values = [q('unit_value', text, ad='ad_1', amount=9), q('unit_value', text, ad='ad_2', amount=12)]

        def edit(row):
            for m, v in zip(row['decision_metrics_json'], (125, 140)):      # 25 x 9 - 100 and 20 x 12 - 100
                m['primary']['value'] = v
        row = answer(request, store, {WEST: 60, EAST: 40}, 'Fund ad_2 in West with $60 and ad_1 in East with $40.', edit=edit)
        e = evaluate(request, row, store, reader=Scripted({'read_requirements': reader(*values, question=text)}), judge=Scripted({'judge_statements': judge()}))
        self.assertEqual([x for x in e.findings if x.verdict == 'FAIL'], [])
        wrong = answer(request, store, {WEST: 60, EAST: 40}, 'Fund ad_2 in West with $60 and ad_1 in East with $40.')
        e = evaluate(request, wrong, store, reader=Scripted({'read_requirements': reader(*values, question=text)}))
        self.assertIn(('metrics', 'FAIL'), [(x.check, x.verdict) for x in e.findings])

    def test_worst_case_for_open_audits(self):
        text = 'For the open audit of ad_1, 2 of 97 came back and 3 are missing. Assume that all 3 failed.'
        rule_ = q('assume_worst', text, count=3, known=2, of=97)
        for limit_ok, cohort in ((True, 100), (False, 100)):
            request, store = world(text, sales=((25, None), (20, 4)))
            request['secondary_limit_pct'] = '5' if limit_ok else '4'
            row = answer(request, store, ONE, 'Fund ad_1 in East with $60.')
            e = evaluate(request, row, store, reader=Scripted({'read_requirements': reader(rule_, question=text)}))
            self.assertEqual(('financial', 'FAIL') in [(x.check, x.verdict) for x in e.findings], not limit_ok)

    def test_production_rules_in_our_terms(self):
        case = Case(*world('Spend at most $50 on ad_1.'))
        r = from_production([rule('ad_cap', 'Spend at most $50 on ad_1.', ad='ad_1', amount=50.0), rule('max_rate', 'x', percent=5)], case)
        self.assertEqual([x.type for x in r.requirements], ['ad_cap', 'protected_rate'])
        self.assertTrue(from_production([rule('no_such_rule', 'x')], case).faults)

    def test_fixture_names_are_unique(self):
        self.assertEqual(len(FIXTURES), len({f.name for f in FIXTURES}))


if __name__ == '__main__':
    unittest.main()
