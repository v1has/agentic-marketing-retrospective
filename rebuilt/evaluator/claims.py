"""What can be decided about free text without judging its meaning.

A sentence fails here only if it ties one value or one action to one named ad and the records show something else. Every other sentence is left to the semantic layer."""
import re
from collections import namedtuple
from fractions import Fraction as F

from .records import money

Fact = namedtuple('Fact', 'ad market unit value what source')
Figure = namedtuple('Figure', 'text unit value places start end')
# A sentence with one of these may describe something other than the booking, so code leaves it alone.
CONDITIONAL = re.compile(r"\b(if|would|could|should|unless|until|once|when|instead|had|were|might|may|can|cannot|can't|not|no|never|without|rather|increase[ds]?|raise[ds]?|release[ds]?|after|before|test|arm|versus)\b", re.I)
FUND = re.compile(r'(?:^|[.;:,]\s+|\band\s+|\bthen\s+|\bplus\s+)(?:fund|allocate|book|reserve|put|place|assign|spend)\b', re.I)
HELD = re.compile(r"^\s*(?:,?\s*in [\w .–'-]+?\s*)?(?:is|was|gets?|receives?|remains?|stays?)\s+(?:held back|unfunded|not funded|withheld|excluded|no (?:money|budget|funding))", re.I)
EVERY = re.compile(r'(?:^|[.;]\s+)(?:fund|allocate to|book|reserve)\s+(?:every|all)(?:\s+(?:of the|eligible|approved))?\s+(?:placements?|ads?|variants?|markets?)\b', re.I)
NOTHING = re.compile(r'(?:^|[.;]\s+)(?:nothing is (?:funded|booked|allocated)|no (?:ad|placement|budget|spend) is (?:funded|booked|allocated)|fund nothing)\b(?!\s+(?:in|for|to|on|by|beyond|until|else|more|yet|from))', re.I)
NUMBER = re.compile(r'(?<![\w.])(?<!\d-)(?P<usd>-?\$-?|-\$)?(?P<n>\d[\d,]*(?:\.\d+)?)(?P<pct>\s?%|\s+percent\b)?(?![\w]|,\d|\.\d|-\d\d)')


def sentences(text):
    return [s.strip() for s in re.split(r'(?<=[.!?])\s+(?=[\w‘“"\'$(])', text) if s.strip()]


def names(ads, text):
    """Every mention of an ad, as (position, end, ID). `Ad 107` and `ad_107` are the same. A mapping adds other names, such as the arms of a test."""
    out = []
    for alias, ad in (ads if isinstance(ads, dict) else {a: a for a in ads}).items():
        stem = re.sub(r'_0*(?=\d)', '[_ ]0*', re.escape(alias))
        out += [(m.start(), m.end(), ad) for m in re.finditer(rf'(?<![\w-]){stem}(?![\w])', text, re.I)]
    return sorted(out)


def figures(text):
    for m in NUMBER.finditer(text):
        digits = m['n'].replace(',', '')
        value = F(digits) * (-1 if '-' in (m['usd'] or '') else 1)
        yield Figure(m[0], 'usd' if m['usd'] else 'pct' if m['pct'] else 'count', value, len(digits.partition('.')[2]), m.start(), m.end())


