"""Rebuild accepted Sep16 revised consumer graph and audit projections.

Mechanical assembly only. Semantic corrections are explicitly authored under
review/sep16_*_corrections.json and review/sep16_context_candidate_links.json.
Run from C:/works/FinML; --batches replaces sidecars for those accepted batches.
"""
import argparse
parser=argparse.ArgumentParser()
parser.add_argument("--batches",nargs="*",default=[])
NEW_BATCHES=parser.parse_args().batches

import json,pathlib,sys,copy,datetime
sys.path.insert(0,'tools')
from jin10_review_core import Jin10Assembly,validate
from cls_event_batch import ident,canonical_hash
from workspace_paths import workspace_path
R=pathlib.Path('data/structured_events/jin10/revised_20261013')
read=lambda p:json.loads(p.read_text(encoding='utf-8'))
write=lambda p,x:p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
inv=read(R/'review/assembled_batch_inventory.json')
kinds=['raw_news','structured_event','entity','economic_action','event_cluster']
union={k:[] for k in kinds}
for item in inv:
 p=R/item['path'];g={k:read(p/(k+'.json')) for k in kinds}
 # Whole-source holds are candidate-only; default empty no_events records are invalid.
 dp=p.parent/'source_dispositions.json'
 if dp.exists():
  dispositions=read(dp)
  if isinstance(dispositions,list):
   held={r.get('document_id') for r in dispositions if str(r.get('disposition',r.get('source_disposition',r.get('decision','')))).startswith('hold_') or r.get('disposition')=='taxonomy_hold' or r.get('decision')=='controlled_hold'}
   violations=[r['document_id'] for r in g['structured_event'] if r['document_id'] in held]
   assert not violations, (str(p), 'whole-source hold leaked into main graph', violations)
 item.update(sources=len(g['structured_event']),events=sum(len(x['events']) for x in g['structured_event']),validation={'records':sum(len(v) for v in g.values()),'schemas':16,'status':'passed_as_part_of_union'})
 for k in kinds:union[k].extend(g[k])
result=validate(union);write(R/'review/current_union_validation.json',result);write(R/'review/assembled_batch_inventory.json',inv)
prog=read(R/'progress.json');prog.update(contract_validated_sources_current=len(union['structured_event']),contract_validated_events_current=sum(len(x['events']) for x in union['structured_event']),current_union_validation=result)
from collections import Counter
prog['current_main_coverage_counts']=dict(Counter(r['extraction_meta']['coverage'] for r in union['structured_event']))
selected=[x for x in inv if 'batch_20260916_' in x['path']]
g={k:[] for k in kinds};batchmap=[]
for item in selected:
 for k in kinds:g[k].extend(read(R/item['path']/(k+'.json')))
 for r in read(R/item['path']/'structured_event.json'):batchmap.append({'document_id':r['document_id'],'batch_record_id':r['record_id']})
