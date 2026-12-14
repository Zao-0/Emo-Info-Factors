"""Issuer-note principal activities with an explicit reporting-scope boundary.

Registered permitted business is not automatically an actual revenue activity.
Consolidated operations do not establish legal share ownership or voting control.
"""
import re
from collections import Counter
from .production import BASE,read,write
from .canonical import compact

OUT=BASE/'operating_v10'
HEAD=re.compile(r'(?:三[、.]?公司基本情况|一[、.]?(?:公司基本情况|基本情况|银行简介)|1[、.]?银行简介|公司基本信息|银行基本情况)')
END=re.compile(r'(?:[二四][、.]?财务报表的?编制基础|[二四][、.]?编制基础|[二四][、.]?财务报表|[二四五][、.]?重要会计政策|[二四五][、.]?主要会计政策)')
GROUP=r'(?:本公司|本银行|本行|公司)(?:及|与)(?:其|各|下属|所属|其各|其所属|其下属|其控股|控股)?(?:子公司|附属公司)'
DEFINITION=r'[（(][^）)]{0,65}[）)]'
PREDICATE=r'(?:主要从事|主要经营(?!范围|活动|区域|业务范围)|主要经营活动(?:包括|为|是|有|：|:)|主要产品和服务(?:为|是)|主要业务(?:包括|为|是|有|：|:)|主营业务(?:包括|为|是|有|：|:))'
# A punctuation boundary prevents stripping a named subsidiary's name to 公司.
# An explicit industry sentence can connect an omitted subject to 本公司 only.
SUBJECT=r'(?<![\w])(?P<subject>'+GROUP+r'(?:'+DEFINITION+r')?|本集团|本公司|本银行|本行|公司)(?:的)?'
INDUSTRY=r'(?:(?:属于|属)[^。；，]{2,45}[。；，])?'
ACTIVITY=re.compile(SUBJECT+INDUSTRY+PREDICATE+r'(?P<value>[^。]{4,1000})。')

def principal_notes(pages,name):
    normalized=[compact(p) for p in pages];offsets=[];cursor=0
    for page in normalized:offsets.append(cursor);cursor+=len(page)
    full=''.join(normalized);blocks=[];seen=[]
    for heading in HEAD.finditer(full):
        page=next((i for i in range(len(offsets)-1,-1,-1) if offsets[i]<=heading.start()),0)
        if page<20:continue  # Exclude contents and company-introduction duplicates.
        start=heading.start();limit=offsets[min(page+5,len(offsets)-1)]+len(normalized[min(page+5,len(offsets)-1)])
        tail=full[start:limit];end=END.search(tail,heading.end()-start)
        if not end:continue
        text=tail[:end.start()]
        if compact(name) not in text[:1800]:continue
        if not re.search(re.escape(compact(name))+r'[（(][^）)]{0,80}(?:本公司|公司|本行|本银行)[^）)]{0,40}[）)]',text):continue
        if any(old_start<=start<old_end for old_start,old_end in seen):continue
        seen.append((start,start+len(text)));statements=[]
        group_definition=bool(re.search(GROUP+DEFINITION,text) and re.search(GROUP+r'[（(][^）)]{0,60}本集团',text))
        for match in ACTIVITY.finditer(text):
            value=match['value'];subject=match['subject']
            if subject=='本集团' and not group_definition:continue
            if any(word in value for word in ('经营范围','营业执照','拟从事','计划从事','将从事','不再从事','未从事')):continue
            if value.endswith(('、','，',',','及','与','和','为','包括','的')):continue
            if not any(word in value for word in ('销售','生产','制造','服务','运营','经营','研发','业务','开发','加工','建设','投资','贸易','租赁','运输','供','设计','存款','贷款')):continue
            at=start+match.start();until=start+match.end()-1
            first=max(i for i,o in enumerate(offsets) if o<=at)+1;last=max(i for i,o in enumerate(offsets) if o<=until)+1
            scope='issuer_and_subsidiaries' if re.match(GROUP,subject) or subject=='本集团' else 'issuer_reported_scope_unspecified'
            statements.append({'start_page':first,'page':last,'text':match[0],'activity':value,
                               'subject':subject,'reporting_scope':scope})
        if statements:blocks.append({'start_page':page+1,'end_page':max(i for i,o in enumerate(offsets) if o<start+len(text))+1,
                                     'issuer_name':name,'normalized_note':text,'statements':statements})
    return blocks

def main():
    root=BASE/'releases/02a-2024q1-2026q2-v9';catalog={}
    for group in read(root/'disclosure_collection.json')['catalogs']:
        for row in group['rows']:catalog[row['source_key']]={**row,'entity_id':group['entity_id'],'code':group['code']}
    # Names here are already source-attested profile names; raw unadmitted LEI
    # candidate names do not authorize an entity join.
    from .store import load_bundle
    profiles={}
    for kind,r in load_bundle(root/'records.jsonl'):
        if kind=='entity':profiles.setdefault(r['entity_id'],[]).append(r)
    results=[]
    for key,row in catalog.items():
        pages=read(BASE/'source_cache'/(key+'.pages.json'));matches=[]
        for name in sorted({r['canonical_name'] for r in profiles[row['entity_id']]}):
            if len(name)<7:continue
            blocks=principal_notes(pages,name)
            if blocks:
                proof=min((r for r in profiles[row['entity_id']] if r['canonical_name']==name),key=lambda r:(r['temporal']['known_from'],r['recorded_at']))
                matches.append({'name':name,'identity_record_id':proof['record_id'],'identity_known_from':proof['temporal']['known_from'],'blocks':blocks})
        results.append({'entity_id':row['entity_id'],'code':row['code'],'source_key':key,'catalog_source_key':row['catalog_source_key'],
            'announcement_id':row['announcementId'],'announcement_time':row['announcementTime'],'adjunct_url':row['adjunctUrl'],
            'title':row['announcementTitle'],'matches':matches,'state':'candidate_for_semantic_review' if len(matches)==1 else 'unresolved'})
    write(OUT/'principal_activity_candidates.json',results)
    accepted=[r for r in results if r['state']=='candidate_for_semantic_review']
    print({'reports':len(results),'matched_reports':len(accepted),'entities':len({r['entity_id'] for r in accepted}),
        'scopes':dict(Counter(s['reporting_scope'] for r in accepted for m in r['matches'] for b in m['blocks'] for s in b['statements']))},flush=True)

if __name__=='__main__':main()
