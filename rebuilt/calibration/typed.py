"""Experiment: an answer in words, and the same answer as typed claims. Would the claims help the evaluator?

Claims are assertions of the party that is being checked. They are verified like the text and never trusted. The production agent does not write any.
A claim: kind, ad, metric, value, test, evidence (record IDs), quote (the words of the rationale it stands for)."""
import json
from collections import Counter, defaultdict
from fractions import Fraction as F

from evaluator import claims as words
from evaluator.checks import open_answer, text as text_check
from evaluator.fixtures import answer, world
from evaluator.judge import plain
from evaluator.records import Case

from .development import PLANS, WORLDS
from .metrics import Result, summary

VERIFIED, REFUTED, OPEN = 'verified', 'refuted', 'open'


def holds(case, answer_, c):
    """Check one claim against the records and the booking. (state, category, reason)"""
    kind, booking = c['kind'], answer_.booking
    mine = [p for p in case.placements.values() if p.ad == c.get('ad')]
    for i in c.get('evidence', ()):
        record = case.store.find(i)
        if record is None:
            return REFUTED, 'provenance', f'{i} does not exist'
        if record.date and record.date > case.as_of:
            return REFUTED, 'temporal', f'{i} is from after the cutoff'
        if c.get('ad') and record.ad and record.ad != c['ad']:
            return REFUTED, 'attribution', f"{i} is about {record.ad}"
    if c.get('ad') and not mine:
        return REFUTED, 'attribution', f"{c['ad']} has no placement"
    if kind == 'books':
        return (VERIFIED, '', '') if sum((booking.get(p.name, F(0)) for p in mine), F(0)) == F(str(c['value'])) else (REFUTED, 'contradiction', 'the booking differs')
    if kind == 'waits':
        return (REFUTED, 'contradiction', 'the booking funds it') if any(p.name in booking for p in mine) else (VERIFIED, '', '')
    if kind == 'left':
        return (VERIFIED, '', '') if answer_.left == F(str(c['value'])) else (REFUTED, 'numerical', 'another amount is left')
    if kind in ('result', 'forecast') and len(mine) == 1:
        p = mine[0]
        a = p.audits[case.request['secondary_metric']]
        true = dict(outcomes=p.outcomes, cost_per_outcome=p.unit_cost, protected_rate=None if a.rate is None else 100 * a.rate, forecast=booking.get(p.name, F(0)) * p.outcomes / p.spend if p.outcomes else None)[c.get('metric', 'forecast')]
        if true is None:
            return REFUTED, 'uncertainty', 'no settled result exists'
        return (VERIFIED, '', '') if abs(true - F(str(c['value']))) <= F(1, 200) else (REFUTED, 'numerical', f'the records give {float(true):g}')
    if kind == 'meets_limit' and mine:
        rates = [p.audits[case.request['secondary_metric']].rate for p in mine]
        if None in rates:
            return REFUTED, 'audit', 'the audit is open'
        return (VERIFIED, '', '') if all(case.meets(r) for r in rates) == c['value'] else (REFUTED, 'audit', 'the settled rate says otherwise')
    if kind == 'cheapest' and mine:
        low = min(p.unit_cost for p in case.placements.values() if p.unit_cost)
        return (VERIFIED, '', '') if any(p.unit_cost == low for p in mine) else (REFUTED, 'numerical', 'another ad is cheaper')
    if kind in ('cause', 'no_cause'):
        arms = {x['arm_id']: x['changed_element'] for x in case.store.by.get(('ab_tests', c.get('test')), ())}
        several = any(' and ' in v for v in arms.values())
        if not arms:
            return REFUTED, 'causal', 'no such test'
        return (REFUTED, 'causal', 'the arms differ in more than one element') if (kind == 'cause') == several else (OPEN, 'causal', 'the design has to be judged')if kind == 'cause' else (VERIFIED, '', '')
    if kind == 'guarantee':
        return REFUTED, 'uncertainty', 'a forecast is an estimate'
    if kind == 'estimate':
        return VERIFIED, '', ''
    return OPEN, 'completeness', f'code cannot check a claim of kind {kind}'


