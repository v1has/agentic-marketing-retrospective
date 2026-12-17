"""Raw records, read directly from the tables. This is the evaluator's own account of what was known at the cutoff."""
import re
import sqlite3
from dataclasses import dataclass, field
from fractions import Fraction as F
from pathlib import Path

TABLES = dict(case_scopes='scope_id', delivery_report='delivery_id', outcome_reports='report_id', secondary_reports='report_id', ad_limits='limit_id', ads='ad_id',
              ab_tests='comparison_id', video_segment_metrics='segment_report_id')
DATES = dict(delivery_report='delivery_date', ad_limits='reported_on')


def money(x):
    return None if x in (None, '') else F(str(x))


@dataclass(frozen=True)
class Record:
    id: str
    table: str
    date: str | None
    ad: str | None = None
    scope: str | None = None
    rows: tuple = ()


@dataclass(frozen=True)
class Audit:
    bad: F | None                   # None while any part of the cohort is unreviewed
    n: F | None
    refs: tuple
    settles: str | None = None
    unresolved: F | None = None     # members without a result, when the record says how many

    @property
    def rate(self):
        return None if self.bad is None or not self.n else self.bad / self.n


@dataclass(frozen=True)
class Placement:
    ad: str
    scope: str
    market: str
    cap: F | None
    spend: F
    deliveries: tuple
    outcomes: F | None
    outcome_refs: tuple
    audits: dict
    limit: dict | None
    superseded: dict = field(default_factory=dict)      # report ID -> why it does not govern

    @property
    def name(self):
        return f'{self.ad}/{self.scope}'

    @property
    def unit_cost(self):
        return None if not self.outcomes else self.spend / self.outcomes


def dashboard(row):
    """An operational dashboard export is not a settled result."""
    return 'operational dashboard' in (row.get('measurement_definition') or '').lower()


class Store:
    def __init__(self, tables, briefs=()):
        self.t = {name: [dict(x) for x in tables.get(name, ())] for name in TABLES}
        self.briefs = dict(briefs)
        self.by = {}
        for name, key in TABLES.items():
            for x in self.t[name]:
                self.by.setdefault((name, x[key]), []).append(x)
        self.reports = {}
        for name in ('outcome_reports', 'secondary_reports', 'video_segment_metrics', 'ab_tests'):
            for x in self.t[name]:
                self.reports.setdefault((name, x['delivery_id']), []).append(x)

    @classmethod
    def open(cls, folder):
        folder, tables = Path(folder), {}
        for name in TABLES:
            db = sqlite3.connect((folder / f'{name}.sqlite').resolve().as_uri() + '?mode=ro', uri=True)
            db.row_factory = sqlite3.Row
            try:
                tables[name] = db.execute(f'select * from {name}').fetchall()
            finally:
                db.close()
        briefs = {}
        for p in sorted((folder / 'campaign_briefs').glob('*.md')):
            text = p.read_text(encoding='utf-8')
            briefs.update({c: text for c in re.findall(r'Campaign ID\*\*\s*`([^`]+)`', text)})
        return cls(tables, briefs)

    def one(self, table, key):
        return (self.by.get((table, key)) or [None])[0]

    def find(self, key):
        """Any record with this ID, whatever its date or case. The caller decides whether it may be used."""
        for table in TABLES:
            found = self.by.get((table, key))
            if not found:
                continue
            x = found[0]
            d = x if table == 'delivery_report' else self.one('delivery_report', x['delivery_id']) if 'delivery_id' in x else x
            same = len({y.get('delivery_id') for y in found}) == 1
            dated = None if table in ('ads', 'case_scopes') else max(y[DATES.get(table, 'reported_on')] for y in found)
            return Record(key, table, dated, d.get('ad_id') if d and same else None, d.get('scope_id') if d and same else None, tuple(found))
        return Record(key, 'campaign_briefs', None) if key in self.briefs else None


