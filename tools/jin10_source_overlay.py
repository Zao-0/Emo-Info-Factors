"""Immutable saved-cache source revisions; never modifies frozen queue slots."""
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import hashlib,json,sys,zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from schema_validation.validate import SchemaSuite,canonical_hash

WORK=ROOT/'data/structured_events/jin10/_work/through_20260929_v1'
OVERLAY_PATH=WORK/'recovery/source_overlay_v1.json'
OVERLAY_SHA256='b6b0b3f3f414ea31d3e2846b117d2eaef2f6f53ea669221700eea032a1479760'

def load(p):return json.loads(p.read_text(encoding='utf8'))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def text_sha(s):return hashlib.sha256(s.encode('utf8')).hexdigest()

def materialize():
    assert not OVERLAY_PATH.exists(),'Overlay is immutable'
    design=load(WORK/'reviews/source_recovery_integration.json')
    pins={}
    for key in ['queue','source_audit','source_recovery','source_cache_snapshot']:
        x=design['observed_inputs'][key];p=WORK/x['path']
        assert sha(p)==x['sha256'],key+' changed'
        pins[x['path']]=x['sha256']
    q=load(WORK/'queue.json');pins['input_snapshot.zip']=q['input_snapshot_sha256']
    assert sha(WORK/'input_snapshot.zip')==pins['input_snapshot.zip']
    original={r['record_id']:r for d in q['raw_sha256'] for r in load(WORK/'raw'/f'{d}.json')}
    rec=load(WORK/'recovery/source_recovery.json')
    recovered={x['original_record']['record_id']:x for x in rec['entries']}
    accepted=load(WORK/'coordinator_acceptance.json')['jobs'];suite=SchemaSuite()
    now=datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
    entries=[]
    with zipfile.ZipFile(WORK/'recovery/source_cache_snapshot.zip') as z:
        for planned in design['planned_effective_mappings']:
            m=deepcopy(planned);jid=m['job_id'];rid=m['queued_record_id'];old=original[rid]
            assert not (WORK/'candidates'/f'{jid}.jsonl').exists(),jid+' already annotated'
            assert not (WORK/'batches'/jid).exists() and jid not in accepted
            assert not (WORK/'batch_revisions'/jid).exists()
            r=deepcopy(old);r['record_id']=m['effective_record_id'];r['recorded_at']=now
            r['supersedes_record_id']=rid;r['revision_of']={'document_id':old['document_id'],'record_id':rid}
            r['availability']['available_at']=now
            # Keep the saved envelope's conservative receipt time. Run-level
            # collection time is audit evidence, not an invented response time.
            if m['mode']=='body_recovery':
                x=recovered[rid];d=x['saved_detail_response'];payload=z.read(d['path'])
                assert hashlib.sha256(payload).hexdigest()==m['evidence_file_sha256']
                rawdata=json.loads(payload)['structuredContent']['data']
                assert str(rawdata['id'])==old['source_reference']
                assert rawdata['content']==d['body'] and rawdata['title']==d['title']
                r.update(body=d['body'],headline=d['title'],full_text_status='retained',retention_basis='Exact bytes of saved Jin10 detail response: '+d['path'])
                m['cache_member']=d['path'];m['collection_time_evidence']=x['collection_run_evidence']
                m['individual_response_retrieved_at_utc']=None
            else:
                assert old['source_reference']=='230458'
                r.pop('body',None);r['full_text_status']='metadata_only'
            r['content_hash']={'algorithm':'sha256','basis':m['content_hash_basis'],'value':m['effective_content_sha256']}
            assert text_sha(r[m['content_hash_basis'].removesuffix('_utf8')])==m['effective_content_sha256']
            expected='rec_'+canonical_hash(['jin10-source-overlay-v1',rid,m['mode'],m['effective_content_sha256'],m['evidence_file_sha256']])[:24]
            assert expected==r['record_id']
            m['queued_content_sha256']=old['content_hash']['value']
            m['queued_recomputed_content_sha256']=text_sha(old[old['content_hash']['basis'].removesuffix('_utf8')])
            m['document_id']=old['document_id'];m['source_channel']=q['origins'][rid]
            m['source_content_gap']=('Saved detail body contains only punctuation, with no recoverable article text.' if old['source_reference']=='230466' else 'No saved article body.' if old['source_reference']=='230458' else None)
            m['certified_negative_eligible']=not bool(m['source_content_gap'])
            suite.validate('raw_news',r);suite.semantic('raw_news',r)
            entries.append(dict(binding=m,raw=r))
    assert len(entries)==19 and len({x['raw']['record_id'] for x in entries})==19
    overlay=dict(schema_version='jin10-source-overlay/1.0.0',materialized_at=now,input_pins=pins,entries=entries,
        counts=dict(queue_slots=9996,recovered_body_bytes=18,usable_recovered_bodies=17,corrupt_recovered_bodies=1,metadata_hash_corrections=1),
        timestamp_policy='Original normalized envelope receipt time retained conservatively; exact per-response retrieval time unavailable. Public-time view remains an explicitly unverified reconstruction.',
        design_deviations=['230466 saved body has punctuation only; force source_content_gap.', 'Public reconstruction removes append-only revision refs into invalid original hashes; standalone overlay retains those refs, and audit preserves the full revision chain.'])
    OVERLAY_PATH.write_text(json.dumps(overlay,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'path':str(OVERLAY_PATH),'sha256':sha(OVERLAY_PATH),'entries':len(entries)}))

def read_overlay():
    assert OVERLAY_SHA256,'Overlay has not been activated'
    assert sha(OVERLAY_PATH)==OVERLAY_SHA256,'Source overlay changed'
    overlay=load(OVERLAY_PATH)
    for name,pin in overlay['input_pins'].items():assert sha(WORK/name)==pin,'Overlay evidence changed: '+name
    return overlay

def resolve(raw,origins):
    """Return effective rows, stream map, and changed-slot bindings."""
    overlay=read_overlay();index={e['binding']['queued_record_id']:e for e in overlay['entries']}
    result=[];streams={};bindings=[]
    for old in raw:
        entry=index.get(old['record_id'])
        r=deepcopy(entry['raw'] if entry else old)
        if entry:
            assert old['document_id']==r['document_id'] and old['content_hash']['value']==entry['binding']['queued_content_sha256']
            bindings.append(deepcopy(entry['binding']))
        result.append(r);streams[r['record_id']]=origins[old['record_id']]
    return result,streams,bindings

if __name__=='__main__':materialize()
