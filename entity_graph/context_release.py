"""Publish a corrected context supplement without changing any admitted fact."""
import hashlib,shutil
from copy import deepcopy
from .production import BASE,WORK,RELEASE,CONTRACT_ROOT,read,write
from .store import GraphStore,GraphError,load_bundle,encoded,utc_now,CORE_KINDS
from .historical_insert import insert
from .product import GraphProduct

PARENT=BASE/'releases/02a-2024q1-2026q2-v12'

def init():
    if WORK.name!='production_work_v18' or RELEASE!='02a-2024q1-2026q2-v13':raise RuntimeError('Fresh v13 required')
    if (WORK/'graph.sqlite').exists():raise RuntimeError('Work already exists')
    records=[(k,r) for k,r in load_bundle(PARENT/'records.jsonl') if k!='snapshot']
    records,crosswalk,added=insert(records,[],RELEASE);assert not added
    WORK.mkdir(exist_ok=True);store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    with store.transaction():
        for k,r in records:store.append(k,r)
    store.close()
    for path in (BASE/'production_work_v17').glob('*.json'):
        if path.name in ('parent_release.json','record_projection.json'):continue
        if (PARENT/path.name).exists():shutil.copy2(PARENT/path.name,WORK/path.name)
    write(WORK/'parent_release.json',{'release_id':PARENT.name,'records_sha256':read(PARENT/'manifest.json')['records_sha256'],
        'projection_crosswalk':'record_projection.json','preservation':'All 8994 parent facts byte-identical; corrected optional context only.'})
    write(WORK/'record_projection.json',{'source_release':PARENT.name,'target_release':RELEASE,'rows':crosswalk})
    print({'preserved_facts':len(records),'new_factual_records':0})

def verify():
    root=BASE/'releases'/RELEASE;previous=read(PARENT/'integration_validation.json');assert previous['status']=='passed'
    artifact_hashes=read(PARENT/'artifact_hashes.json')
    for name,sha in artifact_hashes.items():assert hashlib.sha256((PARENT/name).read_bytes()).hexdigest()==sha
    old={r['record_id']:(k,encoded(r)) for k,r in load_bundle(PARENT/'records.jsonl') if k!='snapshot'}
    new={r['record_id']:(k,encoded(r)) for k,r in load_bundle(root/'records.jsonl') if k!='snapshot'}
    assert new==old, 'Fact-changing releases must run the full original-source integration verifier'
    try:GraphProduct(root)
    except GraphError as e:assert 'completeness gate' in str(e)
    else:raise AssertionError('Incomplete graph accepted')
    checked=0
    with GraphProduct(root,allow_incomplete=True) as p:
        for q in read(root/'qa_report.json')['quarterly_coverage']:
            state=p.store.state(known_at=q['knowledge_cutoff']);refs=p.snapshot(q['quarter'])
            for kind in CORE_KINDS:
                export=[readline for readline in (root/'snapshots'/q['quarter']/(kind+'.jsonl')).read_text(encoding='utf8').splitlines()]
                assert export==[encoded(r) for r in sorted(state[kind],key=lambda r:r['record_id'])]
                assert p.store.get_record(refs[kind]['record_id'])[1]['members']==sorted(r['record_id'] for r in state[kind])
                assert (root/'snapshots'/q['quarter']/(kind+'.jsonl')).read_bytes()==(PARENT/'snapshots'/q['quarter']/(kind+'.jsonl')).read_bytes()
                checked+=1
        assert not any(p.store.state(known_at='2026-06-30T23:59:59.999999Z',mode='operational_replay').values())
    report=deepcopy(previous);report.update(validated_at=utc_now(),
        frozen_bundle_sha256=hashlib.sha256((root/'records.jsonl').read_bytes()).hexdigest(),
        independently_reloaded_quarter_kind_pairs=checked,
        immutable_parent_release={'status':'passed','preserved_factual_records':len(old),'audited_projected_records':0,'artifact_hashes_checked':len(artifact_hashes)},
        fact_validation_reuse={'source_release':PARENT.name,'source_integration_sha256':artifact_hashes['integration_validation.json'],
            'justification':'All factual bytes and all 40 exported quarter states are identical; only optional context and snapshot manifest identities change.',
            'new_source_content_checks_required_for_rc1_facts':False})
    write(root/'integration_validation.json',report);print({'status':'passed','identical_facts':len(old),'replayed_quarter_kind_pairs':checked})

if __name__=='__main__':
    import sys
    verify() if '--verify' in sys.argv else init()
