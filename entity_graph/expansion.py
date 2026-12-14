"""Reviewed v4 admission from retained originals, preserving v3 immutability.

Catalogs/current directory names never establish issuer history. All new facts
have document locators; unresolved joins remain outside the canonical bundle.
"""
import argparse
import shutil
from datetime import datetime, timezone, timedelta
from .production import *
from .store import load_bundle
from .cninfo_parse import clean

OUT=BASE/'expansion_20260923'
PREVIOUS=BASE/'releases/02a-2024q1-2026q2-v3'

def merged(*ps):
    rows={encoded(x):x for p in ps for x in p['external_sources']}
    return {'source_type':'enriched','external_sources':list(rows.values())}

def init():
    WORK.mkdir(exist_ok=True)
    if (WORK/'graph.sqlite').exists():raise RuntimeError('Working database exists; do not recreate')
    store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    with store.transaction():
        for k,r in load_bundle(PREVIOUS/'records.jsonl'):
            if k!='snapshot':store.append(k,r)
    store.close()
    for name in ('universe.json','field_history_ingestion.json'):
        shutil.copy2(PREVIOUS/name,WORK/name)
    for name in ('history_ingestion.json',):
        if (BASE/'production_work_v4'/name).exists():shutil.copy2(BASE/'production_work_v4'/name,WORK/name)
    # This large unresolved ledger is immutable and is not copied or reinterpreted.
    write(WORK/'accounting_consolidation_coverage.json',read(PREVIOUS/'accounting_consolidation_coverage.json'))
    write(WORK/'parent_release.json',{'release_id':PREVIOUS.name,'records_sha256':read(PREVIOUS/'manifest.json')['records_sha256']})

