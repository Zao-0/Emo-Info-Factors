"""Retain official discovery pages; discovery is not historical evidence."""
import re
from urllib.parse import urljoin
from .production import BASE, write
from .sources import SourceCache

def main():
    cache=SourceCache(BASE/'source_cache')
    results=[]
    for key,url in [
        ('cninfo_disclosure_interface_20260923','https://www.cninfo.com.cn/new/disclosure'),
        ('sec_fsds_readme_20260923','https://www.sec.gov/files/financial-statement-data-sets.pdf'),
        ('sec_fsds_catalog_20260923','https://catalog.data.gov/dataset/financial-statement-data-sets'),
    ]:
        try:
            receipt,body=cache.fetch(url,key=key)
            row={'key':key,'bytes':len(body)}
            if 'pdf' not in receipt.get('content_type',''):
                html=body.decode('utf8','replace')
                row['scripts']=[urljoin(url,s) for s in re.findall(r'<script[^>]+src=[\"\']([^\"\']+)',html)]
                row['datasets']=sorted(set(re.findall(r'https://dcm.sec.gov/[^\s\"<>]+\.zip',html)))
            results.append(row)
        except Exception as e:results.append({'key':key,'error':str(e)})
    write(BASE/'expansion_v5/discovery.json',results)
    print(results,flush=True)

def cninfo_scripts():
    cache=SourceCache(BASE/'source_cache')
    _,body=cache.fetch('https://www.cninfo.com.cn/',key='cninfo_home_20260923')
    html=body.decode('gb18030','replace')
    for line in html.splitlines():
        if 'disclosure' in line or '<script' in line:print(line.strip())

def ah_preview():
    import json
    rows=json.loads((BASE/'expansion_v5/ah_front_pages.json').read_text(encoding='utf8'))
    for row in rows[:18]:
        print('\n',row['symbol'],row['key'])
        text='\n'.join(row['pages'])
        for match in re.finditer('(?:香港|股票代码|股份代[码號])',text):
            print(text[max(0,match.start()-100):match.end()+190].replace('\n',' | '))

if __name__=='__main__':main()
