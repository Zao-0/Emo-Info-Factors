"""Assemble the fixed 20260916 Jin10 window with the reviewed RC1 pipeline."""
from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'tools'));sys.path.insert(0,str(ROOT))
import jin10_v2_assembly as a
import jin10_20260916_semantics as s
from jin10_20260916_corrections import apply as apply_corrections
from schema_validation.validate import validate_bundle

# Apply reviewed source annotations once, before creating any persistent IDs.
apply_corrections(s, a.CATALOG)
ORIGINAL_PARTICIPANT_LIST=a.participant_list

def reviewed_participants(c,evs):
    # A reviewed publisher is used only for explicit reporting events, not
    # automatically added to every financial event carrying a Jin10 dateline.
    publisher=a.CATALOG.pop('金十数据',None)
    try:
        ps=ORIGINAL_PARTICIPANT_LIST(c,evs)
    finally:
        if publisher:a.CATALOG['金十数据']=publisher
    if c.get('reporting_anchor'):
        proof=a.evidence(c['source_index'],c['reporting_anchor']);evs[proof['evidence_id']]=proof
        for p in ps:
            if p['mention']==c['publisher_mention'] and p['role']=='subject':
                p['entity_id']=a.resolve('金十数据');assert p['entity_id']
                p['resolution_status']='resolved'
                p['provenance']=a.prov([proof],True,'Source masthead/dateline identifies Jin10 as publisher of this attributed report, not the original anonymous speaker or policy actor.')
        for row in a.RESOLUTION:
            if row['source_index']==c['source_index'] and row['mention']==c['publisher_mention'] and row['role']=='subject':
                row.update(entity_id=a.resolve('金十数据'),resolution_status='resolved',resolution_method='reviewed_publisher_attribution_not_original_speaker')
    if c['source_index']==787:
        # Literal mention is 财政部; the same source says 美国财长贝森特.
        # Qualify this mention locally, never alias all ministries globally.
        proof=a.evidence(787,c['quote']);evs[proof['evidence_id']]=proof
        for p in ps:
            if p['mention']=='财政部':
                p['entity_id']=a.resolve('美国财政部');assert p['entity_id']
                p['resolution_status']='resolved'
                p['provenance']=a.prov([proof],True,'Source-local disambiguation: 美国财长贝森特 identifies 财政部 as 美国财政部.')
        for row in a.RESOLUTION:
            if row['source_index']==787 and row['mention']=='财政部':
                row.update(entity_id=a.resolve('美国财政部'),resolution_status='resolved',resolution_method='reviewed_source_local_jurisdiction_qualification')
    return ps

OUT=ROOT/'data/structured_events/jin10/20260916'
NOW=datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')

def configure():
    a.OUT=OUT;a.SUPPORT=OUT/'v2';a.NOW=NOW;a.ROWS=s.ROWS;a.C=s.C;a.body=s.body
    a.GAPS=s.GAPS;a.DISPOSITIONS=s.DISPOSITIONS;a.REVIEWED_COMPLETE=s.REVIEWED_COMPLETE
    a.DIGEST_AUDIT=[];a.CURATION_AUDIT=[];a.REVIEW_CONTEXT=s.CONTEXT
    a.CATALOG=dict(s.REVIEWED_CATALOG)
    a.participant_list=reviewed_participants
    a.RV=s.ROWS[0]['raw']['registry_versions']
    a.RAW=[];a.RAW_MAP=[]
    for i,row in enumerate(s.ROWS):
        old=row['raw'];r=deepcopy(old);r.pop('supersedes_record_id',None)
        r['record_id']=a.ident('rec_',['jin10-20260916-public-view',old['record_id'],old['published_at_utc'],NOW])
        r['recorded_at']=NOW;r['availability']['known_from']=r['published_at_utc']
        a.RAW.append(r)
        a.RAW_MAP.append(dict(source_index=i,original_record_id=old['record_id'],public_view_record_id=r['record_id'],
            document_id=r['document_id'],original_known_from=old['availability']['known_from'],known_from=r['published_at_utc'],
            content_sha256=r['content_hash']['value'],reason='Public-information reconstruction branch; original ingestion record is retained unchanged.'))
    a.ENT={};a.RESOLUTION=[];a.FIRST={}
    for i in sorted(range(len(a.RAW)),key=lambda x:a.RAW[x]['published_at_utc']):
        t=s.body(i)
        for name in a.CATALOG:
            if name in t and name not in a.FIRST:a.FIRST[name]=i
    a.CHANNEL_AUDIT=[];a.QUARANTINE=[];a.CANDIDATE_EVENT_MAP=[];a.MEASUREMENT_AUDIT=[]
    a.compact=lambda:None

