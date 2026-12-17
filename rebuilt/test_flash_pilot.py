"""Offline tests with mocked API answers. Run from code/: python -B -X utf8 -m unittest test_flash_pilot"""
import contextlib
import io
import json
import random
import unittest
from email.message import Message
from unittest import mock as patch
from urllib.error import HTTPError

import flash_pilot as f
from calibration import mock
from calibration import sessions as s
from calibration.test_sessions import Temporary, anywhere

KEY = 'secret-test-key'


def good(text, **more):
    return 200, json.dumps({'candidates': [{'content': {'parts': [{'text': 'a thought', 'thought': True}, {'text': text}]}, 'finishReason': 'STOP'}], 'modelVersion': f.MODEL, 'responseId': 'r1',
                            'usageMetadata': {'promptTokenCount': 10, 'candidatesTokenCount': 5, 'thoughtsTokenCount': 7}, **more}).encode()


def fault(status, quota=None, delay=None):
    details = [{'violations': [{'quotaId': quota}]}] * bool(quota) + [{'retryDelay': delay}] * bool(delay)
    return status, json.dumps({'error': {'status': 'X', 'message': f'about {KEY}', 'details': details}}).encode()


class Flash(Temporary):
    def setUp(self):
        super().setUp()
        self.prepared(limit=8, sizes=dict(read=4, judge=4))
        self.bodies, self.naps, self.first = [], [], []
        self.change = lambda lines, n: lines

    def send(self, body, key):
        """The scripted model. `first` holds answers that come before the real ones."""
        self.bodies.append(body.decode())
        if self.first:
            x = self.first.pop(0)
            if isinstance(x, Exception):
                raise x
            if x:
                return x
        place = next(p for p in self.rooms.iterdir() if all(q.stem[3:] in self.bodies[-1] for q in (p / 'items').iterdir()) and p.name not in self.seen())
        task = 'judge' if '# Task: check the statements' in self.bodies[-1] else 'read'
        return good('\n'.join(self.change(mock.replies(task, place, self.by, (0, 0, 0), random.Random(1)), len(self.bodies))))

    def seen(self):
        return {s.get(p)['session'] for p in (self.home / 'runs/flash/imports').glob('*.json')}

    def go(self, **more):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            x = f.run(self.home, self.rooms, 'development', KEY, send=self.send, sleep=self.naps.append, check=anywhere, frozen=None, **more)
        self.printed = out.getvalue()
        return x

    def calls(self):
        return s.rows(self.home / 'runs/flash/api/calls.jsonl')

    def test_a_whole_run(self):
        x = self.go()
        self.assertEqual((len(self.bodies), self.naps), (4, []))
        self.assertEqual([x['completion'][t]['ok'] for t in s.TASKS], [8, 8])
        self.assertEqual(x['requirement_reading']['as_written']['whole_reading_right']['rate'], 1)
        self.assertEqual(s.replay(self.home, 'development'), {'flash': True})
        record = s.get(self.home / 'runs/flash/imports/001.json')
        self.assertEqual((record['model'], record['tokens']['thoughtsTokenCount'], record['temperature']), (f.MODEL, 7, 'not set'))
        for c in self.calls():
            raw = (self.home / 'runs/flash/api' / c['response_file']).read_bytes()
            self.assertEqual((s.sha(raw), c['http_status'], c['config']), (c['response_sha256'], 200, f.CONFIG))
        self.go()
        self.assertEqual(len(self.bodies), 4, 'a finished run asks nothing')

    def test_only_the_session_files_are_sent(self):
        other = s.export(self.home, 'manual', 'read', self.rooms / 'manual', check=anywhere)
        self.rooms = self.rooms / 'flash'
        self.go()
        for body, place in zip(self.bodies, other):
            x = json.loads(body)
            self.assertEqual(x['generationConfig'], f.CONFIG)
            files = sorted(p for p in place.rglob('*') if p.is_file())
            files.sort(key=lambda p: p.relative_to(place).as_posix())
            self.assertEqual(x['contents'][0]['parts'][0]['text'], f.PROMPT + ''.join(f'\n===== {p.relative_to(place).as_posix()} =====\n{p.read_text(encoding="utf-8")}' for p in files), 'same files, groups and order as a manual run')

    def test_retries(self):
        self.first = [fault(429, 'PerMinute-FreeTier', '30s'), fault(503), TimeoutError('slow')]
        self.go()
        self.assertEqual(len(self.bodies), 7)
        self.assertTrue(30 <= self.naps[0] <= 33 and 40 <= self.naps[1] <= 43 and 80 <= self.naps[2] <= 83)
        self.assertEqual([c['http_status'] for c in self.calls()[:4]], [429, 503, None, 200])

    def test_stops(self):
        for answers, text, n in (([fault(503)] * 4, 'No answer after 4', 4), ([fault(429, 'PerDay-FreeTier')], 'daily quota', 1), ([fault(429, 'PerMinute-PaidTier1')], 'not a free-tier', 1),
                                 ([fault(400)], 'HTTP 400', 1), ([fault(429, 'PerMinute-FreeTier', '900s')], '900 seconds', 1)):
            self.first, self.bodies = list(answers), []
            with self.assertRaisesRegex(f.Stop, text):
                self.go()
            self.assertEqual(len(self.bodies), n)
        self.assertEqual(self.seen(), set())
        self.assertNotIn(KEY.encode(), b''.join(p.read_bytes() for p in self.home.rglob('*') if p.is_file()))
        self.assertEqual(self.go()['completion']['judge']['ok'], 8, 'the same command continues')

    def test_another_model_is_not_accepted(self):
        self.first = [good('x', modelVersion='gemini-4')]
        for _ in range(2):
            with self.assertRaisesRegex(f.Stop, 'gemini-4'):
                self.go()
        self.assertEqual((len(self.bodies), self.seen()), (1, set()))

    def test_malformed_answers_stay(self):
        """An unusable reply counts as it is. Only an item without any reply is asked again, once."""
        def change(lines, n):
            if n == 1:
                x = json.loads(lines[0])
                return [json.dumps(dict(x, reply='no')), *lines[1:3], '{"item": "cut']
            return [] if n == 3 else lines
        self.change = change
        x = self.go()
        self.assertEqual((x['completion']['read']['malformed'], x['completion']['read']['ok'], x['completion']['read']['without_reply']), (1, 6, 1))
        self.assertEqual([c['session'] for c in self.calls()][2:3], [s.rows(self.home / 'runs/flash/sessions.jsonl')[2]['session']])
        self.assertEqual((len(self.bodies), x['completion']['judge']['ok']), (5, 8))
        raw = (self.home / 'runs/flash/raw').glob('001_*')
        self.assertTrue(next(raw).read_text(encoding='utf-8').endswith('{"item": "cut'))

    def test_an_answer_is_not_asked_twice(self):
        """The run ends between the stored answer and its import."""
        with patch.patch.object(s, 'take', side_effect=OSError('disk')), self.assertRaises(OSError):
            self.go()
        self.go()
        self.assertEqual(len(self.bodies), 4)

    def test_refusals(self):
        with self.assertRaisesRegex(f.Stop, '20 development'):
            f.run(self.home, self.rooms, 'development', KEY, send=self.send)
        place = s.export(self.home, f.RUN, 'read', self.rooms, check=anywhere)[0]
        next(place.glob('items/*')).write_text('{}', encoding='utf-8')
        with self.assertRaisesRegex(f.Stop, 'not as it was exported'):
            self.go()
        with patch.patch.dict('os.environ', {'GEMINI_API_KEY': ''}), patch.patch.object(f, 'run') as run, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual((f.main([]), f.main(['--free-tier-confirmed'])), (2, 2))
        run.assert_not_called()
        self.assertIn('GEMINI_API_KEY is not set', err.getvalue())
        self.assertEqual(self.bodies, [])

    def test_the_request(self):
        seen = []

        class Opener:
            def open(self, request, timeout):
                seen.append(request)
                raise HTTPError(request.full_url, 503, 'busy', Message(), io.BytesIO(b'{"error": {}}'))
        with patch.patch.object(f.urllib.request, 'build_opener', return_value=Opener()):
            self.assertEqual(f.post(b'{}', KEY), (503, b'{"error": {}}'))
        self.assertEqual((seen[0].full_url, seen[0].get_method(), seen[0].get_header('X-goog-api-key')), (f.URL, 'POST', KEY))
        self.assertNotIn(KEY, seen[0].full_url)
        self.assertIsNone(f.NoRedirect().redirect_request(seen[0], None, 302, '', {}, 'https://example.com'))


if __name__ == '__main__':
    unittest.main()
