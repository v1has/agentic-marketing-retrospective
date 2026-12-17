"""Run from code/: python -B -X utf8 -m unittest calibration.test_sessions"""
import ast
import contextlib
import copy
import io
import json
import random
import shutil
import tempfile
import unittest
from pathlib import Path

from evaluator.schema import TYPES
from evaluator.semantic import CATEGORIES

from . import development, instructions, mock
from . import sessions as s
from .cases import gold_judge, gold_reading, load_all

HERE = Path(__file__).resolve().parent
KIT = HERE.parent.parent / 'benchmark_kit'
anywhere = lambda p: Path(p).resolve()


class Temporary(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.home, self.rooms = Path(t.name) / 'experiment', Path(t.name) / 'rooms'

    def prepared(self, limit=4, **more):
        s.prepare(self.home, 'development', 'test', limit=limit, mode='mock', **more)
        cases = {c.name: c for c in s.cases_from('development', limit=limit)[0]}
        self.by = {i: cases[n] for i, n in s.get(self.home / 'key.json').items()}

    def out(self, task='read', run='a'):
        return s.export(self.home, run, task, self.rooms, check=anywhere)

    def reply(self, place, task='read', change=lambda lines: lines):
        lines = mock.replies(task, place, self.by, (0, 0, 0), random.Random(1))
        (place / 'replies.jsonl').write_text('\n'.join(change(lines)) + '\n', encoding='utf-8')
        return lines

    def take(self, place, **more):
        return s.take(self.home, place, **{'product': 'P', 'model': 'M', **more})


class Isolation(Temporary):
    def test_nothing_hidden_is_shown(self):
        """No label, case name, family, cluster, best plan, reading or trace in what a session gets."""
        s.prepare(self.home, 'development', 'all', mode='mock')
        read, judge = ((self.home / 'packets' / f'{t}.jsonl').read_text(encoding='utf-8') for t in s.TASKS)
        cases = development.build()
        for c in cases:
            for text in (read, judge):
                self.assertNotIn(f'"{c.name}"', text)
                self.assertNotIn(c.family, text)
        for x in s.rows(self.home / 'packets/judge.jsonl'):
            self.assertEqual(x.keys(), {'item', 'claims', 'evidence', 'packet_sha256'})
            self.assertNotIn('own_optimum', x['evidence'])
            self.assertFalse({k[0] for k in x['claims']} - set('rfdctqem'))
        names = {c.name: c for c in cases}
        for x in s.rows(self.home / 'packets/read.jsonl'):
            self.assertEqual(x.keys(), {'item', 'request_source', 'sentences', 'evidence', 'packet_sha256'})
            answer = names[s.get(self.home / 'key.json')[x['item']]].row['rationale']
            self.assertNotIn(answer, json.dumps(x, ensure_ascii=False))

    def test_labels_do_not_change_a_packet(self):
        """The strongest form: take every label away and the packets stay the same."""
        from dataclasses import replace
        for c in development.build():
            bare = replace(c, name='x', family='x', truth='correct', requirements=(), defects=(), derived=(), observations=(), cluster='')
            self.assertEqual({t: p.hash for t, p in s.packets(c).items()}, {t: p.hash for t, p in s.packets(bare).items()})

    def test_session_folder(self):
        self.prepared()
        place = self.out()[0]
        self.assertEqual({p.name for p in place.iterdir()}, {'INSTRUCTIONS.md', 'items'})
        everything = place.name + ''.join(p.name + p.read_text(encoding='utf-8') for p in place.rglob('*') if p.is_file())
        for c in self.by.values():
            self.assertNotIn(c.name, everything)
        for word in ('packet_sha256', 'mock', 'benchmark', 'evaluator', 'calibration', 'label', 'held-out', 'hackerrank', 'development'):
            self.assertNotIn(word, everything.lower())

    def test_instructions_are_complete(self):
        self.assertEqual(set(instructions.MEANING), set(TYPES) - {'min_history'})
        self.assertEqual(set(instructions.CATEGORY), set(CATEGORIES))

    def test_folders_that_would_leak(self):
        with self.assertRaises(s.Refused):
            s.isolated(s.REPO / 'code')
        self.rooms.mkdir(parents=True)
        (self.rooms / 'AGENTS.md').write_text('x')
        with self.assertRaises(s.Refused):
            s.isolated(self.rooms / 'below')
        self.prepared()
        for target in (self.home / 'rooms', self.home.parent):
            with self.assertRaises(s.Refused):
                s.export(self.home, 'a', 'read', target, check=anywhere)

    def test_answer_is_shown_only_after_the_reading_is_frozen(self):
        self.prepared()
        place = self.out()[0]
        with self.assertRaises(s.Refused):
            self.out('judge')
        self.reply(place)
        self.take(place)
        s.freeze(self.home, 'a')
        self.assertTrue(self.out('judge'))
        for step in (self.out, lambda: self.take(place), lambda: s.freeze(self.home, 'a')):
            with self.assertRaises(s.Refused):
                step()

    def test_a_held_out_set_needs_its_hash(self):
        with self.assertRaises(s.Refused):
            s.prepare(self.home, KIT / 'example', 'x', mode='held-out')
        with self.assertRaises(ValueError):
            s.prepare(self.home, KIT / 'example', 'x', mode='held-out', expected='0' * 64)

    def test_no_network_and_no_model_library(self):
        for p in HERE.glob('*.py'):
            for x in ast.walk(ast.parse(p.read_text(encoding='utf-8'))):
                names = [a.name for a in x.names] if isinstance(x, ast.Import) else [x.module or ''] if isinstance(x, ast.ImportFrom) else []
                self.assertFalse({n.split('.')[0] for n in names} & {'requests', 'urllib', 'http', 'socket', 'httpx', 'openai', 'anthropic', 'google', 'agent', 'os', 'subprocess', 'webbrowser'}, p.name)


class Batches(unittest.TestCase):
    def test_same_for_all_and_spread(self):
        items = [f'i{n}' for n in range(60)]
        clusters = {i: f'c{n % 20}' for n, i in enumerate(items)}
        for size in (15, 10):
            made = s.batches(items, clusters, size, 'x')
            self.assertEqual(made, s.batches(list(reversed(items)), clusters, size, 'x'))
            self.assertEqual(sorted(sum(made, [])), sorted(items))
            self.assertTrue(all(len(b) == size == len({clusters[i] for i in b}) for b in made))
        self.assertNotEqual(made, s.batches(items, clusters, 10, 'y'))


class Import(Temporary):
    def setUp(self):
        super().setUp()
        self.prepared(limit=6)
        self.place, = self.out()

    def test_faults_are_named(self):
        def change(lines):
            second = json.loads(lines[1])
            second['reply']['sentences'] = {}
            return [lines[0], lines[0], lines[1], json.dumps(second), '{"item": "item_x", "reply": {}}', lines[2][:30], json.dumps(dict(item=json.loads(lines[3])['item'], reply=[])), 'Here are my replies:', *lines[4:]]
        lines = self.reply(self.place, change=change)
        x, name = self.take(self.place), lambda n: json.loads(lines[n])['item']
        self.assertEqual([x['status'][name(n)] for n in range(4)], ['ok', 'conflicting', 'missing', 'malformed'])
        self.assertEqual((x['completion'], x['duplicates'], x['unknown'][0]['item'], len(x['broken'])), ('partial', {name(0): 2, name(1): 2}, 'item_x', 2))
        self.assertEqual((self.home / 'runs/a/raw' / x['raw_file']).read_bytes(), (self.place / 'replies.jsonl').read_bytes())
        again, = self.out()
        self.assertEqual([p.stem[3:] for p in (again / 'items').glob('*')], [name(2)], 'only the missing item is asked again')
        self.reply(again)
        self.assertEqual(self.take(again)['attempt'], 2)
        self.assertEqual(self.out(), [])
        self.assertEqual(s.answered(self.home, 'a', 'read')[name(1)]['status'], 'conflicting', 'a bad reply is final')

    def test_first_reply_counts(self):
        lines = self.reply(self.place, change=lambda x: x[:2])
        self.take(self.place)
        with self.assertRaises(s.Refused):
            self.take(self.place)
        changed = json.loads(lines[0])
        changed['reply'] = dict(requirements=[], sentences={})
        self.reply(self.place, change=lambda x: [json.dumps(changed), *x[1:]])
        self.take(self.place)
        have = s.answered(self.home, 'a', 'read')
        self.assertEqual(len(have), len(lines))
        self.assertEqual(have[changed['item']]['reply'], json.loads(lines[0])['reply'])

    def test_forms(self):
        objs = [dict(item='i1', reply={'a': 1}), dict(item='i2', reply={'b': '```\n{"item"'})]
        for text in ('\n'.join(map(json.dumps, objs)), json.dumps(objs, indent=2), '```json\n' + json.dumps(objs[0], indent=1) + '\n' + json.dumps(objs[1]) + '\n```', ',\n'.join(map(json.dumps, objs))):
            self.assertEqual(s.objects(text)[:2], (objs, []), text)

    def test_provenance(self):
        self.reply(self.place)
        (self.place / 'helper.py').write_text('x')
        x = self.take(self.place, session_id='abc', started='2026-12-17T10:00', finished='2026-12-17T10:12:30', setting='high effort')
        self.assertEqual((x['product'], x['model'], x['session_id'], x['elapsed_minutes'], x['extra_files'], x['changed_files'], x['batch_size'], x['completion']), ('P', 'M', 'abc', 12.5, ['helper.py'], [], 6, 'complete'))
        self.assertEqual((x['additional_api_expenditure_usd'], x['tokens'], x['temperature']), (0, 'not shown by interactive sessions', 'not shown by interactive sessions'))
        self.assertTrue(all(len(v) == 64 for v in (x['raw_sha256'], x['instructions_sha256'], x['packets_sha256'], *x['responses_sha256'].values())))

    def test_refusals(self):
        self.reply(self.place)
        for more in (dict(model=' '), dict(started='2026-12-17T10:00', finished='2026-12-17T09:00')):
            with self.assertRaises(s.Refused):
                self.take(self.place, **more)
        with self.assertRaises(s.Refused):
            self.take(self.rooms / 'session_unknown')
        self.reply(self.place, change=lambda x: x[:1])
        self.take(self.place)
        other, = self.out()
        self.reply(other)
        with self.assertRaises(s.Refused):
            self.take(other, model='another model')

    def test_changed_files_are_noticed(self):
        self.reply(self.place)
        x = self.take(self.place)
        raw = self.home / 'runs/a/raw' / x['raw_file']
        raw.write_bytes(raw.read_bytes() + b' ')
        with self.assertRaises(s.Refused):
            s.parsed(self.home, 'a', 'read')
        p = self.home / 'packets/read.jsonl'
        p.write_bytes(p.read_bytes() + b'\n')
        with self.assertRaises(s.Refused):
            s.opened(self.home)


class Score(Temporary):
    def run_(self, judge=True):
        for task in s.TASKS:
            for place in self.out(task):
                if task == 'read' or judge:
                    self.reply(place, task)
                self.take(place)
            if task == 'read':
                s.freeze(self.home, 'a')
        return s.write_score(self.home, 'a', 'development')

    def test_perfect_replies_reach_the_ceiling(self):
        """Through files, and without the labelled questions and the best plan in the packet, perfect replies do as well as directly."""
        self.prepared(limit=None)
        x = self.run_()
        pair = lambda k, n: (x[k][n]['hits'], x[k][n]['of'])
        self.assertEqual([pair('reader_and_judge', n) for n in ('recall', 'unsafe_acceptance', 'false_positive_rate', 'verified_release')], [(50, 52), (1, 52), (0, 22), (21, 22)])
        self.assertEqual(x['outcomes']['reader_and_judge'], x['outcomes']['judge_with_labelled_reading'])
        self.assertEqual(x['requirement_reading']['whole_reading_right']['rate'], 1)
        self.assertEqual(pair('judge_alone', 'false_positive_rate'), (0, 22))
        self.assertEqual(s.replay(self.home, 'development'), {'a': True})

    def test_no_reply_is_never_a_success(self):
        self.prepared(limit=8)
        x = self.run_(judge=False)
        self.assertEqual(x['judge_alone']['decisive_coverage']['rate'], 0)
        self.assertEqual(x['reader_and_judge']['verified_release']['hits'], 0)
        self.assertEqual(x['requirement_reading']['whole_reading_right']['rate'], 1, 'this run has all readings')
        self.assertEqual(x['completion']['judge']['without_reply'], x['completion']['judge']['items'])

    def test_verdicts_as_written(self):
        c = next(c for c in development.build() if c.name == 'conclusion_0')
        asked = s.judging(c, s.Offline())[1]
        body = gold_judge(c)(asked)
        self.assertEqual(s.verdicts_as_written(c, asked, body).outcome, 'reject')
        self.assertTrue(s.verdicts_as_written(c, asked, body).found)
        fine = dict(judgments=[dict(x, verdict='PASS') for x in body['judgments']])
        self.assertEqual(s.verdicts_as_written(c, asked, fine).outcome, 'accept')
        for open_ in (None, dict(judgments=fine['judgments'][1:]), dict(judgments=[dict(fine['judgments'][0], verdict='UNKNOWN'), *fine['judgments'][1:]])):
            self.assertEqual(s.verdicts_as_written(c, asked, open_).outcome, 'abstain')

    def test_a_missing_reading_is_not_right(self):
        self.prepared(limit=8)
        place, = self.out()
        (place / 'replies.jsonl').write_text('')
        self.take(place)
        x = s.write_score(self.home, 'a', 'development')
        self.assertEqual(x['requirement_reading']['whole_reading_right']['hits'], 0)
        self.assertEqual(len(x['requirement_reading']['unusable_readings']), x['completion']['read']['items'])

    def test_score_needs_the_same_evaluator_and_cases(self):
        self.prepared(limit=3)
        self.run_()
        m = s.get(self.home / 'manifest.json')
        for change in (dict(evaluator_sha256='0'), dict(harness_sha256='0'), dict(cases_sha256='0')):
            s.save(self.home / 'manifest.json', {**m, **change})
            with self.assertRaises(s.Refused):
                s.report(self.home, 'a', 'development')

    def test_strange_replies_never_stop_the_score(self):
        """Damaged but readable replies end as abstentions or findings, not as a crash."""
        dice, odd = random.Random(7), (None, '', 'x', -1, 1e9, True, [], {}, [1], ['x'], [{}], {'x': 1}, '70 dollars')

        def damage(x):
            spots, stack = [], [x]
            while stack:
                y = stack.pop()
                for k in (y if isinstance(y, dict) else range(len(y))):
                    spots.append((y, k))
                    if isinstance(y[k], (dict, list)):
                        stack.append(y[k])
            y, k = dice.choice(spots)
            y[k] = dice.choice(odd)
            return x
        cases = [c for c in development.build() if c.requirements][::3]
        for _ in range(12):
            for c in cases:
                case, asked = s.Case(c.request, c.store), s.judging(c, s.Offline())[1]
                read = damage(copy.deepcopy(json.loads(json.dumps(gold_reading(c)))))
                judged = damage(json.loads(json.dumps(gold_judge(c)(asked))))
                if s.problems('read', read)[0] or s.problems('judge', judged)[0]:
                    continue
                model = s.Imported('x', 'scripted', read, judged, asked)
                s.evaluate(c.request, c.row, c.store, reader=model, judge=model)
                [s.comparable(case, q) for q in s.parse(case, read, 'x', 'scripted').requirements]
                s.judging(c, model)

    def test_numbers_as_text_and_own_words_count(self):
        c = next(c for c in development.build() if c.name == 'cap_kept')
        case, body = s.Case(c.request, c.store), json.loads(json.dumps(gold_reading(c)))
        gold = [s.comparable(case, q).key for q in s.parse(case, body, 'x', 'x').requirements]
        body['requirements'][0]['fields']['amount'] = '70.00'
        self.assertEqual([s.comparable(case, q).key for q in s.parse(case, body, 'x', 'x').requirements], gold)

    def test_comparison_of_runs(self):
        a = dict(run='a', product='P', model='M', outcomes=dict(reader_and_judge={'1': ['defective', 'accept'], '2': ['correct', 'accept'], '3': ['correct', 'reject'], '4': ['ambiguous', 'abstain']}))
        b = dict(run='b', product='P', model='N', outcomes=dict(reader_and_judge={'1': ['defective', 'accept'], '2': ['correct', 'abstain'], '3': ['correct', 'accept'], '4': ['ambiguous', 'abstain']}))
        x, = s.compared([a, b])
        self.assertEqual((x['same_model'], x['same_outcome']['rate'], x['both_not_right']['rate'], x['by_chance'], x['both_accept_a_defect']), (False, .5, .25, .25, ['1']))


class Kit(Temporary):
    def test_a_folder_of_the_kit_goes_through(self):
        folder = self.rooms / 'cases'
        folder.mkdir(parents=True)
        for n in range(3):
            shutil.copy(KIT / 'example/example.json', folder / f'secret_{n}.json')
        self.assertEqual([c.name for c in load_all(folder)], ['secret_0', 'secret_1', 'secret_2'])
        self.assertEqual(s.prepare(self.home, folder, 'x')['cases'], 3)


    def test_alternatives_in_any_form(self):
        x = json.loads((KIT / 'example/example.json').read_text(encoding='utf-8'))
        x['label']['requirements'][0]['alternatives'] = [{'type': 'ad_cap'}, 'or nothing']
        folder = self.rooms / 'cases'
        folder.mkdir(parents=True)
        (folder / 'a.json').write_text(json.dumps(x), encoding='utf-8')
        self.assertEqual(load_all(folder)[0].requirements[0]['alternatives'], ['{"type": "ad_cap"}', 'or nothing'])

    def test_verify_shows_only_the_hash(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(s.main(['verify', str(KIT / 'example'), '--frozen', '0' * 64]), 1)
            self.assertEqual(s.main(['verify', str(KIT / 'example'), '--frozen', s.folder_digest(KIT / 'example').upper()]), 0)
        self.assertEqual([x.split()[-1] for x in out.getvalue().splitlines()], ['DIFFERENT', 'MATCH'])


class OneCommand(Temporary):
    def step(self):
        return s.advance(self.home, 'a', self.rooms, product='P', model='M', check=anywhere)

    def test_a_whole_run(self):
        """Nothing is imported before all sessions have replies, a gap is asked again, and judging opens only after a full reading."""
        self.prepared(limit=8, sizes=dict(read=4, judge=4))
        a, b = self.out()
        self.reply(a)
        with self.assertRaises(s.Refused):
            self.step()
        self.assertEqual(s.answered(self.home, 'a', 'read'), {})
        self.reply(b, change=lambda x: x[:-1])
        done, made, _ = self.step()
        self.assertEqual(([x['completion'] for x in done], len(made)), (['complete', 'partial'], 1))
        self.assertFalse((self.home / 'runs/a/reading_frozen.json').exists())
        self.reply(made[0])
        done, made, _ = self.step()
        self.assertTrue((self.home / 'runs/a/reading_frozen.json').exists())
        self.assertEqual(len(made), 2)
        for place in made:
            self.reply(place, 'judge')
        done, made, message = self.step()
        self.assertEqual((len(done), made), (2, []))
        self.assertIn('complete', message)
        self.assertEqual(self.step()[:2], ([], []))

    def test_reading_is_also_scored_as_written(self):
        """A figure the evaluator cannot find in the quote makes the reading unusable for it, but the reader was right."""
        self.prepared(limit=None)
        for place in self.out():
            self.reply(place)
            lines = [json.loads(x) for x in (place / 'replies.jsonl').read_text(encoding='utf-8').splitlines()]
            for x in lines:
                for q in x['reply']['requirements']:
                    if 'amount' in q['fields']:
                        q['quotes'][0]['text'] = q['quotes'][0]['text'].split('$')[0]
            (place / 'replies.jsonl').write_text('\n'.join(map(json.dumps, lines)), encoding='utf-8')
            self.take(place)
        x = s.write_score(self.home, 'a', 'development')['requirement_reading']
        self.assertEqual(x['as_written']['whole_reading_right']['rate'], 1)
        self.assertLess(x['whole_reading_right']['rate'], 1)


class Stored(unittest.TestCase):
    def test_the_stored_experiment_replays(self):
        self.assertEqual(s.replay(mock.STORED, mock.CASES), {run: True for run in mock.RUNS})

    def test_commands(self):
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual([s.main([x, str(mock.STORED)]) for x in ('status', 'compare')], [0, 0])
            self.assertEqual(s.main(['replay', str(mock.STORED), '--cases', mock.CASES]), 0)
            self.assertEqual(s.main(['export', str(mock.STORED), '--run', 'new', '--task', 'judge', '--to', str(s.REPO)]), 2)
        self.assertIn('outside the repository', err.getvalue())
        self.assertIn('"mock-a-1": true', out.getvalue())


if __name__ == '__main__':
    unittest.main()
