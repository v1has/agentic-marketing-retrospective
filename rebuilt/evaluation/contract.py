"""Validate the published CSV and JSON before using fields in arithmetic."""
import csv
import json
import math
from pathlib import Path

HEADER = ('case_id', 'allocations_json', 'unallocated_budget_usd', 'decision_metrics_json',
          'creative_recommendations_json', 'comparisons_json', 'evidence_refs_json', 'rationale')


def require(ok, why):
    if not ok:
        raise ValueError(why)


def unique(pairs):
    obj = {}
    for k, v in pairs:
        require(k not in obj, 'duplicate JSON key')
        obj[k] = v
    return obj


def finite(value):
    n = float(value)
    require(math.isfinite(n), 'non-finite JSON number')
    return n


def loads(text):
    return json.loads(text, object_pairs_hook=unique, parse_float=finite, parse_constant=finite)


def read(path, *, output=False):
    if output:
        data = Path(path).read_bytes()
        require(not data.startswith(b'\xef\xbb\xbf') and b'\r' not in data, 'expected UTF-8 without BOM and LF endings')
    with Path(path).open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f, strict=True)
        if output:
            require(tuple(reader.fieldnames or ()) == HEADER, 'incorrect output header')
        rows = {}
        for row in reader:
            require(None not in row and None not in row.values(), f'CSV width at line {reader.line_num}')
            key = row['case_id']
            require(key.strip() and key not in rows, f'missing or duplicate case ID at line {reader.line_num}')
            if output:
                require(not any('\n' in v for v in row.values()), f'multiline cell for {key}')
            rows[key] = row
    return rows


def text(v):
    return isinstance(v, str) and bool(v.strip())


def number(v):
    return type(v) in (int, float) and math.isfinite(v)


def parse(row):
    cells = {}
    for field in HEADER:
        if field.endswith('_json'):
            items = loads(row[field])
            require(isinstance(items, list) and all(isinstance(x, dict) for x in items), f'{field} needs an array of objects')
            cells[field] = items
    left = finite(row['unallocated_budget_usd'])
    require(left >= 0, 'negative remaining budget')
    book, metrics, creative, tests, refs = cells.values()
    for group in (book, metrics):
        seen = set()
        for x in group:
            require(isinstance(x.get('scope'), dict), 'missing placement scope')
            key = x.get('ad_variant_id'), x['scope'].get('scope_id')
            require(all(map(text, key)), 'missing ad or scope ID')
            require(key not in seen, f'duplicate placement {key}')
            seen.add(key)
    for x in book:
        require(number(x.get('allocation_usd')) and x['allocation_usd'] > 0, 'invalid allocation amount')
    for x in metrics:
        for field in ('primary', 'secondary'):
            m = x.get(field)
            require(isinstance(m, dict) and all(text(m.get(k)) for k in ('name', 'unit', 'status')),
                    f'incomplete {field} metric')
            require('value' in m and (m['value'] is None or number(m['value'])), 'missing or invalid metric value')
        s = x['secondary']
        require(s.get('operator') in ('<=', '>=') and number(s.get('limit')) and 'meets_limit' in s
                and (s['meets_limit'] is None or type(s['meets_limit']) is bool), 'invalid protected limit fields')
        for part, key in ((x, 'qualifying_outcomes'), (s, 'numerator'), (s, 'denominator')):
            if part.get(key) is not None:
                require(type(part[key]) is int and part[key] >= 0, f'invalid {key}')
        if 'projection' in x:
            p = x['projection']
            require(isinstance(p, dict) and p.get('status') == 'projected'
                    and all(number(p.get(k)) and p[k] >= 0 for k in ('spend_usd','qualifying_outcomes'))
                    and ('net_value_usd' not in p or number(p['net_value_usd'])), 'invalid projection')
        if 'spend_usd' in x:
            require(number(x['spend_usd']) and x['spend_usd'] >= 0, 'invalid delivery spend')
    for c in creative:
        for key in ('source_id', 'reference'):
            if c.get(key) is not None:
                require(isinstance(c[key], str), 'invalid creative evidence')
        require('ad_variant_id' in c and (c['ad_variant_id'] is None or text(c['ad_variant_id']))
                and text(c.get('element')) and text(c.get('proposed_change')), 'incomplete creative recommendation')
    for c in tests:
        for key in ('arms', 'varied', 'held_fixed'):
            require(isinstance(c.get(key), list) and c[key] and all(map(text, c[key])), f'invalid comparison {key}')
        require(len(c['arms']) >= 2 and len(set(c['arms'])) == len(c['arms']), 'missing or duplicate comparison arm')
        if c.get('status') == 'analyzed':
            require(text(c.get('comparison_id')) and text(c.get('finding')), 'missing comparison ID or finding')
        else:
            require(c.get('status') == 'proposed' and 'comparison_id' in c and c['comparison_id'] is None
                    and text(c.get('decision_rule')) and len(c['arms']) == 2, 'invalid proposed comparison')
            prices = ('estimated_cost_usd', 'available_for_test_usd')
            if any(k in c for k in (*prices, 'fits_budget')):
                require(all(number(c.get(k)) and c[k] >= 0 for k in prices) and type(c.get('fits_budget')) is bool,
                        'incomplete test cost or affordability')
            if 'fits_deadline' in c:
                require(type(c['fits_deadline']) is bool, 'invalid deadline verdict')
    for ref in refs:
        require(text(ref.get('source_id')) and text(ref.get('detail')), 'missing citation ID or supporting detail')
    return book, metrics, creative, tests, refs
