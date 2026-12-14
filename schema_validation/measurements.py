"""Shared numerical comparison semantics for storage and ontology contracts."""
import math


def validate_measurements(measurements, fail):
    by_id = {m['measurement_id']: m for m in measurements}
    fail(len(by_id) == len(measurements), 'duplicate measurement ID')

    def value(m):
        return m.get('value', m.get('measurement', {}).get('value'))

    active, done = set(), set()

    def visit(mid):
        fail(mid in by_id, 'derivation input measurement missing')
        fail(mid not in active, 'cyclic mathematical derivation')
        if mid in done: return
        active.add(mid)
        m = by_id[mid]; p = m['provenance']; v = value(m)
        if m['value_type'] == 'categorical':
            fail(isinstance(v, str) and m['unit']['code'] == 'category', 'categorical measurement needs category unit and string value')
        if p['source_type'] == 'derived':
            d = p['derivation']; ids = d['input_measurement_ids']
            fail(len(ids) == 2 and len(set(ids)) == 2, 'derivation requires two distinct ordered inputs')
            for i in ids: visit(i)
            a, b = (by_id[i] for i in ids)
            av, bv = value(a), value(b)
            fail(all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in [v, av, bv]), 'arithmetic requires numeric measurements')
            fail(a['unit'] == b['unit'], 'derivation input unit mismatch')
            fail(a['metric'] == b['metric'] and a['scope'] == b['scope'], 'derivation inputs require same metric and comparison scope')
            if d['operation'] == 'subtract':
                expected = av - bv
                unit = {'code': 'percentage_point'} if a['unit']['code'] == 'percent' else a['unit']
                fail(m['unit'] == unit and m['value_type'] == 'absolute_change', 'difference unit or value type mismatch')
            else:
                fail(bv != 0, 'relative change reference is zero')
                expected = (av / bv - 1) * 100
                fail(m['unit'] == {'code': 'percent'} and m['value_type'] == 'relative_change', 'relative change unit or value type mismatch')
            fail(math.isclose(v, expected, rel_tol=1e-9, abs_tol=1e-12), 'derived value does not match inputs')
        for comparison in m.get('comparisons', []):
            reference = comparison['reference']
            if 'measurement_id' in reference:
                fail(reference['measurement_id'] in by_id, 'comparison reference missing')
                other = by_id[reference['measurement_id']]
                fail(reference['value'] == value(other) and reference['unit'] == other['unit'], 'comparison reference differs from pinned measurement')
                fail(reference['provenance'] == other['provenance'], 'comparison reference provenance mismatch')
                fail(reference['period'] == other['period'], 'comparison reference period mismatch')
            fail(reference['unit'] == m['unit'], 'comparison axis units mismatch')
            if 'difference' in comparison:
                diff = comparison['difference']
                fail(diff['measurement_id'] in by_id, 'comparison difference missing')
                result = by_id[diff['measurement_id']]
                fail(result['provenance']['source_type'] == 'derived', 'computed difference must be derived')
                fail(result['provenance']['derivation']['input_measurement_ids'] == [mid, reference.get('measurement_id')], 'difference inputs do not match comparison')
                operation = 'subtract' if diff['difference_type'] == 'absolute' else 'relative_change'
                fail(result['provenance']['derivation']['operation'] == operation, 'difference type mismatch')
                fail(diff['value'] == value(result) and diff['unit'] == result['unit'], 'difference payload mismatch')
        active.remove(mid); done.add(mid)

    for mid in by_id: visit(mid)
