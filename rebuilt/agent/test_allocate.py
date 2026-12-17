"""The exact optimizer inside the whole agent: reading, creative check, adapter, optimizer, verifier, draft, review, row, files.
The requests and records are made up and live in a temporary folder in the real table format. The model is a local stand-in, and no network is used.
Run from code/: python -B -X utf8 -m agent.test_allocate"""
import atexit
import csv
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import replace
from fractions import Fraction as F
from pathlib import Path

HOME = Path(tempfile.mkdtemp())
atexit.register(shutil.rmtree, HOME, ignore_errors=True)
os.environ['AGENT_DATASET'] = str(HOME)         # before the agent looks for its data

import main  # noqa: E402
import recover  # noqa: E402
import optimizer.solve  # noqa: E402, F401

from . import allocate, dossier, gemini_reader, models, output, review, writer  # noqa: E402
from .evidence import options, requests  # noqa: E402

solver = sys.modules['optimizer.solve']         # the package exports a function of the same name
models.GAP, models.WAIT = {}, 0
SCHEMA = dict(
    case_scopes='scope_id, case_id, country, region, audience, platform, channel, device, os, language, age_band, eligible, max_spend_usd',
    ads='ad_id, campaign_id, ad_copy, cta, media_path, ad_source, brand', ad_limits='limit_id, scope_id, ad_id, max_spend_usd, remaining_capacity, effective_on, reported_on, reason',
    delivery_report='delivery_id, scope_id, delivery_date, impressions, clicks, interactions, video_starts, spend_usd, ad_id',
    outcome_reports='report_id, delivery_id, event, stage, count, reported_on, settles_on, measurement_definition',
    secondary_reports='report_id, delivery_id, metric, numerator, denominator, window_days, reported_on, settles_on',
    ab_tests='comparison_id, arm_id, delivery_id, assignment_method, changed_element, held_fixed, reported_on',
    video_segment_metrics='segment_report_id, delivery_id, segment_start_ms, segment_end_ms, playbacks_at_start, playbacks_at_end, cta_clicks, reported_on')
COST, MOST, NET = 'cost_per_outcome', 'max_confirmed_outcomes', 'net_value'
OPEN = 1000         # a market limit that never binds


def rule(kind, quote, ads=(), market='', nums=(), text=''):
    return dict(type=kind, ads=list(ads), market=market, nums=list(nums), text=text, quote=quote)


# name: goal, budget, {market: cap}, [(ad, market, outcomes from $100, failures of 100, signed limit, note, remaining capacity)], question, rules the reader finds
CASES = dict(
    crossing=(MOST, 100, dict(East=50, West=50), [('a', 'East', 100, 1), ('a', 'West', 90, 1), ('b', 'East', 90, 1)], 'Ad a may use at most $50 in total.', [('ad_cap', 'at most $50 in total', 'a', '', [50])]),
    cheaper=(COST, 100, dict(East=40, West=OPEN), [('a', 'East', 50, 1), ('b', 'West', 40, 1)], 'Which ads should run?', []),
    flat=(COST, 80, dict(East=OPEN), [('a', 'East', 50, 1)], 'Where should the money go?', []),
    level=(COST, 100, dict(East=30, West=45), [('a', 'East', 50, 1), ('b', 'West', 50, 1)], 'Where should the money go?', []),
    pending=(COST, 100, dict(East=OPEN), [('a', 'East', 90, None), ('b', 'East', 50, 1)], 'Where should the money go?', []),
    failing=(COST, 100, dict(East=OPEN), [('a', 'East', 90, 40), ('b', 'East', 0, 1)], 'Where should the money go?', []),
    earning=(NET, 100, dict(East=60, West=OPEN), [('a', 'East', 50, 1), ('b', 'West', 10, 1)], 'Where should the money go?', []),
    whole=(MOST, 100, dict(East=OPEN), [('a', 'East', 90, 1, 120, 'This booking is indivisible.'), ('b', 'East', 50, 1, 70, 'This booking is indivisible.')], 'Where should the money go?', []),
    stock=(MOST, 100, dict(East=OPEN), [('a', 'East', 50, 1, 100, 'Stock for the remaining days.', 20), ('b', 'East', 40, 1)], 'Where should the money go?', []),
    tied=(MOST, 100, dict(East=OPEN), [('a', 'East', 50, 3), ('b', 'East', 50, 1)], 'Where should the money go?', []),
    shown=(COST, 100, dict(East=OPEN), [('a', 'East', 90, 1), ('b', 'East', 50, 1)], 'Only fund a video that shows the cup.', [('creative_condition', 'shows the cup', None, '', [], 'shows the cup')]),
    muddled=(COST, 100, dict(East=OPEN), [('a', 'East', 90, 1)], 'Spend at most $40 on ad a, or rather at most $60.', [('ad_cap', 'at most $40', 'a', '', [40]), ('ad_cap', 'at most $60', 'a', '', [60])]),
    unclear=(COST, 100, dict(East=OPEN), [('a', 'East', 90, 1)], 'Spend only when the moon is full.', 'the moon is full'),
    offers=(MOST, 100, dict(East=60, West=60), [('a', 'East', 50, 1), ('b', 'West', 50, 1)], 'Judge each package using its combined projected rate. Package one: ad a, $50 for 30. Package two: ad b, $40 for 20.',
            [('quoted_option', 'ad a, $50 for 30', 'a', 'East', [50, 30, 2, 100], 'one'), ('quoted_option', 'ad b, $40 for 20', 'b', 'West', [40, 20, 8, 100], 'two')]),
)


