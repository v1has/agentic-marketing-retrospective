"""The second interpretation of the request. It is made and checked before the agent's answer or rules are opened."""
from fractions import Fraction as F

from .claims import figures, sentences, worded
from .judge import Packet, plain
from .schema import TYPES, Invalid, Quote, Reading, Requirement

GUIDE = """Read one client request and list what it asks for. You see the request, the signed notes and the eligible placements. Nobody else's interpretation is shown.
- Use the types in `types`. If the client asks for something no type expresses, use `other`, quote it and name its kind. Never squeeze it into a type that means something else and never leave it out.
- Kinds: hard_constraint, preference, objective, sizing (how much to buy or which places to fill), evidence (a check that must be done), question (something to be answered).
- If the words allow more than one reading, list the other readings in `alternatives`.
- Copy each quote exactly from its source.
- Every numbered sentence must lead to a requirement or be marked as context."""
PRODUCTION = {k.production: name for name, k in TYPES.items() if k.production} | {'min_rate': 'protected_rate'}


def packet(case):
    r = case.request
    return Packet('read_requirements', GUIDE, claims=tuple((f's{n}', s) for n, s in enumerate(sentences(r['question']))),
                  evidence=tuple([('request', {k: r[k] for k in ('objective', 'success_event', 'budget_usd', 'as_of', 'decision_deadline', 'secondary_metric', 'secondary_operator', 'secondary_limit_pct')})]
                                 + [(k, v) for k, v in sorted(case.signed.items())]
                                 + [(p.name, dict(ad=p.ad, market=p.market, market_cap_usd=p.cap, signed_limit_usd=(p.limit or {}).get('max_spend_usd'), audited=sorted(p.audits))) for p in case.placements.values()]),
                  allowed=tuple(sorted(TYPES)))


def parse(case, body, reader, provenance):
    """Turn a reply into a reading. Anything that cannot be checked is a fault, and a reading with faults settles nothing."""
    faults, found, known = [], [], set()
    own = {f's{n}': s for n, s in enumerate(sentences(case.request['question']))}
    if not isinstance(body, dict) or not isinstance(body.get('requirements'), list) or not isinstance(body.get('sentences'), dict):
        return Reading(reader, provenance, faults=('the reply has no requirements or no account of the sentences',))
    for n, x in enumerate(body['requirements']):
        try:
            q = Requirement(str(x.get('id') or f'q{n}'), x['type'], {k: tuple(v) if isinstance(v, list) else v for k, v in (x.get('fields') or {}).items()},
                            tuple(Quote(y['source'], y['text']) for y in x.get('quotes') or ()), x.get('kind') or '', tuple(x.get('alternatives') or ()))
        except (Invalid, KeyError, TypeError, AttributeError) as e:
            faults.append(f'requirement {n} is malformed: {e}')
            continue
        if q.id in known:
            faults.append(f'requirement ID {q.id} is used twice')
        known.add(q.id)
        faults += anchored(case, q)
        found.append(q)
    accounted = {k: tuple(v) if isinstance(v, (list, tuple)) else (v,) for k, v in body['sentences'].items()}
    for key, text in own.items():
        if not accounted.get(key):
            faults.append(f'a sentence is not accounted for: "{text}"')
    for key, uses in accounted.items():
        if key not in own or any(u != 'context' and u not in known for u in uses):
            faults.append(f'the account of {key} names something unknown')
    return Reading(reader, provenance, () if faults else tuple(found), accounted, tuple(faults))


def anchored(case, q):
    """The quote must exist, and what the requirement names must belong to the request. Neither shows that the meaning is right."""
    sources = case.context()
    if not q.quotes:
        yield f'{q.id} has no quotation'
    for x in q.quotes:
        if x.source not in sources or not plain(x.text) or plain(x.text) not in plain(sources[x.source]):
            yield f'{q.id} quotes text that is not in {x.source}'
    for ad in [q.fields[k] for k in ('ad',) if k in q.fields] + list(q.fields.get('ads') or ()):
        if ad not in case.campaign_ads:
            yield f'{q.id} names {ad}, which is not an ad of this campaign'
    for m in [q.fields[k] for k in ('market',) if k in q.fields] + list(q.fields.get('markets') or ()):
        if m not in {s['region'] for s in case.scopes.values()}:
            yield f'{q.id} names {m}, which is not a market of this request'
    stated = {v for x in q.quotes for v in (*(f.value for f in figures(x.text)), *worded(x.text))}
    for f in ('amount', 'count', 'percent', 'per_arm', 'setup'):
        v = q.fields.get(f)
        if v and F(str(v)) not in stated and q.type != 'assume_worst':
            yield f'{q.id} states {f} {v}, which its quotation does not contain'


def read(case, judge):
    asked = packet(case)
    reply = judge.ask(asked)
    if reply is None:
        return Reading(judge.name, judge.provenance, faults=('no second reading was available',))
    return parse(case, reply.body, judge.name, reply.provenance)


def from_production(rules, case):
    """The production reader's rules in our terms. This is only ever the side that is being checked."""
    out, faults = [], []
    for n, x in enumerate(rules):
        fields = {k: tuple(v) if isinstance(v, list) else v for k, v in x.items() if k not in ('type', 'quote') and v not in (None, '', [])}
        source = next((s for s, t in case.context().items() if plain(x.get('quote') or '') in plain(t)), case.id)
        try:
            out.append(Requirement(f'p{n}', PRODUCTION.get(x['type'], x['type']), fields, (Quote(source, x.get('quote') or ''),)))
        except Invalid as e:
            faults.append(f'rule {n}: {e}')
    return Reading('production', 'trace', tuple(out), {}, tuple(faults))


def unsupported(case, reading):
    """What the production vocabulary cannot carry, whoever noticed it. This does not depend on the two readers disagreeing."""
    return [q for q in reading.requirements if TYPES[q.type].production is None and q.kind not in ('context', 'question')
            and not (q.type == 'objective' and q.fields['name'] == case.request['objective'])]
