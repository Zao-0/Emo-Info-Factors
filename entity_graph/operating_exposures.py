"""Admit explicitly stated revenue activities and named raw-material costs.

No industry-to-economics inference, guessed quantitative sensitivity, or named
customer inference. Each statement is pinned to its original annual-summary page.
"""
import re
import shutil
from collections import defaultdict, Counter
from .production import *
from .store import load_bundle
from .expansion import merged

PREVIOUS=BASE/'releases/02a-2024q1-2026q2-v4'
OUT=BASE/'expansion_v5'

def init():
    WORK.mkdir(exist_ok=True)
    if (WORK/'graph.sqlite').exists():return
    store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    with store.transaction():
        for k,r in load_bundle(PREVIOUS/'records.jsonl'):
            if k!='snapshot':store.append(k,r)
    store.close()
    for name in ('universe.json','field_history_ingestion.json','accounting_consolidation_coverage.json',
                 'cninfo_admission.json','apple_supplier_admission.json','market_admission.json',
                 'shareholder_admission.json'):
        shutil.copy2(PREVIOUS/name,WORK/name)
    write(WORK/'parent_release.json',{'release_id':PREVIOUS.name,'records_sha256':read(PREVIOUS/'manifest.json')['records_sha256']})

def activity_statements(pages):
    """Only explicit issuer-subject principal activity + real selling/service.

    Exclude incomplete page-spanning statements and prospective plans. Do not
    strip a subsidiary prefix to reinterpret the subsidiary as the issuer.
    """
    rows=[]
    for page,text in enumerate(pages,1):
        compact=re.sub(r'\s+','',text)
        for match in re.finditer(r'(?<![子营属母该其限份])(?:本公司|公司)(?:主要从事|主营业务(?:为|是)|主要业务(?:为|是))([^。；]{4,180})[。；]',compact):
            value=match[1]
            if not any(x in value for x in ('销售','经营','提供','服务')):continue
            if any(x in value for x in ('拟','未来','预计','将','原为','不再','已停止','业务介绍如下','的主要业务公司')):continue
            # An explicit completed noun phrase is essential at a page boundary.
            if value.endswith(('、',',','，','及','和','与','为','包括','的')):continue
            if '公司' in value:continue
            rows.append({'page':page,'activity':value,'text':match[0],'rule':'issuer_explicit_principal_activity'})
    return list({x['activity']:x for x in rows}.values())

def raw_material_statements(pages):
    rows=[]
    commodities={'大豆':'soybeans','棕榈油':'palm_oil','铜':'copper','铝':'aluminium',
                 '天然气':'natural_gas','原油':'crude_oil','铁矿石':'iron_ore','焦炭':'coke',
                 '煤炭':'coal','棉花':'cotton','天然橡胶':'natural_rubber','纸浆':'pulp'}
    for page,text in enumerate(pages,1):
        compact=re.sub(r'\s+','',text)
        for match in re.finditer(r'(?<![子营属母该其限份])(?:本公司|公司)(?:的)?主要原材料(?:包括|为|是|有)?([^。；]{2,150})[。；]',compact):
            value=match[1]
            # Exact noun-list prefix only; later words may describe output prices.
            nouns=re.split(r'[，,。的]|价格|成本',value)[0]
            for token in re.split(r'[、和及]',nouns):
                if token in commodities:
                    rows.append({'page':page,'commodity':token,'driver':commodities[token],
                                 'text':match[0],'rule':'issuer_named_primary_raw_material'})
    return list({x['driver']:x for x in rows}.values())

def admit():
    marker=WORK/'operating_exposure_admission.json'
    if marker.exists():return
    store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    admissions=read(WORK/'cninfo_admission.json')['admissions']
    out=[];latest={};screened=[]
    # Existing admission order is already public-date/revision ordered.
    with store.transaction():
        for report in admissions:
            pages=read(BASE/'source_cache'/(report['source_key']+'.pages.json'))
            activities=activity_statements(pages);materials=raw_material_statements(pages)
            screened.append({'entity_id':report['entity_id'],'source_key':report['source_key'],
                             'report_year':report['report_year'],'known_from':report['known_from'],
                             'activity_statements':len(activities),'named_input_statements':len(materials),
                             'coverage':'explicit_pattern_subset; no match is not evidence of absence'})
            observations=[]
            if activities:
                observations.append(('revenue_driver','disclosed_principal_activities',activities,
                                     'business_model','revenue','structural'))
            for row in materials:
                observations.append(('input_commodity',row['driver'],[row],'commodity_pricing','cost','unknown'))
            for kind,driver,statements,channel,target,sensitivity in observations:
                eid=report['entity_id'];xid=stable_id('exp','cninfo-operating-exposure',[eid,kind,driver])
                profile=store.get_record(report['record_id'])[1]
                p=merged(profile['provenance'],provenance(report['source_key'],'cninfo_disclosure',report['publication_date']+'T15:59:59.999999Z',
                         'PDF-pages='+','.join(str(x['page']) for x in statements)+';explicit-issuer-operating-statement;report-year='+str(report['report_year'])))
                r=base_record('exposure',xid,p);r['temporal']['known_from']=report['known_from']
                description=('Issuer explicitly reports principal revenue-generating activities; no customer identity, revenue weights, price elasticity or return direction inferred. ' if kind=='revenue_driver' else 'Issuer explicitly names a primary purchased raw material. Hedges, pass-through and product mix are unresolved; no net cost sensitivity or supplier identity inferred. ')
                r.update(exposure_id=xid,entity_id=eid,exposure_kind=kind,driver_id=driver,
                         driver_channel_id=channel,target_channel_id=target,sensitivity=sensitivity,
                         scope={'description':description+'Reporting year '+str(report['report_year'])+'. Latest disclosed observation; omission in a later report is not termination.',
                                'business_segments':[x['activity'] for x in statements]} if kind=='revenue_driver' else
                               {'description':description+'Reporting year '+str(report['report_year'])+'. Latest disclosed observation; omission is not termination.',
                                'products':[x['commodity'] for x in statements]})
                if xid in latest:r['supersedes_record_id']=latest[xid]
                r['record_id']=record_id('exposure',r);store.append('exposure',r);latest[xid]=r['record_id']
                out.append({'record_id':r['record_id'],'entity_id':eid,'exposure_id':xid,'source_key':report['source_key'],
                            'known_from':r['temporal']['known_from'],'kind':kind,'report_year':report['report_year'],'statements':statements})
    store.close()
    write(marker,{'admitted_records':len(out),'unique_exposures':len(latest),
                  'core_entities':len({r['entity_id'] for r in out}),'by_kind':dict(Counter(r['kind'] for r in out)),
                  'admissions':out,'screened_reports':screened,'complete_exposure_review':False})
    print({'admitted_records':len(out),'unique_exposures':len(latest),'entities':len({r['entity_id'] for r in out})},flush=True)

if __name__=='__main__':
    init();admit()
