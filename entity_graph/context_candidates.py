"""Typed, PIT-filtered context supplement. Candidate links are never RC1 edges.

Rules are retrospective research methods, not historical production decisions.
No score is a calibrated probability and missing evidence is not a negative fact.
"""
from collections import defaultdict, Counter
from copy import deepcopy
from pathlib import Path
import hashlib, json, re, os

from .production import BASE, read, write
from .store import encoded, utc_now, stable_id, load_bundle
from schema_validation.validate import instant

PARENT = BASE/'releases/02a-2024q1-2026q2-v11'
OUT = BASE/os.environ.get('FINLM_02A_CONTEXT','gap_fill_20261026_v2')
VERSION = 'context-candidates-v2'

# Product-specific tokens only; broad industry codes cannot produce supplier edges.
ACTIVITY_RULES = {
    'lithium_resources': r'锂矿|锂盐|碳酸锂|氢氧化锂',
    'battery_materials': r'正极材料|负极材料|电池隔膜|锂电池电解液',
    'battery_cells': r'(?:动力电池|锂离子电池|锂电池)(?!(?:的)?(?:材料|隔膜|电解液|设备|正极|负极|制造设备))',
    'vehicle_manufacture': r'(?:汽车整车|整车|新能源汽车|电动汽车)(?:的)?(?:设计|研发|开发|生产|制造|、|和|及|销售)',
    'semiconductor_equipment': r'半导体.{0,5}设备|集成电路专用设备',
    'wafer_fabrication': r'(?:晶圆代工|晶圆制造|集成电路制造)(?!行业|设备|工艺|企业|商|领域|客户)',
    'chip_packaging': r'(?:集成电路封装|芯片封装|封装测试)(?!设备|材料|工艺|行业|企业)',
    'chip_design': r'(?:集成电路设计|芯片设计)(?!软件|设备|工具|服务平台)',
    'photovoltaics': r'光伏|太阳能电池',
    'electricity_generation': r'发电|电力生产',
    'coal_production': r'煤炭.{0,16}(?:开采|生产|销售)|煤矿',
    'steel_production': r'钢铁|钢材|炼钢',
    'copper_production': r'铜.{0,8}(?:冶炼|加工|生产)|铜矿',
    'pharmaceuticals': r'药品|医药|药物',
    'medical_devices': r'医疗器械|医疗设备',
    'software_services': r'软件|信息技术服务',
    'telecom_equipment': r'通信设备|通讯设备|网络设备',
    'banking': r'商业银行业务|吸收.{0,5}存款|发放.{0,10}贷款',
    'insurance': r'保险',
    'real_estate': r'房地产',
    'alcoholic_beverages': r'白酒|啤酒|葡萄酒',
    'paper_production': r'造纸|纸制品',
}
SUPPLY_RULES = [
    ('lithium_resources', 'battery_materials', 'lithium_to_materials'),
    ('battery_materials', 'battery_cells', 'materials_to_cells'),
    ('battery_cells', 'vehicle_manufacture', 'cells_to_vehicles'),
    ('semiconductor_equipment', 'wafer_fabrication', 'equipment_to_fabs'),
    ('wafer_fabrication', 'chip_packaging', 'fabrication_to_packaging'),
]

def compact(s): return re.sub(r'\s+', '', s or '')

def digest(path):
    with Path(path).open('rb') as f: return hashlib.file_digest(f, 'sha256').hexdigest()

def source(key, locator):
    r=read(BASE/'source_cache'/(key+'.receipt.json'))
    return {'source_key':key, 'url':r['url'], 'sha256':r['sha256'],
            'retrieved_at':r['retrieved_at'], 'locator':locator}

def observation(eid, kind, value, known, now, sources, dependencies=(), period=None, **extra):
    identity=[eid,kind,value,known,period,sources,list(dependencies)]
    return {'observation_id':stable_id('obs',VERSION,identity), 'schema_version':VERSION,
            'entity_id':eid,'kind':kind,'value':value,'evidence_status':'source_observation',
            'temporal':{'known_from':known,'available_at':now,'recorded_at':now,
                        'valid_from':None,'valid_to':None},
            'observation_period':period,'sources':sources,'dependency_record_ids':list(dependencies),
            'continuity':'latest_visible_disclosure_not_proven_continuous_state',**extra}

