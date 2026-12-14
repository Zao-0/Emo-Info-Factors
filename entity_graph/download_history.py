"""Fetch public archived GLEIF vintages; never substitute the latest endpoint."""
import calendar
from concurrent.futures import ThreadPoolExecutor
from .holdings import BASE
from .sources import SourceCache


def tasks():
    for year in (2024, 2025, 2026):
        for month in range(3, 13 if year < 2026 else 7, 3):
            date = f'{year}{month:02d}{calendar.monthrange(year,month)[1]:02d}'
            for kind in ('lei2','rr'):
                yield f'gleif_{kind}_{date}', f'https://goldencopy.gleif.org/api/v2/golden-copies/publishes/{kind}/{date}-1600.csv'


def main():
    cache=SourceCache(BASE/'source_cache')
    def run(item):
        key,url=item
        try:
            r,_=cache.fetch(url,key=key,timeout=120)
            print(key,r['bytes'],flush=True)
        except Exception as exc:
            print(key,type(exc).__name__,str(exc),flush=True)
    with ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(run,tasks()))


if __name__=='__main__':main()
