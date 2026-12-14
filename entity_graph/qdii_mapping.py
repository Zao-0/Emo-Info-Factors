"""Closed-table historical security mapping; never join on current tickers."""
from collections import defaultdict,Counter
from decimal import Decimal
from copy import deepcopy
import shutil
import re
from .production import BASE,WORK,RELEASE,CONTRACT_ROOT,read,write,provenance,base_record
from .expansion import merged
from .canonical_audit import legal_key
from .store import GraphStore,load_bundle,stable_id,record_id,utc_now

OUT=BASE/'mapping_v7'
PREVIOUS=BASE/'releases/02a-2024q1-2026q2-v6'

def compact(value):return re.sub(r'\s+','',value or '')

def parse_table(data):
    rows=[];continuations=0;share_classes=0
    for raw in data['rows']:
        cells=raw['cells']
        if compact(cells[0])=='序号':continue
        if cells[0] is None:
            # Same-page merged issuer cells above another complete security row.
            if not rows or raw['page']!=rows[-1]['pages'][-1] or cells[1:3]!=[None,None]:
                raise ValueError('Unresolved vertically merged issuer cells')
            cells=rows[-1]['cells'][:3]+[compact(c) for c in cells[3:]]
            rows.append({'cells':cells,'pages':[raw['page']]});share_classes+=1
        elif not compact(cells[0]):
            # Empty string is a physical continuation across a page boundary.
            if not rows or raw['page']!=rows[-1]['pages'][-1]+1:raise ValueError('Unresolved page continuation')
            previous=rows[-1]
            previous['cells']=[a+compact(b) for a,b in zip(previous['cells'],cells)]
            previous['pages'].append(raw['page']);continuations+=1
        else:
            if not compact(cells[0]).isdigit():raise ValueError('Unexpected table rank')
            rows.append({'cells':[compact(c) for c in cells],'pages':[raw['page']]})
    result=[]
    for row in rows:
        c=row['cells'];symbol=re.fullmatch(r'([A-Z0-9/]+)(UW|UQ|UN|UF)',c[3])
        markets={'纳斯达克证券交易所':'XNAS','纽约证券交易所':'XNYS','CboeBZX交易所':None}
        if not symbol or c[4] not in markets or c[5]!='美国':
            raise ValueError('Unresolved security/exchange/country cells: '+str(row))
        mic=markets[c[4]]
        if symbol[2] not in {'XNAS':('UW','UQ'),'XNYS':('UN',),None:('UF',)}[mic]:raise ValueError('Vendor suffix disagrees with explicit exchange')
        if not re.fullmatch(r'[\d,]+\.\d{2}',c[7]) or not re.fullmatch(r'[\d,]+',c[6]):raise ValueError('Truncated financial cells')
        result.append({'rank':int(c[0]),'issuer_name':c[1],'issuer_name_zh':c[2],'source_security_code':c[3],
                       'symbol':symbol[1],'exchange_mic':mic,'shares':int(c[6].replace(',','')),
                       'fair_value_cny':c[7].replace(',',''),'pages':row['pages'],'raw_cells':c})
    ranks={r['rank'] for r in result}
    assert ranks==set(range(1,500))
    assert len({(r['symbol'],r['exchange_mic']) for r in result})==len(result)
    total=sum(Decimal(r['fair_value_cny']) for r in result)
    currency=data['currency_tables'][-1]
    assert compact(currency[1][1])=='美元折合人民币'
    asset=next(r for r in currency if compact(r[0])=='交易性金融资产')
    assert asset[2:6]==['-']*4 and Decimal(asset[1].replace(',',''))==total==Decimal(asset[6].replace(',',''))
    assert total==Decimal('376331638.47')
    return result,{'rows':len(result),'issuer_ranks':len(ranks),'cross_page_continuations':continuations,
                   'additional_share_class_rows':share_classes,'holdings_total_cny':str(total),
                   'currency':'USD','currency_basis':'Complete positive equity schedule reconciles exactly to USD-denominated trading assets; all other foreign currency columns are nil. CNY is the reporting currency, not the security currency.','currency_page':37}

def resolve_names(rows):
    universe=read(PREVIOUS/'universe.json')['entities'];core={r['entity_id'] for r in universe}
    index=defaultdict(dict)
    # Restrict evidence to identities publicly known by the admission boundary.
    for kind,r in load_bundle(PREVIOUS/'records.jsonl'):
        if kind!='entity' or r['entity_id'] not in core or r['temporal']['known_from']>'2023-12-31T23:59:59.999999Z':continue
        names=[r['canonical_name']]+[a['name'] for a in r['aliases'] if a['alias_type']=='legal']
        for name in names:
            key=legal_key(name)
            if r['entity_id'] not in index[key]:index[key][r['entity_id']]=r
    resolved=[];unresolved=[]
    for row in rows:
        if row['exchange_mic'] is None:
            unresolved.append({**row,'reason':'historical_MIC_unresolved','candidates':[]});continue
        hits=index[legal_key(row['issuer_name'])]
        if len(hits)==1:
            eid,record=next(iter(hits.items()))
            resolved.append({**row,'entity_id':eid,'identity_record_id':record['record_id'],'identity_known_from':record['temporal']['known_from']})
        else:unresolved.append({**row,'reason':'ambiguous_legal_identity' if hits else 'no_exact_contemporaneous_legal_name','candidates':list(hits)})
    return resolved,unresolved

