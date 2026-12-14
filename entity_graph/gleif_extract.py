"""Stream GLEIF archive; retain complete matching rows and exact source keys.

Exact normalized legal/alternate names generate deterministic matches. Chinese
short-name containment creates CANDIDATES ONLY, never automatic identity merges.
"""
import csv,io,json,zipfile
from .holdings import BASE,issuer_key


def zipped_rows(path):
    with zipfile.ZipFile(path) as z:
        files=[n for n in z.namelist() if n.endswith('.csv')]
        assert len(files)==1
        with io.TextIOWrapper(z.open(files[0]),encoding='utf-8-sig',newline='') as f:
            yield from csv.DictReader(f)


def names(row):
    return [v for k,v in row.items() if v and (k=='Entity.LegalName' or ('EntityName.' in k and k.rsplit('.',1)[-1].isdigit()))]


def main():
    seeds=json.loads((BASE/'holdings_seeds.json').read_text(encoding='utf8'))
    private=json.loads((BASE/'source_cache/acfic_500_2023.rows.json').read_text(encoding='utf8'))[3:]
    keys={issuer_key(r['name']) for r in seeds}|{issuer_key(r[1]) for r in private}
    cshort={r['name'] for r in seeds if r['market']=='CN'}
    matches=[];n=0
    for row in zipped_rows(BASE/'source_cache/gleif_lei_20231231.body'):
        n+=1
        ns=names(row); exact=sorted({issuer_key(x) for x in ns}&keys)
        candidates=[]
        if row['Entity.LegalAddress.Country']=='CN':
            candidates=[s for s in cshort if len(s)>=3 and any(s in x for x in ns)]
        if exact or candidates:
            matches.append({'row':row,'exact_keys':exact,'shortname_candidates':candidates})
        if n%500000==0:print(n,len(matches),flush=True)
    (BASE/'gleif_identity_candidates.json').write_text(json.dumps(matches,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print('scanned',n,'matches',len(matches),flush=True)


if __name__=='__main__':main()