def profiles():
    marker=WORK/'cninfo_admission.json'
    if marker.exists():return
    parsed=read(OUT/'cninfo_parsed.json');universe=read(WORK/'universe.json')
    items={x['entity_id']:x for x in universe['entities']}
    catalog={}
    paths=list((BASE/'source_cache').glob('cninfo_catalog_v2_*.body'))+list((BASE/'source_cache').glob('cninfo_target_v2_*.body'))
    for path in paths:
        for row in read(path).get('announcements') or []:
            catalog[row['announcementId']]=(row,path.stem)
    store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    latest={r['entity_id']:r for _,r in store.records('entity')}
    exp_latest={};admissions=[];unresolved=[];risk=[];mapping_corrections=[]
    previous_mappings={r['entity_id']:r for _,r in store.records('security_mapping') if r['status']=='active'}
    def amended(row):return any(x in catalog[row['announcement_id']][0]['announcementTitle'] for x in ('修订','更新','更正后'))
    groups=defaultdict(list)
    for r in parsed:
        if r['identity_admission']=='supported':groups[(r['entity_id'],r['publication_date'],r['report_year'])].append(r)
    ambiguous={r['source_key'] for group in groups.values() if len(group)>1 and not any(amended(r) for r in group) for r in group}
    rows=sorted(parsed,key=lambda r:(r['publication_date'],r['report_year'],amended(r),r['announcement_id']))
    with store.transaction():
        for row in rows:
            if row['identity_admission']!='supported':unresolved.append(row);continue
            if row['source_key'] in ambiguous:
                unresolved.append({**row,'unresolved_reasons':['same_day_same_period_without_explicit_revision_order']});continue
            if row['publication_date']>'2026-06-30':continue
            metadata,catalog_key=catalog[row['announcement_id']]
            localdate=datetime.fromtimestamp(metadata['announcementTime']/1000,timezone(timedelta(hours=8))).date().isoformat()
            if localdate!=row['publication_date']:
                unresolved.append({**row,'unresolved_reasons':['metadata_and_document_date_disagree']});continue
            eid=row['entity_id'];old=latest[eid]
            disclosed=row['publication_date']+'T15:59:59.999999Z'
            known=max(disclosed,old['temporal']['known_from'])
            pdoc=provenance(row['source_key'],'cninfo_disclosure',disclosed,'announcement_id='+row['announcement_id']+';PDF-legal-name-page='+str(row['legal_name_page'])+';report-year='+str(row['report_year']))
            pmeta=provenance(catalog_key,'cninfo_disclosure',disclosed,'announcement_id='+row['announcement_id']+';fields=announcementTime,adjunctUrl;current_secName_not_used')
            # Retain original dated issuer identity, not all previous annual reports.
            identity=items[eid]['seed'];baseknown='2023-08-31T15:59:59.999999Z' if identity['source_key'].startswith('csi500') else '2023-08-30T15:59:59.999999Z'
            pid=provenance(identity['source_key'],'fund_disclosure',baseknown,'page='+str(identity['page'])+';stock='+identity['symbol'])
            p=merged(pid,pdoc,pmeta)
            e=make_entity(eid,row['legal_name'],p,'listed',aliases=deepcopy(old['aliases']),description='Issuer full legal name and dated security code corroborated by the annual summary. Report year '+str(row['report_year'])+'. Historical delisting eligibility remains separately unresolved.'+(' Reported principal activities: '+'; '.join(row['reported_activities'])+'.' if row['reported_activities'] else ' Principal activities not confidently extracted from this summary.'))
            e['temporal']['known_from']=known
            if row['industry']:e['profile']['industry']=row['industry']
            if row['reported_activities']:e['business_scope']={'description':'Disclosed principal activities for report year '+str(row['report_year'])+': '+'; '.join(row['reported_activities'])}
            if old['canonical_name']!=row['legal_name'] and old['canonical_name'] not in {a['name'] for a in e['aliases']}:
                e['aliases'].append({'name':old['canonical_name'],'language':'zh','alias_type':'former'})
            e['supersedes_record_id']=old['record_id'];e['record_id']=record_id('entity',e)
            store.append('entity',e);latest[eid]=e
            if row['symbol']=='689009' and not mapping_corrections:
                pages=read(BASE/'source_cache'/(row['source_key']+'.pages.json'))
                if '中国存托凭证' in clean('\n'.join(pages)):
                    oldmap=previous_mappings[eid];retired=deepcopy(oldmap);now=utc_now()
                    retired.update(status='inactive',recorded_at=now,snapshot_version=RELEASE,supersedes_record_id=oldmap['record_id'],provenance=merged(p,oldmap['provenance']))
                    retired['temporal'].update(known_from=known,available_at=now)
                    retired['record_id']=record_id('security_mapping',retired);store.append('security_mapping',retired)
                    mappings(store,eid,p,[('689009','XSHG','CNY','depositary_receipt','depositary_underlying','Chinese-depositary-receipt')])
                    mapping_corrections.append({'symbol':'689009','source_key':row['source_key'],'known_from':known,'retired_record_id':oldmap['record_id'],'reason':'Original fund-holding mapping generalized this CDR as common stock. Annual summary explicitly identifies CDR; original release remains immutable.'})
            item=items[eid];item['legal_name_status']='resolved';item.setdefault('legal_name_resolved_known_from',known)
            if row['industry']:
                xid=stable_id('exp','cninfo-reported-industry',eid)
                exp=base_record('exposure',xid,p);exp['temporal']['known_from']=known
                exp.update(exposure_id=xid,entity_id=eid,exposure_kind='industry',driver_id='reported_industry_'+stable_id('tag','industry',row['industry'])[4:],driver_channel_id='business_model',target_channel_id='business_model',sensitivity='structural',scope={'description':'Issuer-reported industry classification for report year '+str(row['report_year'])+'; no numeric operating sensitivity or return direction.','business_segments':row['industry']})
                if eid in exp_latest:exp['supersedes_record_id']=exp_latest[eid]['record_id']
                exp['record_id']=record_id('exposure',exp);store.append('exposure',exp);exp_latest[eid]=exp
            if row['risk_warning_names']:risk.append({**row,'known_from':known,'risk_state':'adverse_observation_requires_full_transition_review','not_a_full_eligibility_screen':True})
            admissions.append({**row,'record_id':e['record_id'],'known_from':known,'catalog_source_key':catalog_key})
    store.close();write(WORK/'universe.json',universe)
    write(marker,{'admitted_profiles':len(admissions),'resolved_core_issuers':len({x['entity_id'] for x in admissions}),'admissions':admissions,'unresolved_reports':unresolved,'risk_observations':risk,'mapping_corrections':mapping_corrections,'risk_screen_complete':False})

