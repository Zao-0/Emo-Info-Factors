"""Source-grounded production admission. Unknown coverage never implies absence.

Issuer seeds and PIT eligibility are separate ledgers. This module does not
turn index membership into evidence that an issuer passed a delisting screen.
"""
from collections import defaultdict, Counter
from copy import deepcopy
import json
from pathlib import Path
import os

from .contract import VERSION, CONTRACT_ROOT
from .holdings import BASE, issuer_key
from .gleif_extract import zipped_rows, names
from .store import GraphStore, stable_id, record_id, utc_now, encoded, CORE_KINDS

REG = {k:'1.0.0-rc1' for k in ('vocabulary','event_taxonomy','sources','semantic_channels','economic_directions','relationship_types','linkage_methods','taxonomy_channel_mappings')}
REG['sources']=VERSION
RELEASE=os.environ.get('FINLM_02A_RELEASE','02a-2024q1-2026q2-v13')
WORK=BASE/os.environ.get('FINLM_02A_WORK','production_work_v18')


def read(path):return json.loads(Path(path).read_text(encoding='utf8'))
def write(path,obj):
    Path(path).parent.mkdir(parents=True,exist_ok=True)
    Path(path).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf8')


def provenance(key, source_id, known, locator):
    receipt=read(BASE/'source_cache'/(key+'.receipt.json'))
    return {'source_type':'enriched','external_sources':[{'source_id':source_id,'reference':receipt['url']+'#'+locator,'source_version':'sha256:'+receipt['sha256'],'known_from':known,'retrieved_at':receipt['retrieved_at']}]}


def base_record(kind, identity, p, valid_from=None):
    now=utc_now()
    r={'schema_version':VERSION,'recorded_at':now,'registry_versions':deepcopy(REG),'provenance':deepcopy(p),'evidence':[],
       'temporal':{'valid_from':valid_from,'valid_to':None,'known_from':max(x['known_from'] for x in p['external_sources']),'available_at':now}}
    if kind!='exposure':r.update(snapshot_version=RELEASE,status='active')
    return r


def make_entity(eid,name,p,listed='unknown',industry=None,description=None,aliases=None):
    r=base_record('entity',eid,p)
    r.update(entity_id=eid,canonical_name=name,entity_type='listed_company' if listed=='listed' else 'organization',aliases=aliases or [],listing_status=listed,parent_entity_ids=[],business_scope={'description':'Business scope unresolved unless explicitly described in profile.'},
             profile={'description':{'text':description or 'Legal entity identity attested by the cited historical source. Unreported business fields are unknown.','provenance':deepcopy(p)},'provenance':deepcopy(p)})
    if industry:r['profile']['industry']=[industry]
    r['record_id']=record_id('entity',r)
    return r


def make_gleif(row,key,known,eid=None):
    eid=eid or stable_id('ent','LEI',row['LEI'])
    p=provenance(key,'gleif',known,'LEI='+row['LEI'])
    aliases=[]
    for field,name in row.items():
        if not name or 'EntityName.' not in field or not field.rsplit('.',1)[-1].isdigit():continue
        if name!=row['Entity.LegalName'] and name not in {a['name'] for a in aliases}:
            typ=row.get(field+'.type','')
            alias_type='former' if typ=='PREVIOUS_LEGAL_NAME' else 'trade' if typ=='TRADING_OR_OPERATING_NAME' else 'legal'
            language=row.get(field+'.xmllang') or 'und'
            aliases.append({'name':name,'language':language,'alias_type':alias_type})
    desc=f"GLEIF legal identity {row['LEI']}; legal jurisdiction {row.get('Entity.LegalJurisdiction') or 'unknown'}; legal-address country {row.get('Entity.LegalAddress.Country') or 'unknown'}. Registration status {row.get('Registration.RegistrationStatus') or 'unknown'} is an LEI registration status, not a stock-exchange risk status. Ownership, voting rights, industry and operating exposure are unknown unless separately sourced."
    r=make_entity(eid,row['Entity.LegalName'],p,description=desc,aliases=aliases)
    r['status']='active' if row.get('Entity.EntityStatus')=='ACTIVE' else 'inactive'
    r['record_id']=record_id('entity',r)
    return r


