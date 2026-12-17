"""A complete experiment without any model: export, replies with typical faults, import, freeze, score, comparison and replay.

The replies are the labels with planted errors. The scores show that the harness works and say nothing about any model.
  python -B -X utf8 -m calibration.mock FOLDER          run it in a new folder
  python -B -X utf8 -m calibration.mock --write         renew the stored example in calibration/mock_experiment"""
import json
import random
import shutil
import sys
import tempfile
from pathlib import Path

from . import sessions as s
from .cases import gold_judge, gold_reading

STORED = Path(__file__).resolve().parent / 'mock_experiment'
CASES, LIMIT, SIZES = 'development', 12, dict(read=6, judge=4)
# run: (model, repetition, chance to drop a requirement, to miss a defect, to raise a false alarm)
RUNS = {'mock-a-1': ('mock model A', 1, 0, 0, 0), 'mock-a-2': ('mock model A', 2, 0, .1, 0), 'mock-b-1': ('mock model B', 1, .5, .5, .02)}


def replies(task, place, by, rates, dice):
    """One line per item, in the order of the files."""
    out = []
    for p in sorted((place / 'items').glob('*.json')):
        x = s.get(p)
        c = by[x['item']]
        drop, miss, alarm = rates
        if task == 'read':
            body = gold_reading(c)
            gone = {q['id'] for q in body['requirements'] if dice.random() < drop}
            body = dict(requirements=[q for q in body['requirements'] if q['id'] not in gone], sentences={k: [i for i in ([v] if isinstance(v, str) else v) if i not in gone] or ['context'] for k, v in body['sentences'].items()})
        else:
            body = gold_judge(c)(s.judging(c, s.Offline())[1])
            for j in body['judgments']:
                if j['verdict'] == 'FAIL' and dice.random() < miss:
                    j.update(verdict='PASS', basis='supported', explanation='Planted miss.')
                elif j['verdict'] == 'PASS' and dice.random() < alarm:
                    j.update(verdict='FAIL', basis='contradicted', explanation='Planted false alarm.')
        out.append(json.dumps(dict(item=x['item'], reply=body), ensure_ascii=False))
    return out


def spoil(lines, n):
    """Faults that real sessions produce. Returns the text of the reply file."""
    if n == 0:          # stopped early, with the last line cut off
        return '\n'.join(lines[:-2] + [lines[-2][:40]]) + '\n'
    if n == 1:          # a fence around everything, one line twice, one invented item
        return '```json\n' + '\n'.join([*lines, lines[0], '{"item": "item_0000000000", "reply": {}}']) + '\n```\n'
    if n == 2:          # two different replies for one item, and one reply without the required parts
        other = json.loads(lines[0])
        other['reply'] = dict(judgments=other['reply']['judgments'][:1])
        bad = json.loads(lines[1])
        bad['reply'] = dict(verdict='PASS')
        return '\n'.join([lines[0], json.dumps(other), json.dumps(bad), *lines[2:]]) + '\n'
    return '\n'.join(lines) + '\n'


def play(folder, rooms, say=print):
    folder, rooms = Path(folder), Path(rooms)
    m = s.prepare(folder, CASES, 'mock', limit=LIMIT, sizes=SIZES, mode='mock')
    say(f"prepared {m['cases']} cases")
    cases, _ = s.cases_from(CASES, limit=LIMIT)
    names = {c.name: c for c in cases}
    by = {i: names[n] for i, n in s.get(folder / 'key.json').items()}
    dice = random.Random(20261216)
    for run, (model, repetition, *rates) in RUNS.items():
        for task in s.TASKS:
            round_ = 0
            while places := s.export(folder, run, task, rooms, repetition=repetition, check=lambda p: Path(p).resolve()):
                for n, place in enumerate(places):
                    fault = {('mock-a-1', 'read', 0, 0): 0, ('mock-a-1', 'judge', 0, 0): 1, ('mock-b-1', 'judge', 0, 1): 2}.get((run, task, round_, n), 9)
                    (place / 'replies.jsonl').write_text(spoil(replies(task, place, by, rates, dice), fault), encoding='utf-8', newline='\n')
                    x = s.take(folder, place, product='Mock', model=model, session_id=f'{run}-{task}-{round_}-{n}', started='2026-12-16T10:00', finished='2026-12-16T10:07', note='Continued after an interruption' if round_ else '')
                    say(f"{run} {task} {place.name}: {x['completion']}", {k: x[k] for k in ('duplicates', 'unknown', 'broken', 'remarks', 'problems') if x[k]} or '', [v for v in x['status'].values() if v not in ('ok', 'missing')] or '')
                round_ += 1
            if task == 'read':
                s.freeze(folder, run)
                say(f'{run} reading frozen')
        say('\n'.join(s.lines(s.write_score(folder, run, CASES))))
    s.save(folder / 'comparison.json', s.compared([s.get(p) for p in sorted(folder.glob('runs/*/score.json'))]))
    again = s.replay(folder, CASES)
    say('replay gives the same scores', again)
    return again


def main():
    with tempfile.TemporaryDirectory() as rooms:
        if '--write' in sys.argv:
            shutil.rmtree(STORED, ignore_errors=True)
            play(STORED, rooms)
            (STORED / '.gitattributes').write_text('* -text\n', encoding='utf-8', newline='\n')        # hashes need the exact bytes
        else:
            play(sys.argv[1], rooms)


if __name__ == '__main__':
    main()
