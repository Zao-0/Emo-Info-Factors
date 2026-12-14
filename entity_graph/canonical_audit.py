"""Generate auditable identity cases from dated legal names, never trade names."""
import re
import unicodedata
from collections import defaultdict
from .production import BASE,read,write
from .store import load_bundle

PREVIOUS=BASE/'releases/02a-2024q1-2026q2-v5'
OUT=BASE/'canonical_v6'

def legal_key(name):
    value=unicodedata.normalize('NFKC',name).casefold()
    value=''.join(x for x in value if x.isalnum())
    # Standard legal-form spellings only; no brands, word deletion or fuzzy edit distance.
    for a,b in [('incorporated','inc'),('corporation','corp'),('limited','ltd'),('company','co')]:
        value=re.sub(a+r'(?=ltd$|$)',b,value)
    return value

def main():
    rows=list(load_bundle(PREVIOUS/'records.jsonl'));entities=defaultdict(list)
    u={x['entity_id']:x for x in read(PREVIOUS/'universe.json')['entities']}
    for k,r in rows:
        if k=='entity':entities[r['entity_id']].append(r)
    exact=[]
    for group in read(PREVIOUS/'canonical_resolution_unresolved.json'):
        case={'name':group['normalized_name'],'candidates':[]}
        for c in group['candidates']:
            eid=c['entity_id'];records=entities[eid];item=u.get(eid,{})
            earliest=next(r for r in records if legal_key(r['canonical_name'])==legal_key(c['name']))
            case['candidates'].append({**c,'first_legal_name_record':earliest,'seed':item.get('seed'),
                'lei':item.get('lei'),'registration':{key:value for key,value in (item.get('gleif_row') or {}).items() if value and any(x in key for x in ('RegistrationAuthority','LegalAddress','LegalJurisdiction','LegalForm'))},
                'participating_shareholder_rows':[r for r in read(PREVIOUS/'shareholder_admission.json')['admissions'] if r['owner_entity_id']==eid][:3]})
        exact.append(case)
    write(OUT/'exact_name_cases.json',exact)
    # Detect contemporaneously overlapping legal aliases, excluding former/trade names.
    aliases=defaultdict(dict)
    for eid,versions in entities.items():
        latest=versions[-1]
        for name in [latest['canonical_name']]+[a['name'] for a in latest['aliases'] if a['alias_type']=='legal']:
            aliases[legal_key(name)][eid]=name
    candidates=[{'key':key,'entities':[{'entity_id':eid,'name':name,'core':eid in u} for eid,name in ids.items()]} for key,ids in aliases.items() if len(ids)>1]
    write(OUT/'legal_alias_candidates.json',candidates)
    print({'exact_cases':len(exact),'legal_alias_candidates':len(candidates)},flush=True)

if __name__=='__main__':main()
