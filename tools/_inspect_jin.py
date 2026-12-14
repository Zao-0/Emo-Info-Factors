import json,glob
for f in glob.glob('data/raw_news/jin10/flash_20261126.json')+glob.glob('data/raw_news/jin10/news_20261126.json'):
 d=json.load(open(f,encoding='utf8')); print(f,len(d)); print(json.dumps(d[0],ensure_ascii=False,indent=2)[:4000])
d=json.load(open('data/raw_news/jin10/news_20261128.json',encoding='utf8'))
print(json.dumps([r for r in d if r['record_id'].endswith('236154')][0],ensure_ascii=False,indent=2))
