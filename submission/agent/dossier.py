"""Everything the writer may say about one request, worked out by code. A claim that is not supported here is not allowed in the answer."""
import re
from fractions import Fraction as F
from functools import lru_cache
from itertools import combinations

from . import media
from .comparisons import completed
from .evidence import DATA, PLACE, mentions, own_records, rows, without_ids
from .output import unit_worth
from .plan import test_costs

# Fields of the fact pack that hold record IDs: one ID, a list of IDs, or a dict keyed by ID.
ID_FIELDS = ('source_id', 'case_id', 'scope_id', 'delivery_id', 'comparison_id', 'ad')
ID_GROUPS = ('ads', 'placements', 'deliveries', 'outcome_reports', 'secondary_reports')


def num(x, places=2):
    if x is None:
        return None
    x = round(float(x), places)
    return int(x) if x == int(x) else x


@lru_cache(None)
def catalog():
    return media.load()


@lru_cache(None)
def ad(ad_id):
    return rows('select * from ads_db.ads where ad_id=?', ad_id)[0]


@lru_cache(None)
def brief(campaign_id):
    for p in sorted((DATA / 'campaign_briefs').glob('*.md')):
        text = p.read_text(encoding='utf-8')
        if f'`{campaign_id}`' in text:
            return text
    return ''


def segments(delivery_id, as_of):
    """Engagement by segment, and the window of the video that this delivery played."""
    found = rows('select * from video_segment_metrics_db.video_segment_metrics where delivery_id=? and reported_on<=? order by segment_start_ms, reported_on', delivery_id, as_of)
    latest = {(x['segment_start_ms'], x['segment_end_ms']): x for x in found}
    out = [dict(source_id=x['segment_report_id'], start_s=x['segment_start_ms'] / 1000, end_s=x['segment_end_ms'] / 1000, playbacks_at_start=x['playbacks_at_start'],
                playbacks_at_end=x['playbacks_at_end'], cta_clicks=x['cta_clicks'],
                clicks_per_100_playbacks=num(F(100 * x['cta_clicks'], x['playbacks_at_start'])) if x['cta_clicks'] is not None and x['playbacks_at_start'] else None)
           for x in latest.values()]
    return out, (out[0]['start_s'], max(x['end_s'] for x in out)) if out else None


def shown(path, window=None, clip=False):
    """What a file shows. For video, scenes outside the window that played are marked, and clip cuts a scene's time to the part viewers saw."""
    x = catalog().get(path)
    if not x:
        return dict(file=path, note='not inspected')
    if 'scenes' not in x:
        return dict(file=path, shows=x['shows'], on_screen_text=x['on_screen_text'])
    scenes = []
    for s in x['scenes']:
        t = dict(time=f"{s['start_s']:g}-{s['end_s']:g} s", shows=s['shows'], on_screen_text=s['on_screen_text'])
        if window:
            if clip and s['start_s'] < window[1] and s['end_s'] > window[0]:
                t['time'] = f"{max(s['start_s'], window[0]):g}-{min(s['end_s'], window[1]):g} s"
            t['played'] = 'no' if s['end_s'] <= window[0] or s['start_s'] >= window[1] else 'yes' if s['start_s'] >= window[0] - .05 and s['end_s'] <= window[1] + .05 else 'partly'
        scenes.append(t)
    return dict(file=path, length_s=x['length_s'], **(dict(window_played_s=list(window)) if window else {}), audio=x['audio'], scenes=scenes)


def settled(delivery_id, as_of, event=None):
    """Outcome reports for one delivery, oldest first. Operational dashboard exports are not settled results."""
    return [x for x in rows("select * from outcome_reports_db.outcome_reports where delivery_id=? and stage='outcome' and reported_on<=? order by reported_on, report_id", delivery_id, as_of)
            if (event is None or x['event'] == event) and not re.search('operational dashboard', x['measurement_definition'] or '', re.I)]


