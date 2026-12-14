"""Strict admission for an explicit ordinary-share table layout.

Only corporate holder / nature / percent / share-count rows are accepted.
Persons, funds, products, partnerships, nominees and ambiguous layouts are
excluded. Reported corporate nature is never converted to ultimate state control.
"""
import re
from .expansion import *

NATURE=r'(?:境内非国有法人|国有法人|境外法人|境内法人)'
PATTERN=re.compile(r'(?<![\u4e00-\u9fffA-Za-z()·])([\u4e00-\u9fffA-Za-z()·]{2,65}?(?:股份有限公司|有限责任公司|有限公司))('+NATURE+r')(\d{1,3}(?:\.\d+)?)%(?=\d)')

def extract(pages):
    found=[]
    for page_no,page in enumerate(pages,1):
        text=clean(page)
        # Preferred/float-only tables have a different denominator. A page
        # without its own complete identifying header is not parsed by carryover.
        head=re.search(r'前10名(?:普通股)?股东持股情况(?:表)?',text)
        if not head:continue
        text=text[head.end():]
        header='股东名称股东性质持股比例持股数量'
        if header not in text:continue
        text=text[text.index(header)+len(header):]
        first=re.search(NATURE+r'\d',text)
        if not first:continue
        pre=text[:first.start()];last=pre.rfind('数量')
        if last<0:continue
        text=text[last+2:]
        end=re.search(r'上述股东|前10名无限售|参与融资|优先股股东|战略投资者',text)
        if end:text=text[:end.start()]
        for match in PATTERN.finditer(text):
            name,nature,percent=match.groups()
            if any(x in name for x in ('结算','結算','代理人','基金','信托','回购','专户','不适用','股份状态','无质押','未知','Nominee','NOMINEE')):continue
            # A final "无" status cell can concatenate with the next row's name.
            # Reject this ambiguous layout instead of silently trimming it.
            if name.startswith(('无','不存在','未披露')):continue
            bilingual=re.fullmatch(r'(.*(?:Limited|Ltd|Incorporated|Corporation))([\u4e00-\u9fff].*有限公司)',name,re.I)
            if bilingual:name=bilingual[2]
            value=float(percent)
            if not 0<value<=100:continue
            found.append({'holder_name':name,'holder_nature_as_disclosed':nature,'share_percent':value,'raw_percent':percent+'%','page':page_no,'source_row_text':match[0]})
    per_name=defaultdict(set)
    for row in found:per_name[row['holder_name']].add(row['share_percent'])
    unique={row['holder_name']:row for row in found if len(per_name[row['holder_name']])==1}
    return list(unique.values())

def main():
    marker=WORK/'shareholder_admission.json'
    if marker.exists():return
    profiles=read(WORK/'cninfo_admission.json')['admissions']
    store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    # Legal names only: trade names and abbreviation aliases are not ownership joins.
    index=defaultdict(list)
    for _,r in store.records('entity'):
        index[clean(r['canonical_name'])].append((r['temporal']['known_from'],r['entity_id'],r['provenance']))
    previous={};created={};resolved={};admissions=[];rejected=[]
    with store.transaction():
        # Stable sort preserves the reviewed explicit amendment order for the
        # same knowledge day; an announcement number is not a timestamp.
        for source in sorted(profiles,key=lambda x:x['known_from']):
            if source['symbol']=='689009':continue
            pages=read(BASE/'source_cache'/(source['source_key']+'.pages.json'))
            rows=extract(pages)
            for row in rows:
                if clean(row['holder_name'])==clean(source['legal_name']):continue
                p=provenance(source['source_key'],'cninfo_disclosure',source['publication_date']+'T15:59:59.999999Z','PDF-page='+str(row['page'])+';table=ordinary-share-top10;holder='+row['holder_name'])
                # Depend on the already validated issuer identity join.
                issuer_record=store.get_record(source['record_id'])[1];p=merged(p,issuer_record['provenance']);known=source['known_from']
                matches=[(eid,prov) for date,eid,prov in index[clean(row['holder_name'])] if date<=known]
                ids={eid for eid,prov in matches}
                if row['holder_name'] in resolved:
                    owner=resolved[row['holder_name']]
                elif len(ids)==1:
                    owner=next(iter(ids));p=merged(p,next(prov for eid,prov in matches if eid==owner))
                elif row['holder_name'] in created:
                    owner=created[row['holder_name']]
                else:
                    owner=stable_id('ent','cninfo-named-corporate-holder',row['holder_name'])
                    e=make_entity(owner,row['holder_name'],p,description='Named corporate shareholder in an issuer ordinary-share table. Registered-name identity only; listing status, ultimate equity, voting power and state control unresolved.')
                    e['temporal']['known_from']=known;e['record_id']=record_id('entity',e);store.append('entity',e);created[row['holder_name']]=owner
                resolved[row['holder_name']]=owner
                rid=stable_id('rel','reported-ordinary-shareholding',[source['entity_id'],owner])
                r=base_record('relationship',rid,p);r['temporal']['known_from']=known
                r.update(relationship_id=rid,source_entity_id=source['entity_id'],target_entity_id=owner,relationship_type='owned_by',scope={'description':'Issuer-reported ordinary-share position at '+str(source['report_year'])+' year-end, using the table share-capital denominator. This is a dated equity observation, not voting power, actual control, LP contribution, or ultimate state ownership. Latest observed position; later absence from a top-ten table does not prove divestment.','business_segments':['reported ordinary-share ownership']})
                r['measurements']=[{'measurement_id':stable_id('msr','reported-share-percent',[rid,source['announcement_id']]),'metric':'reported_ordinary_shareholding_percentage','measurement':{'status':'present','value':row['share_percent']},'unit':{'code':'percent'},'value_type':'share','period':{'kind':'instant','start':{'precision':'date','value':str(source['report_year'])+'-12-31'}},'scope':{'description':'Disclosed corporate holder percentage in the ordinary-share top-ten table; not beneficial look-through or voting rights.'},'provenance':deepcopy(p),'raw_value_text':row['raw_percent']}]
                if rid in previous:r['supersedes_record_id']=previous[rid]
                r['record_id']=record_id('relationship',r);store.append('relationship',r);previous[rid]=r['record_id']
                admissions.append({**row,'source_key':source['source_key'],'report_year':source['report_year'],'issuer_entity_id':source['entity_id'],'issuer_name':source['legal_name'],'owner_entity_id':owner,'relationship_id':rid,'record_id':r['record_id'],'known_from':known})
    store.close();write(marker,{'admitted_records':len(admissions),'distinct_relationships':len(previous),'issuer_count':len({r['issuer_entity_id'] for r in admissions}),'new_auxiliary_holders':len(created),'admissions':admissions,'coverage':'Only the explicitly validated table layout; other rows unresolved. No termination from omission.'})

if __name__=='__main__':main()