UNITS = {w: n for n, w in enumerate('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split())}
TENS = {w: 10 * n for n, w in enumerate('twenty thirty forty fifty sixty seventy eighty ninety'.split(), 2)}


def worded(text):
    """Whole numbers written in words, such as `sixty-five` or `one hundred and twenty`."""
    out, total, part = set(), 0, None
    for w in [*re.findall(r"[a-z]+|[^a-z\s-]", text.lower()), '.']:
        if w in UNITS or w in TENS:
            n = UNITS.get(w, TENS.get(w))
            if part is not None and not (part % 100 == 0 or (part % 10 == 0 and part % 100 >= 20 and 0 < n < 10)):
                out.add(F(total + part))            # `five ten` is two numbers
                total, part = 0, None
            part = (part or 0) + n
        elif w == 'hundred' and (part is None or part < 100):
            part = 100 * (1 if part is None else part)
        elif w == 'thousand' and not total:
            total, part = 1000 * (1 if part is None else part), 0
        elif w != 'and' or part is None:
            if part is not None:
                out.add(F(total + part))
            total, part = 0, None
    return out


def says(figure, value):
    """Does the text give this value at the precision it uses?"""
    return abs(value - figure.value) <= F(1, 2 * 10 ** figure.places)


def given(figure, common):
    return any(unit == figure.unit and says(figure, v) for unit, v in common)


def facts(case, booking, placements=None, values=None):
    """Every figure the records support for one ad in one market, with its source. `placements` can name others, such as the arms of a test."""
    out, r = [], case.request
    for p in case.placements.values() if placements is None else placements:
        worth = (values or {}).get(p.ad, money(r['outcome_value_usd']))
        add = lambda unit, value, what, source: value is not None and out.append(Fact(p.ad, p.market, unit, F(value), what, source))
        refs = p.outcome_refs[0] if p.outcome_refs else p.name
        add('usd', p.spend, 'delivered spend', p.deliveries[0])
        add('count', p.outcomes, 'qualifying outcomes', refs)
        add('usd', p.unit_cost, 'cost per outcome', refs)
        add('usd', p.cap, 'market cap', p.scope)
        if p.outcomes:
            add('count', 100 * p.outcomes / p.spend if p.spend else None, 'outcomes per $100', refs)
        if p.limit:
            add('usd', money(p.limit['max_spend_usd']), 'signed limit', p.limit['limit_id'])
            add('count', money(p.limit['remaining_capacity']), 'remaining capacity', p.limit['limit_id'])
        spent = booking.get(p.name)
        if spent:
            add('usd', spent, 'booked amount', 'allocations')
            if p.outcomes and p.spend:
                add('count', spent * p.outcomes / p.spend, 'projected outcomes', refs)
        if worth and p.outcomes is not None:
            for gain in {worth, worth - (money(r['incentive_cost_usd']) or 0)}:
                net = gain * p.outcomes - p.spend
                add('usd', net, 'net value', refs)
                add('usd', net / p.spend if p.spend else None, 'net value per dollar', refs)
                add('usd', net * spent / p.spend if spent and p.spend else None, 'projected net value', refs)
        for metric, a in p.audits.items():
            source = a.refs[0] if a.refs else p.name
            add('count', a.bad, metric, source)
            add('count', a.n, metric, source)
            if a.rate is not None:
                rate = 100 * a.rate
                for value in (rate, 100 - rate, abs(rate - 100 * case.limit)):
                    add('pct', value, metric, source)
                add('count', a.n - a.bad, metric, source)
        for d in p.deliveries:
            x = case.store.one('delivery_report', d)
            for f in ('impressions', 'clicks', 'interactions', 'video_starts'):
                add('count', x[f], f, d)
            if x['clicks']:
                add('pct', 100 * F(x['clicks']) / x['impressions'] if x['impressions'] else None, 'click rate', d)
            for y in case.store.reports.get(('outcome_reports', d), ()):
                if y['reported_on'] <= case.as_of and y['count'] is not None:
                    n = money(y['count'])
                    add('count', n, y['event'], y['report_id'])
                    if n:
                        add('usd', p.spend / n, f"cost per {y['event']}", y['report_id'])
                        add('pct', 100 * p.outcomes / n if p.outcomes is not None else None, f"share of {y['event']}", y['report_id'])
                    if x['clicks']:
                        add('pct', 100 * n / F(x['clicks']), f"{y['event']} per click", y['report_id'])
            for y in case.store.reports.get(('video_segment_metrics', d), ()):
                if y['reported_on'] <= case.as_of:
                    for f in ('playbacks_at_start', 'playbacks_at_end', 'cta_clicks'):
                        add('count', y[f], f, y['segment_report_id'])
    return out


def shared(case, booking, left):
    """Figures that belong to the request and to no single ad."""
    values = [('usd', v) for v in (case.budget, left, sum(booking.values(), F(0)), money(case.request['outcome_value_usd']), money(case.request['incentive_cost_usd']))] + [('pct', case.limit * 100), ('pct', 100 - case.limit * 100)]
    text = ' '.join([case.request['question'], *case.signed.values(), case.store.briefs.get(case.request['campaign_id'], '')])
    return [x for x in values if x[1] is not None] + [(f.unit, f.value) for f in figures(text)]


STRONG = ('booked amount', 'projected outcomes', 'qualifying outcomes', 'cost per outcome', 'delivered spend', 'net value')
# Words that can tie a figure to something other than the nearest ad. A sentence with one of them is never failed for attribution by code.
LOOSE = re.compile(r"\b(it|its|they|their|respectively|versus|vs|than|compared|against|from|if|once|until|above|would|could|unless|beats?|newer|older|other|former|latter|same|combined|total|together)\b", re.I)


CLAUSE = re.compile(r';|,?\s+(?:while|whereas|but)\b')


def misplaced(case, text, known, common, ads=None):
    """Sentences that give one ad the results of another: (sentence number, sentence, [(figure, ads it is tied to, matching facts)]).

    One odd figure is not enough, because grammar can tie it to an ad that is not next to it. Code fails a sentence only in two shapes:
    two ads that each carry the other's figure, or a single ad with two or more figures that all belong to one other ad and none of its own."""
    for n, s in enumerate(sentences(text)):
        seen = names(ads or case.ads, s)
        here = {ad for _, _, ad in seen}
        if not here or LOOSE.search(re.sub(r'at or (?:above|below)', '', s)):
            continue
        odd, right = [], 0
        for f in figures(s):
            if any(a <= f.start < b for a, b, _ in seen) or given(f, common) or f.value == 0:
                continue
            left, right_ = max((m.end() for m in CLAUSE.finditer(s) if m.end() <= f.start), default=0), min((m.start() for m in CLAUSE.finditer(s) if m.start() >= f.end), default=len(s))
            own = [x for x in seen if left <= x[0] and x[1] <= right_] or seen         # a figure belongs to its own clause first
            near = {ad for _, _, ad in [x for x in own if x[1] <= f.start][-1:] + [x for x in own if x[0] >= f.end][:1]}
            match = [x for x in known if x.unit == f.unit and says(f, x.value)]
            owners = {x.ad for x in match if x.what in STRONG or x.what in case.audited}
            if {x.ad for x in match} & near:
                right += 1
            elif owners:
                odd.append((f, sorted(near), [x for x in match if x.ad in owners]))
        pairs = {(tied[0], x.ad) for _, tied, match in odd if len(tied) == 1 for x in match}
        if (len(here) > 1 and any((b, a) in pairs for a, b in pairs)) or (len(here) == 1 and len(odd) > 1 and not right and set.intersection(*({x.ad for x in match} for _, _, match in odd))):
            yield n, s, odd


def joined(text):
    """Words that contain a number and a separator, such as `24-can`, `50/50` or `randomized_50_50`, in one spelling."""
    return re.sub(r'(?<=\w)[-/_](?=\w)', '_', text.lower())


def unmatched(case, text, known, common, records=''):
    """Figures that no record we know of explains. They may be derived, so this is a question and not a defect.
    A number inside a compound that the records contain as a whole, such as the `24-can` of an ad, is a name and no figure."""
    records = joined(records)
    for s in sentences(text):
        named = names(case.ads, s)
        parts = [(m.start(), m.end()) for m in re.finditer(r'\w+(?:[-/]\w+)+', s) if re.search(rf'(?<![a-z0-9]){re.escape(joined(m[0]))}(?![a-z0-9])', records)]
        for f in figures(s):
            if any(a <= f.start < b for a, b in parts):
                continue
            if not any(a <= f.start < b for a, b, _ in named) and not given(f, common) and not any(x.unit == f.unit and says(f, x.value) for x in known) and not re.fullmatch(r'\d{4}|\d', f.text):
                yield f.text, s


def actions(case, text, booking):
    """Statements about what is funded that name their subject and contradict the booking: (sentence number, sentence, what is wrong)."""
    markets = sorted(case.markets, key=len, reverse=True)
    for n, s in enumerate(sentences(text)):
        if EVERY.search(s):
            idle = [p for p in case.placements if p not in booking]
            if idle:
                yield n, s, f"it funds everything, but the booking leaves out {', '.join(idle)}", idle
            continue
        if NOTHING.search(s) and booking:
            yield n, s, f"it funds nothing, but the booking has {', '.join(sorted(booking))}", sorted(booking)
            continue
        seen = names(case.ads, s)
        for i, (a, b, ad) in enumerate(seen):
            tail = s[b:seen[i + 1][0] if i + 1 < len(seen) else len(s)]
            here = [m for m in markets if m in tail]
            places = {k: p for k, p in case.placements.items() if p.ad == ad and (not here or p.market in here)}
            funded = {k: booking[k] for k in places if k in booking}
            if HELD.match(tail) and not s[:a].strip(' ,;:') and not CONDITIONAL.search(tail[:HELD.match(tail).end()].replace('not funded', '')) and places and len(funded) == len(places):
                yield n, s, f"it holds {ad} back, but the booking funds it", sorted(funded)
            head = s[:a]
            start = [m for m in FUND.finditer(head)]
            # `Fund ad_1` or `Fund ad_1 in East with $50 and ad_2 in West with $30`: the verb governs the list that follows it.
            if not start or CONDITIONAL.search(s[start[-1].start():b]) or CONDITIONAL.search(tail.split(';')[0].split('(')[0]):
                continue
            between = s[start[-1].end():a]
            if i and (re.search(r'\b(while|but|over|than|because|since|as|despite|although)\b', between) or ';' in between):
                continue
            if places and not funded and len(here) < 2:
                yield n, s, f"it funds {ad}{' in ' + here[0] if here else ''}, but the booking does not", sorted(places)
            # `$50 for ad_1` binds first. `ad_1 in East with $50` binds only if that amount does not go on to another ad.
            before = re.search(r'\$(\d[\d,]*(?:\.\d+)?)\s+(?:to|for|on|into|in|behind)\s+$', head)
            after = re.match(r'[^$;()]{0,60}?\$(\d[\d,]*(?:\.\d+)?)(?!\s*(?:(?:to|for|on|into|in|behind)\s+ad[_ ]|per\b|each\b))', tail)
            if after and re.search(r'\b(cost|cap|limit|budget|spend|spent|per|value|from|leaving|leaves|remaining|left|balance|holding|because|total|using|up to|room)\b', tail[:after.start(1)], re.I):
                after = None
            said = before or after
            if funded and said and len(here) < 2:
                value, right = F(said[1].replace(',', '')), {*funded.values(), sum(funded.values())}
                if value not in right | {case.budget, sum(booking.values())}:
                    yield n, s, f"it books ${said[1]} on {ad}, but the booking has ${' and $'.join(f'{float(v):g}' for v in funded.values())}", sorted(funded)