def funnel(delivery_id, as_of, success):
    """Earlier steps, and any unsettled dashboard figure for the final step."""
    out = {}
    for x in rows("select * from outcome_reports_db.outcome_reports where delivery_id=? and reported_on<=? order by reported_on", delivery_id, as_of):
        dash = bool(re.search('operational dashboard', x['measurement_definition'] or '', re.I))
        if x['event'] != success or dash:
            out[x['event'] + (' (operational dashboard, not a settled result)' if dash else '')] = dict(source_id=x['report_id'], count=x['count'], meaning=x['measurement_definition'])
    return out


def result(r, o, worth, extra_metrics=()):
    """Settled numbers for one ad in one market, with the sums clients usually ask for next."""
    y, a = o['outcome'], o['audits'][r['secondary_metric']]
    limit, good = F(r['secondary_limit_pct']), None if y['pending'] else y['count']
    out = dict(spend_usd=num(o['spend']), outcomes=good, outcomes_status='pending, expected ' + str(y['settles']) if y['pending'] else 'settled',
               outcome_reports=y['refs'], secondary_reports=a['refs'], deliveries=[d['delivery_id'] for d in o['deliveries']])
    if good:
        out.update(cost_per_outcome_usd=num(o['spend'] / good), outcomes_per_100_usd=num(100 * good / o['spend']))
        if worth is not None:
            out.update(net_worth_per_outcome_usd=num(worth), net_value_usd=num(good * worth - o['spend']), net_value_per_usd=num((good * worth - o['spend']) / o['spend']), net_value_with_one_fewer_usd=num((good - 1) * worth - o['spend']))
    if a['pending'] or not a['n']:
        out['secondary'] = dict(status='pending, expected ' + str(a['settles']) if a['pending'] else 'no reviewed records', reviewed=a['n'])
    else:
        rate = F(100 * a['bad'], a['n'])
        low = r['secondary_operator'] == '<='
        out['secondary'] = dict(count=a['bad'], reviewed=a['n'], rate_pct=num(rate), other_side_pct=num(100 - rate), meets_limit=bool(rate <= limit if low else rate >= limit),
                                points_from_limit=num(abs(limit - rate)), rate_if_one_more_fails_pct=num(F(100 * (a['bad'] + (1 if low else -1)), a['n'])),
                                **({'most_failures_allowed': int(limit * a['n'] / 100)} if low else {}))
    if extra_metrics:
        extra = []
        for m in extra_metrics:
            ax = o['audits'].get(m)
            if not ax or not ax['refs']:
                continue
            known_ax = not ax['pending'] and ax['n']
            rate_ax = F(100 * ax['bad'], ax['n']) if known_ax else None
            extra.append(dict(
                metric=m,
                secondary_reports=ax['refs'],
                count=None if ax['pending'] else ax['bad'],
                reviewed=ax['n'],
                rate_pct=num(rate_ax) if known_ax else None,
                status='pending, expected ' + str(ax['settles']) if ax['pending'] else 'confirmed' if known_ax else 'no reviewed records',
            ))
        if extra:
            out['additional_secondary_audits'] = extra
    return out


