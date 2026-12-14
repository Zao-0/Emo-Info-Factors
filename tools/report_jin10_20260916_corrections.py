"""Report actual artifacts; never equate a validation pass with gold accuracy."""
try:
    from workspace_paths import workspace_path
except ModuleNotFoundError:
    from _workspace import workspace_path
from collections import Counter
import hashlib
import json
from pathlib import Path
import zipfile

from jin10_20260916_store import DAY,read_json,read_bytes
from jin10_20260916_user_calibration import CALIBRATION
from jin10_20260916_coverage_calibration import CALIBRATION as COVERAGE_CALIBRATION

ROOT=Path(__file__).resolve().parents[1]
BASELINE=workspace_path('releases/jin10_20260916_before_correction_20260921.zip', root=ROOT)


def write(p,x):
    p.write_text(json.dumps(x,ensure_ascii=False,indent=2)+'\n',encoding='utf8')


def main():
    records=read_json('structured_event_20260916_v2.json')
    audit=read_json('v2/document_audit.json')
    q=read_json('v2/quarantined_candidates.json')
    actions=read_json('v2/economic_actions.json')
    candidates=read_json('v2/extraction_candidates.json')
    changes=read_json('v2/correction_audit.json')
    sweep=read_json('v2/partial_sweep_audit.json')
    sweep_by_source={x['source_index']:x for x in sweep}
    sweep_counts=Counter(x['current_coverage'] for x in sweep)
    with zipfile.ZipFile(BASELINE) as z:
        before=json.loads(z.read('structured_event_20260916_v2.json'))
    ev=[e for r in records for e in r['events']]
    oldev=[e for r in before for e in r['events']]
    ms=[m for e in ev for m in e['quantitative_evidence']]
    effects=[f for e in ev for f in e['semantic_channels']]
    coverage=Counter(r['extraction_meta']['coverage'] for r in records)
    reviewed=[x['source_index'] for x in audit if x['reviewed_in_correction']]
    changed_sources=sorted({x['source_index'] for x in changes})
    qstates=Counter(x['semantic_review_status'] for x in q)
    quarantined_sources={x['source_index'] for x in q}
    pending=[]
    for i,(r,da) in enumerate(zip(records,audit)):
        if not da['reviewed_in_correction']:
            reason='旧启发式输出尚待全文语义复核，已有事件不代表正确或完整。'
            kind='whole_document_review_pending'
        elif r['extraction_meta']['coverage']=='partial':
            kind='representation_limit' if i in quarantined_sources else 'extraction_incomplete'
            reason=sweep_by_source.get(i,{}).get('remaining_reason') or da.get('coverage_review_reason') or '已审阅来源仍有表示或抽取缺口。'
            if i==588:kind='source_context_gap'
        else:continue
        pending.append(dict(source_index=i,document_id=r['document_id'],coverage=r['extraction_meta']['coverage'],
            event_ids=[e['event_id'] for e in r['events']],review_state=kind,reason=reason,
            source_completeness='not_independently_verified'))
    docdiff=[]
    for i,(old,new) in enumerate(zip(before,records)):
        prev={e['event_id'] for e in old['events']};cur={e['event_id'] for e in new['events']}
        docdiff.append(dict(source_index=i,document_id=new['document_id'],
            previous_record_id=old['record_id'],current_record_id=new['record_id'],
            previous_coverage=old['extraction_meta']['coverage'],current_coverage=new['extraction_meta']['coverage'],
            removed_event_ids=sorted(prev-cur),added_event_ids=sorted(cur-prev),retained_event_ids=sorted(prev&cur)))
    stats=dict(records=len(records),events=len(ev),previous_events=len(oldev),coverage=dict(coverage),
        reviewed_source_count=len(reviewed),reviewed_source_indices=reviewed,
        targeted_correction_source_count=len(changed_sources),targeted_correction_source_indices=changed_sources,
        remaining_whole_document_reviews=len(records)-len(reviewed),
        reviewed_but_partial=sum(x['review_state']!='whole_document_review_pending' for x in pending),
        quarantined_candidates=len(q),quarantine_review_status=dict(qstates),
        actions=len(actions),linked_actions=sum(len(a['events'])>1 for a in actions),
        events_with_channels=sum(bool(e['semantic_channels']) for e in ev),
        events_with_measurements=sum(bool(e['quantitative_evidence']) for e in ev),measurements=len(ms),
        generic_numeric_fallbacks=sum(bool(__import__('re').match(r'(?:forecast_)?(?:amount|price|percentage|rate_change|physical_quantity|count)_\d+$|(?:reported|source)_',m['metric'])) for m in ms),
        families=dict(Counter(e['taxonomy']['event_family'] for e in ev)),
        subtypes=dict(Counter(e['taxonomy']['event_subtype'] for e in ev)),
        channels=dict(Counter(f['channel_id'] for f in effects)),
        directions=dict(Counter(f['economic_direction'] for f in effects)),
        verbs=dict(Counter(e['action']['verb'] for e in ev)),
        participant_counts=dict(Counter(len(e['participants']) for e in ev)),
        main_sha256=hashlib.sha256((DAY/'structured_event_20260916_v2.json').read_bytes()).hexdigest(),
        manifest_sha256=hashlib.sha256(read_bytes('input_manifest.json')).hexdigest(),
        generated_at=records[0]['recorded_at'],baseline_archive=str(BASELINE.relative_to(ROOT)))
    stats['partial_sweep']={'input_partial_documents':len(sweep),'outcome_counts':dict(sweep_counts),
        'all_sources_read':all(x['whole_source_read'] for x in sweep),'additional_reviewed_source':484}
    stage=DAY/'v2';stage.mkdir(exist_ok=True)
    write(stage/'correction_statistics.json',stats)
    write(stage/'revision_mapping.json',docdiff)
    write(stage/'remaining_review.json',pending)
    rows=read_json('input_manifest.json')
    calibration=[]
    for i,decision,reason in [
        (185,'low_information_excluded','用户确认：无新增措施、数字或立场变化的重复地缘风险提示，按低信息排除。'),
        (167,'retain_reported_progress_and_forecast','用户确认：保留PCB重新报价进展和行业改善预期，保留匿名分析归因，不写成已涨价或已增订单。')]:
        r=records[i];raw=rows[i]['raw']
        calibration.append(dict(source_index=i,source_document=r['source_document'],structured_record_id=r['record_id'],
            event_ids=[e['event_id'] for e in r['events']],quote=raw.get('body') or raw['headline'],
            known_from=r['availability']['known_from'],available_at=r['availability']['available_at'],
            reviewer='user',review_date='2026-09-21',retention_decision=decision,reason=reason))
    for decision in CALIBRATION + COVERAGE_CALIBRATION:
        i=decision['source_index'];r=records[i];raw=rows[i]['raw']
        calibration.append(dict(decision,source_document=r['source_document'],structured_record_id=r['record_id'],
            event_ids=[e['event_id'] for e in r['events']],quote=raw.get('body') or raw['headline'],
            known_from=r['availability']['known_from'],available_at=r['availability']['available_at'],
            reviewer='user',review_date='2026-09-21',interpretation_layer='human_review_not_source_fact'))
    write(stage/'curation_audit.json',calibration)
    log=(stage/'release_validation.log').read_text(encoding='utf8')
    if 'FAILED' in log or 'FAILED (' in log or '\nOK\n' not in log:
        raise RuntimeError('Final gate did not pass; do not publish a passing report.')
    testline=next(line.strip() for line in log.splitlines() if line.startswith('Ran '))
    report=f'''# 20260916 Structured Event 纠错报告

本轮修正已指出的语义错误及相同类型的部分错误，**尚未完成全天逐条语义复核，也不作为 gold 训练集**。此前“完整对齐”的说明已撤回。RC1 校验通过只能证明契约一致性。

固定输入仍为 1,157 份来源，北京时间窗口 **[2026-09-15 12:00, 2026-09-16 12:00)**。原始新闻及 20260915 主 JSON 未修改。未将外部新闻或统计数据补入事件；宏观概念解释与源文抽取分开。

## 实际结果

| 项目 | 纠错前 | 当前 |
| --- | ---: | ---: |
| 文档 | 1157 | {len(records)} |
| 主数据原子事件 | {len(oldev)} | {len(ev)} |
| complete | 460 | {coverage['complete']} |
| partial | 37 | {coverage['partial']} |
| no_events | 660 | {coverage['no_events']} |
| 隔离候选 | 194 | {len(q)} |

本轮进行了 {len(reviewed)} 份来源的专门复核/重写；定点纠错涉及 {len(changed_sources)} 份来源（含只修部分段落的长文）。其余 {len(records)-len(reviewed)} 份仍需全文语义复核，见 `remaining_review.json`。主数据有 {stats['events_with_channels']} 个带通道事件、{stats['events_with_measurements']} 个带测量事件，共 {len(ms)} 条测量；仍有 {stats['generic_numeric_fallbacks']} 条通用/语法型指标，不能声称数值质量已整体解决。

complete 大幅减少主要是撤回“短文即完整”的错误认证，不代表源文本缺失。no_events 只是空数组，必须结合文档审计，不能自动当负例。主数据事件数减少包含错误候选剔除和不可靠主体撤回；数量变化本身不作为准确率证据。

## 具体修复

| 来源 index | 原错误 | 当前表示 |
| --- | --- | --- |
| 9、10 | 先正达IPO变成贷款/投资 | 申请与拟募资分开，50亿美元为目标；较晚来源的明年上市/审批条件不回填早期 |
| 12 | 亚航修改贷款条款变成新增融资 | 申请修改既有2亿美元贷款，保留两家贷款方和连续亏损背景 |
| 37 | 久期策略变成投资预算 | Helaba Invest策略及长端吸引力的条件 |
| 38、164 | 知情人士/错误主体；摘要未关联 | 华为—赛力斯合作拟调整，共用动作，证据按源保留；张永伟预测与央行评估分开 |
| 132 | 英国就业数据主体和数量混乱 | 工资单-26000、修订前值-19000、预期-5000分别保存；空缺及失业率另列 |
| 146 | 欧元电价生成外汇事件 | 德国基荷电力+7.3%，187 EUR/MWh |
| 151、165 | 标准发布/铁路中断分类错误 | 技术标准文件发布/铁路运输中断，保留疑似破坏归因 |
| 185、167 | 泛化低信息判定 | 按用户确认：重复地缘风险排除，PCB重新报价及匿名改善预期保留 |
| 93、1087 | 投行意见、调查、市场定价混成央行决定 | 研究观点、实际操作、委员观点分开；1087匿名观点已保留，93仍有主体表示缺口 |
| 895、1046 | 全文一个FX方向、金额污染 | 按币对分事件，纽约尾市前值比较，亚洲盘三个币对独立 |
| 896、899、932—934 | 预算草案当已实现数据 | planned/preannouncement，保留预算假设/目标；taxonomy拟合限制另审计 |
| 1027 | 解释机制当CPI、情景当已加息 | 实际历史CPI回顾与条件黄金观点分开，无虚构央行决定 |
| 1055 | 特朗普政府误当人名，军售变投资 | 拟28亿美元军售、审批条件、弹药数量/重量及美国融资机制 |
| 1065 | 风险调查含义不清 | 受访者比例不是客观战争概率，保留排名变化 |
| 1093 | B++融资变贷款，累计额当本轮额 | 股权融资已完成；半年累计超23亿元保留为下界；首飞和商业化计划分开 |
| 1103、1106 | 并列数字/范围口径易混 | 三规格内存价格分别保留；联想长期5%—8%、当前调整后4%、旧中期5%分开 |
| 1111、1124 | 航运比较/矿石品位含义不清 | 4/7/18艘及统计遗漏；1.2%为含镍品位，非降价幅度 |
| 1131 | 否认85亿元变成肯定投资 | 收购案、自研澄清、金额否认分开；被否认数额不作有效投资数值 |

## 隔离和剩余工作

第四轮已逐份审读纠错版 r3 的全部 **{len(sweep)} 份 partial**，不是按长度批量改标签。结果：**{sweep_counts['complete']} 份修复并确认 complete，{sweep_counts['no_events']} 份按已校准的低信息/宣传标准排除，{sweep_counts['partial']} 份仍 partial**。后者均有具体缺口，包括长文多主体测量、摘要逐项专业分类和数值期间绑定，以及588缺少“这一做法”的指代上下文。详见 `partial_sweep_audit.json` 和 `remaining_review.json`。额外复核了主体解析后恢复的484赛力斯回购：已回购与拟注销分开。

本轮修复包括：离任澄清和否认不再生成离任；代采购/无合作声明不再生成新业务合作；市场加息概率不再生成CPI；目标价改动标为已发生的研究调整；并列商品分事件；宏观实际、预期、修订前值分开；库存变化、资产存量、净新增资产、融资额、估值、承诺及实际支出分开。17条排除是来源级策展判断，仍保留原文和理由，不自动成为训练负例。全文已读与抽取完整分别记账。

第三轮 partial 样例校准已落实：48 麦当劳目标价350→325美元；33 礼来目标价1220→1400美元及持有→买入；99 英国失业金申请变动27800、修订前值-11800和原前值-11000；63 矿区致命事故、局部暂停工作及等待调查；1046 补齐联邦基金期货隐含25bp/约92%加息预期；1087 保留未解析昵称的原文观点。六份来源现在均为 complete，含义仅为已覆盖所供文本中的重要事实，不认证匿名消息的真实性或未来结果。

1087 的媒体报道行为以金十数据为发布主体，原始发言者“美联储传声筒”仍 unresolved，美联储仅为观点涉及的机构。主事件仅保留“9月势将加息”和“据称单次25bp不足以压低通胀”，不把用户提出的市场提前加息、联储追认或所有利率措施无效写成源文事实。读者解释及证据边界保存于 `curation_audit.json`。1046 的市场隐含概率不归为LSEG提供的汇率数据，也不归为央行决议。

第二轮 A—F 用户校准已落实：892 宣传性观点简写；194 条件性弱加息指引；19 美元主权债考虑事项及宏观背景待核查项；143 低优先级拟签约汇总；787 官方成功评价与收益率上涨分开；1117 高优先级诈骗及追偿风险。详细判断、市场解释和源文边界见 `curation_audit.json`。这些人类解释没有作为已确认持仓、储备、净损失或分红变化落入主事件。F 的风险事实采用 narrative fallback 并记录本体缺口，未虚构会计减值。

隔离候选共 {len(q)} 条，其中 **{qstates['reviewed']} 条已经语义审阅，但受主体表示限制**；**{qstates['not_certified']} 条仍是未认证旧候选，可能本身就分类错误**。这两类在 `quarantined_candidates.json` 中用 `semantic_review_status` 区分。隔离数量上升，主要是停止将句子片段和含糊名词自动创建为实体；不表示新增了等量有效新闻事件。

未解决的主要问题是：其余长文/摘要和短文的物质性事实覆盖、旧通用数值指标的期间/范围/角色、未逐条校准的政策与供给判断、剩余跨来源动作关联。本轮未把这些项目标为完成。

研究员/管理人员归因保留原文职务及人名；已知机构的 attributed view 不等于机构正式报告或集体决定。原发言者无法解析时，应优先保留具有明确归因的观点；只有确有来源证据支持的媒体报道行为才可使用媒体主体，不能让媒体冒充原发言者或经济行动者。剩余表示限制见隔离清单；预算提案和企业辟谣等 subtype 拟合限制见 `ontology_schema_fit_audit.json`。

## 合并与时间

当前 {len(actions)} 个动作，其中 {stats['linked_actions']} 个显式审阅的跨文档关联：先正达IPO申请、拟募资，以及华为—赛力斯合作调整。每个来源的 event、evidence 和 known_from 单独保留。已取消按删去数字后的文本相似度自动认定同一动作。其他重复报道尚待审阅，不因时间接近就强行合并。

known_from 为来源发布时间；available_at 为本次输出生成时间 **{stats['generated_at']}**。这是事后公共信息重建，不证明当时系统实时可用。

## 验证与追溯

实际完整依赖 bundle 校验通过。统一门禁结果：**{testline}，OK**，包括新增的源文语义回归及原有 RC1 正负例、注册表和时间检查。未修改 schema、ontology 或 validator 来绕过失败。

唯一当前主文件仍为 `structured_event_20260916_v2.json`。纠错前完整发布保存在仓库 `releases/jin10_20260916_before_correction_20260921.zip`；当前支持文件压在 `support/v2_support.zip`，其中 `correction_audit.json` 保存替换理由与旧候选，`revision_mapping.json` 保存新旧记录及事件对应，`correction_statistics.json` 保存机器统计。

- 主 JSON SHA-256：`{stats['main_sha256']}`
- 输入 manifest SHA-256：`{stats['manifest_sha256']}`
'''
    (DAY/'STRUCTURED_EVENT_QA.md').write_text(report,encoding='utf8')
    (DAY/'README.md').write_text(f'''# 金十 20260916 Structured Event

当前为 **20260921 纠错版 r4**：{len(records)} 份来源、{len(ev)} 个主数据事件。已检查上一版全部 {len(sweep)} 份 partial：{sweep_counts['complete']} 份修复为 complete，{sweep_counts['no_events']} 份低信息排除，{sweep_counts['partial']} 份仍有具体缺口。**原有 no_events 的全天复核尚未完成**；不要将当前数据视为 gold 标签。

窗口：北京时间 [2026-09-15 12:00, 2026-09-16 12:00)。当前 complete / partial / no_events 为 {coverage['complete']} / {coverage['partial']} / {coverage['no_events']}。已撤回依赖短文长度生成的完整覆盖声明；no_events 不代表可靠负例。

| 文件 | 用途 |
| --- | --- |
| `structured_event_20260916_v2.json` | 唯一当前主数据 |
| `STRUCTURED_EVENT_QA.md` | 具体前后差异、真实验证结果及未完成项 |
| `support/source_input.zip` | 冻结输入 |
| `support/v2_support.zip` | 完整依赖、隔离、待审清单、修改审计、新旧映射 |
| `support/release_validation.log` | 最终统一门禁日志 |

可用 `tools/jin10_20260916_store.py` 的 `read_json` 直接读取归档成员，例如 `read_json('v2/quarantined_candidates.json')`。隔离清单分已审阅表示缺口与未审阅旧候选；并非每条都是有效事件。

本轮423份逐条检查结果在归档内 `partial_sweep_audit.json`，每条有原文哈希、输出记录、处理理由及剩余缺口；全文已读不等于结构化已完整。

20260915 主数据和源新闻保持原样。上一版完整快照移至 `releases/jin10_20260916_before_correction_20260921.zip`，无需在当前目录保留第二份主数据。
''',encoding='utf8')
    print(json.dumps({k:stats[k] for k in ['events','coverage','reviewed_source_count','targeted_correction_source_count','quarantined_candidates']},ensure_ascii=False))


if __name__=='__main__':main()
