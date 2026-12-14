"""Official GLEIF field-change history; no present-day state backfilling.

GLEIF's 2021-01-19 Search 2.0 release documents historical old/new field values
and change dates since 2018. Change-log dates are conservatively usable at the
END of their UTC day. Baseline old-value mismatches quarantine an update.
"""
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
from threading import Lock
import time
from .production import *
from .sources import SourceCache

PREFIX='/lei:LEIData/lei:LEIRecords/lei:LEIRecord/lei:Entity/lei:'
FIELDS={'LegalName':'Entity.LegalName','EntityStatus':'Entity.EntityStatus','LegalJurisdiction':'Entity.LegalJurisdiction','LegalAddress/lei:Country':'Entity.LegalAddress.Country','EntityExpirationDate':'Entity.EntityExpirationDate'}
_lock=Lock();_last=[0.0]


def scoped_events(rows):
    return [x for x in rows if '2024-01-01'<=x['attributes']['date'][:10]<='2026-06-30']


def apply_changes(state, events):
    """Apply explicit old/new pairs only; return accepted IDs and rejected rows."""
    accepted=[];rejected=[]
    for event in events:
        a=event['attributes'];field=a['field']
        if not field.startswith(PREFIX):continue
        key=FIELDS.get(field[len(PREFIX):])
        if not key:continue
        if (a['valueOld'] or '')!=(state.get(key) or ''):
            rejected.append(event);continue
        state[key]=a['valueNew'];accepted.append(event['id'])
    return accepted,rejected


def download(universe):
    cache=SourceCache(BASE/'source_cache');outdir=WORK/'field_history';outdir.mkdir(exist_ok=True)
    def run(item):
        lei=item.get('lei')
        if not lei:return None
        target=outdir/(lei+'.json')
        if target.exists():return read(target)
        url=f'https://api.gleif.org/api/v1/lei-records/{lei}/field-modifications?page[size]=200&sort=-date'
        page=1;events=[];sources=[]
        try:
            while url:
                key=f'gleif_history_{lei}_{page}'
                if not (cache.root/(key+'.receipt.json')).exists():
                    with _lock:
                        time.sleep(max(0,1.25-(time.monotonic()-_last[0])));_last[0]=time.monotonic()
                receipt,body=cache.fetch(url,key=key,timeout=35)
                data=json.loads(body);rows=data['data'];sources.append(key)
                events.extend(scoped_events(rows))
                if not rows or min(x['attributes']['date'] for x in rows)<'2024-01-01':break
                url=data.get('links',{}).get('next');page+=1
            result={'lei':lei,'entity_id':item['entity_id'],'status':'retrieved','source_keys':sources,'events':events}
            write(target,result);print('history',lei,len(events),flush=True);return result
        except Exception as e:
            result={'lei':lei,'entity_id':item['entity_id'],'status':'failed','error':str(e)}
            print('history-failed',lei,str(e),flush=True);return result
    with ThreadPoolExecutor(max_workers=4) as executor:
        rows=list(executor.map(run,[x for x in universe if x.get('lei')]))
    write(outdir/'download_status.json',rows)


def ingest(store,universe):
    work=WORK;outdir=work/'field_history';unresolved=[];summaries=[]
    latest={r['entity_id']:r for _,r in store.records('entity')}
    for item in universe:
        lei=item.get('lei');path=outdir/(str(lei)+'.json')
        if not lei or not path.exists():continue
        history=read(path);state=deepcopy(item['gleif_row']);groups=defaultdict(list)
        for event in history['events']:groups[event['attributes']['date'][:10]].append(event)
        old=latest[item['entity_id']];updates=0
        for date,events in sorted(groups.items()):
            known=date+'T23:59:59.999999Z'
            already_ingested=old['temporal']['known_from']>=known
            accepted,rejected=apply_changes(state,events)
            for event in rejected:
                a=event['attributes']
                unresolved.append({'entity_id':item['entity_id'],'modification_id':event['id'],'reason':'baseline_or_change_chain_old_value_mismatch','field':a['field'],'date':a['date']})
            if not accepted or already_ingested:continue
            # Resolve the retained page actually containing each accepted event.
            sources=[]
            for source_key in history['source_keys']:
                doc=read(BASE/'source_cache'/(source_key+'.body'))
                if set(accepted)&{x['id'] for x in doc['data']}:
                    pinned=sorted(set(accepted)&{x['id'] for x in doc['data']})
                    sources+=provenance(source_key,'gleif',known,'modification_ids='+','.join(pinned))['external_sources']
            candidate=deepcopy(old);candidate.update(recorded_at=utc_now(),supersedes_record_id=old['record_id'])
            candidate['temporal'].update(known_from=known,available_at=candidate['recorded_at'])
            candidate['canonical_name']=state['Entity.LegalName']
            candidate['status']='active' if state['Entity.EntityStatus']=='ACTIVE' else 'inactive'
            expiry=state.get('Entity.EntityExpirationDate')
            if candidate['status']=='inactive' and expiry:
                candidate['temporal']['valid_to']={'precision':'instant','value':expiry}
            if old['canonical_name']!=candidate['canonical_name'] and old['canonical_name'] not in {a['name'] for a in candidate['aliases']}:
                candidate['aliases'].append({'name':old['canonical_name'],'language':'und','alias_type':'former'})
            candidate['provenance']['external_sources']+=sources
            candidate['profile']['provenance']=deepcopy(candidate['provenance'])
            candidate['profile']['description']={'text':f"Historical legal entity {lei}; legal jurisdiction {state.get('Entity.LegalJurisdiction') or 'unknown'}, legal-address country {state.get('Entity.LegalAddress.Country') or 'unknown'}. Source change dates are GLEIF publication observations, not corporate economic-effective dates. Exchange eligibility and operating exposure remain unresolved.",'provenance':deepcopy(candidate['provenance'])}
            candidate['record_id']=record_id('entity',candidate)
            with store.transaction():store.append('entity',candidate)
            old=candidate;updates+=1
        total=sum(r['entity_id']==item['entity_id'] and any('#modification_ids=' in s['reference'] for s in r['provenance']['external_sources']) for _,r in store.records('entity'))
        summaries.append({'lei':lei,'history_events':len(history['events']),'admitted_profile_revisions':total,'new_revisions_this_run':updates})
    write(work/'field_history_ingestion.json',{'entities':summaries,'unresolved':unresolved,'tracked_fields':FIELDS,'scope':'legal-name/status/jurisdiction/address-country; other fields retained but not admitted'})


def main():
    import sys
    work=WORK;u=read(work/'universe.json')['entities']
    if '--ingest-only' not in sys.argv:download(u)
    if '--download-only' in sys.argv:return
    store=GraphStore(work/'graph.sqlite',CONTRACT_ROOT);ingest(store,u);store.close()


if __name__=='__main__':main()
