"""Reviewed direct legal ownership; no fund-LP/state-control look-through."""
from .production import *


def main():
    store=GraphStore(WORK/'graph.sqlite',CONTRACT_ROOT)
    entities={r['canonical_name']:r for _,r in store.records('entity')}
    if '宇树科技股份有限公司' in entities:store.close();return
    now=utc_now()
    unitp=provenance('unitree_20260320','sse_disclosure','2026-03-20T15:59:59.999999Z','PDF-pages=12-14,57-59,74')
    gp=provenance('geely_20240430','sse_disclosure','2024-04-30T15:59:59.999999Z','PDF-page=35')
    def ensure(name,p,listed='unknown',parents=None):
        if name in entities:return entities[name]['entity_id']
        eid=stable_id('ent','dated-exchange-legal-name',name)
        e=make_entity(eid,name,p,listed,description='Legal company/partnership named in the cited exchange disclosure. Ownership rights are recorded separately; no government-control or fund-look-through assertion is made.')
        e['parent_entity_ids']=parents or []
        if listed=='unlisted':e['entity_type']='unlisted_company'
        e['record_id']=record_id('entity',e);store.append('entity',e);entities[name]=e;return eid
    def edge(child,parent,typ,share,p,asof,description):
        rid=stable_id('rel','direct-registered-equity',[child,parent,typ])
        r=base_record('relationship',rid,p)
        r.update(relationship_id=rid,source_entity_id=child,target_entity_id=parent,relationship_type=typ,scope={'description':description})
        period={'kind':'instant','start':{'precision':'date','value':asof}} if asof else {'kind':'unspecified','label':'As of prospectus signing; exact signing date unresolved; published 2026-03-20.'}
        r['measurements']=[{'measurement_id':stable_id('msr','equity',[rid,asof,share]),'metric':'direct_registered_equity_percentage','measurement':{'status':'present','value':share},'unit':{'code':'percent'},'value_type':'share','period':period,'scope':{'description':'Direct registered capital/share ownership only; not voting rights, actual control, fund commitment, or look-through economic ownership.'},'provenance':deepcopy(p),'raw_value_text':str(share)+'%'}]
        r['record_id']=record_id('relationship',r);store.append('relationship',r)
    with store.transaction():
        unit=ensure('宇树科技股份有限公司',unitp,'unlisted')
        children=['杭州宇树机器人有限公司','上海高羿科技有限公司','北京灵翌科技有限公司','深圳天羿科技有限公司','UNITREE LIMITED','宇树科技（宁波）有限责任公司','重庆宇羿科技有限公司']
        for name in children:
            child=ensure(name,unitp,parents=[unit])
            edge(child,unit,'subsidiary_of',100,unitp,None,'Explicitly disclosed wholly owned subsidiary. Formation dates in the prospectus do not establish earlier public knowledge of ownership.')
        for name,share in [('浙江容腾创业投资合伙企业（有限合伙）',1.1868),('杭州容腾二号创业投资合伙企业（有限合伙）',0.9220),('汉海信息技术（上海）有限公司',7.6114),('上海宇翼企业管理咨询合伙企业（有限合伙）',10.9414)]:
            owner=ensure(name,unitp);edge(unit,owner,'owned_by',share,unitp,None,'Direct share ownership disclosed in prospectus. Common GP, acting-in-concert status, voting rights and ultimate state ownership are separate and are not inferred here.')
        jv=ensure('杭州具身智能中试基地科技有限公司',unitp)
        for name,share in [('杭州高新科创集团有限公司',50),('杭州市数据集团有限公司',36),('杭州宇树机器人有限公司',10),('传化智联股份有限公司',4)]:
            owner=ensure(name,unitp);edge(jv,owner,'owned_by',share,unitp,None,'Direct disclosed equity in the pilot-base company. This stake is not an ownership stake in Unitree; government ownership of the other investors remains separately unresolved.')
        geely=ensure('浙江吉利控股集团有限公司',gp)
        owner=ensure('宁波翊马企业管理合伙企业（有限合伙）',gp)
        edge(geely,owner,'owned_by',9.7087,gp,'2023-12-31','Direct year-end equity holding disclosed on 2024-04-30; not available in 2024Q1 or 2024Q2 opening snapshots. Li Shufu direct equity, attributed control and voting are separate unsupported person-ledger facts.')
    store.close()


if __name__=='__main__':main()
