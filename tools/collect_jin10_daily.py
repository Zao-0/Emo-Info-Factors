"""Publish a fully reviewed Jin10 noon-window from immutable batch receipts."""
from copy import deepcopy
from datetime import datetime,timezone
from pathlib import Path
import argparse,hashlib,json,zipfile
from jin10_batch import WORK
from jin10_review_core import assemble,build_information,validate,partition
from cls_event_batch import ident,save,load,ROOT
from jin10_source_overlay import OVERLAY_PATH
from jin10_delivery_inputs import window_inputs, context_sources
from workspace_paths import workspace_path

KINDS=['raw_news','entity','structured_event','economic_action','event_cluster','event_episode']
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def collect(day,version='v2'):
    assert version.startswith('v') and version.isalnum()
    inputs=window_inputs(day)
    candidates,receipts,old_records=(inputs[k] for k in ['candidates','receipts','old_records'])
    raw,original_raw,channels,source_revision_bindings=(inputs[k] for k in ['raw','original_raw','channels','source_revision_bindings'])
    byraw={r['record_id']:r for r in raw};annotations={c['source_record_id']:deepcopy(c) for c in candidates}
    assert set(annotations)==set(byraw) and len(candidates)==len(raw)
    review_path=WORK/'reviews'/f'{day}_cross_source.json'
    cross=load(review_path)
    assert cross['whole_window_reviewed'] is True
    assert cross['source_hashes']=={rid:r['content_hash']['value'] for rid,r in byraw.items()}
    assert cross['candidate_sha256_by_job']=={x['job_id']:x['candidate_sha256'] for x in receipts},'Review selectors refer to a different candidate version'
    assert cross['review_meta']['model'] and cross['reason']
    links=cross.get('links',[])
    for link in links:
        assert link['kind'] in ['same_action','episode'] and link['reason'] and len(link['members'])>=2
        for member in link['members']:
            c=annotations[member['source_record_id']]['events'][member['event_index']]
            assert member['quote']==c['quote'],'Cross-review event selector changed'
            if link['kind']=='same_action':
                c.update(same_action_group=link['group'],same_action_reason=link['reason'],scope=link['scope'])
                if 'participants' in member:c['participants']=member['participants']
                for d in c['channel_decisions']:
                    if d['decision']=='emit' and d['channel_id'] in member.get('channel_entity_overrides',{}):d['entity']=member['channel_entity_overrides'][d['channel_id']]
    now=datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
    revision=f'jin10-{day}-{version}-facts-first'
    anns=[annotations[r['record_id']] for r in raw]
    groups,gate,channel_audit,reconstruction=assemble(raw,anns,channels,build_time=now,revision=revision)
    records=groups['structured_event'];out_by_doc={r['document_id']:r for r in records}
    actions={a['economic_action_id']:a for a in groups['economic_action']}
    episodes=[];link_audit=[]
    for link in links:
        selected=[(out_by_doc[byraw[m['source_record_id']]['document_id']],m['event_index']) for m in link['members']]
        members=[(r,r['events'][index]) for r,index in selected]
        ids=sorted({e['economic_action_id'] for r,e in members})
        if link['kind']=='same_action':assert len(ids)==1,'Conflicting reviewed identity: '+link['group']
        else:
            assert len(ids)>1
            epid=ident('epi_',link['group']);known=max(actions[aid]['availability']['known_from'] for aid in ids)
            episode=dict(schema_version='1.0.0-rc1',record_id=ident('rec_',[revision,'event_episode',link,now]),recorded_at=now,registry_versions=raw[0]['registry_versions'],
                event_episode_id=epid,title=link['title'],economic_action_ids=ids,independent_action_count=sum(actions[aid]['identity_status']=='resolved' for aid in ids),transitions=[],availability=dict(known_from=known,available_at=now))
            for r,e in members:
                assert 'event_episode_id' not in e or e['event_episode_id']==epid,'Event belongs to conflicting episode'
                e['event_episode_id']=epid
            for edge in link.get('transitions',[]):
                before=members[edge['from_member']];after=members[edge['to_member']]
                episode['transitions'].append(dict(from_action_id=before[1]['economic_action_id'],to_action_id=after[1]['economic_action_id'],relation=edge['relation'],
                    known_from=max(before[1]['time']['known_from'],after[1]['time']['known_from']),evidence=[dict(record_id=r['record_id'],event_id=e['event_id']) for r,e in [before,after]]))
            episodes.append(episode)
        link_audit.append(dict(group=link['group'],kind=link['kind'],reason=link['reason'],economic_action_ids=ids,
            event_refs=[dict(record_id=r['record_id'],event_id=e['event_id']) for r,e in members],known_from=max(e['time']['known_from'] for r,e in members),available_at=now))
    if episodes:groups['event_episode']=episodes
    excluded={byraw[c['source_record_id']]['document_id'] for c in anns if c.get('pit_exclusion') or c.get('source_content_gap')}
    manual={a['source_record_id']:a['information_review'] for a in anns}
    context=context_sources()
    information=build_information(raw,anns,records,manual,channels,reconstruction,excluded,context_raw=context)
    checks={'all_reviewed':validate(groups)}
    public_channels={m['public_view_record_id']:channels[m['original_record_id']] for m in reconstruction}
    empty={kind:[] for kind in ['raw_news','entity','structured_event','economic_action','event_cluster']}
    consumer=(empty if len(excluded)==len(raw) else partition(groups,excluded,public_channels,build_time=now,revision=revision)) if excluded else groups
    quarantine=partition(groups,{r['document_id'] for r in raw}-excluded,public_channels,build_time=now,revision=revision) if excluded else None
    checks['consumer']=validate(consumer)
    if quarantine:checks['quarantine']=validate(quarantine)
    destination=ROOT/'data/structured_events/jin10'/day/f'{version}_release'
    assert not destination.exists(),'Release immutable; choose a new version'
    out=WORK/'release_staging'/f'{day}_{version}_{now.replace(":", "")}'
    out.mkdir(parents=True,exist_ok=False)
    save(out/f'structured_event_{day}_{version}.json',consumer['structured_event'])
    if quarantine:save(out/'quarantined_structured_event.json',quarantine['structured_event'])
    with zipfile.ZipFile(out/'support.zip','w',zipfile.ZIP_DEFLATED) as z:
        for branch,graph in [('consumer',consumer),('quarantine',quarantine)]:
            if graph:
                for kind,rs in graph.items():
                    if kind!='structured_event':z.writestr(f'{branch}/{kind}.json',json.dumps(rs,ensure_ascii=False))
        for name,obj in [('original_raw.json',original_raw),('effective_raw.json',raw),('source_revision_bindings.json',source_revision_bindings),('candidates.json',anns),('information_review.json',information),('publication_time_reconstruction.json',reconstruction),
                         ('gate_audit.json',gate),('channel_audit.json',channel_audit),('cross_source_review.json',cross),('cross_source_audit.json',link_audit),('validation.json',checks),('input_batch_receipts.json',receipts),
                         ('input_scopes.json',inputs['scopes']),('source_envelope_revisions.json',inputs['source_envelope_revisions']),
                         ('original_revision_envelopes.json',inputs['original_revision_envelopes']),
                         ('quality_gaps.json',[{k:v for k,v in a.items() if k in ['source_record_id','unit_gaps','taxonomy_fit_gap','source_content_gap','extraction_gap','pit_exclusion','source_ambiguity','context_review']} for a in anns])]:
            z.writestr(name,json.dumps(obj,ensure_ascii=False))
        if source_revision_bindings:z.write(OVERLAY_PATH,'source_overlay.json')
        for p in [ROOT/'tools/jin10_review_core.py',ROOT/'tools/jin10_batch.py',ROOT/'tools/jin10_source_overlay.py',ROOT/'tools/jin10_delivery_inputs.py',ROOT/'tools/prepare_jin10_sept30.py',ROOT/'tools/cls_event_batch.py',Path(__file__)]:z.write(p,'tools/'+p.name)
        for directory in ['schemas','registries','ontology/v1/schemas','ontology/v1/registries','schema_validation']:
            source_directory = workspace_path(directory, root=ROOT)
            for p in source_directory.rglob('*'):
                if p.is_file() and p.suffix in ['.json','.py'] and '__pycache__' not in p.parts:z.write(p,'contract/'+directory+'/'+p.relative_to(source_directory).as_posix())
        z.write(ROOT/'workspace_paths.py','contract/workspace_paths.py')
        z.write(ROOT/'requirements-schema.txt','contract/requirements-schema.txt')
    report=dict(window=inputs['window'],cutoff_exclusive=inputs['cutoff_exclusive'],source_records=len(raw),events=sum(len(r['events']) for r in records),
        no_events=sum(not r['events'] for r in records),consumer_records=len(consumer['structured_event']),quarantined_records=len(excluded),
        cross_source_links=link_audit,validation=checks,available_at=now,model_reviewers=sorted({a['review_meta']['model'] for a in anns}),
        source_coverage='All saved input documents for this window reviewed; collection gaps are not filled by extraction.',
        historical_body_availability='Unverified publication-time reconstruction; see source mapping and quarantine.',
        old_to_new_record_ids={r['record_id']:out_by_doc[r['document_id']]['record_id'] for r in old_records},
        independent_gold_accuracy='not_measured',input_scopes=inputs['scopes'],
        input_snapshot_sha256=inputs['scopes'][0]['input_snapshot_sha256'] if len(inputs['scopes'])==1 else None)
    save(out/'coverage_and_validation.json',report)
    verifier='''"""Offline verification of this release, its hashes and closed source graphs.
Requires packages listed in support.zip/contract/requirements-schema.txt.
"""
from pathlib import Path
import hashlib,json,sys,tempfile,zipfile
base=Path(__file__).resolve().parent
manifest=json.loads((base/'release_manifest.json').read_text(encoding='utf8'))
for name,pin in manifest['artifacts'].items():
    assert hashlib.sha256((base/name).read_bytes()).hexdigest()==pin,'Changed artifact: '+name
with tempfile.TemporaryDirectory(prefix='jin10-verify-') as temporary:
    target=Path(temporary)
    with zipfile.ZipFile(base/'support.zip') as z:
        for n in z.namelist():
            p=(target/n).resolve();assert p.is_relative_to(target.resolve())
        z.extractall(target)
    sys.path.insert(0,str(target/'contract'))
    from schema_validation.validate import validate_bundle,SchemaSuite
    suite=SchemaSuite(target/'contract')
    for branch in ['consumer','quarantine']:
        directory=target/branch
        if not directory.exists():continue
        name=next(base.glob('structured_event_*_v*.json')) if branch=='consumer' else base/'quarantined_structured_event.json'
        records=[('structured_event',r) for r in json.loads(name.read_text(encoding='utf8'))]
        for p in directory.glob('*.json'):records += [(p.stem,r) for r in json.loads(p.read_text(encoding='utf8'))]
        print(branch,validate_bundle(records,suite=suite))
'''
    (out/'verify_delivery.py').write_text(verifier,encoding='utf8')
    save(out/'release_manifest.json',dict(version=revision,artifacts={p.name:sha(p) for p in out.iterdir() if p.is_file()},available_at=now))
    destination.parent.mkdir(parents=True,exist_ok=True)
    out.rename(destination)
    print(json.dumps(dict(path=str(destination),sources=len(raw),events=report['events'],quarantined=len(excluded),validation=checks),ensure_ascii=False))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('day');p.add_argument('--version',default='v2');a=p.parse_args();collect(a.day,a.version)
