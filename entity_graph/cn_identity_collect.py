"""Collect original pre-scope full annual reports for registered-identity checks.

Candidate names are discovery inputs only. This module does not admit identities.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import re
from .production import BASE, read, write
from .sources import SourceCache
from .cninfo_reports import pace

OUT=BASE/'canonical_v9'

def full_annual(title):
    text=re.sub('<[^>]+>','',title)
    text=re.sub(r'\s','',text)
    for zero in ('零','〇','○'):text=text.replace('二'+zero+'二二','2022')
    return '2022' in text and ('年度报告' in text or '年年报' in text) and not any(
        word in text for word in ('摘要','英文','英语','公告','取消','审计','社会责任','环境','问询','回复'))

def main():
    cache=SourceCache(BASE/'source_cache');OUT.mkdir(exist_ok=True)
    candidates=read(BASE/'canonical_v8/non_lei_anchor_candidates.json')
    universe={x['entity_id']:x for x in read(BASE/'production_work_v13/universe.json')['entities']}
    org={x['code']:x['orgId'] for x in read(cache.root/'cninfo_discovery_stock_list.body')['stockList']}
    def collect(candidate):
        eid=candidate['entity_id'];code=universe[eid]['seed']['symbol']
        destination=OUT/'full_catalogs'/(code+'.json')
        if destination.exists():return read(destination)
        result={'entity_id':eid,'code':code,'candidate_lei':candidate['candidate']['lei'],'rows':[],'catalog_keys':[]}
        try:
            total=None;announcements={};page=1
            while True:
                key=f'cninfo_registered_identity_full2022_{code}_{page}'
                form={'pageNum':page,'pageSize':30,'column':'szse','tabName':'fulltext','plate':'',
                      'stock':code+','+org[code],'searchkey':'2022年年度报告','secid':'','category':'category_ndbg_szsh;',
                      'trade':'','seDate':'2023-01-01~2023-12-31','sortName':'time','sortType':'asc','isHLtitle':'false'}
                pace();_,body=cache.post_form('https://www.cninfo.com.cn/new/hisAnnouncement/query?registered_identity_full2022='+code+'&page='+str(page),form,key=key,timeout=55)
                data=json.loads(body);result['catalog_keys'].append(key)
                if total is None:total=data['totalAnnouncement']
                assert data['totalAnnouncement']==total,'Changing catalog count'
                rows=data.get('announcements') or []
                for row in rows:
                    assert row['secCode']==code,'Cross-issuer catalog result'
                    announcements[row['announcementId']]={**row,'catalog_source_key':key}
                if not data.get('hasMore') or not rows:break
                page+=1
                if page>30:raise ValueError('Unexpectedly large issuer catalog')
            result['totalAnnouncement']=total;result['unique_announcements']=len(announcements)
            result['catalog_count_consistent']=len(announcements)==total
            assert result['catalog_count_consistent'],'Incomplete catalog'
            result['all_titles']=[{'announcementId':r['announcementId'],'title':r['announcementTitle']} for r in announcements.values()]
            for row in announcements.values():
                if row['adjunctType']!='PDF' or not full_annual(row['announcementTitle']):continue
                key='cninfo_pdf_'+row['announcementId'];url='https://static.cninfo.com.cn/'+row['adjunctUrl']
                pace();receipt,body=cache.fetch(url,key=key,timeout=55)
                assert body.startswith(b'%PDF'),'Not a PDF'
                result['rows'].append({**row,'source_key':key,'sha256':receipt['sha256']})
            result['state']='retained_originals' if result['rows'] else 'no_full_annual_matched'
        except Exception as exc:result.update(state='unresolved',error=str(exc))
        write(destination,result);return result
    results=[]
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures=[pool.submit(collect,c) for c in candidates]
        for future in as_completed(futures):
            result=future.result();results.append(result)
            print(len(results),result['code'],result['state'],len(result['rows']),result.get('error',''),flush=True)
    write(OUT/'disclosure_collection.json',{'candidates':len(candidates),'catalogs':sorted(results,key=lambda x:x['code'])})

if __name__=='__main__':main()
