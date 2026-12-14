"""Human handoff for the validated context supplement, separate from graph facts."""
from pathlib import Path
import shutil
from .production import BASE,RELEASE,read

def main():
    root=BASE/'releases'/RELEASE;qa=read(root/'qa_report.json');c=read(root/'context/coverage.json')
    v=read(root/'context/validation.json');pkg=read(BASE/'releases'/(RELEASE+'-package-validation.json'))
    assert pkg['status']=='passed' and v['status']=='passed' and qa['integration_validation']['status']=='passed'
    lines=['# 02A 缺口补查与初步候选关系交付','', '日期：2026-10-26；当前正式部分版本：'+RELEASE+'；候选方法：context-candidates-v2。','',
      '## 缺口原因','',
      '不是单纯找不到资料。缺口包括已公开原文尚未收齐、可知日期未核实、法律主体与证券代码尚未对齐、当期上市资格尚未闭合，以及 RC1 对政治委员会／献金／政府补助／经济体关系缺少相应语义。行业和地域推断可以提供初步候选，不能代替这些原始证据。','',
      '## 本轮交付','',
      f'- [离线数据包](releases/{pkg["archive"]})',
      f'- [正式 QA](releases/{RELEASE}/QA_REPORT.md)',
      f'- [补充层验证](releases/{RELEASE}/context/validation.json)',
      f'- [逐季度补充覆盖](releases/{RELEASE}/context/coverage.json)',
      f'- [逐季度缺口与实体 ID](releases/{RELEASE}/context/coverage_gaps.json)',
      f'- [FEC、宇树及吉利的额外证据与待办](releases/{RELEASE}/context/targeted_evidence.json)','',
      '正式 admitted facts 为 **8,994**：档案 5,184、关系 2,023、暴露 741、证券映射 1,046，另有 40 个季度快照清单。对应 2,241 个实体、927 个关系身份、389 个暴露身份、1,043 个映射身份。相对 v11 本轮净增加 2 条映射；v13 与 v12 正式事实完全相同，只修订了可选候选层。','',
      '长城汽车 02333（HKD）与 82333（CNY）作为两个交易柜台共享同一 H 股 security_id。原页分别披露港币柜台上市日与人民币柜台启用日；公众可知时间取 2023-08-31 披露边界及法律身份依赖，不倒填处理时间。','',
      f'补充层有 **{c["observations"]:,} 条来源观察**，覆盖 **{c["core_entities_with_any_observation"]:,}/1,500 家核心候选**；另有 2 条定向证据。它们不计入上述 RC1 admitted 数量。','',
      '|观察类型|历史观察数|','|---|---:|']
    labels={'disclosed_contact_office':'披露的联系办公地址（不是自动认定总部）','headquarters_address':'总部地址及字段变更',
      'principal_activity':'主营活动陈述','industry_classification':'行业分类','historical_hk_security_reference':'历史 H 股代码参照',
      'supplier_manufacturing_geography':'苹果供应商制造地','government_award_announcement':'政府补助公告','important_operating_site':'重要经营基地'}
    for k,n in c['by_kind'].items():lines.append(f'|{labels[k]}|{n:,}|')
    lines+=['','## 港股与政商资料','',
      '港交所 2026-10-26 当前清单保留了 16,880 条证券行，其中 2,817 条为 Equity 类记录，不能当成 2,817 家不同企业。原文件工作表 dimension 只标到第 8 行，默认读取会误留前 5 条；已忽略该不完整范围并验证实际行数。当前清单不证明历史上市或历史合规。','',
      '历史年报中提取到 54 家核心候选的 164 条 H 股参照，核对了 161 个来源页。它们通常包含发行人、股类、香港交易所和代码，但币种或完整证券生命周期仍可能未知，因此没有强行全部升格为 RC1 security mapping。','',
      'FEC 2024-05-24 Form 1 原页明确把 Intel Corporation 列为 PAC C00125641 的 Connected Organization，复核了勾选框。关联组织、公司自有资金、员工捐款、PAC 向候选人的支出是不同概念；仍需逐笔 Schedule B 及修订链才能回答向哪些议员持续献金。','',
      '俄勒冈州 2024-03-20 公告披露 Intel 获得 1.15 亿美元州 CHIPS 奖励，并说明 Hillsboro 研发制造基地。保存为当次奖励公告观察，不表示款项已经全额支付或政府持有股权。','',
      '宇树官网当前明确写有杭州总部和地址；由于页面没有历史公开日期且品牌与具体法律主体的边界尚待核对，仅保存当前线索。吉利宁波总部项目找到 2024-08-02 官方设计方案公示，申请人为宁波吉行置业有限公司；公示不证明已竣工迁入，也不证明国资持股。原站 TLS 下载失败已记录，不把检索摘要冒充留存原文。','',
      '## 十季度补充层覆盖','',
      '|季度期初|有任一观察的核心候选|有行业／主营线索的核心候选|有历史港股参照的核心候选|可能竞争候选|可能上下游候选|',
      '|---|---:|---:|---:|---:|---:|']
    for q in c['quarterly_coverage']:
        n=q['candidate_counts'];lines.append(f'|{q["quarter"]}|{q["core_entities"]}|{q["industry_or_activity_core"]}|{q["hk_reference_core"]}|{n.get("possible_competitor",0)}|{n.get("possible_upstream",0)}|')
    lines+=['','2026Q2 期初区域背景覆盖 1,344 家核心候选和 169 个辅助实体。当前时点有行业／主营线索的核心候选为 1,038 家；海外基金分类的历史公开日期尚未核实，不能把当前覆盖数写成历史覆盖数。','',
      '候选按两端当时已知的行业／主营业务及版本化规则生成。产品应用行业、客户行业、设备制造和零部件制造不自动作为发行人的自身经营角色。规则保留上游至下游方向；每个源主体／分组最多列五个候选对手，按 ID 的确定性顺序取样，既不是强度排序，也不是所有可能连边。季度 memberships 保存完整分组。','',
      '同业只表示可能相近及竞争，产业链环节适配只表示可能供需，地理同在只表示地方政策／经营背景。概率、关系强度、国资比例和控制权保持 unknown。头部工厂不能从普通办公地址推导；经济体地域背景也不能替代双边贸易量、条约或制裁事实。','',
      '## 验证与使用','',
      f'{qa["unit_tests"]["count"]} 项测试通过；正式 RC1 兼容 schema、40 组季度状态重放、PIT 与历史 operational replay 排除通过。补充层 {v["schema_valid_observations"]:,} 条观察通过 schema；{v["source_files_hash_verified"]:,} 个来源文件哈希核对；从 {v["gleif_original_rows_scanned"]:,} 行原始归档重验 {v["gleif_headquarters_baselines_verified"]} 个总部基线；十季度补充快照重放通过。','',
      'v13 仅在全体正式事实、40 份季度状态及 v12 验证报告哈希一致后复用原始来源验证结果，并重新独立加载 v13 快照。候选 v1 和修订前草稿保留审计，使用时以 v13 中的 context-candidates-v2 为准。','',
      '```python','from pathlib import Path','from entity_graph.context_candidates import ContextProduct',
      f'root = Path("data/entity_graph_history/2024q1_2026q2/releases/{RELEASE}")',
      'context = ContextProduct(root / "context")',
      'result = context.lookup(entity_id, known_at="2026-03-31T23:59:59.999999Z",',
      '                        include_hypotheses=True)','```','',
      '默认不返回候选边；显式 include_hypotheses 才返回。正式事实仍通过 GraphProduct 查询；完整性门槛继续 FAIL，默认不允许作为 03 全量生产输入。历史资格、香港独立发行人覆盖、实际经营关系、直接／穿透控制和经济体政策贸易尚未完成。原年报批次 2,323 份未收集清单也未因本轮定向补查而关闭。','',
      '数据包 SHA-256：`'+pkg['sha256']+'`。原始大文件保留在 source_cache，包内提供来源哈希与记录、查询代码、快照及验证结果。']
    target=BASE/'GAP_FILL_REPORT_2026-10-26.md';target.write_text('\n'.join(lines)+'\n',encoding='utf8')
    previous=BASE/'DELIVERY_SUMMARY.md';archive=BASE/'DELIVERY_SUMMARY_v11.md'
    if previous.exists() and not archive.exists():shutil.copy2(previous,archive)
    previous.write_text('# 02A 当前交付入口\n\n当前版本 '+RELEASE+'，正式事实 8,994 条；候选层为 context-candidates-v2。完整性仍未完成。\n\n[2026-10-26 补查交付报告](GAP_FILL_REPORT_2026-10-26.md)\n\n[v11 暂停时汇总](DELIVERY_SUMMARY_v11.md)\n',encoding='utf8')
    print(target)

if __name__=='__main__':main()