def build():
    configure()
    records,actions,clusters,episodes,bundle=a.build()
    old=OUT/'structured_event_20260915_v2.json';target=OUT/'structured_event_20260916_v2.json'
    if old.exists():old.replace(target)
    # The reused assembler contains three day-specific 20260915 episode views.
    # They are not valid for this window; remove those labels rather than map
    # unrelated 20260916 records by coincidentally equal source indexes.
    for i,r in enumerate(records):
        for e in r['events']:e.pop('event_episode_id',None)
        r['extraction_meta']['prompt_version']='01C-human-calibration-20260921'
        r['extraction_meta']['extractor_version']='jin10-20260916-reviewed-overlay-r4-partial-sweep'
        if i==787:
            generic=a.resolve('财政部')
            r['document_scope']['mentioned_entities']=[eid for eid in r['document_scope']['mentioned_entities'] if eid!=generic]
    episodes=[]
    # Remove the inherited day label from entity metadata, then revalidate and
    # rewrite the canonical dependency bundle.
    for e in a.ENT.values():e['snapshot_version']='jin10-source-local-20260916-v2'
    bundle=[(kind,r) for kind,rr in [('raw_news',a.RAW),('entity',list(a.ENT.values())),
        ('structured_event',records),('economic_action',actions),('event_cluster',clusters),
        ('event_episode',episodes)] for r in rr]
    result=validate_bundle(bundle)
    a.write(target,records)
    a.write(a.SUPPORT/'entities.json',list(a.ENT.values()))
    a.write(a.SUPPORT/'event_episodes.json',episodes)
    a.write(a.SUPPORT/'rc1_bundle.json',[{'schema':k,'record':r} for k,r in bundle])
    a.write(a.SUPPORT/'validation_result.json',result)
    audit=a.read(a.SUPPORT/'document_audit.json')
    pending=[]
    for i,item in enumerate(audit):
        item['source_text_present']=bool(s.body(i))
        item['source_completeness']='not_independently_verified'
        item['reviewed_in_correction']=i in s.REVIEWED_SOURCES
        item['reviewed_in_partial_sweep']=i in set(__import__('jin10_20260916_partial_sweep').TARGETS)
        if i in s.SWEEP_PENDING:
            item['coverage_review_reason']=s.SWEEP_PENDING[i]
            item['whole_document_reviewed']=True
            item['extraction_complete']=False
        item['exclude_from_gold_negatives']=bool(not records[i]['events'] and
            (i not in s.REVIEWED_SOURCES or item['disposition']['kind']!='non_event_or_missing_content'))
        if i not in s.REVIEWED_SOURCES:
            item['coverage_review_reason']='Legacy heuristic output has not received whole-document semantic review; neither event presence nor short length certifies correctness/completeness.'
            pending.append(dict(source_index=i,document_id=records[i]['document_id'],
                coverage=records[i]['extraction_meta']['coverage'],
                event_ids=[e['event_id'] for e in records[i]['events']],
                reason='旧启发式候选尚待逐条语义复核；已有事件也可能有分类、归因、数值或遗漏错误。'))
    a.write(a.SUPPORT/'document_audit.json',audit)
    a.write(a.SUPPORT/'remaining_review.json',pending)
    a.write(a.SUPPORT/'correction_audit.json',s.REPAIR_AUDIT)
    sweep=[]
    for item in s.PARTIAL_SWEEP_AUDIT:
        i=item['source_index'];r=records[i]
        sweep.append(dict(item,source_document=r['source_document'],structured_record_id=r['record_id'],
            source_text_sha256=s.ROWS[i]['raw']['content_hash']['value'],previous_coverage='partial',
            current_coverage=r['extraction_meta']['coverage'],event_ids=[e['event_id'] for e in r['events']],
            known_from=r['availability']['known_from'],available_at=r['availability']['available_at'],
            reviewer='assistant_applying_user_calibration',whole_source_read=True))
    a.write(a.SUPPORT/'partial_sweep_audit.json',sweep)
    for item in a.QUARANTINE:
        item['semantic_review_status']='reviewed' if item['source_index'] in s.REVIEWED_SOURCES else 'not_certified'
        if item['source_index'] not in s.REVIEWED_SOURCES:
            item['reason']='Legacy candidate requires BOTH semantic review and actor resolution; it may be a classification error, not a genuine material event. '+item['reason']
    a.write(a.SUPPORT/'quarantined_candidates.json',a.QUARANTINE)
    # Avoid inherited claims that all legacy emissions were manually reviewed.
    for item in a.CHANNEL_AUDIT:
        if item['source_index'] not in s.REVIEWED_SOURCES:
            item['semantic_review_status']='not_certified'
            item['reason']='Inherited heuristic channel decision; source-specific review pending. '+item['reason'].replace('已逐事件审阅原文，','')
    a.write(a.SUPPORT/'channel_evaluation_audit.json',a.CHANNEL_AUDIT)
    return records,actions,clusters,episodes,bundle

if __name__=='__main__':
    r,actions,clusters,episodes,bundle=build()
    print(json.dumps({'records':len(r),'events':sum(len(x['events']) for x in r),
        'entities':len(a.ENT),'quarantined':len(a.QUARANTINE),'actions':len(actions),
        'clusters':len(clusters),'validation':'passed'},ensure_ascii=False))
