"""Findings about how the request was understood.

Two different defects look alike from the outside. Either the production reader missed something it could have recorded, or its vocabulary has no way to say it.
The second one is reported even if both readers noticed the sentence, and even if this booking happens to follow it."""
from dataclasses import replace
from fractions import Fraction as F

from optimizer.verify import verify

from .checks import against, backing, bad, ok, settled, shown_plan, unknown
from .formulate import Unformulated, formulate, quantities
from .reading import unsupported
from .schema import TYPES, Finding


def honoured(case, answer, q, problem, optimum):
    """Does the booking follow this instruction, which production could not record? True, False, or None if code cannot tell."""
    booking = answer.booking
    if q.type == 'fund_markets' and problem:
        for m in q.fields['markets']:
            names = [p.name for p in case.placements.values() if p.market == m]
            # One cent is enough to ask whether the market can be funded at all, and the booking as a whole has to stay legal.
            could = [n for n in names if case.placements[n].outcomes and verify(problem, {n: next(a.minimum or 1 for a in problem.actions if a.id == n)}).feasible]
            if could and not any(n in booking for n in names):
                return False
        return True
    if q.type in ('spend_exactly', 'min_outcomes'):
        if q.type == 'spend_exactly':
            done = sum(booking.values(), F(0)) == F(str(q.fields['amount']))
        else:
            units = quantities(problem, booking) if problem else None
            done = None if units is None else verify(problem, units).outcomes >= F(str(q.fields['count']))
        # Only if some legal plan reaches the target is it a defect to miss it.
        return done if done or (optimum and optimum.solved) else None
    if q.type in ('fill_room', 'least_spend', 'objective') and optimum and optimum.solved:
        units = quantities(optimum.problem, booking)
        done = verify(optimum.problem, units) if units is not None else None
        if not booking:
            return not optimum.booking
        return bool(done and done.feasible and done.value(optimum.problem.objective) == optimum.result['primary_objective']['value'] and (q.type != 'least_spend' or booking == optimum.booking))
    return None


def check(case, answer, reading, judge, packet, comparison, observations, own=None):
    who = dict(method='semantic', judge=judge, packet=packet, verification=(('quotation', 'verified'), ('interpretation', 'judged')))
    if reading.faults:
        return [unknown('requirements', 'critical', 'The request was understood', case.id, f'No usable second reading: {"; ".join(reading.faults[:3])}', check='requirements')]
    readable, optimum = 'allocations' not in answer.unreadable, comparison.independent if comparison else own
    try:
        problem = formulate(case, settled(reading), observations)
    except Unformulated:
        problem = None
    lacking, out = unsupported(case, reading), []
    for q in lacking:
        out.append(representation(case, q, honoured(case, answer, q, problem, optimum) if readable and not q.ambiguous else None, optimum, who))
    for q in reading.requirements:
        if q in lacking or q.kind == 'context':
            continue
        claim, where = q.quotes[0].text, q.quotes[0].source
        if q.ambiguous:
            out.append(unknown('requirements', 'major', claim, where, f'The words allow more than one reading: {"; ".join(q.alternatives)}', [against(where, claim)], basis='ambiguous', check='ambiguity', **who))
        elif q.kind != 'question' and not TYPES[q.type].formulated:
            out.append(unknown('requirements', 'major', claim, where, f'This evaluator cannot formulate {q.type}', check='ambiguity', **who))
    if comparison is None:
        return out + [unknown('requirements', 'minor', 'The production reading matches the request', 'trace.read', 'There is no production reading to compare with. The answer was checked on its own.', check='comparison')]
    for side, items in (('missing', [q for q in comparison.missing if q not in lacking and not q.ambiguous]), ('extra', comparison.extra)):
        out += [difference(q, side, comparison, answer.booking if readable else None, dict(stage='requirement_extraction', check='comparison', **who)) for q in items]
    if comparison.kind == 'same' and not out:
        out.append(ok('requirements', 'critical', 'Both readings demand the same', 'trace.read', f'{len(reading.requirements)} requirements with quotations. Two readers can share a mistake, so this is agreement and not proof.',
                      [backing(q.quotes[0].source, q.quotes[0].text) for q in reading.requirements] or [backing(case.id, case.request['question'])], check='comparison', **who))
    return out


def representation(case, q, follows, optimum, who):
    quote, base = q.quotes[0], dict(stage='requirement_representation', check='representation', **who)
    category, evidence = 'sizing' if q.kind == 'sizing' else 'requirements', [against(quote.source, quote.text)]
    what = f"The production reader has no type for this {q.kind.replace('_', ' ')} ({q.type})"
    if q.ambiguous:
        return unknown(category, 'major', quote.text, quote.source, f'{what}. The words also allow: {"; ".join(q.alternatives)}. A person has to choose.', evidence, basis='ambiguous', **base)
    proven = dict(base, verification=(*base['verification'], ('contradiction', 'verified')))       # the conflict was computed, the reading was judged
    if follows is False:
        return bad(category, 'major', quote.text, quote.source, f'{what}, and the booking does not follow it.', evidence,
                   correction=f'Book {shown_plan(optimum.booking)}' if optimum and optimum.solved else 'Represent the instruction and plan again', **proven)
    if follows:
        return Finding(category, 'minor', 'PARTIAL', 'supported', quote.text, quote.source, f'{what}. This booking follows it anyway.', (backing(quote.source, quote.text),), **base)
    return unknown(category, 'major', quote.text, quote.source, f'{what}, and code cannot tell whether the booking follows it. A person has to check.', evidence, basis='missing_evidence', **base)


def difference(q, side, comparison, booking, base):
    claim, where = (q.quotes[0].text or q.type, q.quotes[0].source) if q.quotes else (q.type, 'trace.read')
    text = f"{'The production reading leaves this out' if side == 'missing' else 'Only the production reading has this'} ({q.type})"
    changed = ', '.join(k.replace('_', ' ') for k, v in comparison.aspects.items() if v)
    if comparison.kind == 'undetermined':
        return unknown('requirements', 'major', claim, where, f'{text}. Its effect is open: {comparison.note}', [against(where, claim)], basis='ambiguous', **base)
    harmless = Finding('requirements', 'minor', 'PARTIAL', 'supported', claim, where, f'{text}. Both readings lead to the same plan here.', (backing(where, claim),), **base)
    if comparison.kind == 'harmless':
        return harmless
    effect = f'Different: {changed}. Second reading: {shown_plan(comparison.independent.booking)}. Production reading: {shown_plan(comparison.production.booking)}.'
    if side == 'extra':
        return unknown('requirements', 'major', claim, where, f'{text}. {effect} One of the readings is wrong.', [against(where, claim)], basis='ambiguous', **base)
    if booking is not None and comparison.independent.booking == booking:
        return replace(harmless, explanation=f'{text}, but the booking follows it. {effect}')
    return bad('requirements', 'critical' if comparison.aspects['safety'] else 'major', claim, where, f'{text}. {effect}', [against(where, claim)], correction=f'Book {shown_plan(comparison.independent.booking)}', **dict(base, verification=(*base['verification'], ('contradiction', 'verified'))))
