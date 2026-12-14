"""Assemble the fixed one-day candidate set into a closed RC1 record bundle.

No network calls. No model-generated persistent IDs. Merging is restricted to
explicitly reviewed same-action keys; proximity alone is never sufficient.
"""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
from collections import Counter, defaultdict
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from schema_validation.validate import SchemaSuite, validate_bundle, canonical_hash, instant

OUT=ROOT/'data/structured_events/jin10/20260915'
from jin10_day_store import read_json, write_legacy
def read(p):return read_json(p)
def write(name,obj):write_legacy(name,json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
def ident(prefix,value):return prefix+canonical_hash(value)[:24]
ROWS=read(OUT/'input_manifest.json')
C=read(OUT/'extraction_candidates.json')
NOW=datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
VERSION=read(workspace_path('schemas/structured_event.schema.json', root=ROOT))['properties']['schema_version']['const']
RV=ROWS[0]['raw']['registry_versions']
TAX={s:(f,t) for f,types in read(workspace_path('registries/event_taxonomy_v1.json', root=ROOT))['families'].items() for t,subs in types.items() for s in subs}
SUITE=SchemaSuite()
for row in ROWS:SUITE.validate('raw_news',row['raw']);SUITE.semantic('raw_news',row['raw'])

def base(kind,key):return dict(schema_version=VERSION,record_id=ident('rec_', [kind,key,'jin10-day-test-v1']),recorded_at=NOW,registry_versions=RV)
def text(i):r=ROWS[i]['raw'];return r.get('body') or r['headline']
def pin(i):r=ROWS[i]['raw'];return dict(document_id=r['document_id'],record_id=r['record_id'])
def evidence(c,primary):
    i=c['source_index'];r=ROWS[i]['raw'];q=c['quote'];start=text(i).index(q)
    return dict(evidence_id=ident('evd_',[r['record_id'],q]),document=pin(i),
        source_role='supplied_document' if i==primary else 'external_document',
        known_from=r['availability']['known_from'],locator=dict(kind='text_span',reference='body' if r.get('body') else 'headline',start_char=start,end_char=start+len(q)),
        quote=q,content_sha256=r['content_hash']['value'])
def prov(c,primary,inferred=False):
    i=c['source_index'];ev=evidence(c,primary)
    if i==primary:
        p=dict(source_type='inferred' if inferred else 'observed',evidence_ids=[ev['evidence_id']])
        if inferred:p['method']='Source-only semantic classification of the quoted statement; no external facts.'
        return p
    r=ROWS[i]['raw']
    return dict(source_type='enriched',evidence_ids=[ev['evidence_id']],external_sources=[dict(source_id='jin10',reference=r['source_url'],source_version=r['record_id'],known_from=r['availability']['known_from'],retrieved_at=r['retrieved_at_utc'])])

# This test builds a source-local entity catalog with actual names and evidence.
# It does not impersonate a master entity database or assign securities/tickers.
# Unnamed counterparties and individuals remain unresolved mentions.
ENT={}
def entity(name,c):
    eid=ident('ent_',['jin10-source-local-v1',name])
    if eid not in ENT:
        c=min((x for x in C if name in text(x['source_index'])),key=lambda x:instant(ROWS[x['source_index']]['raw']['availability']['known_from']))
        i=c['source_index'];r=ROWS[i]['raw']
        # Anchor entity evidence to an exact literal occurrence in the raw source.
        ec={**c,'quote':name};ep=prov(ec,i);ev=evidence(ec,i)
        typ='organization'
        if name in ['中国','美国','英国','德国','韩国','日本','沙特','伊朗','乌克兰','俄罗斯','加拿大','澳大利亚','泰国','印度','尼泊尔','波兰','法国','印尼','马来西亚','委内瑞拉']:typ='region'
        elif any(x in name for x in ['央行','美联储','纽约联储','人民银行']):typ='central_bank'
        elif any(x in name for x in ['原油','黄金','白银','期金','期银','沪金','沪银','碳酸锂','天然气']):typ='commodity'
        e=base('entity',name)
        e.update(entity_id=eid,canonical_name=name,entity_type=typ,aliases=[],listing_status='unknown',parent_entity_ids=[],
            business_scope={'description':'Source-local named entity; no inferred corporate relationships.'},
            profile={'description':{'text':'原文直接出现的名称：'+name,'provenance':ep},'provenance':ep},
            temporal={'valid_from':None,'valid_to':None,**r['availability']},snapshot_version='jin10-source-local-20260915-v1',
            status='active',provenance=ep,evidence=[ev])
        ENT[eid]=e
    return eid

GROUPS=defaultdict(list)
for n,c in enumerate(C):
    assert c['taxonomy_candidate'] in TAX,c['taxonomy_candidate']
    GROUPS[c['merge_key'] or 'candidate:'+str(n)].append(c)

EVENT_RECORDS=[];ACTIONS=[];CLUSTERS=[];MERGE_AUDIT=[];DOC_EVENTS=defaultdict(list)
NUMERIC_AUDIT=[];EFFECT_AUDIT=[]
for key,cs in GROUPS.items():
    # Prefer the authoritative named statistical agency when an explicit merged
    # group includes both headline-only China flashes and detailed agency text.
    primary_c=next((c for c in cs if c['actor_mention']=='国家统计局'),cs[0])
    primary=primary_c['source_index'];raw=ROWS[primary]['raw'];indices=sorted(set(c['source_index'] for c in cs))
    sub=primary_c['taxonomy_candidate'];fam,typ=TAX[sub]
    assert all(c['taxonomy_candidate']==sub for c in cs)
    stable_key=[(ROWS[c['source_index']]['raw']['record_id'],c['quote']) for c in cs]
    eid=ident('evt_',stable_key);record=base('structured_event',stable_key)
    evs={e['evidence_id']:e for c in cs for e in [evidence(c,primary)]}
    times=[ROWS[i]['raw']['availability'] for i in indices]
    known=max((t['known_from'] for t in times),key=instant)
    # The new extraction did not exist at the historical decision cutoff.
    availability={'known_from':known,'available_at':NOW}
    scope={'description':key if primary_c['merge_key'] else primary_c['scope_description']}
    participants=[];actor=primary_c['actor_mention'];actor_id=entity(actor,primary_c)
    participants.append(dict(role='subject',mention=actor,resolution_status='resolved',entity_id=actor_id,provenance=prov(primary_c,primary)))
    related=set()
    for c in cs:
        name=c['actor_mention']
        if name!=actor and name not in related:
            # Different aliases in the same-source release are preserved instead
            # of silently declaring them equivalent legal entities.
            participants.append(dict(role='related',mention=name,resolution_status='unresolved',provenance=prov(c,primary)))
            related.add(name)
    # A named economic subject for the merged China release is explicitly present
    # in its input flashes, so effects refer to China, not the statistical agency.
    china_id=None
    if key.startswith('中国2026'):
        cc=next((c for c in cs if '中国' in text(c['source_index'])),None)
        if cc:
            china_id=entity('中国',cc)
            if actor!='中国':participants.append(dict(role='related',mention='中国',resolution_status='resolved',entity_id=china_id,provenance=prov(cc,primary)))
    observed_primary=prov(primary_c,primary)
    combined_p=deepcopy(observed_primary)
    if len(indices)>1:
        combined_p={'source_type':'enriched','evidence_ids':list(evs),'external_sources':[]}
        for i in indices:
            if i==primary:continue
            r=ROWS[i]['raw'];combined_p['external_sources'].append(dict(source_id='jin10',reference=r['source_url'],source_version=r['record_id'],known_from=r['availability']['known_from'],retrieved_at=r['retrieved_at_utc']))
    statuses={c['status'] for c in cs}
    status=primary_c['status']
    # Keep a mixed-state merge visible in review; never upgrade a proposal.
    if 'planned' in statuses:status='planned'
    certainty='uncertain' if any(c['certainty']=='uncertain' for c in cs) else primary_c['certainty']
    conditions=[dict(text=c['condition'],provenance=prov(c,primary)) for c in cs if c['condition']]
    measurements=[];ms_seen=set()
    for c in cs:
        release=[]
        for n,m in enumerate(c['measurements']):
            assert m['raw_value_text'] in c['quote'],(c['source_index'],m)
            unique=(c['source_index'],m['metric'],m['scope_label'],m['value'],m['comparison_role'])
            if unique in ms_seen:continue
            ms_seen.add(unique)
            mid=ident('msr_',[eid,unique])
            period={'kind':'unspecified','label':m['period_label']}
            if m['comparison_role']=='prior_period':period['label']='原文前值；具体参考期未另行推定'
            if m['comparison_role']=='consensus':period['label']=m['period_label']+'；原文预期'
            mm=dict(measurement_id=mid,metric=m['metric'],measurement={'status':'present','value':m['value']},
                unit=m['unit'],value_type=m['value_type'],period=period,scope={'description':m['scope_label']},
                provenance=prov(c,primary),raw_value_text=m['raw_value_text'])
            if m['metric'].endswith('_yoy'):mm['reference_period_type']='prior_year_same_period'
            if m['metric'].endswith('_mom'):mm['reference_period_type']='prior_period'
            measurements.append(mm)
            NUMERIC_AUDIT.append(dict(event_id=eid,measurement_id=mid,source_index=c['source_index'],raw_value_text=m['raw_value_text'],normalization='Explicit source number; scale/sign/unit normalized. Bound/approximate qualifiers remain in metric and raw text.'))
            if m['comparison_role']:release.append((m['comparison_role'],mm))
        actual=next((m for role,m in release if role=='actual'),None)
        if actual:
            actual['comparisons']=[]
            for role,ref in release:
                if role=='actual':continue
                diff=deepcopy(actual);diff.pop('comparisons',None);diff.pop('raw_value_text',None)
                diff['measurement_id']=ident('msr_',[actual['measurement_id'],ref['measurement_id'],'subtract'])
                diff['measurement']={'status':'present','value':round(actual['measurement']['value']-ref['measurement']['value'],12)}
                diff['unit']={'code':'percentage_point'} if actual['unit']['code']=='percent' else deepcopy(actual['unit']);diff['value_type']='absolute_change'
                diff['provenance']={'source_type':'derived','derivation':{'operation':'subtract','input_measurement_ids':[actual['measurement_id'],ref['measurement_id']],'method_version':'rc1-subtract-v1'}}
                measurements.append(diff)
                actual['comparisons'].append(dict(comparison_type=role,reference={'measurement_id':ref['measurement_id'],'value':ref['measurement']['value'],'unit':ref['unit'],'period':ref['period'],'provenance':ref['provenance']},difference={'measurement_id':diff['measurement_id'],'value':diff['measurement']['value'],'unit':diff['unit'],'difference_type':'absolute'}))
    effects=[];effect_seen=set()
    for c in cs:
        for ef in c['effects']:
            eff_scope={'description':ef.get('scope',scope['description'])}
            effect_key=(ef['channel'],ef['direction'],canonical_hash(eff_scope))
            if effect_key in effect_seen:continue
            effect_seen.add(effect_key)
            direction=ef['direction'];p=prov(c,primary)
            target_id=actor_id
            if ef.get('subject')=='中国' and china_id:target_id=china_id
            elif ef.get('subject') and ef['subject'] in text(c['source_index']):
                target_id=entity(ef['subject'],c)
                if not any(p.get('entity_id')==target_id for p in participants):
                    participants.append(dict(role='related',mention=ef['subject'],resolution_status='resolved',entity_id=target_id,provenance=prov(c,primary)))
            effect=dict(effect_id=ident('eff_',[eid,effect_key]),channel_id=ef['channel'],economic_direction=direction,
                direction_basis={'mixed':'opposing_components','unchanged':'explicit_stability','unknown':'no_direction_evidence','not_applicable':'categorical_transition'}.get(direction,'explicit_change'),
                direction_evidence_status='insufficient' if direction=='unknown' else 'supported',perspective='source',entity_id=target_id,
                scope=eff_scope,state='conditional' if conditions else 'expected' if status=='planned' else 'actual',measurement_refs=[],
                components=[{'direction':d,'scope':{'description':s},'evidence_ids':[evidence(c,primary)['evidence_id']]} for d,s in ef.get('components',[])],provenance=p)
            effects.append(effect);EFFECT_AUDIT.append({'event_id':eid,'source_index':c['source_index'],'channel':ef['channel'],'direction':direction})
    identity=dict(actor_entity_ids=[actor_id],object_entity_ids=[],event_type=typ,event_subtype=sub,scope_key=canonical_hash(scope),
        occurrence_key=('reviewed_source_action:'+key) if primary_c['merge_key'] else 'source_event:'+eid)
    fingerprint=canonical_hash(identity);aid='act_'+fingerprint[:24]
    resolved=bool(primary_c['merge_key'])
    event=dict(event_id=eid,taxonomy=dict(event_family=fam,event_type=typ,event_subtype=sub,provenance=prov(primary_c,primary,True)),
        participants=participants,action={'verb':'reports','description':'\n'.join(dict.fromkeys(c['quote'] for c in cs)),'provenance':combined_p},
        event_status=dict(assertion_type=primary_c['assertion'],status=status,certainty=certainty,conditional=bool(conditions),provenance=combined_p),
        time={'valid_from':None,'valid_to':None,**availability},
        lifecycle=dict(stage='preannouncement' if status=='planned' else primary_c['lifecycle_stage'],status='active',provenance=combined_p),
        evidence=list(evs.values()),economic_action_id=aid,scope=scope,semantic_channels=effects,quantitative_evidence=measurements,
        conditions=conditions,driver_ids=[],industry_ids=[])
    if sub=='regulatory_investigation':event['review_trigger']='concrete_allegation'
    # Coverage is deliberately conservative: automatic number capture is not
    # equivalent to an expert gold-label annotation of every source assertion.
    partial=any(c['partial'] for c in cs) or len(event['action']['description'])>650
    record.update(document_id=raw['document_id'],source_document=pin(primary),document_meta=dict(published_at=raw['published_at_utc'],source='jin10',source_type='newswire',language=raw['language'],document_type='flash_news' if '/detail/' in raw['source_url'] else 'news',title=raw['headline'],market_day_labels=raw['market_day_labels']),
        document_scope={'primary_entities':[actor_id],'mentioned_entities':sorted({p['entity_id'] for p in participants if p.get('entity_id')}),'industries':[],'regions':[],'topics':[sub]},
        availability=availability,events=[event],extraction_meta=dict(model='GPT-6',model_version='session-model',prompt_version='01C-RC1-one-day-review-v1',extractor_version='jin10-one-day-assembler-v1',generated_at=NOW,
        mode='enrichment_enabled' if len(indices)>1 else 'source_grounded',validation_status='semantic_passed',coverage='partial' if partial else 'complete'))
    if partial:record['extraction_meta']['missing_reason']='not_reported'
    EVENT_RECORDS.append(record)
    event_pin={'record_id':record['record_id'],'event_id':eid}
    a=base('economic_action',aid);a.update(economic_action_id=aid,identity=identity,identity_fingerprint=fingerprint,identity_status='resolved' if resolved else 'provisional',
        identity_explanation='Reviewed same release/action across pinned documents; identity excludes measured values.' if resolved else 'Source-local singleton. Cross-document equivalence is not established; exclude from independent action counts.',events=[event_pin],availability=availability)
    ACTIONS.append(a)
    reports=[]
    for i in indices:
        r=ROWS[i]['raw'];DOC_EVENTS[i].append(eid)
        reports.append(dict(report_id=ident('rpt_',r['record_id']),document=pin(i),outlet_id='jin10',provenance_root_id=ident('root_',r['document_id']),event_ids=[eid],observed_at=r['availability']['known_from']))
    cl=base('event_cluster',aid);cl.update(event_cluster_id=ident('clu_',aid),cluster_kind='same_action',canonical_event=event_pin,child_clusters=[],members=[{'event':event_pin,'action_id':aid}],reports=reports,
        counts=dict(report_count=len(reports),unique_outlet_count=1,provenance_root_count=len(reports),independent_action_count=int(resolved)),
        first_observed_at=min((r['observed_at'] for r in reports),key=instant),last_observed_at=max((r['observed_at'] for r in reports),key=instant),availability=availability,status='active',clustering_method_version='reviewed-same-action-v1',economic_action_id=aid)
    CLUSTERS.append(cl)
    if len(indices)>1:MERGE_AUDIT.append(dict(event_id=eid,group=key,source_indices=indices,source_documents=[pin(i) for i in indices],source_count=len(indices),reason='同一发布主体、发布批次、参考期及动作；非仅按时间相邻合并',knowledge_time=known,merged_record_created_at=NOW))

# Related actions remain separate, with explicit evidence-only episode links.
EPISODES=[]
for title,subs,indices in [
    ('苹果Siri AI与儿童保护工具发布',{'product_launch'},[98,99,100,103]),
    ('全球AI安全治理讨论与企业表态',{'rule_adoption','governance_policy','sentiment_report'},[92,116,121,126,187,245]),
    ('中国2026年8月国民经济运行发布',{'activity_release','employment_release','price_measurement','production_measurement','commodity_supply_update'},[304,305,310,319,348,349,350,351,352,353,355,356,357,358,359,360,362,363,364,365,368,369,370,371,374,375,376,377,378,388,389,423,424,426,428,429,438,454])]:
    selected=[(a,r) for a,r in zip(ACTIONS,EVENT_RECORDS) if r['events'][0]['taxonomy']['event_subtype'] in subs and any(r['events'][0]['event_id'] in DOC_EVENTS[i] for i in indices)]
    if len(selected)<2:continue
    ep=base('event_episode',title);episode_id=ident('epi_',title)
    ep.update(event_episode_id=episode_id,title=title,economic_action_ids=[a['economic_action_id'] for a,r in selected],independent_action_count=sum(a['identity_status']=='resolved' for a,r in selected),transitions=[],availability={'known_from':max((a['availability']['known_from'] for a,r in selected),key=instant),'available_at':NOW})
    for a,r in selected:r['events'][0]['event_episode_id']=episode_id
    EPISODES.append(ep)

# No-event and unsupported-source dispositions stay outside the persistent event
# schema so an ontology gap is never silently counted as a true no-event label.
DOC_AUDIT=[]
for i,row in enumerate(ROWS):
    r=row['raw'];q=text(i)
    if i in DOC_EVENTS:disposition='extracted';reason='See event IDs; some long documents have partial coverage.'
    elif i in [163,184,393,456,457,625,629,670,653,634]:disposition='ontology_gap';reason='RC1 lacks a precise subtype for political personnel/population/financing guarantees/contingent convertible repricing; do not substitute a false corporate action.'
    elif not r.get('body') or i in [21,212,217,233,234,271,325,405,417,495] or (len(q)<500 and any(w in q for w in ['金十图示','点击','今日重点关注','十分钟后','壁纸','周历'])):disposition='non_event_or_missing_table';reason='Calendar/promotion/image-only or unavailable body; no unseen table/image values invented.'
    elif any(w in q for w in ['指数','股价','涨停','跌停','股市','板块','国债','shibor','Hibor','拆息','收益率','资金流','ETF','金条','多空','恒指','盘初','盘前','欧股','股指','涨超','跌幅扩大','期货主力','成交額','成交额','美、布两油','类股']):disposition='market_context';reason='Market price/yield/flow/position observation retained in raw; not falsely classified as volatility or liquidity.'
    else:disposition='review_required';reason='No sufficiently precise reviewed candidate or RC1 subtype/entity representation; retained verbatim for review.'
    DOC_AUDIT.append(dict(source_index=i,document_id=r['document_id'],record_id=r['record_id'],source_file=row['file'],published_at_bjt=r['published_at_bjt'],first_received_at=r['first_received_at'],received_before_cutoff=instant(r['first_received_at'])<instant('2026-09-15T04:00:00Z'),disposition=disposition,reason=reason,event_ids=DOC_EVENTS.get(i,[]),headline=r['headline']))

records=[('raw_news',row['raw']) for row in ROWS]+[('entity',e) for e in ENT.values()]+[('structured_event',r) for r in EVENT_RECORDS]+[('economic_action',r) for r in ACTIONS]+[('event_cluster',r) for r in CLUSTERS]+[('event_episode',r) for r in EPISODES]
result=validate_bundle(records,suite=SUITE)
# Additional invariants not enforced by the existing RC1 suite.
for kind,r in records:
    for ev in (r.get('evidence',[]) if kind=='entity' else [x for e in r.get('events',[]) if kind=='structured_event' for x in e['evidence']]):
        src=next(row['raw'] for row in ROWS if row['raw']['record_id']==ev['document']['record_id'])
        loc=ev['locator'];assert src[loc['reference']][loc['start_char']:loc['end_char']]==ev['quote']
assert all('2026-09-14T04:00:00Z'<=row['raw']['published_at_utc']<'2026-09-15T04:00:00Z' for row in ROWS)
assert '2026-09-15' in read(ROOT/'config/calendars/xshg-2019-2026.json')['sessions']
write('structured_event_20260915.json',EVENT_RECORDS)
write('economic_actions.json',ACTIONS);write('event_clusters.json',CLUSTERS);write('event_episodes.json',EPISODES);write('entities_source_local.json',list(ENT.values()))
write('rc1_bundle.json',[{'schema':k,'record':r} for k,r in records])
write('merge_audit.json',MERGE_AUDIT);write('document_audit.json',DOC_AUDIT);write('numeric_audit.json',NUMERIC_AUDIT)
review=[d for d in DOC_AUDIT if d['disposition']=='review_required'];write('review_queue.json',review)
counts=Counter(d['disposition'] for d in DOC_AUDIT)
report=dict(test_only=True,production_ready=False,trade_date='2026-09-15',timezone='Asia/Shanghai',window={'start_inclusive':'2026-09-14T12:00:00+08:00','end_exclusive':'2026-09-15T12:00:00+08:00'},
    source_documents=len(ROWS),source_coverage='partial; only saved data, not certified complete feed',document_dispositions=dict(counts),
    event_count=len(EVENT_RECORDS),source_candidates=len(C),merged_event_count=len(MERGE_AUDIT),merged_source_documents=sum(m['source_count'] for m in MERGE_AUDIT),
    schema_valid_rate=1.0,validation=result,evidence_span_checks='all passed',measurements=sum(len(e['events'][0]['quantitative_evidence']) for e in EVENT_RECORDS),
    derived_measurements=sum(m['provenance']['source_type']=='derived' for r in EVENT_RECORDS for m in r['events'][0]['quantitative_evidence']),
    taxonomy_coverage=dict(Counter(r['events'][0]['taxonomy']['event_subtype'] for r in EVENT_RECORDS)),
    direction_coverage=dict(Counter(e['economic_direction'] for r in EVENT_RECORDS for e in r['events'][0]['semantic_channels'])),
    measurement_accuracy=None,direction_accuracy=None,hallucinated_number_rate=None,unsupported_inference_rate=None,
    quality_metric_note='No independent gold labels: accuracy/hallucination rates are not inferred from schema validity. Source spans, numeric literal existence and derived arithmetic are machine-checked. Generic contextual metrics need review before production.',
    unresolved_mentions=sum(p['resolution_status']=='unresolved' for r in EVENT_RECORDS for p in r['events'][0]['participants']),
    provisional_actions=sum(a['identity_status']=='provisional' for a in ACTIONS),resolved_actions=sum(a['identity_status']=='resolved' for a in ACTIONS),
    partial_event_records=sum(r['extraction_meta']['coverage']=='partial' for r in EVENT_RECORDS),
    ontology_gap_documents=counts['ontology_gap'],ontology_gap_frequency=counts['ontology_gap']/len(ROWS),market_context_documents=counts['market_context'],review_required_documents=len(review),
    available_raw_documents_before_noon=sum(d['received_before_cutoff'] for d in DOC_AUDIT),
    available_structured_events_at_historical_cutoff=0,
    provenance_note='Within a merged event, evidence from the primary raw document remains observed/inferred; additional saved raw documents are enriched/external_document under RC1. No web data was added. Aggregation availability is actual creation time, never backdated.',
    entity_note='IDs are deterministic source-local catalog records backed by literal names; no securities or corporate relationships are inferred. Other ambiguous mentions remain unresolved.',
    root_count_note='provenance_root_id identifies the retained source document; true upstream wire-source independence is unverified.',
    generated_at=NOW)
write('quality_report.json',report)
# A reproducible 150-document subset, stratified by extracted taxonomy and other
# dispositions, supports the RC1 requested 100-300 real-document smoke review.
smoke=[];seen_smoke=set()
for sub in sorted(report['taxonomy_coverage']):
    found=next((d for d in DOC_AUDIT if any(r['events'][0]['event_id'] in d['event_ids'] and r['events'][0]['taxonomy']['event_subtype']==sub for r in EVENT_RECORDS)),None)
    if found and found['source_index'] not in seen_smoke:smoke.append(found);seen_smoke.add(found['source_index'])
for d in DOC_AUDIT:
    if d['source_index'] not in seen_smoke and d['disposition']=='extracted' and len(smoke)<130:smoke.append(d);seen_smoke.add(d['source_index'])
for disposition in ['ontology_gap','non_event_or_missing_table']:
    for d in [x for x in DOC_AUDIT if x['disposition']==disposition][:10]:
        if len(smoke)<150:smoke.append(d)
write('smoke_review_150_documents.json',smoke)
md=f'''# 金十 20260915 structured event 一日测试

- 北京时间窗口：2026-09-14 12:00（含）—2026-09-15 12:00（不含）；本地 XSHG 日历确认 9 月 15 日为交易日。
- 输入 {len(ROWS)} 条已保存记录，包括根目录文件规范化的 173 条快讯。原始输入未覆盖改写；不代表金十全量覆盖。
- 生成 {len(EVENT_RECORDS)} 条事件，{len(MERGE_AUDIT)} 条合并事件；共引用 {sum(m['source_count'] for m in MERGE_AUDIT)} 条合并来源记录。合并理由及成员见 merge_audit.json。
- 全部持久化记录通过 RC1 Schema、注册表、跨记录引用、action/cluster 身份、原文跨度及派生算术检查。
- 仍有 {len(review)} 条文档需审查，{report['partial_event_records']} 条事件记录为部分覆盖；{report['provisional_actions']} 个动作暂为 provisional，不计独立动作数。测试结果不宣称生产就绪。

## 数据使用

主文件 structured_event_20260915.json 是符合 structured_event.schema.json 的记录数组。rc1_bundle.json 为可闭合验证集合。辅助文件包括 action、cluster、episode、source-local 实体目录、逐文档处置、合并及数值审计、审查队列。

一条 canonical event 可覆盖多个 flash。只有同一主体、发布批次、统计期和主题才合并；不同动作放入 episode。合并后保留每份原始 record/document pin、正文跨度与哈希。实际值/前值/预期值分别存储，差值使用 derived。原始记录的发布时间标签保持不变，交易日分组在本报告记录。

跨原始文档的补充证据按 RC1 使用 enriched + external_document；它们全部来自已保存的金十数据，不是网络补充。合并事件 known_from 不早于所有输入的 known_from，available_at 为本次实际生成时间。因此本文件是历史发布时间窗口测试集，不能当作 9 月 15 日午前已存在的实时特征。

## 质量边界

未提供独立金标准，因此 measurement_accuracy、direction_accuracy、hallucinated_number_rate、unsupported_inference_rate 为 null；结构通过率不能替代语义准确率。复杂长文提取重点动作，遗漏背景细节会标 partial。泛化数值字段保留局部原文上下文，近似/上下限写入 metric 和 raw_value_text；用于量化模型前应做指标标准化人工复核。不支持的单位未伪造转换。股票/债券行情不强行归为流动性或波动率事件。

本次不扩充 RC1 本体，不进行证券影响预测，也不启动历史批量生产。实体为原文具名主体建立的本地目录，未经外部主数据消歧；不建立无证据股权关系。

复现：先运行 `python tools/author_jin10_20260915_candidates.py`，再运行 `python tools/build_jin10_20260915_events.py`。输入固定在 input_manifest.json；生成时刻会更新，业务 event/action ID 由输入确定。
'''
write_legacy('README.md',md)
print(json.dumps({k:report[k] for k in ['source_documents','event_count','merged_event_count','measurements','schema_valid_rate','partial_event_records','review_required_documents']},ensure_ascii=False))
