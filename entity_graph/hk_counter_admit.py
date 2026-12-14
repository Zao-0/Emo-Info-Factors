"""Append documented HKD/RMB counters, sharing the same H-share security ID."""
from copy import deepcopy
import shutil
from .production import BASE, WORK, RELEASE, CONTRACT_ROOT, read, write, provenance, base_record
from .store import GraphStore, load_bundle, stable_id, record_id, utc_now
from .expansion import merged
from .historical_insert import insert
from .context_candidates import OUT, PARENT, compact, hk_rows, digest

def main():
    if WORK.name!='production_work_v17' or RELEASE!='02a-2024q1-2026q2-v12':raise RuntimeError('Fresh v12 required')
    if (WORK/'graph.sqlite').exists():raise RuntimeError('Never overwrite admitted work')
    originals=[(k,r) for k,r in load_bundle(PARENT/'records.jsonl') if k!='snapshot']
    eid='ent_18d38e03fa2bc3032658b1bca0d071b9'
    identities=[r for k,r in originals if k=='entity' and r['entity_id']==eid and r['canonical_name']=='长城汽车股份有限公司']
    identity=min(identities,key=lambda r:r['temporal']['known_from'])
    key='cninfo_pdf_1217714357';pages=read(OUT/(key+'.pages.json'))
    assert '长城汽车股份有限公司' in compact(pages[0]) and '601633' in pages[0]
    rows=hk_rows(pages[2]);assert [(r['symbol'],r['currency']) for r in rows]==[('02333','HKD'),('82333','CNY')]
    assert '2003年12月15日' in compact(pages[2]) and '2023年6月19日' in compact(pages[2])
    receipt=read(BASE/'source_cache'/(key+'.receipt.json'))
    assert '/2023-08-31/' in receipt['url']
    assert receipt['sha256']==digest(BASE/'source_cache'/receipt['file'])
    p=merged(identity['provenance'],provenance(key,'cninfo_disclosure','2023-08-31T15:59:59.999999Z',
        'PDF-page=3;issuer-stock-summary;H-share-HKD-and-RMB-counters;currency-is-counter-currency'))
    additions=[];admissions=[]
    sid=stable_id('sec','dated-explicit-H-share-class',[eid,'XHKG','2003-12-15'])
    for row in rows:
        mid=stable_id('map','dated-explicit-trading-counter',[sid,'XHKG',row['symbol'],row['currency']])
        r=base_record('security_mapping',mid,p)
        start='2003-12-15' if row['currency']=='HKD' else '2023-06-19'
        r['temporal']['valid_from']={'precision':'date','value':start}
        r.update(mapping_id=mid,security_id=sid,entity_id=eid,symbol=row['symbol'],exchange_mic='XHKG',
                 currency=row['currency'],security_type='common_stock',mapping_role='issuer')
        r['record_id']=record_id('security_mapping',r);additions.append(('security_mapping',r))
        admissions.append({**row,'entity_id':eid,'record_id':r['record_id'],'mapping_id':mid,'security_id':sid,
            'valid_from':start,'known_from':r['temporal']['known_from'],'source_key':key,'source_sha256':receipt['sha256'],
            'page':3,'identity_record_id':identity['record_id'],
            'observation_date':'2023-06-30','publication_date':'2023-08-31',
            'currency_is_not_dividend_or_financial_reporting_currency':True,
            'continuous_listing_and_risk_review_complete':False})
    projected,crosswalk,added=insert(originals,additions,RELEASE)
    assert all(not row['reasons'] for row in crosswalk)
    id_map={r['input_record_id']:r['record_id'] for r in added}
    for row in admissions:row['record_id']=id_map[row['record_id']]
    WORK.mkdir(exist_ok=True);store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    with store.transaction():
        for k,r in projected:store.append(k,r)
    store.close()
    for f in (BASE/'production_work_v16').glob('*.json'):
        if f.name in ('parent_release.json','record_projection.json'):continue
        if (PARENT/f.name).exists():shutil.copy2(PARENT/f.name,WORK/f.name)
    write(WORK/'parent_release.json',{'release_id':PARENT.name,'records_sha256':read(PARENT/'manifest.json')['records_sha256'],
        'projection_crosswalk':'record_projection.json','preservation':'All 8992 parent facts byte-identical; two documented trading counters appended.'})
    write(WORK/'record_projection.json',{'source_release':PARENT.name,'target_release':RELEASE,'rows':crosswalk})
    write(WORK/'hk_counter_admission.json',{'admitted_records':len(admissions),'distinct_security_ids':1,
        'admissions':admissions,'prepared_at':utc_now(),'visual_review':'Original PDF page 3 reviewed; two currency-labelled rows and merged H-share outstanding-shares cell verified.',
        'extraction_sha256':digest(OUT/(key+'.pages.json')),'screenshot_sha256':digest(OUT/'gwm_hk_counters.png')})
    print({'admitted':2,'shared_h_share_security_ids':1,'parent_facts_preserved':len(originals)},flush=True)

def verify(root,store):
    ledger=read(root/'hk_counter_admission.json');checks=0
    assert digest(OUT/'cninfo_pdf_1217714357.pages.json')==ledger['extraction_sha256']
    parsed=hk_rows(read(OUT/'cninfo_pdf_1217714357.pages.json')[2])
    for a in ledger['admissions']:
        r=store.get_record(a['record_id'])[1]
        assert r['symbol']==a['symbol'] and r['currency']==a['currency'] and r['security_id']==a['security_id']
        assert r['temporal']['known_from']==a['known_from']
        assert r['temporal']['valid_from']=={'precision':'date','value':a['valid_from']}
        assert a['source_sha256']==digest(BASE/'source_cache'/(a['source_key']+'.body'))
        assert any(x['symbol']==a['symbol'] and x['currency']==a['currency'] for x in parsed)
        assert a['record_id'] not in {x['record_id'] for x in store.select('security_mapping',known_at='2023-08-30T23:59:59.999999Z')}
        assert a['record_id'] in {x['record_id'] for x in store.select('security_mapping',known_at=a['known_from'])}
        assert a['record_id'] not in {x['record_id'] for x in store.select('security_mapping',known_at='2026-06-30T23:59:59.999999Z',mode='operational_replay')}
        checks+=3
    assert len({a['security_id'] for a in ledger['admissions']})==1
    assert len({a['mapping_id'] for a in ledger['admissions']})==2
    return {'status':'passed','admitted_mappings':2,'underlying_securities':1,'pit_boundary_checks':checks}

if __name__=='__main__':main()