# The same for requests that say how much to buy: the question, then what the size reading finds, then the booking worked out by hand.
# Ad a costs $2 a sale in East (room $40), ad b $2.50 in West (room $45).
SIZED = dict(
    fill=('Use the available room in both markets.', [('fill_room', 'Use the available room')], {'a/East': 40, 'b/West': 45}),
    exactly=('Spend exactly $60 on this.', [('spend_exactly', 'exactly $60', 60)], {'a/East': 40, 'b/West': 20}),
    target=('We need at least 24 sales in total, as cheaply as possible.', [('target_outcomes', 'at least 24 sales in total', 24)], {'a/East': 40, 'b/West': 10}),
    least=('Reach 10 sales and spend as little as possible.', [('target_outcomes', 'Reach 10 sales', 10), ('least_spend', 'spend as little as possible')], {'a/East': 20}),
    regions=('Book East and West this week.', [('fund_markets', 'Book East and West', 0, ['East', 'West'])], {}),
    region=('Book East this week.', [('fund_markets', 'Book East', 0, ['East'])], {'a/East': 40}),
    beyond=('Spend exactly $900 on this.', [('spend_exactly', 'exactly $900', 900)], {}),
    short=('Spend exactly $95 on this.', [('spend_exactly', 'exactly $95', 95)], {}),
    doubt=('Go as far as is sensible.', 'Go as far as is sensible.', {}),
    unread=('Please use the full budget.', [], {}),
)
CASES.update({k: (COST, 100, dict(East=40, West=45), [('a', 'East', 50, 1), ('b', 'West', 40, 1)], question, []) for k, (question, _, _) in SIZED.items()})


def build():
    """Write the made-up records as the eight tables, the request file and one brief."""
    tables, asked = {t: [] for t in SCHEMA}, []
    for name, (goal, budget, markets, ads, question, _) in CASES.items():
        for m, cap in markets.items():
            tables['case_scopes'].append((f'{name}_{m}', f'case_{name}', 'US', m, 'shoppers', 'web', 'feed', None, None, 'en', None, 1, cap))
        for ad in dict.fromkeys(x[0] for x in ads):
            tables['ads'].append((f'{name}_{ad}', f'camp_{name}', f'Ad {ad} says hello', 'Buy', '', 'campaign', 'Made-up brand'))
        for n, (ad, m, count, bad, *limit) in enumerate(ads):
            d = f'{name}_d{n}'
            tables['delivery_report'].append((d, f'{name}_{m}', '2026-01-01', 1000, 100, None, None, 100, f'{name}_{ad}'))
            tables['outcome_reports'].append((f'{d}_o', d, 'sale', 'outcome', count, '2026-01-10', None, 'sales'))
            tables['secondary_reports'].append((f'{d}_s', d, 'refund_rate', bad, 100, 7, '2026-01-10', None if bad is not None else '2026-03-01'))
            if limit:
                tables['ad_limits'].append((f'{d}_l', f'{name}_{m}', f'{name}_{ad}', limit[0], limit[2] if len(limit) > 2 else None, '2026-01-01', '2026-01-01', limit[1]))
        asked.append(dict(case_id=f'case_{name}', campaign_id=f'camp_{name}', question=question, as_of='2026-02-01', decision_deadline='', budget_usd=budget, objective=goal, success_event='sale',
                          outcome_value_usd='5' if goal == NET else '', incentive_cost_usd='', secondary_metric='refund_rate', secondary_operator='<=', secondary_limit_pct='5'))
    for t, fields in SCHEMA.items():
        db = sqlite3.connect(HOME / f'{t}.sqlite')
        db.execute(f'create table {t} ({fields})')
        db.executemany(f"insert into {t} values ({','.join('?' * len(fields.split(',')))})", tables[t])
        db.commit()
        db.close()
    with (HOME / 'marketing_requests.csv').open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, asked[0])
        w.writeheader()
        w.writerows(asked)
    (HOME / 'campaign_briefs').mkdir()


