"""Retained official annual-summary evidence for the mainland core population.

The current search response is discovery/filing metadata only. Facts must come
from the dated original PDF, with symbol AND issuer-name identity corroborated.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from datetime import datetime,timezone
import time,re
from .production import *
from .sources import SourceCache
from .announcement_titles import report_year_from_title

OUT=BASE/'expansion_20260923'
LOCK=Lock();LAST=[0.0]
def pace():
    with LOCK:
        time.sleep(max(0,.45-(time.monotonic()-LAST[0])));LAST[0]=time.monotonic()

def index_year(report_year):
    cache=SourceCache(BASE/'source_cache');year=report_year+1;page=1;rows=[];keys=[];start=f'{year}-01-01';initial_total=None
    observed_page_size=None
    while True:
        suffix='' if start==f'{year}-01-01' else '_from_'+start.replace('-','')
        key=f'cninfo_catalog_v2_{report_year}_page_{page}'+suffix
        form={'pageNum':page,'pageSize':30,'column':'szse','tabName':'fulltext','plate':'','stock':'','searchkey':f'{report_year}年年度报告摘要','secid':'','category':'category_ndbg_szsh;','trade':'','seDate':f'{start}~{year}-12-31','sortName':'time','sortType':'asc','isHLtitle':'false'}
        if not (cache.root/(key+'.receipt.json')).exists():pace()
        for attempt in range(3):
            try:
                # Make query identity visible to intermediary HTTP caches, which
                # otherwise can return the first POST body's page for every POST.
                url=f'https://www.cninfo.com.cn/new/hisAnnouncement/query?research_report_year={report_year}&research_page={page}'
                if suffix:url+='&research_period_start='+start
                _,body=cache.post_form(url,form,key=key);break
            except (OSError,TimeoutError):
                if attempt==2:raise
                time.sleep(2*(attempt+1))
        data=json.loads(body);items=data.get('announcements') or []
        if initial_total is None:initial_total=data['totalAnnouncement']
        if rows and items and not ({x['announcementId'] for x in items}-{x['announcementId'] for x in rows}):
            if page>100:
                next_start=rows[-1]['adjunctUrl'].split('/')[1]
                if next_start<=start:raise RuntimeError('Catalog date cursor cannot advance')
                start=next_start;page=1;observed_page_size=None;continue
            # The first page of an overlapping date window can consist entirely
            # of already-seen filings; it must still advance to the next page.
            if not suffix:raise RuntimeError('Repeated search page before the documented pagination cap')
        rows+=items;keys.append(key)
        print('index',report_year,page,len(items),data['totalAnnouncement'],flush=True)
        if observed_page_size is None:observed_page_size=len(items)
        # Terminate using actual page size, never a guessed server limit.
        if not items or page*observed_page_size>=data['totalAnnouncement']:break
        page+=1
    rows=list({r['announcementId']:r for r in rows}.values())
    result={'report_year':report_year,'retrieved_at':utc_now(),'rows':rows,'source_keys':keys,'initial_total':initial_total,'unique_announcements':len(rows),'catalog_count_consistent':len(rows)==initial_total,'total_announcements_last_response':data['totalAnnouncement']}
    write(OUT/f'cninfo_index_{report_year}.json',result)
    return result

def collect(years):
    u=read(BASE/'production_work_v4/universe.json')['entities']
    symbols={x['seed']['symbol']:x for x in u if x['seed']['source_key'].startswith('csi')}
    selected=[]
    def get_index(year):
        path=OUT/f'cninfo_index_{year}.json'
        return year,read(path) if path.exists() else index_year(year)
    with ThreadPoolExecutor(max_workers=4) as pool:indexes=list(pool.map(get_index,years))
    for year,index in indexes:
        unique={}
        for row in index['rows']:
            if row['secCode'] not in symbols:continue
            if row['announcementTime']>datetime(2026,7,1,tzinfo=timezone.utc).timestamp()*1000:continue
            title=re.sub('<[^>]+>','',row['announcementTitle'])
            if report_year_from_title(title)!=year:continue
            if row['adjunctType']!='PDF':continue
            # Preserve amended summaries as additional dated sources.
            unique[row['announcementId']]={**row,'report_year':year,'entity_id':symbols[row['secCode']]['entity_id'],'source_key':'cninfo_pdf_'+row['announcementId']}
        selected+=list(unique.values())
    cache=SourceCache(BASE/'source_cache')
    def fetch(row):
        key=row['source_key'];url='https://static.cninfo.com.cn/'+row['adjunctUrl']
        try:
            if not (cache.root/(key+'.receipt.json')).exists():pace()
            r,b=cache.fetch(url,key=key,timeout=40)
            if not b.startswith(b'%PDF'):raise ValueError('Response is not a PDF')
            print('pdf',row['report_year'],row['secCode'],len(b),flush=True)
            return {**row,'download_status':'retained','sha256':r['sha256']}
        except Exception as e:
            print('failed',row['secCode'],str(e),flush=True)
            return {**row,'download_status':'failed','download_error':str(e)}
    with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(fetch,selected))
    write(OUT/'cninfo_downloads.json',results)

def main():
    p=argparse.ArgumentParser();p.add_argument('--years',nargs='+',type=int,default=[2022,2023,2024,2025]);a=p.parse_args();collect(a.years)

if __name__=='__main__':main()
