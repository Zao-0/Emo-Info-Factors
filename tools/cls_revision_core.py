"""Shared deterministic assembler for the five-day CLS revision."""
from copy import deepcopy
from cls_event_batch import Assembly,ident,validate_bundle,TAX
from cls_cross_batch_review import apply_reviews

REVISION='cls-20260101-20260105-v2'

def source_channel(raw):
    kinds=set(raw.get('collection_metadata',{}).get('scope_topics',[])) & {'tele','article'}
    return next(iter(kinds)) if len(kinds)==1 else 'unknown'

class RevisionAssembly(Assembly):
    build_time=None
    revision=REVISION
    def __init__(self,raw):
        super().__init__(raw)
        if self.build_time:self.now=self.build_time
    def record(self,raw,annotation):
        r=super().record(raw,annotation)
        r['document_meta']['document_type']='flash_news' if source_channel(raw)=='tele' else 'news'
        r['extraction_meta'].update(prompt_version='01C-user-web-review-20260929',extractor_version=self.revision)
        r['record_id']=ident('rec_',[self.revision,raw['record_id'],annotation,source_channel(raw),self.now])
        self.gate[-1]['structured_record_id']=r['record_id']
        return r

def event_id(raw,c):
    return ident('evt_',[raw['record_id'],c['subtype'],c['verb'],c['summary'],c['quote']])

def reconcile(annotations,raw,old_annotations,reviews):
    """Rebind explicit old reviews; invalidated matches stay provisional."""
    ann={a['source_record_id']:a for a in annotations};old={a['source_record_id']:a for a in old_annotations}
    bydoc={r['document_id']:r for r in raw};audit=[];episodes=[]
    for review in reviews:
        updated=deepcopy(review);valid=True;why=[]
        for m in updated['members']:
            r=bydoc[m['document_id']];assert r['content_hash']['value']==m['content_hash']
            current=ann[r['record_id']]['events']
            selected=[c for c in current if event_id(r,c)==m['event_id']]
            if not selected:
                previous=[c for c in old[r['record_id']]['events'] if event_id(r,c)==m['event_id']]
                if len(previous)==1:
                    c=previous[0]
                    selected=[n for n in current if all(n[k]==c[k] for k in ['verb','summary','quote'])]
            if len(selected)!=1:valid=False;why.append('changed or split event selector: '+r['document_id']);continue
            m['event_id']=event_id(r,selected[0])
        if valid and updated.get('kind','same_action')=='same_action':
            candidates=[next(c for c in ann[bydoc[m['document_id']]['record_id']]['events'] if event_id(bydoc[m['document_id']],c)==m['event_id']) for m in updated['members']]
            if len({c['subtype'] for c in candidates})!=1:
                valid=False;why.append('reclassified member types differ; no forced identity merge')
            if valid:
                for m,c in zip(updated['members'],candidates):
                    c.update(scope=updated['scope'],same_action_group=updated['group'],same_action_reason=updated['reason'])
                    if 'participants' in m:c['participants']=deepcopy(m['participants'])
                    for channel in c['channel_decisions']:
                        if channel['decision']=='emit' and channel['channel_id'] in m.get('channel_entity_overrides',{}):channel['entity']=m['channel_entity_overrides'][channel['channel_id']]
        elif valid:episodes.append(updated)
        audit.append(dict(group=review['group'],kind=review.get('kind','same_action'),status='applied' if valid else 'requires_re_review',reason=why or [review['reason']],members=updated['members']))
    return annotations,episodes,audit

def assemble(raw,annotations,episodes=None,build_time=None):
    RevisionAssembly.build_time=build_time
    a=RevisionAssembly(raw);byid={r['record_id']:r for r in raw}
    assert set(byid)=={x['source_record_id'] for x in annotations} and len(annotations)==len(byid)
    records=[a.record(byid[x['source_record_id']],x) for x in annotations]
    a.finalize_actions(records)
    groups={'raw_news':raw,'structured_event':records,'entity':list(a.entities.values()),'economic_action':a.actions,'event_cluster':a.clusters}
    if episodes:
        groups,_=apply_reviews(groups,{x['source_record_id']:x for x in annotations},episodes,channel_audits=a.audits,assembly_cls=RevisionAssembly)
    pins={r['document_id']:r['record_id'] for r in groups['structured_event']}
    for g in a.gate:g['structured_record_id']=pins[g['document_id']]
    return groups,a.gate,a.audits

def partition(groups,excluded):
    """Build a closed support graph for exactly the selected documents."""
    records=deepcopy([r for r in groups['structured_event'] if r['document_id'] not in excluded])
    docs={r['document_id'] for r in records};raw=[r for r in groups['raw_news'] if r['document_id'] in docs]
    a=RevisionAssembly(raw);a.identities={x['economic_action_id']:x['identity'] for x in groups['economic_action']}
    a.group_reviews={x['identity']['occurrence_key'].removeprefix('reviewed_group:'):x['identity_explanation'] for x in groups['economic_action'] if x['identity']['occurrence_key'].startswith('reviewed_group:')}
    a.finalize_actions(records)
    result=dict(raw_news=raw,structured_event=records,economic_action=a.actions,event_cluster=a.clusters,
        entity=[e for e in groups['entity'] if e['evidence'][0]['document']['document_id'] in docs])
    ids={e['economic_action_id'] for r in records for e in r['events']}
    episodes=[ep for ep in groups.get('event_episode',[]) if set(ep['economic_action_ids'])<=ids]
    episode_ids={ep['event_episode_id'] for ep in episodes}
    for r in records:
        for e in r['events']:
            if e.get('event_episode_id') not in episode_ids:e.pop('event_episode_id',None)
    if episodes:result['event_episode']=episodes
    return result

def validate(groups):
    return validate_bundle([(kind,r) for kind,rows in groups.items() for r in rows])
