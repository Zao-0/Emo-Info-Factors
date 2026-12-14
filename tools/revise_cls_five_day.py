"""Versioned, source-preserving five-day revision; never execute annotation code."""
import argparse,copy,hashlib,json,shutil,sys
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
from cls_event_batch import ROOT,BASE,load,save
from cls_revision_core import assemble,reconcile,partition,validate,source_channel,REVISION
from cls_revision_units import normalize
from cls_information_review import build_information,check_manual

WORK=ROOT/'data/structured_events/cls/_revision_work/20260101_20260105_v2'
OUT=ROOT/'data/structured_events/cls/revisions/20260101_20260105_v2'
EXCLUDED={'doc_cls_detail_2248134'}

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def readl(path):return [json.loads(s) for s in path.read_text(encoding='utf8').splitlines() if s.strip()]
def writel(path,rows):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(''.join(json.dumps(r,ensure_ascii=False,separators=(',',':'))+'\n' for r in rows),encoding='utf8')
def counts(records):
    events=[e for r in records for e in r['events']]
    return dict(sources=len(records),events=len(events),coverage=dict(Counter(r['extraction_meta']['coverage'] for r in records)),
        document_types=dict(Counter(r['document_meta']['document_type'] for r in records)),
        coverage_update=sum(e['taxonomy']['event_subtype']=='coverage_update' for e in events),
        measurements=sum(len(e['quantitative_evidence']) for e in events),
        events_with_channels=sum(bool(e['semantic_channels']) for e in events),effects=sum(len(e['semantic_channels']) for e in events))

def prepare():
    raw=load(WORK/'raw_news.json');old=load(WORK/'baseline_candidates.json');byraw={r['record_id']:r for r in raw}
    baseline=load(WORK/'baseline_manifest.json')
    for p,digest in baseline['source_files'].items():assert sha(Path(p))==digest,'Historical release changed: '+p
    annotations={a['source_record_id']:copy.deepcopy(a) for a in old};manual={};reviews=[]
    negatives={a['source_record_id'] for a in old if a['decision']=='exclude'}
    for n in range(1,4):
        rows=readl(WORK/f'no_events_review_{n}.jsonl')
        assigned={x['raw']['record_id'] for x in load(WORK/f'no_events_input_{n}.json')}
        assert len(rows)==len(assigned) and {x['source_record_id'] for x in rows}==assigned
        reviews.extend(rows)
    assert len(reviews)==len(negatives)==334 and {r['source_record_id'] for r in reviews}==negatives
    reviews.extend(readl(WORK/'known_case_reviews.jsonl'))
    taxonomy=WORK/'taxonomy_reviews.jsonl'
    taxonomy_rows=readl(taxonomy) if taxonomy.exists() else []
    taxonomy_ids={x['source_record_id'] for x in taxonomy_rows}
    reviews.extend(taxonomy_rows)
    assert len(reviews)==len({r['source_record_id'] for r in reviews}),'Conflicting manual replacements'
    for review in reviews:
        rid=review['source_record_id'];r=byraw[rid]
        assert review['content_hash']==r['content_hash']['value']
        check_manual(review['information_review'],r,byraw)
        a=annotations[rid]
        for key,value in review.items():
            if key!='information_review':a[key]=copy.deepcopy(value)
        # Replace an old taxonomy-gap claim if the concrete taxonomy now fits.
        if not any(e['subtype']=='coverage_update' for e in a['events']):a.pop('taxonomy_fit_gap',None)
        if a['events']:
            a['coverage']='partial' if a.get('source_content_gap') or a.get('extraction_gap') else 'complete'
        else:a['coverage']='no_events';a.pop('missing_reason',None)
        a['whole_source_read']=True
        a['review_origin']='GPT-6 Sol High' if rid in negatives or rid in taxonomy_ids else 'GPT-6 Astra coordinator'
        a['review_meta']=dict(model='GPT-6 Sol' if a['review_origin']=='GPT-6 Sol High' else 'GPT-6 Astra',model_version='current-session-review')
        manual[rid]=review['information_review']
    unit_review_path=WORK/'unit_normalization_review.json'
    unit_reviews=load(unit_review_path) if unit_review_path.exists() else None
    if isinstance(unit_reviews,dict):unit_reviews=unit_reviews['reviews']
    annotations=list(annotations.values());unit_audit=normalize(annotations,unit_reviews)
    for item in unit_audit:
        source=byraw[item['source_record_id']]
        item.update(document_id=source['document_id'],source_content_hash=source['content_hash']['value'])
    annotations,episodes,cross=reconcile(annotations,raw,old,load(BASE/'support/cross_batch_reviews.json'))
    return raw,old,annotations,manual,reviews,unit_audit,episodes,cross,baseline

