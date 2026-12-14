import json, hashlib, sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from schema_validation.validate import SchemaSuite
from tools.jin10_record_checks import normalize
OUT = ROOT / 'data/raw_news/jin10'
SRC = OUT / 'source_data'
START = {'flash':'2026-10-17T20:50:54+08:00','news':'2026-10-17T12:51:56Z'}
END = '2026-10-19T01:41:50Z'
REG = {'vocabulary':'1.0.0-rc1','event_taxonomy':'1.0.0-rc1','sources':'1.0.0-rc1','semantic_channels':'1.0.0-rc1','economic_directions':'1.0.0-rc1','relationship_types':'1.0.0-rc1','linkage_methods':'1.0.0-rc1','taxonomy_channel_mappings':'1.0.0-rc1'}
CAL = json.loads((ROOT/'config/calendars/xshg-2019-2026.json').read_text(encoding='utf-8'))
SESSIONS = set(CAL['sessions'])

def iso_z(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')

def parse(s):
    return datetime.fromisoformat(s.replace('Z','+00:00'))

def pages(path):
    for line in path.read_text(encoding='utf-8').splitlines():
        if line.strip():
            yield json.loads(line)['response']

def label(pub):
    d = pub.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat()
    return {'market':'cn','calendar_id':CAL['calendar_id'],'calendar_version':CAL['calendar_version'],'timezone':'Asia/Shanghai','local_date':d,'day_type':'trading_day' if d in SESSIONS else 'weekend'}

def base(ref, url, title, body, pub_original, retrieved, stream):
    pub = parse(pub_original)
    if pub.tzinfo is None: pub = pub.replace(tzinfo=timezone.utc)
    rid = 'rec_jin10_' + ref.lower().replace('-','_')
    doc = 'doc_jin10_' + ref.lower().replace('-','_')
    now = datetime.now(timezone.utc)
    rec_at = max(now, retrieved)
    got = max(retrieved, pub)
    body = body or ''
    status = 'retained' if body else 'metadata_only'
    r = {'schema_version':'1.0.0-rc1','record_id':rid,'recorded_at':iso_z(rec_at),'document_id':doc,'registry_versions':REG,'source':'jin10','publisher':'金十数据','source_reference':ref,'source_url':url,'headline':title or body[:200] or ref,'language':'zh-CN','full_text_status':status,'retention_basis':'MCP response content' if body else 'MCP detail content unavailable','published_at_original':pub_original,'original_timezone':'Asia/Shanghai','published_at_utc':iso_z(pub),'published_at_et':pub.astimezone(ZoneInfo('America/New_York')).isoformat(),'published_at_bjt':pub.astimezone(ZoneInfo('Asia/Shanghai')).isoformat(),'retrieved_at_utc':iso_z(got),'first_received_at':iso_z(got),'availability':{'known_from':iso_z(got),'available_at':iso_z(got)},'keywords':[],'mentioned_entities_raw':[],'market_day_labels':[label(pub)],'content_hash':{'algorithm':'sha256','value':'','basis':'body_utf8'},'collection_metadata':{'collector_version':'jin10-mcp-luna-v2','collection_rule_version':'jin10-incremental-20261019-am-v1','scope_type':'systematic_scope','scope_topics':['macro','company','industry'],'scope_selected_at':iso_z(rec_at),'dataset_version':'jin10-incremental-20261019-am-v1','collection_phase':'live'}}
    if body: r['body']=body
    r['content_hash']['value']=hashlib.sha256(body.encode('utf-8')).hexdigest()
    return r

def read_existing(path):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else []

def merge(path, incoming):
    allr = read_existing(path)
    byid = {r['record_id']:r for r in allr}
    for r in incoming: byid.setdefault(r['record_id'], r)
    vals = sorted(byid.values(), key=lambda r:r['published_at_utc'])
    path.write_text(json.dumps(vals, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    return vals

def main():
    end = parse(END); records = {'flash':[],'news':[]}; seen=set(); detail={}
    for line in (SRC/'_incremental_news_details.jsonl').read_text(encoding='utf-8').splitlines():
        if line.strip():
            x=json.loads(line); detail[x['id']]=x
    for stream in ('flash','news'):
        st=parse(START[stream])
        for p in pages(SRC/f'_incremental_raw_{stream}_pages.jsonl'):
            for item in p.get('items',[]):
                pub=parse(item['time'])
                if not (st <= pub < end): continue
                if stream=='flash':
                    ref=item['url'].rstrip('/').split('/')[-1]
                    r=base(ref,item['url'],item.get('title') or item['content'],item['content'],item['time'],datetime.now(timezone.utc),'flash')
                else:
                    ref=item['id']; d=detail.get(ref,{}).get('response') or {}
                    body=d.get('content') or ''
                    r=base(ref,d.get('url') or item['url'],d.get('title') or item['title'],body,d.get('time') or item['time'],parse((detail.get(ref,{}).get('meta') or {}).get('retrieved_at_utc',iso_z(datetime.now(timezone.utc)))),'news')
                if r['record_id'] not in seen: records[stream].append(r); seen.add(r['record_id'])
    suite=SchemaSuite(ROOT); validations=[]
    for stream, rs in records.items():
        byday={}
        for r in rs:
            normalize(r); suite.validate('raw_news',r); suite.semantic('raw_news',r); validations.append(r['record_id'])
            byday.setdefault(r['published_at_bjt'][:10].replace('-',''),[]).append(r)
        for day, vals in byday.items(): merge(OUT/f'{stream}_{day}.json', vals)
    (SRC/'_incremental_result.json').write_text(json.dumps({'status':'complete','streams':{k:{'accepted':len(v)} for k,v in records.items()},'validated_records':len(validations),'validation':'SchemaSuite.validate and SchemaSuite.semantic passed','interval':{'start_inclusive':START,'end_exclusive':END}},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (SRC/'_incremental_coverage.json').write_text(json.dumps({'status':'complete','streams':{k:{'records':len(v),'min_published_at_utc':min((x['published_at_utc'] for x in v),default=None),'max_published_at_utc':max((x['published_at_utc'] for x in v),default=None)} for k,v in records.items()},'fixed_end_exclusive':END},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({k:len(v) for k,v in records.items()}))
if __name__=='__main__': main()
