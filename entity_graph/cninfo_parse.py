"""Conservative deterministic identity extraction from retained dated reports."""
import re
from collections import Counter
from .production import *
from .announcement_titles import report_year_from_title
OUT=BASE/'expansion_20260923'
def clean(text):return re.sub(r'\s+','',text).replace('（','(').replace('）',')')
LEGAL=re.compile(r'^([\u4e00-\u9fffA-Za-z0-9()（）·]{2,70}?(?:股份有限公司|股份公司|有限公司))')

def risk_names(pages):
    front='\n'.join(clean(line) for page in pages[:4] for line in page.splitlines())
    risk=[]
    for pat in [r'(?:证券|公司)简称[:：]([*STＳＴ\u4e00-\u9fffA-Za-z0-9]{2,20})',r'股票简称([*STＳＴ\u4e00-\u9fffA-Za-z0-9]{2,20}?)股票代码']:
        for m in re.finditer(pat,front):
            if re.match(r'\*?ST',m[1]):risk.append(m[1].split('公告编号')[0])
    return sorted(set(risk))

def parse(row,item,pages):
    compact=clean('\n'.join(pages));front=clean('\n'.join(pages[:4]));seed=item['seed']
    legal=None;legal_page=None
    for i,page in enumerate(pages[:3],1):
        for line in page.splitlines():
            match=LEGAL.match(clean(line))
            if match and not match[1].startswith(('本公司','根据','公司名称')):
                legal=match[1];legal_page=i;break
        if legal:break
    reasons=[]
    title_front=front
    for year,last in [(2022,'二'),(2023,'三'),(2024,'四'),(2025,'五')]:
        for zero in ('零','〇','○'):title_front=title_front.replace('二'+zero+'二'+last,str(year))
    if not re.search(str(row['report_year'])+r'(?:年?年度报告[_()]?摘要|年度业绩公告\(年度报告摘要\))',title_front):
        reasons.append('document_is_not_the_indexed_annual_summary')
    if not legal:reasons.append('full_legal_name_not_unambiguously_extracted')
    # Preserve token boundaries when the A/H codes occupy adjacent table cells.
    # Removing all whitespace first would concatenate e.g. 600028 and 00386.
    code_pattern=r'(?<!\d)'+seed['symbol']+r'(?!\d)'
    if not (re.search(code_pattern,'\n'.join(pages[:4])) or re.search(code_pattern,front)):reasons.append('security_code_not_on_front_pages')
    # Identity join requires both the dated source symbol and issuer short name.
    if clean(seed['name']) not in front:reasons.append('dated_issuer_short_name_not_corroborated_on_front_pages')
    industry=[]
    for pat in [r'(?<!子)公司(?:所属|所处|属于)的?行业(?:为|是)[“"《]?([^。；，,\n]{2,35}业)',r'(?<!子)公司属于[“"]([^”"]{2,45})[”"]']:
        for m in re.finditer(pat,compact):
            value=m[1].strip('“”"')
            if value.endswith('业') and '行业' not in value and len(value)<=45 and not any(x in value for x in ('增长','发展','市场','主要','公司','根据','知识密集','轻资产')):industry.append(value)
    activities=[]
    for pat in [r'(?<!子)公司主要从事([^。；]{3,100})[。；]',r'(?<!子)公司(?:的)?主营业务(?:为|是)([^。；]{3,100})[。；]',r'(?<!子)公司主要业务(?:为|是)([^。；]{3,100})[。；]']:
        for m in re.finditer(pat,compact):
            if len(m[1])<=70 and not any(x in m[1] for x in ('未来','拟','将','预计')):activities.append(m[1])
    risk=risk_names(pages)
    return {'entity_id':item['entity_id'],'source_key':row['source_key'],'announcement_id':row['announcementId'],'publication_date':row['adjunctUrl'].split('/')[1],'symbol':seed['symbol'],'report_year':row['report_year'],'legal_name':legal,'legal_name_page':legal_page,'industry':sorted(set(industry)),'reported_activities':list(dict.fromkeys(activities))[:3],'risk_warning_names':sorted(set(risk)),'identity_admission':'supported' if not reasons else 'unresolved','unresolved_reasons':reasons,'source_page_count':len(pages)}

