"""Preserve additional official findings with explicit unresolved legal boundaries."""
import re
from .context_candidates import OUT,source,digest
from .production import BASE,read,write
from .store import utc_now

def main():
    now=utc_now();fec='fec_intel_form1_20240524';unitree='unitree_contact_20261026'
    pages=read(OUT/(fec+'.pages.json'));assert 'Intel Corporation' in pages[2] and 'C00125641' in pages[0]
    html=(BASE/'source_cache'/(unitree+'.body')).read_text(encoding='utf8')
    assert '杭州总部' in html
    address=re.search(r'地址：\s*([^<]+)',html)[1].strip()
    u=source(unitree,'Contact page; 杭州总部 and 地址 fields')
    rows=[{'evidence_id':'intel_fec_connected_organization_20240524','entity_id':'ent_d4c8c169a848e68d6c46199cf0ea0966',
        'kind':'political_committee_connection','evidence_status':'source_observation',
        'committee_id':'C00125641','committee_name':'Intel Corporation Political Action Committee (IPAC)',
        'connection_type':'connected_organization','connected_organization':'Intel Corporation',
        'known_from':'2024-05-25T03:59:59.999999Z','available_at':now,'valid_from':None,'valid_to':None,
        'source':source(fec,'PDF pages 1,3; Connected Organization checkbox visually verified'),
        'not_asserted':['Corporate treasury political donation','Donation recipient','Contribution amount','Ongoing payment pattern'],
        'rc1_admission':'contract_gap; not represented as investor_in or strategic_partner_of'},
        {'evidence_id':'unitree_headquarters_website_observed_20261026','entity_id':None,
        'kind':'brand_headquarters_location','evidence_status':'source_observation_with_unresolved_legal_subject',
        'source_brand':'宇树科技 / Unitree','reported_role':'杭州总部','address':address,
        'known_from':u['retrieved_at'],'available_at':now,'valid_from':None,'valid_to':None,
        'source':u,'historical_publication_date':None,'state_ownership_percentage':None,
        'government_tie_strength':None,'legal_entity_join':'unresolved; do not merge similarly named subsidiaries',
        'rc1_admission':'withheld_identity_boundary; current web page not backfilled into ten historical quarters'}]
    for r in rows:
        s=r['source'];receipt=read(BASE/'source_cache'/(s['source_key']+'.receipt.json'))
        assert s['sha256']==digest(BASE/'source_cache'/receipt['file'])
    write(OUT/'targeted_evidence.json',{'built_at':now,'rows':rows,'no_donation_or_state_control_inference':True,
        'future_work':[{'subject':'Geely Ningbo headquarters project','url':'https://www.bl.gov.cn/art/2024/8/2/art_1229748509_4418391.html',
          'publication_date':'2024-08-02','reported_applicant':'宁波吉行置业有限公司','stage':'design_plan_public_notice',
          'status':'web_read_only_raw_TLS_retrieval_failed','restrictions':'Not proof of completed headquarters relocation, equity ownership, or governmental control.'}]})
    print({'additional_source_observations':2,'historical_visible_observations':1,'unresolved_brand_legal_join':1})

if __name__=='__main__':main()
