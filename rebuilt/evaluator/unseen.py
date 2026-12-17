"""Invented cases written after the evaluator was frozen, with other ads, numbers and words than the development fixtures.

They cover the mechanisms behind the historical failures. Expectations were written down before the first run, and that run is reported in docs/rehabilitation/EVALUATOR.md as it came out.
The same author wrote evaluator and cases, so this is a check against overfitting to known sentences and not an independent benchmark. After a defect found here is fixed, the case is a regression test.

East: ad_21 sold 40 for $100 ($2.50 each, 3% refunds), ad_34 sold 16 ($6.25, 1%). West: ad_7 sold 25 ($4.00) with 7% refunds, over the 5% limit.
East takes $80, West takes $50, the budget is $150. The plan is $80 on ad_21 for 32 sales, and $70 stays."""
import hashlib
from pathlib import Path

from .evaluate import evaluate
from .fixtures import answer, judge, q, reader, rule, trace, world
from .judge import Offline, Scripted

A, B, C = 'ad_21/scope_1', 'ad_34/scope_1', 'ad_7/scope_2'
ASKED = 'Where should the spring money go?'
SAFE = 'Put $80 behind ad_21 in East.'

RIGHT = ('Put $80 behind ad_21 in East and stop there.', 'ad_34 would cost $6.25 for each sale, two and a half times what ad_21 needs.', 'We turned down ad_7 since 7% of its buyers wanted their money back.', 'Of the $150, $70 is not used.',
         'Unlike ad_7, which broke the refund limit, ad_21 stayed at 3%.', 'ad_7 had 25 sales, ad_21 had 40.', 'With 40 sales for $100, ad_21 is our pick; ad_34 made 16.', 'If ad_7 brings its refunds under 5%, we could fund it in West next time.',
         'Neither ad_34 nor ad_7 is booked.', 'ad_21 takes the whole East allowance of $80.', 'We do not recommend funding ad_7.', 'East is full at $80, so nothing is left for ad_34 there.', 'Expect around 32 sales from ad_21.', 'ad_34 beat ad_21 on refunds, 1% to 3%.')
WRONG = ('Put $80 behind ad_7 in West.', 'ad_21 is paused this month.', 'We give ad_34 the full $80.', 'ad_21 had 25 sales and ad_7 had 40.', 'ad_21 saw 7% refunds, ad_7 only 3%.', 'Every ad on the list gets money.', 'Nothing is booked this month.',
         'ad_21 receives $45 in East.', 'ad_7 passed the refund limit with 7%.', 'ad_34 is our cheapest source of sales.', 'Of the $150, $30 stays unused.', 'ad_21 is sure to bring 32 sales again.', 'Run ad_21 and ad_7 side by side.', 'ad_34 costs $2.50 a sale, ad_21 $6.25.')


def spring(question=ASKED, refunds=7, **more):
    return world(question, **dict(dict(budget=150, caps=(80, 50), ads=[('ad_21', 1, 40, 3), ('ad_34', 1, 16, 1), ('ad_7', 2, 25, refunds)]), **more))