def differences(r, x, y):
    """What really differs between two arms, read from the ads and deliveries rather than from the test's own description."""
    p, q, out, same = ad(x['ads'][0]), ad(y['ads'][0]), [], []
    (dx, dy) = (rows('select d.*, s.* from delivery_report_db.delivery_report d join case_scopes_db.case_scopes s using(scope_id) where delivery_id=?', z['deliveries'][0])[0] for z in (x, y))
    a, b = (p['ad_copy'] or '').strip(), (q['ad_copy'] or '').strip()
    if a == b:
        same.append('copy')
    elif b.endswith(a) or a.endswith(b):
        longer, shorter = (b, a) if len(b) > len(a) else (a, b)
        out.append(dict(element='opening line added' if longer == b else 'opening line removed', text=longer[:len(longer) - len(shorter)].strip(), rest_of_copy='identical'))
    else:
        out.append(dict(element='copy', first_arm=a, second_arm=b))
    for field, name in (('cta', 'CTA button'), ('media_path', 'image or video file')):
        out.append(dict(element=name, first_arm=p[field], second_arm=q[field])) if p[field] != q[field] else same.append(name if p[field] else 'no ' + name)
    wx, wy = (segments(z['deliveries'][0], r['as_of'])[1] for z in (x, y))
    if wx != wy and (wx or wy):
        out.append(dict(element='part of the video that played', first_arm=list(wx or ()), second_arm=list(wy or ())))
    elif wx:
        same.append('part of the video that played')
    for field in PLACE:
        out.append(dict(element=field, first_arm=dx[field], second_arm=dy[field])) if dx[field] != dy[field] else same.append(field)
    for field, name in (('delivery_date', 'delivery date'),):
        out.append(dict(element=name, first_arm=dx[field], second_arm=dy[field])) if dx[field] != dy[field] else same.append(name)
    if x['outside'] or y['outside']:       # a refill from other people changes who the arm reached, so the assigned parts cannot be matched on spend either
        tell = lambda z: '; '.join(f"{num(v['spend_usd'])} USD of delivery went to: {v['audience']}" for v in z['outside']) or 'assigned audience only'
        out.append(dict(element='audience of part of the delivery', first_arm=tell(x), second_arm=tell(y)))
        same = [v for v in same if v != 'audience']
    else:
        out.append(dict(element='arm spend', first_arm=num(x['spend']), second_arm=num(y['spend']))) if x['spend'] != y['spend'] else same.append('arm spend')
    return out, same


def _outside(r, delivery_id):
    """A delivery recorded under an arm that did not go to an eligible placement of this request."""
    d = rows('select d.*, s.* from delivery_report_db.delivery_report d join case_scopes_db.case_scopes s using(scope_id) where delivery_id=?', delivery_id)[0]
    final = settled(delivery_id, r['as_of'], r['success_event'])
    second = rows('select * from secondary_reports_db.secondary_reports where delivery_id=? and metric=? and reported_on<=? order by reported_on, report_id', delivery_id, r['secondary_metric'], r['as_of'])
    return dict(delivery_id=delivery_id, scope_id=d['scope_id'], audience=d['audience'], market=d['region'], spend_usd=num(d['spend_usd']), outcomes=final[-1]['count'] if final else None,
                secondary_count=second[-1]['numerator'] if second else None, secondary_reviewed=second[-1]['denominator'] if second else None)


def excluded_sources(r):
    """The records behind every delivery that was recorded under an arm but left out of its figures."""
    out = []
    for cid, arms in completed(r).items():
        for delivery_id in [d for a in arms.values() for d in a['outside']]:
            x = _outside(r, delivery_id)
            out.append(dict(source_id=delivery_id, detail=f"Left out of {cid}: ${x['spend_usd']} in {x['market']} went to {x['audience'][0].lower() + x['audience'][1:]}"))
            out += [dict(source_id=y['report_id'], detail=f"{y['count']} qualifying outcomes from {delivery_id}, left out of {cid}") for y in settled(delivery_id, r['as_of'], r['success_event'])[-1:]]
            out += [dict(source_id=y['report_id'], detail=f"{r['secondary_metric'].replace('_', ' ')} for {delivery_id}: {y['numerator']} of {y['denominator']}, left out of {cid}")
                    for y in rows('select * from secondary_reports_db.secondary_reports where delivery_id=? and metric=? and reported_on<=? order by reported_on, report_id', delivery_id, r['secondary_metric'], r['as_of'])[-1:]]
    return out


