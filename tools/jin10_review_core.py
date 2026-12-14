"""Deterministic Jin10 adapter for facts-first RC1 review candidates.

The saved Jin10 envelopes describe collection availability.  Assembly uses a
separate publication-time reconstruction with new immutable record IDs and an
explicit mapping back to the untouched saved records.  Candidate annotations
remain pinned to the saved IDs and hashes; only private copies are rebound.
"""
from copy import deepcopy
from datetime import datetime

from cls_event_batch import Assembly,ident,validate_bundle


INFORMATION_FUNCTIONS={
    'fact_update','expectation_guidance','reiteration','denial_clarification',
    'promotion_positioning','ceremonial','historical_context','public_statement'
}
STREAMS={'flash':'flash_news','news':'news'}


def _instant(value):
    return datetime.fromisoformat(value.replace('Z','+00:00'))


def _require_build(build_time,raw):
    assert build_time and build_time.endswith('Z'),'A stable UTC build_time is required'
    built=_instant(build_time)
    for r in raw:
        assert built>=_instant(r['published_at_utc']),'Build precedes publication'
        assert built>=_instant(r['retrieved_at_utc']),'Build precedes saved retrieval'


def _check_streams(raw,source_channels):
    ids={r['record_id'] for r in raw}
    assert set(source_channels)==ids,'Source stream map must cover exactly the saved raw record IDs'
    assert set(source_channels.values())<=set(STREAMS),'Jin10 source stream must be flash or news'
    for r in raw:assert r.get('source')=='jin10','Jin10 adapter received a non-Jin10 source'


def publication_time_reconstruction(raw,*,build_time,revision):
    """Return copied publication-time raw views and an auditable ID mapping.

    The input envelopes, record IDs, content fields, and hashes are never
    mutated.  This is a public-information reconstruction and does not claim
    the collected revision was operationally available at publication time.
    """
    assert revision,'A nonempty reconstruction revision is required'
    _require_build(build_time,raw)
    seen=set();views=[];audit=[]
    for original in raw:
        assert original['record_id'] not in seen,'Duplicate saved raw record ID'
        seen.add(original['record_id'])
        view=deepcopy(original)
        # This public-information branch is not an append-only operational
        # revision. Its predecessors (including invalid old content hashes)
        # remain pinned in the separate recovery audit, outside this graph.
        view.pop('supersedes_record_id',None)
        view.pop('revision_of',None)
        public_id=ident('rec_',[revision,'publication-time-view',original['record_id'],original['published_at_utc'],build_time])
        view['record_id']=public_id
        view['recorded_at']=build_time
        view['availability']={'known_from':original['published_at_utc'],'available_at':build_time}
        views.append(view)
        audit.append(dict(
            document_id=original['document_id'],original_record_id=original['record_id'],
            public_view_record_id=public_id,original_known_from=original['availability']['known_from'],
            original_available_at=original['availability']['available_at'],
            known_from=original['published_at_utc'],available_at=build_time,
            content_sha256=original['content_hash']['value'],
            saved_revision_of=original.get('revision_of'),
            saved_supersedes_record_id=original.get('supersedes_record_id'),
            reason=('Publication-time reconstruction branch. The saved envelope and content hash remain unchanged; '
                    'this view does not prove that the collected revision was operationally available at publication.')))
    return views,audit


class Jin10Assembly(Assembly):
    """Source-bound Assembly whose time, revision, and stream map are explicit."""
    source_name='jin10'
    source_type='newswire'
    entity_namespace='jin10-source-local'
    outlet_id='jin10'
    prompt_version='01C-jin10-direct-revision-20261013'

    def __init__(self,raw,source_channels,*,build_time,revision):
        _check_streams(raw,source_channels)
        _require_build(build_time,raw)
        assert revision,'A nonempty extractor revision is required'
        self.source_channels=dict(source_channels)
        self.now=build_time
        self.revision=revision
        self.extractor_version=revision
        self.entity_snapshot_version='jin10-source-local-'+revision
        self.clustering_method_version='reviewed-source-preserving-'+revision
        super().__init__(raw)
        self.now=build_time

    def record(self,raw,annotation):
        review=annotation.get('review_meta')
        assert isinstance(review,dict) and review.get('model') and review.get('model_version'),'Jin10 candidates require review_meta model and model_version'
        channel=self.source_channels[raw['record_id']]
        self.document_type=STREAMS[channel]
        result=super().record(raw,annotation)
        result['record_id']=ident('rec_',[self.revision,raw['record_id'],annotation,channel,self.now])
        self.gate[-1]['structured_record_id']=result['record_id']
        return result


