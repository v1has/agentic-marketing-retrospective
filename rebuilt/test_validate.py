"""Offline tests with scripted sessions. No model and no CLI is started. Run from code/: python -B -X utf8 -m unittest test_validate"""
import contextlib
import io
import random
import shutil
import time
import unittest
from unittest import mock as patch

import validate as v
from calibration import mock
from calibration import sessions as s
from calibration.test_sessions import KIT, Temporary, anywhere

INIT = dict(type='system', subtype='init', session_id='x', model=v.MODEL, tools=list(v.TOOLS), mcp_servers=[], apiKeySource='none')
LIMIT = lambda **x: dict(type='rate_limit_event', rate_limit_info=dict(dict(status='allowed', rateLimitType='five_hour', isUsingOverage=False, overageStatus='rejected'), **x))


class Runner(Temporary):
    def setUp(self):
        super().setUp()
        self.prepared(limit=8, sizes=dict(read=4, judge=4))
        self.started, self.naps, self.faults = [], [], []

    def start(self, place, log):
        self.started.append(place.name)
        fault = self.faults.pop(0) if self.faults else None
        if isinstance(fault, BaseException):
            raise fault
        if isinstance(fault, dict):
            return fault
        task = next(x['task'] for x in s.rows(self.home / 'runs/claude/sessions.jsonl') if x['session'] == place.name)
        lines = mock.replies(task, place, self.by, (0, 0, 0), random.Random(1))
        (place / 'replies.jsonl').write_text('\n'.join(lines[:fault] if fault else lines) + '\n', encoding='utf-8', newline='\n')
        return dict(session_id='id', version='1')

    def go(self):
        v.conduct(self.home, self.rooms, start=self.start, sleep=self.naps.append, check=anywhere, say=lambda x: None)
        return s.write_score(self.home, 'claude', 'development')

    def test_complete_run(self):
        x = self.go()
        self.assertEqual((len(self.started), len(set(self.started))), (4, 4), 'a fresh folder for each session')
        self.assertEqual([x['completion'][t]['ok'] for t in s.TASKS], [8, 8])
        self.assertEqual(list(self.rooms.iterdir()), [], 'no folder stays behind')
        order = [y['task'] for y in s.rows(self.home / 'runs/claude/sessions.jsonl')]
        self.assertEqual(order, ['read', 'read', 'judge', 'judge'])
        self.go()
        self.assertEqual(len(self.started), 4, 'nothing is asked twice')

    def test_only_missing_items_are_asked_again(self):
        self.faults = [2]
        x = self.go()
        self.assertEqual((len(self.started), x['completion']['read']['ok'], x['completion']['read']['sessions_to_fill_gaps']), (5, 8, 1))

    def test_interruption_and_limits(self):
        self.faults = [dict(), KeyboardInterrupt()]
        with self.assertRaises(KeyboardInterrupt):
            self.go()
        self.faults = [dict(limit=dict(status='rejected', rateLimitType='five_hour', resetsAt=time.time() + 600))]
        self.assertEqual(self.go()['completion']['judge']['ok'], 8)
        self.assertTrue(len(self.naps) == 1 and 600 < self.naps[0] <= 660)
        with self.assertRaises(v.Stop):
            v.limited(dict(limit=dict(status='rejected', rateLimitType='seven_day', resetsAt=1)))

    def test_silent_sessions_stop_the_run(self):
        self.faults = [{}, {}, {}]
        with self.assertRaises(v.Stop):
            self.go()

    def test_anything_unexpected_ends_a_session(self):
        for e in (INIT, LIMIT(), dict(type='assistant', message=dict(model=v.MODEL))):
            self.assertIsNone(v.watch(e, {}))
        for e in (dict(INIT, apiKeySource='ANTHROPIC_API_KEY'), dict(INIT, model='other'), dict(INIT, tools=['Read', 'Bash']), dict(INIT, mcp_servers=[dict(name='x')]), LIMIT(isUsingOverage=True), LIMIT(overageStatus='allowed'), dict(type='assistant', message=dict(model='other'))):
            self.assertTrue(v.watch(e, {}), e)

    def test_no_key_reaches_a_session(self):
        with patch.patch.dict('os.environ', dict(ANTHROPIC_API_KEY='k', ANTHROPIC_BASE_URL='u', GEMINI_API_KEY='k', CLAUDE_CODE_MESSAGING_TOKEN='t')):
            self.assertFalse([k for k in v.clean() if 'KEY' in k or 'TOKEN' in k or k.startswith(('ANTHROPIC', 'CLAUDE'))])


