"""The request reader. Gemini lists the rules stated in the request and the signed notes, and code checks every one."""
import hashlib
import json
import re
from pathlib import Path

from .models import GEMINI

GUIDE = (Path(__file__).with_name('reading_guide.md')).read_text(encoding='utf-8')
# type: (number of ads, needs a market, names of the numbers)
SHAPE = {'one_option': (0, 0, ()), 'one_of': ('2+', 0, ()), 'one_in_market': (0, 1, ()), 'whole_only': (0, 0, ()), 'min_outcomes': (0, 0, ('count',)), 'shared_cap': ('2+', 0, ('amount',)),
         'ad_cap': (1, 0, ('amount',)), 'market_cap': (0, 1, ('amount',)), 'max_rate': (0, 0, ('percent',)), 'min_rate': (0, 0, ('percent',)),
         'rate_each_market': (0, 0, ('percent',)), 'zero_tolerance': (0, 0, ()), 'unit_value': (1, 0, ('amount',)), 'deduct_incentive': (0, 0, ('amount',)),
         'round_down': (0, 0, ()), 'assume_worst': (0, 0, ('count',)), 'reviewed_counts': (0, 0, ('known', 'of')), 'quoted_option': (1, 1, ('amount', 'outcomes', 'bad', 'reviewed')),
         'test_price': (0, 0, ('per_arm', 'setup')), 'creative_condition': ('any', 0, ()), 'exclude': (1, 0, ())}


class Outage(str):
    """Why a step has no usable answer from the model service. An answer that code rejects is a plain string instead."""


ROOM = {'low': 2500, 'medium': 6000, 'high': 12000}        # output tokens, reasoning included
FILLER = set('a an the to of in on for and or with this that its it is are be must should has have needs need use uses using show shows showing shown contain contains creative ad placement requires shipped approval'.split())
STOPS = ['no', 'unsupported', 'contradiction', 'missing_detail']


def case(r, opts):
    """What the reader sees: the request, the standing terms, and each eligible ad with its current signed note."""
    ads, about = [], {}
    for o in opts:
        kind = 'video' if any(m.endswith('.mp4') for m in o['media']) else f"{len(o['media'])} images" if len(o['media']) > 1 else 'image' if o['media'] else 'text only'
        about[o['ad']] = o.get('label') or f"{kind}, {o['copy'][:90]}".replace('\n', ' ')
        x = dict(ad=o['ad'], market=o['market'])
        if o['limit']:
            x.update(cap_usd=o['limit']['max_spend_usd'], note=o['limit']['reason'])
        ads.append(x)
    worth = {k: float(r[f]) for k, f in (('value_per_outcome_usd', 'outcome_value_usd'), ('incentive_usd', 'incentive_cost_usd')) if r.get(f)}
    return dict(cutoff=r['as_of'], budget_usd=float(r['budget_usd']), goal=r['objective'], **worth,
                audit_limit=r.get('audit_limit') or f"{r['secondary_metric']} {r['secondary_operator']} {r['secondary_limit_pct']}%", about=about, ads=ads, request=r['question'])


def schema(opts):
    text = {'type': 'string'}
    rule = dict(type={'type': 'string', 'enum': list(SHAPE)}, ads={'type': 'array', 'items': text}, market=text,
                nums={'type': 'array', 'items': {'type': 'number'}}, text=text, quote=text)
    return {'type': 'object', 'additionalProperties': False, 'required': ['rules', 'stop', 'stop_quote'], 'properties': {
        'rules': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False, 'required': list(rule), 'properties': rule}},
        'stop': {'type': 'string', 'enum': STOPS}, 'stop_quote': text}}


def plain(s):
    return re.sub(r'[^\w$%.]+', ' ', s.lower()).strip(' .')


def decode(answer, opts, source=None):
    """Typed rules, or a list of faults. Nothing incomplete gets through, and every quote must exist in the case."""
    ids, markets, rules, bad = {o['ad'] for o in opts}, {o['market'] for o in opts}, [], []
    for x in answer['rules']:
        n_ads, n_market, names = SHAPE[x['type']]
        ads = list(dict.fromkeys(x['ads']))
        ok = {'any': True, '2+': len(ads) > 1}.get(n_ads, len(ads) == n_ads if n_ads else True)
        if not ok or len(x['nums']) != len(names) or not set(ads) <= ids or (n_market and x['market'] not in markets) \
                or (x['type'] in ('quoted_option', 'creative_condition') and not x['text'].strip()) or any(v < 0 and v != -1 for v in x['nums']):
            bad.append(f"{x['type']} has ads {ads}, market '{x['market']}', nums {x['nums']}")
            continue
        if source is not None and (not plain(x['quote']) or plain(x['quote']) not in source):
            bad.append(f"the quote for {x['type']} is not in the case")
            continue
        rule = dict({'type': x['type']}, **{n: None if v == -1 else v for n, v in zip(names, x['nums'])})
        if x['type'] in ('shared_cap', 'creative_condition', 'one_of'):
            rule['ads'] = ads
        elif n_ads == 1:
            rule['ad'] = ads[0]
        if n_market or (x['type'] == 'exclude' and x['market'] in markets):
            rule['market'] = x['market']
        if x['type'] in ('quoted_option', 'creative_condition'):
            rule['text'] = x['text'].strip()
        if source is not None:
            rule['quote'] = x['quote']
        rules.append(rule)
    if source is not None and answer['stop'] != 'no' and (not plain(answer['stop_quote']) or plain(answer['stop_quote']) not in source):
        bad.append('stop_quote is not in the case')
    return rules, bad