def _rebind_annotations(raw,annotations,mapping):
    original={r['record_id']:r for r in raw}
    byid={a['source_record_id']:a for a in annotations}
    assert len(byid)==len(annotations),'Duplicate candidate source_record_id'
    assert set(byid)==set(original),'Candidate/source coverage mismatch'
    public={m['original_record_id']:m['public_view_record_id'] for m in mapping}
    rebound=[]
    for r in raw:
        candidate=byid[r['record_id']]
        assert candidate['content_hash']==r['content_hash']['value'],'Candidate source content hash changed'
        copy=deepcopy(candidate);copy['source_record_id']=public[r['record_id']]
        rebound.append(copy)
    return rebound


def assemble(raw,annotations,source_channels,*,build_time,revision):
    """Assemble one complete reviewed source set into a closed RC1 graph.

    Returns ``(groups, gate_audit, channel_audit, source_reconstruction)``.
    ``source_channels`` is keyed by saved raw record ID and must be derived by
    the caller from the input filenames, never from collection scope topics.
    """
    _check_streams(raw,source_channels)
    views,mapping=publication_time_reconstruction(raw,build_time=build_time,revision=revision)
    candidates=_rebind_annotations(raw,annotations,mapping)
    public_channels={m['public_view_record_id']:source_channels[m['original_record_id']] for m in mapping}
    a=Jin10Assembly(views,public_channels,build_time=build_time,revision=revision)
    byid={r['record_id']:r for r in views}
    records=[a.record(byid[c['source_record_id']],c) for c in candidates]
    a.finalize_actions(records)
    original_by_public={m['public_view_record_id']:m['original_record_id'] for m in mapping}
    for item in a.gate:item['original_source_record_id']=original_by_public[item['source_record_id']]
    for item in a.audits:item['original_source_record_id']=original_by_public[item['source_record_id']]
    groups={'raw_news':views,'structured_event':records,'entity':list(a.entities.values()),
        'economic_action':a.actions,'event_cluster':a.clusters}
    return groups,a.gate,a.audits,mapping


def validate(groups):
    """Run the full frozen RC1 closed-bundle validator."""
    return validate_bundle([(kind,row) for kind,rows in groups.items() for row in rows])


def partition(groups,excluded_document_ids,source_channels,*,build_time,revision):
    """Rebuild a closed Jin10 action/cluster view for selected documents."""
    excluded=set(excluded_document_ids)
    records=deepcopy([r for r in groups['structured_event'] if r['document_id'] not in excluded])
    documents={r['document_id'] for r in records}
    raw=[r for r in groups['raw_news'] if r['document_id'] in documents]
    channels={r['record_id']:source_channels[r['record_id']] for r in raw}
    a=Jin10Assembly(raw,channels,build_time=build_time,revision=revision)
    a.identities={x['economic_action_id']:x['identity'] for x in groups['economic_action']}
    a.group_reviews={x['identity']['occurrence_key'].removeprefix('reviewed_group:'):x['identity_explanation']
        for x in groups['economic_action'] if x['identity']['occurrence_key'].startswith('reviewed_group:')}
    a.finalize_actions(records)
    result=dict(raw_news=raw,structured_event=records,economic_action=a.actions,event_cluster=a.clusters,
        entity=[e for e in groups['entity'] if e['evidence'][0]['document']['document_id'] in documents])
    action_ids={e['economic_action_id'] for r in records for e in r['events']}
    selected_actions={action['economic_action_id']:action for action in a.actions}
    event_pins={(r['record_id'],e['event_id']) for r in records for e in r['events']}
    episodes=[]
    for original in groups.get('event_episode',[]):
        if not set(original['economic_action_ids'])<=action_ids:continue
        episode=deepcopy(original)
        # A reviewed action can have only one surviving report in this branch.
        episode['independent_action_count']=sum(selected_actions[aid]['identity_status']=='resolved'
            for aid in episode['economic_action_ids'])
        # Keep a reviewed transition only when its original evidence survives.
        episode['transitions']=[edge for edge in episode['transitions'] if all(
            (pin['record_id'],pin['event_id']) in event_pins for pin in edge['evidence'])]
        episode['availability']={
            'known_from':max([selected_actions[aid]['availability']['known_from'] for aid in episode['economic_action_ids']]
                +[edge['known_from'] for edge in episode['transitions']]),
            'available_at':build_time}
        episode['recorded_at']=build_time
        episode['record_id']=ident('rec_',[revision,'partitioned-episode',original['record_id'],
            sorted(event_pins),episode['independent_action_count'],episode['transitions'],build_time])
        episodes.append(episode)
    episode_ids={ep['event_episode_id'] for ep in episodes}
    for r in records:
        for e in r['events']:
            if e.get('event_episode_id') not in episode_ids:e.pop('event_episode_id',None)
    if episodes:result['event_episode']=episodes
    return result


def _span(raw,pin):
    assert pin['field'] in ['body','headline','publisher'] and pin['quote']
    text=raw[pin['field']];start=pin['start_char'];end=pin['end_char']
    assert isinstance(start,int) and isinstance(end,int) and 0<=start<end<=len(text)
    assert text[start:end]==pin['quote'],(raw['document_id'],pin)
    return text