def select_universe():
    """Selection is explicitly retrospective, authored in 2026; no survivor filter."""
    seeds=read(BASE/'holdings_seeds.json'); candidates=read(BASE/'gleif_identity_candidates.json')
    exact=defaultdict(list)
    for c in candidates:
        for k in c['exact_keys']:exact[k].append(c['row'])
    cn=[r for r in seeds if r['source_key']=='csi300_2023h1']+[r for r in seeds if r['source_key']=='csi500_2023h1'][:350]
    result=[];seen=set()
    for row in cn:
        # The authority is the issuer named for a dated security in an immutable
        # report, not the ticker as a global identifier. No fuzzy LEI merge.
        token=['2023-06-30',row['source_key'],row['symbol'],row['name']]
        eid=stable_id('ent','dated-disclosed-issuer',token)
        result.append({'entity_id':eid,'category':'shenzhen_shanghai_hong_kong_issuers','seed':row,'identity_authority':'dated_disclosed_security_issuer','legal_name_status':'unresolved','risk_eligibility':'pending_verification','lei':None})
    world=sorted([r for r in seeds if r['source_key']=='ishares_2023'],key=lambda r:-r['value_usd_thousands'])
    for market,limit,category in [('US',500,'other_us_issuers'),('OTHER',200,'other_market_issuers')]:
        count=0
        for row in world:
            if row['market']!=market:continue
            matches=exact[issuer_key(row['name'])]
            if len(matches)!=1:continue
            g=matches[0];lei=g['LEI']
            if g.get('Entity.EntityStatus')!='ACTIVE':continue
            if lei in seen:continue
            seen.add(lei);eid=stable_id('ent','LEI',lei)
            result.append({'entity_id':eid,'category':category,'seed':row,'identity_authority':'LEI','legal_name_status':'resolved','risk_eligibility':'pending_verification','lei':lei,'gleif_row':g})
            count+=1
            if count>=limit:break
        if market=='US' and count<limit:
            for row in [r for r in seeds if r['source_key']=='spy_2023']:
                matches=exact[issuer_key(row['name'])]
                if len(matches)!=1:continue
                g=matches[0];lei=g['LEI']
                if g.get('Entity.EntityStatus')!='ACTIVE':continue
                if lei in seen:continue
                seen.add(lei)
                result.append({'entity_id':stable_id('ent','LEI',lei),'category':category,'seed':row,'identity_authority':'LEI','legal_name_status':'resolved','risk_eligibility':'pending_verification','lei':lei,'gleif_row':g})
                count+=1
                if count>=limit:break
    # Mainland limited-liability names are legal entities, but "民营" does not
    # establish exchange listing status. They remain key-private CANDIDATES.
    private=read(BASE/'source_cache/acfic_500_2023.rows.json')[3:]
    for row_number,row in enumerate(private,4):
        if not row[1].endswith('有限公司') or '股份有限公司' in row[1] or row[1] in ('腾讯控股有限公司',):continue
        matches=exact[issuer_key(row[1])]
        g=matches[0] if len(matches)==1 else None
        lei=g['LEI'] if g else None
        if lei and lei in seen:continue
        if lei:seen.add(lei)
        eid=stable_id('ent','LEI',lei) if lei else stable_id('ent','acfic2023-legal-name',row[1])
        result.append({'entity_id':eid,'category':'unlisted_key_companies','seed':{'source_key':'acfic_500_2023','name':row[1],'industry':row[3],'rank':int(row[0]),'row_number':row_number,'province':row[2]},'identity_authority':'LEI' if lei else 'dated_official_legal_name','legal_name_status':'resolved','risk_eligibility':'listing_status_unresolved','lei':lei,'gleif_row':g})
        if sum(x['category']=='unlisted_key_companies' for x in result)>=150:break
    return result