def hk_rows(text):
    """Only bounded issuer stock-summary rows, never shareholder text."""
    c=compact(text); rows=[]
    start=c.find('公司股票简况')
    if start>=0:
        block=c[start:]
        ends=[block.find(s) for s in ('联系人','公司存托凭证','股票种类股票上市交易所上市日期') if block.find(s)>0]
        block=block[:min(ends)] if ends else block[:650]
        if '股票代码' not in block or not ('A股' in block or '人民币普通股' in block):return []
        pat=r'H股(?:[（(](港币柜台|人民币柜台)[）)])?香港(?:联合交易所有限公司|联合交易所|联交所)(?:主板)?([^0-9]{0,48})(\d{3,5})(?!\d)'
        for m in re.finditer(pat,block):
            rows.append({'symbol':m[3].zfill(5),'share_class':'H_share','exchange_mic':'XHKG',
                         'currency':{'港币柜台':'HKD','人民币柜台':'CNY'}.get(m[1]),
                         'reported_short_name':m[2].strip('-—'),'text':m[0]})
    # A/H-specific header forms: both code and venue must appear on this page.
    if not rows and ('香港联合交易所' in c or '香港联交所' in c):
        for p in [r'股票代码A股[：:](\d{6})H股[：:](\d{3,5})(?!\d)',
                  r'股票代码(\d{6})[（(]A股[）)](\d{3,5})[（(]H股[）)]']:
            m=re.search(p,c)
            if m:rows.append({'symbol':m[2].zfill(5),'share_class':'H_share','exchange_mic':'XHKG',
                              'currency':None,'reported_short_name':None,'text':m[0], 'a_symbol':m[1]})
    return rows

def office_rows(text):
    # Preserve role: directors' contact offices are not promoted to headquarters.
    lines=[compact(x) for x in text.splitlines() if compact(x)]
    out=[]
    for i,line in enumerate(lines):
        if not line.startswith('办公地址'):continue
        val=line[len('办公地址'):].strip('：:')
        j=i+1
        while j<len(lines) and len(val)<260:
            if re.match(r'电话|传真|电子信箱|电子邮箱|邮政编码|联系方式|网址|联系人',lines[j]):break
            val+=lines[j];j+=1
        if 6<=len(val)<=260 and re.search(r'省|市|区|路|街|大道|大厦',val):out.append(val)
    return list(dict.fromkeys(out))

def visible(rows, known_at, mode='public_information_replay'):
    if mode not in ('public_information_replay','operational_replay'):raise ValueError('Unknown replay mode')
    cutoff=instant(known_at)
    return [r for r in rows if instant(r['temporal']['known_from'])<=cutoff and
            (mode=='public_information_replay' or instant(r['temporal']['available_at'])<=cutoff)]

def latest_context(rows, known_at, mode='public_information_replay'):
    """Latest observed disclosure per entity/type/source family; retain tied observations.

    Later full-year reports take precedence over a later correction of an old year.
    Geography field-history revisions form a single family per entity.
    """
    groups=defaultdict(list)
    for r in visible(rows,known_at,mode):
        family=r.get('family',r['kind'])
        groups[(r['entity_id'],r['kind'],family)].append(r)
    result=[]
    for group in groups.values():
        def order(r):return (r.get('report_year') or 0,r['temporal']['known_from'])
        last=max(map(order,group));result.extend(r for r in group if order(r)==last)
    return result

def memberships(rows):
    output=[]
    for r in rows:
        if r['kind']=='industry_classification':
            label=r['value'];label=re.sub(r'^[A-Z]{1,2}\d{0,2}','',label).strip('“”"')
            if label in {'综合','制造业','战略性新兴产业','国家重点扶持的战略性新兴产业'}:continue
            output.append({'entity_id':r['entity_id'],'group':'reported_industry:'+label,
                           'basis_observation_id':r['observation_id'],'specificity':'broad_sector'})
        elif r['kind']=='principal_activity':
            # Product applications are customer industries, not the issuer's output.
            activity=re.split(r'(?:产品)?(?:主要)?用于|(?:并)?(?:主要)?应用于|产品应用涵盖|主要客户|客户包括',r['value'],maxsplit=1)[0]
            for group,pattern in ACTIVITY_RULES.items():
                # Reject customer/application industries and incompatible product roles.
                if group=='vehicle_manufacture' and any(x in activity for x in ('零部件','汽车部件','汽车零件','燃料电池汽车')):continue
                if group=='wafer_fabrication' and any(x in activity for x in ('设备','为半导体制造商','制造行业')):continue
                if group=='chip_packaging' and any(x in activity for x in ('封装设备','封装测试设备')):continue
                if re.search(pattern,activity):
                    output.append({'entity_id':r['entity_id'],'group':group,
                                   'basis_observation_id':r['observation_id'],'specificity':'activity_token'})
    return output