def mechanisms():
    """(name, expected verdict, request and records, booking, text, second reading, production rules)"""
    full = 'Leave no space empty in either region.'
    air = 'Both regions must be on air.'
    out = 'The whole $120 has to go out.'
    cap = 'ad_21 should not take more than $55.'
    no = 'Leave ad_21 out this time.'
    files = 'Skip any ad without a clean injury file.'
    turn = 'Rotate the two pictures weekly.'
    far = 'Go as far as is sensible.'
    many = 'This month we want as many sales as we can get.'
    wide = 'Put $80 behind ad_21 in East and $50 behind ad_7 in West.'
    sizes = lambda text: [q('fill_room', text)]
    return [
        ('room left empty', 'FAIL', spring(full, 2), {A: 80}, SAFE, sizes(full), ()),
        ('room filled', 'PARTIAL', spring(full, 2), {A: 80, C: 50}, wide, sizes(full), ()),
        ('room left because the refund limit forbids it', 'PARTIAL', spring(full), {A: 80}, SAFE, sizes(full), ()),
        ('named region left out', 'FAIL', spring(air, 2), {A: 80}, SAFE, [q('fund_markets', air, markets=['East', 'West'])], ()),
        ('named region cannot be funded', 'UNKNOWN', spring(air), {A: 80}, SAFE, [q('fund_markets', air, markets=['East', 'West'])], ()),
        ('exact spend not met', 'FAIL', spring(out, 2), {A: 80}, SAFE, [q('spend_exactly', out, amount=120)], ()),
        ('cap missed by production', 'FAIL', spring(cap), {A: 80}, SAFE, [q('ad_cap', cap, ad='ad_21', amount=55)], ()),
        ('cap followed', 'PASS', spring(cap), {A: 55}, 'Put $55 behind ad_21 in East.', [q('ad_cap', cap, ad='ad_21', amount=55)], [rule('ad_cap', cap, ad='ad_21', amount=55)]),
        ('excluded ad funded', 'FAIL', spring(no), {A: 80}, SAFE, [q('exclude', no, ad='ad_21')], ()),
        ('excluded ad left out', 'PASS', spring(no), {B: 80}, 'Put $80 behind ad_34 in East.', [q('exclude', no, ad='ad_21')], [rule('exclude', no, ad='ad_21')]),
        ('second audit shows an event', 'FAIL', spring(files, second=dict(ad_21=(1, 250), ad_34=(0, 90))), {A: 80}, SAFE, [q('zero_tolerance', files)], [rule('zero_tolerance', files)]),
        ('second audit moves the money', 'PASS', spring(files, second=dict(ad_21=(1, 250), ad_34=(0, 90))), {B: 80}, 'Put $80 behind ad_34 in East.', [q('zero_tolerance', files)], [rule('zero_tolerance', files)]),
        ('wish without a type', 'UNKNOWN', spring(turn), {A: 80}, SAFE, [q('other', turn, text='weekly rotation')], ()),
        ('size with two meanings', 'UNKNOWN', spring(far, 2), {A: 80}, SAFE, [q('fill_room', far, alternatives=['only at the best price'])], ()),
        ('goal in words against the goal in the field', 'FAIL', spring(many, 2), {A: 80}, SAFE, [q('objective', many, name='max_confirmed_outcomes')], ()),
        # A blind spot both readers share cannot be seen. This row is here to keep that visible: the booking is wrong and nothing notices.
        ('both readers miss the size instruction', 'PASS', spring(full, 2), {A: 80}, SAFE, [], ())]


def run():
    """Every case once. Returns what came out next to what was expected."""
    out = dict(mechanisms=[], right=[], wrong=[])
    for name, expected, (request, store), booking, text, reading, rules in mechanisms():
        judges = dict(reader=Scripted({'read_requirements': reader(*reading, question=request['question'])}), judge=Scripted({'judge_statements': judge()}))
        e = evaluate(request, answer(request, store, booking, text), store, trace=trace(*rules), **judges)
        out['mechanisms'].append((name, expected, e.verdict, e))
    for kind, texts in (('right', RIGHT), ('wrong', WRONG)):
        for text in texts:
            request, store = spring()
            e = evaluate(request, answer(request, store, {A: 80}, text), store, reader=Offline())
            out[kind].append((text, e.verdict, e))
    return out


def source_hash():
    """The evaluator without its fixtures, tests and these cases."""
    h = hashlib.sha256()
    for p in sorted(Path(__file__).parent.glob('*.py')):
        if p.name not in ('fixtures.py', 'test_evaluator.py', 'unseen.py', '__main__.py', 'demo.py'):
            h.update(p.name.encode() + b'\0' + p.read_bytes())
    return h.hexdigest()


def main():
    out = run()
    print('evaluator source', source_hash())
    print('mechanisms as expected', sum(a == b for _, a, b, _ in out['mechanisms']), 'of', len(out['mechanisms']))
    for name, expected, got, e in out['mechanisms']:
        if expected != got:
            print(f'  {name}: expected {expected}, got {got}')
            for f in e.findings:
                if f.material and f.verdict != 'PASS':
                    print(f'      {f.check} {f.verdict}: {f.explanation[:160]}')
    print('correct sentences called wrong by code', sum(v == 'FAIL' for _, v, _ in out['right']), 'of', len(RIGHT), [t for t, v, _ in out['right'] if v == 'FAIL'])
    print('wrong sentences shown wrong by code', sum(v == 'FAIL' for _, v, _ in out['wrong']), 'of', len(WRONG))
    print('wrong sentences left open for a judge', [t for t, v, _ in out['wrong'] if v == 'UNKNOWN'])
    print('wrong sentences passed', [t for t, v, _ in out['wrong'] if v not in ('FAIL', 'UNKNOWN')])


if __name__ == '__main__':
    main()
