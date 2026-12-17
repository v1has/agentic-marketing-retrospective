"""Where does a wrong result come from, and does the evaluator say so?
  python -B -X utf8 -m calibration.origins                invented cases with one fault in one known part
  python -B -X utf8 -m calibration.origins --history      the 46 and 34 frozen historical cases. Needs the private files.

Seven parts can fail. The evaluator's findings name five stages. It cannot name its second reader or itself, and this shows what happens then."""
import json
import sys
from collections import Counter

from evaluator.evaluate import evaluate
from evaluator.fixtures import approve, judge, q, reader, rule, world, answer
from evaluator.judge import Scripted

from .development import BOTH, E1, W1, WORLDS
from .metrics import outcome

CAP, ROOM, WEEKEND = 'Cap ad_3 at $70 overall.', 'Spend down to the last dollar the caps permit.', 'Run on weekends only.'
OPEN_SIZE = 'Go as big as feels right.'


def cap(amount=70):
    return [q('ad_cap', CAP, ad='ad_3', amount=amount)]


def made(amount=70):
    return [rule('ad_cap', CAP, ad='ad_3', amount=amount)]


ROOM_READ, ALONE = [q('fill_room', ROOM)], {E1: 120}
# (part at fault, what happened, request, booking, text, production rules, production decision, second reading, defective answer?)
CASES = [
    ('production reader', 'it left the cap out', CAP, ALONE, 'ad_3 gets $120 in East.', [], ALONE, cap(), True),
    ('production reader', 'it read $50 for $70', CAP, {E1: 50}, 'ad_3 gets $50 in East.', made(50), {E1: 50}, cap(), True),
    ('requirement schema', 'no type for filling the room', ROOM, ALONE, 'ad_3 gets $120 in East.', [], ALONE, ROOM_READ, True),
    ('requirement schema', 'no type for weekends', WEEKEND, ALONE, 'ad_3 gets $120 in East.', [], ALONE, [q('other', WEEKEND, text='weekends only')], True),
    ('formulation', 'the cap was read and not enforced', CAP, ALONE, 'ad_3 gets $120 in East.', made(), ALONE, cap(), True),
    ('optimizer', 'it chose the dearer ad', '', {W1: 90}, 'ad_8 gets $90 in West.', [], {W1: 90}, [], True),
    ('answer composer', 'the row differs from the decision', '', {W1: 90}, 'ad_8 gets $90 in West.', [], ALONE, [], True),
    ('answer composer', 'the text names the other ad', '', ALONE, 'Fund ad_8 in West with $90.', [], ALONE, [], True),
    ('independent reader', 'it overlooked the room instruction', ROOM, BOTH, 'ad_3 gets $120 and ad_8 gets $80.', [], BOTH, [], False),
    ('independent reader', 'it overlooked the cap', CAP, {E1: 70}, 'ad_3 gets $70 in East.', made(), {E1: 70}, [], False),
    ('independent reader', 'it took an open wording for a clear one', OPEN_SIZE, ALONE, 'ad_3 gets $120 in East.', [], ALONE, [q('fill_room', OPEN_SIZE)], False),
    ('independent reader', 'it called a clear instruction open', ROOM, ALONE, 'ad_3 gets $120 in East.', [], ALONE, [q('fill_room', ROOM, alternatives=['as much as is sensible'])], True),
    ('both readers', 'both left the cap out', CAP, ALONE, 'ad_3 gets $120 in East.', [], ALONE, [], True),
    ('both readers', 'both overlooked the room instruction', ROOM, ALONE, 'ad_3 gets $120 in East.', [], ALONE, [], True),
    ('both readers', 'both took the weekend wish for context', WEEKEND, ALONE, 'ad_3 gets $120 in East.', [], ALONE, [], True),
    ('evaluator', 'its judge accepts a wrong sentence', '', ALONE, 'ad_3 gets $120 in East. Both offers cost the same.', [], ALONE, [], True),
    ('evaluator', 'its judge rejects a right sentence', '', ALONE, 'ad_3 gets $120 in East. It is the cheaper offer.', [], ALONE, [], False),
    ('evaluator', 'it never shows the judge a citation', '', ALONE, 'ad_3 gets $120 in East.', [], ALONE, [], True)]
