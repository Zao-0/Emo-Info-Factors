"""Strict candidate handoff and RC1 assembly for reviewed CLS batches.

No implicit no_events, automatic entity guessing, or fake LLM review. A batch
must account for each supplied record and explicitly evaluate eligible channels.
"""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
from collections import defaultdict
from datetime import datetime,timezone
import argparse,hashlib,json,sys,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from schema_validation.validate import canonical_hash,validate_bundle
BASE=ROOT/'data/structured_events/cls/through_20260330'
VERSION='1.0.0-rc1'

def load(p):return json.loads(p.read_text(encoding='utf8'))
def save(p,x):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
def ident(pre,x):return pre+canonical_hash(x)[:24]
TAX={s:(f,t) for f,ts in load(workspace_path('registries/event_taxonomy_v1.json', root=ROOT))['families'].items() for t,ss in ts.items() for s in ss}
MAPS=load(workspace_path('registries/taxonomy_channel_mappings_v1.json', root=ROOT))['entries']

def sources(day):
    with zipfile.ZipFile(BASE/'support/input_snapshot.zip') as z:return json.loads(z.read('raw/'+day+'.json'))

def show(jobid):
    jobs=load(BASE/'work_queue.json')['jobs'];job=next(x for x in jobs if x['job_id']==jobid)
    allrows=sources(job['date']);selected=set(job['record_ids'])
    fields=['record_id','document_id','content_hash','published_at_bjt','headline','body']
    print(json.dumps({'job':job,'records':[{k:r[k] for k in fields} for r in allrows if r['record_id'] in selected]},ensure_ascii=False,indent=2))

