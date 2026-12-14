"""Mechanical helpers for explicitly authored, fully read source annotations.

No text classification or event extraction is performed by this module.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(day):
    folder = ROOT / 'data/structured_events/jin10/light_20261019' / day
    return json.loads((folder / 'root_raw.json').read_text(encoding='utf-8'))


def event(spec, quote, summary=None):
    subtype, mention, *options = spec
    return dict(subtype=subtype, verb='reports', summary=summary or quote,
                quote=quote, participants=[dict(mention=mention,
                entity_type=options[0] if options else 'organization', role='subject')],
                assertion=options[2] if len(options) > 2 else 'fact',
                status=options[1] if len(options) > 1 else 'reported',
                certainty='confirmed', stage='formal_announcement',
                measurements=[], conditions=[])


def annotations(raw, start, end, specs, excluded, held):
    assert set(range(start, end)) == set(specs) | set(excluded) | set(held)
    assert not (set(specs) & set(excluded) or set(specs) & set(held) or set(excluded) & set(held))
    result = []
    for index in range(start, end):
        source = raw[index]
        quote = (source.get('body') or source['headline']).strip()
        row = dict(source_record_id=source['record_id'], whole_source_read=True,
                   events=[], reason='已完整读取保存文本；按原文提取，保留归因和条件，不增加外部数据或影响推演。',
                   review_meta={'model': 'GPT-6', 'model_version': 'root-light-source-edit'})
        if index in specs:
            row.update(decision='retain', events=[event(specs[index], quote)])
        elif index in excluded:
            row.update(decision='exclude', reason=excluded[index])
        else:
            row.update(decision='hold', reason=held[index], held_candidates=[dict(
                quote=quote, summary=quote, representation_gap=held[index])])
        result.append(row)
    return result


def save(day, name, raw, rows):
    target = ROOT / 'data/structured_events/jin10/light_20261019' / day / (name + '_candidates.jsonl')
    target.with_suffix('.draft.jsonl').write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
    by_id = {r['record_id']: r for r in raw}
    assert len(rows) == len({r['source_record_id'] for r in rows})
    for row in rows:
        source = by_id[row['source_record_id']]
        fields = (source.get('body') or '', source['headline'])
        for e in row['events']:
            assert any(e['quote'] in text for text in fields)
            for p in e['participants']:
                assert any(p['mention'] in text for text in fields), (row['source_record_id'], p['mention'])
    target.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
    print('authored', len(rows), str(target.relative_to(ROOT)))
