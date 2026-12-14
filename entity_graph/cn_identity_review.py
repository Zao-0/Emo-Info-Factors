"""Close bounded legal-ID reviews only while the admitted proof is uncontested."""
from collections import defaultdict,Counter
from .production import BASE,WORK,CONTRACT_ROOT,read,write
from .store import GraphStore,utc_now,encoded
from .canonical_audit import legal_key
from .field_history import PREFIX,scoped_events

OUT=BASE/'canonical_v9'
REG_PREFIX='/lei:LEIData/lei:LEIRecords/lei:LEIRecord/lei:Registration/lei:'
IDENTITY_FIELDS={PREFIX+x for x in ('LegalName','EntityStatus','EntityExpirationDate',
    'RegistrationAuthority/lei:RegistrationAuthorityID','RegistrationAuthority/lei:RegistrationAuthorityEntityID')}

def identity_changes(history):
    return [r for r in history['events'] if r['attributes']['valueOld']!=r['attributes']['valueNew'] and (
        r['attributes']['field'] in IDENTITY_FIELDS or
        r['attributes']['field']==REG_PREFIX+'RegistrationStatus' and r['attributes']['valueNew'] in ('DUPLICATE','ANNULLED') or
        r['attributes']['field'].startswith(PREFIX+'OtherEntityNames/') and not '/@' in r['attributes']['field'] and '@' not in r['attributes']['field'] or
        r['attributes']['field'].startswith(PREFIX+'TransliteratedOtherEntityNames/') and '@' not in r['attributes']['field'])]

def verify_history(history):
    events=[];complete=False
    for key in history['source_keys']:
        doc=read(BASE/'source_cache'/(key+'.body'));rows=doc['data'];events.extend(scoped_events(rows))
        assert all(r['attributes']['lei']==history['lei'] for r in rows)
        complete=not rows or min(r['attributes']['date'] for r in rows)<'2024-01-01' or not doc.get('links',{}).get('next')
    assert complete and events==history['events'],'Incomplete or modified legal history'

def conflicts_and_current(store,cutoff):
    state=store.select('entity',known_at=cutoff,include_inactive=True);names=defaultdict(set)
    for r in state:
        for name in [r['canonical_name']]+[a['name'] for a in r['aliases'] if a['alias_type']=='legal']:names[legal_key(name)].add(r['entity_id'])
    return {r['entity_id']:r for r in state},set().union(*(v for v in names.values() if len(v)>1)) if names else set()

def main():
    from schema_validation.validate import ROOT
    if WORK.name!='production_work_v14':raise RuntimeError('Fresh v9 work required')
    if (WORK/'cn_identity_review.json').exists():raise RuntimeError('Never overwrite completed reviews')
    anchors=read(WORK/'registered_identity_anchors.json');histories={}
    for anchor in anchors:
        history=read(OUT/'field_history'/(anchor['lei']+'.json'));verify_history(history)
        histories[anchor['lei']]=history
    old=read(WORK/'closed_scope_reviews.json');original_report=read(WORK/'canonical_identity_review.json')
    quarters=read(ROOT/'config/entity_graph_history_2024q1_2026q2.json')['snapshot_policy']['quarters']
    store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT,readonly=True);reviews=[];new_reviews=[];pending=[];now=utc_now()
    old_lookup={(r['entity_id'],r['quarter']):r for r in old};anchor_map={r['entity_id']:r for r in anchors}
    pending_lookup={(r['entity_id'],r['quarter']):r for r in original_report['pending']}
    universe=read(WORK/'universe.json')['entities']
    for q in quarters:
        cutoff=q['knowledge_cutoff'];current,conflicts=conflicts_and_current(store,cutoff)
        for item in universe:
            eid=item['entity_id'];key=(eid,q['quarter']);reason=None
            if eid in conflicts:reason='contemporaneous_legal_alias_collision'
            elif key in old_lookup:
                row=old_lookup[key];assert current[eid]['record_id'] in row['evidence_record_ids'];reviews.append(row);continue
            elif eid in anchor_map:
                anchor=anchor_map[eid];history=histories[anchor['lei']]
                if anchor['identity_known_from']>cutoff:reason='registered_identity_proof_not_yet_known'
                elif eid not in current:reason='no_contemporaneous_entity_assertion'
                elif 'unresolved_full_annual_retrieval' in anchor['unresolved']:reason='full_annual_retrieval_not_complete'
                elif any(isinstance(x,dict) and anchor['proof']['known_from']<=x['known_from']<=cutoff for x in anchor['unresolved']):
                    reason='later_annual_version_identity_not_confirmed'
                elif any(e['attributes']['date'][:10]+'T23:59:59.999999Z'<=cutoff for e in identity_changes(history)):
                    reason='later_identity_or_alias_change_requires_reconciliation'
                else:
                    row={'entity_id':eid,'quarter':q['quarter'],'area':'canonical_identity','state':'complete_supported',
                        'reviewed_at':now,'knowledge_cutoff':cutoff,'evidence_record_ids':sorted({anchor['record_id'],current[eid]['record_id']}),
                        'review_method':'cninfo_exact_registered_identity_bridge',
                        'coverage_boundary':'Exact issuer legal name and security code in dated full annual report, explicit issuer registration section and checksum, original GLEIF archive equality and full registrar-ID collision audit. Complete retained field history screened for subsequent legal-identity and alias changes; such changes remain pending. No name-only join, listing, ownership or control inference.',
                        'authority':{'lei':anchor['lei'],'registration_authority_id':anchor['registration_key'][0],
                                     'registration_entity_id':anchor['registration_key'][1]},
                        'history_source_keys':history['source_keys']}
                    reviews.append(row);new_reviews.append(row);continue
            else:reason=pending_lookup[key]['reason']
            pending.append({'entity_id':eid,'quarter':q['quarter'],'reason':reason})
    store.close()
    write(WORK/'closed_scope_reviews.json',reviews)
    write(WORK/'canonical_identity_review.json',{**original_report,'reviewed_at':now,'closed_entity_quarters':len(reviews),
        'distinct_core_entities_with_closed_review':len({r['entity_id'] for r in reviews}),'pending_entity_quarters':len(pending),'pending':pending,
        'by_quarter':[{'quarter':q['quarter'],'closed_canonical_reviews':sum(r['quarter']==q['quarter'] for r in reviews),
                       'pending_canonical_reviews':sum(r['quarter']==q['quarter'] for r in pending)} for q in quarters]})
    write(WORK/'cn_identity_review.json',{'closed_entity_quarters':len(new_reviews),
        'distinct_core_entities':len({r['entity_id'] for r in new_reviews}),'histories':list(histories.values()),
        'subsequent_identity_changes':[{'lei':lei,'events':identity_changes(h)} for lei,h in histories.items() if identity_changes(h)],
        'pending_reasons':dict(Counter(r['reason'] for r in pending)),'reviewed_at':now,
        'ignored_history_fields':'Addresses, jurisdiction and renewal changes do not establish a change of legal identity; this review asserts neither geography nor current LEI renewal status.'})
    print({'total_closed':len(reviews),'new_CN_closed':len(new_reviews),'CN_entities':len({r['entity_id'] for r in new_reviews})},flush=True)

if __name__=='__main__':main()
