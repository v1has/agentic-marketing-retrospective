"""Collect the records one request may rely on. Nothing dated after the cutoff is returned."""
import csv
import os
import re
import sqlite3
import threading
import unicodedata
from fractions import Fraction as F
from functools import lru_cache
from pathlib import Path

DATA = Path(os.environ.get('AGENT_DATASET') or Path(__file__).resolve().parents[2] / 'dataset')
PLACE = ('country', 'region', 'audience', 'platform', 'channel', 'device', 'os', 'language', 'age_band')
TABLES = 'case_scopes delivery_report outcome_reports secondary_reports ad_limits ads ab_tests video_segment_metrics'.split()
_local = threading.local()


def clean(x):
    """Drop invisible characters (zero-width, direction marks, tags), which can hide text from a person but not from a model."""
    return ''.join(c for c in x if c in '\n\t\r' or unicodedata.category(c) not in ('Cf', 'Cc', 'Co', 'Cn')) if isinstance(x, str) else x


def rows(sql, *args):
    db = getattr(_local, 'db', None)        # one read-only connection per thread
    if db is None:
        db = _local.db = sqlite3.connect(':memory:', uri=True)
        db.row_factory = sqlite3.Row
        for t in TABLES:
            db.execute(f'attach ? as {t}_db', ((DATA / f'{t}.sqlite').as_uri() + '?mode=ro',))
    return [{k: clean(r[k]) for k in r.keys()} for r in db.execute(sql, args)]


def requests(name='marketing_requests'):
    with (DATA / f'{name}.csv').open(encoding='utf-8-sig', newline='') as f:
        return {r['case_id']: {k: clean(v) for k, v in r.items()} for r in csv.DictReader(f)}


def money(x):
    return None if x is None or x == '' else F(str(x))


@lru_cache(None)
def records():
    """Every record ID in the supplied tables with the date it became known, or None for records without a date."""
    out = {}
    for sql in ('select distinct case_id, null from case_scopes_db.case_scopes', 'select scope_id, null from case_scopes_db.case_scopes', 'select ad_id, null from ads_db.ads',
                'select distinct campaign_id, null from ads_db.ads where campaign_id is not null', 'select delivery_id, delivery_date from delivery_report_db.delivery_report',
                'select report_id, reported_on from outcome_reports_db.outcome_reports', 'select report_id, reported_on from secondary_reports_db.secondary_reports',
                'select limit_id, reported_on from ad_limits_db.ad_limits', 'select comparison_id, max(reported_on) from ab_tests_db.ab_tests group by comparison_id',
                'select segment_report_id, reported_on from video_segment_metrics_db.video_segment_metrics'):
        for x in rows(sql):
            key, date = x.values()
            if key:         # peer markets belong to no request
                out[key] = date
    return out


@lru_cache(None)
def _shapes():
    return {re.sub(r'\d+', '0', i) for i in records()}


@lru_cache(None)
def _spoken():
    """IDs as a person writes them in a sentence: the same words and digits with spaces, in any case."""
    return {' '.join(re.findall(r'[^\W_]+', i)).lower(): i for i in records()}


def _written(text):
    """{the words in the text: the record ID they name}"""
    words = {w for x in re.findall(r'[^\s,;()\[\]{}"“”]+', text) for w in (x.strip('.:!?\'’`*'), *re.findall(r'[\w-]+', x))}
    out = {w: w for w in words if w in records()}
    for size in (1, 2, 3):
        for m in re.finditer(rf'(?<![\w-])(?=([^\W_]+(?: [^\W_]+){{{size - 1}}})(?![\w-]))', text):
            if m[1].lower() in _spoken():
                out[m[1]] = _spoken()[m[1].lower()]
    return out, words


def mentions(text):
    """Record IDs named in a text: matches with the supplied tables, and words built like one of those IDs that match no record."""
    found, words = _written(text)
    return set(found.values()), {w for w in words - set(found) if re.search(r'\d', w) and re.search(r'[^\W\d]', w) and re.sub(r'\d+', '0', w) in _shapes()}


def without_ids(text):
    """The text with every record ID taken out, so that digits inside an ID are never taken for a figure."""
    for i in sorted({*_written(text)[0], *mentions(text)[1]}, key=len, reverse=True):
        text = re.sub(rf'(?<![\w-]){re.escape(i)}(?![\w-])', ' ', text)
    return text


