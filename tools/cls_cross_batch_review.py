"""Apply explicit coordinator-reviewed cross-source identities, never similarity guesses."""
from copy import deepcopy
from cls_event_batch import Assembly,ident,canonical_hash

def apply_reviews(groups,candidates,reviews,channel_audits=None,assembly_cls=Assembly):
    if not reviews:return groups,[]
    raw={r['document_id']:r for r in groups['raw_news']}
    records={r['document_id']:r for r in groups['structured_event']}
    annotations={d:deepcopy(candidates[raw[d]['record_id']]) for d in raw}
    changed=set();audit=[];episode_reviews=[]
    for review in reviews:
        assert review['reason'] and len(review['members'])>=2
        docs={m['document_id'] for m in review['members']}
        if not docs<=records.keys():
            audit.append(dict(group=review['group'],status='pending_missing_source',missing_documents=sorted(docs-records.keys())))
            continue
        for member in review['members']:
            doc=member['document_id'];ann=annotations[doc]
            assert ann['content_hash']==member['content_hash'], 'Cross-review source revision changed'
            matches=[c for c in ann['events'] if ident('evt_',[raw[doc]['record_id'],c['subtype'],c['verb'],c['summary'],c['quote']])==member['event_id']]
            assert len(matches)==1, 'Cross-review event selector is stale or ambiguous'
            c=matches[0]
            if review.get('kind','same_action')=='same_action':
                c['scope']=review['scope'];c['same_action_group']=review['group'];c['same_action_reason']=review['reason']
                # Overrides are explicit source-grounded roles, not a fuzzy resolver.
                if 'participants' in member:c['participants']=deepcopy(member['participants'])
                for channel in c['channel_decisions']:
                    if channel['decision']=='emit' and channel['channel_id'] in member.get('channel_entity_overrides',{}):
                        channel['entity']=member['channel_entity_overrides'][channel['channel_id']]
            else:assert review['kind']=='episode'
            changed.add(doc)
        if review.get('kind')=='episode':episode_reviews.append(review)
        audit.append(dict(group=review['group'],kind=review.get('kind','same_action'),status='applied',reason=review['reason'],members=review['members'],scope=review.get('scope')))
    if not changed:return groups,audit
    a=assembly_cls(list(raw.values()))
    a.identities={x['economic_action_id']:x['identity'] for x in groups['economic_action']}
    for x in groups['economic_action']:
        key=x['identity']['occurrence_key']
        if key.startswith('reviewed_group:'):a.group_reviews[key[len('reviewed_group:'):]]=x['identity_explanation']
    for doc in sorted(changed):records[doc]=a.record(raw[doc],annotations[doc])
    if channel_audits is not None:
        # Reassembled roles/effect owners must agree with the published audit;
        # keep the original batch audit untouched on disk.
        replacements={x['event_id']:x for x in a.audits}
        channel_audits[:]=[replacements.get(x['event_id'],x) for x in channel_audits]
    a.finalize_actions(list(records.values()))
    episodes=[]
    action_lookup={x['economic_action_id']:x for x in a.actions}
    for review in episode_reviews:
        chosen=[];epid=ident('epi_',review['group'])
        for m in review['members']:
            r=records[m['document_id']];e=next(e for e in r['events'] if e['event_id']==m['event_id']);e['event_episode_id']=epid
            chosen.append((r,e))
        ids=sorted({e['economic_action_id'] for r,e in chosen})
        assert len(ids)>1,'Different-action episode must not duplicate a same-action group'
        ep=a.base('event_episode',review['group']);ep.update(event_episode_id=epid,title=review['title'],economic_action_ids=ids,
            independent_action_count=sum(action_lookup[x]['identity_status']=='resolved' for x in ids),transitions=[],
            availability=dict(known_from=max(action_lookup[x]['availability']['known_from'] for x in ids),available_at=a.now))
        for edge in review.get('transitions',[]):
            before=chosen[edge['from_member']];after=chosen[edge['to_member']]
            ep['transitions'].append(dict(from_action_id=before[1]['economic_action_id'],to_action_id=after[1]['economic_action_id'],relation=edge['relation'],
                known_from=max(before[1]['time']['known_from'],after[1]['time']['known_from']),evidence=[dict(record_id=r['record_id'],event_id=e['event_id']) for r,e in [before,after]]))
        episodes.append(ep)
    # Keep only current entity profiles for revised source documents.
    entities=[x for x in groups['entity'] if x['evidence'][0]['document']['document_id'] not in changed]
    entities.extend(a.entities.values())
    result=dict(groups,entity=entities,structured_event=list(records.values()),economic_action=a.actions,event_cluster=a.clusters)
    if episodes:result['event_episode']=episodes
    for entry in audit:
        if entry['status']!='applied':continue
        current=[]
        for m in entry['members']:
            r=records[m['document_id']];e=next(e for e in r['events'] if e['event_id']==m['event_id'])
            current.append(dict(record_id=r['record_id'],event_id=e['event_id'],economic_action_id=e['economic_action_id']))
        if entry['kind']=='same_action':assert len({x['economic_action_id'] for x in current})==1, 'Reviewed group still differs in actor/object/type; needs explicit correction'
        entry['current_events']=current
        entry['known_from']=max(records[m['document_id']]['availability']['known_from'] for m in entry['members'])
        entry['available_at']=a.now
    return result,audit