class Model:
    """Stands in for the model service. It answers by what it is asked, and keeps what it saw."""
    def __init__(self, write=None, fix=None):
        self.write, self.fix, self.seen = write or self.draft, fix, []

    @staticmethod
    def draft(facts):
        booked = ' '.join(f"Fund {x['ad']} in {x['where']} with ${x['usd']:g}." for x in facts['plan'].get('allocations', ()))
        return dict(completed=[], creative=[], proposed=[], rationale=booked or 'Nothing is funded.', sources=[])

    def rules(self, name):
        found = CASES[name][5]
        if isinstance(found, str):
            return dict(rules=[], stop='unsupported', stop_quote=found)
        make = lambda kind, quote, ad, market, nums, text='': rule(kind, quote, [f'{name}_{ad}'] if ad else [], market, nums, text)
        return dict(rules=[make(*x) for x in found], stop='no', stop_quote='')

    def __call__(self, route, data):
        body = json.loads(data)
        system, user = (x['content'] for x in body['messages'])
        user = user if isinstance(user, str) else user[0]['text']
        self.seen.append((system, user))
        if system == gemini_reader.GUIDE:
            case = json.JSONDecoder().raw_decode(user)[0]
            out = self.rules(next(n for n in CASES if CASES[n][4] == case['request'] and any(x['ad'].startswith(n) for x in case['ads'])))
        elif system == allocate.SIZE_GUIDE:
            asked = json.loads(user)['request']
            found = next((x for q, x, _ in SIZED.values() if q == asked), [])
            out = dict(unclear=found if isinstance(found, str) else '', sizes=[] if isinstance(found, str) else [dict(type=k, quote=q, number=(more or [0])[0], markets=more[1] if len(more) > 1 else []) for k, q, *more in found])
        elif system == writer.GATE:
            out = dict(verdicts=[dict(ad=x, evidence='the cup', edit_first='', verdict='meets' if x.endswith('_b') else 'fails') for x in json.loads(user)['judge']])
        elif system.startswith(writer.GUIDE) and 'A draft already exists' in system:
            out = dict(self.fix, changed=['rationale']) if self.fix else dict(changed=[], rationale='', completed=[], creative=[], proposed=[], sources=[])
        elif system.startswith(writer.GUIDE):
            out = self.write(json.JSONDecoder().raw_decode(user)[0]['facts'])
        elif system == review.REVIEW:
            out = dict(problems=[])
        else:
            raise AssertionError(system[:80])
        return 200, json.dumps(dict(model='m', provider='p', usage=dict(prompt_tokens=1, completion_tokens=1, cost=.0001), choices=[dict(message=dict(content=json.dumps(out)), finish_reason='stop')])).encode()


@contextmanager
def replaced(where, name, value):
    keep = getattr(where, name)
    setattr(where, name, value)
    try:
        yield keep
    finally:
        setattr(where, name, keep)


def forbidden(*a, **k):
    raise AssertionError('the other solver was called')


def go(model=None, exact=allocate.Settings(), only=None, effort='low'):
    """The real main.run over the made-up requests."""
    with tempfile.TemporaryDirectory() as d:
        client = models.Client(Path(d) / 'ledger.jsonl', 10, 'test', post=model or Model())
        rows, traces, bad = main.run('marketing_requests', 'gemini', client, only and [f'case_{x}' for x in only], effort, 1, 0, **({'exact': exact} if exact else {}))
    strip = lambda x: x.removeprefix('case_')
    return {strip(r['case_id']): r for r in rows}, {strip(c): t for c, t in traces.items()}, bad


