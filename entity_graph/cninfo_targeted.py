"""Fill catalog gaps with issuer-filtered official queries; metadata is discovery only."""
from concurrent.futures import ThreadPoolExecutor
from .cninfo_reports import *

def main():
    cache=SourceCache(BASE/'source_cache')
    discovery=read(cache.root/'cninfo_discovery_stock_list.body')['stockList']
    org={x['code']:x['orgId'] for x in discovery}
    u=read(BASE/'production_work_v4/universe.json')['entities']
    targets={x['seed']['symbol']:x for x in u if x['seed']['source_key'].startswith('csi')}
    missing={code:[] for code in targets}
    for year in (2022,2023,2024,2025):
        found={x['secCode'] for x in read(OUT/f'cninfo_index_{year}.json')['rows']}
        for code in targets:
            if code not in found:missing[code].append(year)
    def collect(pair):
        code,years=pair
        if not years:return []
        if code not in org:return [{'secCode':code,'download_status':'unresolved','reason':'discovery_org_id_missing'}]
        key='cninfo_target_v2_'+code
        form={'pageNum':1,'pageSize':30,'column':'szse','tabName':'fulltext','plate':'','stock':code+','+org[code],'searchkey':'年度报告摘要','secid':'','category':'category_ndbg_szsh;','trade':'','seDate':'2023-01-01~2026-06-30','sortName':'time','sortType':'asc','isHLtitle':'false'}
        try:
            pace();_,body=cache.post_form('https://www.cninfo.com.cn/new/hisAnnouncement/query?issuer_discovery='+code+'&research_range=20230101_20260630',form,key=key,timeout=55)
            data=json.loads(body)
            if data['totalAnnouncement']>30:raise ValueError('Issuer pagination needed')
            results=[]
            for row in data.get('announcements') or []:
                title=re.sub('<[^>]+>','',row['announcementTitle']).replace(' ','')
                report_year=report_year_from_title(title)
                if report_year not in years or row['secCode']!=code or row['adjunctType']!='PDF':continue
                source_key='cninfo_pdf_'+row['announcementId']
                pace();receipt,pdf=cache.fetch('https://static.cninfo.com.cn/'+row['adjunctUrl'],key=source_key,timeout=45)
                if not pdf.startswith(b'%PDF'):raise ValueError('Not PDF')
                results.append({**row,'entity_id':targets[code]['entity_id'],'source_key':source_key,'report_year':report_year,'catalog_source_key':key,'download_status':'retained','sha256':receipt['sha256']})
            print(code,years,len(results),flush=True);return results
        except Exception as e:
            print('failed',code,str(e),flush=True)
            return [{'secCode':code,'download_status':'failed','reason':str(e)}]
    with ThreadPoolExecutor(max_workers=4) as pool:result=[r for batch in pool.map(collect,missing.items()) for r in batch]
    write(OUT/'cninfo_targeted_downloads.json',result)
    print(Counter(x['download_status'] for x in result),flush=True)

if __name__=='__main__':main()
