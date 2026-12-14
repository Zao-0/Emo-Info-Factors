"""Conservative exact registration-number proofs from issuer full annuals.

Only the issuer registration section or first basic-company note is eligible;
occurrences inside shareholder/subsidiary tables are not identity evidence.
"""
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from collections import Counter
from .production import BASE,read,write
from .canonical import compact
from .identity_review import lei_checksum

OUT=BASE/'canonical_v9'

def usci_checksum(value):
    alphabet='0123456789ABCDEFGHJKLMNPQRTUWXY'
    weights=(1,3,9,27,19,26,16,17,20,29,25,13,8,24,10,30,28)
    return len(value)==18 and all(c in alphabet for c in value) and alphabet[(31-sum(alphabet.index(c)*w for c,w in zip(value[:17],weights))%31)%31]==value[-1]

def registration_witnesses(pages,name,number,code):
    """Return bounded original-text spans, never correct PDF glyphs or digits."""
    if not usci_checksum(number):return [],'invalid_USCI_checksum'
    first=''.join(compact(p) for p in pages[:20])
    cover_name=compact(name) in ''.join(compact(p) for p in pages[:4])
    labelled_name=bool(re.search(r'(?:公司(?:的)?(?:法定)?中文名称|中文全称|法定中文名称|公司名称)[^。；]{0,60}'+re.escape(compact(name)),first))
    if not cover_name and not labelled_name:return [],'exact_issuer_legal_name_not_on_cover'
    if not re.search(r'(?:股票代码|证券代码)[^。；]{0,55}'+re.escape(code),first):return [],'issuer_security_code_not_located'
    witnesses=[]
    for index,text in enumerate(pages):
        prefix=compact(pages[index-1]) if index else ''
        s=prefix+compact(text);needle=number.casefold()
        for hit in re.finditer(re.escape(needle),s):
            if hit.start()<len(prefix):continue
            before=s[:hit.start()];after=s[hit.end():hit.end()+80]
            # Boundary prevents a substring match inside an erroneous 19-digit code.
            if (before and before[-1].isascii() and before[-1].isalnum()) or (after and after[0].isascii() and after[0].isalnum()):continue
            if index<20 and re.search(r'注册变更情况.{0,180}(?:统一社会信用代码|组织机构代码)[：:为]?$',before):
                start=before.rfind('注册变更情况');rule='issuer_registration_change_section'
            elif index<20 and re.search(r'(?:公司注册及办公地址|公司办公地址|公司注册地址).{0,650}(?:营业执照)?统一社会信用代码[：:为]?$',before) and not any(
                word in before[-650:] for word in ('子公司','控股股东','实际控制人')):
                start=max(before.rfind('公司注册及办公地址'),before.rfind('公司办公地址'),before.rfind('公司注册地址'))
                rule='issuer_registered_address_information_section'
            else:
                headings=list(re.finditer(r'(?:公司基本情况|公司基本信息|本公司基本情况|银行基本情况|银行简介|[一1][、.]?基本情况)',before))
                eligible=[h.start() for h in headings if len(before[h.start():])<=6000 and compact(name) in before[h.start():]]
                if not eligible:continue
                start=eligible[-1];context=before[start:]
                labelled=bool(re.search(r'(?:统一社会信用代码|营业执照注册号|社会信用代码|社会统一信用代码|社会信用统一代码|企业统一信用代码)[^。；]{0,90}$',context))
                licence=bool(re.search(r'本公司持有[^。；]{0,75}核发的$',context) and after.startswith('号企业法人营业执照'))
                if not labelled and not licence:continue
                if any(word in context for word in ('子公司基本情况','控股股东基本情况','实际控制人基本情况')):continue
                rule='issuer_basic_information_note'
            witnesses.append({'page':index+1,'start_page':index if start<len(prefix) else index+1,'rule':rule,'normalized_excerpt':s[start:hit.end()+min(80,len(after))],
                              'registration_entity_id':number})
    return witnesses,None if witnesses else 'no_unambiguous_issuer_registration_section'

def main():
    candidates=read(BASE/'canonical_v8/non_lei_anchor_candidates.json')
    audit=read(OUT/'cn_gleif_authority_audit.json');output=[]
    universe={x['entity_id']:x for x in read(BASE/'production_work_v13/universe.json')['entities']}
    for candidate in candidates:
        item=candidate['candidate'];code=universe[candidate['entity_id']]['seed']['symbol']
        result={'entity_id':candidate['entity_id'],'code':code,'lei':item['lei'],'legal_name':item['legal_name'],
                'registration_key':item['registration_key'],'proofs':[],'unresolved':[]}
        if not lei_checksum(item['lei']):
            result['unresolved'].append('invalid_LEI_checksum');output.append(result);continue
        registrations=audit['registration_lookup']['|'.join(item['registration_key'])]
        survivors=[r for r in registrations if r['Registration.RegistrationStatus']!='DUPLICATE']
        if len(survivors)!=1 or survivors[0]['LEI']!=item['lei']:result['unresolved'].append('registration_collision')
        catalog=OUT/'full_catalogs'/(code+'.json')
        if not catalog.exists():result['unresolved'].append('catalog_pending');output.append(result);continue
        data=read(catalog)
        retry=OUT/'full_catalogs_retry'/(code+'.json')
        if retry.exists():data=read(retry)
        supplemental=OUT/'full_catalogs_supplement'/(code+'.json')
        if supplemental.exists() and not retry.exists():
            extra=read(supplemental)
            if extra.get('catalog_count_consistent'):
                data={**data,'rows':data['rows']+extra['rows'],'catalog_count_consistent':True,
                      'state':extra['state'] if extra['rows'] else data['state']}
        if not data.get('catalog_count_consistent') or not data['rows']:result['unresolved'].append(data['state'])
        if data.get('error'):result['unresolved'].append('unresolved_full_annual_retrieval')
        for row in data['rows']:
            path=BASE/'source_cache'/(row['source_key']+'.pages.json')
            if not path.exists():result['unresolved'].append('pdf_extraction_pending');continue
            pages=read(path);proofs,reason=registration_witnesses(pages,item['legal_name'],item['registration_key'][1],code)
            date=datetime.fromtimestamp(row['announcementTime']/1000,ZoneInfo('Asia/Shanghai')).date().isoformat()
            assert '/'+date+'/' in row['adjunctUrl']
            if proofs:result['proofs'].append({'source_key':row['source_key'],'catalog_source_key':row['catalog_source_key'],
                'announcement_id':row['announcementId'],'publication_date':date,'known_from':date+'T15:59:59.999999Z',
                'title':row['announcementTitle'],'witnesses':proofs})
            else:result['unresolved'].append({'source_key':row['source_key'],'reason':reason,
                'known_from':date+'T15:59:59.999999Z','title':row['announcementTitle']})
        output.append(result)
    write(OUT/'registration_proofs.json',{'entities':output,'proof_entities':sum(bool(r['proofs']) for r in output),
         'coverage':'Exact original-text issuer-registration section only; other patterns remain unresolved.'})
    print({'proof_entities':sum(bool(r['proofs']) for r in output),'candidate_entities':len(output),
           'rules':dict(Counter(w['rule'] for r in output for p in r['proofs'] for w in p['witnesses']))},flush=True)

if __name__=='__main__':main()
