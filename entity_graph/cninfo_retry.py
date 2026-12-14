"""One bounded retry of failed original downloads; preserve attempt evidence."""
from concurrent.futures import ThreadPoolExecutor
from .cninfo_reports import *

def main():
    path=OUT/'cninfo_downloads.json';rows=read(path);cache=SourceCache(BASE/'source_cache')
    failed=[r for r in rows if r['download_status']=='failed'];write(OUT/'cninfo_failed_first_pass.json',failed)
    def retry(row):
        try:
            pace();receipt,body=cache.fetch('https://static.cninfo.com.cn/'+row['adjunctUrl'],key=row['source_key'],timeout=35)
            if not body.startswith(b'%PDF'):raise ValueError('Not PDF')
            return {**row,'download_status':'retained','sha256':receipt['sha256'],'recovered_after_initial_failure':True}
        except Exception as e:return {**row,'retry_error':str(e)}
    with ThreadPoolExecutor(max_workers=3) as pool:updates={r['source_key']:r for r in pool.map(retry,failed)}
    rows=[updates.get(r['source_key'],r) for r in rows];write(path,rows)
    print(Counter(r['download_status'] for r in rows),flush=True)

if __name__=='__main__':main()
