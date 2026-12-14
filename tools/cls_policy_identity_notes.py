"""Source-pinned manual reconciliation of split policy flashes and follow-up views."""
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
 def group(key,actor,typ,scope,selectors,obj=None,objtyp='organization'):
  ms=[]
  for d,sub,needle in selectors:
   r=raw['doc_cls_detail_'+str(d)];a=candidates[r['record_id']]
   es=[e for e in a['events'] if e['subtype']==sub and (needle is None or needle in e['summary'])]
   assert es,(d,sub,needle)
   for e in es:
    ps=[part(actor,typ)]+([part(obj,objtyp,'object')] if obj else [])
    for p in e['participants']:
     if p['mention'] not in {actor,obj}:ps.append(dict(deepcopy(p),role='related'))
    ms.append(dict(document_id=r['document_id'],content_hash=a['content_hash'],event_id=ident('evt_',[r['record_id'],sub,e['verb'],e['summary'],e['quote']]),participants=ps))
  return dict(group=key,scope={'description':scope},reason='逐源核对文件名称、机关、时期或机构观点及对应动作：'+scope+'。分散快讯是同一文件发布或同一具体意见的不同内容，组成同一经济动作；仍保留每条原文断言、公开时间、数值及计划/实际状态，后文不反填早文。对象和相关方归一不丢弃原文实体。',members=ms)
 g=[]
 g.append(group('shanghai_business_environment_plan_2026','上海','government','上海市2026年加快打造国际一流营商环境行动方案的公布及不同条款',[(d,'rule_adoption',None) for d in [2246974,2246978,2246979,2246982,2246983,2246988]]))
 g.append(group('national_solid_waste_plan_202601','国务院','government','国务院固体废物综合治理行动计划发布，收集分散披露的许可、费用、循环利用、监管及整治条款',[(d,'rule_adoption',None) for d in [2247133,2247137,2247138,2247140,2247141,2247143,2247144,2247145,2247146,2247184]]+[(d,'rule_adoption','固废') for d in [2247214,2247350,2246390]]+[(d,'rule_adoption','固体废物') for d in [2247260,2247274]]))
 g.append(group('shanghai_low_altitude_cluster_measures_2028','上海','government','上海低空经济先进制造业集群措施发布及2028年目标，尚非产业规模已实现',[(d,'rule_adoption','低空') for d in [2247066,2247131,2247214,2247350,2247411]]))
 g.append(group('pboc_one_time_credit_repair_20260101','中国人民银行','central_bank','人民银行自2026-01-01实施的一次性个人信贷信用修复政策，条件和期限按各来源保留',[(d,'rule_adoption',None) for d in [2246570,2246580]],'个人信用报告','product'))
 g.append(group('bulgaria_euro_adoption_20260101','保加利亚','government','保加利亚2026-01-01加入欧元区及货币法偿过渡安排',[(d,'fx_policy_action',None) for d in [2246004,2247304]]))
 g.append(group('cfra_cautious_2026_equity_outlook','CFRA','organization','CFRA Sam Stovall在中期选举年保持看多但调低乐观程度的同一观点',[(2248442,'coverage_update','CFRA'),(2248466,'coverage_update','CFRA')]))
 g.append(group('bofa_cautious_2026_equity_outlook','美国银行证券','organization','美国银行证券Roloff/Subramanian因资本密集、高估值和就业裂痕采取谨慎立场的同一报告',[(2248442,'coverage_update','美国银行证券'),(2248466,'coverage_update','美国银行证券')]))
 g.append(group('samsung_gemini_800m_device_target_2026','三星','organization','三星2026年搭载谷歌Gemini AI功能设备数量增至8亿部的同一覆盖目标，非新设备产销',[(2247884,'coverage_update','8亿'),(2248441,'coverage_update','8亿'),(2248463,'coverage_update','8亿')],'谷歌Gemini','product'))
 g.append(group('trendforce_2026q1_memory_contract_price_forecast','TrendForce','organization','TrendForce对2026Q1 DRAM合约价环比55至60%、NAND环比33至38%的同一预测，非已经成交',[(2248292,'coverage_update','TrendForce'),(2248463,'coverage_update','TrendForce')],'DRAM','product'))
 g.append(group('swiss_maduro_asset_freeze_20260105','瑞士','government','瑞士决定冻结马杜罗及相关人员在瑞资产；标题残缺来源不反填期限、金额或名单',[(2248306,'coverage_update','瑞士'),(2248453,'coverage_update','瑞士')],'马杜罗',None))
 g.append(group('goldman_overweight_china_20260105','高盛','organization','高盛1月5日报告建议2026高配中国股票，完整报告与摘要仅合并身份，不反填预测回报',[(d,'recommendation_publication','高配中国') for d in [2248028,2248031,2248429,2248433,2248479,2248488]],'中国','region'))
 g.append(group('goldman_tsmc_target_2330_20260105','高盛','organization','高盛将台积电目标价上调35%的同次修订，2330新台币只属于明确给出价格的来源',[(2248441,'target_price_revision','目标价35%'),(2248494,'target_price_revision','目标价上调35%')],'台积电'))
 g.append(group('rlam_greetham_ai_inflation_risk_20260105','Royal London Asset Management','organization','Trevor Greetham持大型科技同时警告2026年底通胀和货币收紧风险的同一观点',[(d,'coverage_update','皇家伦敦') for d in [2248392,2248394]]))
 g.append(group('kling_26_high_quality_five_second_price','快手','listed_company','华福证券比较可灵2.6高品质五秒视频50灵感值与1.6同模式35灵感值；标准模式20灵感值另存，不混作同产品前值',[(d,'price_measurement','华福证券') for d in [2248009,2248185]],'可灵','product'))
 path=BASE/'support/cross_batch_reviews.json';old=load(path);new={x['group']:x for x in g};known={x['group'] for x in old}
 save(path,[new.get(x['group'],x) for x in old]+[x for x in g if x['group'] not in known]);print('Added/updated',len(g),'policy and outlook identities')

if __name__=='__main__':update()
