"""Closed RC1 replay views at public-information cutoffs.

Public reconstruction filters known_from; operational mode additionally filters
available_at. Reconstructed views retain actual extraction availability and do
not pretend the model or the late crawler existed at the historical cutoff.
"""
from copy import deepcopy
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from schema_validation.validate import canonical_hash, instant
from jin10_day_store import read_json
P=ROOT/'data/structured_events/jin10/20260915/v2'

def load_bundle():return read_json('v2/rc1_bundle.json')

def replay(cutoff, *, mode='public_reconstruction', bundle=None, document_ids=None):
    if mode not in ['public_reconstruction','operational']:raise ValueError('unsupported replay mode')
    source=deepcopy(bundle if bundle is not None else load_bundle());t=instant(cutoff)
    def eligible(r,field):
        a=r[field]
        return instant(a['known_from'])<=t and (mode!='operational' or instant(a['available_at'])<=t)
    raw=[x['record'] for x in source if x['schema']=='raw_news' and eligible(x['record'],'availability')]
    rawids={r['record_id'] for r in raw}
    entities=[x['record'] for x in source if x['schema']=='entity' and eligible(x['record'],'temporal')]
    records=[x['record'] for x in source if x['schema']=='structured_event' and eligible(x['record'],'availability') and x['record']['source_document']['record_id'] in rawids and (document_ids is None or x['record']['document_id'] in document_ids)]
    events={e['event_id']:(r,e) for r in records for e in r['events']}
    for r in records:
        had_episode=any('event_episode_id' in e for e in r['events'])
        for e in r['events']:e.pop('event_episode_id',None)
        # Removing a later episode link changes the representation. A replay
        # projection must not reuse an immutable storage ID for changed content.
        if had_episode:r['record_id']='rec_'+canonical_hash([r['record_id'],cutoff,mode,'without_episode_links'])[:24]
    actions=[];clusters=[]
    for x in source:
        if x['schema']!='economic_action':continue
        a=x['record'];members=[m for m in a['events'] if m['event_id'] in events]
        if not members:continue
        for m in members:m['record_id']=events[m['event_id']][0]['record_id']
        a['events']=members;a['record_id']='rec_'+canonical_hash([a['record_id'],cutoff,mode,members])[:24]
        if len(members)==1:a['identity_status']='provisional';a['identity_explanation']='Only one source assertion visible at this public cutoff.'
        a['availability']['known_from']=max(events[m['event_id']][1]['time']['known_from'] for m in members)
        actions.append(a)
    actionmap={a['economic_action_id']:a for a in actions}
    for x in source:
        if x['schema']!='event_cluster' or x['record']['economic_action_id'] not in actionmap:continue
        c=x['record'];a=actionmap[c['economic_action_id']];members=a['events'];ids={m['event_id'] for m in members}
        c['members']=[m for m in c['members'] if m['event']['event_id'] in ids]
        for m in c['members']:m['event']['record_id']=events[m['event']['event_id']][0]['record_id']
        c['canonical_event']=min(members,key=lambda m:(events[m['event_id']][1]['time']['known_from'],m['event_id']))
        c['reports']=[r for r in c['reports'] if set(r['event_ids'])&ids]
        for r in c['reports']:r['event_ids']=[eid for eid in r['event_ids'] if eid in ids]
        c['counts']={'report_count':len(c['reports']),'unique_outlet_count':len({r['outlet_id'] for r in c['reports']}),'provenance_root_count':len({r['provenance_root_id'] for r in c['reports']}),'independent_action_count':int(a['identity_status']=='resolved')}
        c['first_observed_at']=min(r['observed_at'] for r in c['reports']);c['last_observed_at']=max(r['observed_at'] for r in c['reports'])
        c['availability']['known_from']=a['availability']['known_from'];c['record_id']='rec_'+canonical_hash([c['record_id'],cutoff,mode,members])[:24];clusters.append(c)
    # Include only entities used by the selected documents; retain their pinned
    # public evidence raw records, which are guaranteed earlier than the cutoff.
    used={eid for r in records for k in ['primary_entities','mentioned_entities'] for eid in r['document_scope'][k]}
    used|={p['entity_id'] for _,e in events.values() for p in e['participants'] if 'entity_id' in p}
    entities=[e for e in entities if e['entity_id'] in used]
    rawneeded={r['source_document']['record_id'] for r in records}|{ev['document']['record_id'] for e in entities for ev in e['evidence']}
    raw=[r for r in raw if r['record_id'] in rawneeded]
    return [(k,r) for k,rr in [('raw_news',raw),('entity',entities),('structured_event',records),('economic_action',actions),('event_cluster',clusters)] for r in rr]

if __name__=='__main__':
    import argparse
    from schema_validation.validate import validate_bundle
    p=argparse.ArgumentParser();p.add_argument('cutoff');p.add_argument('--mode',default='public_reconstruction');p.add_argument('--output',type=Path);a=p.parse_args()
    b=replay(a.cutoff,mode=a.mode)
    result=validate_bundle(b) if b else {'status':'passed','records':0,'note':'No structured representation available at this operational cutoff.'}
    if a.output:a.output.write_text(json.dumps([{'schema':k,'record':r} for k,r in b],ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result))
