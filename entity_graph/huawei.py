"""Private strategic enterprise with dated annual-report profile revisions."""
from .production import *


def main():
    store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    eid=stable_id('ent','huawei-annual-report-legal-issuer','Huawei Investment & Holding Co., Ltd.')
    if any(r['entity_id']==eid for _,r in store.records('entity')):store.close();return
    p=provenance('huawei_2022_report','issuer_disclosure','2023-03-31T15:59:59.999999Z','PDF-page=144')
    releaseproof=provenance('huawei_20230331','issuer_disclosure','2023-03-31T15:59:59.999999Z','dated-annual-report-release')
    p['external_sources']+=releaseproof['external_sources']
    e=make_entity(eid,'Huawei Investment & Holding Co., Ltd.',p,'private',description='The 2022 annual report explicitly describes this legal issuer as a private company wholly owned by employees. Registered holders, employee participation rights and voting/control rights are not equated. No government-ownership percentage is inferred.')
    e['entity_type']='private_company';e['aliases']=[{'name':'Huawei','language':'en','alias_type':'trade'}];e['record_id']=record_id('entity',e)
    with store.transaction():
        store.append('entity',e)
        p2=provenance('huawei_20240329','issuer_disclosure','2024-03-29T15:59:59.999999Z','annual-report-2023-business-segments')
        n=deepcopy(e);n.update(recorded_at=utc_now(),supersedes_record_id=e['record_id'])
        n['temporal'].update(known_from='2024-03-29T15:59:59.999999Z',available_at=n['recorded_at'])
        n['provenance']['external_sources']+=p2['external_sources']
        n['profile']['provenance']=deepcopy(n['provenance'])
        n['profile']['business_segments']=['ICT infrastructure','Consumer','Cloud computing','Digital power','Intelligent automotive solutions']
        n['business_scope']={'description':'Business segments explicitly reported in the 2023 annual-results announcement.'}
        n['record_id']=record_id('entity',n);store.append('entity',n)
    store.close()


if __name__=='__main__':main()
