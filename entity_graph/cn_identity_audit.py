"""Verify candidate legal-registration anchors against the entire original archive."""
from collections import defaultdict
import hashlib
from .production import BASE,read,write
from .store import encoded,utc_now
from .gleif_extract import zipped_rows
from .identity_review import registration_key

OUT=BASE/'canonical_v9'

def main():
    targets={x['candidate']['lei']:x for x in read(BASE/'canonical_v8/non_lei_anchor_candidates.json')}
    keys={tuple(x['candidate']['registration_key']) for x in targets.values()}
    registrations=defaultdict(list);matches=[];count=0
    for row in zipped_rows(BASE/'source_cache/gleif_lei_20231231.body'):
        count+=1;key=registration_key(row)
        if key in keys:
            registrations['|'.join(key)].append({k:row[k] for k in ('LEI','Entity.LegalName','Entity.EntityStatus','Registration.RegistrationStatus')})
        if row['LEI'] in targets:
            item=targets[row['LEI']];assert row==item['candidate']['row'],'Candidate differs from original archive'
            matches.append({'entity_id':item['entity_id'],'lei':row['LEI'],'row_sha256':hashlib.sha256(encoded(row).encode()).hexdigest(),
                            'registration_key':list(key)})
        if count%500000==0:print(count,len(matches),flush=True)
    assert len(matches)==len(targets) and len({x['lei'] for x in matches})==len(targets)
    receipt=read(BASE/'source_cache/gleif_lei_20231231.receipt.json')
    with (BASE/'source_cache'/receipt['file']).open('rb') as stream:assert hashlib.file_digest(stream,'sha256').hexdigest()==receipt['sha256']
    write(OUT/'cn_gleif_authority_audit.json',{'source_key':'gleif_lei_20231231','source_sha256':receipt['sha256'],
        'archive_rows_scanned':count,'matches':matches,'registration_lookup':registrations,'reviewed_at':utc_now()})
    print({'archive_rows':count,'candidates':len(matches),'collisions':sum(len(v)>1 for v in registrations.values())},flush=True)

if __name__=='__main__':main()
