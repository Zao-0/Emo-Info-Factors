"""Fill the US scope from the dated SPY report without inventing LEI matches."""
from .production import *
from .holdings import issuer_key
import re


def key(name):
    return re.sub(r'(class[abc]|reit)$','',issuer_key(name))


def main():
    work=BASE/'production_work_v2';u=read(work/'universe.json');store=GraphStore(work/'graph.sqlite',CONTRACT_ROOT)
    existing={key(r['canonical_name']) for k,r in store.records('entity')}
    existing|={key(x['seed']['name']) for x in u['entities']}
    seeds=read(BASE/'holdings_seeds.json')
    displays={key(x['name']):x['name'] for x in seeds if x['source_key']=='ishares_2023'}
    count=sum(x['category']=='other_us_issuers' for x in u['entities'])
    with store.transaction():
        for row in [x for x in seeds if x['source_key']=='spy_2023']:
            if count>=500:break
            k=key(row['name'])
            if k in existing:continue
            # Normalize spacing only when another table provides the identical
            # normalized issuer spelling; otherwise keep the source spelling.
            name=displays.get(k,row['name'])
            eid=stable_id('ent','spy2023-dated-disclosed-issuer',k)
            p=provenance('spy_2023','asx_disclosure','2023-12-12T23:59:59.999999Z','page='+str(row['page'])+';issuer='+k)
            e=make_entity(eid,name,p,'listed',description='Named common-stock issuer in the SPDR S&P 500 ETF Trust 2023 annual investment schedule as of 2023-09-30, disclosed through ASX on 2023-12-12. Legal-registration ID, exchange MIC, symbol and historical listing-compliance status are unresolved; no guessed security mapping is emitted.')
            store.append('entity',e)
            u['entities'].append({'entity_id':eid,'category':'other_us_issuers','seed':row,'identity_authority':'dated_disclosed_security_issuer','legal_name_status':'unresolved','risk_eligibility':'pending_verification','lei':None})
            existing.add(k);count+=1
    write(work/'universe.json',u);print('US core candidates',count,'total',len(u['entities']))
    store.close()


if __name__=='__main__':main()
