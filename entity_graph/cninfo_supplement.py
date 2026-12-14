"""Targeted original PDFs whose index labels omit the report year/summary tag."""
from concurrent.futures import ThreadPoolExecutor
from .cninfo_reports import *

def main():
    cache=SourceCache(BASE/'source_cache');u=read(BASE/'production_work_v4/universe.json')['entities']
    codes={x['seed'].get('symbol'):x for x in u};org={x['code']:x['orgId'] for x in read(cache.root/'cninfo_discovery_stock_list.body')['stockList']}
    selected=read(cache.root/'cninfo_target_v2_600754.body')['announcements']
    for code in ('601816','601857'):
        key='cninfo_target_v2_baseline_'+code
        form={'pageNum':1,'pageSize':30,'column':'szse','tabName':'fulltext','plate':'','stock':code+','+org[code],'searchkey':'','secid':'','category':'category_ndbg_szsh;','trade':'','seDate':'2023-01-01~2023-06-30','sortName':'time','sortType':'asc','isHLtitle':'false'}
        _,body=cache.post_form('https://www.cninfo.com.cn/new/hisAnnouncement/query?baseline_annual_issuer='+code,form,key=key)
        data=json.loads(body);assert data['totalAnnouncement']<=30
        selected.extend(row for row in data.get('announcements') or [] if row['announcementId']=='1216707280' or ('摘要' in row['announcementTitle'] and code=='601857'))
    def fetch(row):
        key='cninfo_pdf_'+row['announcementId']
        try:
            _,body=cache.fetch('https://static.cninfo.com.cn/'+row['adjunctUrl'],key=key,timeout=35)
            if not body.startswith(b'%PDF'):raise ValueError('Not PDF')
            return {**row,'source_key':key,'entity_id':codes[row['secCode']]['entity_id'],'download_status':'retained','report_year':None}
        except Exception as e:return {**row,'source_key':key,'download_status':'failed','reason':str(e)}
    with ThreadPoolExecutor(max_workers=3) as pool:rows=list(pool.map(fetch,selected))
    write(OUT/'cninfo_unlabeled_downloads.json',rows);print(Counter(r['download_status'] for r in rows),flush=True)

if __name__=='__main__':main()