def admit_baseline(store, universe):
    admitted=[]
    with store.transaction():
        for item in universe:
            eid=item['entity_id'];seed=item['seed'];key=seed['source_key']
            if key.startswith('csi'):
                known='2023-08-31T15:59:59.999999Z' if key.startswith('csi500') else '2023-08-30T15:59:59.999999Z'
                p=provenance(key,'fund_disclosure',known,'page='+str(seed['page'])+';stock='+seed['symbol'])
                e=make_entity(eid,seed['name'],p,'listed',description='Issuer named in the fund equity schedule as of 2023-06-30. The cited source provides the security code and abbreviated issuer name; full registered legal name, ultimate control, operating exposures and historical delisting eligibility remain unresolved.')
                e['aliases']=[{'name':seed['name'],'language':'zh','alias_type':'abbreviation'}]
                e['record_id']=record_id('entity',e)
                store.append('entity',e);admitted.append(e)
                m=base_record('security_mapping',eid,p,{'precision':'date','value':'2023-06-30'})
                mic='XSHG' if seed['symbol'].startswith('6') else 'XSHE'
                sid=stable_id('sec','dated-security-identity',[eid,'2023-06-30','ordinary_A_share'])
                m.update(mapping_id=stable_id('map','issuer-security',[eid,sid]),entity_id=eid,security_id=sid,symbol=seed['symbol'],exchange_mic=mic,currency='CNY',security_type='common_stock',mapping_role='issuer')
                m['record_id']=record_id('security_mapping',m);store.append('security_mapping',m)
            elif key=='acfic_500_2023':
                p=provenance(key,'acfic_official','2023-09-12T15:59:59.999999Z','sheet=Sheet1;row='+str(seed['row_number']))
                e=make_entity(eid,seed['name'],p,industry=seed['industry'],description='Named legal enterprise in the All-China Federation of Industry and Commerce 2023 ranking based on 2022 revenue. The reported industry is retained. 民营 does not establish unlisted status, equity fractions, voting rights or actual controller.')
                store.append('entity',e);admitted.append(e)
                exp=base_record('exposure',eid,p)
                exp.update(exposure_id=stable_id('exp','reported-industry',[eid,seed['industry']]),entity_id=eid,exposure_kind='industry',driver_id='acfic_industry_'+stable_id('tag','industry',seed['industry'])[4:],driver_channel_id='business_model',target_channel_id='business_model',sensitivity='structural',scope={'description':'Reported industry classification only; no numeric sensitivity or return direction is asserted.','business_segments':[seed['industry']]})
                exp['record_id']=record_id('exposure',exp);store.append('exposure',exp)
            else:
                e=make_gleif(item['gleif_row'],'gleif_lei_20231231','2023-12-31T23:59:59.999999Z',eid)
                store.append('entity',e);admitted.append(e)
    return admitted


def main():
    work=WORK;work.mkdir(exist_ok=True)
    path=work/'graph.sqlite'
    if path.exists():raise RuntimeError('Production build already exists: resume history or choose a new release, never overwrite.')
    universe=select_universe()
    write(work/'universe.json',{'selection_authored_at':utc_now(),'selection_mode':'retrospective_scope_not_a_historical_tradable_universe','planned_allocation':{'shenzhen_shanghai_hong_kong_issuers':650,'other_us_issuers':500,'other_market_issuers':200,'unlisted_key_companies':150},'entities':universe})
    store=GraphStore(path,CONTRACT_ROOT)
    admit_baseline(store,universe)
    print('admitted',Counter(k for k,r in store.records()),'scope',Counter(x['category'] for x in universe),flush=True)
    store.close()


if __name__=='__main__':main()