def book(row):
    return {'{}/{}'.format(a['ad_variant_id'].split('_')[-1], a['scope']['scope_id'].split('_')[-1]): a['allocation_usd'] for a in json.loads(row['allocations_json'])}


EXPECTED = dict(crossing={'a/West': 50, 'b/East': 50}, cheaper={'a/East': 40}, flat={'a/East': 80}, level={'a/East': 30, 'b/West': 45}, pending={'b/East': 100}, failing={}, earning={'a/East': 60},
                whole={'b/East': 70}, stock={'a/East': 40, 'b/East': 60}, tied={'b/East': 100}, shown={'b/East': 100}, muddled={}, unclear={}, offers={'a/East': 50, 'b/West': 40})        # 2 and 8 failures of 100 each: 5% together, exactly at the limit
BASE = set(EXPECTED)
EXPECTED.update({k: x for k, (_, _, x) in SIZED.items()})


def test_every_step_from_records_to_rows():
    """Every request through the real pipeline. The plans were worked out by hand. The historical solver is never called."""
    with replaced(main, 'solve', forbidden), replaced(review, 'solve', forbidden):
        rows, traces, bad = go()
    assert not bad and {k: book(x) for k, x in rows.items()} == EXPECTED, {k: book(x) for k, x in rows.items()}
    for name, x in rows.items():
        t = traces[name]
        assert not t['incomplete'] and t['decision']['optimizer'] == 'exact' and t['decision']['authority'] == 'recommendation_only' and t['decision']['final_check'] == 'passed', (name, t['incomplete'])
        assert sum(book(x).values()) + x['unallocated_budget_usd'] == CASES[name][1]
        assert sum(t['decision']['released_cents'].values()) == 100 * sum(book(x).values())
        assert t['written_by'] == 'model' and (x['rationale'].startswith('Fund') or not book(x))
    assert traces['tied']['status'] == 'tied' and any('.tie.' in c for c in traces['tied']['calls'])        # equal plans still trigger the search for a missed condition
    assert traces['muddled']['decision']['status'] == 'unsupported' and 'conflicting ad_cap' in traces['muddled']['stopped_because'][0]
    assert traces['unclear']['decision']['status'] == 'not_planned' and traces['failing']['decision']['status'] == 'no_supported_spend'


def test_the_client_decides_the_size():
    """The competition reader has no type for any of these, so the default size was used without a word."""
    rows, traces, bad = go(only=list(SIZED))
    d = {k: t['decision'] for k, t in traces.items()}
    assert not bad and not any(t['incomplete'] for t in traces.values())
    assert {k for k, x in d.items() if x['status'] == 'size_needs_review'} == {'regions', 'doubt', 'unread'} and (d['beyond']['status'], d['short']['status']) == ('unsupported', 'infeasible')
    assert 'use the full budget' in d['unread']['reason'] and 'West' in d['regions']['reason'] and 'Go as far' in d['doubt']['reason']
    assert rows['exactly']['unallocated_budget_usd'] == 40 and d['exactly']['final_check'] == 'passed'
    model = Model()
    go(model, only=['fill'])
    assert any('"set_by": "the client"' in u for s, u in model.seen if s.startswith(writer.GUIDE))


def test_a_size_that_is_not_in_the_request_is_refused():
    def lie(**change):
        class Wrong(Model):
            def __call__(self, route, data):
                status, body = super().__call__(route, data)
                if json.loads(data)['messages'][0]['content'] != allocate.SIZE_GUIDE:
                    return status, body
                x = json.loads(body)
                sizes = json.loads(x['choices'][0]['message']['content'])
                sizes['sizes'][0].update(change)
                x['choices'][0]['message']['content'] = json.dumps(sizes)
                return status, json.dumps(x).encode()
        return Wrong()
    for change in (dict(number=70), dict(quote='exactly $70'), dict(type='huge'), dict(markets=['North']), dict(quote='')):
        rows, traces, _ = go(lie(**change), only=['exactly'])
        assert book(rows['exactly']) == {} and [x['step'] for x in traces['exactly']['incomplete']] == ['size'], change