def build(check_only=False):
    if not check_only:assert (WORK/'unit_normalization_review.json').exists(),'Unit migrations require source-context review before publication'
    raw,old,annotations,manual,reviews,unit_audit,episodes,cross,baseline=prepare()
    now=datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')
    groups,gates,channels=assemble(raw,annotations,episodes,now)
    validation={'all_sources':validate(groups)}
    public=partition(groups,EXCLUDED);quarantine=partition(groups,{r['document_id'] for r in raw}-EXCLUDED)
    validation['published']=validate(public);validation['quarantine']=validate(quarantine)
    information=build_information(raw,annotations,groups['structured_event'],manual,EXCLUDED)
    before=load(BASE/'structured_event_reviewed.json')
    qa=dict(revision=REVISION,built_at=now,scope=['20260101','20260105'],before=counts(before),after_all_sources=counts(groups['structured_event']),
        after_default_consumption=counts(public['structured_event']),quarantine=counts(quarantine['structured_event']),
        no_events_review=dict(reviewed=334,retained=sum(r['decision']=='retain' for r in reviews[:334]),excluded=sum(r['decision']=='exclude' for r in reviews[:334])),
        unit_normalizations=len(unit_audit),unit_normalization_rules=dict(Counter(x['normalization']['rule'] for x in unit_audit)),
        unit_migration_review=(dict(candidate_measurements=load(WORK/'unit_normalization_review.json')['audit_count'],
            accepted=load(WORK/'unit_normalization_review.json')['accept_count'],deferred=load(WORK/'unit_normalization_review.json')['reject_count'])
            if (WORK/'unit_normalization_review.json').exists() else dict(status='not_completed')),
        source_channels=dict(Counter(source_channel(r) for r in raw)),information_review_methods=dict(Counter(r['review_method'] for r in information)),
        cross_source_reviews=dict(Counter(x['status'] for x in cross)),validation=validation,
        taxonomy_review=dict(report_examples_full_source_reviewed=2,additional_sources_screened=106,additional_sources_full_reviewed=20,
            additional_replaced_sources=len(reviews)-336,additional_sources_kept_with_written_reason=8,
            scope_note='Targeted review of 147 coverage_update keyword candidates in 106 sources, not an exhaustive semantic recertification of all fallback events.'),
        limitations=['Not an independent semantic gold certification; unchanged retained candidates were not all reread this revision.',
            'Information labels on unchanged records are conservative deterministic projections, not new whole-source model judgments.',
            'No historical immutable body verification or exhaustive global novelty assessment; unknown context stays context_missing.',
            'Unsupported physical units remain lossless categorical quantities plus unit-gap sidecar; proposed registry changes are not deployed.',
            'Additional dates after January 5 remain outside this revision.'])
    if check_only:print(json.dumps(qa,ensure_ascii=False,indent=2));return
    assert not (OUT/'manifest.json').exists(),'Published revision exists; choose a new version rather than overwrite'
    dates=sorted({r['published_at_bjt'][:10].replace('-','') for r in raw});datafiles=[]
    for day in dates:
        docs={r['document_id'] for r in public['raw_news'] if r['published_at_bjt'][:10].replace('-','')==day}
        relative=f'data/structured_events_{day}.json';datafiles.append(relative)
        save(OUT/relative,[r for r in public['structured_event'] if r['document_id'] in docs])
        save(OUT/f'support/raw_news/{day}.json',[r for r in public['raw_news'] if r['document_id'] in docs])
    for key,rows in public.items():
        if key not in ['raw_news','structured_event']:save(OUT/f'support/{key}.json',rows)
    for key,rows in quarantine.items():save(OUT/f'audit/quarantine/{key}.json',rows)
    writel(OUT/'support/candidates.jsonl',annotations);save(OUT/'support/episode_reviews.json',episodes)
    writel(OUT/'support/information_review.jsonl',information)
    writel(OUT/'audit/manual_reviews.jsonl',reviews);writel(OUT/'audit/gate_audit.jsonl',gates);writel(OUT/'audit/channel_audit.jsonl',channels)
    save(OUT/'audit/cross_source_review.json',cross);writel(OUT/'audit/unit_normalizations.jsonl',unit_audit)
    save(OUT/'audit/baseline_manifest.json',baseline)
    save(OUT/'audit/pit_exclusions.json',dict(policy_version='cls-pit-exclusions/1.0.0',default='deny_excluded_sources',excluded_sources=[dict(
        document_id='doc_cls_detail_2248134',source_record_id=quarantine['raw_news'][0]['record_id'],content_hash=quarantine['raw_news'][0]['content_hash']['value'],
        reason='Rolling article body includes updates through January 30 while publication metadata dates it January 5. Historical January 5 body is unverified.',
        disposition='physically separated from data/ and support/raw_news; loader checks exclusion policy and rejects contaminated data')]))
    oldmap={r['document_id']:r for r in before};amap={a['source_record_id']:a for a in annotations};oldamap={a['source_record_id']:a for a in old};rawmap={r['record_id']:r for r in raw}
    changes=[];sourceindex=[]
    for r in groups['structured_event']:
        prev=oldmap[r['document_id']];rid=r['source_document']['record_id'];src=rawmap[rid]
        changes.append(dict(document_id=r['document_id'],source_record_id=rid,source_content_hash=src['content_hash']['value'],
            previous_record_id=prev['record_id'],new_record_id=r['record_id'],candidate_changed=amap[rid]!=oldamap[rid],
            before_coverage=prev['extraction_meta']['coverage'],after_coverage=r['extraction_meta']['coverage'],
            before_event_ids=[e['event_id'] for e in prev['events']],after_event_ids=[e['event_id'] for e in r['events']],
            before_subtypes=[e['taxonomy']['event_subtype'] for e in prev['events']],after_subtypes=[e['taxonomy']['event_subtype'] for e in r['events']],
            document_type_change=[prev['document_meta']['document_type'],r['document_meta']['document_type']],
            revised_reason=amap[rid]['reason'] if rid in manual else None,unit_normalization_count=sum(x['source_record_id']==rid for x in unit_audit),
            pit_quarantined=r['document_id'] in EXCLUDED))
        sourceindex.append(dict(document_id=r['document_id'],source_record_id=rid,structured_record_id=r['record_id'],content_hash=src['content_hash']['value'],
            published_at=src['published_at_utc'],source_channel=source_channel(src),location='quarantine' if r['document_id'] in EXCLUDED else 'data',
            source_day=src['published_at_bjt'][:10].replace('-','')))
    writel(OUT/'audit/change_log.jsonl',changes);writel(OUT/'support/source_index.jsonl',sourceindex)
    gaps=[]
    for a in old:
        if not a.get('unit_gaps'):continue
        rid=a['source_record_id'];normal=[x for x in unit_audit if x['source_record_id']==rid]
        quantities=[dict(event_index=i,measurement_index=j,metric=m['metric'],raw=m['raw'],value=m['value'],unit=m['unit'],value_type=m['value_type'],
            period=m.get('period'),label=m.get('label'),reference_period_type=m.get('reference_period_type'),comparisons=m.get('comparisons',[]))
            for i,e in enumerate(a['events']) for j,m in enumerate(e.get('measurements',[]))]
        gaps.append(dict(source_record_id=rid,document_id=rawmap[rid]['document_id'],source_content_hash=a['content_hash'],original_unit_gaps=a['unit_gaps'],
            original_quantities=quantities,applied_registered_unit_normalizations=normal,
            status='reviewed_inventory; apply only explicitly listed registered-unit normalizations; remaining candidates pending versioned contract change',
            unresolved_numeric_factor_eligible=False,qualifier_policy='Keep original raw bound/approximation/range and actual/prior/consensus roles; categorical values are not numeric arithmetic inputs.'))
    assert len(gaps)==208
    writel(OUT/'audit/unit_gap_review.jsonl',gaps)
    save(OUT/'audit/quality_gaps.json',[dict(source_record_id=a['source_record_id'],**{k:a[k] for k in ['taxonomy_fit_gap','unit_gaps','source_content_gap','extraction_gap'] if k in a}) for a in annotations if any(k in a for k in ['taxonomy_fit_gap','unit_gaps','source_content_gap','extraction_gap'])])
    save(OUT/'audit/QA.json',qa)
    save(OUT/'audit/rebuild_settings.json',dict(build_time=now,excluded_document_ids=sorted(EXCLUDED),episode_reviews='support/episode_reviews.json'))
    for name in ['unit_registry_proposal.json','unit_registry_proposal.md','taxonomy_review_log.json','unit_normalization_review.json']:
        if (WORK/name).exists():shutil.copy2(WORK/name,OUT/'audit'/name)
    print(json.dumps(qa,ensure_ascii=False,indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--check-only',action='store_true');args=parser.parse_args();build(args.check_only)
