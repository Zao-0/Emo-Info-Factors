"""Explicitly reviewed January 4 announcements and their later source views."""
import re
from copy import deepcopy
from cls_event_batch import BASE,load,save,sources,ident
from cls_candidate_helpers import part

def update():
    raw={r['document_id']:r for d in ['20260101','20260102','20260103','20260104','20260105'] for r in sources(d)}
    candidates={}
    for p in (BASE/'support/candidates').glob('*.json'):
        if re.fullmatch(r'cls_\d{8}_\d{5}',p.stem) and (BASE/'work'/p.stem/'receipt.json').exists():
            for a in load(p):candidates[a['source_record_id']]=a
    def group(key,sub,actor,docs,scope,obj=None,typ='organization',objtyp='organization'):
        members=[]
        for d in docs:
            r=raw['doc_cls_detail_'+str(d)];a=candidates[r['record_id']]
            es=[e for e in a['events'] if e['subtype']==sub and any(p['mention']==actor and p['role']=='subject' for p in e['participants'])]
            assert len(es)==1,(d,sub,actor,len(es))
            e=es[0];ps=[part(actor,typ)]+([part(obj,objtyp,'object')] if obj else [])
            # Preserve every other source mention as context. Only action identity
            # roles are aligned; quantities, assertions and times stay untouched.
            for p in e['participants']:
                if p['mention'] not in {actor,obj}:ps.append(dict(deepcopy(p),role='related'))
            members.append(dict(document_id=r['document_id'],content_hash=a['content_hash'],event_id=ident('evt_',[r['record_id'],sub,e['verb'],e['summary'],e['quote']]),participants=ps))
        return dict(group=key,scope={'description':scope},reason=scope+'。核对原文主体、对象、期间及进度一致，短讯与汇总是同一行动的来源视图；统一身份角色，其他原文实体保留为相关方。各来源数字、条件、报告精度和公开时间独立保留，不回填后文，不累加重复量。',members=members)
    table=[
      ('amec_zhonggui_6469_plan','acquisition','中微公司',[2246014,2246600,2247273],'中微公司拟购买杭州众硅64.69%股权的同一方案','杭州众硅'),
      ('tianlong_haomibo_control_plan','acquisition','天龙股份',[2247077,2247253,2247350],'天龙股份受让并增资苏州豪米波、最终持股54.8666%的同一拟议交易','苏州豪米波'),
      ('jincai_sanli_51_plan','acquisition','金财互联',[2247065,2247253],'金财互联6343.08万元收购及增资无锡三立51%股权计划','无锡三立机器人技术有限公司'),
      ('catl_20251231_buyback_progress','share_buyback','宁德时代',[2247061,2247253],'宁德时代截至2025-12-31累计回购1599万股、43.86亿元的进度披露'),
      ('dongcheng_202601_buyback_plan','share_buyback','东诚药业',[2247103,2247253],'东诚药业董事会通过1亿至2亿元、上限18元每股回购方案'),
      ('bailong_2025_profit_guidance','earnings_guidance','百隆东方',[2247075,2247253,2247350],'百隆东方2025年度净利润预告，非审计年报'),
      ('meigu_restructuring_warning_removal_application','risk_warning_removal','*ST美谷',[2247062,2247253],'美谷重整完成后申请撤销其中一项退市风险警示，其他警示仍在且本项尚待批准'),
      ('xinxiang_north_cellulose_restart','facility_restart','新乡化纤',[2247068,2247253],'新乡化纤北区生物质纤维素长丝线改造后自2026-01-01恢复生产'),
      ('greatwall_hunan_silver_below5_sale','divestiture','长城资产',[2247070,2247253],'长城资产2025-12-11至30日减持湖南白银1791万股、降至5%以下','湖南白银'),
      ('jinggong_first_pan_line_start','factory_opening','精工科技',[2247076,2247253],'精工科技首条PAN碳纤维原丝线12月31日投料、1月2日首批产品的同次投产'),
      ('guomao_haizheng_606_sale_plan','divestiture','浙江省国际贸易集团有限公司',[2247086,2247253],'国贸集团拟公开征集转让海正药业6.06%股权，受让人未定','海正药业'),
      ('mengwang_helicopter_drone_intent','partnership_agreement','梦网科技',[2247093,2247253],'梦网科技与神州六合签6000万元重载无人机研发生产初步意向','江西神州六合直升机有限责任公司'),
      ('zhongjian_robot_research_approval','research_program','中坚科技',[2247095,2247253],'中坚科技董事会批准四足及智能机器人前期研发'),
      ('huasu_hongtai_private_placement_plan','equity_issuance','华塑控股',[2247102,2247253],'华塑控股拟向宏泰集团定增2.08亿股、募资不超6亿元','宏泰集团'),
      ('longjian_2025_preliminary_results','periodic_results','龙建股份',[2247106,2247253],'龙建股份2025年度业绩快报营收176.85亿元、归母净利4.05亿元'),
      ('zhenhua_convertible_878_plan','debt_issuance','振华股份',[2247114,2247253],'振华股份拟发行可转债募资不超8.78亿元用于项目与还贷'),
      ('zhongzhuang_restructuring_control_change','control_rights_change','*ST中装',[2247124,2247253],'中装重整执行后上海恒涔受让3.12亿股、实际控制人变为龙吉生'),
      ('xingqi_atropine_two_strengths_approval','permit_grant','国家药品监督管理局',[2247126,2247253],'国家药监局批准兴齐眼药阿托品滴眼液新增0.02%及0.04%规格','兴齐眼药','regulator'),
      ('shengyi_songshan_ccl_45bn_intent','investment_program','生益科技',[2247129,2247253,2247350],'生益科技与东莞松山湖签45亿元高性能覆铜板项目投资意向'),
      ('shengxing_2025_private_placement_plan','equity_issuance','昇兴股份',[2247054,2247253],'昇兴股份筹划2025年度向特定对象发行A股'),
      ('bytedance_doubao_glasses_shipment_report','product_launch','字节跳动',[2247833,2247885,2248419],'蓝鲸供应链人士关于豆包AI眼镜即将分版本出货的同一报道','豆包','organization','product'),
      ('bofa_duolingo_buy_upgrade','rating_upgrade','美国银行',[2248417,2248420],'美国银行将多邻国从中性上调买入；目标价调整另属动作，不反填无目标价快讯','多邻国'),
      ('tianchen_inspur_framework_20251231','partnership_agreement','天臣医疗',[2248413,2248419],'天臣医疗与浪潮数科2025-12-31签医疗智能制造及机器人产业化合作'),
      ('guangsheng_hbv_national_project','research_program','广生中霖',[2248326,2248413,2248526],'广生中霖参与慢性乙肝临床治愈联合方案国家重大专项立项'),
      ('gac_huawei_framework_20260105','partnership_agreement','广汽集团',[2248419,2248528],'广汽集团与华为终端2026-01-05签全面合作框架'),
      ('neuralink_2026_mass_production_plan','production_plan','Neuralink',[2246022,2246232,2246248,2247477,2247515,2247581,2247885,2247927,2248009,2248031,2248099,2248131,2248488],'马斯克宣布Neuralink于2026年启动脑机接口设备大规模生产的同一计划；产量及自动植入方案按各来源保存，非已量产'),
    ]
    additions=[group(*args) for args in table]
    path=BASE/'support/cross_batch_reviews.json';old=load(path);new={g['group']:g for g in additions};known={g['group'] for g in old}
    save(path,[new.get(g['group'],g) for g in old]+[g for g in additions if g['group'] not in known])
    print('Added/updated',len(additions),'explicit announcement identities')

if __name__=='__main__':update()
