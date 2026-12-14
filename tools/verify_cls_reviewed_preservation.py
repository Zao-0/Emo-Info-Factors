"""Verify released CLS evidence and values against frozen sources and batch receipts."""
import hashlib,json,zipfile
from datetime import datetime,timezone
from cls_event_batch import BASE,ROOT,load,save

def verify():
 manifest=load(BASE/'input_manifest.json')
 frozen=hashlib.sha256((BASE/'support/input_snapshot.zip').read_bytes()).hexdigest()
 assert frozen==manifest['frozen_input_sha256']
 for f in manifest['files']:
  assert hashlib.sha256((ROOT/f['path']).read_bytes()).hexdigest()==f['sha256'],f['path']
 with zipfile.ZipFile(BASE/'support/reviewed_support.zip') as z:
  raw={r['record_id']:r for r in json.loads(z.read('raw_news.json'))}
  receipts=json.loads(z.read('receipts.json'))
  entities=json.loads(z.read('entity.json'))
 aggregate=load(BASE/'structured_event_reviewed.json');published={r['document_id']:r for r in aggregate}
 assert len(published)==len(aggregate)==len(raw)
 batches={}
 for receipt in receipts:
  folder=BASE/'work'/receipt['job_id']
  for name,expected in receipt['artifact_sha256'].items():
   assert hashlib.sha256((folder/name).read_bytes()).hexdigest()==expected,(folder,name,'changed_since_release')
  for r in load(folder/'structured_event.json'):
   assert r['document_id'] not in batches
   batches[r['document_id']]=r
 assert batches.keys()==published.keys()
 count_events=count_measurements=count_spans=0
 def proof(ev):
  nonlocal count_spans
  r=raw[ev['document']['record_id']];loc=ev['locator'];field=loc['reference']
  assert field in ['body','headline','publisher']
  assert r[field][loc['start_char']:loc['end_char']]==ev['quote'],ev['evidence_id']
  assert ev['content_sha256']==r['content_hash']['value']==hashlib.sha256(r['body'].encode()).hexdigest()
  assert ev['known_from']==r['published_at_utc']
  if field=='publisher':assert ev['quote']==r['publisher']
  count_spans+=1
 for doc,p in published.items():
  b=batches[doc];r=raw[p['source_document']['record_id']]
  assert p['source_document']==b['source_document']
  assert p['availability']['known_from']==b['availability']['known_from']==r['published_at_utc']
  pe={e['event_id']:e for e in p['events']};be={e['event_id']:e for e in b['events']};assert pe.keys()==be.keys()
  for eid,e in pe.items():
   orig=be[eid];count_events+=1
   for field in ['action','event_status','lifecycle','conditions']:
    assert e[field]==orig[field],(eid,field)
   assert e['time']['known_from']==orig['time']['known_from']==r['published_at_utc']
   assert len(e['quantitative_evidence'])==len(orig['quantitative_evidence'])
   for m,old in zip(e['quantitative_evidence'],orig['quantitative_evidence']):
    for field in ['metric','measurement','unit','value_type','period','raw_value_text','comparisons']:
     assert m[field]==old[field],(eid,m['metric'],field)
    count_measurements+=1
   for ev in e['evidence']:proof(ev)
 for ent in entities:
  for ev in ent['evidence']:proof(ev)
 unit_audit=BASE/'support/physical_unit_repair_audit.json'
 unit_checks=denominator_checks=0
 if unit_audit.exists():
  with zipfile.ZipFile(BASE/'support/reviewed_support.zip') as z:
   source_gaps={g['source_record_id']:g for g in json.loads(z.read('quality_gaps.json'))}
  for item in load(unit_audit)['items']:
   r=published[item['document_id']]
   e=next(e for e in r['events'] if e['event_id']==item['event_id'])
   ms=[m for m in e['quantitative_evidence'] if m['metric']==item['metric']]
   assert len(ms)==1,item
   m=ms[0]
   assert m['unit']['code']=='category' and m['value_type']=='categorical',item
   assert m['raw_value_text']==item['raw_value_text'],item
   gaps=source_gaps[item['source_record_id']]['unit_gaps']
   matches=[g for g in gaps if item['original_numeric_value'] in g.get('numeric_candidates',[])
            and (not g.get('metric') or g['metric']==item['metric'])]
   assert matches and all(g.get('unit') and g.get('numeric_factor_eligible') is False for g in matches),item
   unit_checks+=1
  for item in load(unit_audit).get('denominator_items',[]):
   ms=[m for e in published[item['document_id']]['events'] for m in e['quantitative_evidence'] if m['metric']==item['metric']]
   assert len(ms)==1 and ms[0]['unit']==item['expected_unit'],item
   assert ms[0]['measurement']['value']==item['value'],item
   denominator_checks+=1
 report=load(BASE/'support/run_verification.json')
 report.update(checked_at=datetime.now(timezone.utc).isoformat(),input_snapshot_sha256=frozen,
  original_file_integrity={'files_checked':len(manifest['files']),'changed_files':0},
  physical_unit_repair_verification={'measurements_checked':unit_checks,'denominators_checked':denominator_checks,'passed':True,'checks':['Dimensional physical quantities no longer labelled count','Exact original quantity text retained','Prior numeric candidate retained in explicit non-factor-eligible unit sidecar','Dividend per-ten-shares and transaction price per-share denominators retained without changing values']},
  integrated_source_preservation={'documents':len(published),'events':count_events,'measurements':count_measurements,'exact_source_spans':count_spans,'passed':True,
   'checks':['Receipt-bound artifacts unchanged since this aggregate publication','Original source files and frozen snapshot hashes unchanged','Source revisions, event sets, action text, assertion status, conditions and publication times preserved across reconciliation','All numeric values, units, period labels, raw quantities and comparisons preserved','Every event and entity evidence span exactly matches body/headline or explicitly cited publisher metadata']},
  verification_scope_note='Full unittest suite covers shared assembler/collector changes; integrated counts describe this published snapshot. Neither schema validation nor source preservation is an independent semantic accuracy certification.')
 save(BASE/'support/run_verification.json',report)
 print(json.dumps(report['integrated_source_preservation'],ensure_ascii=False))

if __name__=='__main__':verify()