def suppliers():
    marker=WORK/'apple_supplier_admission.json'
    if marker.exists():return
    store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    known='2024-04-23T12:00:00Z';apple=stable_id('ent','LEI','HWUPKR0MPOU8FGXBT394')
    state=store.select('entity',known_at=known);index=defaultdict(set);byid={r['entity_id']:r for r in state}
    for r in state:
        # Recycled former names can identify a different current subsidiary.
        for name in [r['canonical_name']]+[a['name'] for a in r['aliases'] if a['alias_type']!='former']:index[issuer_key(name)].add(r['entity_id'])
    candidates=read(BASE/'gleif_identity_candidates.json')
    # A Chinese legal-name bridge is admitted only after that name's disclosure.
    bridge=defaultdict(list)
    for c in candidates:
        g=c['row'];legal=issuer_key(g['Entity.LegalName'])
        if len(index[legal])==1:
            current_names=[value for field,value in g.items() if value and (field=='Entity.LegalName' or ('EntityName.' in field and field.rsplit('.',1)[-1].isdigit() and g.get(field+'.type')!='PREVIOUS_LEGAL_NAME'))]
            for name in current_names:bridge[issuer_key(name)].append((next(iter(index[legal])),g['LEI']))
    witness=provenance('apple_list_publication_witness_20240422','cls',known,'dated-article;FY2023-list-publication-witness-only')
    admitted=[];aux=[]
    with store.transaction():
        for row in read(OUT/'apple_suppliers_parsed.json'):
            pd=provenance('apple_supplier_2023','issuer_disclosure',known,'PDF-page='+str(row['page'])+';supplier='+row['name'])
            p=merged(pd,witness);key=issuer_key(row['name']);matches=index.get(key,set());method='exact_historical_name'
            if len(matches)!=1:
                bridged={eid for eid,lei in bridge.get(key,[])}
                if len(bridged)==1:
                    eid=next(iter(bridged));lei=next(lei for candidate,lei in bridge[key] if candidate==eid)
                    p=merged(p,provenance('gleif_lei_20231231','gleif','2023-12-31T23:59:59.999999Z','LEI='+lei),byid[eid]['provenance']);matches={eid};method='exact_legal_name_and_LEI_alias_bridge'
            if len(matches)==1:
                eid=next(iter(matches));p=merged(p,byid[eid]['provenance'])
            else:
                eid=stable_id('ent','apple-disclosed-supplier-organization',row['name']);method='disclosed_organization_legal_identity_unresolved'
                e=make_entity(eid,row['name'],p,description='Supplier organization named by Apple for FY2023. Exact registered legal counterparty, listing status, parentage and same-brand links remain unresolved; this is an auxiliary node, not an additional core company.')
                store.append('entity',e);aux.append(eid)
            rid=stable_id('rel','apple-supplier-list',[eid,apple])
            r=base_record('relationship',rid,p)
            r.update(relationship_id=rid,source_entity_id=eid,target_entity_id=apple,relationship_type='supplier_of',scope={'description':'Named supplier for Apple FY2023 materials, manufacturing or assembly. Latest retained observation, not proof of continuous service in subsequent years. Specific component, legal purchasing affiliate, contract dates and concentration unknown. The list aggregate 98% share is not an individual supplier weight; omission cannot establish termination.','geographies':row['manufacturing_geographies'],'products':['Apple-related materials, manufacturing and assembly']})
            r['record_id']=record_id('relationship',r);store.append('relationship',r)
            admitted.append({**row,'entity_id':eid,'relationship_id':rid,'record_id':r['record_id'],'identity_resolution':method})
    store.close();write(marker,{'supplier_rows':len(admitted),'auxiliary_nodes':len(aux),'admissions':admitted,'observation_fiscal_year':2023,'known_from':known,'later_refresh_unresolved':True})

def mappings(store,eid,p,rows,valid_from=None):
    for symbol,mic,currency,typ,role,label in rows:
        sid=stable_id('sec','disclosed-security-class',[eid,mic,label]);mid=stable_id('map','issuer-security',[eid,sid])
        m=base_record('security_mapping',mid,p,valid_from)
        m.update(mapping_id=mid,entity_id=eid,security_id=sid,symbol=symbol,exchange_mic=mic,currency=currency,security_type=typ,mapping_role=role)
        m['record_id']=record_id('security_mapping',m);store.append('security_mapping',m)