def overreach(rule, r, opts):
    """A signed note speaks for its own ad and market. Found only in a note, a rule against another ad or market does not count."""
    q = plain(rule['quote'])
    if rule['type'] not in ('exclude', 'ad_cap', 'market_cap', 'unit_value') or q in plain(r['question']):
        return False
    return not any(o['limit'] and q in plain(o['limit']['reason']) and (rule.get('ad', o['ad']), rule.get('market', o['market'])) == (o['ad'], o['market']) for o in opts)


def not_exclusivity(rule):
    """A plain question asking which version to fund is not a one_of restriction."""
    if rule['type'] != 'one_of':
        return False
    q = rule.get('quote', '').strip()
    return bool(re.match(r'^(which|what)\b', q, re.I)) and not re.search(
        r'\b(only|single|at most|one of|not both|either|exclusive|cannot run both)\b', q, re.I
    )


def cover(rules, r, opts):
    """A signed note binds every ad that carries it. If the readings tie its creative condition to some of those ads only, the others are added."""
    asked, request = [x for x in rules if x['type'] == 'creative_condition'], plain(r['question'])
    for x in asked:
        q = plain(x['quote'])
        carry = [a for a in dict.fromkeys(o['ad'] for o in opts) if any(o['ad'] == a and o['limit'] and q in plain(o['limit']['reason']) for o in opts)]
        bound = [x for x in asked if plain(x['quote']) == q]
        if q not in request and all(x['ads'] for x in bound):
            x['ads'] = x['ads'] + [a for a in carry if not any(a in y['ads'] for y in bound)]
    return rules


def merge(rules):
    """The core wants the request's own counts beside the records to be treated as failures."""
    counts = [x for x in rules if x['type'] == 'reviewed_counts']
    out = [x for x in rules if x['type'] != 'reviewed_counts']
    if len(counts) == 1:
        out = [dict(x, known=counts[0]['known'], of=counts[0]['of']) if x['type'] == 'assume_worst' else x for x in out]
    return out


REVIEW = '''

A first reader stopped on this case because it thought this passage could not be expressed: "{quote}"
Judge only that passage. Return exactly one of these:
- It sets no condition on today's spending (it asks for a choice, calculation, explanation or test, gives background, reports someone's mistake or opinion, or says to apply the budget, caps or audit limit already in force): no rules, stop "no".
- One or more types in the table express it: those rules only, stop "no".
- It does set a condition on today's spending that no type expresses: no rules, stop "unsupported", with the passage as stop_quote.'''


TIE = '''

Two or more ads tie exactly on results, so something in the request or a note probably decides between them, such as what the creative must show or say. Read the case again in full and list every rule, including any creative_condition.'''


def read_tie(client, tag, r, opts, first):
    """A tie with no creative condition suggests one was missed. Keep the second reading only if it found one and did not stop."""
    second = _read(client, tag + '.tie', r, opts, TIE, 'medium')
    if isinstance(second.get('fault'), Outage):
        return second
    return second if not second['stop'] and any(x['type'] == 'creative_condition' for x in second['rules']) else first


SETTLE = '''

Three readers disagree on this case.
Reader 1: {}
Reader 2: {}
Reader 3: {}
None is more reliable: one may have missed a rule, and another may have seen one that is not stated. Read the request and every note again in full, settle each difference on the words themselves, and return the complete correct answer.'''


def same(a, b, opts):
    """Do two readings lead to the same rules? Quotes may differ. A creative condition must ask for the same things,
    and fixed offers must be bundled the same way, whatever they are called."""
    def key(x, rules):
        words = sorted(set(re.findall(r'\w+', x.get('text', '').lower())) - FILLER) if x['type'] == 'creative_condition' else \
            sorted((y['ad'], y['market']) for y in rules if y['type'] == 'quoted_option' and y['text'] == x['text']) if x['type'] == 'quoted_option' else ''
        x = dict({k: v for k, v in x.items() if k not in ('quote', 'text')}, words=words)
        if 'ads' in x:
            x['ads'] = sorted(x['ads'] or {o['ad'] for o in opts})
        return json.dumps({k: float(v) if isinstance(v, (int, float)) else v for k, v in x.items()}, sort_keys=True)
    return a['stop'] == b['stop'] and (a['stop'] or sorted({key(x, a['rules']) for x in a['rules']}) == sorted({key(x, b['rules']) for x in b['rules']}))


