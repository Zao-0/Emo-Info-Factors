"""Source-pinned cross-day identities reviewed from the actual January 2 texts."""
import re
from cls_event_batch import BASE,load,save,sources
from cls_candidate_helpers import part

def update():
    rows={}
    for folder in (BASE/'work').glob('cls_*'):
        if re.fullmatch(r'cls_\d{8}_\d{5}',folder.name) and (folder/'receipt.json').exists():
            rows.update({r['document_id']:r for r in load(folder/'structured_event.json')})
    raw={r['document_id']:r for day in ['20260102','20260103','20260104','20260105'] for r in sources(day)}
    def members(doc,sub,actor,typ='organization'):
        key='doc_cls_detail_'+str(doc)
        es=[e for e in rows[key]['events'] if e['taxonomy']['event_subtype']==sub and any(p['mention']==actor and p['role']=='subject' for p in e['participants'])]
        assert es,(doc,sub,actor)
        return [dict(document_id=key,content_hash=raw[key]['content_hash']['value'],event_id=e['event_id'],participants=[part(actor,typ)]) for e in es]
    groups=[
        dict(group='tesla_2025_year_end_vehicle_delivery_release',scope={'description':'特斯拉2025年末季度与全年交付数据公布，所有期间数量和预估各自留在源内'},
             reason='三篇指向1月2日特斯拉同一2025Q4及全年运营数据公布；6466把季度和全年拆成两条来源断言，6491合在一条，统一经济动作而保留断言。164万、约160万和1636129为不同报道精度，不互相替换，季度15.6%和16%也不互相回填。生产及储能另组。',
             members=sum([members(d,'sales_measurement','特斯拉') for d in [2246466,2246484,2246491,2246526,2246527]],[])),
        dict(group='tesla_2025_year_end_vehicle_production_release',scope={'description':'特斯拉2025年末汽车生产数据披露，季度与全年原始期间分别保存'},
             reason='6466和6491同一Q4实际产量434358，前者有同比及预估、后者补全年1654667；不可用交付量跌幅替代生产或把后文全年量补到前文。',
             members=members(2246466,'production_measurement','特斯拉')+members(2246491,'production_measurement','特斯拉')+members(2246526,'production_measurement','特斯拉')),
        dict(group='tesla_2025_year_end_storage_deployment_release',scope={'description':'特斯拉2025年末储能部署数据披露，Q4及全年分别保存'},
             reason='6479短讯与6491长文均为Q4 14.2GWh和全年46.7GWh同次披露。长文独有前季12.5及上年31.4不回填短讯；装机为期间新增部署，不是运营存量总容量。',
             members=members(2246479,'capacity_measurement','特斯拉')+members(2246491,'capacity_measurement','特斯拉')+members(2246527,'capacity_measurement','特斯拉')),
        dict(group='byd_2025_year_end_bev_sales_release',scope={'description':'比亚迪2025全年纯电动车销量数据披露'},
             reason='6484约226万近28%与6491精确2256700和27.86%为同一比亚迪纯电年度销量公布，原有报告精度各自保存。不同于特斯拉经营主体，也不同于比亚迪包含插混的新能源总量。',
             members=members(2246484,'sales_measurement','比亚迪')+members(2246491,'sales_measurement','比亚迪')+members(2246526,'sales_measurement','比亚迪')),
        dict(group='fed_20260102_on_rrp_usage_release',scope={'description':'美联储2026-01-02隔夜逆回购使用规模披露'},
             reason='6505短讯与6527隔夜摘要均为周五56.67亿美元，上期1059.93亿美元；并非新的降息或另一笔累计投放，原文当前/前期数量分别保留。',
             members=members(2246505,'liquidity_operation','美联储','central_bank')+members(2246527,'liquidity_operation','美联储','central_bank'))]
    path=BASE/'support/cross_batch_reviews.json';old=load(path);new={g['group']:g for g in groups};known={g['group'] for g in old}
    save(path,[new.get(g['group'],g) for g in old]+[g for g in groups if g['group'] not in known])
    print('Added/updated',len(groups),'reviewed January 2 identities')

if __name__=='__main__':update()