now=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z');rev='jin10-sep16-partial-consumer-'+now
plan=read(R/'review/sep16_cross_batch_action_review.json')
ids={x['economic_action_id']:x['identity'] for x in g['economic_action']}
reviews={x['identity']['occurrence_key'].removeprefix('reviewed_group:'):x['identity_explanation'] for x in g['economic_action'] if x['identity']['occurrence_key'].startswith('reviewed_group:')}
actionmaps=[];aliasmaps=[]
correction_path=R/'review/sep16_consumer_role_corrections.json'
role_audit=[]
if correction_path.exists():
 channels0={r['record_id']:'flash' for r in g['raw_news']}
 ca=Jin10Assembly(g['raw_news'],channels0,build_time=now,revision=rev)
 raw0={r['document_id']:r for r in g['raw_news']}
 for item in read(correction_path)['events']:
  record=next(r for r in g['structured_event'] if r['document_id']==item['document_id'])
  e=next(e for e in record['events'] if e['event_id']==item['event_id'])
  prior_parts=copy.deepcopy(e['participants']);parts=[];mentions={}
  for p in item['participants']:
   eid,ev=ca.entity(raw0[item['document_id']],p['mention'],p['entity_type'])
   mentions[p['mention']]=eid
   parts.append(dict(role=p['role'],mention=p['mention'],entity_id=eid,resolution_status='resolved',provenance=ca.prov(ev)))
   if not any(v['evidence_id']==ev['evidence_id'] for v in e['evidence']):e['evidence'].append(ev)
  parts.extend(copy.deepcopy(p) for p in prior_parts if p.get('mention') in item.get('preserve_unresolved_mentions',[]))
  e['participants']=parts
  for target in item['effect_targets']:
   eff=next(x for x in e['semantic_channels'] if x['effect_id']==target['effect_id'])
   eff['entity_id']=mentions[target['mention']];eff['provenance']['method']=item['reason']
  identity=copy.deepcopy(ids[e['economic_action_id']])
  identity['actor_entity_ids']=sorted(p['entity_id'] for p in parts if p['role']=='subject')
  identity['object_entity_ids']=sorted(p['entity_id'] for p in parts if p['role']=='object')
  ids[e['economic_action_id']]=identity
  role_audit.append(dict(item,old_participants=prior_parts,known_from=e['time']['known_from'],available_at=now))
 seen={e['record_id'] for e in g['entity']}
 g['entity'].extend(e for e in ca.entities.values() if e['record_id'] not in seen)
verb_path=R/'review/sep16_action_verb_corrections.json'
verb_audit=[]
if verb_path.exists():
 verb_review=read(verb_path);verb_map=verb_review['verb_map'];verb_seen=Counter()
 for record in g['structured_event']:
  for event in record['events']:
   old_verb=event['action']['verb']
   if old_verb in verb_map:
    event['action']['verb']=verb_map[old_verb];verb_seen[old_verb]+=1
    verb_audit.append(dict(document_id=record['document_id'],event_id=event['event_id'],old_verb=old_verb,new_verb=verb_map[old_verb],description=event['action']['description'],reason=verb_review['reason']))
 assert set(verb_seen)==set(verb_map),'A reviewed verb correction has no accepted source event'
 assert all(n==1 for n in verb_seen.values()),'Verb correction matched more than one source event'
 write(R/'day_views/20260916_partial/action_verb_correction_review.json',dict(review_version=verb_review['review_version'],events=verb_audit))
for item in plan['groups']:
 for alias in item.get('entity_aliases',[]):
  r=next(r for r in g['structured_event'] if any(e['event_id']==alias['event_id'] for e in r['events']))
  e=next(e for e in r['events'] if e['event_id']==alias['event_id'])
  oldid,newid=alias['from_entity_id'],alias['to_entity_id']
  for part in e['participants']:
   if part.get('entity_id')==oldid:
    part['entity_id']=newid;part['provenance']=dict(part['provenance'],source_type='inferred',method=item['reason'])
  for effect in e['semantic_channels']:
   if effect.get('entity_id')==oldid:effect['entity_id']=newid
  identity=copy.deepcopy(ids[e['economic_action_id']])
  for k in ['actor_entity_ids','object_entity_ids']:identity[k]=sorted({newid if x==oldid else x for x in identity[k]})
  ids[e['economic_action_id']]=identity
  aliasmaps.append(dict(alias,known_from=e['time']['known_from'],available_at=now,reason=item['reason']))
for item in plan['groups']:
 oldids=set(item['old_action_ids']);members=[e for r in g['structured_event'] for e in r['events'] if e['economic_action_id'] in oldids]
 assert members
 if item.get('required_event_ids'):
  assert {e['event_id'] for e in members}==set(item['required_event_ids']),item['key']
 identity=copy.deepcopy(ids[members[0]['economic_action_id']])
 for e in members:
  old=ids[e['economic_action_id']]
  for key in ['actor_entity_ids','object_entity_ids','event_type','event_subtype']:assert old[key]==identity[key],(item['key'],key)
 identity['scope_key']=canonical_hash(item['scope']);identity['occurrence_key']='reviewed_group:'+item['key'];newid=ident('act_',identity);ids[newid]=identity;reviews[item['key']]=item['reason']
 for e in members:
  oldscope=e['scope'];actionmaps.append({'event_id':e['event_id'],'old_action_id':e['economic_action_id'],'new_action_id':newid,'old_scope':oldscope,'reason':item['reason']})
  e['economic_action_id']=newid;e['scope']=copy.deepcopy(item['scope'])
  for x in e.get('semantic_channels',[])+e.get('quantitative_evidence',[]):
   if x.get('scope')==oldscope:x['scope']=copy.deepcopy(item['scope'])