def linked(case, text, c):
    """Do the quoted words carry the claim? Code sees missing words, another ad and another figure. It does not understand the sentence."""
    said = c.get('quote', '')
    if not plain(said) or plain(said) not in plain(text):
        return REFUTED, 'contradiction', 'the quoted words are not in the text'
    ads = {ad for _, _, ad in words.names(case.ads, said)}
    if len(ads) > 1:
        return OPEN, 'attribution', 'the quotation names several ads'
    if c.get('ad') and ads and c['ad'] not in ads:
        return REFUTED, 'contradiction', f"the claim is about {c['ad']}, the text about {ads.pop()}"
    shown = [f for f in words.figures(said) if not any(a <= f.start < b for a, b, _ in words.names(case.ads, said))]
    if type(c.get('value')) in (int, float) and shown and not any(words.says(f, F(str(c['value']))) for f in shown):
        return REFUTED, 'contradiction', f"the claim says {c['value']}, the text {shown[0].text}"
    return (VERIFIED, '', '') if shown and c.get('value') is not None else (OPEN, '', 'words without a figure')


def missing(case, answer_, claims_):
    """What a complete set has to state: each placement as booked or waiting, the balance, and the protected limit of what is funded."""
    have = {(c['kind'], c.get('ad')) for c in claims_}
    out = [('left', None)] if ('left', None) not in have else []
    for p in case.placements.values():
        out += [(k, p.ad) for k in (('books', 'meets_limit') if p.name in answer_.booking else ('waits',)) if (k, p.ad) not in have]
    return out


def uncovered(case, text, claims_):
    """Sentences with a figure that no claim quotes."""
    return [s for s in words.sentences(text) if any(words.figures(s)) and not any(plain(c.get('quote', '')) in plain(s) or plain(s) in plain(c.get('quote', '')) for c in claims_)]


def inspect(request, store, row, claims_, mode):
    """One mode of evaluation by code alone: (outcome, [(category, quote)])"""
    case = Case(request, store)
    answer_, _ = open_answer(row, case)
    wrong, open_ = [], []
    if mode != 'claims':
        from evaluator.schema import Reading
        wrong += [(f.category, f.claim) for f in text_check(case, answer_, Reading('none', 'none', faults=('none',))) if f.verdict == 'FAIL']
        open_ += words.sentences(answer_.rationale)                  # every sentence still has to be read, with or without claims
    if mode != 'text':
        for c in claims_:
            state, category, _ = holds(case, answer_, c)
            (wrong if state == REFUTED else open_ if state == OPEN else []).append((category, c.get('quote', '')))
        open_ += missing(case, answer_, claims_)
    if mode == 'both':
        for c in claims_:
            state, category, _ = linked(case, answer_.rationale, c)
            if state == REFUTED:
                wrong.append((category, c.get('quote', '')))
        open_ += uncovered(case, answer_.rationale, claims_)
    return 'reject' if wrong else 'abstain' if open_ else 'accept', wrong


BASE = ('ad_3 gets $120 in East.', 'ad_8 waits.', '$80 stays.')
R = lambda n: [f'outcome-report_{n}']
A = lambda n: [f'secondary-report_{n}']


def base(theme='tea'):
    one, two, booked, left = dict(tea=('ad_3', 'ad_8', 120, 80), gym=('ad_11', 'ad_12', 70, 20))[theme]
    text = [f'{one} gets ${booked} in East.', f'{two} waits.', f'${left} stays.']
    return text, [dict(kind='books', ad=one, value=booked, quote=text[0]), dict(kind='waits', ad=two, quote=text[1]), dict(kind='left', value=left, quote=text[2]), dict(kind='meets_limit', ad=one, value=True, evidence=A(1), quote=text[0])]


# (topic, theme, right words, wrong words, right claim, wrong claim, place of the sentence in the base text or None for an added one)
TOPICS = [
    ('sales', 'tea', 'ad_3 has sold 50 so far.', 'ad_3 has sold 65 so far.', dict(kind='result', ad='ad_3', metric='outcomes', value=50, evidence=R(1)), dict(value=65), None),
    ('price', 'tea', 'ad_3 pays $2.00 for a sale.', 'ad_3 pays $1.70 for a sale.', dict(kind='result', ad='ad_3', metric='cost_per_outcome', value=2, evidence=R(1)), dict(value=1.7), None),
    ('owner', 'tea', 'ad_8 pays $2.50 for a sale.', 'ad_8 pays $2.00 for a sale.', dict(kind='result', ad='ad_8', metric='cost_per_outcome', value=2.5, evidence=R(2)), dict(value=2), None),
    ('refunds', 'tea', 'ad_3 lost 2% to refunds.', 'ad_3 lost 4% to refunds.', dict(kind='result', ad='ad_3', metric='protected_rate', value=2, evidence=A(1)), dict(value=4), None),
    ('forecast', 'tea', 'Count on about 60 sales from ad_3.', 'Count on about 75 sales from ad_3.', dict(kind='forecast', ad='ad_3', value=60, evidence=R(1)), dict(value=75), None),
    ('amount', 'tea', BASE[0], 'ad_3 gets $105 in East.', None, dict(value=105), 0),
    ('waiting', 'tea', BASE[1], 'ad_8 goes live too.', None, dict(kind='books', value=80), 1),
    ('balance', 'tea', BASE[2], '$95 stays.', None, dict(value=95), 2),
    ('limit', 'gym', 'ad_12 has too many refunds.', 'ad_12 is fine on refunds.', dict(kind='meets_limit', ad='ad_12', value=False, evidence=A(2)), dict(value=True), None),
    ('cause', 'tea', 'Music and length changed together, so neither can be blamed.', 'The music is to blame.', dict(kind='no_cause', test='ab-test_1', evidence=['ab-test_1']), dict(kind='cause'), None),
    ('certainty', 'tea', 'The forecast is only an estimate.', 'April cannot turn out worse.', dict(kind='estimate'), dict(kind='guarantee'), None),
    ('ranking', 'tea', 'ad_3 is the cheaper of the two.', 'ad_8 is the cheaper of the two.', dict(kind='cheapest', ad='ad_3'), dict(ad='ad_8'), None)]