def check_manual_information(review,raw,all_raw):
    """Validate a source-specific independent information-function review."""
    assert review.get('whole_source_read') is True
    meta=review.get('review_meta',{})
    assert meta.get('model') and meta.get('model_version')
    labels=review['communication_functions']
    assert isinstance(labels,list) and set(labels)<=INFORMATION_FUNCTIONS and len(labels)==len(set(labels))
    assert review['evidence'],'Manual information review requires direct source evidence'
    for pin in review['evidence']+review.get('attributions',[]):
        _span(raw,pin)
        if 'mention' in pin:
            assert pin['mention'] in pin['quote']
            assert pin['role'] in ['speaker','described_subject','publisher']
    incrementality=review['incrementality'];assert incrementality.get('status') and incrementality.get('reason')
    for pin in incrementality.get('prior_context',[]):
        earlier=all_raw[pin['source_record_id']]
        _span(earlier,pin)
        assert earlier['published_at_utc']<=raw['published_at_utc'],'Future context is forbidden'
        assert pin.get('known_from',earlier['published_at_utc'])==earlier['published_at_utc']


def build_information(raw,annotations,records,manual,source_channels,reconstruction,excluded_document_ids=None,*,context_raw=None):
    """Build the Jin10 information-function sidecar from mandatory manual review.

    ``raw`` and candidate/manual keys use saved record IDs.  ``records`` use
    public-view IDs.  No labels are projected from event status or taxonomy.
    """
    _check_streams(raw,source_channels)
    excluded=set(excluded_document_ids or [])
    byraw={r['record_id']:r for r in raw};byann={a['source_record_id']:a for a in annotations}
    if context_raw is None:context={}
    elif isinstance(context_raw,dict):context=dict(context_raw)
    else:context={r['record_id']:r for r in context_raw}
    assert all(key==value['record_id'] for key,value in context.items()),'Context raw mapping key mismatch'
    for key in set(context)&set(byraw):assert context[key]==byraw[key],'Context raw conflicts with selected source'
    all_raw=dict(context);all_raw.update(byraw)
    assert set(byann)==set(byraw),'Information candidates/source coverage mismatch'
    assert set(manual)==set(byraw),'Every Jin10 source requires an independent manual information review'
    public_to_original={m['public_view_record_id']:m['original_record_id'] for m in reconstruction}
    assert set(public_to_original)=={r['source_document']['record_id'] for r in records}
    byrecord={public_to_original[r['source_document']['record_id']]:r for r in records}
    out=[]
    for original_id,source in sorted(byraw.items(),key=lambda item:(item[1]['published_at_utc'],item[1]['document_id'])):
        review=deepcopy(manual[original_id]);check_manual_information(review,source,all_raw)
        record=byrecord[original_id];candidate=byann[original_id]
        result=dict(review)
        result['review_schema_version']='jin10-information-review/1.0.0'
        event_reviews=[]
        assert len(record['events'])==len(candidate['events']),'Structured/candidate event count mismatch'
        for event,event_candidate in zip(record['events'],candidate['events']):
            functions=event_candidate.get('information_functions',[])
            assert isinstance(functions,list) and set(functions)<=INFORMATION_FUNCTIONS and len(functions)==len(set(functions))
            event_reviews.append(dict(event_id=event['event_id'],communication_functions=deepcopy(functions),
                labels_basis=('independent event-specific manual annotation' if 'information_functions' in event_candidate else
                    'document-level review only; event-specific function not separately annotated'),
                evidence_ids=[v['evidence_id'] for v in event['evidence']],economic_action_id=event['economic_action_id'],
                new_independent_shock='not_established',selection_status='unassessed; downstream profile decides'))
        result.update(document_id=source['document_id'],original_source_record_id=original_id,
            public_view_record_id=record['source_document']['record_id'],structured_record_id=record['record_id'],
            source_content_hash=source['content_hash']['value'],event_ids=[e['event_id'] for e in record['events']],
            event_reviews=event_reviews,
            source_channel=source_channels[original_id],
            source_completeness='content_missing' if candidate.get('source_content_gap') else 'intact_supplied_text',
            source_content_gap=deepcopy(candidate.get('source_content_gap')),published_at=source['published_at_utc'],
            first_received_at=source['first_received_at'],revision_observed_at=source['retrieved_at_utc'],
            reviewed_at=record['recorded_at'],review_method='independent_current_revision_whole_source_manual_review',
            gate=dict(decision=candidate['decision'],reason=candidate['reason'],importance_filter_applied=False),
            downstream_eligibility=dict(pit_quarantined=source['document_id'] in excluded,
                historical_revision_verified=False,information_profile_selection='separate_from_extraction'))
        out.append(result)
    return out