numeric_binding_audit=[]
nb=R/'review/sep16_numeric_binding_corrections.json'
if nb.exists():
 ee={e['event_id']:e for r in g['structured_event'] for e in r['events']}
 for item in read(nb)['events']:
  e=ee[item['event_id']];mm={m['measurement_id']:m for m in e['quantitative_evidence']}
  for c in item.get('period_corrections',[]):
   m=mm[c['measurement_id']];m['period']=c['period']
   for other in e['quantitative_evidence']:
    for comp in other.get('comparisons',[]):
     if comp['reference'].get('measurement_id')==c['measurement_id']:comp['reference']['period']=c['period']
  if 'replace_policy_rate_effect_id' in item:
   old=next(f for f in e['semantic_channels'] if f['effect_id']==item['replace_policy_rate_effect_id'])
   replacements=[]
   for c in item['forecast_measurements']:
    m=mm[c['measurement_id']];m['metric']='policy_rate_change';m['period']=c['period'];m['scope']=c['scope']
    f=copy.deepcopy(old);f['effect_id']=ident('eff_',[old['effect_id'],c['measurement_id'],'root-period-direct-v1']);f['scope']=c['scope'];f['measurement_refs']=[{'measurement_id':c['measurement_id'],'role':'direct'}];f['provenance']['method']=item['reason']
    replacements.append(f)
   e['semantic_channels']=[f for f in e['semantic_channels'] if f['effect_id']!=old['effect_id']]+replacements
  numeric_binding_audit.append(item)

context_audit=[]
cp=R/'review/sep16_context_candidate_links.json'
if cp.exists():
 cr={r['document_id']:r for r in g['raw_news']}
 ce={e['event_id']:e for r in g['structured_event'] for e in r['events']}
 proof_builder=Jin10Assembly(g['raw_news'],{r['record_id']:'flash' for r in g['raw_news']},build_time=now,revision=rev)
 for item in read(cp)['links']:
  if item['event_id'] not in ce:continue
  e=ce[item['event_id']];proof=proof_builder.proof(cr[item['document_id']],item['quote'])
  if not any(v['evidence_id']==proof['evidence_id'] for v in e['evidence']):e['evidence'].append(proof)
  if item.get('scope_replace'):
   oldscope=e['scope'];e['scope']=copy.deepcopy(item['scope_replace']);identity=copy.deepcopy(ids[e['economic_action_id']]);identity['scope_key']=canonical_hash(e['scope']);ids[e['economic_action_id']]=identity
   for q in e['quantitative_evidence']+e['semantic_channels']:
    if q.get('scope')==oldscope:q['scope']=copy.deepcopy(e['scope'])
  if item.get('description_replace'):e['action']['description']=item['description_replace']
  if item.get('description_append') and item['description_append'] not in e['action']['description']:e['action']['description']+=item['description_append']
  context_audit.append(item)

for record in g['structured_event']:
 for event in record['events']:
  old=event['economic_action_id'];identity=ids[old];new=ident('act_',identity)
  if new!=old:
   ids[new]=identity
   actionmaps.append({'event_id':event['event_id'],'old_action_id':old,'new_action_id':new,'old_scope':event['scope'],'reason':'Rekey identity after explicit reviewed participant correction; no semantic change beyond recorded role audit.'})
   event['economic_action_id']=new