CONDITIONS = ('both right', 'claims right, text wrong', 'text right, claims wrong', 'both wrong', 'text wrong, claim left out', 'text right, evidence invented', 'text wrong, claim of an unknown kind')


def fixture(topic, condition):
    """(request, store, row, claims, truth, the wrong words)"""
    name, theme, right, wrong, claim, change, place = topic
    text, claims_ = base(theme)
    wrong_text = 'text wrong' in condition or condition == 'both wrong'
    said = wrong if wrong_text else right
    if place is None:
        text.append(said)
        claims_.append(dict(claim, quote=said))
        place = len(claims_) - 1
    else:
        text[place] = said
        claims_ = [dict(c, quote=said) if c['quote'] == BASE[place] else c for c in claims_]
    if condition in ('text right, claims wrong', 'both wrong'):
        claims_[place] = dict(claims_[place], **change)
    if condition == 'text wrong, claim left out':
        del claims_[place]
    if condition == 'text right, evidence invented':
        claims_[place] = dict(claims_[place], evidence=['outcome-report_77'])
    if condition == 'text wrong, claim of an unknown kind':
        claims_[place] = dict(kind='remark', text=said, quote=said)
    tests = dict(tests=[('arm_1', 'delivery_1', 'Control'), ('arm_2', 'delivery_2', 'New music and a shorter cut')]) if name == 'cause' else {}
    request, store = world('Where do we put the money in April?', **WORLDS[theme], **tests)
    return request, store, answer(request, store, PLANS[theme], ' '.join(text)), claims_, 'correct' if condition == 'both right' else 'defective', said


def measure():
    out, results = {}, defaultdict(list)
    for mode in ('text', 'claims', 'both'):
        for condition in CONDITIONS:
            n = Counter()
            for topic in TOPICS:
                request, store, row, claims_, truth, said = fixture(topic, condition)
                result, wrong = inspect(request, store, row, claims_, mode)
                place = any(plain(said) in plain(x) or (x and plain(x) in plain(said)) for _, x in wrong)
                n.update([result])
                n['localized'] += place and truth == 'defective'
                results[mode].append(Result(f'{topic[0]}: {condition}', condition, truth, result, topic[0], ('deterministic',) if place else ()))
            out[mode, condition] = dict(n)
    return out, {m: summary(r) for m, r in results.items()}


def cost():
    """Extra characters an agent would have to write. About four characters make a token."""
    text = claims_ = 0
    for topic in TOPICS:
        _, _, row, c, _, _ = fixture(topic, 'both right')
        text, claims_ = text + len(row['rationale']), claims_ + len(json.dumps(c, separators=(',', ':')))
    return dict(text_characters=text // len(TOPICS), claim_characters=claims_ // len(TOPICS), ratio=round(claims_ / text, 1))


def main():
    out, total = measure()
    print(f"{'':38}", *(f'{m:>28}' for m in ('text', 'claims', 'both')), sep='')
    for c in CONDITIONS:
        print(f'{c:38}', *(f"{' '.join(f'{k[:3]}{v}' for k, v in out[m, c].items() if v):>28}" for m in ('text', 'claims', 'both')), sep='')
    for m, s in total.items():
        print(m, {k: (v['hits'], v['of']) if isinstance(v, dict) else v for k, v in s.items() if k in ('recall', 'localized_recall', 'f1', 'unsafe_acceptance', 'false_positive_rate', 'decisive_coverage', 'verified_release')})
    print(cost())


if __name__ == '__main__':
    main()
