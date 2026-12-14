"""Complete per-issuer discovery of full historical mainland annual reports.

Current search metadata is not historical business evidence. Actual dated report
bytes and issuer/period identity must be checked separately before admission.
"""
import argparse,json,re,time
from concurrent.futures import ThreadPoolExecutor,as_completed
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo
from .production import BASE,read,write
from .sources import SourceCache
from .cninfo_reports import pace

OUT=BASE/'full_annual_history'
PARENT=BASE/'releases/02a-2024q1-2026q2-v10'

def full_report_year(title):
    text=re.sub(r'\s|<[^>]+>','',title)
    for year,last in ((2022,'二'),(2023,'三'),(2024,'四'),(2025,'五')):
        for zero in ('零','〇','○'):text=text.replace('二'+zero+'二'+last,str(year))
    if not any(word in text for word in ('年度报告','年报')):return None
    if any(word in text for word in ('摘要','英文','英语','公告','取消','审计','社会责任','环境','问询','回复','说明','独立董事','监事会','董事会工作','H股')):return None
    years=set(re.findall(r'202[2-5]',text))
    return int(next(iter(years))) if len(years)==1 else None

def catalog():
    cache=SourceCache(BASE/'source_cache')
    items=[r for r in read(PARENT/'universe.json')['entities'] if r['seed']['source_key'].startswith('csi')]
    assert len(items)==650
    org={r['code']:r['orgId'] for r in read(cache.root/'cninfo_discovery_stock_list.body')['stockList']}
    def collect(item):
        code=item['seed']['symbol'];destination=OUT/'catalogs'/(code+'.json')
        if destination.exists():return read(destination)
        result={'entity_id':item['entity_id'],'code':code,'rows':[],'catalog_keys':[],'state':'pending'}
        try:
            page=1;total=None;announcements={}
            while True:
                key=f'cninfo_full_annual_history_{code}_{page}'
                url=f'https://www.cninfo.com.cn/new/hisAnnouncement/query?full_annual_history={code}&page={page}'
                form={'pageNum':page,'pageSize':30,'column':'szse','tabName':'fulltext','plate':'',
                    'stock':code+','+org[code],'searchkey':'','secid':'','category':'category_ndbg_szsh;',
                    'trade':'','seDate':'2023-01-01~2026-06-30','sortName':'time','sortType':'asc','isHLtitle':'false'}
                for attempt in range(3):
                    try:
                        pace();_,body=cache.post_form(url,form,key=key,timeout=55);break
                    except (OSError,TimeoutError):
                        if attempt==2:raise
                        time.sleep(2*(attempt+1))
                data=json.loads(body);result['catalog_keys'].append(key)
                if total is None:total=data['totalAnnouncement']
                assert total==data['totalAnnouncement'],'Changing catalog total'
                rows=data.get('announcements') or []
                fresh=set()
                for row in rows:
                    assert row['secCode']==code,'Cross-issuer catalog row'
                    if row['announcementId'] not in announcements:fresh.add(row['announcementId'])
                    announcements[row['announcementId']]={**row,'catalog_source_key':key}
                if not data.get('hasMore') or not rows:break
                assert fresh,'Repeated search page'
                page+=1
                assert page<=60,'Issuer catalog unexpectedly exceeds bounded pagination'
            result.update(totalAnnouncement=total,unique_announcements=len(announcements),catalog_count_consistent=len(announcements)==total)
            result['all_titles']=[{'announcementId':r['announcementId'],'title':r['announcementTitle']} for r in announcements.values()]
            assert result['catalog_count_consistent'],'Catalog count does not close'
            for row in announcements.values():
                year=full_report_year(row['announcementTitle'])
                if row['adjunctType']!='PDF' or year is None:continue
                date=datetime.fromtimestamp(row['announcementTime']/1000,ZoneInfo('Asia/Shanghai')).date().isoformat()
                assert '/'+date+'/' in row['adjunctUrl'],'Publication metadata/path date mismatch'
                assert '2023-01-01'<=date<='2026-06-30','Out-of-period source publication'
                result['rows'].append({**row,'report_year':year,'publication_date':date,'source_key':'cninfo_pdf_'+row['announcementId']})
            result['state']='catalog_retained'
        except Exception as exc:result.update(state='unresolved',error=str(exc))
        write(destination,result);return result
    results=[]
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures=[pool.submit(collect,item) for item in items]
        for future in as_completed(futures):
            r=future.result();results.append(r);print(len(results),r['code'],r['state'],len(r['rows']),r.get('error',''),flush=True)
    report={'issuer_count':len(items),'catalogs':sorted(results,key=lambda r:r['code']),
        'complete_annual_content_review':False,'source_scope':'Mainland 650 core candidates; full annual fiscal years 2022–2025, disclosures through 2026-06-30.'}
    write(OUT/'catalog_collection.json',report)
    print({'catalog_states':dict(Counter(r['state'] for r in results)),
        'full_reports_by_year':dict(Counter(x['report_year'] for r in results for x in r['rows']))},flush=True)

def download():
    report=read(OUT/'catalog_collection.json');assert len(report['catalogs'])==650
    destination=OUT/'download_results.json'
    if destination.exists():raise RuntimeError('Completed collection is immutable; use an explicit retry ledger')
    selected={r['source_key']:{**r,'entity_id':c['entity_id'],'code':c['code']} for c in report['catalogs'] if c['state']=='catalog_retained' for r in c['rows']}
    cache=SourceCache(BASE/'source_cache')
    def fetch(row):
        try:
            if not (cache.root/(row['source_key']+'.receipt.json')).exists():pace()
            receipt,body=cache.fetch('https://static.cninfo.com.cn/'+row['adjunctUrl'],key=row['source_key'],timeout=60)
            assert body.startswith(b'%PDF'),'Not a PDF'
            return {**row,'download_status':'retained','sha256':receipt['sha256'],'bytes':receipt['bytes']}
        except Exception as exc:return {**row,'download_status':'unresolved','error':str(exc)}
    results=[]
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures=[pool.submit(fetch,row) for row in selected.values()]
        for future in as_completed(futures):
            row=future.result();results.append(row)
            # Independent per-document checkpoint permits extraction during download.
            write(OUT/'downloads'/(row['source_key']+'.json'),row)
            print(len(results),row['code'],row['report_year'],row['download_status'],row.get('error',''),flush=True)
    write(destination,results)
    print({'reports':len(results),'states':dict(Counter(r['download_status'] for r in results))},flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('step',choices=['catalog','download']);a=p.parse_args();globals()[a.step]()