class Gate(Temporary):
    def score(self, **change):
        share = lambda h, n: dict(hits=h, of=n)
        part = lambda: dict(unsafe_acceptance=share(0, 25), recall=share(25, 25), localized_recall=share(25, 25), decisive_coverage=share(60, 60), verified_release=share(20, 20), false_positive_rate=share(0, 20), unsupported_acceptance=share(0, 5))
        x = dict(reader_and_judge=part(), judge_with_labelled_reading=part(), requirement_reading=dict(as_written={k: share(10, 10) for k in ('recall', 'precision', 'ambiguity_noticed')}), completion={t: dict(ok=20, items=20) for t in s.TASKS})
        for k, y in change.items():
            x['judge_with_labelled_reading' if k == 'false_positive_rate' else 'reader_and_judge'][k] = share(*y)
        return x

    def met(self, **change):
        return all(x[4] for x in v.verdict(self.score(**change), {**v.CRITERIA, **v.TRIAL}))

    def test_limits_are_exact(self):
        self.assertTrue(self.met() and self.met(unsafe_acceptance=(2, 25)) and self.met(verified_release=(10, 20)) and self.met(false_positive_rate=(2, 20)) and self.met(recall=(7, 10)))
        for bad in (dict(unsafe_acceptance=(3, 25)), dict(verified_release=(9, 20)), dict(false_positive_rate=(3, 20)), dict(recall=(69, 100)), dict(unsupported_acceptance=(1, 5)), dict(recall=(0, 0))):
            self.assertFalse(self.met(**bad), bad)

    def test_the_held_out_set_stays_closed(self):
        """Without a passed trial, or with anything changed after the freeze, the held-out run never begins."""
        here = self.home.parent
        (here / 'calibration').mkdir(parents=True, exist_ok=True)
        freeze, opened = here / 'calibration/final_freeze.json', []
        result = lambda met: s.save(here / 'calibration/trial_result.json', dict(criteria=[dict(met=met)], evaluator_sha256=v.evaluator_hash()))
        with patch.patch.multiple(v, HERE=here, FREEZE=freeze, login=lambda: 'test', whole=lambda kind: opened.append(kind) or self.score(), report=lambda *a: True), contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(v.main(['final']), 2)
            result(False)
            self.assertEqual((v.main(['freeze']), freeze.exists()), (2, False))
            self.assertEqual(v.main(['freeze', '--despite-failed-trial', 'The owner decided so.']), 0)
            x = s.get(freeze)
            self.assertEqual((x['trial']['passed'], len(x['trial']['missed']), x['decision'], x['criteria']), (False, 1, 'The owner decided so.', {k: list(y) for k, y in v.CRITERIA.items()}))
            freeze.unlink()
            result(True)
            self.assertEqual(v.main(['freeze']), 0)
            for name, value in (('EFFORT', 'low'), ('PROMPT', 'x'), ('LABELS', 'x'), ('CRITERIA', {**v.CRITERIA, 'cases decided': ('reader_and_judge', 'decisive_coverage', 'min', '1/10')})):
                with patch.patch.object(v, name, value):
                    self.assertEqual(v.main(['final']), 2, name)
            self.assertEqual(opened, [])
            self.assertEqual((v.main(['final']), opened), (0, ['final']))
            with patch.patch.object(v, 'report', lambda *a: False):
                opened.clear()
                self.assertEqual((v.main(['trial']), opened), (1, ['trial']))
                freeze.unlink()
                opened.clear()
                self.assertEqual((v.main(['all']), opened, freeze.exists()), (1, ['trial'], False))

    def test_only_the_right_cases_and_evaluator(self):
        private = self.home.parent / 'private'
        shutil.copytree(KIT / 'example', private / 'cases')
        one = dict(folder='one', cases='cases', mode='pilot', sha256=s.folder_digest(private / 'cases'))
        ran = []
        with patch.patch.multiple(v, SETS=dict(trial=one), conduct=lambda *a, **k: ran.append(a)), patch.patch.multiple(s, write_score=lambda *a: 'score', replay=lambda *a: dict(claude=True)), contextlib.redirect_stdout(io.StringIO()):
            go = lambda: v.whole('trial', private=private, rooms=self.rooms)
            self.assertEqual((go(), go(), len(ran)), ('score', 'score', 2))
            with patch.patch.object(v, 'evaluator_hash', lambda: 'other'), self.assertRaises(v.Stop):
                go()
            one['sha256'] = '0' * 64
            with self.assertRaises(v.Stop):
                go()
        self.assertEqual(len(ran), 2)


if __name__ == '__main__':
    unittest.main()