def needed_sources(r, opts, facts):
    """Records an answer rests on that the writer may forget: what part of a video played, and the other results the client asked about."""
    out = []
    for name, x in facts['ads'].items():
        for m in x['placements'].values():
            for part in m.get('by_delivery', [m]):
                for s in part.get('segments', ()):
                    out.append((s['source_id'], f"{name}'s video played {s['start_s']:g} to {s['end_s']:g} s: {s['playbacks_at_start']} playbacks at the start" + (f", {s['cta_clicks']} button clicks" if s['cta_clicks'] is not None else '')))
    words = lambda t: t.replace('_', ' ')
    mine = {x['scope_id'] for x in rows('select scope_id from case_scopes_db.case_scopes where case_id=?', r['case_id'])}
    for d in facts['other_results']:
        if not (d['named_in_request'] or d['scope_id'] in mine and (d['who'] == 'peer' or 'breakdown' in r['question'].lower())):
            continue            # the fact pack also lists a peer's work for other requests, which is context and no evidence for this one
        out.append((d['delivery_id'], f"{d['brand']} {d['ad']} ran in {d['market']} on {d['ran_on']} and spent ${d['spend_usd']}. Not part of the plan"))
        if d['scope_id'] in mine:
            out.append((d['scope_id'], f"Placement of {d['delivery_id']} in {d['market']}. " + ('Differs from the planned one in ' + '; '.join(d['audience_differences']) if d['audience_differences'] else 'Same audience settings as the planned one')))
        if d['who'] == 'peer':
            out.append((d['ad'], f"{d['brand']} ad, copy and media"))
        seen = {**{k: v for k, v in d['funnel'].items() if isinstance(v, dict) and 'source_id' in v}}
        final = d['final_result']
        if isinstance(final, dict):
            seen.setdefault(final['event'], final)
        for event, x in seen.items():
            if x.get('count') is not None:
                out.append((x['source_id'], f"{d['delivery_id']}: {x['count']} {words(event)}. {x.get('meaning') or ''}".strip()))
        out += [(q['source_id'], f"{d['delivery_id']}: {words(q['metric'])} {q['count']} of {q['reviewed']}") for q in d['quality'] if q['count'] is not None]
    return [dict(source_id=i, detail=t) for i, t in dict.fromkeys(out)]


RESULT = re.compile(r'%|\b(per (outcome|dollar)|outcomes?|project\w*|net (value|worth)|spen[dt]\b(?! cap)|achiev\w*|deliver(ed|s)|rate)\b', re.I)


def grounded(sources, facts):
    """The writer's extra sources, without results pinned to a placement or an ad. Those figures come from deliveries and reports, which are always cited already."""
    plain = set(facts['ads']) | {s for x in facts['ads'].values() for s in x['placements']}
    return [x for x in sources if not (x['source_id'] in plain and RESULT.search(without_ids(x['detail'])))]


def tests(r):
    """Completed comparisons, with their true differences beside the design the record claims."""
    out = []
    for cid, arms in completed(r).items():
        names = sorted(arms)
        for a in arms.values():
            a['outside'] = [_outside(r, d) for d in a['outside']]
        t = dict(comparison_id=cid, arms={}, recorded_design=[{k: v for k, v in arms[n]['notes'][0].items()} for n in names])
        for n in names:
            a = arms[n]
            t['arms'][n] = dict(ads=sorted(set(a['ads'])), deliveries=a['deliveries'], spend_usd=num(a['spend']), outcomes=None if 'outcome' in a['pending'] else a['count'],
                                cost_per_outcome_usd=num(a['cost']), secondary_count=None if 'secondary' in a['pending'] else a['bad'], secondary_reviewed=a['n'],
                                secondary_rate_pct=num(a['rate']), meets_limit=a['meets'], unsettled=sorted(set(a['pending'])),
                                **({'figures_cover': 'assigned audience only', 'left_out': a['outside']} if a['outside'] else {}))
            if a['pending']:
                t['arms'][n]['settles_on'] = {k: str(v) for k, v in a['settles'].items()}
            if r['objective'] == 'net_value' and r['outcome_value_usd'] and 'outcome' not in a['pending']:
                t['arms'][n]['net_value_usd'] = num(a['count'] * (F(r['outcome_value_usd']) - F(r['incentive_cost_usd'] or 0)) - a['spend'])
        if len(names) == 2:
            x, y = arms[names[0]], arms[names[1]]
            changed, same = differences(r, x, y)
            t.update(really_changed=changed, really_the_same=same, isolates_one_change=len(changed) == 1)
            if x['cost'] and y['cost']:
                t.update(
                    second_arm_cost_change_pct=num(100 * (y['cost'] / x['cost'] - 1), 1),
                    second_arm_outcome_change_pct=num(100 * (F(y['count'], x['count']) - 1), 1),
                    first_arm_vs_second_cost_change_pct=num(100 * (x['cost'] / y['cost'] - 1), 1),
                    first_arm_vs_second_outcome_change_pct=num(100 * (F(x['count'], y['count']) - 1), 1),
                )
        out.append(t)
    return out