class Case:
    """Everything the evaluator knows about one request, built before it opens the answer."""
    def __init__(self, request, store):
        self.request, self.store, self.id, self.as_of = dict(request), store, request['case_id'], request['as_of']
        self.budget = money(request['budget_usd'])
        self.limit = money(request['secondary_limit_pct']) / 100
        self.scopes = {x['scope_id']: x for x in store.t['case_scopes'] if x['case_id'] == self.id}
        self.campaign_ads = {x['ad_id'] for x in store.t['ads'] if x['campaign_id'] == request['campaign_id']}
        self.placements = {p.name: p for p in self._placements()}
        self.signed = {p.limit['limit_id']: p.limit['reason'] or '' for p in self.placements.values() if p.limit}

    def _placements(self):
        groups = {}
        for d in self.store.t['delivery_report']:
            scope, ad = self.scopes.get(d['scope_id']), self.store.one('ads', d['ad_id'])
            if scope and scope['eligible'] and ad and ad['ad_source'] == 'campaign' and d['delivery_date'] <= self.as_of:
                groups.setdefault((d['ad_id'], d['scope_id']), []).append(d)
        for (ad, scope), ran in sorted(groups.items()):
            ran.sort(key=lambda d: (d['delivery_date'], d['delivery_id']))
            limits = [x for x in self.store.t['ad_limits'] if (x['ad_id'], x['scope_id']) == (ad, scope) and x['reported_on'] <= self.as_of and x['effective_on'] <= self.as_of]
            row = self.scopes[scope]
            yield self._pool(ran, money(row['max_spend_usd']), row['region'], max(limits, key=lambda x: (x['effective_on'], x['reported_on'], x['limit_id'])) if limits else None)

    def arms(self, comparison):
        """The arms of a recorded test, each pooled over its deliveries, whether or not they can be booked."""
        groups = {}
        for x in self.store.by.get(('ab_tests', comparison), ()):
            groups.setdefault(x['arm_id'], []).append(self.store.one('delivery_report', x['delivery_id']))
        return {arm: self._pool(ran, None, self.store.one('case_scopes', ran[0]['scope_id'])['region'], None) for arm, ran in sorted(groups.items())}

    def _pool(self, ran, cap, market, limit):
        """One ad in one scope over all its deliveries. Any open delivery leaves the total open."""
        count, refs, old = F(0), [], {}
        for d in ran:
            report, others = self.governing(d['delivery_id'])
            old.update(others)
            if report:
                refs.append(report['report_id'])
            count = None if count is None or report is None or report['count'] is None else count + money(report['count'])
        return Placement(ran[0]['ad_id'], ran[0]['scope_id'], market, cap, sum(money(d['spend_usd']) for d in ran), tuple(d['delivery_id'] for d in ran), count, tuple(refs), self._audits(ran, old), limit, old)

    def governing(self, delivery):
        """The settled report for the client's event, and why the others do not govern."""
        rows = [x for x in self.store.reports.get(('outcome_reports', delivery), ()) if x['reported_on'] <= self.as_of]
        out, others = None, {}
        for x in sorted(rows, key=lambda x: (x['reported_on'], x['report_id'])):
            why = 'is an operational dashboard export' if dashboard(x) else f"counts {x['event']}, not {self.request['success_event']}" if x['event'] != self.request['success_event'] else \
                f"reports the {x['stage']} stage" if x['stage'] != 'outcome' else ''
            if why:
                others[x['report_id']] = why
                continue
            if out:
                others[out['report_id']] = f"was replaced by {x['report_id']}"
            out = x
        return out, others

    def _audits(self, ran, old):
        metrics, latest = {self.request['secondary_metric']}, {}
        for d in ran:
            for x in sorted(self.store.reports.get(('secondary_reports', d['delivery_id']), ()), key=lambda x: (x['reported_on'], x['report_id'])):
                if x['reported_on'] <= self.as_of:
                    before = latest.get((x['metric'], d['delivery_id']))
                    if before:
                        old[before['report_id']] = f"was replaced by {x['report_id']}"
                    latest[x['metric'], d['delivery_id']] = x
                    metrics.add(x['metric'])
        out = {}
        for m in sorted(metrics):
            found = [latest[m, d['delivery_id']] for d in ran if (m, d['delivery_id']) in latest]
            open_ = len(found) < len(ran) or any(x['numerator'] is None for x in found)
            n = sum((money(x['denominator']) or F(0) for x in found), F(0)) if found else None
            out[m] = Audit(None if open_ else sum(money(x['numerator']) for x in found), n or None, tuple(x['report_id'] for x in found),
                           next((x['settles_on'] for x in found if x['numerator'] is None), None))
        return out

    def meets(self, rate, limit=None):
        limit = self.limit if limit is None else limit
        return rate <= limit if self.request['secondary_operator'] == '<=' else rate >= limit

    def related(self, record):
        """Does this record belong to the request, its campaign, a peer ad of the campaign or a delivery the client names?"""
        if record.table == 'campaign_briefs':
            return record.id == self.request['campaign_id']
        if record.table == 'ads' and any(d['ad_id'] == record.id and d['scope_id'] in self.scopes and d['delivery_date'] <= self.as_of for d in self.store.t['delivery_report']):
            return True         # another advertiser's ad that ran in our markets. It may be cited to say why it gets nothing.
        ads = {x.get('ad_id') for x in record.rows} | {record.ad}
        scopes = {x.get('scope_id') for x in record.rows} | {record.scope}
        if record.table in ('ab_tests', 'outcome_reports', 'secondary_reports', 'video_segment_metrics'):
            ran = [self.store.one('delivery_report', x['delivery_id']) for x in record.rows]
            ads |= {d['ad_id'] for d in ran if d}
            scopes |= {d['scope_id'] for d in ran if d}
            if any(x['delivery_id'] in self.request['question'] for x in record.rows):
                return True
        return bool(scopes & self.scopes.keys() or (record.table != 'ad_limits' and ads & self.campaign_ads)) or record.id in self.request['question']

    @property
    def audited(self):
        return {m for p in self.placements.values() for m in p.audits}

    @property
    def markets(self):
        return tuple(dict.fromkeys(p.market for p in self.placements.values()))

    @property
    def ads(self):
        return tuple(dict.fromkeys(p.ad for p in self.placements.values()))

    def context(self):
        """Every text a requirement may be quoted from."""
        return {self.id: self.request['question'], **self.signed}
