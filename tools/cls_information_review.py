"""Versioned information-function sidecar, separate from the frozen RC1."""
from copy import deepcopy
from cls_revision_core import source_channel

FUNCTIONS={'fact_update','expectation_guidance','reiteration','denial_clarification','promotion_positioning','ceremonial','historical_context','public_statement'}

def projection(e):
    labels=[]
    if e['assertion'] in ['expectation','forecast','guidance'] or e['status'] in ['planned','proposed'] or e['subtype']=='forward_guidance':labels.append('expectation_guidance')
    elif e['assertion']=='fact':labels.append('fact_update')
    else:labels.append('public_statement')
    if e['verb'].startswith(('denies_','rebuts_','refutes_','clarifies_')):labels.append('denial_clarification')
    return labels

def check_manual(review,raw,all_raw):
    labels=review['communication_functions']
    assert isinstance(labels,list) and set(labels)<=FUNCTIONS and len(labels)==len(set(labels))
    for p in review['evidence']+review.get('attributions',[]):
        assert p['field'] in ['body','headline','publisher'] and p['quote'] and p['quote'] in raw[p['field']],(raw['document_id'],p)
        if 'mention' in p:
            assert p['mention'] in raw[p['field']],p
            assert p['role'] in ['speaker','described_subject','publisher'],p
    inc=review['incrementality'];assert inc['reason']
    for p in inc.get('prior_context',[]):
        earlier=all_raw[p['source_record_id']]
        assert earlier['published_at_utc']<=raw['published_at_utc'],'Future context is forbidden'
        assert p.get('known_from',earlier['published_at_utc'])==earlier['published_at_utc']
        assert p['quote'] in earlier.get(p.get('field','body'),'')

def build_information(raw,annotations,records,manual,excluded):
    byraw={r['record_id']:r for r in raw};byann={a['source_record_id']:a for a in annotations}
    earlier_by_action={};out=[]
    for r in sorted(records,key=lambda r:(r['document_meta']['published_at'],r['document_id'])):
        source=byraw[r['source_document']['record_id']];a=byann[source['record_id']]
        if source['record_id'] in manual:
            review=deepcopy(manual[source['record_id']]);check_manual(review,source,byraw)
            method='current_revision_whole_source_model_review'
        else:
            # This records what the prior source-grounded candidates support.
            # It is explicitly not a claim of a new full semantic review.
            functions=sorted({label for e in a['events'] for label in projection(e)})
            review=dict(communication_functions=functions,attributions=[dict(mention=source['publisher'],role='publisher',field='publisher',quote=source['publisher'])],
                evidence=[dict(field='body' if e['quote'] in source['body'] else 'headline',quote=e['quote']) for e in a['events']],
                incrementality=dict(status='context_missing',reason='No earlier public comparator was individually re-reviewed for this information-function projection; local first-seen does not imply market novelty.',prior_context=[]))
            method='conservative_projection_of_existing_reviewed_candidates_not_new_gold_review'
        refs=[];event_reviews=[]
        for e,c in zip(r['events'],a['events']):
            prior=earlier_by_action.get(e['economic_action_id'])
            if prior and prior['source_record_id']!=source['record_id']:refs.append(prior)
            event_functions=review['communication_functions'] if method=='current_revision_whole_source_model_review' and len(a['events'])==1 else projection(c)
            event_reviews.append(dict(event_id=e['event_id'],communication_functions=event_functions,
                labels_basis=('current whole-source manual review' if method=='current_revision_whole_source_model_review' and len(a['events'])==1 else 'existing candidate assertion/status/taxonomy/verb; context_missing unless separately documented'),
                attribution_mentions=deepcopy(c['participants']),evidence_ids=[v['evidence_id'] for v in e['evidence']],
                economic_action_id=e['economic_action_id'],new_independent_shock='not_established',
                selection_status='unassessed; downstream profile decides'))
            if r['document_id'] not in excluded:
                earlier_by_action.setdefault(e['economic_action_id'],dict(source_record_id=source['record_id'],document_id=r['document_id'],event_id=e['event_id'],
                    known_from=source['published_at_utc'],content_hash=source['content_hash']['value'],quote=c['quote'],field='body' if c['quote'] in source['body'] else 'headline',
                    availability_basis='publication_time_reconstruction; historical revision not independently verified'))
        review['review_schema_version']='cls-information-review/1.0.0'
        review.update(document_id=r['document_id'],source_record_id=source['record_id'],structured_record_id=r['record_id'],
            source_content_hash=source['content_hash']['value'],event_ids=[e['event_id'] for e in r['events']],event_reviews=event_reviews,
            source_channel=source_channel(source),source_completeness=('later_rolling_revision' if r['document_id'] in excluded else 'content_missing' if a.get('source_content_gap') else 'intact_supplied_text'),
            source_content_gap=deepcopy(a.get('source_content_gap')),published_at=source['published_at_utc'],first_received_at=source['first_received_at'],
            revision_observed_at=source['retrieved_at_utc'],reviewed_at=r['recorded_at'],review_method=method,
            gate=dict(decision=a['decision'],reason=a['reason'],importance_filter_applied=False),
            downstream_eligibility=dict(pit_quarantined=r['document_id'] in excluded,historical_revision_verified=False,information_profile_selection='separate_from_extraction'))
        if refs:
            review['same_action_prior_reports']=refs
            review['same_action_context_note']='Earlier source-pinned report for an explicitly reviewed same action; does not imply identical wording, no new detail, or global market knowledge. Do not sum duplicate action shocks.'
        out.append(review)
    return out