def test_words_about_size():
    """The safety net only has to notice. Limits, questions and tests state no size."""
    kinds = lambda s: {k for k, _ in allocate.stated_size(s, {'East', 'West'})}
    for s, kind in (('Fill the remaining capacity.', 'fill_room'), ('Fund both up to their caps.', 'fill_room'), ('Put every dollar to work, spend all of the budget.', 'fill_room'), ('Spend as little as you can.', 'least_spend'),
                    ('The whole $80 has to go out.', 'spend_exactly'), ('Reserve East and West first.', 'fund_markets')):
        assert kind in kinds(s), s
    for s in ('Do not go over the cap.', 'Which ads should get the $80?', 'Should we fund East or West?', 'We want the lowest cost per sale.', 'East has a cap of $40.', 'Fund East.', 'Keep the rate below 5%.'):
        assert not kinds(s), s


def test_the_two_solvers_differ_where_expected():
    """The same requests with the competition solver. It misses the crossing limits, buys volume at a worse cost, and books an indivisible $120 block for the $100 in the budget, and plans 50 sales from a stock of 20.
    Its traces and prompts carry nothing new."""
    old, new = Model(), Model()
    with replaced(allocate, 'plan', forbidden):
        rows, traces, bad = go(old, None)
    assert not bad and {k for k in BASE if book(rows[k]) != EXPECTED[k]} == {'crossing', 'cheaper', 'whole', 'stock'} and book(rows['whole']) == book(rows['stock']) == {'a/East': 100}
    assert book(rows['crossing']) == {'a/East': 50} and book(rows['cheaper']) == {'a/East': 40, 'b/West': 60}
    assert not any('decision' in t for t in traces.values())
    go(new)
    system = lambda m: {s for s, _ in m.seen}
    assert allocate.GUIDE not in ''.join(system(old)) and writer.GUIDE in system(old) and writer.GUIDE + allocate.GUIDE in system(new)
    assert not any('"sizing"' in u for _, u in old.seen) and any('"more_volume"' in u for _, u in new.seen)


def test_trace_explains_size_and_doubt():
    _, traces, _ = go(only=['cheaper', 'flat', 'level', 'pending', 'crossing', 'tied'])
    d = {k: t['decision'] for k, t in traces.items()}
    x = d['cheaper']
    assert x['sizing_policy'] == dict(source='default_policy', applied='max_outcomes', proven=True, basis='a business interpretation, not a consequence of minimizing unit cost')
    assert x['objective']['proven'] and x['objective']['value'] == 200 and x['gap'] == 0 and x['certification']['optimality'] == 'exact_search_bound'
    assert x['smallest_plan_at_this_cost']['spend_cents'] == 1 and x['candidate']['projected_outcomes'] == 20 and x['unallocated_cents'] == 6000
    assert x['more_volume_at_a_higher_cost']['spend_cents'] == 10000 and x['more_volume_at_a_higher_cost']['projected_outcomes'] == 44
    assert d['flat']['candidate']['spend_cents'] == 8000 and d['flat']['more_volume_at_a_higher_cost'] is None and d['level']['released_cents'] == {'level_a/level_East': 3000, 'level_b/level_West': 4500}
    assert d['pending']['blocked'] == [dict(action='pending_a/pending_East', because=[dict(status='unknown', gate='refund_rate', sources=['pending_d0_s'])])] and d['pending']['unresolved_evidence']
    assert {f['id'] for f in d['crossing']['limits'] if f['binding']} >= {'scope:crossing_East', 'scope:crossing_West', 'ad_cap:0'}
    assert d['tied']['another_equal_plan'] == dict(cents={'tied_a/tied_East': 10000}) and d['flat']['another_equal_plan'] == 'none'
    assert json.dumps(go(only=['cheaper'])[1]['cheaper']['decision'], sort_keys=True) == json.dumps(x, sort_keys=True)


def test_unproven_plans_release_nothing():
    """Out of work, the case books nothing, says so and shows the candidate. It never turns to the historical solver."""
    with replaced(main, 'solve', forbidden), replaced(review, 'solve', forbidden):
        rows, traces, bad = go(exact=allocate.Settings(nodes=0), only=['crossing', 'cheaper'], effort='none')
        assert not bad and not any(map(book, rows.values())) and all('could not be proven' in r['rationale'] for r in rows.values())
        assert {t['decision']['status'] for t in traces.values()} == {'feasible_unproven', 'no_solution_found'}
        rows, traces, _ = go(exact=allocate.Settings(sizing='review'), only=['flat', 'crossing'], effort='none')
        assert book(rows['flat']) == {} and traces['flat']['decision']['status'] == 'size_needs_review' and traces['flat']['decision']['largest_plan_at_this_cost']['spend_cents'] == 8000
        assert book(rows['crossing']) == EXPECTED['crossing']           # another goal has no open size
    assert book(go(exact=allocate.Settings(sizing='least_spend'), only=['flat'], effort='none')[0]['flat']) == {'a/East': .01}


