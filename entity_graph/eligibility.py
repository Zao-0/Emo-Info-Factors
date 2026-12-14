"""Dated exchange-risk evidence, distinct from legal-entity lifecycle status."""
from datetime import datetime, timezone, timedelta
from .production import *
from .expansion import merged
from .cninfo_parse import clean

OUT=BASE/'expansion_v5'
# Original PDFs reviewed in full; exact strings below are mandatory assertions.
REVIEWED=[
 ('1220091680','002092','other_risk_warning','impose','2024-05-21','实施其他风险警示的起始日：2024年5月21日',2),
 ('1223572345','002092','other_risk_warning','revoke','2025-05-20','撤销其他风险警示的起始日：2025年5月20日',1),
 ('1224874140','600079','other_risk_warning','impose','2025-12-16','实施风险警示的起始日：2025年12月16日',1),
 ('1224672367','603517','other_risk_warning','impose','2025-09-23','实施风险警示的起始日：2025年9月23日',1),
 ('1225239125','300212','delisting_risk_warning','impose','2026-04-30','实施退市风险警示及其他风险警示的起始日：2026年4月30日',2),
 ('1225239125','300212','other_risk_warning','impose','2026-04-30','实施退市风险警示及其他风险警示的起始日：2026年4月30日',2),
 ('1225266560','600745','delisting_risk_warning','impose','2026-05-06','实施退市风险警示的起始日：2026年5月6日',2),
 ('1225266560','600745','other_risk_warning','impose','2026-05-06','2026年5月6日起实施退市风险警示及叠加其他风险警示',2),
 ('1223629355','600705','delisted','impose','2025-05-27','公司股票终止上市暨摘牌日期为2025年5月27日',1),
]

def risk_state(events,known_at,valid_at=None,mode='public_information_replay'):
    from schema_validation.validate import instant
    if mode not in ('public_information_replay','operational_replay'):raise ValueError('Unknown replay mode')
    cutoff=instant(known_at);valid=instant(valid_at or known_at).astimezone(timezone(timedelta(hours=8))).date().isoformat()
    visible=[r for r in events if instant(r['known_from'])<=cutoff and r['effective_from']<=valid
             and (mode!='operational_replay' or instant(r['available_at'])<=cutoff)]
    current={}
    for row in sorted(visible,key=lambda r:(r['effective_from'],r['known_from'],r['event_id'])):current[row['risk_kind']]=row
    adverse=[r for r in current.values() if r['action']=='impose']
    return {'eligibility':'excluded_documented_adverse_state' if adverse else 'pending_verification',
            'current_adverse_events':adverse,'visible_events':visible,
            'coverage':'Partial evidence only; revoked warning does not establish full eligibility; effective dates have Asia/Shanghai day precision.'}

def main():
    marker=WORK/'eligibility_evidence.json'
    if marker.exists():return
    downloads={r['announcementId']:r for r in read(OUT/'risk_downloads.json')}
    u={x['seed'].get('symbol'):x for x in read(WORK/'universe.json')['entities'] if x['seed']['source_key'].startswith('csi')}
    store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT);events=[];mapping=[]
    for aid,code,kind,action,date,witness,page in REVIEWED:
        row=downloads[aid];pages=read(BASE/'source_cache'/(row['source_key']+'.pages.json'))
        assert row['download_status']=='retained' and row['secCode']==code
        assert clean(witness) in clean(pages[page-1]),(aid,page,witness)
        # Full legal name must be source-attested, not a current directory label.
        name=u[code]['seed']['name'];front=clean(''.join(pages[:2]))
        assert code in front and name in front,(aid,'issuer identity')
        pub=row['adjunctUrl'].split('/')[1]
        assert datetime.fromtimestamp(row['announcementTime']/1000,timezone(timedelta(hours=8))).date().isoformat()==pub
        known=pub+'T15:59:59.999999Z';now=utc_now()
        p=merged(provenance(row['source_key'],'cninfo_disclosure',known,'PDF-page='+str(page)+';dated-stock-status-change'),
                 provenance(row['catalog_source_key'],'cninfo_disclosure',known,'announcement_id='+aid+';publication-metadata'))
        event={'event_id':stable_id('elig','official-risk-transition',[aid,kind]),'entity_id':u[code]['entity_id'],
               'symbol':code,'risk_kind':kind,'action':action,'effective_from':date,'effective_to':None,
               'effective_precision':'date','effective_timezone':'Asia/Shanghai','known_from':known,'available_at':now,
               'source_key':row['source_key'],'provenance':p,'source_page':page,'reviewed_source_text':witness,
               'record_category':'eligibility_evidence_sidecar_not_rc1_graph_kind'}
        events.append(event)
        if kind=='delisted':
            old=next(r for _,r in store.records('security_mapping') if r['entity_id']==event['entity_id'] and r['exchange_mic']=='XSHG')
            updated=deepcopy(old);updated.update(recorded_at=now,snapshot_version=RELEASE,supersedes_record_id=old['record_id'],provenance=merged(old['provenance'],p))
            updated['temporal'].update(known_from=known,available_at=now,valid_to={'precision':'date','value':date})
            updated['record_id']=record_id('security_mapping',updated)
            with store.transaction():store.append('security_mapping',updated)
            mapping.append({'record_id':updated['record_id'],'event_id':event['event_id'],'entity_id':event['entity_id'],
                            'symbol':code,'valid_to':date,'known_from':known,'meaning':'Exchange-specific mapping expires; legal entity remains active. Economic boundary retains disclosed date precision.'})
    store.close()
    # Observed annual-cover ST names are weaker observations, not onset dates.
    for row in read(WORK/'cninfo_admission.json')['risk_observations']:
        events.append({'event_id':stable_id('elig','annual-cover-risk-observation',row['source_key']),
                       'entity_id':row['entity_id'],'symbol':row['symbol'],'risk_kind':'other_risk_warning','action':'impose',
                       'effective_from':row['known_from'][:10],'effective_to':None,'effective_precision':'date',
                       'effective_timezone':'Asia/Shanghai','known_from':row['known_from'],'available_at':utc_now(),
                       'source_key':row['source_key'],'record_category':'annual_cover_observation_not_onset',
                       'provenance':provenance(row['source_key'],'cninfo_disclosure',row['known_from'],'annual-cover-ST-observation')})
    results=read(OUT/'eligibility_collection.json')['results']
    catalogs=[{'entity_id':r['entity_id'],'symbol':r['symbol'],'state':'category_catalog_count_closed' if r['catalog_complete'] else 'category_catalog_incomplete',
               'source_keys':r['source_keys'],'result_count':len(r['announcements']),'coverage_boundary':r['coverage_limit'],
               'period':r['period'],'category_definition_source':r['category_definition_source']} for r in results]
    report={'generated_at':utc_now(),'events':sorted(events,key=lambda x:(x['known_from'],x['effective_from'])),
            'mapping_expirations':mapping,'catalogs':catalogs,'complete_eligibility_screen':False,
            'catalog_counts':{'issuers_attempted':len(results),'count_closed':sum(r['catalog_complete'] for r in results),'adverse_announcements':sum(len(r['announcements']) for r in results)},
            'unresolved':['No complete historical baseline or long-suspension/bankruptcy screen.','Category coverage is not proof all adverse filings were classified in these categories.','Follow-up reminder and pending delisting proposal are retained sources, not duplicate transitions.']}
    write(marker,report);print({'events':len(events),'mapping_expirations':len(mapping),'catalog_counts':report['catalog_counts']},flush=True)

if __name__=='__main__':main()