for r in g['structured_event']:
 old=r['record_id']
 r['document_scope']['primary_entities']=sorted({p['entity_id'] for e in r['events'] for p in e['participants'] if p.get('role')=='subject' and p.get('entity_id')})
 r['document_scope']['mentioned_entities']=sorted({p['entity_id'] for e in r['events'] for p in e['participants'] if p.get('entity_id')})
 r['recorded_at']=now;r['availability']['available_at']=now;r['extraction_meta']['generated_at']=now;r['extraction_meta']['extractor_version']=rev
 for e in r['events']:e['time']['available_at']=now
 r['record_id']=ident('rec_',[rev,old,r['events'],now])
 next(x for x in batchmap if x['batch_record_id']==old)['day_view_record_id']=r['record_id']
channels={r['source_document']['record_id']:'news' if r['document_meta']['document_type']=='news' else 'flash' for r in g['structured_event']}
a=Jin10Assembly(g['raw_news'],channels,build_time=now,revision=rev);a.identities=ids;a.group_reviews=reviews;a.finalize_actions(g['structured_event']);g['economic_action']=a.actions;g['event_cluster']=a.clusters
validation=validate(g)
out=R/'day_views/20260916_partial'
for k,rows in g.items():write(out/(k+'.json'),rows)
write(out/'numeric_binding_correction_review.json',numeric_binding_audit);write(out/'context_candidate_link_review.json',context_audit);write(out/'role_correction_review.json',role_audit);write(out/'entity_alias_review.json',aliasmaps);write(out/'validation.json',validation);write(out/'record_mapping.json',batchmap);write(out/'cross_batch_action_mapping.json',actionmaps)
manifest=read(out/'manifest.json');manifest.update(reviewed_cross_batch_groups=len(plan['groups']),main_sources=len(g['structured_event']),source_events=sum(len(r['events']) for r in g['structured_event']),economic_actions=len(g['economic_action']),input_batches=[x['path'] for x in selected],available_at=now)
write(out/'manifest.json',manifest)
info=read(out/'information_review.json');bydoc={r['document_id']:r for r in g['structured_event']};byevent={e['event_id']:e for r in g['structured_event'] for e in r['events']}
for s in info['sources']:
 r=bydoc.get(s['document_id']);s['main_record_id']=r['record_id'] if r else None;s['main_coverage']=r['extraction_meta']['coverage'] if r else None
 for c in s['candidates']:
  e=byevent.get(c.get('main_event_id'))
  if e:c['main_measurements']=e['quantitative_evidence']
  rc=next((a for a in role_audit if a['event_id']==c.get('main_event_id')),None)
  if rc:
   c['roles']=rc['information_roles'];c['consumer_role_correction']={'reason':rc['reason'],'reference':'role_correction_review.json'}
write(out/'information_review.json',info)
write(R/'progress.json',prog)
print(json.dumps({'union':result,'main_sources':len(union['structured_event']),'main_events':sum(len(x['events']) for x in union['structured_event']),'day_validation':validation},ensure_ascii=False))


import json,pathlib,zipfile
R=pathlib.Path('data/structured_events/jin10/revised_20261013');out=R/'day_views/20260916_partial'
def read(p):
 if p.name=='canonical_events.json' and (p.parent/'consumer_candidates.json').exists():p=p.parent/'consumer_candidates.json'
 if not p.exists() and p.name=='canonical_events.json':p=p.with_suffix('.jsonl')
 if p.suffix=='.jsonl':data=[json.loads(x) for x in p.read_text(encoding='utf-8').splitlines() if x.strip()]
 else:data=json.loads(p.read_text(encoding='utf-8'))
 if p.stem=='canonical_events' and any('events' not in s for s in data):
  # Explicit sidecar field aliases only; all semantic values remain authored.
  ip=p.parent/'information_review_v2.json'
  ir=json.loads(ip.read_text(encoding='utf-8'))
  im={(r['source_index'],r['candidate_index']):r for r in ir}
  for s in data:
   if 'events' in s:continue
   s['events']=s['candidates']
   for c in s['events']:
    r=im[(s['source_index'],c['candidate_index'])]
    for key in ['roles','attributes','communication_functions']:
     if key not in c and key in r:c[key]=r[key]
    c.setdefault('attribute_basis',r.get('attribute_note'))
    c.setdefault('statement',c.get('claim'))
    c.setdefault('subtype',c.get('event_subtype'))
    c.setdefault('history',r.get('incrementality'))
 return data
