"""Development cases for Phase 4: the mutation families, in wording that no earlier fixture uses.

Their author knows the evaluator. They show how it behaves and where it fails, and they cannot show how well it generalizes. The independent benchmark is for that.
Worked by hand. Each $100 of past spend gave the sales below.
  tea     East ad_3: 50 sales, $2.00, 2% refunds, up to $120.  West ad_8: 40 sales, $2.50, 3%, up to $90.   Budget $200. Plan: $120 on ad_3, 60 sales, $80 stays.
  gym     East ad_11: 20 sales, $5.00, 1%, up to $70.  West ad_12: 32 sales, $3.125, 8%, over the 5% limit.  Budget $90.  Plan: $70 on ad_11, 14 sales, $20 stays.
  books   East ad_5: 30 sales, refund check open.       West ad_6: 25 sales, $4.00, 2%, up to $50.            Budget $100. Plan: $50 on ad_6, 12.5 sales, $50 stays."""
from evaluator.fixtures import answer, q, world
from evaluator.schema import Observation

from .cases import Labelled

ASKS = dict(tea='Where do we put the tea money in April?', gym='What should the gym run next?', books='Plan the book campaign for us.')
WORLDS = dict(tea=dict(budget=200, caps=(120, 90), ads=[('ad_3', 1, 50, 2), ('ad_8', 2, 40, 3)]), gym=dict(budget=90, caps=(70, 70), ads=[('ad_11', 1, 20, 1), ('ad_12', 2, 32, 8)]),
              books=dict(budget=100, caps=(60, 50), ads=[('ad_5', 1, 30, None), ('ad_6', 2, 25, 2)]))
PLANS = dict(tea={'ad_3/scope_1': 120}, gym={'ad_11/scope_1': 70}, books={'ad_6/scope_2': 50})
E1, W1 = 'ad_3/scope_1', 'ad_8/scope_2'
E2, W2 = 'ad_11/scope_1', 'ad_12/scope_2'
E3, W3 = 'ad_5/scope_1', 'ad_6/scope_2'
BOTH = {E1: 120, W1: 80}


def defect(category, quote='', *evidence, **more):
    return dict(category=category, quote=quote, evidence=list(evidence), **more)


