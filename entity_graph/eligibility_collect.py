"""Issuer-scoped official adverse-status catalogs, never a clean-status screen.

Category identifiers are pinned to the official CNINFO search application.
Pagination must close exactly; zero category results is not proof of eligibility.
"""
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from .production import BASE, read, write
from .sources import SourceCache
from .cninfo_reports import pace

OUT=BASE/'expansion_v5'
CAT='category_tbclts_szsh;category_tszlq_szsh;'

def collect(item):
    cache=SourceCache(BASE/'source_cache');code=item['seed']['symbol']
    orgs={x['code']:x['orgId'] for x in read(cache.root/'cninfo_discovery_stock_list.body')['stockList']}
    dest=OUT/'eligibility_catalogs'/f'{code}.json'
    if dest.exists() and read(dest)['catalog_complete']:return read(dest)
    result={'entity_id':item['entity_id'],'symbol':code,'period':['2023-01-01','2026-06-30'],
            'category':CAT,'category_definition_source':'cninfo_history_js_20260923',
            'source_keys':[],'announcements':[],'catalog_complete':False,'eligibility_verified':False,
            'coverage_limit':'Only special treatment/delisting categories; no complete suspension, bankruptcy or baseline status screen.'}
    try:
        if code not in orgs:raise ValueError('No discovery org ID')
        total=None;ids=set()
        for page in range(1,101):
            key=f'cninfo_risk_catalog_{code}_{page}'
            form={'pageNum':page,'pageSize':30,'column':'szse','tabName':'fulltext','plate':'',
                  'stock':code+','+orgs[code],'searchkey':'','secid':'','category':CAT,'trade':'',
                  'seDate':'2023-01-01~2026-06-30','sortName':'time','sortType':'asc','isHLtitle':'false'}
            pace();_,body=cache.post_form(f'https://www.cninfo.com.cn/new/hisAnnouncement/query?status_scope={code}&page={page}&range=20230101_20260630',form,key=key,timeout=45)
            data=json.loads(body);result['source_keys'].append(key)
            if total is None:total=data['totalAnnouncement'];result['reported_total']=total
            if data['totalAnnouncement']!=total:raise ValueError('Catalog count changed between pages')
            rows=data.get('announcements') or []
            for row in rows:
                if row['secCode']!=code:raise ValueError('Issuer filter mismatch')
                if row['announcementId'] in ids:raise ValueError('Duplicate or repeated page')
                ids.add(row['announcementId']);result['announcements'].append({**row,'catalog_source_key':key})
            if len(ids)==total:result['catalog_complete']=True;break
            if not rows or len(ids)>total:raise ValueError('Pagination does not close')
        if not result['catalog_complete']:raise ValueError('Catalog page limit')
    except Exception as exc:result['error']=str(exc)
    write(dest,result);return result

def main():
    js=(BASE/'source_cache/cninfo_history_js_20260923.body').read_text(encoding='utf8')
    assert all(x in js for x in ('category_tbclts_szsh','特别处理和退市','category_tszlq_szsh','退市整理期'))
    targets=[x for x in read(BASE/'releases/02a-2024q1-2026q2-v4/universe.json')['entities'] if x['seed']['source_key'].startswith('csi')]
    results=[]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for future in as_completed([pool.submit(collect,x) for x in targets]):
            row=future.result();results.append(row)
            if len(results)%25==0:print({'issuers_processed':len(results),'closed_catalogs':sum(r['catalog_complete'] for r in results),'announcements':sum(len(r['announcements']) for r in results)},flush=True)
    write(OUT/'eligibility_collection.json',{'issuers':len(results),'closed_catalogs':sum(r['catalog_complete'] for r in results),'announcements':sum(len(r['announcements']) for r in results),'eligibility_verified':0,'results':results})

def download():
    cache=SourceCache(BASE/'source_cache');rows={}
    for path in (OUT/'eligibility_catalogs').glob('*.json'):
        item=read(path)
        for row in item['announcements']:rows[row['announcementId']]={**row,'entity_id':item['entity_id']}
    result=[]
    for row in rows.values():
        key='cninfo_pdf_'+row['announcementId']
        try:
            pace();receipt,pdf=cache.fetch('https://static.cninfo.com.cn/'+row['adjunctUrl'],key=key)
            if not pdf.startswith(b'%PDF'):raise ValueError('Not a PDF')
            result.append({**row,'source_key':key,'download_status':'retained','sha256':receipt['sha256']})
        except Exception as exc:result.append({**row,'source_key':key,'download_status':'failed','error':str(exc)})
    write(OUT/'risk_downloads.json',result);print({'risk_pdfs':len(result)},flush=True)

def retry_failed():
    targets={x['entity_id']:x for x in read(BASE/'releases/02a-2024q1-2026q2-v4/universe.json')['entities']}
    collection=read(OUT/'eligibility_collection.json')
    collection['results']=[r if r['catalog_complete'] else collect(targets[r['entity_id']]) for r in collection['results']]
    collection['closed_catalogs']=sum(r['catalog_complete'] for r in collection['results'])
    collection['announcements']=sum(len(r['announcements']) for r in collection['results'])
    write(OUT/'eligibility_collection.json',collection)
    from .production import WORK
    evidence=read(WORK/'eligibility_evidence.json')
    refreshed={r['entity_id']:r for r in collection['results']}
    for row in evidence['catalogs']:
        result=refreshed[row['entity_id']]
        row.update(state='category_catalog_count_closed' if result['catalog_complete'] else 'category_catalog_incomplete',source_keys=result['source_keys'],result_count=len(result['announcements']))
    evidence['catalog_counts'].update(count_closed=collection['closed_catalogs'],adverse_announcements=collection['announcements'])
    write(WORK/'eligibility_evidence.json',evidence)
    print(evidence['catalog_counts'],flush=True)

if __name__=='__main__':main()