def test_failed_verification_blocks_the_case():
    """A solver that disagrees with the verifier books nothing, and the case counts as incomplete, so the run is not published."""
    def wrong(problem, amounts, real=solver.verify):
        out = real(problem, amounts)
        return replace(out, feasible=out.feasible and not amounts)
    with replaced(solver, 'verify', wrong), replaced(main, 'solve', forbidden):
        rows, traces, _ = go(only=['crossing', 'cheaper'], effort='none')
    assert not any(map(book, rows.values()))
    assert all(t['decision']['status'] == 'verification_failed' and [x['step'] for x in t['incomplete']] == ['optimizer'] for t in traces.values())


def test_later_steps_cannot_change_the_money():
    """Whatever composition does to the plan or the row, the last check compares with the verified decision and withholds the money."""
    def in_plan(r, opts, plan, real=dossier.build):
        facts = real(r, opts, plan)
        plan['book'] = {k: v + 1 for k, v in plan['book'].items()}
        return facts

    def in_row(change):
        def row(r, opts, plan, *a, real=output.row):
            out = real(r, opts, plan, *a)
            cells = json.loads(out['allocations_json'])
            return dict(out, **change(cells, out)) if cells else out
        return row
    put = lambda cells: json.dumps(cells)
    changes = [(main.dossier, 'build', in_plan)] + [(main.output, 'row', in_row(f)) for f in (
        lambda c, o: dict(allocations_json=put([dict(c[0], allocation_usd=c[0]['allocation_usd'] - 1), *c[1:]]), unallocated_budget_usd=o['unallocated_budget_usd'] + 1),
        lambda c, o: dict(allocations_json=put(c + c)), lambda c, o: dict(allocations_json=put([dict(c[0], ad_variant_id='crossing_z')])), lambda c, o: dict(allocations_json='[{}]'),
        lambda c, o: dict(unallocated_budget_usd=7), lambda c, o: dict(allocations_json='[]', unallocated_budget_usd=100))]
    for where, name, value in changes:
        with replaced(where, name, value):
            rows, traces, _ = go(only=['crossing'], effort='none')
        assert book(rows['crossing']) == {} and rows['crossing']['unallocated_budget_usd'] == 100
        assert [x['step'] for x in traces['crossing']['incomplete']] == ['final check'] and traces['crossing']['decision']['final_check'] != 'passed', name


def test_final_check_is_a_real_verification():
    """Even a booking that equals the recorded decision must satisfy the limits. This covers a decision that was wrong from the start."""
    r = requests()['case_crossing']
    opts = options(r)
    plan = allocate.plan(r, opts, dict(rules=[dict(type='ad_cap', ad='crossing_a', amount=50, quote='at most $50 in total')], stop=False), {})
    assert allocate.confirm(output.row(r, opts, plan), plan['decision'], 100) == []
    for cents, part in (((('crossing_a/crossing_East', F(6000)),), 'breaks: ad_cap:0, scope:crossing_East'), ((('crossing_a/crossing_East', F(5000)),), 'does not reach the proven objective')):
        forged = allocate.Decision('{}', plan['decision'].problem, cents, plan['decision'].value)
        row = output.row(r, opts, dict(plan, book={('crossing_a', 'crossing_East'): cents[0][1] / 100}))
        assert any(part in x for x in allocate.confirm(row, forged, 100)), part


def test_a_lying_draft_changes_no_money():
    """The text claims another booking. The money cells stay as verified, and the case is not passed on as finished."""
    lie = dict(completed=[], creative=[], proposed=[], rationale='Fund cheaper_b in West with $100.', sources=[])
    rows, traces, _ = go(Model(write=lambda facts: lie, fix=lie), only=['cheaper'])
    assert book(rows['cheaper']) == {'a/East': 40} and traces['cheaper']['decision']['final_check'] == 'passed' and traces['cheaper']['incomplete'][0]['step'] == 'review'


