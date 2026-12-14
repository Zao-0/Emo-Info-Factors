"""Read only a manifest-bound release; PIT exclusions are mandatory."""
import argparse,hashlib,json
from pathlib import Path
from datetime import datetime

def load_release(root,dates=None,cutoff=None,mode='public_information_reconstruction'):
    root=Path(root).resolve()
    manifest=json.loads((root/'manifest.json').read_text(encoding='utf8'))
    if manifest.get('release_status')!='ready_for_review':raise ValueError('Incomplete release')
    if mode not in ['public_information_reconstruction','operational_replay']:raise ValueError('Unknown replay mode')
    def verified(relative):
        p=(root/relative).resolve()
        if not p.is_relative_to(root):raise ValueError('Manifest path escapes release')
        digest=manifest['files'].get(relative)
        if not digest or hashlib.sha256(p.read_bytes()).hexdigest()!=digest:raise ValueError('Missing or changed manifest-bound artifact: '+relative)
        return json.loads(p.read_text(encoding='utf8'))
    policy=verified('audit/pit_exclusions.json')
    excluded={x['document_id'] for x in policy['excluded_sources']}
    if set(manifest['pit_excluded_document_ids'])!=excluded:raise ValueError('PIT policy mismatch')
    chosen=manifest['data_files']
    if dates is not None:
        wanted=set(dates);available={Path(p).stem.removeprefix('structured_events_') for p in chosen}
        if not wanted<=available:raise ValueError('Requested day not in this release')
        chosen=[p for p in chosen if Path(p).stem.removeprefix('structured_events_') in wanted]
    records=[];cut=datetime.fromisoformat(cutoff.replace('Z','+00:00')) if cutoff else None
    if cut and cut.tzinfo is None:raise ValueError('Cutoff requires a timezone')
    for relative in chosen:
        for r in verified(relative):
            if r['document_id'] in excluded:raise ValueError('Quarantined source present in consumer data')
            key='known_from' if mode=='public_information_reconstruction' else 'available_at'
            if cut and datetime.fromisoformat(r['availability'][key].replace('Z','+00:00'))>cut:continue
            records.append(r)
    return records

def select_events(records,information_rows,profile='all_extracted'):
    """Optional downstream selection; never changes source extraction records."""
    if profile not in ['all_extracted','reported_facts','communications']:raise ValueError('Unknown information profile')
    lookup={ev['event_id']:ev for row in information_rows for ev in row['event_reviews']}
    for r in records:
        for e in r['events']:
            tags=set(lookup[e['event_id']]['communication_functions'])
            if profile=='reported_facts' and 'fact_update' not in tags:continue
            if profile=='communications' and not tags & {'expectation_guidance','public_statement','reiteration','denial_clarification','promotion_positioning'}:continue
            yield e

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('release',type=Path);p.add_argument('--date',action='append');p.add_argument('--cutoff');p.add_argument('--mode',default='public_information_reconstruction')
    args=p.parse_args();r=load_release(args.release,args.date,args.cutoff,args.mode)
    print(json.dumps({'records':len(r),'events':sum(len(x['events']) for x in r),'mode':args.mode,'note':'Publication-time reconstruction does not certify an immutable historical revision.'},ensure_ascii=False))