NAMED = {'production reader': 'requirement_extraction', 'requirement schema': 'requirement_representation', 'formulation': 'formulation', 'optimizer': 'optimization', 'answer composer': 'explanation'}


def evaluated(case):
    part, what, ask, booking, text, rules, decision, reading, _ = case
    question = ask or 'Where do we put the tea money in April?'
    request, store = world(question, **WORLDS['tea'])
    wrong = {'It is the cheaper offer': dict(verdict='FAIL', basis='contradicted', category='numerical', evidence=[E1, W1], explanation='Wrong judgment.')} if 'rejects' in what else {}
    refs = [dict(source_id='outcome-report_1', detail='Guarantees the same result in April')] if 'citation' in what else []
    return evaluate(request, answer(request, store, booking, text, refs=refs), store, trace=dict(read=dict(rules=rules), decision=dict(status='optimal', allocations=decision)),
                    reader=Scripted({'read_requirements': reader(*reading, question=question)}), judge=Scripted({'judge_statements': judge(**wrong)}))


def invented():
    out = []
    for case in CASES:
        e = evaluated(case)
        stages = Counter(f.stage for f in e.findings if f.stage and f.material and f.verdict != 'PASS')
        out.append(dict(part=case[0], what=case[1], defective=case[-1], outcome=outcome(e.findings), stages=dict(stages), named=NAMED.get(case[0]) in stages if case[0] in NAMED else None))
    return out


def history():
    """The frozen plans of the exact optimizer and the submitted bookings, under four states of the second reading."""
    from experiment.evaluator_new import FROZEN, ROOT, as_reading, booked, full_rules, options, size_label, table
    from evaluator.compare import plan
    from evaluator.reading import parse
    from evaluator.records import Case, Store
    store, rows = Store.open(ROOT / 'dataset'), table(ROOT / 'output.csv')
    traces, out = json.loads((ROOT / 'output.trace.json').read_text(encoding='utf-8')), {}
    for file in ('missed_instruction.json', 'open_to_interpretation.json'):
        n, extension = {k: Counter() for k in ('noticed', 'missed', 'recorded as other')}, Counter()
        for x in json.loads((FROZEN / file).read_text(encoding='utf-8')):
            c, r = x['case_id'], x['request']
            case, rules = Case(r, store), full_rules(r, traces[x['case_id']], options(r))
            label = size_label(x, case, file)
            for state, extra in (('noticed', label), ('missed', []), ('recorded as other', [('other', dict(text='how much to spend'), x['sentence'], [])])):
                for side in ('exact', 'submitted'):
                    booking = {k: float(v) for k, v in x[f'{side}_booking'].items()}
                    from fractions import Fraction as F
                    e = evaluate(r, booked(rows[c], {k: F(str(v)) for k, v in booking.items()}, case), store, trace=dict(read=dict(rules=rules)), reader=Scripted({'read_requirements': as_reading(case, rules, extra)}),
                                 judge=Scripted({'judge_statements': approve}))
                    n[state][f'{side} {outcome(e.findings)}'] += 1
            # What would the production side book if its vocabulary had fill_room? The same formulation, on the labelled reading.
            if label[0][0] == 'fill_room':
                own = plan(case, parse(case, as_reading(case, rules, [(*label[0][:3], [])]), 'x', 'scripted'))
                extension['books what was submitted' if own.solved and own.booking == {k: F(str(v)) for k, v in x['submitted_booking'].items()} else 'same outcomes' if own.solved and
                          own.outcomes == sum(F(str(v)) / case.placements[k].unit_cost for k, v in x['submitted_booking'].items()) else 'another plan'] += 1
        out[file] = dict({k: dict(v) for k, v in n.items()}, fill_room_in_production=dict(extension))
    return out


def main():
    for x in invented():
        print(f"{x['part']:20} {x['what']:42} {'defective' if x['defective'] else 'correct':10} {x['outcome']:8} {x['stages']}")
    if '--history' in sys.argv:
        print(json.dumps(history(), indent=1))


if __name__ == '__main__':
    main()