def markets():
    marker=WORK/'market_admission.json'
    if marker.exists():return
    store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT);before=Counter(k for k,r in store.records())
    latest={r['entity_id']:r for _,r in store.records('entity')}
    with store.transaction():
        for lei,key,sec_key,disclosed,symbol,segments,loc in [
          ('HWUPKR0MPOU8FGXBT394','apple_2023_10k','sec_apple_submissions','2023-11-03T23:59:59.999999Z','AAPL',['Americas','Europe','Greater China','Japan','Rest of Asia Pacific'],'PDF-pages=1,18,29,54'),
          ('INR2EJN1ERAN0W5ZP974','msft_2023_10k','sec_msft_submissions','2023-07-27T23:59:59.999999Z','MSFT',['Productivity and Business Processes','Intelligent Cloud','More Personal Computing'],'cover-common-stock;Segment-Results;Item-7A-Foreign-Currencies')]:
            eid=stable_id('ent','LEI',lei);old=latest[eid]
            p=merged(old['provenance'],provenance(key,'issuer_disclosure',disclosed,loc),provenance(sec_key,'sec_edgar',disclosed,'filings.recent;form=10-K;filingDate='+disclosed[:10]+';current-root-fields-not-used'))
            e=deepcopy(old);now=utc_now();e.update(recorded_at=now,snapshot_version=RELEASE,supersedes_record_id=old['record_id'],provenance=p,listing_status='listed',entity_type='listed_company')
            e['temporal']['available_at']=now;e['profile']['business_segments']=segments;e['profile']['provenance']=p
            e['profile']['description']={'text':'Historical 2023 Form 10-K legal issuer, registered common stock and reportable segments. '+('Segments are geographic management segments, not inferred revenue weights.' if symbol=='AAPL' else 'Operating segment categories, not inferred legal subsidiaries.'),'provenance':p}
            e['record_id']=record_id('entity',e);store.append('entity',e)
            mappings(store,eid,p,[(symbol,'XNAS','USD','common_stock','issuer','ordinary-common-stock')])
            # Qualitative exchange-rate exposure only. Hedging and offsetting costs
            # preclude an unsupported signed net sensitivity.
            for target in ('revenue','cost'):
                xid=stable_id('exp','10k-fx-risk',[eid,target]);r=base_record('exposure',xid,p)
                r.update(exposure_id=xid,entity_id=eid,exposure_kind='macro',driver_id='foreign_exchange_against_usd',driver_channel_id='fx_rate',target_channel_id=target,sensitivity='unknown',scope={'description':'2023 Form 10-K explicitly reports non-USD currency exposure in '+target+'. Hedges, pricing responses and currency composition can offset effects; no numeric weight or net sign assigned.'})
                r['record_id']=record_id('exposure',r);store.append('exposure',r)
        known='2024-04-09T15:59:59.999999Z'
        p=provenance('bilibil_2023_report','hkex_disclosure',known,'PDF-pages=1,28-29,71,172,175-176')
        bili=stable_id('ent','hkex-registered-issuer','Bilibili Inc.');tencent=stable_id('ent','hkex-named-counterparty','Shenzhen Tencent Computer Systems Company Limited')
        for eid,name,listed,description in [(bili,'Bilibili Inc.','listed','Cayman issuer; HK Class Z ordinary shares and Nasdaq ADS are separate securities. Weighted voting rights do not establish a shareholder voting percentage.'),(tencent,'Shenzhen Tencent Computer Systems Company Limited','unknown','Legal signatory for itself and on behalf of the disclosed Tencent Computer Group. This entity is distinct from Tencent Holdings; no equity or voting control percentage inferred.')]:
            e=make_entity(eid,name,p,listed,description=description);store.append('entity',e)
        mappings(store,bili,p,[('9626','XHKG','HKD','common_stock','issuer','Class-Z-ordinary'),('BILI','XNAS','USD','depositary_receipt','depositary_underlying','American-depositary-shares')])
        for term,start,end,prov in [('2022-2024','2022-10-03','2025-01-01',p),('2025-2027','2025-01-01','2028-01-01',provenance('bilibili_tencent_renewal_20241114','hkex_disclosure','2024-11-14T15:59:59.999999Z','PDF-pages=1-5;payment-and-cloud-services-contract-terms'))]:
            for typ,service in [('cloud_provider_to','cloud and technical services'),('supplier_of','digital payment processing')]:
                rid=stable_id('rel','bilibili-tencent-contract',[term,service]);r=base_record('relationship',rid,prov,{'precision':'date','value':start});r['temporal']['valid_to']={'precision':'date','value':end}
                r.update(relationship_id=rid,source_entity_id=tencent,target_entity_id=bili,relationship_type=typ,scope={'description':'Contract term '+term+' for '+service+'. Tencent Computer signs for itself and the defined group. Separate underlying service agreements determine actual delivery; annual transaction caps are not realized spending. Expiry is the stated term boundary, not a claim all business ties cease.','business_segments':[service]})
                r['record_id']=record_id('relationship',r);store.append('relationship',r)
    after=Counter(k for k,r in store.records());store.close()
    write(marker,{'admitted_counts':dict(after-before),'contract_terms':'Separate stable IDs for separate signed contract terms; future-dated renewal does not suppress current term.','risk_eligibility':'unresolved'})

def main():
    parser=argparse.ArgumentParser();parser.add_argument('step',choices=['init','profiles','suppliers','markets']);args=parser.parse_args()
    globals()[args.step]()

if __name__=='__main__':main()
