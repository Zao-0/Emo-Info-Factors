"""Recover and verify the exact selected original revisions of the two-window replay."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import json

import pandas as pd

from workspace_paths import PROJECT_ROOT
from tools.info_factor_demo.monthly_replay import BASE


OUT = PROJECT_ROOT / 'data/info_scope_audit/structured_20261126_20261127/news'


def digest(s):
    return sha256(s.encode()).hexdigest()


def run():
    docs = pd.read_parquet(OUT/'documents.parquet')
    obs = pd.read_parquet(OUT/'observations.parquet')
    candidates = pd.read_parquet(OUT/'policy_candidates.parquet')
    summary = json.loads((OUT/'summary.json').read_bytes())
    files = summary['source_files']
    pins, spans = defaultdict(list), defaultdict(list)
    for d in docs.itertuples():
        pins[d.file].append(d)
    for o in obs.itertuples():
        for item in json.loads(o.evidence_json):
            spans[item['file']].append((o.observation_id,'claim',item))
        if isinstance(o.identity_evidence_json,str):
            s=json.loads(o.identity_evidence_json)
            if s.get('file'):
                spans[s['file']].append((o.observation_id,'stock_identity',s))

    frozen,checked,changes=[],[],[]
    source_rows_by_did = {}
    for file in sorted(set(pins)|set(spans)):
        data=(PROJECT_ROOT/file).read_bytes()
        live_hash=sha256(data).hexdigest()
        if file in files and live_hash != files[file]:
            changes.append(dict(file=file,original_file_sha256=files[file],verified_file_sha256=live_hash,
                                selected_original_rows=len(pins[file]),live_total_rows=len(json.loads(data))))
        raw=json.loads(data)
        by_id = {r['record_id']:i for i,r in enumerate(raw)}
        by_doc = defaultdict(list)
        for i,r in enumerate(raw):
            by_doc[r['document_id']].append(i)
        records={}
        def add_source(i,role,original_row):
            rr=raw[i]; key=rr['record_id']
            if key not in records:
                records[key]=dict(source_file=file,original_file_row=original_row,located_file_row=i,
                    document_id=rr['document_id'],source_record_id=key,role=role,full_text_status=rr.get('full_text_status'),
                    body_present=bool((rr.get('body') or '').strip()),body_sha256=digest(rr.get('body') or ''),
                    headline_body_sha256=digest((rr.get('headline') or '')+'\0'+(rr.get('body') or '')),
                    raw_json=json.dumps(rr,ensure_ascii=False,separators=(',',':')))
        for d in pins[file]:
            i=by_id[d.source_record_id]; rawdoc=raw[i]
            add_source(i,'publication_window',d.source_row)
            rec=records[d.source_record_id]
            assert rawdoc['document_id']==d.document_id and rec['body_sha256']==d.body_sha256 and rec['headline_body_sha256']==d.revision
            assert rawdoc.get('headline')==d.headline and rawdoc.get('published_at_original')==d.source_publication_label
            source_rows_by_did[d.document_id]=rawdoc
        for oid,role,s in spans[file]:
            did=s['document_id']; i=s['row']; choices=by_doc[did]
            def valid(j):
                if not 0<=j<len(raw): return False
                r=raw[j];text=r.get(s['field']) or ''
                return (r['document_id']==did and digest(r.get('body') or '')==s['body_sha256'] and
                        text[s['start']:s['end']]==s['quote'])
            if not valid(i):
                matches=[j for j in choices if valid(j)]
                if len(matches)!=1: raise ValueError('Cannot pin exact revision: '+oid)
                i=matches[0]
            add_source(i,'identity_support',s['row'])
            checked.append(dict(observation_id=oid,role=role,document_id=did,source_record_id=raw[i]['record_id'],
                field=s['field'],start=s['start'],end=s['end'],quote=s['quote'],source_file=file,
                original_file_row=s['row'],located_file_row=i,body_sha256=s['body_sha256']))
        frozen.extend(records.values())

    policy_spans=0
    for c in candidates.itertuples():
        source=source_rows_by_did[c.document_id]
        for p in c.matched_passages:
            assert source[p['field']][p['start']:p['end']]==p['quote']
            policy_spans+=1
    claimed={e['observation_id'] for e in checked if e['role']=='claim'}
    assert claimed==set(obs.observation_id) and len(source_rows_by_did)==summary['admitted_docs']
    master_file=BASE/'stock_master.parquet'
    master=pd.read_parquet(master_file)
    anchored=[]
    for o in obs[obs.identity_basis.eq('dated_security_master')].itertuples():
        proof=json.loads(o.identity_evidence_json)
        same=master[master.stock_id.eq(o.scope_id)&master.symbol.eq(proof['symbol'])&master.stock_name.eq(proof['name'])]
        noon=pd.Timestamp(o.trade_date+'T12:00:00+08:00')
        rows=[]
        for m in same.itertuples():
            if (pd.Timestamp(m.available_at)==pd.Timestamp(proof['available_at'])<noon and
                    str(m.name_valid_from)<=o.trade_date and (pd.isna(m.name_valid_to) or o.trade_date<str(m.name_valid_to))):
                rows.append(m)
        if not rows: raise ValueError('No original security-master identity for '+o.observation_id)
        m=rows[0]
        anchored.append(dict(observation_id=o.observation_id,trade_date=o.trade_date,stock_id=m.stock_id,
            symbol=m.symbol,stock_name=m.stock_name,available_at=str(m.available_at),name_valid_from=str(m.name_valid_from),
            name_valid_to=None if pd.isna(m.name_valid_to) else str(m.name_valid_to)))
    df=pd.DataFrame(frozen)
    assert not df.source_record_id.duplicated().any()
    df.to_parquet(OUT/'frozen_source_rows.parquet',index=False,compression='zstd')
    pd.DataFrame(checked).to_parquet(OUT/'frozen_evidence_spans.parquet',index=False,compression='zstd')
    # Re-read independently so the receipt covers the serialized deliverables.
    persisted=pd.read_parquet(OUT/'frozen_source_rows.parquet').set_index('source_record_id')
    for s in pd.read_parquet(OUT/'frozen_evidence_spans.parquet').itertuples():
        r=json.loads(persisted.at[s.source_record_id,'raw_json']); value=r.get(s.field) or ''
        assert value[s.start:s.end]==s.quote and digest(r.get('body') or '')==s.body_sha256
    selected=df[df.role.eq('publication_window')]
    content=[dict(source=k[0],status=k[1],body_present=bool(k[2]),count=int(n))
             for k,n in selected.assign(source=selected.source_file.str.split('/').str[2]).groupby(
                 ['source','full_text_status','body_present'],dropna=False).size().items()]
    audit=dict(checked_at_utc=datetime.now(timezone.utc).isoformat(),admitted_documents=len(selected),
               selected_document_ids_sha256=digest('\n'.join(sorted(source_rows_by_did))),
               checked_observations=len(claimed),checked_spans=dict(Counter(e['role'] for e in checked)),
               checked_policy_candidate_docs=len(candidates),checked_policy_spans=policy_spans,
               selected_content=content,extra_historical_source_records=len(df)-len(selected),
               current_vs_original_archive_differences=changes,relocated_source_rows=int((df.original_file_row!=df.located_file_row).sum()),
               direct_security_master_receipts=len(anchored),security_master_source=master_file.relative_to(PROJECT_ROOT).as_posix(),
               security_master_sha256=sha256(master_file.read_bytes()).hexdigest(),security_master_evidence=anchored,
               frozen_artifacts_sha256={name:sha256((OUT/name).read_bytes()).hexdigest() for name in
                                          ('frozen_source_rows.parquet','frozen_evidence_spans.parquet')},
               status='passed',method='Replay admission fixed to documents.parquet. Window records matched source record ID, document ID, original publisher timestamp, headline, body and combined revision hash. Each claim and historical name-ticker text span was checked against the serialized frozen source. No additional current document admitted.')
    (OUT/'source_freeze_receipt.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(audit,ensure_ascii=False))


if __name__=='__main__':
    run()