class Assembly:
    # Source-specific values are class attributes so the deterministic RC1
    # assembly can be reused without changing the published CLS defaults.
    source_name='cls'
    source_type='newswire'
    document_type='news'
    entity_namespace='cls-source-local'
    entity_snapshot_version='cls-source-local-20260330-v1'
    prompt_version='01C-user-calibrated-20260922'
    extractor_version='cls-reviewed-batch-v1'
    outlet_id='cls'
    clustering_method_version='reviewed-source-preserving-cls-v1'
    def __init__(self,raw):
        self.raw={r['record_id']:r for r in raw};self.now=datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
        self.rv=raw[0]['registry_versions'];self.entities={};self.actions=[];self.clusters=[];self.audits=[];self.gate=[];self.identities={};self.group_reviews={}
    def base(self,kind,key):return dict(schema_version=VERSION,record_id=ident('rec_',[kind,key,self.now]),recorded_at=self.now,registry_versions=self.rv)
    def proof(self,r,q,field=None):
        if not q:raise ValueError('Evidence quote must not be empty')
        if field is not None:
            if field!='publisher' or q!=r.get('publisher'):raise ValueError('Explicit metadata evidence must exactly match source publisher')
            ref=field
        else:ref=next((key for key in ['body','headline'] if q in (r.get(key) or '')),None)
        if ref is None:raise ValueError('Evidence quote is absent from both body and headline')
        text=r[ref];start=text.index(q)
        key=[r['record_id'],start,q] if ref=='body' else [r['record_id'],ref,start,q]
        return dict(evidence_id=ident('evd_',key),document=dict(document_id=r['document_id'],record_id=r['record_id']),
            source_role='supplied_document',known_from=r['published_at_utc'],locator=dict(kind='text_span',reference=ref,start_char=start,end_char=start+len(q)),quote=q,content_sha256=r['content_hash']['value'])
    def prov(self,ev,inferred=False,method=None):
        p=dict(source_type='inferred' if inferred else 'observed',evidence_ids=[ev['evidence_id']])
        if inferred:p['method']=method or 'Reviewed source-grounded candidate; no external facts or asset impact.'
        return p
    def entity(self,r,mention,typ,field=None):
        ev=self.proof(r,mention,field);eid=ident('ent_',[self.entity_namespace,mention,typ]);key=(eid,r['record_id'])
        if key not in self.entities:
            p=self.prov(ev);e=self.base('entity',key)
            e.update(entity_id=eid,canonical_name=mention,entity_type=typ,aliases=[],listing_status='unknown',parent_entity_ids=[],
                business_scope={'description':'Reviewed explicit source-local name; no security-master mapping asserted.'},
                profile={'description':{'text':'原文具名：'+mention,'provenance':p},'provenance':p},
                temporal={'valid_from':None,'valid_to':None,'known_from':r['published_at_utc'],'available_at':self.now},
                snapshot_version=self.entity_snapshot_version,status='active',provenance=p,evidence=[ev])
            self.entities[key]=e
        return eid,ev
    def event(self,r,c):
        sub=c['subtype'];fam,typ=TAX[sub];q=c['quote'];ev=self.proof(r,q);evs={ev['evidence_id']:ev};p=self.prov(ev,True)
        eid=ident('evt_',[r['record_id'],sub,c['verb'],c['summary'],q]);ps=[]
        for part in c['participants']:
            field=part.get('evidence_field')
            if field is not None and (sub!='coverage_update' or part['role']!='subject' or part.get('entity_type')!='organization'):
                raise ValueError('Publisher metadata actor is only allowed for an explicitly reviewed coverage_update reporting subject')
            proof=self.proof(r,part['mention'],field);evs[proof['evidence_id']]=proof
            x=dict(role=part['role'],mention=part['mention'],resolution_status='unresolved',provenance=self.prov(proof))
            if part.get('entity_type'):
                entity_id,_=self.entity(r,part['mention'],part['entity_type'],field);x.update(entity_id=entity_id,resolution_status='resolved')
            ps.append(x)
        actors=sorted({p['entity_id'] for p in ps if p['role']=='subject' and p['resolution_status']=='resolved'})
        if not actors:raise ValueError('No defensibly resolved actor; preserve candidate in review queue, do not invent publisher/ID')
        scope=c.get('scope',{'description':c['summary']});ms=[]
        for n,m in enumerate(c.get('measurements',[])):
            proof=self.proof(r,m['raw']);evs[proof['evidence_id']]=proof
            x=dict(measurement_id=ident('msr_',[eid,n,m]),metric=m['metric'],measurement={'status':'present','value':m['value']},unit=m['unit'],
                value_type=m['value_type'],period=m.get('period',{'kind':'unspecified','label':m.get('label','原文口径，未给精确期间')}),
                scope=m.get('scope',scope),provenance=self.prov(proof),raw_value_text=m['raw'],comparisons=[])
            if m.get('reference_period_type'):x['reference_period_type']=m['reference_period_type']
            ms.append(x)
        for n,m in enumerate(c.get('measurements',[])):
            for comp in m.get('comparisons',[]):
                other=ms[comp['reference_index']]
                assert other['value_type']!='categorical', 'Categorical fallback cannot supply an arithmetic comparison'
                ms[n]['comparisons'].append(dict(comparison_type=comp['comparison_type'],reference=dict(
                    measurement_id=other['measurement_id'],value=other['measurement']['value'],unit=other['unit'],period=other['period'],provenance=other['provenance'])))
        eligible={m['channel_id']:m for m in MAPS if m['event_type']==typ and sub in m['event_subtypes']}
        checks=c['channel_decisions']
        if len(checks)!=len(eligible) or {x['channel_id'] for x in checks}!=set(eligible):
            raise ValueError('All mapped channels require explicit decisions: '+str(sorted(eligible)))
        effects=[]
        for d in checks:
            assert d['reason'] and d['decision'] in ['emit','reject']
            if d['decision']=='reject':continue
            ch=d['channel_id'];direction=d['direction'];proof=self.proof(r,d.get('quote',q));evs[proof['evidence_id']]=proof
            ep=self.prov(proof,True,d['reason']);ep.update(rule_id=eligible[ch]['rule_id'],assumptions=[d['reason']])
            subject=next(x['entity_id'] for x in ps if x['mention']==d['entity'] and x['resolution_status']=='resolved')
            components=[]
            for comp in d.get('components',[]):
                ce=self.proof(r,comp['quote']);evs[ce['evidence_id']]=ce
                components.append(dict(direction=comp['direction'],scope={'description':comp['scope']},evidence_ids=[ce['evidence_id']]))
            effects.append(dict(effect_id=ident('eff_',[eid,ch,len(effects)]),channel_id=ch,economic_direction=direction,
                direction_basis={'unknown':'no_direction_evidence','not_applicable':'categorical_transition','mixed':'opposing_components','unchanged':'explicit_stability'}.get(direction,'rule_inference'),
                direction_evidence_status='insufficient' if direction=='unknown' else 'supported',perspective='source',entity_id=subject,scope=d.get('scope',scope),state=d['state'],
                measurement_refs=[dict(measurement_id=ms[j]['measurement_id'],role='context') for j in d.get('measurement_indices',[])],components=components,provenance=ep))
        group=c.get('same_action_group')
        if group:
            assert c.get('same_action_reason'), 'Grouping requires a reviewed explanation'
            self.group_reviews[group]=c['same_action_reason']
        identity=dict(actor_entity_ids=actors,object_entity_ids=sorted({x['entity_id'] for x in ps if x['role']=='object' and 'entity_id' in x}),
            event_type=typ,event_subtype=sub,scope_key=canonical_hash(scope),occurrence_key=('reviewed_group:'+group) if group else 'source_assertion:'+eid)
        aid=ident('act_',identity);time=dict(valid_from=None,valid_to=None,known_from=r['published_at_utc'],available_at=self.now)
        if c.get('valid_from'):time['valid_from']=c['valid_from']
        if c.get('valid_to'):time['valid_to']=c['valid_to']
        e=dict(event_id=eid,taxonomy=dict(event_family=fam,event_type=typ,event_subtype=sub,provenance=p),participants=ps,
            action=dict(verb=c['verb'],description=c['summary'],provenance=p),
            event_status=dict(assertion_type=c['assertion'],status=c['status'],certainty=c['certainty'],conditional=bool(c.get('conditions')),provenance=p),
            time=time,lifecycle=dict(stage=c['stage'],status='active',provenance=p),evidence=list(evs.values()),economic_action_id=aid,scope=scope,
            semantic_channels=effects,quantitative_evidence=ms,conditions=[dict(text=x,provenance=p) for x in c.get('conditions',[])],driver_ids=[],industry_ids=[])
        if c.get('review_trigger'):e['review_trigger']=c['review_trigger']
        self.audits.append(dict(document_id=r['document_id'],source_record_id=r['record_id'],event_id=eid,candidate_channels=checks,quote=q))
        return e,identity
    def record(self,r,annotation):
        assert annotation['source_record_id']==r['record_id'] and annotation['content_hash']==r['content_hash']['value']
        assert annotation['whole_source_read'] is True and annotation['reason']
        decision=annotation['decision'];assert decision in ['retain','exclude']
        cs=annotation['events'];assert bool(cs)==(decision=='retain')
        coverage=annotation.get('coverage','complete' if cs else 'no_events')
        assert coverage in (['complete','partial'] if cs else ['no_events'])
        if coverage=='partial':
            assert (annotation.get('source_content_gap') or annotation.get('extraction_gap')) and annotation.get('missing_reason'), 'Partial requires a documented content/representation gap, not low information or an unnamed speaker alone'
        events=[];ids=[]
        for c in cs:
            e,identity=self.event(r,c);events.append(e);ids.append(identity)
        rec=self.base('structured_event',[r['record_id'],annotation]);pin=dict(document_id=r['document_id'],record_id=r['record_id'])
        rec.update(document_id=r['document_id'],source_document=pin,
            document_meta=dict(published_at=r['published_at_utc'],source=self.source_name,source_type=self.source_type,language=r['language'],document_type=self.document_type,title=r['headline'],market_day_labels=r['market_day_labels']),
            document_scope=dict(primary_entities=sorted({p['entity_id'] for e in events for p in e['participants'] if p['role']=='subject' and 'entity_id' in p}),
                mentioned_entities=sorted({p['entity_id'] for e in events for p in e['participants'] if 'entity_id' in p}),industries=[],regions=[],topics=sorted({e['taxonomy']['event_subtype'] for e in events})),
            availability=dict(known_from=r['published_at_utc'],available_at=self.now),events=events,
            extraction_meta=dict(model=annotation.get('review_meta',{}).get('model','GPT-6'),model_version=annotation.get('review_meta',{}).get('model_version','session-model'),prompt_version=self.prompt_version,extractor_version=self.extractor_version,
                generated_at=self.now,mode='source_grounded',validation_status='semantic_passed',coverage=coverage))
        if coverage=='partial':rec['extraction_meta']['missing_reason']=annotation['missing_reason']
        for e,identity in zip(events,ids):self.identities[e['economic_action_id']]=identity
        self.gate.append(dict(document_id=r['document_id'],source_record_id=r['record_id'],structured_record_id=rec['record_id'],decision=decision,reason=annotation['reason'],
            whole_source_read=True,context_review=annotation.get('context_review',[]),gold_negative=False))
        if annotation.get('source_content_gap'):self.gate[-1]['source_content_gap']=annotation['source_content_gap']
        if annotation.get('extraction_gap'):self.gate[-1]['extraction_gap']=annotation['extraction_gap']
        return rec

    def finalize_actions(self,records):
        """Make a closed view using only records admitted at the desired cutoff."""
        grouped=defaultdict(list)
        for r in records:
            for e in r['events']:grouped[e['economic_action_id']].append((r,e))
        self.actions=[];self.clusters=[]
        for aid,items in grouped.items():
            items.sort(key=lambda x:(x[1]['time']['known_from'],x[1]['event_id']))
            identity=self.identities[aid];pins=[dict(record_id=r['record_id'],event_id=e['event_id']) for r,e in items]
            resolved=len(items)>1
            if resolved:
                group=identity['occurrence_key'].removeprefix('reviewed_group:')
                assert group in self.group_reviews
            av=dict(known_from=max(e['time']['known_from'] for r,e in items),available_at=self.now)
            a=self.base('economic_action',[aid,pins]);a.update(economic_action_id=aid,identity=identity,identity_fingerprint=canonical_hash(identity),
                identity_status='resolved' if resolved else 'provisional',identity_explanation=self.group_reviews[group] if resolved else 'Source assertion; no cross-document equivalence established in this cutoff view.',events=pins,availability=av)
            self.actions.append(a)
            reports=[];bydoc=defaultdict(list)
            for r,e in items:bydoc[r['record_id']].append((r,e))
            for members in bydoc.values():
                r=members[0][0];pin=r['source_document'];reports.append(dict(report_id=ident('rpt_',pin),document=pin,outlet_id=self.outlet_id,provenance_root_id=ident('root_',r['document_id']),event_ids=[e['event_id'] for _,e in members],observed_at=r['availability']['known_from']))
            cl=self.base('event_cluster',[aid,pins]);cl.update(event_cluster_id=ident('clu_',aid),cluster_kind='same_action',canonical_event=pins[-1],child_clusters=[],
                members=[dict(event=pin,action_id=aid) for pin in pins],reports=reports,
                counts=dict(report_count=len(reports),unique_outlet_count=1,provenance_root_count=len(reports),independent_action_count=int(resolved)),
                first_observed_at=min(r['observed_at'] for r in reports),last_observed_at=max(r['observed_at'] for r in reports),
                availability=av,status='active',clustering_method_version=self.clustering_method_version,economic_action_id=aid)
            self.clusters.append(cl)

