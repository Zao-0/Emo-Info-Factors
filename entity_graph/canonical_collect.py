"""Retain dated issuer disclosures for legal-identity review; no automatic merge."""
import json
from concurrent.futures import ThreadPoolExecutor
from .production import BASE,read,write
from .sources import SourceCache
from .cninfo_reports import pace

OUT=BASE/'canonical_v6'
DIRECT=[('1215791317','2023-02-08'),('1218431992','2023-11-25'),
        ('1216555870','2023-04-25'),('1206956350','2019-09-28')]

def main():
    cache=SourceCache(BASE/'source_cache')
    org={x['code']:x['orgId'] for x in read(cache.root/'cninfo_discovery_stock_list.body')['stockList']}
    def direct(pair):
        aid,date=pair;key='cninfo_pdf_'+aid
        try:
            pace();r,b=cache.fetch(f'https://static.cninfo.com.cn/finalpage/{date}/{aid}.PDF',key=key,timeout=55)
            assert b.startswith(b'%PDF')
            return {'source_key':key,'url':r['url'],'date_path':date,'sha256':r['sha256']}
        except Exception as e:return {'source_key':key,'error':str(e)}
    def catalog(code):
        key='cninfo_identity_2022_full_'+code
        form={'pageNum':1,'pageSize':30,'column':'szse','tabName':'fulltext','plate':'','stock':code+','+org[code],
              'searchkey':'2022年年度报告','secid':'','category':'category_ndbg_szsh;','trade':'',
              'seDate':'2023-01-01~2023-12-31','sortName':'time','sortType':'asc','isHLtitle':'false'}
        try:
            pace();_,b=cache.post_form('https://www.cninfo.com.cn/new/hisAnnouncement/query?identity_review_2022_full='+code,form,key=key,timeout=55)
            data=json.loads(b);assert data['totalAnnouncement']<=30
            result=[]
            for row in data.get('announcements') or []:
                if row['secCode']!=code or row['adjunctType']!='PDF' or '摘要' in row['announcementTitle']:continue
                skey='cninfo_pdf_'+row['announcementId'];url='https://static.cninfo.com.cn/'+row['adjunctUrl']
                pace();r,pdf=cache.fetch(url,key=skey,timeout=55);assert pdf.startswith(b'%PDF')
                result.append({**row,'source_key':skey,'catalog_source_key':key,'sha256':r['sha256']})
            return {'code':code,'rows':result,'totalAnnouncement':data['totalAnnouncement']}
        except Exception as e:return {'code':code,'error':str(e)}
    with ThreadPoolExecutor(max_workers=4) as pool:
        direct_rows=list(pool.map(direct,DIRECT))
        catalog_rows=list(pool.map(catalog,['002050','002493','002506','002714','000100','600271']))
    write(OUT/'disclosure_collection.json',{'direct':direct_rows,'catalogs':catalog_rows})
    print(json.dumps({'direct':direct_rows,'catalogs':[{'code':x['code'],'count':len(x.get('rows',[])),'error':x.get('error')} for x in catalog_rows]},ensure_ascii=False),flush=True)

if __name__=='__main__':main()