def regional_context(rows):
    result=[]
    for r in rows:
        region=None
        if r['kind']=='headquarters_address':
            v=r['value'];region={k:v.get(k) or None for k in ('Country','Region','City')}
        elif r['kind']=='disclosed_contact_office':
            m=re.search(r'(?:北京市|上海市|天津市|重庆市|香港|澳门|[\u4e00-\u9fff]{2,8}省|[\u4e00-\u9fff]{2,8}自治区)',r['value'].removeprefix('中华人民共和国').removeprefix('中国'))
            city=re.search(r'(?:^|省|自治区)([\u4e00-\u9fff]{2,8}市)',r['value'].removeprefix('中国'))
            if m or city:region={'reported_region':m[0] if m else None,'reported_city':city[1] if city else None}
        elif r['kind']=='supplier_manufacturing_geography':region={'reported_geographies':r['value']}
        elif r['kind']=='important_operating_site':
            region={k:r['value'].get(v) for k,v in [('Country','country'),('Region','region'),('City','city')]}
        if region:
            result.append({'entity_id':r['entity_id'],'region':region,'location_role':r['kind'],
                'basis_observation_id':r['observation_id'],'interpretation':'potential_local_policy_and_operating_context',
                'government_relationship_strength':None,'state_ownership_percentage':None,
                'government_control_inferred':False})
    return result

def candidates(rows, known_at, mode='public_information_replay', per_entity_limit=5):
    """Bounded deterministic candidate samples; ID ordering has no economic meaning."""
    rows=latest_context(rows,known_at,mode); by_id={r['observation_id']:r for r in rows}
    groups=defaultdict(lambda:defaultdict(set))
    for m in memberships(rows):groups[m['group']][m['entity_id']].add(m['basis_observation_id'])
    out={}
    def add(a,b,kind,rule,ga,gb):
        if a==b:return
        deps=sorted(groups[ga][a]|groups[gb][b]); evidence=[by_id[x] for x in deps]
        key=(kind,a,b,rule)
        out[key]={'candidate_id':stable_id('cand',VERSION,key),'schema_version':VERSION,
            'kind':kind,'source_entity_id':a,'target_entity_id':b,'rule_id':rule,
            'evidence_status':'hypothesis_only','dependency_observation_ids':deps,
            'temporal':{'known_from':max(r['temporal']['known_from'] for r in evidence),
                        'available_at':max(r['temporal']['available_at'] for r in evidence),
                        'valid_from':None,'valid_to':None},
            'probability':None,'strength':None,'direct_relationship_confirmed':False,
            'assumptions':['Product/geographic overlap, procurement fit and actual transactions remain unverified.',
                           'A subsidiary-inclusive report does not prove direct issuer operations.'],
            'selection':'first_5_entity_ids_per_group_not_a_strength_ranking'}
    for group,people in sorted(groups.items()):
        ids=sorted(people)
        # Each source gets at most N peers, canonical unordered endpoints deduplicate.
        for a in ids:
            for b in [x for x in ids if x!=a][:per_entity_limit]:
                lo,hi=sorted((a,b));add(lo,hi,'possible_competitor','same_group:'+group,group,group)
    for upstream,downstream,rule in SUPPLY_RULES:
        for a in sorted(groups[upstream]):
            for b in [x for x in sorted(groups[downstream]) if x!=a][:per_entity_limit]:
                add(a,b,'possible_upstream',rule,upstream,downstream)
    return sorted(out.values(),key=lambda r:r['candidate_id'])

