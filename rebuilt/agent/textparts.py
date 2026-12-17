"""Split a request into sentences, numbers and dates. Finding them is code's job. Saying what they mean is the reader's."""
import re
from datetime import date

UNITS = dict(zip('one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split(), range(1, 20)))
TENS = dict(zip('twenty thirty forty fifty sixty seventy eighty ninety'.split(), range(20, 100, 10)))
WORD = '|'.join([*UNITS, *TENS, 'hundred', 'thousand'])
MONTHS = {m: i + 1 for i, m in enumerate('january february march april may june july august september october november december'.split())}
MONTH = '(?:' + '|'.join(f'{m[:3]}(?:{m[3:]})?' if m[3:] else m for m in MONTHS) + r')\.?'
DATES = [re.compile(p, re.I) for p in (r'\b(?P<y>\d{4})-(?P<m>\d\d)-(?P<d>\d\d)\b',
                                       rf'\b(?P<d>\d{{1,2}})(?:st|nd|rd|th)?(?: of)? (?P<m>{MONTH})\b(?:,? (?P<y>\d{{4}}))?',
                                       rf'\b(?P<m>{MONTH}) (?P<d>\d{{1,2}})(?:st|nd|rd|th)?\b(?:,? (?P<y>\d{{4}}))?')]
NUMBER = re.compile(rf'(?P<cur>\$|USD ?)?(?P<n>\d[\d,]*(?:\.\d+)?)(?P<k>k\b)?(?P<u> ?%| ?per ?cent\b| ?percent\b| dollars\b| USD\b| bucks\b)?'
                    rf'|\b(?P<w>(?:a hundred|{WORD})(?:(?:[ -]|[ -]and )(?:{WORD}))*)\b(?P<u2> ?per ?cent\b| dollars\b| bucks\b)?', re.I)


def sentences(text):
    parts = re.split(r'(?<=[.?!])["”’)]?\s+(?=["“‘(]?[A-Z0-9$])|\n+', text)
    return [s.strip() for s in parts if s and s.strip()]


def words_to_int(w):
    total = now = 0
    for x in re.split(r'[ -]', w.lower().replace('a hundred', 'one hundred')):
        if x == 'and':
            continue
        if x == 'hundred':
            now = (now or 1) * 100
        elif x == 'thousand':
            total, now = total + (now or 1) * 1000, 0
        else:
            now += UNITS.get(x) or TENS[x]
    return total + now


def dates(text, as_of):
    """Each date found, with its position and whether it falls by the cutoff. A missing year takes the one nearest the cutoff."""
    cut, out = date.fromisoformat(as_of), []
    for p in DATES:
        for m in p.finditer(text):
            mon = int(m['m']) if m['m'].isdigit() else next(i for k, i in MONTHS.items() if k.startswith(m['m'].lower()[:3]))
            try:
                found = [date(y, mon, int(m['d'])) for y in ([int(m['y'])] if m['y'] else [cut.year - 1, cut.year, cut.year + 1])]
            except ValueError:
                continue
            d = min(found, key=lambda x: abs((x - cut).days))
            if not any(a < m.end() and m.start() < b for a, b, _ in out):
                out.append((m.start(), m.end(), d))
    return sorted(out)


def parts(case):
    """The numbered sentences, with dates marked against the cutoff, and every number that could matter."""
    lines, values = {}, {}
    for i, s in enumerate(sentences(case['text']), 1):
        key, ds = f's{i}', dates(s, case['as_of'])
        ids = [(m.start(), m.end()) for m in re.finditer(r'\bad[_ -]?\d+\b', s, re.I)]
        for m in NUMBER.finditer(s):
            if any(a < m.end() and m.start() < b for a, b, *_ in ds + ids):
                continue
            if m['w']:
                if m['w'].lower() == 'one' and not m['u2']:
                    # "one" is usually a pronoun. Keep it only when it counts records.
                    if not re.match(r'one (?:\w+ ){0,3}(?:record|result|case|order|unresolved|open|pending|outstanding|confirmed)', s[m.start():], re.I):
                        continue
                n, unit = words_to_int(m['w']), m['u2'] or ''
            else:
                n = float(m['n'].replace(',', '')) * (1000 if m['k'] else 1)
                unit = (m['cur'] or '') + (m['u'] or '')
            unit = 'percent' if re.search('%|cent', unit, re.I) else 'usd' if unit.strip() else 'count'
            values[f'v{len(values) + 1}'] = dict(sentence=key, text=m[0].strip(), number=int(n) if n == int(n) else n, unit=unit)
        for a, b, d in reversed(ds):
            when = 'on or before the cutoff' if d <= date.fromisoformat(case['as_of']) else 'after the cutoff, not in force yet'
            s = f'{s[:b]} [{d.isoformat()}, {when}]{s[b:]}'
        lines[key] = s
    return lines, values
