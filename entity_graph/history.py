"""GLEIF quarter vintages, restricted to the configured entities and parents.

Accounting consolidation is retained as a distinct unresolved contract fact.
It is intentionally NOT converted to RC1 subsidiary_of/owned_by: the source
does not establish the exact legal/operating-control meaning of those edges.
"""
from collections import defaultdict
from copy import deepcopy
from .production import *


def semantic_entity(r):
    # Source provenance is not a state change. LEI administrative renewal status
    # is retained in the source ledger but never confused with exchange status.
    return {k:r[k] for k in ('canonical_name','aliases','status')}


def process_vintage(key, date, store, universe):
    rows_path=WORK/(key+'.selected.json')
    lei_to_entity={x['lei']:x['entity_id'] for x in universe if x.get('lei')}
    if rows_path.exists():rows=read(rows_path)
    else:
        rows=[]
        for row in zipped_rows(BASE/'source_cache'/(key+'.body')):
            if row['LEI'] in lei_to_entity:rows.append(row)
        write(rows_path,rows)
    latest={r['entity_id']:r for _,r in store.records('entity')}
    known=date+'T23:59:59.999999Z';changes=0
    with store.transaction():
        for row in rows:
            eid=lei_to_entity[row['LEI']]
            candidate=make_gleif(row,key,known,eid)
            old=latest[eid]
            if old['temporal']['known_from']>known:continue
            # Do not replace independently reported industries with missing LEI
            # fields. Preserve field-level provenance for the earlier assertion.
            if 'industry' in old['profile']:continue
            if semantic_entity(candidate)==semantic_entity(old):continue
            candidate['supersedes_record_id']=old['record_id']
            candidate['record_id']=record_id('entity',candidate)
            store.append('entity',candidate);latest[eid]=candidate;changes+=1
    return {'source_key':key,'known_from':known,'matched_entities':len(rows),'changed_profiles':changes,'source_completeness':'quarterly_vintage_only_intraperiod_changes_not_exhaustive'}


def consolidation_vintage(key,date,universe):
    leis={x['lei'] for x in universe if x.get('lei')}
    out=[]
    for row in zipped_rows(BASE/'source_cache'/(key+'.body')):
        if row['Relationship.StartNode.NodeID'] in leis or row['Relationship.EndNode.NodeID'] in leis:
            out.append({'source_key':key,'known_from':date+'T23:59:59.999999Z','status':'unresolved_contract_gap','reason':'RC1 has no accounting_consolidation relationship type; no equity, voting or legal control inference','source_row':row})
    return out


def main():
    work=WORK;u=read(work/'universe.json')['entities'];store=GraphStore(work/'graph.sqlite',CONTRACT_ROOT)
    status_path=work/'history_ingestion.json';status=read(status_path) if status_path.exists() else []
    done={r['source_key'] for r in status}
    for year in (2024,2025,2026):
        for month in range(3,13 if year<2026 else 7,3):
            import calendar
            compact=f'{year}{month:02d}{calendar.monthrange(year,month)[1]:02d}';date=compact[:4]+'-'+compact[4:6]+'-'+compact[6:]
            key='gleif_lei2_'+compact
            if not (BASE/'source_cache'/(key+'.receipt.json')).exists():break
            if key not in done:
                item=process_vintage(key,date,store,u);status.append(item);write(status_path,status);print(item,flush=True)
    rr=[]
    for path in sorted((BASE/'source_cache').glob('gleif_rr_*.receipt.json')):
        key=path.name.replace('.receipt.json','');compact=key.rsplit('_',1)[1]
        if not compact.isdigit():continue
        date=compact[:4]+'-'+compact[4:6]+'-'+compact[6:]
        rr.extend(consolidation_vintage(key,date,u))
    write(work/'accounting_consolidation_unresolved.json',rr)
    store.close()


if __name__=='__main__':main()
