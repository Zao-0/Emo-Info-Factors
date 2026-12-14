"""Source, evidence, scope and migration checks against the preserved baseline."""
import json,zipfile
from collections import Counter
from pathlib import Path
from revise_cls_five_day import ROOT,BASE,WORK,OUT,load,readl,save,sha,EXCLUDED
from schema_validation.validate import canonical_hash,walk

def verify():
    raw=[r for p in sorted((OUT/'support/raw_news').glob('*.json')) for r in load(p)]+load(OUT/'audit/quarantine/raw_news.json')
    expected=load(WORK/'raw_news.json');assert len(raw)==len(expected)==1980
    byid={r['record_id']:r for r in raw};assert byid=={r['record_id']:r for r in expected}
    with zipfile.ZipFile(BASE/'support/input_snapshot.zip') as z:
        snapshot={r['record_id']:r for day in range(1,6) for r in json.loads(z.read(f'raw/2026010{day}.json'))}
    assert snapshot==byid
    records=[r for p in sorted((OUT/'data').glob('*.json')) for r in load(p)]+load(OUT/'audit/quarantine/structured_event.json')
    old={r['document_id']:r for r in load(BASE/'structured_event_reviewed.json')}
    assert len(records)==len(old)==1980 and {r['document_id'] for r in records}==set(old)
    assert not EXCLUDED & {r['document_id'] for p in (OUT/'data').glob('*.json') for r in load(p)}
    evidence_count=0
    for r in records:
        source=byid[r['source_document']['record_id']];prev=old[r['document_id']]
        assert r['source_document']==prev['source_document']
        assert r['document_meta']['published_at']==source['published_at_utc']==r['availability']['known_from']
        assert r['recorded_at']==r['availability']['available_at']
        assert r['document_meta']['document_type']==('flash_news' if 'tele' in source['collection_metadata']['scope_topics'] else 'news')
    artifacts=records+[r for p in [(OUT/'support/entity.json'),OUT/'audit/quarantine/entity.json'] for r in load(p)]
    for record in artifacts:
        for item in walk(record):
            if not all(k in item for k in ['evidence_id','document','locator','quote','content_sha256']):continue
            source=byid[item['document']['record_id']];loc=item['locator']
            assert source[loc['reference']][loc['start_char']:loc['end_char']]==item['quote']
            assert item['content_sha256']==source['content_hash']['value']
            assert item['known_from']==source['published_at_utc'];evidence_count+=1
    info=readl(OUT/'support/information_review.jsonl');assert len(info)==1980
    rbydoc={r['document_id']:r for r in records}
    for i in info:
        r=rbydoc[i['document_id']]
        assert i['structured_record_id']==r['record_id']
        assert i['event_ids']==[e['event_id'] for e in r['events']]
        assert i['downstream_eligibility']['pit_quarantined']==(r['document_id'] in EXCLUDED)
    annotations=readl(OUT/'support/candidates.jsonl');amap={a['source_record_id']:a for a in annotations}
    unit=readl(OUT/'audit/unit_normalizations.jsonl')
    for u in unit:
        a=amap[u['source_record_id']];m=a['events'][u['event_index']]['measurements'][u['measurement_index']]
        assert m['raw']==u['normalization']['raw']
        assert {k:m[k] for k in u['after']}==u['after']
        assert u['normalization']['qualifiers'] and 'eligible_as_exact_numeric_factor' in u['normalization']
    # Concrete report examples: retain roles, do not turn statements into orders.
    france=rbydoc['doc_cls_detail_2246384']['events'][0]
    assert france['taxonomy']['event_subtype']=='activity_release'
    assert [m['measurement']['value'] for m in france['quantitative_evidence']]==[50.7,50.6,50.6]
    czech=rbydoc['doc_cls_detail_2247322']['events'][0]
    assert czech['taxonomy']['event_subtype']=='forward_guidance'
    assert not any(e['taxonomy']['event_subtype'] in ['order_contract','customer_contract','market_entry'] for e in rbydoc['doc_cls_detail_2246806']['events'])
    buybacks=rbydoc['doc_cls_detail_2247337']['events']
    assert sum(e['taxonomy']['event_subtype']=='share_buyback' for e in buybacks)==6
    gas=rbydoc['doc_cls_detail_2245963']['events'][0]['quantitative_evidence']
    assert [m['raw_value_text'] for m in gas]==['减少380亿立方英尺','预期减少500亿立方英尺','前值减少1660亿立方英尺']
    assert all(m['unit']['code']=='category' for m in gas)
    gaps=readl(OUT/'audit/unit_gap_review.jsonl');assert len(gaps)==208
    original_hashes=load(WORK/'baseline_manifest.json')['source_files']
    for path,h in original_hashes.items():assert sha(Path(path))==h
    contracts=load(WORK/'contract_hashes.json')
    from workspace_paths import workspace_path
    for path,h in contracts.items():assert sha(workspace_path(path, root=ROOT))==h
    result=dict(status='passed',raw_objects_equal_to_original_snapshot=1980,original_release_files_unchanged=len(original_hashes),
        frozen_contract_and_default_target_files_unchanged=len(contracts),exact_evidence_spans=evidence_count,information_record_pins=1980,
        unit_normalizations_checked=len(unit),original_unit_gap_sources=208,default_pit_exclusions=sorted(EXCLUDED),
        targeted_regressions=['France actual/consensus/prior','Czech forward guidance','six named buyback statements','promotion does not establish orders','gas original scales and roles retained'],
        per_day={p.stem:dict(records=len(load(p)),events=sum(len(r['events']) for r in load(p))) for p in sorted((OUT/'data').glob('*.json'))})
    save(OUT/'audit/preservation_checks.json',result);print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__':verify()