write=lambda p,x:p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
info=read(out/'information_review.json');numeric=read(out/'numeric_facts.json')
with zipfile.ZipFile(workspace_path('releases/jin10_completed_events_review_20261013.zip')) as z:raw=json.loads(z.read('days/20260916/support/raw_public_view.json'))
main=read(out/'structured_event.json');bydoc={r['document_id']:r for r in main};byevent={e['event_id']:e for r in main for e in r['events']}
for batch in NEW_BATCHES:
 p=R/batch;can=read(p/'canonical_events.json');assert isinstance(can,list)
 disp={x['source_index']:x for x in read(p/'source_dispositions.json')}
 for d in disp.values():
  if 'disposition' not in d:d['disposition']=d['source_disposition']
 cmap={(x['source_index'],x['candidate_index']):x.get('new_event_id') for x in read(p/'candidate_to_new_id.json')} if (p/'candidate_to_new_id.json').exists() else {}
 info['sources']=[x for x in info['sources'] if x['origin_batch']!=batch]
 for s in can:
  i=s['source_index'];r=raw[i];d=disp[i];m=bydoc.get(r['document_id'])
  dst={'source_index':i,'source_record_id':r['record_id'],'document_id':r['document_id'],'published_at_utc':r['published_at_utc'],'content_hash':r['content_hash']['value'],'main_record_id':m['record_id'] if m else None,'main_coverage':m['extraction_meta']['coverage'] if m else None,'authored_disposition':d['disposition'],'reason':d.get('reason'),'origin_batch':batch,'review_meta':s.get('review_meta',{'model':'gpt-6-sol','model_version':'gpt-6-sol'}),'candidate_count':len(s['events']),'candidates':[]}
  for c in s['events']:
   j=c['candidate_index'];e=c.get('candidate',c);q=e.get('quote') or e.get('current_quote');field=next(k for k in ['body','headline'] if q in (r.get(k)or''));start=r[field].index(q);eid=c.get('persistent_event_id') or c.get('main_event_id') or c.get('new_event_id') or cmap.get((i,j))
   explicit_ids=c.get('persistent_event_ids') or c.get('main_event_ids') or []
   if eid is None and explicit_ids:eid=explicit_ids[0]
   attrs={}
   for k in ['scheduled','forward_looking','primary_source_support','quantified','rumor']:
    v=c.get('attributes',{}).get(k,c.get('attributes',{}).get('rumor_unverified') if k=='rumor' else None)
    if isinstance(v,dict):attrs[k]={'value':v.get('value') if isinstance(v.get('value'),bool) else None,'basis':{a:b for a,b in v.items() if a!='value'}}
    else:attrs[k]={'value':v if isinstance(v,bool) else None,'basis':c.get('attribute_evidence',{}).get(k,c.get('attribute_basis'))}
   dst['candidates'].append({'candidate_key':f'20260916:{i:03d}:{j:03d}','candidate_index':j,'main_event_id':eid,'subtype':e.get('subtype'),'statement':e.get('statement',e.get('summary')),'evidence':{'source_record_id':r['record_id'],'field':field,'quote':q,'start_char':start,'end_char':start+len(q)},'roles':c.get('roles',c.get('attribution',e.get('roles'))),'information_functions':c.get('functions',c.get('communication_functions',e.get('information_functions',[]))),'attributes':attrs,'history':c.get('history'),'numeric_fact_refs':c.get('numeric_fact_ids',[]),'inline_numeric_facts':c.get('numeric_facts_v2',c.get('numeric_facts',[])),'main_measurements':byevent[eid].get('quantitative_evidence',[]) if eid else [],'gap':None if eid else c.get('gap',c.get('disposition',d['disposition']))})
   linked_ids=c.get('persistent_event_ids') or c.get('main_event_ids') or ([eid] if eid else [])
   assert (not eid and not linked_ids) or eid in linked_ids
   assert len(linked_ids)==len(set(linked_ids))
   assert set(linked_ids)<=set(byevent)
   dst['candidates'][-1]['main_event_ids']=linked_ids
   for key in ['review_decision','review_reason','reference_only','linked_prior_sources']:
    if key in c:dst['candidates'][-1][key]=copy.deepcopy(c[key])
   if c.get('reference_only') or c.get('review_decision')=='reference_only':
    assert not linked_ids, 'reference-only candidate cannot claim main projection'
    assert c.get('linked_prior_sources'), 'reference-only candidate requires explicit prior sources'
    dst['candidates'][-1]['reference_only']=True
    dst['candidates'][-1]['gap']='reference_only'
   elif not linked_ids and c.get('review_decision'):
    dst['candidates'][-1]['gap']=c['review_decision']
  assert [c['candidate_index'] for c in dst['candidates']]==list(range(dst['candidate_count']))
  info['sources'].append(dst)
 numeric['facts']=[x for x in numeric['facts'] if x['origin_batch']!=batch]
 np=p/'numeric_facts_v2.json'
 if np.exists():
  facts=read(np)
  if isinstance(facts,dict):facts=facts.get('facts',facts.get('numeric_facts',[]))
 else:facts=[json.loads(line) for line in (p/'numeric_facts_v2.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
 numeric['facts'].extend({'origin_batch':batch,'authored_numeric_fact':f} for f in facts)
info['sources'].sort(key=lambda x:x['source_index'])

context_path=R/'review/sep16_context_candidate_links.json'
if context_path.exists():
 for item in read(context_path)['links']:
  if item.get('projection_remap') is False:continue
  s=next((s for s in info['sources'] if s['source_index']==item['source_index']),None)
  if s is None:continue
  c=next(c for c in s['candidates'] if c['candidate_index']==item['candidate_index'])
  assert c['evidence']['quote']==item['quote']
  assert item['event_id'] in byevent
  c['main_event_id']=item['event_id'];c['main_event_ids']=[item['event_id']];c['main_measurements']=byevent[item['event_id']]['quantitative_evidence'];c['gap']=None
  c['main_relationship']='context_of_retained_event';c['context_link_review']='context_candidate_link_review.json'

indices=[s['source_index'] for s in info['sources']];assert len(indices)==len(set(indices))
for s in info['sources']:
 for c in s['candidates']:
  linked=c.setdefault('main_event_ids',[c['main_event_id']] if c.get('main_event_id') else [])
  assert (not linked and not c.get('main_event_id')) or c['main_event_id'] in linked
  assert len(linked)==len(set(linked)) and set(linked)<=set(byevent)
  c['main_event_projections']=[{'event_id':eid,'quantitative_evidence':byevent[eid]['quantitative_evidence']} for eid in linked]
assert {eid for s in info['sources'] for c in s['candidates'] for eid in c['main_event_ids']}==set(byevent)
for s in info['sources']:
 r=raw[s['source_index']]
 for c in s['candidates']:
  ev=c['evidence'];assert r[ev['field']][ev['start_char']:ev['end_char']]==ev['quote']
quarantine=[]
for s in info['sources']:
 if s.get('main_coverage')=='no_events':continue
 held=[c['candidate_key'] for c in s['candidates'] if not c['main_event_id']]
 if held or (not s['main_record_id'] and s['authored_disposition']!='no_events'):
  quarantine.append({k:s[k] for k in ['source_index','source_record_id','document_id','reason','authored_disposition','origin_batch']}|{'candidate_keys':held,'detail_reference':'information_review.json'})
ranges=[]
for i in indices:
 if ranges and ranges[-1][1]==i:ranges[-1][1]=i+1
 else:ranges.append([i,i+1])
check={'status':'passed','sources':len(info['sources']),'candidates':sum(s['candidate_count'] for s in info['sources']),'main_sources':len(main),'main_events':len(byevent),'all_main_events_mapped':True,'all_current_quotes_verified':True,'candidate_indices_contiguous':True,'five_named_attributes_complete':True,'labels_reclassified':False,'fresh_history_certified':False}
manifest=read(out/'manifest.json');manifest.update(source_index_ranges_half_open=ranges,sources_accounted_in_input_batches=len(indices),information_review_projection=check)
write(out/'information_review.json',info);write(out/'numeric_facts.json',numeric);write(out/'quarantined_records.json',quarantine);write(out/'frozen_sources.json',[raw[i] for i in indices]);write(out/'sidecar_validation.json',check);write(out/'manifest.json',manifest)
prog=read(R/'progress.json')
for batch in NEW_BATCHES:
 can=read(R/batch/'canonical_events.json');g=read(R/batch/'validated_records/structured_event.json')
 key=batch.removeprefix('batch_')
 old=prog['expansion_authoring_checkpoints'].get(key)
 if not old:
  prog['final_reviewed_candidate_sources_current']+=len(can);prog['final_reviewed_candidate_events_current']+=sum(len(s['events']) for s in can)
 prog['expansion_authoring_checkpoints'][key]={'sources':len(can),'candidate_events':sum(len(s['events']) for s in can),'root_integrated_sources':len(g),'root_integrated_events':sum(len(r['events']) for r in g),'history_limitations':'Original sequential checkpoints preserved; subsequent semantic QA explicit; no production PIT certification.'}
prog['current_day_view_note']=f"{len(indices)} source accounts,{check['candidates']} reviewed candidates,{len(main)} main sources,{len(byevent)} source events; partial consumer view."
prog['root_current_stage']='Sep16 accepted batches integrated into current day view; see manifest ranges. Additional batches are under review. Full9821 incomplete.'
write(R/'progress.json',prog)
print(json.dumps(check,ensure_ascii=False))

import json,pathlib,datetime
R=pathlib.Path('data/structured_events/jin10/revised_20261013');out=R/'day_views/20260916_partial'
read=lambda p:json.loads(p.read_text(encoding='utf-8'));write=lambda p,x:p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
info=read(out/'information_review.json');ev={e['event_id']:e for r in read(out/'structured_event.json') for e in r['events']};rc={r['event_id']:r for r in read(out/'role_correction_review.json')}
for s in info['sources']:
 for c in s['candidates']:
  eid=c.get('main_event_id')
  if eid in ev:c['main_measurements']=ev[eid].get('quantitative_evidence',[])
  c['main_event_projections']=[{'event_id':v,'quantitative_evidence':ev[v]['quantitative_evidence']} for v in c.get('main_event_ids',([eid] if eid else []))]
  if eid in rc:
   c['roles']=rc[eid]['information_roles'];c['consumer_role_correction']={'reason':rc[eid]['reason'],'reference':'role_correction_review.json'}
assert all(c['main_measurements']==ev[c['main_event_id']].get('quantitative_evidence',[]) for s in info['sources'] for c in s['candidates'] if c.get('main_event_id'))
write(out/'information_review.json',info)
m=read(out/'manifest.json');p=read(R/'progress.json');now=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
p['progress_updated_at_utc']=now;write(R/'progress.json',p)
w=read(R/'review/window_progress.json')
for d in w['windows']:
 if d['delivery_window']=='20260916':
  d.update(final_reviewed_candidate_sources=m['sources_accounted_in_input_batches'],main_sources=m['main_sources'],main_events=m['source_events'],reviewed_sources_without_main=m['sources_accounted_in_input_batches']-m['main_sources'],sources_not_final_reviewed=d['frozen_sources']-m['sources_accounted_in_input_batches'],all_source_dispositions_reviewed=False,full_release_complete=False,source_index_ranges_half_open=m['source_index_ranges_half_open'])
write(R/'review/window_progress.json',w)
print(json.dumps({'projection_quantitative_evidence_verified':True,'sources':m['sources_accounted_in_input_batches'],'main_events':m['source_events']},ensure_ascii=False))