def main():
    rows,audit=parse_table(read(OUT/'qdii_tables.json'))
    resolved,unresolved=resolve_names(rows)
    write(OUT/'qdii_mapping_review.json',{'table_audit':audit,'resolved':resolved,'unresolved':unresolved})
    print({'table':audit,'exact_matched_securities':len(resolved),'core_issuers':len({r['entity_id'] for r in resolved}),
           'unresolved':len(unresolved)},flush=True)

def admit():
    if RELEASE==PREVIOUS.name or WORK.name!='production_work_v11':raise RuntimeError('Explicit fresh release/work required')
    if (WORK/'graph.sqlite').exists():raise RuntimeError('Refusing to overwrite working graph')
    main();review=read(OUT/'qdii_mapping_review.json')
    originals=list(load_bundle(PREVIOUS/'records.jsonl'))
    by_record={r['record_id']:r for k,r in originals}
    inactive={r['entity_id'] for k,r in originals if k=='entity' and r['status']=='inactive'}
    existing={(r['entity_id'],r['symbol'],r['exchange_mic']):r for k,r in originals if k=='security_mapping' and r['status']=='active'}
    pages=read(BASE/'source_cache/cninfo_pdf_1217730923.pages.json')
    assert '送出日期：2023年8月31日' in compact(pages[0])
    receipt=read(BASE/'source_cache/cninfo_pdf_1217730923.receipt.json')
    assert '/finalpage/2023-08-31/' in receipt['url']
    WORK.mkdir(exist_ok=True);store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    admissions=[];unresolved=deepcopy(review['unresolved']);already=[]
    with store.transaction():
        for kind,r in originals:
            if kind!='snapshot':store.append(kind,r)
        for row in review['resolved']:
            eid=row['entity_id'];identity=by_record[row['identity_record_id']]
            # Do not publish an unbounded observation where a concrete subsequent
            # venue/ticker conflict is known but its evidence chain is incomplete.
            # This is a 2026 admission decision, never a historical eligibility label.
            if (row['symbol'],row['exchange_mic']) in {('FI','XNYS'),('KMB','XNYS')}:
                unresolved.append({**row,'reason':'identified_later_venue_change_evidence_chain_incomplete',
                                   'coverage_decision_authored_at':utc_now(),'historical_eligibility_inference':False});continue
            if eid in inactive:
                unresolved.append({**row,'reason':'later_legal_entity_inactivation_requires_security_lifecycle_evidence'});continue
            key=(eid,row['symbol'],row['exchange_mic'])
            if key in existing:
                assert existing[key]['currency']=='USD' and existing[key]['mapping_role']=='issuer'
                already.append({**row,'existing_record_id':existing[key]['record_id']});continue
            p=merged(identity['provenance'],provenance('cninfo_pdf_1217730923','cninfo_disclosure','2023-08-31T15:59:59.999999Z',
                     'PDF-pages='+','.join(map(str,row['pages']))+';holding-rank='+str(row['rank'])+';security='+row['source_security_code']+';currency-reconciliation-page=37;publication-page=1'))
            sid=stable_id('sec','dated-qdii-equity-security',[eid,'2023-06-30',row['symbol'],row['exchange_mic']])
            mid=stable_id('map','issuer-security',[eid,sid])
            r=base_record('security_mapping',mid,p)
            r['temporal']['known_from']=max(r['temporal']['known_from'],identity['temporal']['known_from'])
            # The holding date is an observation, not an IPO or contract start.
            r.update(mapping_id=mid,entity_id=eid,security_id=sid,symbol=row['symbol'],exchange_mic=row['exchange_mic'],
                     currency='USD',security_type='common_stock',mapping_role='issuer')
            r['record_id']=record_id('security_mapping',r);store.append('security_mapping',r)
            admissions.append({**row,'record_id':r['record_id'],'mapping_id':mid,'security_id':sid,'known_from':r['temporal']['known_from'],
                               'holding_observation_date':'2023-06-30','publication_date':'2023-08-31',
                               'symbol_convention':'Report local-market symbol with venue suffix removed; slash class notation retained verbatim'})
    store.close()
    # Carry source-admission ledgers, not old snapshot/QA/completeness outputs.
    names=('universe.json','field_history_ingestion.json','accounting_consolidation_coverage.json','cninfo_admission.json',
           'apple_supplier_admission.json','market_admission.json','shareholder_admission.json','operating_exposure_admission.json','eligibility_evidence.json',
           'canonical_identity_resolutions.json')
    for name in names:shutil.copy2(PREVIOUS/name,WORK/name)
    write(WORK/'parent_release.json',{'release_id':PREVIOUS.name,'records_sha256':read(PREVIOUS/'manifest.json')['records_sha256'],
                                    'preservation':'All parent factual records byte-identical; append-only dated security mappings'})
    write(WORK/'qdii_mapping_admission.json',{'source_key':'cninfo_pdf_1217730923','admitted_records':len(admissions),
          'new_core_issuers':len({r['entity_id'] for r in admissions}),'table_audit':review['table_audit'],
          'publication_evidence':'Original fund report cover explicitly says sent/published 2023-08-31, matching original CNINFO dated publication path; reporting date 2023-06-30 is not public knowledge time. Later prospectus cross-reference is corroboration only and not an admission dependency.',
          'admissions':admissions,'already_mapped':already,'unresolved':unresolved,
          'coverage':'One dated official full-equity holdings schedule, not an eligibility pass or continuous listing-history review',
          'prepared_at':utc_now()})
    print({'admitted_mappings':len(admissions),'new_core_issuers':len({r['entity_id'] for r in admissions}),'unresolved_rows':len(unresolved)},flush=True)

if __name__=='__main__':
    import sys
    admit() if '--admit' in sys.argv else main()