def others(r, opts):
    """Results that cannot be booked or may not be comparable: closed markets, archives and peers the request points to."""
    named = mentions(r['question'])[0]
    mine = {d['delivery_id'] for o in opts for d in o['deliveries']}
    campaign = ad(opts[0]['ad'])['campaign_id'] if opts else None
    found = rows("""select d.*, s.*, a.ad_source, a.brand, a.ad_copy, a.cta, a.media_path from delivery_report_db.delivery_report d
                    join case_scopes_db.case_scopes s using(scope_id) join ads_db.ads a using(ad_id)
                    where d.delivery_date<=? and (s.case_id=? or (a.ad_source='peer' and a.campaign_id=?) or d.delivery_id in (%s)) order by d.delivery_id""" % ','.join('?' * len(named)),
                 r['as_of'], r['case_id'], campaign, *sorted(named))
    out, home = [], rows('select * from case_scopes_db.case_scopes where scope_id=?', opts[0]['scope'])[0] if opts else {}
    for d in found:
        if d['delivery_id'] in mine or (d['ad_source'] == 'peer' and d['delivery_id'] not in named and d['brand'].lower() not in r['question'].lower()):
            continue
        final = settled(d['delivery_id'], r['as_of'])
        second = rows('select * from secondary_reports_db.secondary_reports where delivery_id=? and reported_on<=? order by reported_on', d['delivery_id'], r['as_of'])
        x = dict(delivery_id=d['delivery_id'], scope_id=d['scope_id'], brand=d['brand'], who='peer' if d['ad_source'] == 'peer' else 'client', ad=d['ad_id'], ran_on=d['delivery_date'], market=d['region'],
                 bookable=False, named_in_request=d['delivery_id'] in named, spend_usd=num(d['spend_usd']), impressions=d['impressions'], clicks=d['clicks'],
                 click_rate_pct=num(F(100 * d['clicks'], d['impressions'])) if d['impressions'] else None, interactions=d['interactions'],
                 final_result=dict(source_id=final[-1]['report_id'], event=final[-1]['event'], count=final[-1]['count'], meaning=final[-1]['measurement_definition'],
                                   same_goal_as_client=final[-1]['event'] == r['success_event']) if final else 'none reported by the cutoff',
                 quality=[dict(source_id=s['report_id'], metric=s['metric'], count=s['numerator'], reviewed=s['denominator'], same_metric_as_client=s['metric'] == r['secondary_metric']) for s in second[-2:]],
                 audience_differences=[f"{f}: {d[f]} (client: {home[f]})" for f in PLACE if d[f] != home[f]],
                 funnel=funnel(d['delivery_id'], r['as_of'], r['success_event']))
        if d['ad_source'] == 'peer':
            x.update(copy=d['ad_copy'], cta=d['cta'], media=[shown(p) for p in d['media_path'].split('\n') if p])
        out.append(x)
    return out