def build():
    if (OUT/'manifest.json').exists():raise RuntimeError('Frozen context supplement already exists')
    OUT.mkdir(exist_ok=True); now=utc_now(); observations=[]; unresolved=[]
    parent=list(load_bundle(PARENT/'records.jsonl')); by_record={r['record_id']:r for k,r in parent}
    universe=read(PARENT/'universe.json')['entities'];core={r['entity_id'] for r in universe}
    earliest={}
    for k,r in parent:
        if k=='entity' and (r['entity_id'] not in earliest or r['temporal']['known_from']<earliest[r['entity_id']]['temporal']['known_from']):earliest[r['entity_id']]=r
    # Source-backed, already-admitted industry and principal-activity observations.
    for k,r in parent:
        if k!='exposure' or r['entity_id'] not in core or r['exposure_kind'] not in ('industry','revenue_driver'):continue
        kind='industry_classification' if r['exposure_kind']=='industry' else 'principal_activity'
        for value in r['scope'].get('business_segments',[]):
            sources=[{'url':x['reference'],'sha256':x['source_version'][7:],'retrieved_at':x['retrieved_at'],
                      'locator':'parent_record:'+r['record_id']} for x in r['provenance'].get('external_sources',[])]
            year=re.search(r'(?:Reporting year |report year |Fiscal )(202\d)',r['scope']['description'])
            observations.append(observation(r['entity_id'],kind,value,r['temporal']['known_from'],now,sources,[r['record_id']],
                report_year=int(year[1]) if year else None,family=r['driver_id'],reporting_scope=r['scope']['description']))
    # Original annual-summary stock tables and contact-office observations.
    for a in read(PARENT/'cninfo_admission.json')['admissions']:
        if a['record_id'] not in by_record:
            unresolved.append({'source_key':a['source_key'],'reason':'parent_identity_reference_not_present'});continue
        pages=read(BASE/'source_cache'/(a['source_key']+'.pages.json'))
        for i,p in enumerate(pages[:6],1):
            src=[source(a['source_key'],f'PDF page {i}')]
            for value in hk_rows(p):
                if value.get('a_symbol',a['symbol'])!=a['symbol']:continue
                observations.append(observation(a['entity_id'],'historical_hk_security_reference',value,a['known_from'],now,src,[a['record_id']],
                    report_year=a['report_year'],family=value['symbol'],
                    admission_status='currency_unresolved' if value['currency'] is None else 'fields_observed_lifecycle_review_pending',
                    legal_name=a['legal_name'],mainland_symbol=a['symbol'],publication_date=a['publication_date']))
            for value in office_rows(p):
                observations.append(observation(a['entity_id'],'disclosed_contact_office',value,a['known_from'],now,src,[a['record_id']],
                    report_year=a['report_year'],legal_name=a['legal_name'],
                    government_tie='unresolved',headquarters_inference=False,importance='unresolved'))
    # GLEIF actual headquarters address (not legal address); apply retained old/new chains.
    prefix='/lei:LEIData/lei:LEIRecords/lei:LEIRecord/lei:Entity/lei:HeadquartersAddress/lei:'
    fields={s:'Entity.HeadquartersAddress.'+s for s in ['FirstAddressLine','City','Region','Country','PostalCode']}
    for item in universe:
        if not item.get('gleif_row'):continue
        eid=item['entity_id'];identity=earliest[eid];g=item['gleif_row']
        state={s:g.get(f,'') for s,f in fields.items()};lei=item['lei']
        base=source('gleif_lei_20231231','LEI='+lei+'; Entity.HeadquartersAddress')
        if not state['Country']:continue
        floor=max(identity['temporal']['known_from'],'2023-12-31T23:59:59.999999Z')
        observations.append(observation(eid,'headquarters_address',deepcopy(state),floor,now,[base],[identity['record_id']],period='2023-12-31',
            government_tie='unresolved',importance='headquarters',family='gleif_headquarters'))
        hp=BASE/'production_work_v3/field_history'/(lei+'.json')
        if not hp.exists():
            unresolved.append({'entity_id':eid,'reason':'headquarters_field_history_unavailable'});continue
        history=read(hp);groups=defaultdict(list)
        for event in history.get('events',[]):
            a=event['attributes'];f=a['field']
            if f.startswith(prefix) and f[len(prefix):] in fields:groups[a['date'][:10]].append(event)
        for date,events in sorted(groups.items()):
            changed=False;ids=[];prior=deepcopy(state);mismatch=False
            for e in sorted(events,key=lambda e:e['id']):
                a=e['attributes'];f=a['field'][len(prefix):]
                if (a['valueOld'] or '')!=(state[f] or ''):
                    unresolved.append({'entity_id':eid,'field':f,'date':date,'reason':'headquarters_old_value_mismatch','event_id':e['id']});mismatch=True;continue
                state[f]=a['valueNew'] or '';changed=True;ids.append(e['id'])
            if mismatch:
                state=prior
                break  # No mixed-day state and no later update on a broken chain.
            if not changed:continue
            src=[base]
            for key in history['source_keys']:
                doc=read(BASE/'source_cache'/(key+'.body'))
                found=set(ids)&{x['id'] for x in doc.get('data',[])}
                if found:src.append(source(key,'field-modification IDs '+','.join(sorted(found))))
            observations.append(observation(eid,'headquarters_address',deepcopy(state),max(floor,date+'T23:59:59.999999Z'),now,src,[identity['record_id']],period=date,
                government_tie='unresolved',importance='headquarters',family='gleif_headquarters',field_history_ids=ids))
    # Apple explicitly reported supplier manufacturing locations: not government ties.
    for k,r in parent:
        if k!='relationship' or not r['scope'].get('geographies') or 'Apple FY2023' not in r['scope']['description']:continue
        sources=[{'url':x['reference'],'sha256':x['source_version'][7:],'retrieved_at':x['retrieved_at'],
                  'locator':'parent_record:'+r['record_id']} for x in r['provenance']['external_sources']]
        observations.append(observation(r['source_entity_id'],'supplier_manufacturing_geography',r['scope']['geographies'],r['temporal']['known_from'],now,sources,[r['record_id']],period='Apple FY2023',
            government_tie='unresolved',importance='Apple_related_manufacturing_only'))
    # Fund classification is usable now, but an unverified publication date cannot be backdated.
    fund=source('ishares_2023','Schedule of investments; original page pinned per observation')
    for item in universe:
        seed=item['seed']
        if seed['source_key']!='ishares_2023' or not seed.get('industry'):continue
        observations.append(observation(item['entity_id'],'industry_classification',seed['industry'],max(fund['retrieved_at'],earliest[item['entity_id']]['temporal']['known_from']),now,
            [{**fund,'locator':f"PDF page {seed['page']}; {seed['quoted_row']}"}],[earliest[item['entity_id']]['record_id']],period='2023-06-30',
            family='fund_reported_classification',historical_publication_date='unresolved',report_year=2023))
    # Dated direct government evidence is a separate observation, not an inferred tie.
    intel=next((r for k,r in parent if k=='entity' and r['canonical_name'].upper()=='INTEL CORPORATION'),None)
    if intel:
        key='oregon_intel_20240320';pages=read(OUT/(key+'.pages.json'))
        assert '$115 million in January' in pages[0] and 'Hillsboro' in pages[0]
        observations.append(observation(intel['entity_id'],'government_award_announcement',
            {'government':'State of Oregon','program':'Oregon CHIPS Program','amount':115000000,'currency':'USD',
             'announcement_role':'2024-03-20 release retrospectively reports January award',
             'payment_status':'unresolved','equity_percentage':None,'control_rights':'unresolved'},
             max(intel['temporal']['known_from'],'2024-03-21T06:59:59.999999Z'),now,
             [source(key,'PDF page 1; January award paragraph')],[intel['record_id']],period='2024-01',
             no_rc1_edge_due_to_contract_gap=True))
        observations.append(observation(intel['entity_id'],'important_operating_site',
            {'country':'US','region':'US-OR','city':'Hillsboro','role':'research and manufacturing campus',
             'government_tie_basis':'separately documented Oregon CHIPS award'},
             max(intel['temporal']['known_from'],'2024-03-21T06:59:59.999999Z'),now,
             [source(key,'PDF page 1; Oregon operations and Hillsboro campus paragraphs')],[intel['record_id']],period='2024-03-20'))
    # Exact duplicates are removed; no entity merge and no synthetic canonical nodes.
    observations=list({r['observation_id']:r for r in observations}.values())
    observations.sort(key=lambda r:(r['temporal']['known_from'],r['observation_id']))
    write(OUT/'unresolved.json',unresolved)
    (OUT/'observations.jsonl').write_text(''.join(encoded(r)+'\n' for r in observations),encoding='utf8')
    quarters=read('config/entity_graph_history_2024q1_2026q2.json')['snapshot_policy']['quarters'];coverage=[]
    for q in quarters:
        cutoff=q['knowledge_cutoff'];v=latest_context(observations,cutoff);c=candidates(observations,cutoff)
        snap={'quarter':q['quarter'],'knowledge_cutoff':cutoff,'observation_ids':[r['observation_id'] for r in v],
              'memberships':memberships(v),'regional_context':regional_context(v),'candidates':c,'not_rc1_relationship_snapshot':True}
        write(OUT/'snapshots'/(q['quarter']+'.json'),snap)
        coverage.append({'quarter':q['quarter'],'observations':len(v),'core_entities':len({x['entity_id'] for x in v}&core),
                         'industry_or_activity_core':len({x['entity_id'] for x in v if x['kind'] in ('industry_classification','principal_activity')}&core),
                         'hk_reference_core':len({x['entity_id'] for x in v if x['kind']=='historical_hk_security_reference'}),
                         'regional_context_entities':len({x['entity_id'] for x in regional_context(v)}),
                         'candidate_counts':dict(Counter(x['kind'] for x in c))})
    write(OUT/'rules.json',{'version':VERSION,'authored_at':now,'activity_patterns':ACTIVITY_RULES,'supply_rules':SUPPLY_RULES,
         'rules_are_retrospective':True,'geographic_inference':'local_policy_and_operating_context_only; government_tie_strength_unknown',
         'no_rc1_registry_change':True,'method_sources':[
         {'url':'https://app.www.gov.cn/govdata/gov/202211/21/494487/article.html','publication_date':'2022-11-21','role':'Lithium resource/material/cell/application chain; web-read reference, raw TLS retrieval failed'},
         {'url':'https://sheitc.sh.gov.cn/jjyw/20201019/f836ef1df6a448f5991d96076fc9e2f0.html','publication_date':'2020-10-20','role':'Industry-chain explanation republished by Shanghai government; not a named supplier assertion'}]})
    summary={'observations':len(observations),'by_kind':dict(Counter(x['kind'] for x in observations)),
             'core_entities_with_any_observation':len({x['entity_id'] for x in observations}&core),
             'quarterly_coverage':coverage,'unresolved':len(unresolved)}
    write(OUT/'coverage.json',summary)
    files=['observations.jsonl','rules.json','coverage.json','unresolved.json','hkex_current_directory.json']+[f"snapshots/{q['quarter']}.json" for q in quarters]
    write(OUT/'manifest.json',{'product':VERSION,'built_at':now,'parent_release':PARENT.name,
        'parent_records_sha256':digest(PARENT/'records.jsonl'),'artifacts':{f:digest(OUT/f) for f in files},
        'ready_for_03_full_production':False,'candidate_edges_are_rc1_admitted':False,
        'scope':'Source observations and explicitly opted-in, bounded hypotheses; not an eligibility pass.'})
    print(json.dumps(summary,ensure_ascii=False),flush=True)

class ContextProduct:
    def __init__(self,directory=OUT):
        self.root=Path(directory);self.manifest=read(self.root/'manifest.json')
        for f,sha in self.manifest['artifacts'].items():
            if digest(self.root/f)!=sha:raise ValueError('Context artifact hash mismatch: '+f)
        self.rows=[json.loads(x) for x in (self.root/'observations.jsonl').read_text(encoding='utf8').splitlines()]

    def lookup(self,entity_id,*,known_at,mode='public_information_replay',include_hypotheses=False):
        out={'observations':[x for x in latest_context(self.rows,known_at,mode) if x['entity_id']==entity_id]}
        out['regional_context']=regional_context(out['observations'])
        if include_hypotheses:
            out['candidates']=[x for x in candidates(self.rows,known_at,mode) if entity_id in (x['source_entity_id'],x['target_entity_id'])]
        return out

if __name__=='__main__': build()
