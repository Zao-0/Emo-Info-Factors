"""Source-confirmed venue transitions; retain the underlying share identity."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from html import unescape
import re
from .production import BASE,WORK,RELEASE,CONTRACT_ROOT,read,write,provenance
from .expansion import merged
from .store import GraphStore,record_id,stable_id,utc_now


def html_text(key):
    return re.sub(r'\s+',' ',unescape(re.sub(r'<[^>]*>',' ',(BASE/'source_cache'/(key+'.body')).read_text(encoding='utf8'))))


def transfer_records(old, proof, *, effective_date, known_from, new_symbol, release, now=None):
    """Completed transfer only: old venue expires, new venue keeps security ID."""
    now=now or utc_now()
    if old['status']!='active' or old['exchange_mic']!='XNYS':raise ValueError('Expected active NYSE mapping')
    if known_from<max(x['known_from'] for x in proof['external_sources']):raise ValueError('Future source')
    if effective_date>known_from[:10]:raise ValueError('Completion evidence cannot precede transfer date')
    p=merged(old['provenance'],proof)
    expired=deepcopy(old)
    expired.update(recorded_at=now,snapshot_version=release,provenance=p,supersedes_record_id=old['record_id'])
    expired['temporal'].update(known_from=known_from,available_at=now,valid_to={'precision':'date','value':effective_date})
    expired['record_id']=record_id('security_mapping',expired)
    new=deepcopy(old)
    new.pop('supersedes_record_id',None)
    new.update(recorded_at=now,snapshot_version=release,provenance=deepcopy(p),symbol=new_symbol,exchange_mic='XNAS',
               mapping_id=stable_id('map','completed-venue-transfer',[old['mapping_id'],effective_date,'XNAS',new_symbol]))
    new['temporal'].update(known_from=known_from,available_at=now,valid_from={'precision':'date','value':effective_date},valid_to=None)
    new['record_id']=record_id('security_mapping',new)
    return expired,new


def verify_transitions(store, report):
    cases=0
    for event in report['admissions']:
        old=store.get_record(event['predecessor_record_id'])[1]
        expired=store.get_record(event['expiration_record_id'])[1]
        new=store.get_record(event['new_mapping_record_id'])[1]
        known=event['known_from'];date=event['effective_date']
        prior=(datetime.fromisoformat(known.replace('Z','+00:00'))-timedelta(microseconds=1)).isoformat().replace('+00:00','Z')
        day_before=(datetime.fromisoformat(date)-timedelta(days=1)).date().isoformat()+'T12:00:00Z'
        day=date+'T12:00:00Z';ids={old['mapping_id'],new['mapping_id']}
        assert old['security_id']==expired['security_id']==new['security_id']
        assert expired['supersedes_record_id']==old['record_id']
        assert expired['temporal']['valid_to']==new['temporal']['valid_from']
        for knowledge,economic,expected in [(prior,day,{old['record_id']}),(known,day_before,{expired['record_id']}),
                                            (known,day,{new['record_id']})]:
            selected={r['record_id'] for r in store.select('security_mapping',known_at=knowledge,valid_at=economic) if r['mapping_id'] in ids}
            assert selected==expected,(event['old_symbol'],knowledge,economic,selected,expected)
            cases+=1
        assert not [r for r in store.select('security_mapping',known_at=known,valid_at=day,mode='operational_replay') if r['mapping_id'] in ids]
        cases+=1
    return {'status':'passed','completed_transfers':len(report['admissions']),'bitemporal_boundary_cases':cases,
            'same_underlying_security_preserved':True,'plans_not_admitted_as_completion':True,
            'unresolved_transitions':len(report['unresolved'])}


def main():
    if WORK.name!='production_work_v11' or RELEASE!='02a-2024q1-2026q2-v7':raise RuntimeError('Explicit v7 work required')
    marker=WORK/'mapping_lifecycle_admission.json'
    if marker.exists():raise RuntimeError('Already admitted')
    key='wmt_nasdaq_completed_20251209';text=html_text(key)
    assert 'Dec 9, 2025 7:00am EST' in text
    assert 'has completed the listing transfer of its common stock and bonds to Nasdaq' in text
    assert 'Walmart Inc.' in text and '(Nasdaq: WMT)' in text
    known='2025-12-09T12:00:00Z';effective='2025-12-09'
    proof=provenance(key,'nasdaq_official',known,'Published=2025-12-09T07:00:00-05:00;completed-common-stock-listing-transfer')
    store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    mapping=read(WORK/'qdii_mapping_admission.json')
    row=next(x for x in mapping['admissions'] if x['symbol']=='WMT')
    old=store.get_record(row['record_id'])[1]
    expired,new=transfer_records(old,proof,effective_date=effective,known_from=known,new_symbol='WMT',release=RELEASE)
    with store.transaction():
        store.append('security_mapping',expired);store.append('security_mapping',new)
    report={'admitted_records':2,'admissions':[{'old_symbol':'WMT','new_symbol':'WMT','entity_id':old['entity_id'],
            'security_id':old['security_id'],'predecessor_record_id':old['record_id'],
            'expiration_record_id':expired['record_id'],'new_mapping_record_id':new['record_id'],
            'known_from':known,'effective_date':effective,'source_key':key,
            'effective_precision':'date','meaning':'Common stock venue transfer, not a new share or legal entity.'}],
            'unresolved':[
                {'symbol':'FI','state':'completion_source_not_retained','planned_new_symbol':'FISV','planned_new_mic':'XNAS',
                 'planned_effective_date':'2025-11-11','completion_document':'https://investors.fiserv.com/static-files/9e20ef73-0abc-4550-a6b3-95c26b30719f',
                 'reason':'Official 2025 Form 10-K search text identifies actual transfer, but repeated public download timeouts prevent retention and content-hash validation. No expected transfer date or search extract admitted as completed fact.',
                 'continuous_mapping_history_verified':False,'publication_action':'Original QDII mapping withheld from v7; source row remains unresolved.'},
                {'symbol':'KMB','state':'completion_date_unresolved','planned_new_symbol':'KMB','planned_new_mic':'XNAS',
                 'planned_effective_date':'2025-05-30','source_keys':['nasdaq_kmb_transfer_20250529','kmb_2025_10k','kmb_submissions_20260923'],
                 'reason':'Nasdaq May 23 notice says expected. Retained 2025 annual report p25 confirms Nasdaq status, but does not establish the precise actual transfer date. The announced date is not admitted as actual.',
                 'continuous_mapping_history_verified':False,'publication_action':'Original QDII mapping withheld from v7; source row remains unresolved.'}],
            'coverage':'2023 holdings are dated observations, not proof of uninterrupted current listing. Targeted identified transitions; not a complete listing/ticker corporate-action history.',
            'prepared_at':utc_now()}
    report['validation']=verify_transitions(store,report)
    write(marker,report);store.close();print(report['validation'],flush=True)


if __name__=='__main__':main()