def refused_together(r, plan):
    """Quoted offers that fit the money and do not overlap, but fail a rate limit when bought together, with the rate that rules them out."""
    offers, out = {}, {}
    for x in plan['rules']:
        if x['type'] == 'quoted_option':
            offers.setdefault(x['text'], []).append(x)
    if r['secondary_operator'] != '<=' or any(x['type'] == 'one_option' for x in plan['rules']):
        return out
    for names in combinations(offers, 2):
        legs = [x for n in names for x in offers[n]]
        if len({(x['ad'], x['market']) for x in legs}) < len(legs) or sum(F(str(x['amount'])) for x in legs) > F(r['budget_usd']):
            continue
        rate = lambda part: F(100) * sum(F(str(x['bad'])) for x in part) / sum(F(str(x['reviewed'])) for x in part)
        bad = [f"{num(rate(legs))}% overall is over the {num(F(r['secondary_limit_pct']))}% limit"] if rate(legs) > F(r['secondary_limit_pct']) else []
        for y in plan['rules']:
            if y['type'] == 'rate_each_market':
                bad += [f"{num(rate([x for x in legs if x['market'] == m]))}% in {m} is over the {num(F(str(y['percent'])))}% limit for each market" for m in sorted({x['market'] for x in legs}) if rate([x for x in legs if x['market'] == m]) > F(str(y['percent']))]
        if bad:
            out[' and '.join(names)] = dict(outcomes=num(sum(F(str(x['outcomes'])) for x in legs)), refused_because=bad)
    return out


def breakdown(r, opts, plan, other):
    """For a client who asks which breakdown matters: what each ad's results look like pooled over every placement, and whether that would pick another ad."""
    if 'breakdown' not in r['question'].lower() or not plan['book']:
        return None
    pool = {}
    for o in opts:
        if not o['outcome']['pending']:
            x = pool.setdefault(o['ad'], [F(0), 0])
            x[0], x[1] = x[0] + o['spend'], x[1] + o['outcome']['count']
    for d in other:
        if d['who'] == 'client' and isinstance(d['final_result'], dict) and d['final_result']['same_goal_as_client']:
            x = pool.setdefault(d['ad'], [F(0), 0])
            x[0], x[1] = x[0] + F(str(d['spend_usd'])), x[1] + d['final_result']['count']
    worth = {o['ad']: unit_worth(r, o, plan) for o in opts} if r['objective'] == 'net_value' else {}
    rank = lambda p: {a: n * (worth.get(a) or 1) / usd for a, (usd, n) in p.items() if usd and n}
    here = {}                   # the same ranking inside the booked placements only, so that a missed limit is not mistaken for a placement effect
    for o in opts:
        if o['scope'] in {s for _, s in plan['book']} and not o['outcome']['pending']:
            x = here.setdefault(o['ad'], [F(0), 0])
            x[0], x[1] = x[0] + o['spend'], x[1] + o['outcome']['count']
    score, local = rank(pool), rank(here)
    if len(score) < 2 or not local:
        return None
    best, funded = max(score, key=score.get), {a for a, _ in plan['book']}
    return dict(all_placements_pooled={a: dict(spend_usd=num(pool[a][0]), outcomes=pool[a][1], cost_per_outcome_usd=num(pool[a][0] / pool[a][1])) for a in score}, best_if_pooled=best,
                pooling_would_pick_another_ad=best not in funded and best != max(local, key=local.get), note='A pooled total mixes placements that cannot be booked with the one that can. Say whether pooling changes the choice.')


def sources(x, found=None):
    """Every record ID held in an ID field of the fact pack. Text is never searched."""
    found = set() if found is None else found
    if isinstance(x, dict):
        for k, v in x.items():
            if k in ID_FIELDS and isinstance(v, str):
                found.add(v)
            elif k in ID_GROUPS:
                found.update(v)
            sources(v, found)
    elif isinstance(x, (list, tuple)):
        for v in x:
            sources(v, found)
    return found


def citable(r, facts):
    """Records the answer may cite: those the fact pack was built from that also belong to this request and were known at the cutoff."""
    return sources(facts) & own_records(r)