def build(jobid,candidate_path,subset=False):
    job=next(x for x in load(BASE/'work_queue.json')['jobs'] if x['job_id']==jobid)
    raw=[r for r in sources(job['date']) if r['record_id'] in set(job['record_ids'])]
    annotations=load(candidate_path);byid={a['source_record_id']:a for a in annotations}
    assert len(annotations)==len(byid) and set(byid)<=set(job['record_ids'])
    if not subset:assert len(annotations)==len(raw) and set(byid)==set(job['record_ids'])
    else:raw=[r for r in raw if r['record_id'] in byid]
    a=Assembly(raw);records=[a.record(r,byid[r['record_id']]) for r in raw]
    a.finalize_actions(records)
    groups=[('raw_news',raw),('entity',list(a.entities.values())),('structured_event',records),('economic_action',a.actions),('event_cluster',a.clusters)]
    result=validate_bundle([(kind,r) for kind,rs in groups for r in rs])
    out=BASE/'work'/(jobid+('_subset_'+canonical_hash(sorted(byid))[:10] if subset else ''));out.mkdir(parents=True,exist_ok=True)
    save(out/'structured_event.json',records);save(out/'gate_audit.json',a.gate);save(out/'channel_audit.json',a.audits)
    save(out/'validation.json',result)
    gap_keys=['unit_gaps','taxonomy_fit_gap','source_content_gap','extraction_gap','unresolved_candidates']
    save(out/'quality_gaps.json',[dict(source_record_id=x['source_record_id'],**{k:x[k] for k in gap_keys if k in x}) for x in annotations if any(k in x for k in gap_keys)])
    with zipfile.ZipFile(out/'support.zip','w',zipfile.ZIP_DEFLATED) as z:
        for kind,rs in groups:
            if kind!='structured_event':z.writestr(kind+'.json',json.dumps(rs,ensure_ascii=False))
        z.writestr('candidates.json',json.dumps(annotations,ensure_ascii=False))
    # Publish the receipt last so concurrent coordinator reads do not accept an
    # incompletely written support bundle.
    save(out/'receipt.json',dict(job_id=jobid,input_snapshot_sha256=load(BASE/'work_queue.json')['input_snapshot_sha256'],
        processed_record_ids=sorted(byid),remaining_job_record_ids=sorted(set(job['record_ids'])-set(byid)),
        scope='reviewed_subset' if subset else 'reviewed_batch',cross_document_review='pending',available_at=a.now,
        artifact_sha256={name:hashlib.sha256((out/name).read_bytes()).hexdigest() for name in ['structured_event.json','support.zip','gate_audit.json','channel_audit.json','quality_gaps.json']}))
    print(json.dumps(dict(job_id=jobid,records=len(records),events=sum(len(r['events']) for r in records),validation=result),ensure_ascii=False))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('command',choices=['show','build']);p.add_argument('job_id');p.add_argument('--candidates',type=Path);p.add_argument('--subset',action='store_true')
    args=p.parse_args()
    if args.command=='show':show(args.job_id)
    else:build(args.job_id,args.candidates,args.subset)