def own_records(r):
    """Records that belong to this request and were known at its cutoff, straight from the tables. So do the peer ads filed under its campaign and any delivery the client names."""
    t, known = r['as_of'], records()
    scopes = [x['scope_id'] for x in rows('select scope_id from case_scopes_db.case_scopes where case_id=?', r['case_id'])]
    marks = lambda x: ','.join('?' * len(x))
    named = sorted(mentions(r['question'])[0])
    ran = rows(f'''select delivery_id, ad_id, scope_id from delivery_report_db.delivery_report where (scope_id in ({marks(scopes)}) or delivery_id in ({marks(named)})
                   or ad_id in (select ad_id from ads_db.ads where campaign_id=? and ad_source='peer')) and delivery_date<=?''', *scopes, *named, r['campaign_id'], t)
    ids = [x['delivery_id'] for x in ran]
    out = {r['case_id'], r['campaign_id'], *scopes, *ids, *(x['ad_id'] for x in ran), *(x['ad_id'] for x in rows('select ad_id from ads_db.ads where campaign_id=?', r['campaign_id']))}
    for table, key in (('outcome_reports', 'report_id'), ('secondary_reports', 'report_id'), ('video_segment_metrics', 'segment_report_id'), ('ab_tests', 'comparison_id')):
        out |= {x[key] for x in rows(f'select {key} from {table}_db.{table} where delivery_id in ({marks(ids)}) and reported_on<=?', *ids, t)}
    out |= {x['scope_id'] for x in ran} | {x['limit_id'] for x in rows(f'select limit_id from ad_limits_db.ad_limits where scope_id in ({marks(scopes)}) and reported_on<=?', *scopes, t)}
    return {i for i in out if i in known}


def _name_places(opts):
    """A readable name for each placement. Two placements can share a region, and then whatever tells them apart is added."""
    dims = {o['scope']: rows('select * from case_scopes_db.case_scopes where scope_id=?', o['scope'])[0] for o in opts}
    for o in opts:
        here = dims[o['scope']]
        twins = [d for d in dims.values() if d['region'] == here['region']]
        o['where'] = ', '.join([o['market'], *dict.fromkeys(str(here[f]) for f in PLACE if f != 'region' and len({d[f] for d in twins}) > 1)])


def options(r, by='placement'):
    """One entry per eligible (ad, scope), pooled over its deliveries, with the source IDs behind each number.
    by='delivery' keeps deliveries apart, which completed comparisons need."""
    t, out = r['as_of'], {}
    for d in rows("""select d.*, s.region, s.max_spend_usd scope_cap, a.ad_copy, a.cta, a.media_path from case_scopes_db.case_scopes s
                     join delivery_report_db.delivery_report d using(scope_id) join ads_db.ads a using(ad_id)
                     where s.case_id=? and s.eligible=1 and a.ad_source='campaign' and d.delivery_date<=?
                     order by d.delivery_date, d.delivery_id""", r['case_id'], t):
        o = out.setdefault((d['ad_id'], d['scope_id'], d['delivery_id'] if by == 'delivery' else ''), dict(
            ad=d['ad_id'], scope=d['scope_id'], market=d['region'], copy=d['ad_copy'] or '', cta=d['cta'] or '', media=(d['media_path'] or '').split('\n') if d['media_path'] else [], scope_cap=money(d['scope_cap']),
            spend=F(0), deliveries=[], outcome=dict(count=0, pending=False, settles=None, refs=[]), audits={}))
        o['deliveries'].append(d)
        o['spend'] += money(d['spend_usd'])
        # An operational dashboard export is not a settled result, so it never governs.
        reports = [x for x in rows("""select * from outcome_reports_db.outcome_reports where delivery_id=? and event=? and stage='outcome'
                       and reported_on<=? order by reported_on, report_id""", d['delivery_id'], r['success_event'], t)
                   if not re.search('operational dashboard', x['measurement_definition'] or '', re.I)]
        last = reports[-1] if reports else None
        if last:
            o['outcome']['refs'].append(last['report_id'])
        if last is None or last['count'] is None:
            o['outcome'].update(pending=True, settles=last and last['settles_on'])
        else:
            o['outcome']['count'] += last['count']
        latest = {x['metric']: x for x in rows("""select * from secondary_reports_db.secondary_reports where delivery_id=? and reported_on<=?
                       order by reported_on, report_id""", d['delivery_id'], t)}
        latest.setdefault(r['secondary_metric'], None)
        for metric, x in latest.items():
            a = o['audits'].setdefault(metric, dict(bad=0, n=0, pending=False, settles=None, window=None, refs=[], seen=0))
            a['seen'] += 1
            if x is None:
                a['pending'] = True
                continue
            a['refs'].append(x['report_id'])
            a['n'] += x['denominator'] or 0
            a['window'] = x['window_days']
            if x['numerator'] is None:
                a.update(pending=True, settles=x['settles_on'])
            else:
                a['bad'] += x['numerator']
    for o in out.values():
        limit = rows("""select * from ad_limits_db.ad_limits where scope_id=? and ad_id=? and reported_on<=? and effective_on<=?
                        order by effective_on desc, reported_on desc, limit_id desc""", o['scope'], o['ad'], t, t)
        o['limit'] = limit[0] if limit else None
        for a in o['audits'].values():          # a metric audited on only some deliveries is incomplete
            a['pending'] |= a['seen'] < len(o['deliveries'])
    _name_places(out.values())
    return list(out.values())