@contextmanager
def shell(*args):
    """main.main() in an empty project folder."""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d) / 'code'
        (root / 'evaluation').mkdir(parents=True)

        def call(*more):
            make = lambda ledger, cap, run, reuse: models.Client(ledger, cap, run, reuse, post=Model())
            with replaced(main, 'ROOT', root), replaced(main, 'Client', make), replaced(sys, 'argv', ['main.py', *more]):
                try:
                    return main.main()
                except SystemExit as e:
                    return f'exit {e.code}'
        yield root, call


def test_the_competition_path_needs_no_optimizer_package():
    code = "import sys; sys.modules['optimizer'] = None; import main; assert 'agent.allocate' not in sys.modules"
    subprocess.run([sys.executable, '-B', '-X', 'utf8', '-c', code], cwd=Path(main.__file__).parent, check=True)


def test_command_line():
    assert "choices=" + repr(allocate.SIZING) in Path(main.__file__).read_text(encoding='utf-8')       # written out there, because main.py does not import them
    with shell() as (root, call):
        for wrong in (['--sizing', 'review'], ['--optimizer', 'exact', '--reader', 'phrases'], ['--optimizer', 'best'], ['--optimizer', 'exact', '--sizing', 'huge']):
            assert call(*wrong) == 'exit 2', wrong
        assert call('--optimizer', 'exact', '--cap', '1') == 0
        info = json.loads((root / 'runs/exact_full/run.json').read_text(encoding='utf-8'))
        assert (info['optimizer'], info['sizing'], info['published'], info['requests']) == ('exact', 'max_outcomes', False, len(CASES))
        assert not (root.parent / 'output.csv').exists() and not list((root / 'evaluation').iterdir())      # it does not replace published files by itself
        kept = json.loads((root / 'runs/exact_full/output.trace.json').read_text(encoding='utf-8'))
        assert kept['case_crossing']['decision']['released_cents'] == {'crossing_a/crossing_West': 5000, 'crossing_b/crossing_East': 5000}
        with replaced(main, 'one', forbidden), replaced(main, 'ROOT', root):        # recovery knows only the historical solver, so it must refuse
            try:
                recover.saved(root / 'runs/exact_full')
                raise AssertionError('recovery accepted a run of the exact optimizer')
            except SystemExit as e:
                assert 'exact optimizer' in str(e)
        target = root.parent / 'mine.csv'
        (root / 'runs/exact_full/run.json').unlink()            # as after a crash: the same settings may still go on
        assert call('--optimizer', 'exact', '--cap', '1', '--output', str(target)) == 0
        with target.open(encoding='utf-8', newline='') as f:
            assert {x['case_id'].removeprefix('case_'): book(x) for x in csv.DictReader(f)} == EXPECTED
        assert call('--optimizer', 'exact', '--sizing', 'review', '--cap', '1') == 'exit 2'         # not into the folder of a run with other settings
        assert call('--run', 'exact_full', '--cap', '1') == 'exit 2'
        assert call('--run', 'old', '--only', 'case_flat', '--cap', '1') == 0 and call('--optimizer', 'exact', '--run', 'old', '--cap', '1') == 'exit 2'
        assert json.loads((root / 'runs/old/run.json').read_text(encoding='utf-8'))['optimizer'] == 'historical'


def test_a_failed_check_is_never_published():
    def row(r, opts, plan, *a, real=output.row):
        out = real(r, opts, plan, *a)
        return dict(out, unallocated_budget_usd=out['unallocated_budget_usd'] + 1) if plan['book'] else out
    with shell() as (root, call), replaced(main.output, 'row', row):
        target = root.parent / 'mine.csv'
        assert call('--optimizer', 'exact', '--cap', '1', '--output', str(target)) == 1 and not target.exists()


build()

if __name__ == '__main__':
    def only_local(event, args):
        if event in ('socket.connect', 'socket.getaddrinfo'):
            raise RuntimeError('a test tried to use the network')
    os.environ['OPENROUTER_API_KEY'] = 'not-a-key'
    sys.addaudithook(only_local)
    for name, f in list(globals().items()):
        if name.startswith('test_') and (len(sys.argv) < 2 or name in sys.argv[1:]):
            f()
            print('pass', name, flush=True)