def read(client, tag, r, opts):
    """Two quick readings that see the case in a different order. If they differ, a careful third one votes, and only a three-way split is settled by a fourth."""
    down = lambda *reads: next((x for x in reads if isinstance(x.get('fault'), Outage)), None)      # an outage is never a vote
    a, b = read_once(client, tag, r, opts, 'low'), read_once(client, tag + '.second', r, opts, 'low', True)
    if down(a, b):
        return down(a, b)
    if same(a, b, opts) and not (a.get('fault') and b.get('fault')):
        return a if not a.get('fault') else b
    c = read_once(client, tag + '.third', r, opts, 'medium')
    if down(c):
        return c
    for x in (a, b):
        if same(x, c, opts) and not (x.get('fault') or c.get('fault')):
            return dict(x, readers_disagreed=[a, b, c])
    brief = lambda x: json.dumps({k: x[k] for k in ('rules', 'stop', 'reasons')}, ensure_ascii=False)
    return dict(_read(client, tag + '.settle', r, opts, SETTLE.format(brief(a), brief(b), brief(c)), 'medium'), readers_disagreed=[a, b, c])


def read_once(client, tag, r, opts, effort, flip=False):
    """One reading. Only an "unsupported" stop gets a second, focused look at the passage it quotes."""
    first = _read(client, tag, r, opts, '', effort, flip)
    if not first['reasons'] or not first['reasons'][0].startswith('unsupported: '):
        return first
    second = _read(client, tag + '.review', r, opts, REVIEW.format(quote=first['reasons'][0][13:]), effort, flip)
    if isinstance(second.get('fault'), Outage):
        return second
    if second['stop']:
        return dict(first, review=second['reasons'])
    new = [x for x in second['rules'] if all({**x, 'quote': 0} != {**y, 'quote': 0} for y in first['rules'])]
    return dict(rules=merge(first['rules'] + new), stop=False, reasons=[], review=['stop withdrawn: ' + first['reasons'][0][13:]])


def _read(client, tag, r, opts, extra='', effort='low', flip=False):
    """Return {'rules', 'stop', 'reasons'}. A malformed answer gets one corrected attempt.
    One cut off by the length limit gets twice the room, and after that less thinking."""
    view = case(r, opts)
    if flip:        # the request first and the ads in reverse
        view = dict(request=view['request'], ads=view['ads'][::-1], **{k: v for k, v in view.items() if k not in ('request', 'ads')})
    facts, fault, room, cut = json.dumps(view, ensure_ascii=False) + extra, '', ROOM[effort], False
    source = plain(' '.join([r['question'], *{o['limit']['reason'] for o in opts if o['limit']}]))
    for attempt in ('', '.fix', '.last'):
        if attempt == '.last' and not cut:
            break
        body = dict(
            messages=[{'role': 'system', 'content': GUIDE}, {'role': 'user', 'content': facts + fault}], temperature=0, max_tokens=room, reasoning={'effort': effort},
            response_format={'type': 'json_schema', 'json_schema': {'name': 'rules', 'strict': True, 'schema': schema(opts)}})
        # The tag names the exact prompt, so a changed prompt never reuses an old answer.
        row = client.call(f"{tag}.{hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:8]}{attempt}", GEMINI, body, max_out=room)
        if row['status'] != 200:
            return dict(rules=[], stop=True, reasons=[f"reader unavailable ({row['status']})"], fault=Outage(f"no answer ({row['status']})"))
        try:
            answer = json.loads(row['answer'])
            rules, bad = decode(answer, opts, source)
        except (ValueError, KeyError, TypeError) as e:
            answer, rules, bad = {'stop': 'no', 'stop_quote': ''}, [], [f'unreadable answer: {type(e).__name__}']
        if not bad:
            gaps = [f"missing detail: {f} in: {x['quote']}" for x in rules if x['type'] != 'test_price' for f, v in x.items() if v is None]
            drop = lambda x: overreach(x, r, opts) or not_exclusivity(x)
            rules, ignored = [x for x in rules if not drop(x)], [x for x in rules if drop(x)]
            return dict(rules=merge(cover(rules, r, opts)), ignored=ignored, stop=answer['stop'] != 'no' or bool(gaps), reasons=gaps if answer['stop'] == 'no' else [f"{answer['stop'].replace('_', ' ')}: {answer['stop_quote']}"])
        cut = row.get('finish') == 'length'
        if cut:         # nothing was wrong with the rules, so nothing is said about them
            room, effort = 12000, effort if attempt == '' else 'low'
            continue
        fault = '\n\nYour previous answer had rules that do not fit the table: ' + '; '.join(bad) + '. Answer again in full.'
    return dict(rules=rules, stop=True, reasons=bad, fault='; '.join(bad))