def main():
    u={x['entity_id']:x for x in read(BASE/'production_work_v4/universe.json')['entities']}
    downloads=read(OUT/'cninfo_downloads.json') if (OUT/'cninfo_downloads.json').exists() else []
    symbols={x['seed'].get('symbol'):x for x in u.values() if x['seed']['source_key'].startswith('csi')}
    for year in (2022,2023,2024,2025):
        for row in read(OUT/f'cninfo_index_{year}.json')['rows']:
            if row['secCode'] in symbols and report_year_from_title(row['announcementTitle'])==year:
                key='cninfo_pdf_'+row['announcementId']
                if (BASE/'source_cache'/(key+'.receipt.json')).exists():downloads.append({**row,'entity_id':symbols[row['secCode']]['entity_id'],'report_year':year,'source_key':key,'download_status':'retained'})
    if (OUT/'cninfo_targeted_downloads.json').exists():downloads+=read(OUT/'cninfo_targeted_downloads.json')
    if (OUT/'cninfo_unlabeled_downloads.json').exists():
        for row in read(OUT/'cninfo_unlabeled_downloads.json'):
            path=BASE/'source_cache'/(row['source_key']+'.pages.json')
            if not path.exists():continue
            if row['download_status']!='retained':continue
            front=clean('\n'.join(read(path)[:4]))
            for year,last in [(2022,'二'),(2023,'三'),(2024,'四'),(2025,'五')]:
                for zero in ('零','〇','○'):front=front.replace('二'+zero+'二'+last,str(year))
            years=set(re.findall(r'(202[2-5])(?:年?年度报告摘要|年度业绩公告\(年度报告摘要\))',front))
            if len(years)==1:downloads.append({**row,'report_year':int(next(iter(years)))})
    for path in (BASE/'source_cache').glob('cninfo_target_v2_*.body'):
        for row in read(path).get('announcements') or []:
            year=report_year_from_title(row['announcementTitle'])
            key='cninfo_pdf_'+row['announcementId']
            if row['secCode'] in symbols and year and (BASE/'source_cache'/(key+'.receipt.json')).exists():
                downloads.append({**row,'entity_id':symbols[row['secCode']]['entity_id'],'report_year':year,'source_key':key,'download_status':'retained'})
    downloads=list({r['announcementId']:r for r in downloads if r['download_status']=='retained'}.values());out=[]
    reviewed=read(OUT/'reviewed_identity_overrides.json') if (OUT/'reviewed_identity_overrides.json').exists() else {}
    for row in downloads:
        path=BASE/'source_cache'/(row['source_key']+'.pages.json')
        if row['download_status']!='retained' or not path.exists():continue
        result=parse(row,u[row['entity_id']],read(path))
        if row['source_key'] in reviewed:
            correction=reviewed[row['source_key']]
            assert correction['source_sha256']==read(BASE/'source_cache'/(row['source_key']+'.receipt.json'))['sha256']
            result.update(legal_name=correction['legal_name'],legal_name_page=correction['legal_name_page'],visual_identity_review=correction)
            result['unresolved_reasons']=[x for x in result['unresolved_reasons'] if x!='full_legal_name_not_unambiguously_extracted']
            result['identity_admission']='supported' if not result['unresolved_reasons'] else 'unresolved'
        out.append(result)
    write(OUT/'cninfo_parsed.json',out)
    print({'reports':len(out),'supported_reports':sum(x['identity_admission']=='supported' for x in out),'resolved_entity_candidates':len({x['entity_id'] for x in out if x['identity_admission']=='supported'}),'reasons':dict(Counter(z for x in out for z in x['unresolved_reasons']))})
if __name__=='__main__':main()