def build(r, opts, plan):
    """The full fact pack."""
    ads, ahead, quoted = {}, plan.get('forecast', {}), any(x['type'] == 'quoted_option' for x in plan['rules'])
    extra_metrics = sorted({m for o_ in opts for m in o_['audits'] if m != r['secondary_metric'] and o_['audits'][m]['refs']}) if any(x['type'] == 'zero_tolerance' for x in plan['rules']) else ()
    for o in opts:
        key, many = (o['ad'], o['scope']), len(o['deliveries']) > 1
        x = ads.setdefault(o['ad'], dict(copy=o['copy'], cta=o['cta'], media=[], placements={}))
        m = dict(where=o['where'], **result(r, o, unit_worth(r, o, plan), extra_metrics=extra_metrics), funded_usd=num(plan['book'].get(key, 0)),
                 not_funded_because=plan['why'].get(key) if not plan['book'].get(key) else None, market_cap_usd=num(o['scope_cap']))
        if key in ahead:
            m['forecast_quoted_by_client' if quoted else 'projected_at_past_rate'] = dict(spend_usd=num(ahead[key]['spend']), outcomes=num(ahead[key]['outcomes'], 1), net_value_usd=num(ahead[key]['net']))
        if o['limit']:
            m.update(ad_cap=dict(source_id=o['limit']['limit_id'], usd=num(o['limit']['max_spend_usd']), note=o['limit']['reason']))
        for d in o['deliveries']:
            seg, window = segments(d['delivery_id'], r['as_of'])
            for p in o['media']:
                view = shown(p, window, clip=True)
                if view not in x['media']:
                    x['media'].append(view)
            part = dict(funnel=funnel(d['delivery_id'], r['as_of'], r['success_event']), **({'window_played_s': list(window), 'segments': seg} if seg else {}))
            if many:        # pooled above, and shown one by one here
                y = settled(d['delivery_id'], r['as_of'], r['success_event'])
                m.setdefault('by_delivery', []).append(dict(delivery_id=d['delivery_id'], spend_usd=num(d['spend_usd']), outcomes=y[-1]['count'] if y else None, **part))
            else:
                m.update(part)
        x['placements'][o['scope']] = m
    left = num(plan['left']) if 'left' in plan else num(F(r['budget_usd']))
    out = dict(case_id=r['case_id'], cutoff=r['as_of'], budget_usd=num(F(r['budget_usd'])), goal=r['objective'], qualifying_event=r['success_event'],
               protected_limit=f"{r['secondary_metric']} {r['secondary_operator']} {num(F(r['secondary_limit_pct']))}%",
               plan=dict(status=plan['status'], stopped_because=plan.get('reasons'), allocations=[dict(ad=a, scope_id=s, where=next(o['where'] for o in opts if o['scope'] == s), usd=num(v)) for (a, s), v in plan['book'].items()],
                         left_usd=left, offers_checked=plan.get('offers'), rules_applied=[{k: num(v) if isinstance(v, (int, float, F)) else v for k, v in x.items()} for x in plan['rules']]),
               ads=ads, completed_tests=tests(r), other_results=others(r, opts), brief=dict(source_id=r['campaign_id'], text=brief(r['campaign_id'])))
    together = refused_together(r, plan)
    if together:
        out['plan']['offers_refused_together'] = together
    split = breakdown(r, opts, plan, out['other_results'])
    if split:
        out['breakdown'] = split
    priced = [dict(per_arm_usd=num(t['per_arm']), setup_usd=num(t['setup']), both_arms_usd=num(t['cost']), left_after_rollout_usd=left, each_arm_could_have_usd=num(max(F(0), t['room'] - t['setup']) / 2),
                   fits_budget=bool(t['fits']), spare_or_short_usd=num(abs(t['room'] - t['cost']))) for t in test_costs(plan)]
    if len(priced) == 1:
        out['plan']['test_price'] = priced[0]
    elif priced:                # which one applies is settled by the test slots
        out['plan']['test_prices'] = priced
    return out