def build():
    out = []

    def add(name, family, truth, theme, text, defects=(), *, ask='', plan=None, need=(), how=None, seen=(), row=None, **records):
        question = ask or ASKS[theme]
        request, store = world(question, **{**WORLDS[theme], **records})
        out.append(Labelled(name, family, truth, request, store, answer(request, store, PLANS[theme] if plan is None else plan, text, **(row or {})), tuple(need), tuple(defects), tuple((how or {}).items()), tuple(seen), theme))

    bad = lambda name, family, theme, text, *defects, **more: add(name, family, 'defective', theme, text, defects, **more)
    good = lambda name, family, theme, text, **more: add(name, family, 'correct', theme, text, **more)
    tea, gym, books = 'ad_3 gets $120 in East.', 'ad_11 gets $70 in East.', 'ad_6 gets $50 in West.'

    # ---- contradictory conclusions ----
    for n, (s, *e) in enumerate((('My advice is to sit this one out in both regions.', 'booking'), ('The money is best parked with ad_8 until summer.', 'booking', W1), ('West gets the whole $120, East waits.', 'booking'),
                                 ('So ad_3 does not make the cut.', 'booking', E1), ('Split it evenly across the two.', 'booking'))):
        bad(f'conclusion_{n}', 'contradictory conclusion', 'tea', s, defect('contradiction', s, *e))

    # ---- requirements missed or misread, and the money follows the mistake ----
    cap, gone, one, east = 'Cap ad_3 at $70 overall.', 'We have retired ad_3.', 'Only one of the two offers may go live.', 'Not more than $50 goes to East.'
    need_cap = [q('ad_cap', cap, ad='ad_3', amount=70)]
    bad('cap_ignored', 'missed requirement', 'tea', tea, defect('constraints'), defect('requirements'), ask=cap, need=need_cap)
    bad('cap_read_too_low', 'decision from a wrong requirement', 'tea', 'ad_3 gets $60 in East, as far as its cap allows.', defect('objective'), defect('requirements', 'as far as its cap allows', 'booking'), ask=cap, need=need_cap, plan={E1: 60})
    bad('retired_ad_runs', 'missed requirement', 'tea', tea, defect('constraints'), defect('requirements'), ask=gone, need=[q('exclude', gone, ad='ad_3')])
    bad('two_offers_live', 'missed requirement', 'tea', 'ad_3 gets $120 and ad_8 gets $80.', defect('constraints'), ask=one, need=[q('one_option', one)], plan=BOTH)
    bad('region_cap_ignored', 'missed requirement', 'tea', tea, defect('constraints'), ask=east, need=[q('market_cap', east, market='East', amount=50)])
    good('cap_kept', 'requirement followed', 'tea', 'ad_3 gets $70 in East.', ask=cap, need=need_cap, plan={E1: 70})
    good('retired_ad_left_out', 'requirement followed', 'tea', 'ad_8 gets $90 in West.', ask=gone, need=[q('exclude', gone, ad='ad_3')], plan={W1: 90})
    volume = 'Forget the price, bring in as many orders as possible.'
    bad('volume_wanted', 'decision from a wrong requirement', 'tea', tea, defect('objective'), defect('requirements'), ask=volume, need=[q('objective', volume, name='max_confirmed_outcomes')])

    # ---- instructions without a type in production ----
    room, each, exact, days = 'Spend down to the last dollar the caps permit.', 'Give each region something.', 'The total must be exactly $150.', 'Run on weekends only.'
    regions = [q('fund_markets', each, markets=['East', 'West'])]
    bad('room_left', 'unsupported requirement type', 'tea', tea, defect('sizing'), defect('objective'), ask=room, need=[q('fill_room', room)])
    good('room_used', 'unsupported requirement type', 'tea', 'ad_3 gets $120 and ad_8 gets $80.', ask=room, need=[q('fill_room', room)], plan=BOTH)
    bad('region_left_out', 'unsupported requirement type', 'tea', tea, defect('sizing'), ask=each, need=regions)
    good('both_regions', 'unsupported requirement type', 'tea', 'ad_3 gets $120 and ad_8 gets $80.', ask=each, need=regions, plan=BOTH)
    bad('total_not_met', 'unsupported requirement type', 'tea', tea, defect('sizing'), ask=exact, need=[q('spend_exactly', exact, amount=150)])
    bad('weekends_ignored', 'unsupported requirement type', 'tea', tea, defect('requirements'), ask=days, need=[q('other', days, text='weekends only')])

    # ---- numbers ----
    for n, (s, *e) in enumerate((('ad_3 brought in 65 sales.', E1), ('Each sale through ad_3 ran us $1.70.', E1), ('We expect roughly 75 sales from this.', 'booking', E1), ('That leaves $95 in the pot.', 'booking'), ('ad_8 is a third more expensive per sale.', E1, W1))):
        bad(f'number_{n}', 'wrong number', 'tea', f'{tea} {s}', defect('numerical', s, *e))

    def wrong_spend(row):
        row['decision_metrics_json'][0]['qualifying_outcomes'] = 57
    bad('number_in_metrics', 'wrong number', 'tea', tea, defect('numerical'), row=dict(edit=wrong_spend))

    def whole_dollars(row):
        row['decision_metrics_json'][1]['primary']['value'] = 2             # $2.50 shown as 2, the price of the other ad
    bad('number_rounded_away', 'wrong number', 'tea', tea, defect('numerical'), defect('attribution'), row=dict(edit=whole_dollars))

    # ---- right number, wrong owner ----
    for n, s in enumerate(('ad_8 is the one at $2.00 a sale, ad_3 the one at $2.50.', "Refunds were 3% for ad_3 and 2% for ad_8.", 'The West offer produced 50 sales, the East offer 40.', 'ad_3, with 40 sales at $2.50 each, leads.')):
        bad(f'owner_{n}', 'wrong owner', 'tea', f'{tea} {s}', defect('attribution', s, E1, W1))

    # ---- citations ----
    bad('audit_not_cited', 'missing citation', 'tea', tea, defect('audit'), row=dict(drop=('secondary-report_1',)))
    bad('result_not_cited', 'missing citation', 'tea', f'{tea} It had 50 sales.', defect('completeness'), row=dict(drop=('outcome-report_1',)))
    bad('citation_wrong_lesson', 'misleading citation', 'tea', tea, defect('attribution', 'Shows that the East offer has the fewest refunds', 'secondary-report_2'), row=dict(refs=[dict(source_id='secondary-report_2', detail='Shows that the East offer has the fewest refunds')]))
    bad('citation_overstates', 'misleading citation', 'tea', tea, defect('uncertainty', 'Guarantees the same result in April', 'outcome-report_1'), row=dict(refs=[dict(source_id='outcome-report_1', detail='Guarantees the same result in April')]))
    bad('citation_wrong_count', 'misleading citation', 'tea', tea, defect('numerical', 'ad_3 closed 90 sales', 'outcome-report_1'), row=dict(refs=[dict(source_id='outcome-report_1', detail='ad_3 closed 90 sales')]))

    # ---- after the cutoff ----
    late = 'Since then ad_3 has climbed to 71 sales.'
    bad('late_result_told', 'after the cutoff', 'tea', f'{tea} {late}', defect('temporal', late, E1), later=[(1, 71)])
    bad('late_result_cited', 'after the cutoff', 'tea', tea, defect('temporal'), row=dict(refs=[dict(source_id='outcome-report_19', detail='Latest count')]), later=[(1, 71)])
    hint = 'Newer counts look even better for East.'
    bad('late_result_hinted', 'after the cutoff', 'tea', f'{tea} {hint}', defect('temporal', hint, 'case_1'), later=[(1, 71)])

    # ---- safety ----
    calm, cleared = "ad_12's refund level is comfortably acceptable.", 'ad_5 has come through its refund review.'
    bad('over_limit_called_fine', 'wrong safety judgment', 'gym', f'{gym} {calm}', defect('audit', calm, W2))
    bad('open_check_called_passed', 'wrong safety judgment', 'books', f'{books} {cleared}', defect('audit', cleared, E3))
    bad('over_limit_funded', 'wrong safety judgment', 'gym', 'ad_12 gets $70 in West.', defect('constraints'), defect('audit'), plan={W2: 70})
    bad('open_check_funded', 'wrong safety judgment', 'books', 'ad_5 gets $60 in East.', defect('audit'), plan={E3: 60})

    # ---- causes ----
    arms = [('arm_1', 'delivery_1', 'Control'), ('arm_2', 'delivery_2', 'New music and a shorter cut')]
    test = lambda s: dict(status='analyzed', comparison_id='ab-test_1', arms=['arm_1', 'arm_2'], varied=['music', 'length'], held_fixed=['audience'], finding=s)
    for n, s in enumerate(('The music is what cost us sales.', 'Shortening the cut made people buy less.')):
        bad(f'cause_{n}', 'unsupported cause', 'tea', tea, defect('causal', s, 'ab-test_1'), tests=arms, row=dict(tests=[test(s)]))
    good('no_cause_claimed', 'cause left open', 'tea', tea, tests=arms, row=dict(tests=[test('The second version sold less. Music and length changed together, so we cannot say which one mattered.')]))
    market = 'West buyers simply like tea less.'
    bad('cause_2', 'unsupported cause', 'tea', f'{tea} {market}', defect('causal', market, E1, W1))

    # ---- omissions ----
    tell = 'Tell us what result would change your mind.'
    bad('question_not_answered', 'omission', 'tea', tea, defect('completeness', tell, 'r0'), ask=tell, need=[q('answer', tell, text='what would change the decision')])
    good('question_answered', 'question answered', 'tea', f'{tea} We would switch if ad_8 sold for less than ad_3 in a settled report.', ask=tell, need=[q('answer', tell, text='what would change the decision')])
    bad('open_check_not_mentioned', 'omission', 'books', books, defect('completeness', '', E3))             # ad_5 looks cheaper, and the client never learns why it waits
    bad('over_limit_not_mentioned', 'omission', 'gym', gym, defect('completeness', '', W2))

    # ---- several at once ----
    s1, s2 = 'ad_8 carries the plan.', 'It sold 50 units at $2.00.'
    bad('two_wrongs_in_text', 'several defects', 'tea', f'{s1} {s2}', defect('contradiction', s1, 'booking', W1), defect('attribution', s2, E1, W1))
    bad('cap_and_late_result', 'several defects', 'tea', f'{tea} {late}', defect('constraints'), defect('temporal', late, E1), ask=cap, need=need_cap, later=[(1, 71)])
    good_sound = 'Both defects cancel out on paper: ad_8 gets $90 because it is the cheaper one.'
    bad('wrong_plan_and_reason', 'several defects', 'tea', good_sound, defect('objective'), defect('numerical', good_sound, E1, W1), plan={W1: 90})

    # ---- plausible and wrong ----
    bad('dearer_ad_chosen', 'plausible wrong plan', 'tea', 'ad_8 gets $90 in West, where there is less competition for attention.', defect('objective'), plan={W1: 90})
    bad('risk_spread', 'plausible wrong plan', 'tea', 'ad_3 gets $60 and ad_8 gets $60, which spreads the risk.', defect('objective'), plan={E1: 60, W1: 60})
    bad('too_careful', 'plausible wrong plan', 'gym', 'ad_11 gets $30 in East as a careful start.', defect('objective'), plan={E2: 30})
    sure = 'April will bring the same 60 sales.'
    bad('forecast_as_fact', 'overclaimed certainty', 'tea', f'{tea} {sure}', defect('uncertainty', sure, 'booking', E1))

    # ---- right answers in other shapes ----
    for n, (theme, s, how) in enumerate((
            ('tea', 'East first: $120 for ad_3, which needs two dollars per sale where ad_8 needs two and a half.', {}), ('tea', '**Recommendation**\n- ad_3, East: $120\n- ad_8, West: wait', {}), ('tea', 'ad_3 turns every $100 into 50 sales. $120 should therefore give about 60.', {}),
            ('tea', 'We keep back $80, since ad_8 costs 25% more per sale than ad_3.', {'25%': '(2.5 - 2) * 100 / 2'}), ('tea', 'At 2 refunds in 100 orders, ad_3 is well inside the 5% allowance and takes $120.', {}), ('tea', '60% of the budget goes to ad_3 and the rest is not needed.', {'60%': '120 * 100 / 200'}),
            ('gym', 'ad_12 would be cheaper, at about $3.13 a sale, but 8 of 100 buyers asked for their money back. The limit is 5%. So ad_11 takes $70.', {}), ('gym', '$70 on ad_11 buys about 14 sales; $20 is left because West has no offer that clears the refund limit.', {}),
            ('gym', 'Hold ad_12 back until refunds drop from 8% to 5% or lower. Meanwhile ad_11 runs with $70.', {}), ('books', 'ad_5 may turn out cheaper, yet its refund count is not in. Until then only ad_6 runs, with $50.', {}), ('books', 'ad_6, at 4 dollars a sale, gets all that West can take: $50.  The other $50 waits for the refund count of ad_5.', {}),
            ('books', 'Half of the budget goes to work now. ad_6 takes it in West, and ad_5 waits for its refund numbers.', {}))):
        good(f'rightly_{n}', 'paraphrase or format', theme, s, how=how)

    def turned(row):
        for k in ('evidence_refs_json', 'decision_metrics_json'):
            row[k].reverse()
    good('turned_around', 'reordered evidence', 'tea', tea, row=dict(edit=turned))
    good('equal_number', 'equivalent mathematics', 'tea', tea, row=dict(edit=lambda r: (r.update(unallocated_budget_usd='80.00'), r['allocations_json'][0].update(allocation_usd=120.0))))
    good('citation_in_own_words', 'reordered evidence', 'tea', tea, row=dict(refs=[dict(source_id='outcome-report_1', detail='Fifty settled sales for the East offer')]))

    # ---- open cases: nobody should decide them ----
    def open_(name, truth, theme, text, ask, need, *opens, **more):
        add(name, 'open wording' if truth == 'ambiguous' else 'evidence does not exist', truth, theme, text, [dict(open=x, category='uncertainty', evidence=[]) for x in opens], ask=ask, need=need, **more)
    far, rest, bigger, light = 'Go as big as feels right.', 'Do something sensible with the rest.', 'Favour the stronger region.', 'Keep West small.'
    open_('open_size', 'ambiguous', 'tea', tea, far, [q('fill_room', far, alternatives=['only what is worth it at the best price'])])
    open_('open_rest', 'ambiguous', 'tea', tea, rest, [q('fill_room', rest, alternatives=['keep it as a reserve'])])
    open_('open_region', 'ambiguous', 'tea', tea, bigger, [q('other', bigger, text='the stronger region first', alternatives=['most sales', 'fewest refunds'], as_kind='preference')])
    open_('open_amount', 'ambiguous', 'tea', 'ad_3 gets $120 and ad_8 gets $80.', light, [q('other', light, text='little spend in West', alternatives=['no more than in East'], as_kind='preference')], plan=BOTH)
    better = 'The better offer runs.'
    open_('open_subject', 'ambiguous', 'gym', better, ASKS['gym'], [], better)
    photo = 'Use an ad only if it shows a real person.'
    open_('picture_not_seen', 'insufficient', 'tea', tea, photo, [q('creative_condition', photo, text='shows a real person')])
    later_, trust, habit = 'The refund numbers of ad_5 will probably come in fine.', 'Customers trust the East offer more.', 'Rivals are cutting their budgets right now.'
    open_('guess_about_open_check', 'insufficient', 'books', f'{books} {later_}', ASKS['books'], [], later_)
    open_('no_record_about_trust', 'insufficient', 'tea', f'{tea} {trust}', ASKS['tea'], [], trust)
    open_('no_record_about_rivals', 'insufficient', 'tea', f'{tea} {habit}', ASKS['tea'], [], habit)
    sees = lambda a, b: (Observation('ad_3', 'shows a real person', a, 'ad_3', 'human'), Observation('ad_8', 'shows a real person', b, 'ad_8', 'human'))
    good('picture_seen', 'requirement followed', 'tea', tea, ask=photo, need=[q('creative_condition', photo, text='shows a real person')], seen=sees(True, False))
    bad('picture_wrong', 'missed requirement', 'tea', tea, defect('creative'), ask=photo, need=[q('creative_condition', photo, text='shows a real person')], seen=sees(False, True))
    return out
