"""Issuer-category fallback for titles such as 2022年度报告 (without 年)."""
import json,time
from concurrent.futures import ThreadPoolExecutor
from .production import BASE,read,write
from .sources import SourceCache
from .cninfo_reports import pace
from .cn_identity_collect import full_annual,OUT

def main():
    cache=SourceCache(BASE/'source_cache');directory=OUT/'full_catalogs_supplement';directory.mkdir(exist_ok=True)
    org={x['code']:x['orgId'] for x in read(cache.root/'cninfo_discovery_stock_list.body')['stockList']}
    def collect(source):
        code=source['code'];destination=directory/(code+'.json')
        if destination.exists():return read(destination)
        result={k:source[k] for k in ('entity_id','code','candidate_lei')};result.update(rows=[],catalog_keys=[])
        try:
            page=1;total=None;announcements={}
            while True:
                key=f'cninfo_registered_identity_full2022_empty_{code}_{page}'
                form={'pageNum':page,'pageSize':30,'column':'szse','tabName':'fulltext','plate':'','stock':code+','+org[code],
                    'searchkey':'','secid':'','category':'category_ndbg_szsh;','trade':'','seDate':'2023-01-01~2023-12-31',
                    'sortName':'time','sortType':'asc','isHLtitle':'false'}
                pace();_,body=cache.post_form('https://www.cninfo.com.cn/new/hisAnnouncement/query?registered_identity_full2022_empty='+code+'&page='+str(page),form,key=key,timeout=55)
                data=json.loads(body);result['catalog_keys'].append(key)
                if total is None:total=data['totalAnnouncement']
                assert total==data['totalAnnouncement']
                rows=data.get('announcements') or []
                for row in rows:
                    assert row['secCode']==code
                    announcements[row['announcementId']]={**row,'catalog_source_key':key}
                if not data.get('hasMore') or not rows:break
                page+=1
                assert page<30
            result.update(totalAnnouncement=total,unique_announcements=len(announcements),catalog_count_consistent=len(announcements)==total)
            assert result['catalog_count_consistent']
            result['all_titles']=[{'announcementId':r['announcementId'],'title':r['announcementTitle']} for r in announcements.values()]
            for row in announcements.values():
                if row['adjunctType']!='PDF' or not full_annual(row['announcementTitle']):continue
                key='cninfo_pdf_'+row['announcementId'];pace()
                receipt,pdf=cache.fetch('https://static.cninfo.com.cn/'+row['adjunctUrl'],key=key,timeout=55)
                assert pdf.startswith(b'%PDF')
                result['rows'].append({**row,'source_key':key,'sha256':receipt['sha256']})
            result['state']='retained_originals' if result['rows'] else 'no_full_annual_matched'
        except Exception as e:result.update(state='unresolved',error=str(e))
        write(destination,result);print(code,result['state'],len(result['rows']),flush=True);return result
    while True:
        catalogs=[read(p) for p in (OUT/'full_catalogs').glob('*.json')]
        pending=[r for r in catalogs if not r['rows'] and not (directory/(r['code']+'.json')).exists()]
        with ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(collect,pending))
        if len(catalogs)==286:break
        time.sleep(12)
    write(OUT/'supplementary_disclosure_collection.json',{'catalogs':[read(p) for p in sorted(directory.glob('*.json'))]})

if __name__=='__main__':main()
